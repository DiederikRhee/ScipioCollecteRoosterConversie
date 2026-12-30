# Broncode voor conversie van collecte rooster (excel bestand) naar csv bestanden t.b.v. Scipio app.

De conversie bestaat uit twee delen: 
1. Bepalen alle collectes per dag per wijkgemeente. Tussenresultaat wordt opgeslagen als excel bestand
2. Genereren van Scipio csv bestand. Hierbij zit de intelligentie hoelang een collecte moet doorlopen/zichtbaar zijn.

Daarnaast is er een tweede stap voor het automatisch toevoegen van afbeeldingen aan collectes in de Scipio beheeromgeving (zie onderstaand).

## Bepalen alle collectes per dag per wijkgemeente
Dit stuk code zet het excel bestand om naar een los bestand per wijk. De implementatie zal mogelijk elk jaar iets anders zijn i.v.m. kleine formaat wijzigingen in het collecte rooster. Belangrijke punten voor de conversie:
- K&E wordt volledig uitgeschreven: Kerk en Eredienst
- Doelen met de naam: Wel samenkomst, geen collecte, worden genegeerd
- Elk doel krijgt een prefix. Bijvoorbeeld: Col-1, Col-2, etc
- Er zijn alleen unieke collecte doelen per samenkomst dag
- Bij bijvoorbeeld een zondag met een cantatedienst in OH, zijn er twee 3e collectes (in cantatedienst is de cantatedienst het doel van de derde collecte)

**Voor 2027**: Het Excel bestand heeft aparte bladen per kerk (Broederkerk, Open Hof, Westerkerk) in plaats van één gecombineerd blad.

## Genereren van Scipio csv bestanden per wijkgemeente
Dit stuk code maakt een Scipio csv bestand. Als input leest hij de excel in van alles collectes van deze wijkgemeente per dag. Belangrijke punten voor de conversie:
1. In principe begint de collecte twee dagen voor de dag van de viering (dus op vrijdagochtend 00.00 voor een viering op zondag)
2. In principe eindigt de collecte vier dagen na de dag van de viering (dus op donderdagavond 23.59 voor een viering op zondag)
3. Er worden altijd alleen maar de collectes weergegeven van 1 viering. Dus bij vieringen korter op elkaar dan 1 week, worden de bovenstaande start/eind tijden aangepast
4. T.b.v. correcte volgorde in de Scipio app, wordt de eindtijd iets aangepast. De volgorde van alle zichtbare collectes in de app is immers op chronologische volgorde van de eindtijd. Dus collecte 1 wordt op 23:57 gezet, collecte 2 op 23:58 en collecte 3 op 23:59.
5. Nieuwjaar (1 januari): collecte start op de dag zelf (00:00), niet 2 dagen van tevoren
6. Oudjaar (31 december): collecte eindigt op de dag zelf (23:59), niet 4 dagen later
7. Zendingsbus: per maand een vaste collecte die de gehele maand loopt (eerste dag van de maand 00:00 tot en met de laatste dag van de maand 23:59), met als omschrijving bijvoorbeeld "Zendingsbus januari 2027". Omdat de Scipio app collectes sorteert op eindtijd en de Zendingsbus altijd als laatste collectie getoond moet worden, eindigen andere collectes die ook op de laatste dag van de maand om 23:59 eindigen één minuut eerder (23:58).
8. Verjaardagsfonds: één vast item voor het gehele jaar (01-01 t/m 31-12, van 00:00 tot 23:59 op de laatste dag van het jaar) met als titel "Verjaardagsfonds" en een vaste, langere omschrijving. Dit item staat altijd helemaal onderaan in de app, ook onder de Zendingsbus.

