import pandas as pd
from dataclasses import dataclass
from pathlib import Path
import datetime
import calendar
from typing import List

# Naam van de maanden (Nederlands), gebruikt voor de omschrijving van de Zendingsbus
NAAM_MAAND = {
    1: "januari", 2: "februari", 3: "maart", 4: "april", 5: "mei", 6: "juni",
    7: "juli", 8: "augustus", 9: "september", 10: "oktober", 11: "november", 12: "december",
}

# Omschrijving van de vaste Verjaardagsfonds collecte (één item voor het gehele jaar)
VERJAARDAGSFONDS_OMSCHRIJVING = (
    "We willen we je graag feliciteren met je verjaardag en Gods zegen wensen voor het komende jaar!\n\n"
    "Op je verjaardag kijk je misschien terug op het afgelopen jaar en alles wat er gebeurd is. "
    "Misschien was het een moeilijk en verdrietig jaar. Hopelijk zie je ook dingen waarvoor je dankbaar bent. "
    "Mooie momenten en gebeurtenissen, zegeningen van God.\n\n"
    "Het zou mooi zijn als je je dankbaarheid daarvoor wilt uiten en aan de gemeente wilt denken. "
    "We hebben al heel lang een verjaardagsfonds.\n"
    "Het geld dat we krijgen wordt gebruikt voor het jeugdwerk in onze gemeente."
)


def laatste_dag_van_maand(jaar: int, maand: int) -> datetime.date:
    """Geef de laatste dag van de opgegeven maand en jaar terug."""
    return datetime.date(jaar, maand, calendar.monthrange(jaar, maand)[1])


@dataclass
class CollecteLoopTijd:
    Dag: datetime.date
    Van: datetime.datetime
    Tot: datetime.datetime

