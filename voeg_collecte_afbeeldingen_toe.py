"""Voeg automatisch afbeeldingen toe aan collectes in de Scipio beheeromgeving.

Stap 2 van de workflow (stap 1, de CSV-import, blijft handmatig):

1. Log in bij de Scipio beheer-API (JWT access token).
2. Haal alle collectes ("donations") op.
3. Filter: alleen collectes die actief of gepland zijn (endDate >= vandaag).
4. Filter: alleen collectes zonder afbeelding (images leeg).
5. Match de collecte-naam op een afbeelding in de map afbeeldingen/.
6. Upload de afbeelding en koppel deze aan de collecte via PATCH.

Gebruik:
    uv run voeg_collecte_afbeeldingen_toe.py [--dry-run]

Instellingen komen uit een .env-bestand (niet in git!) of via interactieve prompts.
Zie .env.example voor de benodigde variabelen.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import random
import sys
from pathlib import Path
from typing import Any

import requests

BASE_URL = "https://beheer.scipio-app.nl/api/v2"

# Afbeeldingsmapping: collecte-naam (case-insensitive, substring) -> afbeeldingsbestand
IMAGE_MAPPING: dict[str, str] = {
    "zending": "Afbeelding collecte1.jpg",
    "verjaardagsfonds": "Afbeelding Verjaardagsfonds.jpg",
    "avondmaal": "Afbeelding collecte8.jpg",
    "overige": None,  # speciaal: willekeurig kies uit collecte2 t/m 7
}

OVERIGE_IMAGES = [
    f"Afbeelding collecte{i}.jpg" for i in range(2, 8)
]


def load_env(env_path: Path) -> dict[str, str]:
    """Lees een .env-bestand in als dict (simpel, zonder externe dependency)."""
    env: dict[str, str] = {}
    if not env_path.exists():
        return env
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


class ScipioClient:
    """Client voor de Scipio beheer-API."""

    def __init__(
        self,
        email: str,
        password: str,
        community_id: str,
        module_id: str,
        dry_run: bool = False,
    ) -> None:
        self.email = email
        self.password = password
        self.community_id = community_id
        self.module_id = module_id
        self.dry_run = dry_run
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json",
                "Language": "nl_nl",
                "Platform": "Website",
                "AppVersion": "4.0",
            }
        )
        self.access_token: str | None = None
        self.membership_id: str | None = None

    # ------------------------------------------------------------------ auth

    def login(self) -> None:
        """Log in en bewaar access token + membership_id."""
        resp = self.session.post(
            f"{BASE_URL}/auth/login",
            json={
                "email": self.email,
                "password": self.password,
                "appType": "CHURCH",
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        self.access_token = data["accessToken"]
        token_type = data.get("tokenType", "Bearer")

        self.session.headers.update(
            {"Authorization": f"{token_type} {self.access_token}"}
        )

        # membership_id halen uit de JWT (rollen[community_id] is een dict met
        # membership_id als key). De /me/user endpoint retourneert dit niet.
        self.membership_id = self._extract_membership_id_from_jwt(
            self.access_token, self.community_id
        )
        if self.membership_id:
            self.session.headers.update({"membership_id": self.membership_id})
            print(f"membership_id: {self.membership_id}")
        else:
            print(
                "Waarschuwing: kon membership_id niet uit JWT halen, "
                "verzoeken kunnen mislukken."
            )

        print(f"Ingelogd als {self.email} (token geldig 15 minuten)")

    @staticmethod
    def _extract_membership_id_from_jwt(
        access_token: str, community_id: str
    ) -> str | None:
        """Decodeer JWT payload (zonder signature-verificatie) en haal
        membership_id op voor de gegeven community_id."""
        try:
            parts = access_token.split(".")
            if len(parts) < 2:
                return None
            payload_b64 = parts[1]
            # Voeg padding toe voor base64 decoding
            padding = 4 - len(payload_b64) % 4
            if padding != 4:
                payload_b64 += "=" * padding
            payload_json = base64.urlsafe_b64decode(payload_b64)
            payload = json.loads(payload_json)
            rollen = payload.get("roles", {})
            community_rollen = rollen.get(community_id, {})
            if isinstance(community_rollen, dict) and community_rollen:
                # Eerste membership_id key is de actieve
                return next(iter(community_rollen.keys()))
        except Exception:
            pass
        return None

    def _auth_headers(self) -> dict[str, str]:
        """Extra auth-headers voor mutating requests (membership_id)."""
        headers: dict[str, str] = {}
        if self.membership_id:
            headers["membership_id"] = self.membership_id
        return headers

    # ---------------------------------------------------------------- donations

    def get_donations(self) -> list[dict[str, Any]]:
        """Haal alle collectes op voor alle jaren, met paginering (skip/limit).

        Probeert opeenvolgende jaren (vanaf dit jaar) totdat een jaar geen
        resultaten meer oplevert. Unieke collectes worden samengevoegd.
        """
        url = (
            f"{BASE_URL}/admin/communities/{self.community_id}"
            f"/modules/{self.module_id}/donations"
        )
        limit = 200
        all_donations: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        current_year = dt.datetime.now().year

        for year in range(current_year, current_year + 2):
            skip = 0
            year_had_results = False

            while True:
                params: dict[str, Any] = {
                    "limit": limit,
                    "skip": skip,
                    "sort": "endDate:desc",
                    "year": year,
                }
                resp = self.session.get(url, params=params, timeout=10)
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, list):
                    batch = data
                elif isinstance(data, dict):
                    for key in ("data", "items", "donations"):
                        if key in data and isinstance(data[key], list):
                            batch = data[key]
                            break
                    else:
                        batch = []
                else:
                    batch = []

                # Bescherming tegen oneindige lus
                batch_ids = {d.get("_id") for d in batch if d.get("_id")}
                if batch_ids and batch_ids.issubset(seen_ids):
                    break
                seen_ids.update(batch_ids)

                if batch:
                    year_had_results = True
                    all_donations.extend(batch)

                if len(batch) < limit:
                    break

                skip += limit

            if not year_had_results:
                # Geen resultaten voor dit jaar, stop met proberen
                break

        return all_donations

    def get_donation(self, donation_id: str) -> dict[str, Any]:
        """Haal een enkele collecte op (voor read-modify-write)."""
        if self.dry_run:
            return {"_id": donation_id}
        url = (
            f"{BASE_URL}/admin/communities/{self.community_id}"
            f"/modules/{self.module_id}/donations/{donation_id}"
        )
        resp = self.session.get(url, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def upload_image(self, image_path: Path) -> str:
        """Upload een afbeelding en retourneer de afbeelding-ID."""
        if self.dry_run:
            print(f"[dry-run] upload {image_path.name} (gesimuleerd, ID: dry-run-{image_path.stem})")
            return f"dry-run-{image_path.stem}"

        url = (
            f"{BASE_URL}/admin/communities/{self.community_id}/images/donations"
        )
        with image_path.open("rb") as f:
            files = {"file": (image_path.name, f, "image/jpeg")}
            resp = self.session.post(
                url,
                files=files,
                headers=self._auth_headers(),
                timeout=60,
            )
        resp.raise_for_status()
        data = resp.json()
        image_id = data["_id"]
        print(f"  geüpload: {image_path.name} -> {image_id}")
        return image_id

    def patch_donation(self, donation_id: str, payload: dict[str, Any]) -> None:
        """Werk een collecte bij (PATCH)."""
        if self.dry_run:
            print(f"[dry-run] PATCH collecte {donation_id} (gesimuleerd)")
            return

        url = (
            f"{BASE_URL}/admin/communities/{self.community_id}"
            f"/modules/{self.module_id}/donations/{donation_id}"
        )
        resp = self.session.patch(
            url,
            json=payload,
            headers={**self._auth_headers(), "Content-Type": "application/json"},
            timeout=30,
        )
        resp.raise_for_status()
        print(f"  collecte bijgewerkt: {donation_id}")


# ------------------------------------------------------------------ matching

def is_active_or_planned(end_date_str: str | None) -> bool:
    """Bepaal of een collecte actief of gepland is (endDate >= vandaag)."""
    if not end_date_str:
        return False
    try:
        # Scipio stuurt datums als ISO-string, bijv. 2027-12-31T22:58:59.000Z
        end_date = dt.datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
    except ValueError:
        return False
    today = dt.datetime.now(dt.timezone.utc).date()
    return end_date.date() >= today


def has_image(donation: dict[str, Any]) -> bool:
    """True als de collecte al een afbeelding heeft."""
    images = donation.get("images")
    return bool(images)


def is_hidden(donation: dict[str, Any]) -> bool:
    """True als de collecte verborgen is (isHidden == true)."""
    return bool(donation.get("isHidden"))


def find_image_for_donation(
    donation: dict[str, Any], images_dir: Path
) -> Path | None:
    """Bepaal welke afbeelding bij een collecte hoort, of None.

    - Specifieke doelen (Zending, Verjaardagsfonds) krijgen hun eigen afbeelding.
    - Collectes met een naam die begint met 'Col-' krijgen een willekeurige
      afbeelding uit collecte2 t/m 8.
    - Alle andere collectes krijgen geen afbeelding (None).
    """
    name = donation.get("name", "").lower()

    # Specifieke mapping voor bekende doelen
    for key, filename in IMAGE_MAPPING.items():
        if key == "overige":
            continue
        if key in name:
            if filename is None:
                continue
            path = images_dir / filename
            return path if path.exists() else None

    # Alleen 'Col-...' collectes krijgen een willekeurige afbeelding (collecte2 t/m 8)
    if name.startswith("col-"):
        candidates = [images_dir / f for f in OVERIGE_IMAGES]
        existing = [c for c in candidates if c.exists()]
        if existing:
            return random.choice(existing)

    # Geen match: geen afbeelding
    return None


# ------------------------------------------------------------------ main

def run(dry_run: bool = False, env_path: Path | None = None) -> int:
    if env_path is None:
        env_path = Path(__file__).with_suffix(".env")
    env = load_env(env_path)

    email = env.get("SCIPIO_EMAIL") or os.environ.get("SCIPIO_EMAIL", "")
    password = env.get("SCIPIO_PASSWORD") or os.environ.get("SCIPIO_PASSWORD", "")
    community_id = env.get("SCIPIO_COMMUNITY_ID") or os.environ.get("SCIPIO_COMMUNITY_ID", "")
    module_id = env.get("SCIPIO_MODULE_ID") or os.environ.get("SCIPIO_MODULE_ID", "")

    images_dir = Path(__file__).with_name("afbeeldingen")

    # In dry-run mode voeren we wel de lees-operaties uit (inloggen +
    # collectes ophalen), zodat je ziet wat er zou gebeuren. Alleen de
    # schrijf-operaties (upload/PATCH) worden overgeslagen.
    if not email:
        email = input("Scipio e-mailadres: ").strip()
    if not password:
        import getpass

        password = getpass.getpass("Scipio wachtwoord: ")
    if not community_id:
        community_id = input("Scipio community ID: ").strip()
    if not module_id:
        module_id = input("Scipio module ID: ").strip()

    if not all([email, password, community_id, module_id]):
        print(
            "Fout: e-mail, wachtwoord, community ID en module ID zijn allemaal vereist.",
            file=sys.stderr,
        )
        return 1

    client = ScipioClient(
        email=email,
        password=password,
        community_id=community_id,
        module_id=module_id,
        dry_run=dry_run,
    )

    try:
        client.login()
    except requests.RequestException as exc:
        print(f"Fout bij inloggen: {exc}", file=sys.stderr)
        return 1

    try:
        donations = client.get_donations()
    except requests.RequestException as exc:
        print(f"Fout bij ophalen collectes: {exc}", file=sys.stderr)
        return 1

    print(f"\n{len(donations)} collectes opgehaald")

    processed = 0
    skipped_past = 0
    skipped_hidden = 0
    skipped_has_image = 0
    skipped_no_match = 0
    errors = 0

    for donation in donations:
        donation_id = donation.get("_id")
        name = donation.get("name", "(zonder naam)")
        end_date = donation.get("endDate")

        if not is_active_or_planned(end_date):
            skipped_past += 1
            continue

        if is_hidden(donation):
            skipped_hidden += 1
            continue

        if has_image(donation):
            skipped_has_image += 1
            continue

        image_path = find_image_for_donation(donation, images_dir)
        if image_path is None:
            skipped_no_match += 1
            print(f"  GEEN MATCH: {name} (geen passende afbeelding)")
            continue

        if dry_run:
            print(f"[dry-run] zou {name} koppelen aan {image_path.name}")
            processed += 1
            continue

        try:
            image_id = client.upload_image(image_path)
            full = client.get_donation(donation_id)
            images = list(full.get("images") or [])
            images.append({"_id": image_id})
            full["images"] = images
            client.patch_donation(donation_id, full)
            processed += 1
        except requests.RequestException as exc:
            errors += 1
            print(f"  FOUT bij {name}: {exc}", file=sys.stderr)

    print("\n=== Resultaat ===")
    print(f"  Verwerkt:      {processed}")
    print(f"  Overgeslagen (verleden): {skipped_past}")
    print(f"  Overgeslagen (verborgen): {skipped_hidden}")
    print(f"  Overgeslagen (heeft al afbeelding): {skipped_has_image}")
    print(f"  Overgeslagen (geen match): {skipped_no_match}")
    print(f"  Fouten:        {errors}")

    return 0 if errors == 0 else 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Voeg automatisch afbeeldingen toe aan Scipio collectes."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Toon alleen wat er zou gebeuren, zonder wijzigingen.",
    )
    parser.add_argument(
        "--env",
        type=Path,
        default=None,
        help="Pad naar .env-bestand (default: naast dit script).",
    )
    args = parser.parse_args()

    sys.exit(run(dry_run=args.dry_run, env_path=args.env))


if __name__ == "__main__":
    main()