## Hoe te gebruiken
1. Installeer uv (zie: https://docs.astral.sh/uv/getting-started/installation/)
2. Clone of download deze repo
3. Zet het collecterooster in de map: input
4. Draai main.py (uv run main.py)
5. Resultaten staan in output map


# Stap 2: Automatisch collecte afbeeldingen toevoegen aan Scipio

Na het handmatig importeren van de CSV-bestanden in de Scipio beheeromgeving,
kan met dit script automatisch een afbeelding worden gekoppeld aan collectes
die nog geen afbeelding hebben. Alleen actieve of geplande collectes worden
bijgewerkt; collectes uit het verleden en verborgen collectes worden overgeslagen.

## Werking

Het script `voeg_collecte_afbeeldingen_toe.py` voert de volgende stappen uit:

1. Logt in bij de Scipio beheer-API (JWT access token, geldig 15 minuten)
2. Haalt alle collectes ("donations") op voor het huidige en volgende jaar
3. Filtert op actieve of geplande collectes (endDate >= vandaag)
4. Slaat collectes over die al een afbeelding hebben of verborgen zijn
5. Matcht de collecte-naam op een afbeeldingsbestand in de map `afbeeldingen/`
6. Uploadt de afbeelding via de API
7. Koppelt de afbeelding aan de collecte via PATCH

## Afbeeldingsmapping

| Collecte-doel (substring match) | Afbeeldingsbestand |
|---|---|
| `zending` / `Zending` / `Zendingsbus` | `afbeeldingen/Afbeelding collecte1.jpg` |
| `verjaardagsfonds` / `Verjaardagsfonds` | `afbeeldingen/Afbeelding Verjaardagsfonds.jpg` |
| `avondmaal` / `Avondmaal` | `afbeeldingen/Afbeelding collecte8.jpg` |
| `Col-*` (alle andere met prefix Col-) | Willekeurig `collecte2` t/m `collecte7` |

Alle andere collectes krijgen geen afbeelding en worden gerapporteerd als "geen match".

## Installatie en configuratie

1. Installeer dependencies:
   ```powershell
   uv add requests
   ```

2. Maak een `.env`-bestand in de repo-root (kopieer van `.env.example`).
   Het `.env`-bestand staat in `.gitignore` en wordt **nooit** in git commit.
   
   Voorbeeld inhoud:
   ```
   SCIPIO_EMAIL=jouw@emailadres.nl
   SCIPIO_PASSWORD=jouw_wachtwoord
   SCIPIO_COMMUNITY_ID=jouw_community_id
   SCIPIO_MODULE_ID=jouw_module_id
   ```

3. De community ID en module ID zijn zichtbaar in de URL van de Scipio
   beheeromgeving, bijvoorbeeld:
   `https://beheer.scipio-app.nl/management/#/community/{communityId}/modules/{moduleId}/donations`

## Gebruik

### Test-run (dry-run)
Toont alleen wat er zou gebeuren, zonder wijzigingen in Scipio:
```powershell
uv run voeg_collecte_afbeeldingen_toe.py --dry-run
```

### Eerste test met 1 collecte
```powershell
uv run voeg_collecte_afbeeldingen_toe.py --max 1
```
Controleer vervolgens in de Scipio app of de afbeelding er goed staat.

### Echte uitvoering (alle actieve collectes zonder afbeelding)
```powershell
uv run voeg_collecte_afbeeldingen_toe.py
```

### Opties
- `--dry-run` — Toon alleen wat er zou gebeuren, zonder wijzigingen
- `--max N` — Verwerk maximaal N collectes (handig voor testen; overgeslagen collectes tellen niet mee)
- `--env pad` — Pad naar een ander .env-bestand

Instellingen kunnen ook via omgevingsvariabelen worden doorgegeven in plaats van via `.env`.

## Veiligheid

- Het `.env`-bestand met wachtwoord staat in `.gitignore` en wordt **nooit** gecommit
- Voeg nooit inloggegevens hardcoded toe aan de code
- De API-token is 15 minuten geldig; bij grote hoeveelheden collectes kan een nieuwe run nodig zijn
- Draai altijd eerst met `--dry-run` om te controleren wat er zou gebeuren

## VS Code

In `.vscode/launch.json` staan drie debug-configuraties:
- Stap 2: Voeg collecte afbeeldingen toe (dry-run)
- Stap 2: Voeg collecte afbeeldingen toe (echt)
- Stap 1: Converteer Excel naar Scipio CSVs (main.py)

Selecteer een configuratie en druk op F5.