def collectes_per_dag_naar_scipio_csv(inputBestand: Path, outputBestand: Path, voeg_zendingsbus_toe: bool = True):
    input_df = pd.read_excel(inputBestand)

    # Ensure Datum column is parsed as datetime, filter out non-date rows
    input_df["Datum"] = pd.to_datetime(input_df["Datum"], errors="coerce")
    input_df = input_df.dropna(subset=["Datum"])

    looptijden : List[CollecteLoopTijd] = []
    for _, data_row in input_df.iterrows():
        datum_val = data_row["Datum"]
        dag : datetime.date = datum_val.to_pydatetime().date()
        vanaf = datetime.datetime.combine(dag, datetime.time(0,0)) - datetime.timedelta(days=2) #bij voorkeur 2 dagen van tevoren
        tot = datetime.datetime.combine(dag, datetime.time(23,59)) + datetime.timedelta(days=4) #bij voorkeur tot 4 dagen erna

        if (dag.month == 1 and dag.day == 1): #Nieuwjaarsdag
            vanaf = datetime.datetime.combine(dag, datetime.time(0,0))
        if (dag.month == 12 and dag.day == 31): #Oudjaarsdag
            tot = datetime.datetime.combine(dag, datetime.time(23,59))

        looptijden.append(CollecteLoopTijd(
            dag,
            vanaf,
            tot
            ))

    for i in range(1, len(looptijden)):
        vorige = looptijden[i - 1]
        huidig = looptijden[i]

        if (huidig.Van <= vorige.Tot):
            huidig.Van = datetime.datetime.combine(huidig.Dag, datetime.time(0,0))
            vorige.Tot = huidig.Van - datetime.timedelta(minutes=1)

    collectes : List[dict] = []
    for i in range(len(looptijden)):
        collecte = input_df.iloc[i]
        looptijd = looptijden[i]

        collecteItems = [index for index in collecte.index if "Collecte" in index and not pd.isna(collecte[index])]
        for collecteItem in collecteItems:
            doel = collecte[collecteItem]

            tot = looptijd.Tot - datetime.timedelta(minutes= (len(collecteItems) - collecteItems.index(collecteItem) - 1))


            collectes.append({
                "Naam": doel,
                "Omschrijving": f"Collecte van {looptijd.Dag.strftime('%d-%m-%Y')}",
                "Van": looptijd.Van.strftime("%d-%m-%Y %H:%M"),
                "Tot": tot.strftime("%d-%m-%Y %H:%M")
            })

    # De Zendingsbus is een vaste collecte die een hele maand loopt en in de
    # Scipio app altijd als laatste collectie moet staan (gesorteerd op eindtijd/tot).
    # Zij loopt daarom van de eerste dag van de maand (00:00) tot en met de
    # laatste dag van de maand (23:59).
    #
    # Andere collectes die ook op de laatste dag van de maand om 23:59 eindigen,
    # schuiven één minuut op (naar 23:58), zodat de Zendingsbus echt als laatste
    # wordt getoond.
    if voeg_zendingsbus_toe:
        for (jaar, maand) in sorted({(d.year, d.month) for d in input_df["Datum"].dropna().unique()}):
            laatste_dag = laatste_dag_van_maand(jaar, maand)
            collectes.append({
                "Naam": "Zendingsbus",
                "Omschrijving": f"Zendingsbus {NAAM_MAAND[maand]} {jaar}",
                "Van": datetime.datetime(jaar, maand, 1, 0, 0).strftime("%d-%m-%Y %H:%M"),
                "Tot": datetime.datetime.combine(laatste_dag, datetime.time(23, 59)).strftime("%d-%m-%Y %H:%M")
            })

        # Verjaardagsfonds: één vast item voor het gehele jaar, altijd helemaal
        # onderaan in de app (ook onder de Zendingsbus). Eindigt op 23:59 op de
        # laatste dag van het jaar.
        verjaardagsjaar = int(input_df["Datum"].dropna().min().year)
        einde_jaar = datetime.date(verjaardagsjaar, 12, 31)
        collectes.append({
            "Naam": "Verjaardagsfonds",
            "Omschrijving": VERJAARDAGSFONDS_OMSCHRIJVING,
            "Van": datetime.datetime(verjaardagsjaar, 1, 1, 0, 0).strftime("%d-%m-%Y %H:%M"),
            "Tot": datetime.datetime.combine(einde_jaar, datetime.time(23, 59)).strftime("%d-%m-%Y %H:%M")
        })

        # Los end-time ties op: als meerdere collectes op hetzelfde tijdstip
        # eindigen, schuif de eerder ingevoegde collectes enkele minuten op,
        # zodat Zendingsbus en Verjaardagsfonds (laatst toegevoegd) op hun
        # beoogde tijdstip blijven en strict als laatste staan.
        vergebene_tijden = set()
        for collecte in reversed(collectes):
            tot = datetime.datetime.strptime(collecte["Tot"], "%d-%m-%Y %H:%M")
            while tot.strftime("%d-%m-%Y %H:%M") in vergebene_tijden:
                tot -= datetime.timedelta(minutes=1)
            collecte["Tot"] = tot.strftime("%d-%m-%Y %H:%M")
            vergebene_tijden.add(collecte["Tot"])

    # Sorteer op eindtijd (Tot) zodat de collectes in chronologische volgorde
    # staan in de Scipio app (de Zendingsbus komt dan op de juiste plek, niet
    # per se helemaal onderaan).
    collectes.sort(key=lambda c: datetime.datetime.strptime(c["Tot"], "%d-%m-%Y %H:%M"))

    output_df = pd.DataFrame(collectes)
    output_df.to_csv(outputBestand, index=False, sep=';', encoding="utf-8-sig")

if __name__ == "__main__":
    from helpers import BepaalOutputBestandCollectPerDag, BepaalOutputBestandScipioBestand, kerken

    for kerk in kerken:
        collectes_per_dag_naar_scipio_csv(BepaalOutputBestandCollectPerDag(kerk), BepaalOutputBestandScipioBestand(kerk))

