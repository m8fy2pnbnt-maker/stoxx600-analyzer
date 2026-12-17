#!/usr/bin/env python3
"""Collecte des fondamentaux STOXX 600 via Financial Modeling Prep (FMP).

Clé API requise : variable d'environnement FMP_API_KEY
(gratuite sur https://site.financialmodelingprep.com/developer/docs — créer un compte).

Endpoints utilisés (tier gratuit) :
  - /api/v3/quote/{symbol}              : cours, capi, PER, bêta, volume moyen
  - /api/v3/price-target/{symbol}       : objectif de cours moyen (si disponible)
  - /api/v3/ratios-ttm/{symbol}         : PER forward, ROE, marges, croissance BPA, rendement
  - /api/v3/balance-sheet-statement/    : dette nette -> Dette nette / capi %
  - /api/v3/rating/{symbol}             : consensus -> Achats/Conserve/Vente (approx.)

Usage :
  python tools/collect_fmp.py --api-key XXX --limit 20 --delay 1.0
  python tools/collect_fmp.py            # collecte les 600 (long)

Le fichier de sortie est sauvegardé (.bak) et un contrôle d'intégrité est fait,
comme pour la collecte de prix (stoxx600 collect).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from stoxx600.fetcher import _alias_for, merge_base, _check_integrity  # noqa: E402

BASE = "https://financialmodelingprep.com/stable"
V3 = "https://financialmodelingprep.com/api/v3"
EODHD = "https://eodhd.com/api"

# suffixes Yahoo -> codes d'échange EODHD (XETRA pour .DE, etc.)
EODHD_SUFFIX = {"DE": "XETR", "PA": "PA", "AS": "AS", "MI": "MI", "MC": "MC", "L": "L",
                "SW": "SW", "CO": "CO", "ST": "ST", "HE": "HE", "OL": "OL", "VI": "VI",
                "BR": "BR", "LS": "LS", "IR": "IR", "WA": "WA", "US": "US"}


def eodhd_symbol(sym: str) -> str:
    if "." in sym:
        base, exch = sym.rsplit(".", 1)
        return f"{base}.{EODHD_SUFFIX.get(exch.upper(), exch.upper())}"
    return sym


def eodhd_call(path: str, token: str, params: str = "") -> dict:
    url = f"{EODHD}/{path}?api_token={token}&fmt=json{params}"
    return http_json(url)


def fetch_eodhd(symbol: str, token: str, days: int = 400) -> dict:
    """Provider EODHD (Fundamentals Data Feed 59,99 EUR/mo) : prix EOD + fondamentaux.
    Endpoints : /eod/{sym} (prix) et /fundamentals/{sym} (ratios)."""
    import datetime as _dt
    sym = eodhd_symbol(symbol)
    out = {}
    today = _dt.date.today()
    frm = (today - _dt.timedelta(days=days)).isoformat()
    try:
        hist = eodhd_call(f"eod/{sym}", token, f"&from={frm}&to={today.isoformat()}&period=d")
        if hist:
            hist = sorted(hist, key=lambda r: r.get("date", ""))
            closes = [r for r in hist if r.get("close")]
            if closes:
                last = closes[-1]
                year = closes[-252:] if len(closes) >= 252 else closes
                vols = [r.get("volume", 0) for r in closes[-30:]]
                out["Cours"] = last.get("close")
                out["PlusHaut52"] = max(r.get("high", 0) for r in year)
                out["PlusBas52"] = min(r.get("low", float("inf")) for r in year)
                if vols:
                    out["Volume"] = round(sum(vols) / len(vols))
                if len(closes) > 1:
                    out["Perf12M"] = round((last["close"] / closes[0]["close"] - 1) * 100, 2)
    except RuntimeError:
        pass
    try:
        fund = eodhd_call(f"fundamentals/{sym}", token)
        hl = fund.get("Highlights", {}) if isinstance(fund, dict) else {}
        gen = fund.get("General", {}) if isinstance(fund, dict) else {}
        if hl.get("MarketCapitalization"):
            out["Capi"] = round(hl["MarketCapitalization"] / 1e6, 1)
        if hl.get("PERatio"):
            out["PER"] = round(hl["PERatio"], 1)
        roe = hl.get("ReturnOnEquityTTM") or hl.get("ReturnOnEquity")
        if roe:
            out["ROE"] = round(roe * 100, 1)
        if hl.get("DividendYield"):
            out["Rendement"] = round(hl["DividendYield"] * 100, 2)
        if gen.get("Beta"):
            out["Beta"] = round(gen["Beta"], 2)
        bs = ((fund.get("Financials", {}) or {}).get("Balance_Sheet", {}) or {}).get("yearly", {})
        if bs:
            latest = bs[max(bs)] if bs else {}
            debt = latest.get("totalDebt") or 0
            cash = latest.get("cashAndCashEquivalents") or 0
            eq = latest.get("totalStockholderEquity") or 0
            if eq:
                out["Dette"] = round((debt - cash) / eq * 100, 1)
    except RuntimeError:
        pass
    return {k: v for k, v in out.items() if v is not None}


def fmp_call(ep: str, sym: str, api_key: str, extra: str = "", v3_ep: str | None = None):
    """Appelle un endpoint FMP : /stable/ d'abord, repli /api/v3/ si HTTP 402
    (le tier gratuit couvre /api/v3/ pour les marchés globaux)."""
    try:
        return http_json(f"{BASE}/{ep}?symbol={sym}{extra}&apikey={api_key}")
    except RuntimeError as exc:
        if "402" in str(exc):
            extra_q = extra.lstrip("&")
            sep = "&" if extra_q else ""
            try:
                return http_json(f"{V3}/{v3_ep or ep}/{sym}?{extra_q}{sep}apikey={api_key}")
            except RuntimeError as exc2:
                if "403" in str(exc2) or "402" in str(exc2):
                    raise RuntimeError(
                        f"endpoint payant requis hors US (stable: 402, v3: 403) — "
                        f"plan FMP payant nécessaire pour {sym}") from exc2
                raise
        raise


def http_json(url: str, timeout: float = 20.0):
    req = urllib.request.Request(url, headers={"User-Agent": "stoxx600-analyzer/3.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"HTTP {exc.code} sur {url.split('?')[0]} : {body}") from exc


def search_symbol(query: str, api_key: str) -> str | None:
    """Recherche de symbole FMP (stable/search-symbol) : retourne le 1er symbole trouvé."""
    try:
        res = http_json(f"{BASE}/search-symbol?query={query}&apikey={api_key}")
        if res:
            return res[0].get("symbol")
    except Exception:
        pass
    return None


def fetch_eod_history(symbol: str, api_key: str, days: int = 400) -> dict:
    """Historique de prix EOD (inclus en Basic, couverture globale) : /stable/eod.
    En déduit Cours, PlusHaut52, PlusBas52, Perf12M, Volume moyen 30 j."""
    import datetime as _dt
    today = _dt.date.today()
    frm = (today - _dt.timedelta(days=days)).isoformat()
    hist = fmp_call("historical-price-eod/full", symbol, api_key,
                   extra=f"&from={frm}&to={today.isoformat()}", v3_ep="historical-price-full")
    if not hist:
        return {}
    hist = sorted(hist, key=lambda r: r.get("date", ""))
    closes = [r for r in hist if r.get("close")]
    if not closes:
        return {}
    last = closes[-1]
    year = closes[-252:] if len(closes) >= 252 else closes
    vols = [r.get("volume", 0) for r in closes[-30:]]
    out = {
        "Cours": last.get("close"),
        "PlusHaut52": max(r.get("high", 0) for r in year),
        "PlusBas52": min(r.get("low", float("inf")) for r in year),
        "Volume": round(sum(vols) / len(vols)) if vols else None,
    }
    if len(closes) > 1:
        out["Perf12M"] = round((last["close"] / closes[0]["close"] - 1) * 100, 2)
    return {k: v for k, v in out.items() if v is not None}


US_SUFFIXES = ("", ".US")


def fetch_fundamentals(symbol: str, api_key: str, plan: str = "basic") -> dict:
    out = {}
    sym = _alias_for(symbol)  # FMP attend le symbole complet avec suffixe (GSK.L, SAP.DE...)
    is_us = sym.split(".")[-1] in ("US", "") if "." in sym or True else True
    is_us = ("." not in sym) or sym.endswith(".US")
    basic_us_only = (plan == "basic")
    q = fmp_call("quote", sym, api_key)
    if not q or (isinstance(q, dict) and q.get("Error Message")):
        # repli : recherche de symbole par nom
        alt = search_symbol(symbol.split(".")[0], api_key)
        if alt and alt != sym:
            sym = alt
            q = fmp_call("quote", sym, api_key)
    if not q:
        raise RuntimeError(f"FMP: aucun quote pour {sym}")
    if isinstance(q, dict) and q.get("Error Message"):
        raise RuntimeError(f"FMP: {q['Error Message']}")
    q = q[0]
    out["Cours"] = q.get("price")
    out["Capi"] = round(q.get("marketCap", 0) / 1e6, 1) if q.get("marketCap") else None  # en M
    out["PER"] = q.get("pe")
    out["Beta"] = q.get("beta")
    out["Volume"] = q.get("avgVolume")
    if basic_us_only and not is_us:
        # Basic: fondamentaux (price-target, ratios, rating, balance-sheet) limités à ~87 symboles US
        return out
    try:
        pt = fmp_call("price-target", sym, api_key)
        if pt:
            out["Objectif"] = pt[0].get("priceTargetAverage") or pt[0].get("priceTargetMean")
    except Exception:
        pass  # endpoint parfois payant selon le plan
    try:
        r = fmp_call("ratios-ttm", sym, api_key)
        if r:
            r = r[0]
            out["PERF"] = r.get("peRatioTTM") and None  # placeholder, voir forward ci-dessous
            out["ROE"] = round((r.get("returnOnEquityTTM") or 0) * 100, 2)
            out["MargeOp"] = round((r.get("operatingProfitMarginTTM") or 0) * 100, 2)
            out["MargeNette"] = round((r.get("netProfitMarginTTM") or 0) * 100, 2)
            out["Croissance"] = round((r.get("epsgrowthTTM") or 0) * 100, 2)
            out["Rendement"] = round((r.get("dividendYieldTTM") or 0) * 100, 2)
            out["PERF"] = None
    except Exception:
        pass
    try:
        fwd = fmp_call("ratios", sym, api_key, extra="&period=annual")
        # PER forward approximé via quote forwardPE si dispo
        q2 = fmp_call("quote", sym, api_key)
        if q2:
            out["PERF"] = q2[0].get("forwardPE")
    except Exception:
        pass
    try:
        bs = fmp_call("balance-sheet-statement", sym, api_key, extra="&limit=1")
        if bs and out.get("Capi"):
            b = bs[0]
            net_debt = (b.get("totalDebt") or 0) - (b.get("cashAndCashEquivalents") or 0)
            out["Dette"] = round(net_debt / (out["Capi"] * 1e6) * 100, 2)  # % de la capi
    except Exception:
        pass
    try:
        rating = fmp_call("rating", sym, api_key)
        if rating:
            rt = rating[0].get("rating", "")
            # conversion approchée : 1 analyste = 1 avis
            if rt in ("Strong Buy", "Buy", "Outperform", "Overweight"):
                out["Achats"], out["Conserve"], out["Vente"] = 1, 0, 0
            elif rt in ("Hold", "Neutral", "Equal-Weight", "Sector Perform"):
                out["Achats"], out["Conserve"], out["Vente"] = 0, 1, 0
            elif rt in ("Sell", "Underperform", "Underweight", "Strong Sell"):
                out["Achats"], out["Conserve"], out["Vente"] = 0, 0, 1
            out["Analystes"] = 1
    except Exception:
        pass
    return {k: v for k, v in out.items() if v is not None}


def main() -> int:
    ap = argparse.ArgumentParser(description="Collecte des fondamentaux STOXX 600 via FMP")
    ap.add_argument("--api-key", default=os.environ.get("FMP_API_KEY", ""),
                    help="clé API FMP (ou variable FMP_API_KEY)")
    ap.add_argument("--key-file", default=None,
                    help="fichier chiffré (data/fmp_key.enc) contenant la clé ; la passphrase est demandée dans le terminal")
    ap.add_argument("--constituents", default=None,
                    help="liste des valeurs à collecter (défaut : data/stoxx600_collected.csv s'il existe, "
                         "sinon data/stoxx600_full.csv)")
    ap.add_argument("--out", default="data/stoxx600_collected.csv")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--delay", type=float, default=1.0, help="délai entre valeurs (s)")
    ap.add_argument("--source", choices=["fmp", "eodhd"], default="fmp",
                    help="fournisseur : fmp (défaut) ou eodhd (plan Fundamentals 59,99 EUR/mo, couverture Europe)")
    ap.add_argument("--plan", choices=["basic", "starter", "premium", "ultimate"], default="basic",
                    help="forfait FMP. basic (gratuit, 250 appels/j) : historique de prix EOD global, "
                         "fondamentaux limités à ~87 symboles US ; starter/premium/ultimate : toutes les requêtes")
    ap.add_argument("--only", default=None, help="tickers séparés par des virgules")
    args = ap.parse_args()
    if args.constituents is None:
        from pathlib import Path as _P
        args.constituents = ("data/stoxx600_collected.csv"
                             if _P("data/stoxx600_collected.csv").exists()
                             else "data/stoxx600_full.csv")
    if args.key_file:
        import getpass
        from stoxx600.secret_store import load_encrypted
        try:
            args.api_key = load_encrypted(args.key_file, getpass.getpass("Passphrase du fichier chiffré : "))
        except Exception as exc:
            print(f"Erreur déchiffrement de {args.key_file} : {exc}", file=sys.stderr)
            return 2
    if not args.api_key:
        print("Erreur : indiquez --api-key, --key-file, ou définissez FMP_API_KEY "
              "(compte gratuit sur financialmodelingprep.com).", file=sys.stderr)
        return 2

    if args.source == "eodhd":
        try:
            test = eodhd_call("eod/AAPL.US", args.api_key, "&period=d&limit=1")
            if test and isinstance(test, list):
                print("Clé EODHD valide (test OK sur eodhd.com).")
            else:
                print(f"Réponse EODHD inattendue : {test}", file=sys.stderr)
                return 2
        except RuntimeError as exc:
            print(f"{exc}", file=sys.stderr)
            print("Clé EODHD invalide/révoquée ou plan insuffisant (Fundamentals Data Feed requis).", file=sys.stderr)
            return 2
    else:
        for base in (BASE, "https://financialmodelingprep.com/api/v3"):
            try:
                test = http_json(f"{base}/quote?symbol=AAPL&apikey={args.api_key}" if base.endswith("stable")
                                 else f"{base}/quote/AAPL?apikey={args.api_key}")
                if test and not (isinstance(test, dict) and test.get("Error Message")):
                    print(f"Clé FMP valide (test OK sur {base}).")
                    break
                print(f"Réponse FMP sur {base} : {test}", file=sys.stderr)
            except RuntimeError as exc:
                print(f"{exc}", file=sys.stderr)
        else:
            print("Échec de validation de la clé FMP sur /stable/ et /api/v3/ — "
                  "clé invalide/révoquée ou quota dépassé. Révoquez l'ancienne clé et créez-en une nouvelle.",
                  file=sys.stderr)
            return 2

    src = merge_base(args.constituents, args.out) if Path(args.out).exists() else args.constituents
    with open(src, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    extra = ["Objectif", "Achats", "Conserve", "Vente", "Analystes", "PER", "PERF",
             "ROE", "MargeOp", "MargeNette", "Croissance", "Dette", "Rendement",
             "Beta", "Capi", "Cours", "Volume"]
    fields = list(dict.fromkeys(fields + extra))
    if args.limit:
        rows = rows[:args.limit]
    only = {t.strip().upper() for t in args.only.split(",")} if args.only else None

    prev = {r.get("Ticker", ""): dict(r) for r in rows if r.get("Ticker")}
    out_path = Path(args.out)
    if out_path.exists():
        import shutil
        shutil.copy2(out_path, str(out_path) + ".bak")
        print(f"Sauvegarde : {out_path}.bak")

    done = ok = fail = payant = 0
    touched = set()
    for row in rows:
        ticker = (row.get("Ticker") or "").strip()
        done += 1
        if not ticker or (only and ticker.upper() not in only):
            continue
        try:
            if args.source == "eodhd":
                f = fetch_eodhd(ticker, args.api_key)
            else:
                f = fetch_eod_history(ticker, args.api_key)
                f.update({k: v for k, v in fetch_fundamentals(ticker, args.api_key, plan=args.plan).items() if v is not None})
            for k, v in f.items():
                if v is not None and (row.get(k) in (None, "")):
                    row[k] = v
            if f:
                ok += 1
                touched.add(ticker.upper())
            print(f"[{done}/{len(rows)}] {ticker:<26} {'ok' if f else 'rien'}", flush=True)
        except Exception as exc:
            msg = str(exc)
            if "plan FMP payant" in msg:
                payant += 1
                print(f"[{done}/{len(rows)}] {ticker:<26} plan payant requis (hors US gratuit)", flush=True)
            else:
                fail += 1
                print(f"[{done}/{len(rows)}] {ticker:<26} échec: {msg[:60]}", flush=True)
        if args.delay:
            time.sleep(args.delay)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    ok_int, missing = _check_integrity(prev, out_path, touched)
    print(f"Terminé : {ok} avec fondamentaux, {fail} échecs, {payant} nécessitent un plan payant -> {out_path}")
    print(f"Contrôle d'intégrité : {'OK' if ok_int else 'ÉCHEC ' + str(missing)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
