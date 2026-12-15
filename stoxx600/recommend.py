"""Règles de préconisation d'achat à partir du score composite."""

from __future__ import annotations

from .models import Stock, Recommendation, AnalysisResult
from .scoring import ScoringEngine


class Recommender:
    """Transforme un score en avis ACHAT / CONSERVER / VENTE.

    Règles :
      - VENTE      : score < 45, ou consensus très négatif (< -0.2) avec upside < 0
      - ACHAT      : score >= 60, upside > 5 %, et pas de "couteau qui tombe"
                    (perf 12 mois <= -25 % avec consensus négatif bloque l'achat)
      - CONSERVER  : tout le reste
    Conviction : haute (score >= 75), moyenne (60-75), faible sinon.
    """

    def __init__(self, engine: ScoringEngine | None = None,
                 buy_score: float = 60.0, sell_score: float = 45.0,
                 min_upside_buy: float = 5.0,
                 falling_knife_perf: float = -25.0,
                 partial: bool = False):
        self.engine = engine or ScoringEngine()
        self.partial = partial
        self.buy_score = buy_score
        self.sell_score = sell_score
        self.min_upside_buy = min_upside_buy
        self.falling_knife_perf = falling_knife_perf

    def _is_falling_knife(self, stock: Stock, consensus: float) -> bool:
        perf = stock.perf_12m
        return perf is not None and perf <= self.falling_knife_perf and consensus < 0.0

    def analyze(self, stock: Stock) -> AnalysisResult:
        score, parts = self.engine.score(stock, partial=self.partial)
        parts = dict(parts)
        parts["mode"] = self.engine.mode(stock)
        upside = stock.upside
        consensus = stock.consensus_ratio

        if score < self.sell_score or (
                not self.partial and consensus is not None and consensus <= -0.2
                and upside is not None and upside < 0.0):
            rec = Recommendation.VENTE
        elif (score >= self.buy_score
              and (upside is None or upside > self.min_upside_buy)
              and not self._is_falling_knife(stock, consensus if consensus is not None else 0.0)):
            rec = Recommendation.ACHAT
        else:
            rec = Recommendation.CONSERVER

        if score >= 75.0:
            conviction = "haute"
        elif score >= self.buy_score:
            conviction = "moyenne"
        else:
            conviction = "faible"

        return AnalysisResult(
            stock=stock,
            score=score,
            recommendation=rec,
            conviction=conviction,
            details=parts,
        )

    def analyze_all(self, stocks: list[Stock]) -> list[AnalysisResult]:
        return [self.analyze(s) for s in stocks]
