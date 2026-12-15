"""Modèles de données pour l'analyseur STOXX Europe 600."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional


class Recommendation(Enum):
    ACHAT = "ACHAT"
    CONSERVER = "CONSERVER"
    VENTE = "VENTE"


@dataclass
class Stock:
    """Une valeur de l'indice STOXX Europe 600 et ses métriques.

    Colonnes du tableau source :
      Cours       : cours actuel (devise de cotation)
      Objectif    : objectif de cours moyen 12 mois des analystes
      Achats      : nombre d'analystes "Achat" (incl. "Achat fort")
      Conserve    : nombre d'analystes "Conserver"
      Vente       : nombre d'analystes "Vente"
      Analystes   : nombre total d'analystes couvrant la valeur
      PER         : ratio cours / BPA (trailing)
      ROE         : rentabilité des capitaux propres, en %
      Croissance  : croissance prévue du BPA, en %
      Dette       : dette nette / capitalisation boursière, en % (négatif = trésorerie nette)
      Rendement   : rendement du dividende, en %
      Beta        : bêta 5 ans mensuel

    Métriques complémentaires :
      Secteur     : secteur d'activité (ex. "Technologie", "Santé")
      Capi        : capitalisation boursière, en millions de la devise de cotation
      PERF        : PER forward (NTM)
      MargeOp     : marge opérationnelle, en %
      MargeNette  : marge nette, en %
      Perf12M     : performance du cours sur 12 mois, en %
      PlusHaut52  : plus haut 52 semaines (devise de cotation)
      PlusBas52   : plus bas 52 semaines (devise de cotation)
      Volume      : volume quotidien moyen (titres)
    """

    societe: str
    ticker: str
    devise: str = "EUR"
    secteur: str = ""
    capi: Optional[float] = None
    cours: float = 0.0
    objectif: float = 0.0
    achats: int = 0
    conserve: int = 0
    vente: int = 0
    analystes: int = 0
    per: Optional[float] = None
    perf: Optional[float] = None
    roe: Optional[float] = None
    marge_op: Optional[float] = None
    marge_nette: Optional[float] = None
    croissance: Optional[float] = None
    dette: Optional[float] = None
    rendement: Optional[float] = None
    beta: Optional[float] = None
    perf_12m: Optional[float] = None
    plus_haut_52: Optional[float] = None
    plus_bas_52: Optional[float] = None
    volume: Optional[float] = None

    @property
    def upside(self) -> Optional[float]:
        """Potentiel de hausse en % : (objectif - cours) / cours * 100."""
        if not self.cours or self.cours <= 0 or not self.objectif or self.objectif <= 0:
            return None
        return (self.objectif - self.cours) / self.cours * 100.0

    @property
    def consensus_ratio(self) -> Optional[float]:
        """Ratio de consensus dans [-1, 1] : (achats - vente) / analystes."""
        total = self.analystes or (self.achats + self.conserve + self.vente)
        if total <= 0:
            return None
        return (self.achats - self.vente) / total

    @property
    def dist_plus_haut(self) -> Optional[float]:
        """Distance au plus haut 52 semaines, en % (négatif = sous le plus haut)."""
        if not self.plus_haut_52 or self.plus_haut_52 <= 0 or self.cours <= 0:
            return None
        return (self.cours - self.plus_haut_52) / self.plus_haut_52 * 100.0

    @property
    def position_52s(self) -> Optional[float]:
        """Position dans la fourchette 52 semaines, de 0 (plus bas) à 1 (plus haut)."""
        if not self.plus_haut_52 or not self.plus_bas_52:
            return None
        span = self.plus_haut_52 - self.plus_bas_52
        if span <= 0 or self.cours <= 0:
            return None
        return (self.cours - self.plus_bas_52) / span

    @property
    def liquidite(self) -> Optional[float]:
        """Turnover quotidien : volume * cours / capitalisation, en % de la capi."""
        if not self.volume or not self.capi or self.capi <= 0 or self.cours <= 0:
            return None
        return self.volume * self.cours / self.capi * 100.0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["upside"] = self.upside
        d["consensus_ratio"] = self.consensus_ratio
        d["dist_plus_haut"] = self.dist_plus_haut
        d["position_52s"] = self.position_52s
        d["liquidite"] = self.liquidite
        return d


@dataclass
class AnalysisResult:
    """Résultat d'analyse d'une valeur : métriques calculées + score + avis."""

    stock: Stock
    score: float
    recommendation: Recommendation
    conviction: str
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        s = self.stock
        return {
            "societe": s.societe,
            "ticker": s.ticker,
            "devise": s.devise,
            "secteur": s.secteur,
            "capi": s.capi,
            "cours": s.cours,
            "objectif": s.objectif,
            "upside_pct": round(s.upside, 2) if s.upside is not None else None,
            "achats": s.achats,
            "conserve": s.conserve,
            "vente": s.vente,
            "analystes": s.analystes,
            "consensus_ratio": round(s.consensus_ratio, 3) if s.consensus_ratio is not None else None,
            "per": s.per,
            "perf": s.perf,
            "roe": s.roe,
            "marge_op": s.marge_op,
            "marge_nette": s.marge_nette,
            "croissance": s.croissance,
            "dette": s.dette,
            "rendement": s.rendement,
            "beta": s.beta,
            "perf_12m": s.perf_12m,
            "plus_haut_52": s.plus_haut_52,
            "plus_bas_52": s.plus_bas_52,
            "dist_plus_haut_pct": round(s.dist_plus_haut, 2) if s.dist_plus_haut is not None else None,
            "position_52s": round(s.position_52s, 3) if s.position_52s is not None else None,
            "volume": s.volume,
            "liquidite_pct": round(s.liquidite, 4) if s.liquidite is not None else None,
            "score": round(self.score, 1),
            "recommandation": self.recommendation.value,
            "conviction": self.conviction,
            "details": {k: (round(v, 2) if isinstance(v, (int, float)) else v)
                        for k, v in self.details.items()},
        }
