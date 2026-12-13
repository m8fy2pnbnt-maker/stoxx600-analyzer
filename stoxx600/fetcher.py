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
from datetime import datetime, timedelta, timezone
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


def _http_get(url: str, timeout: float = 20.0) -> str:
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

    name = "stooq.com"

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


YAHOO_ALIASES = {
    "ASTRAZENECA.L": "AZN.L", "AIRBUS.PA": "AIR.PA", "BASF.DE": "BAS.DE", "DEUTSCHETELEKOM.DE": "DTE.DE", "RIOTINTO.L": "RIO.L", "ABB.SW": "ABBN.SW", "ZURICHINSURANCEGROUP.SW": "ZURN.SW", "HSBC.L": "HSBA.L", "ROG.SW": "RHHBY", "SHELL.L": "SHEL.L", "UNILEVERPLC.L": "ULVR.L",
    "SCHNEIDERELECTRIC.PA": "SU.PA", "DIAGEO.L": "DGE.L", "AIRLIQUIDE.PA": "AI.PA",
    "RICHEMONT": "CFR.SW", "HERMESINTERNATIONAL.PA": "RMS.PA", "IBERDROLA.MC": "IBE.MC",
    "ESSILORLUXOTTICA.PA": "EL.PA", "AXA.PA": "CS.PA", "RECKITT BENCKISERGRP.L": "RKT.L",
    "BATS.L": "BATS.L", "BRITISHAMERICANTOBACCO.L": "BATS.L", "MERCEDES-BENZGROUP.DE": "MBG.DE",
    "BCO SANTANDER.MC": "SAN.MC", "BCOBILBAOVIZCAYAARGENTARIA.MC": "BBVA.MC",
    "SANTANDER.MC": "SAN.MC", "BBVA.MC": "BBVA.MC", "SAFRAN.PA": "SAF.PA",
    "VINCI.PA": "DG.PA", "BNPPARIBAS.PA": "BNP.PA", "RELXPLC.L": "REL.L",
    "PROSUS.AS": "PRX.AS", "ANHEUSER-BUSCHINBEV.BR": "ABI.BR", "MUENCHENERRUECK.DE": "MUV2.DE",
    "INGGRP.AS": "INGA.AS", "COMPASSGRP.L": "CPG.L", "NATIONALGRID.L": "NG.L",
    "LONDONSTOCKEXCHANGE.L": "LSEG.L", "INDUSTRIADEDISENOTEXTILSA.MC": "ITX.MC",
    "KERING.PA": "KER.PA", "UNICREDIT.MI": "UCG.MI", "ANGLOAMERICAN.L": "AAL.L",
    "STELLANTIS.MI": "STLA.MI", "CRH.IR": "CRH.L", "NORDEABANK.FI": "NDA-SE.ST",
    "LLOYDSBANKINGGRP.L": "LLOY.L", "DANONE.PA": "BN.PA", "ATLASCOPCOA.ST": "ATCO-A.ST",
    "BAESYSTEMS.L": "BA.L", "INVESTORB.ST": "INVE-B.ST", "FERRARI.MI": "RACE.MI",
    "FLUTTERENTERTAINMENT.IR": "FLTR.L", "DEUTSCHEBOERSE.DE": "DB1.DE", "DSV.CO": "DSV.CO",
    "EXPERIAN.L": "EXPN.L", "HOLCIM.SW": "HOLN.SW", "AMADEUSITGROUP.MC": "AMS.MC",
    "CAPGEMINI.PA": "CAP.PA", "STMICROELECTRONICS.MI": "STMPA.PA", "WOLTERSKLUWER.AS": "WKL.AS",
    "AHOLDDELHAIZE.AS": "AD.AS", "VOLVOB.ST": "VOLV-B.ST", "DASSAULTSYSTEMS.PA": "DSY.PA",
    "EQUINOR.OL": "EQNR.OL", "ADIDAS.DE": "ADS.DE", "SAINTGOBAIN.PA": "SGO.PA",
    "ASHTEADGRP.L": "AHT.L", "BARCLAYS.L": "BARC.L", "ENGIE.PA": "ENGI.PA",
    "VOLKSWAGENPREF.DE": "VOW3.DE", "VESTASWINDSYSTEMS.CO": "VWS.CO",
    "SWISSREINSURANCECOMPANY.SW": "SREN.SW", "HEINEKEN.AS": "HEIA.AS", "LEGRAND.PA": "LR.PA",
    "GIVAUDAN.SW": "GIVN.SW", "EVOLUTION.ST": "EVO.ST", "SCOTTISH&SOUTHERNENERGY.L": "SSE.L",
    "GENMAB.CO": "GMAB.CO", "E.ON.DE": "EOAN.DE", "HEXAGONB.ST": "HEXA-B.ST",
    "3IGROUPPLC.L": "III.L", "TESCO.L": "TSCO.L", "HALEON.L": "HLN.L", "MERCK.DE": "MRK.DE",
    "ASSAABLOY.SW": "ASSA-B.SW", "ORANGE.PA": "ORA.PA", "GENERALI.MI": "G.MI",
    "NOKIA.HE": "NOKIA.HE", "TELEFONICA.MC": "TEF.MC", "SAMPO.HE": "SAMPO.HE",
    "CELLNEX.MC": "CLNX.MC", "VODAFONEGRP.L": "VOD.L", "ARGENX.BR": "ARGX.BR",
    "SANDVIK.ST": "SAND.ST", "KONEB.HE": "KNEB.HE", "VEOLIA.PA": "VIE.PA",
    "MICHELIN.PA": "ML.PA", "DEUTSCHE BANK.DE": "DBK.DE", "STANDARDCHARTERED.L": "STAN.L",
    "RENTOKIL.L": "RTO.L", "SOCIETEGENERALE.PA": "GLE.PA", "REPSOL.MC": "REP.MC",
    "SKANDINAVISKAENSKILDABKA.ST": "SEB-A.ST", "ASMINTERNATIONAL.AS": "ASM.AS",
    "PUBLICIS.L": "PUB.PA", "PHILIPS.AS": "PHG.AS", "NESTE.HE": "NES1V.HE",
    "ORSTED.CO": "ORSTED.CO", "DSMFIRMENICH.AS": "DSFIR.AS", "SWISSLIFE.SW": "SLHN.SW",
    "GEBERIT.SW": "GEBN.SW", "STRAUMANN.SW": "STMN.SW", "NATWEST.L": "NWG.L",
    "LEGAL&GENERAL.L": "LGEN.L", "UPM.HE": "UPM.HE", "KBC.BR": "KBC.BR",
    "ERICSSONB.ST": "ERIC-B.ST", "EDENRED.PA": "EDEN.PA", "DAIMLERTRUCK.DE": "DTG.DE",
    "UMG.AS": "UMG.DE", "FERROVIAL.MC": "FER.MC", "KUEHNE+NAGEL.SW": "KNIN.SW",
    "CAIXABANK.MC": "CABK.MC", "DNBBANK.OL": "DNB.OL", "DANSKE.CO": "DANSKE.CO",
    "ROLLSROYCE.L": "RR.L", "SWEDBANK.ST": "SWED-A.ST", "SIEMENSHEALTHINEERS.DE": "SHL.DE",
    "SWISSCOM.SW": "SCMN.SW", "CARLSBERGB.CO": "CARLB.CO", "EQT.ST": "EQT.ST",
    "THALES.PA": "HO.PA", "COLOPLASTB.CO": "COLOB.CO", "NIBEINDUSTRIERB.ST": "NIBE-B.ST",
    "CREDITAGRICOLE.PA": "ACA.PA", "MONCLER.MI": "MONC.MI", "KERRYGRP.IR": "KRZ.IR",
    "SGS.SW": "SGSN.SW", "VONOVIA.DE": "VNA.DE", "PORSCHE.DE": "P911.DE",
    "CNHINDUSTRIAL.MI": "CNHI.MI", "AVIVA.L": "AV.L", "SMITH&NEPHEW.L": "SN.L",
    "SYMRISE.DE": "SY1.DE", "AKZONOBEL.AS": "AKZA.AS", "JULIUSBAER.SW": "BAER.SW",
    "SONOVA.SW": "SOON.SW", "SVENSKAHANDELSBANKENA.ST": "SHB-A.ST",
    "ARCELORMITTAL.LU": "MT.AS", "EDP.LS": "EDP.LS", "MTUAERO.DE": "MTX.DE",
    "INFORMA.L": "INM.L", "HENKELPREF.DE": "HEN3.DE", "BEIERSDORF.DE": "BEI.DE",
    "IHG.L": "IHG.L", "HANNOVERRUECK.DE": "HNR1.DE", "TERNA.MI": "TRN.MI",
    "RHEINMETALL.DE": "RHM.DE", "BTGRP.L": "BT-A.L", "BRENNTAG.DE": "BNR.DE",
    "EPIROCA.ST": "EPI-A.ST", "LINDT&SPRUENGLI.SW": "LISP.SW", "WPP.L": "WPP.L",
    "SIEMENSENERGY.DE": "ENR.DE", "COMMERZBANK.DE": "CBK.DE", "UCB.BR": "UCB.BR",
    "FRESENIUS.DE": "FRE.DE", "HEIDELBERG.MATERIALS.DE": "HDD.DE", "SAGEGRP.L": "SGE.L",
    "HALMA.L": "HAL.L", "ERSTEBANK.VI": "EBS.VI", "SNAM.MI": "SRG.MI",
    "BURBERRY.L": "BRBY.L", "KPN.AS": "KPN.AS", "VATGROUP.SW": "VATN.SW",
    "BANKOFIRELAND.BK.IR": "BIRG.IR", "PRYSMIAN.MI": "PRY.MI", "EIFFAGE.PA": "FGR.PA",
    "QIAGEN.DE": "QIA.DE", "ALFALAVEL.ST": "ALFA.ST", "RYANAIR.IR": "RY4C.IR",
    "SPIRAX.L": "SPX.L", "TELEPERFORMANCE.PA": "TEP.PA", "NOVOZYMES.CO": "NZYM-B.CO",
    "CARREFOUR.PA": "CA.PA", "HEINEKENHLDG.AS": "HEIN.AS", "KINGSPAN.IR": "KRX.IR",
    "NEXT.L": "NXT.L", "CRODA.L": "CRDA.L", "SIGGROUP.SW": "SIG.SW" ,
    "HENNES&MAURITZB.ST": "HEN3.DE", "SMURFITKAPPA.L": "SKG.L",
    "PORSCHEAUTOMOBIL.DE": "P911.DE", "SARTORIUS.DE": "SRT.DE", "PKNORLEN.WA": "PKN.WA",
    "FRESENIUSMEDICAL.DE": "FME.DE", "NNGROUP.AS": "NN.AS", "SODEXO.PA": "SW.PA",
    "SCHINDLERP.SW": "SCHN.SW", "NORSKHYDRO.OL": "NHY.OL", "BOUYGUES.PA": "EN.PA",
    "ENTAIN.L": "ENT.L", "LOGITECH.SW": "LOGN.SW", "INTERTEK.L": "ITRK.L",
    "UNITEDUTILITIES.L": "UU.L", "EXOR.AS": "EXOR.AS", "CENTRICA.L": "CNA.L",
    "WHITBREAD.L": "WTB.L", "WORLDLINE.PA": "WLN.PA", "COVESTRO.DE": "1COV.DE",
    "SEVERNTRENT.L": "SVT.L", "MELROSE.L": "MRO.L", "BESEMICONDUCTOR.AS": "BESI.AS",
    "EUROFINSSCIENTIFIC.PA": "ERF.PA", "ASSOCIATEDBRITISHFOODS.L": "ABF.L",
    "APMOLLER-MAERSKB.CO": "MAERSK-B.CO", "SWATCH.SW": "UHR.SW", "BOLIDEN.ST": "BOL.ST",
    "CONTINENTAL.DE": "CON.DE", "FINECOBANK.MI": "FBK.MI", "IMCD.AS": "IMCD.AS",
    "ELISA.HE": "ELISA.HE", "ALSTOM.PA": "ALO.PA", "RENAULT.PA": "RNO.PA",
    "SOLVAY.BR": "SOLB.BR", "TRYG.CO": "TRYG.CO", "AEGON.AS": "AGN.AS",
    "BUREAUVERITAS.PA": "BVI.PA", "MOWI.OL": "MOWI.OL", "STORAENSOR.ST": "STERV-B.ST",
    "DELIVERYHERO.DE": "DHR.DE", "STJAMES'SPLACE.L": "STJ.L", "METSO.HE": "METSO.HE",
    "ADMIRALGRP.L": "ADM.L", "JERONIMOMARTINS.LS": "JMT.LS", "ANTOFAGASTA.L": "ANTO.L",
    "CHRHANSEN.CO": "CHR.CO", "SMITHS.L": "SMIN.L", "AUTOTRADERGROUP.L": "AUTO.L",
    "PEARSON.L": "PSON.L", "AKERBP.OL": "AKRBP.OL", "PANDORA.CO": "PNDORA.CO",
    "ACS.MC": "ACS.MC", "PKOBANK.WA": "PKO.WA", "SVENSKACELLULOSA B.ST": "SCA-B.ST",
}



