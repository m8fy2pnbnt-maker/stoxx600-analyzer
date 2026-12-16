"""Chargement et validation des données (CSV ou JSON).

Le chargeur accepte les en-têtes français du tableau source
(Cours, Objectif, Achats, ...) ainsi que des alias anglais courants,
et les métriques complémentaires (secteur, capi, PER forward, marges,
momentum 12 mois, fourchette 52 semaines, volume).
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Iterable

from .models import Stock


class ColumnMappingError(ValueError):
    pass


class DataValidationError(ValueError):
    pass


COLUMN_ALIASES: dict[str, list[str]] = {
    "societe": ["societe", "société", "name", "entreprise", "company", "nom"],
    "ticker": ["ticker", "symbole", "symbol", "code"],
    "devise": ["devise", "currency", "mnemo"],
    "secteur": ["secteur", "sector", "industrie", "industry", "gics"],
    "capi": ["capi", "capitalisation", "market cap", "marketcap", "cap boursière", "capitalisation boursière"],
    "cours": ["cours", "price", "cours actuel", "cloture", "close"],
    "objectif": ["objectif", "target", "objectif de cours", "cours cible", "price target"],
    "achats": ["achats", "achat", "buy", "strong buy + buy", "achat fort + achat"],
    "conserve": ["conserve", "conserver", "hold", "neutre", "neutral"],
    "vente": ["vente", "sell", "vendre"],
    "analystes": ["analystes", "analysts", "nb analystes", "nombre d'analystes", "analyst count"],
    "per": ["per", "pe", "p/e", "price/earnings", "ratio per", "per trailing"],
    "perf": ["perf", "per forward", "forward pe", "pe ntm", "perf ntm", "p/e forward"],
    "roe": ["roe", "return on equity", "rentabilite financiere", "rentabilité"],
    "marge_op": ["margeop", "marge op", "marge opérationnelle", "operating margin", "marge d'exploitation"],
    "marge_nette": ["margenette", "marge nette", "net margin", "profit margin", "marge bénéficiaire"],
    "croissance": ["croissance", "growth", "croissance bpa", "eps growth", "croissance eps"],
    "dette": ["dette", "debt", "dette nette / capi", "dette nette/capi", "levier", "gearing"],
    "rendement": ["rendement", "yield", "dividend yield", "rendement dividende"],
    "beta": ["beta", "bêta", "beta 5y"],
    "perf_12m": ["perf12m", "perf 12m", "perf 1 an", "performance 12 mois", "1y return", "12m performance"],
    "plus_haut_52": ["plushaut52", "plus haut 52", "plus haut 52 sem", "52w high", "52 week high", "plus haut 52 semaines"],
    "plus_bas_52": ["plusbas52", "plus bas 52", "plus bas 52 sem", "52w low", "52 week low", "plus bas 52 semaines"],
    "volume": ["volume", "volume moy", "volume moyen", "avg volume", "average volume", "volume quotidien"],
}

class _SkipRow(Exception):
    pass


REQUIRED_FIELDS = ["societe", "ticker", "cours", "objectif", "achats", "conserve", "vente"]
REQUIRED_FIELDS_PRICE_ONLY = ["societe", "ticker", "cours"]


def _normalize(header: str) -> str:
    return header.strip().lower().replace("’", "'").replace("  ", " ")


def build_mapping(headers: Iterable[str], price_only: bool = False, partial: bool = False) -> dict[str, str]:
    """Associe chaque champ interne à un en-tête de colonne trouvé."""
    normalized = {_normalize(h): h for h in headers}
    mapping: dict[str, str] = {}
    for field, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if _normalize(alias) in normalized:
                mapping[field] = normalized[_normalize(alias)]
                break
    required = REQUIRED_FIELDS_PRICE_ONLY if (price_only or partial) else REQUIRED_FIELDS
    missing = [f for f in required if f not in mapping]
    if missing:
        raise ColumnMappingError(
            f"Colonnes obligatoires manquantes : {missing}. "
            f"En-têtes lus : {list(headers)}"
        )
    return mapping


def _to_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    s = raw.strip().replace(",", ".").replace("%", "").replace(" ", "").replace("\u00a0", "")
    if s in ("", "-", "n/a", "na", "nd"):
        return None
    try:
        return float(s)
    except ValueError as exc:
        raise DataValidationError(f"Valeur numérique invalide : {raw!r}") from exc


def _to_int(raw: str | None) -> int:
    v = _to_float(raw)
    if v is None:
        return 0
    return int(round(v))


def _row_to_stock(row: dict, mapping: dict[str, str], line_no: int, price_only: bool = False, partial: bool = False) -> Stock:
    def get(field: str) -> str | None:
        col = mapping.get(field)
        if col is None:
            return None
        return row.get(col)

    societe = (get("societe") or "").strip()
    ticker = (get("ticker") or "").strip()
    if not societe or not ticker:
        raise DataValidationError(f"Ligne {line_no} : 'societe' et 'ticker' sont obligatoires")

    cours = _to_float(get("cours"))
    objectif = _to_float(get("objectif"))
    if cours is None or cours <= 0:
        if partial:
            raise _SkipRow(f"Ligne {line_no} ({ticker}) : pas de cours, ignorée en mode partial")
        raise DataValidationError(f"Ligne {line_no} ({ticker}) : 'cours' doit être un nombre > 0")
    if not (price_only or partial) and (objectif is None or objectif <= 0):
        raise DataValidationError(f"Ligne {line_no} ({ticker}) : 'objectif' doit être un nombre > 0")

    achats = _to_int(get("achats"))
    conserve = _to_int(get("conserve"))
    vente = _to_int(get("vente"))
    analystes = _to_int(get("analystes"))
    if analystes <= 0:
        analystes = achats + conserve + vente
    if achats + conserve + vente > analystes and analystes > 0:
        analystes = achats + conserve + vente

    return Stock(
        societe=societe,
        ticker=ticker,
        devise=(get("devise") or "EUR").strip().upper(),
        secteur=(get("secteur") or "").strip(),
        capi=_to_float(get("capi")),
        cours=cours,
        objectif=objectif,
        achats=achats,
        conserve=conserve,
        vente=vente,
        analystes=analystes,
        per=_to_float(get("per")),
        perf=_to_float(get("perf")),
        roe=_to_float(get("roe")),
        marge_op=_to_float(get("marge_op")),
        marge_nette=_to_float(get("marge_nette")),
        croissance=_to_float(get("croissance")),
        dette=_to_float(get("dette")),
        rendement=_to_float(get("rendement")),
        beta=_to_float(get("beta")),
        perf_12m=_to_float(get("perf_12m")),
        plus_haut_52=_to_float(get("plus_haut_52")),
        plus_bas_52=_to_float(get("plus_bas_52")),
        volume=_to_float(get("volume")),
    )


def load_csv(path: str | Path, skip_incomplete: bool = False, price_only: bool = False, partial: bool = False) -> tuple[list[Stock], int]:
    """Charge un CSV. Retourne (stocks, nb_lignes_ignorees).

    Avec skip_incomplete=True, les lignes sans cours/objectif (constituants
    pas encore collectés) sont ignorées au lieu de lever une erreur.
    """
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ColumnMappingError(f"{path} : fichier CSV vide")
        mapping = build_mapping(reader.fieldnames, price_only=price_only, partial=partial)
        stocks = []
        skipped = 0
        for i, row in enumerate(reader, start=2):
            if all((v or "").strip() == "" for v in row.values()):
                continue
            cours_col = mapping.get("cours")
            obj_col = mapping.get("objectif")
            if skip_incomplete and ((cours_col and not (row.get(cours_col) or "").strip())
                                    or (not (price_only or partial) and obj_col and not (row.get(obj_col) or "").strip())):
                skipped += 1
                continue
            try:
                stocks.append(_row_to_stock(row, mapping, i, price_only=price_only, partial=partial))
            except _SkipRow:
                skipped += 1
    if not stocks:
        raise DataValidationError(f"{path} : aucune ligne de données exploitable")
    return stocks, skipped


def load_json(path: str | Path, skip_incomplete: bool = False, price_only: bool = False, partial: bool = False) -> tuple[list[Stock], int]:
    path = Path(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload if isinstance(payload, list) else payload.get("stocks", [])
    if not isinstance(items, list) or not items:
        raise DataValidationError(f"{path} : liste 'stocks' vide ou absente")
    stocks = []
    skipped = 0
    for i, item in enumerate(items, start=1):
        mapping = build_mapping(item.keys(), price_only=price_only, partial=partial)
        row = {str(k): ("" if v is None else str(v)) for k, v in item.items()}
        cours_col = mapping.get("cours")
        obj_col = mapping.get("objectif")
        if skip_incomplete and ((cours_col and not (row.get(cours_col) or "").strip())
                                or (not (price_only or partial) and obj_col and not (row.get(obj_col) or "").strip())):
            skipped += 1
            continue
        stocks.append(_row_to_stock(row, mapping, i, price_only=price_only, partial=partial))
    return stocks, skipped


def load(path: str | Path, skip_incomplete: bool = False, price_only: bool = False, partial: bool = False) -> tuple[list[Stock], int]:
    path = Path(path)
    if path.suffix.lower() == ".json":
        return load_json(path, skip_incomplete=skip_incomplete, price_only=price_only, partial=partial)
    return load_csv(path, skip_incomplete=skip_incomplete, price_only=price_only, partial=partial)
