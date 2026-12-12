"""Collecte automatique des données pour les 600 constituants du STOXX Europe 600.

Architecture à fournisseurs enfichables (providers) :
  - `StooqQuoteProvider`   : cours, fourchette 52 semaines, perf 12 mois, volume
                             via l'API CSV gratuite de stooq.com (aucune clé requise).
  - `FundamentalsProvider` : interface pour les fondamentaux (PER, ROE, marges,
                             consensus analystes...) via une API avec clé
                             (Financial Modeling Prep, EODHD, etc.). Voir `FmpFundamentalsProvider`.
  - `collect()`            : orchestre la collecte sur tout l'univers et écrit le CSV.

En l'absence de réseau, `collect()` lève `NetworkUnavailableError` avec un message clair :
utilisez alors le fichier pré-collecté `data/stoxx600_full.csv`.
"""

from __future__ import annotations

import csv
import io
import time
import urllib.request
import urllib.error
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional


class NetworkUnavailableError(RuntimeError):
    pass


@dataclass
class QuoteData:
    cours: Optional[float] = None
    plus_haut_52: Optional[float] = None
    plus_bas_52: Optional[float] = None
    perf_12m: Optional[float] = None
    volume: Optional[float] = None


def _http_get(url: str, timeout: float = 15.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "stoxx600-analyzer/2.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError) as exc:
        raise NetworkUnavailableError(
            f"Accès réseau indisponible ({exc}). Lancez la collecte depuis une machine "
            f"connectée à Internet, ou utilisez le fichier pré-collecté data/stoxx600_full.csv."
        ) from exc


class StooqQuoteProvider:
    """Fournisseur de cours via stooq.com (CSV quotidien gratuit, sans clé).

    Retourne le dernier cours de clôture, la fourchette 52 semaines,
    la performance 12 mois et le volume moyen 30 jours.
    """

    BASE_URL = "https://stooq.com/q/d/l/?s={symbol}&i=d"

    def __init__(self, base_url: str = BASE_URL):
        self.base_url = base_url

    def fetch(self, ticker: str) -> QuoteData:
        text = _http_get(self.base_url.format(symbol=ticker.lower()))
        rows = list(csv.DictReader(io.StringIO(text)))
        rows = [r for r in rows if r.get("Close") not in (None, "", "N/D")]
        if not rows:
            raise NetworkUnavailableError(
                f"Aucune donnée de marché pour {ticker!r} (source stooq.com injoignable ou symbole inconnu)."
            )
        closes = [float(r["Close"]) for r in rows]
        highs = [float(r["High"]) for r in rows if r.get("High") not in (None, "", "N/D")]
        lows = [float(r["Low"]) for r in rows if r.get("Low") not in (None, "", "N/D")]
        vols = [float(r["Volume"]) for r in rows if r.get("Volume") not in (None, "", "N/D")]
        last = rows[-1]
        cours = float(last["Close"])
        year = rows[-260:] if len(rows) >= 260 else rows
        y_high = max(float(r["High"]) for r in year if r.get("High") not in (None, "", "N/D"))
        y_low = min(float(r["Low"]) for r in year if r.get("Low") not in (None, "", "N/D"))
        first_year = float(year[0]["Open"] or year[0]["Close"])
        perf = (cours - first_year) / first_year * 100.0 if first_year else None
        vol30 = sum(float(r["Volume"]) for r in rows[-30:] if r.get("Volume") not in (None, "", "N/D")) / min(30, len(rows))
        return QuoteData(
            cours=cours,
            plus_haut_52=y_high if highs else None,
            plus_bas_52=y_low if lows else None,
            perf_12m=round(perf, 2) if perf is not None else None,
            volume=round(vol30) if vols else None,
        )


class YahooChartProvider:
    """Fournisseur de secours via l'API chart de Yahoo Finance (sans clé).

    Accepte les mêmes symboles que le fichier constituants (ex. ASML.AS, NESN.SW,
    NOVO-B.CO). Retourne le dernier cours, la fourchette 52 semaines, la performance
    12 mois et le volume moyen 30 jours.
    """

    URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?range=1y&interval=1d")

    def __init__(self, base_url: str = URL):
        self.base_url = base_url

    def fetch(self, ticker: str) -> QuoteData:
        import json
        payload = json.loads(_http_get(self.base_url.format(symbol=ticker)))
        result = (payload.get("chart") or {}).get("result") or []
        if not result:
            raise NetworkUnavailableError(f"pas de données Yahoo pour {ticker!r}")
        r = result[0]
        closes = [c for c in (r.get("indicators", {}).get("quote", [{}])[0].get("close") or []) if c]
        highs = [h for h in (r.get("indicators", {}).get("quote", [{}])[0].get("high") or []) if h]
        lows = [l for l in (r.get("indicators", {}).get("quote", [{}])[0].get("low") or []) if l]
        vols = [v for v in (r.get("indicators", {}).get("quote", [{}])[0].get("volume") or []) if v]
        if not closes:
            raise NetworkUnavailableError(f"pas de cours Yahoo pour {ticker!r}")
        cours = closes[-1]
        window = closes[-260:] if len(closes) >= 260 else closes
        whighs = highs[-260:] if len(highs) >= 260 else highs
        wlows = lows[-260:] if len(lows) >= 260 else lows
        first = window[0]
        perf = (cours - first) / first * 100.0 if first else None
        vol30 = sum(vols[-30:]) / min(30, len(vols)) if vols else None
        return QuoteData(
            cours=cours,
            plus_haut_52=max(whighs) if whighs else None,
            plus_bas_52=min(wlows) if wlows else None,
            perf_12m=round(perf, 2) if perf is not None else None,
            volume=round(vol30) if vol30 else None,
        )


class FundamentalsProvider:
    """Interface pour les fondamentaux (à brancher sur une API avec clé).

    Implémentation concrète à fournir selon l'API choisie, ex. Financial Modeling Prep :
        https://financialmodelingprep.com/api/v3/quote/{ticker}?apikey=...
        https://financialmodelingprep.com/api/v3/ratios-ttm/{ticker}?apikey=...
    """

    def fetch(self, ticker: str) -> dict:
        raise NotImplementedError


class FmpFundamentalsProvider(FundamentalsProvider):
    """Exemple de fournisseur de fondamentaux via Financial Modeling Prep (clé API requise).

    Variables d'environnement : FMP_API_KEY.
    """

    QUOTE_URL = "https://financialmodelingprep.com/api/v3/quote/{symbol}?apikey={key}"
    RATIOS_URL = "https://financialmodelingprep.com/api/v3/ratios-ttm/{symbol}?apikey={key}"

    def __init__(self, api_key: str):
        self.api_key = api_key

    def fetch(self, ticker: str) -> dict:
        import json
        sym = ticker.split(".")[0]
        quote = json.loads(_http_get(self.QUOTE_URL.format(symbol=sym, key=self.api_key)))
        ratios = json.loads(_http_get(self.RATIOS_URL.format(symbol=sym, key=self.api_key)))
        if not quote or not ratios:
            return {}
        q, r = quote[0], ratios[0]
        return {
            "objectif": q.get("priceAvg"),
            "per": q.get("pe"),
            "roe": (r.get("returnOnEquityTTM") or 0) * 100,
            "marge_op": (r.get("operatingProfitMarginTTM") or 0) * 100,
            "marge_nette": (r.get("netProfitMarginTTM") or 0) * 100,
            "croissance": (r.get("epsgrowthTTM") or 0) * 100,
            "rendement": (r.get("dividendYieldTTM") or 0) * 100,
            "beta": q.get("beta"),
        }


@dataclass
class CollectReport:
    total: int = 0
    collected: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list = field(default_factory=list)


def collect(constituents_path: str | Path,
            out_path: str | Path,
            quote_provider=None,
            fundamentals_provider: Optional[FundamentalsProvider] = None,
            limit: Optional[int] = None,
            delay: float = 0.2,
            providers: Optional[list] = None) -> CollectReport:
    """Collecte les données pour tous les constituants et écrit le CSV fusionné.

    - constituents_path : CSV avec au minimum Societe, Ticker, Devise, Secteur
    - out_path          : CSV de sortie (mêmes colonnes + métriques collectées)
    - quote_provider    : fournisseur principal (stoq par défaut)
    - providers         : liste de fournisseurs essayés dans l'ordre jusqu'à succès
                          (par défaut : Yahoo Finance puis stooq)
    - limit             : limite le nombre de valeurs (utile pour un test)
    - delay             : pause entre deux requêtes (politesse envers la source)
    """
    constituents_path = Path(constituents_path)
    out_path = Path(out_path)
    if providers is None:
        providers = [quote_provider] if quote_provider else [YahooChartProvider(), StooqQuoteProvider()]

    with constituents_path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        base_fields = reader.fieldnames or []
        base_rows = list(reader)

    report = CollectReport(total=len(base_rows))
    extra_fields = ["Cours", "PlusHaut52", "PlusBas52", "Perf12M", "Volume",
                    "Objectif", "Achats", "Conserve", "Vente", "Analystes",
                    "PER", "PERF", "ROE", "MargeOp", "MargeNette", "Croissance",
                    "Dette", "Rendement", "Beta", "Capi"]
    fields = list(dict.fromkeys(list(base_fields) + extra_fields))

    rows = base_rows[:limit] if limit else base_rows
    report.total = len(rows)
    network_failures = 0
    for row in rows:
        ticker = (row.get("Ticker") or "").strip()
        if not ticker:
            report.skipped += 1
            continue
        try:
            q = None
            last_err = None
            for provider in providers:
                try:
                    q = provider.fetch(ticker)
                    if q.cours is not None:
                        break
                except NetworkUnavailableError as exc:
                    last_err = exc
                    q = None
            if q is None or q.cours is None:
                raise last_err or NetworkUnavailableError(f"pas de cours pour {ticker}")
            row["Cours"] = q.cours
            row["PlusHaut52"] = q.plus_haut_52 or row.get("PlusHaut52", "")
            row["PlusBas52"] = q.plus_bas_52 or row.get("PlusBas52", "")
            row["Perf12M"] = q.perf_12m if q.perf_12m is not None else row.get("Perf12M", "")
            row["Volume"] = q.volume if q.volume else row.get("Volume", "")
            if fundamentals_provider is not None:
                f = fundamentals_provider.fetch(ticker)
                for k, v in f.items():
                    if v is not None and (row.get(k) in (None, "")):
                        row[k] = v
            report.collected += 1
            network_failures = 0
        except NetworkUnavailableError as exc:
            network_failures += 1
            if network_failures >= 3 and report.collected == 0:
                raise
            report.failed += 1
            report.errors.append(f"{ticker}: {exc}")
        except Exception as exc:  # valeur indisponible côté source
            report.failed += 1
            report.errors.append(f"{ticker}: {exc}")
        if delay:
            time.sleep(delay)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return report


def universe_coverage(path: str | Path) -> dict:
    """Statistiques de couverture de l'univers (sans exiger de cours)."""
    from collections import Counter
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    sectors = Counter(r.get("Secteur") or "?" for r in rows)
    countries = Counter(r.get("Pays") or "?" for r in rows)
    with_price = sum(1 for r in rows if (r.get("Cours") or "").strip())
    with_consensus = sum(1 for r in rows if (r.get("Analystes") or "").strip())
    weights = sorted(((float(r.get("Poids") or 0), r.get("Societe", "?")) for r in rows), reverse=True)
    return {
        "total": len(rows),
        "avec_cours": with_price,
        "avec_consensus": with_consensus,
        "secteurs": dict(sectors.most_common()),
        "pays": dict(countries.most_common()),
        "top10_poids": weights[:10],
    }
