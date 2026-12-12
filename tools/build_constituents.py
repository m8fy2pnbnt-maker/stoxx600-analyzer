"""Construit data/stoxx600_full.csv : 600 constituants STOXX (source STOXX SXXGV.pdf,
revue periodique) fusionnes avec les metriques detaillees de l'echantillon."""
import csv, re, unicodedata
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
RAW = BASE / "data" / "raw_stoxx_components.txt"
OUT = BASE / "data" / "stoxx600_full.csv"
SAMPLE = BASE / "data" / "stoxx600_sample.csv"

COUNTRY = {
    "Switzerland": ("CHF", "SW"), "Great Britain": ("GBP", "L"), "Germany": ("EUR", "DE"),
    "France": ("EUR", "PA"), "Netherlands": ("EUR", "AS"), "Spain": ("EUR", "MC"),
    "Italy": ("EUR", "MI"), "Sweden": ("SEK", "ST"), "Denmark": ("DKK", "CO"),
    "Norway": ("NOK", "OL"), "Finland": ("EUR", "HE"), "Belgium": ("EUR", "BR"),
    "Ireland": ("EUR", "IR"), "Austria": ("EUR", "VI"), "Portugal": ("EUR", "LS"),
    "Luxembourg": ("EUR", "LU"), "Poland": ("PLN", "WA"), "Greece": ("EUR", "AT"),
}
SECTOR_FR = {
    "Technology": "Technologie", "Health Care": "Santé", "Energy": "Énergie",
    "Banks": "Finance", "Insurance": "Finance", "Financial Services": "Finance",
    "Industrial Goods & Services": "Industrie", "Construction & Materials": "Matériaux",
    "Chemicals": "Chimie", "Utilities": "Services publics",
    "Telecommunications": "Télécoms", "Real Estate": "Immobilier",
    "Basic Resources": "Matières premières",
    "Food, Beverage & Tobacco": "Conso. de base",
    "Personal Care, Drug & Grocery Stores": "Conso. de base", "Retail": "Conso. de base",
    "Consumer Products & Services": "Conso. discrétionnaire", "Travel & Leisure": "Conso. discrétionnaire",
    "Automobiles & Parts": "Conso. discrétionnaire", "Media": "Conso. discrétionnaire",
}
NAME_ALIAS = {
    "ASML HLDG": "ASML.AS", "SAP": "SAP.DE", "LVMH MOET HENNESSY": "MC.PA",
    "NESTLE": "NESN.SW", "NOVARTIS": "NOVN.SW", "ROCHE HLDG P": "ROG.SW",
    "TOTALENERGIES": "TTE.PA", "SIEMENS": "SIE.DE", "ALLIANZ": "ALV.DE",
    "NOVO NORDISK B": "NOVO-B.CO", "L'OREAL": "OR.PA", "SANOFI": "SAN.PA",
}

def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "", s).upper()
    return s or "X"

def title(name: str) -> str:
    return name.title()

rows = [l.strip().split("|") for l in RAW.read_text(encoding="utf-8").splitlines() if l.strip()]
assert len(rows) == 600, len(rows)

sample = {}
with SAMPLE.open(encoding="utf-8") as fh:
    for r in csv.DictReader(fh):
        sample[r["Ticker"]] = r

header = ["Societe", "Ticker", "Devise", "Secteur", "Pays", "Poids", "Capi", "Cours", "Objectif",
          "Achats", "Conserve", "Vente", "Analystes", "PER", "PERF", "ROE", "MargeOp", "MargeNette",
          "Croissance", "Dette", "Rendement", "Beta", "Perf12M", "PlusHaut52", "PlusBas52", "Volume"]

out = []
for name, supersector, country, weight in rows:
    devise, exch = COUNTRY.get(country, ("EUR", ""))
    ticker = NAME_ALIAS.get(name, f"{slug(name)}.{exch}" if exch else slug(name))
    s = sample.get(ticker)
    row = {h: "" for h in header}
    row.update({"Societe": title(name), "Ticker": ticker, "Devise": devise,
                "Secteur": SECTOR_FR.get(supersector, supersector), "Pays": country, "Poids": weight})
    if s:
        for h in header:
            if h in s:
                row[h] = s[h]
    out.append(row)

with OUT.open("w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=header)
    w.writeheader()
    w.writerows(out)
print(f"{OUT.name}: {len(out)} lignes, {sum(1 for r in out if r['Cours'])} avec cours")