def _alias_for(ticker: str) -> str:
    """Retourne le symbole Yahoo associé à un ticker du fichier constituants.

    Essaie la correspondance exacte, puis par normalisation (alphanumérique,
    insensible à la casse et aux suffixes de place) pour les noms multi-mots.
    """
    import re
    t = ticker.upper()
    if t in YAHOO_ALIASES:
        return YAHOO_ALIASES[t]
    alnum = re.sub(r"[^A-Z0-9]", "", t)
    stem = re.sub(r"[^A-Z0-9]", "", t.split(".")[0])
    for k, v in YAHOO_ALIASES.items():
        kn = re.sub(r"[^A-Z0-9]", "", k.upper())
        if kn == alnum or kn == stem:
            return v
    for k, v in YAHOO_ALIASES.items():
        kn = re.sub(r"[^A-Z0-9]", "", k.upper())
        if len(kn) >= 4 and (kn in alnum or alnum in kn):
            return v
    return ticker


class YahooChartProvider:
    name = "Yahoo Finance"
    """Fournisseur de secours via l'API chart de Yahoo Finance (sans clé).

    Accepte les mêmes symboles que le fichier constituants (ex. ASML.AS, NESN.SW,
    NOVO-B.CO), avec table d'alias pour les cas où le slug diffère du symbole Yahoo
    (ex. ASTRAZENECA.L -> AZN.L). Retourne le dernier cours, la fourchette 52
    semaines, la performance 12 mois et le volume moyen 30 jours.
    """

    URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?range=1y&interval=1d")

    def __init__(self, base_url: str = URL):
        self.base_url = base_url

    def fetch(self, ticker: str) -> QuoteData:
        import json
        symbol = _alias_for(ticker)
        payload = json.loads(_http_get(self.base_url.format(symbol=symbol)))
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


