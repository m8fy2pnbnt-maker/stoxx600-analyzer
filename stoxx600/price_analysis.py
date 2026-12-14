"""Analyse basée uniquement sur les données de prix collectées via Yahoo Finance.

Données utilisées (tout ce que `stoxx600 collect` obtient gratuitement) :
  - Cours, PlusHaut52, PlusBas52  -> position dans la fourchette 52 semaines (%)
  - Perf12M                        -> performance 12 mois (%)
  - Volume                         -> volume moyen 30 jours (indicatif)

Score 0-100 = 40 % position 52 semaines + 60 % performance 12 mois (lissée).
Avis : ACHAT >= 65 avec perf > 0 ; VENTE < 35 ou perf <= -40 % ; sinon CONSERVER.
"""

from __future__ import annotations

from .models import Stock, Recommendation, AnalysisResult


def position_52w(stock: Stock) -> float | None:
    """Position du cours dans la fourchette 52 semaines, en % (0 = plus bas, 100 = plus haut)."""
    c, h, l = stock.cours, stock.plus_haut_52, stock.plus_bas_52
    if not c or not h or not l or h <= l:
        return None
    return max(0.0, min(100.0, (c - l) / (h - l) * 100.0))


def perf_score(perf_12m: float | None) -> float:
    """Convertit une perf 12 mois (%) en score 0-100 (perf -50 % -> 0, +100 % -> 100)."""
    if perf_12m is None:
        return 50.0  # neutre si inconnu
    return max(0.0, min(100.0, (perf_12m + 50.0) / 150.0 * 100.0))


class PriceOnlyAnalyzer:
    """Analyse technique simple à partir des seules données Yahoo."""

    def __init__(self, buy_score: float = 65.0, sell_score: float = 35.0,
                 sell_perf: float = -40.0):
        self.buy_score = buy_score
        self.sell_score = sell_score
        self.sell_perf = sell_perf

    def analyze(self, stock: Stock) -> AnalysisResult:
        pos = position_52w(stock)
        pos_s = pos if pos is not None else 50.0
        perf = stock.perf_12m
        p_s = perf_score(perf)
        score = round(0.4 * pos_s + 0.6 * p_s, 1)

        if perf is not None and perf <= self.sell_perf or score < self.sell_score:
            rec = Recommendation.VENTE
        elif score >= self.buy_score and (perf is None or perf > 0):
            rec = Recommendation.ACHAT
        else:
            rec = Recommendation.CONSERVER

        conviction = "haute" if score >= 75 else ("moyenne" if score >= self.buy_score else "faible")
        return AnalysisResult(
            stock=stock,
            score=score,
            recommendation=rec,
            conviction=conviction,
            details={
                "position_52w_pct": round(pos, 1) if pos is not None else None,
                "perf_12m_pct": perf,
                "perf_score": round(p_s, 1),
                "volume_moy_30j": stock.volume,
            },
        )

    def analyze_all(self, stocks: list[Stock]) -> list[AnalysisResult]:
        return [self.analyze(s) for s in stocks]