PRIORITY_TOP20 = [
    "NESN.SW", "ASML.AS", "NOVO-B.CO", "MC.PA", "ASTRAZENECA.L", "ROG.SW",
    "NOVN.SW", "SHELL.L", "HSBC.L", "TTE.PA", "SAP.DE", "UNILEVERPLC.L",
    "SIE.DE", "SAN.PA", "BP.L", "OR.PA", "SCHNEIDERELECTRIC.PA", "DIAGEO.L",
    "AIRLIQUIDE.PA", "ALV.DE",
]


@dataclass
class CollectReport:
    total: int = 0
    collected: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list = field(default_factory=list)
    sources: set = field(default_factory=set)
    backup: Optional[str] = None
    integrity_ok: Optional[bool] = None
    integrity_missing: list = field(default_factory=list)



def _fetch_parallel(providers: list, ticker: str, timeout: float = 25.0):
    """Interroge tous les fournisseurs en parallèle, retourne (QuoteData, nom_source)
    de la première source qui répond avec un cours (les autres requêtes sont annulées)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    ex = ThreadPoolExecutor(max_workers=max(1, len(providers)))
    try:
        futures = {ex.submit(p.fetch, ticker): p for p in providers}
        try:
            for fut in as_completed(futures, timeout=timeout):
                provider = futures[fut]
                try:
                    q = fut.result()
                    if q.cours is not None:
                        return q, getattr(provider, "name", provider.__class__.__name__)
                except Exception:
                    continue
        except TimeoutError:
            pass
        return None, None
    finally:
        ex.shutdown(wait=False, cancel_futures=True)  # ne bloque pas sur les requêtes lentes



def merge_base(constituents_path: str | Path, collected_path: str | Path) -> str:
    """Fusionne le fichier constituants (600 lignes) et le fichier déjà collecté :
    les lignes collectées (avec leurs données + DateCollecte) priment, les autres
    viennent des constituants. Écrit le résultat dans un fichier temporaire et
    retourne son chemin."""
    import tempfile
    cpath, opath = Path(constituents_path), Path(collected_path)
    with cpath.open(newline="", encoding="utf-8-sig") as fh:
        r = csv.DictReader(fh)
        fields = list(r.fieldnames or [])
        rows = list(r)
    by_ticker = {row.get("Ticker", ""): row for row in rows}
    if opath.exists():
        with opath.open(newline="", encoding="utf-8-sig") as fh:
            r = csv.DictReader(fh)
            fields = list(dict.fromkeys(fields + list(r.fieldnames or [])))
            for row in r:
                t = row.get("Ticker", "")
                if t:
                    by_ticker[t] = row  # la version collectée prime
    tmp = tempfile.NamedTemporaryFile("w", delete=False, newline="",
                                      encoding="utf-8", suffix="_merged.csv")
    w = csv.DictWriter(tmp, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    w.writerows(by_ticker.values())
    tmp.close()
    return tmp.name


def collect(constituents_path: str | Path,
            out_path: str | Path,
            quote_provider=None,
            fundamentals_provider: Optional[FundamentalsProvider] = None,
            limit: Optional[int] = None,
            delay: float = 0.5,
            providers: Optional[list] = None,
            progress=None,
            max_age_days: int = 10,
            force: bool = False,
            today: Optional[str] = None,
            priority: Optional[list] = None,
            backup: bool = True,
            only: Optional[set] = None) -> CollectReport:
    """Collecte les données pour tous les constituants et écrit le CSV fusionné.

    - constituents_path : CSV avec au minimum Societe, Ticker, Devise, Secteur
    - out_path          : CSV de sortie (mêmes colonnes + métriques collectées)
    - quote_provider    : fournisseur principal (stoq par défaut)
    - providers         : liste de fournisseurs essayés dans l'ordre jusqu'à succès
                          (par défaut : Yahoo Finance puis stooq)
    - limit             : limite le nombre de valeurs (utile pour un test)
    - delay             : pause entre deux requêtes (politesse envers la source)
    - progress          : callback optionnel appelé après chaque valeur :
                          progress(done, total, ticker, statut) où statut est
                          "ok", "échec", "ignoré" ou "à jour"
    - max_age_days      : âge maximal des données conservées sans re-collecte
                          (colonne DateCollecte, format AAAA-MM-JJ) ; défaut 10 jours
    - force             : si True, re-collecte même les données récentes
    - today             : date du jour (AAAA-MM-JJ) pour les tests ; défaut : aujourd'hui
    - priority          : tickers à collecter EN PRIORITÉ (dans l'ordre), ex. PRIORITY_TOP20
    - backup            : si True, copie le fichier de sortie existant vers '<out>.bak'
                          avant toute modification, puis vérifie en fin de collecte
                          qu'aucune information connue n'a été perdue (integrity_*)
    - only              : si renseigné, seules ces valeurs (set de tickers) sont
                          re-collectées ; les autres lignes du fichier sont conservées
                          telles quelles (statut 'conservée')
    """
    constituents_path = Path(constituents_path)
    out_path = Path(out_path)
    if backup and out_path.exists():
        import shutil
        bak = str(out_path) + ".bak"
        shutil.copy2(out_path, bak)
        report_backup = bak
    else:
        report_backup = None
    if providers is None:
        providers = [quote_provider] if quote_provider else [YahooChartProvider(), StooqQuoteProvider()]

    with constituents_path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        base_fields = reader.fieldnames or []
        base_rows = list(reader)

    report = CollectReport(total=len(base_rows))
    extra_fields = ["DateCollecte", "Cours", "PlusHaut52", "PlusBas52", "Perf12M", "Volume",
                    "Objectif", "Achats", "Conserve", "Vente", "Analystes",
                    "PER", "PERF", "ROE", "MargeOp", "MargeNette", "Croissance",
                    "Dette", "Rendement", "Beta", "Capi"]
    fields = list(dict.fromkeys(list(base_fields) + extra_fields))

    if today is None:
        today = datetime.now(timezone.utc).date().isoformat()
    today_date = datetime.strptime(today, "%Y-%m-%d").date()
    max_age = timedelta(days=max_age_days)

    rows = base_rows[:limit] if limit else base_rows
    if priority:
        prio = [t.upper() for t in priority]
        rows = sorted(rows, key=lambda r: (prio.index(r.get("Ticker", "").upper())
                                           if r.get("Ticker", "").upper() in prio else len(prio)))
    report.total = len(rows)
    prev_rows = {r.get("Ticker", ""): dict(r) for r in rows if r.get("Ticker")}
    network_failures = 0
    done = 0
    touched = set()
    for row in rows:
        ticker = (row.get("Ticker") or "").strip()
        if not ticker:
            report.skipped += 1
            done += 1
            if progress:
                progress(done, report.total, "(sans ticker)", "ignoré")
            continue
        if only is not None and ticker.upper() not in only:
            report.skipped += 1
            done += 1
            if progress:
                progress(done, report.total, ticker, "conservée")
            continue
        date_col = (row.get("DateCollecte") or "").strip()
        if not force and date_col:
            try:
                collected_on = datetime.strptime(date_col, "%Y-%m-%d").date()
                if today_date - collected_on <= max_age:
                    report.skipped += 1
                    done += 1
                    if progress:
                        progress(done, report.total, ticker, "à jour")
                    continue
            except ValueError:
                pass  # date illisible -> on re-collecte
        try:
            q = None
            source = None
            last_err = None
            for attempt in range(3):  # 2 ré tentatives en cas d'erreur transitoire
                q, source = _fetch_parallel(providers, ticker, timeout=20.0 + 5.0)
                if q is not None and q.cours is not None:
                    break
                last_err = last_err or NetworkUnavailableError("toutes les sources ont échoué")
                if attempt < 2 and delay:
                    time.sleep(delay * (2 ** (attempt + 1)))  # backoff exponentiel
            if q is None or q.cours is None:
                raise last_err or NetworkUnavailableError(f"pas de cours pour {ticker}")
            row["DateCollecte"] = today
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
            touched.add(ticker.upper())
            if source:
                report.sources.add(source)
            network_failures = 0
            status = f"ok ({source})" if source else "ok"
        except NetworkUnavailableError as exc:
            network_failures += 1
            if network_failures >= 3 and report.collected == 0:
                raise
            report.failed += 1
            report.errors.append(f"{ticker}: {exc}")
            status = "échec"
        except Exception as exc:  # valeur indisponible côté source
            report.failed += 1
            report.errors.append(f"{ticker}: {exc}")
            status = "échec"
        done += 1
        if progress:
            progress(done, report.total, ticker, status)
        if delay:
            time.sleep(delay)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    report.backup = report_backup
    report.integrity_ok, report.integrity_missing = _check_integrity(prev_rows, out_path, touched)
    return report


def _check_integrity(prev_rows: dict, out_path: Path, touched: set) -> tuple:
    """Vérifie que toutes les lignes connues avant la collecte et NON modifiées
    par celle-ci sont toujours présentes et identiques dans le fichier de sortie.
    Retourne (ok, liste des tickers perdus ou modifiés)."""
    with Path(out_path).open(newline="", encoding="utf-8-sig") as fh:
        new_rows = {r.get("Ticker", ""): r for r in csv.DictReader(fh)}
    missing = []
    for ticker, old in prev_rows.items():
        if ticker.upper() in touched:
            continue  # modifiée volontairement par la collecte
        new = new_rows.get(ticker)
        if new is None:
            missing.append(ticker)
            continue
        for k, v in old.items():
            if k and (new.get(k) or "") != (v or ""):
                missing.append(ticker)
                break
    return (len(missing) == 0), sorted(set(missing))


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
