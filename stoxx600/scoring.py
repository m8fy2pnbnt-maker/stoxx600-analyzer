"""Moteur de scoring composite (0-100) pour les valeurs STOXX Europe 600.

Chaque métrique est normalisée sur 0-100 puis pondérée. Les poids somment à 100.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import Stock


@dataclass(frozen=True)
class Weights:
    upside: float = 20.0        # potentiel de hausse (Objectif vs Cours)
    consensus: float = 15.0     # consensus analystes (Achats vs Vente)
    per: float = 10.0           # valorisation PER trailing
    per_forward: float = 5.0    # valorisation PER forward (NTM)
    roe: float = 10.0           # rentabilité (ROE)
    marge_op: float = 5.0       # qualité : marge opérationnelle
    croissance: float = 10.0    # croissance du BPA
    dette: float = 10.0         # levier (dette nette / capi)
    rendement: float = 5.0      # rendement du dividende
    beta: float = 5.0           # risque systématique (bêta)
    momentum: float = 3.0       # performance 12 mois
    drawdown: float = 2.0       # distance au plus haut 52 semaines

    def total(self) -> float:
        return (self.upside + self.consensus + self.per + self.per_forward
                + self.roe + self.marge_op + self.croissance + self.dette
                + self.rendement + self.beta + self.momentum + self.drawdown)


def _piecewise(value: float, points: list[tuple[float, float]]) -> float:
    """Interpolation linéaire par morceaux. `points` triés par x croissant."""
    if value <= points[0][0]:
        return points[0][1]
    if value >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= value <= x1:
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (value - x0) / (x1 - x0)
    return points[-1][1]


def score_upside(upside_pct: Optional[float]) -> float:
    if upside_pct is None:
        return 50.0
    return _piecewise(upside_pct, [
        (0.0, 0.0), (5.0, 40.0), (10.0, 60.0), (20.0, 80.0), (30.0, 100.0),
    ])


def score_consensus(ratio: Optional[float]) -> float:
    """ratio dans [-1, 1] -> 0..100."""
    if ratio is None:
        return 50.0
    return max(0.0, min(100.0, (ratio + 1.0) * 50.0))


def score_per(per: Optional[float]) -> float:
    if per is None or per <= 0:
        return 50.0
    return _piecewise(per, [
        (10.0, 100.0), (15.0, 80.0), (20.0, 60.0), (25.0, 45.0),
        (30.0, 30.0), (40.0, 10.0),
    ])


def score_per_forward(per_f: Optional[float]) -> float:
    if per_f is None or per_f <= 0:
        return 50.0
    return _piecewise(per_f, [
        (8.0, 100.0), (12.0, 85.0), (16.0, 70.0), (20.0, 55.0),
        (25.0, 40.0), (30.0, 25.0), (35.0, 10.0),
    ])


def score_roe(roe: Optional[float]) -> float:
    if roe is None:
        return 50.0
    return _piecewise(roe, [
        (5.0, 20.0), (10.0, 45.0), (15.0, 65.0), (20.0, 80.0), (30.0, 100.0),
    ])


def score_marge_op(marge: Optional[float]) -> float:
    if marge is None:
        return 50.0
    return _piecewise(marge, [
        (5.0, 20.0), (10.0, 40.0), (15.0, 60.0), (20.0, 75.0),
        (30.0, 90.0), (40.0, 100.0),
    ])


def score_croissance(croissance: Optional[float]) -> float:
    if croissance is None:
        return 50.0
    return _piecewise(croissance, [
        (0.0, 10.0), (5.0, 50.0), (10.0, 70.0), (20.0, 90.0), (30.0, 100.0),
    ])


def score_dette(dette_pct: Optional[float]) -> float:
    """dette = dette nette / capitalisation, en %. Négatif = trésorerie nette."""
    if dette_pct is None:
        return 50.0
    return _piecewise(dette_pct, [
        (0.0, 100.0), (10.0, 80.0), (20.0, 60.0), (30.0, 40.0), (40.0, 20.0),
    ])


def score_rendement(rendement: Optional[float]) -> float:
    if rendement is None:
        return 50.0
    return _piecewise(rendement, [
        (0.0, 20.0), (2.0, 55.0), (4.0, 80.0), (6.0, 100.0),
    ])


def score_beta(beta: Optional[float]) -> float:
    """Bêta faible = moins risqué = mieux noté."""
    if beta is None:
        return 50.0
    return _piecewise(beta, [
        (0.5, 100.0), (0.75, 80.0), (1.0, 60.0), (1.25, 40.0), (1.5, 20.0),
    ])


def score_momentum(perf_12m: Optional[float]) -> float:
    if perf_12m is None:
        return 50.0
    return _piecewise(perf_12m, [
        (-30.0, 0.0), (-10.0, 25.0), (0.0, 50.0), (10.0, 65.0),
        (20.0, 80.0), (30.0, 90.0), (40.0, 100.0),
    ])


def score_drawdown(dist_plus_haut: Optional[float]) -> float:
    """Distance au plus haut 52 semaines (en %, négative). Proche du plus haut = mieux."""
    if dist_plus_haut is None:
        return 50.0
    return _piecewise(dist_plus_haut, [
        (-60.0, 0.0), (-50.0, 10.0), (-35.0, 35.0), (-25.0, 55.0),
        (-15.0, 75.0), (-5.0, 95.0), (0.0, 100.0),
    ])


class ScoringEngine:
    def __init__(self, weights: Weights | None = None):
        self.weights = weights or Weights()
        total = self.weights.total()
        if total <= 0:
            raise ValueError("La somme des poids doit être strictement positive")
        self._scale = 1.0 / total

    def score(self, stock: Stock, partial: bool = False) -> tuple[float, dict[str, float]]:
        """Score composite. En mode partial, seules les composantes dont la
        donnée est présente sont prises en compte et les poids sont renormalisés."""
        parts = {
            "upside": score_upside(stock.upside),
            "consensus": score_consensus(stock.consensus_ratio),
            "per": score_per(stock.per),
            "per_forward": score_per_forward(stock.perf),
            "roe": score_roe(stock.roe),
            "marge_op": score_marge_op(stock.marge_op),
            "croissance": score_croissance(stock.croissance),
            "dette": score_dette(stock.dette),
            "rendement": score_rendement(stock.rendement),
            "beta": score_beta(stock.beta),
            "momentum": score_momentum(stock.perf_12m),
            "drawdown": score_drawdown(stock.dist_plus_haut),
        }
        w = self.weights
        if partial:
            available = {
                "upside": stock.upside is not None,
                "consensus": stock.consensus_ratio is not None,
                "per": stock.per is not None,
                "per_forward": stock.perf is not None,
                "roe": stock.roe is not None,
                "marge_op": stock.marge_op is not None,
                "croissance": stock.croissance is not None,
                "dette": stock.dette is not None,
                "rendement": stock.rendement is not None,
                "beta": stock.beta is not None,
                "momentum": stock.perf_12m is not None,
                "drawdown": stock.dist_plus_haut is not None,
            }
            used = {k: getattr(w, k) for k in parts if available[k]}
            total = sum(used.values())
            if total <= 0:
                return 50.0, parts
            weighted = sum(parts[k] * used[k] for k in used) / total
            return round(weighted, 2), parts
        weighted = (
            parts["upside"] * w.upside
            + parts["consensus"] * w.consensus
            + parts["per"] * w.per
            + parts["per_forward"] * w.per_forward
            + parts["roe"] * w.roe
            + parts["marge_op"] * w.marge_op
            + parts["croissance"] * w.croissance
            + parts["dette"] * w.dette
            + parts["rendement"] * w.rendement
            + parts["beta"] * w.beta
            + parts["momentum"] * w.momentum
            + parts["drawdown"] * w.drawdown
        ) * self._scale
        return round(weighted, 2), parts

    def mode(self, stock: Stock) -> str:
        """'complet' si objectif + consensus + au moins un fondamental, sinon 'partiel'."""
        if stock.upside is not None and stock.consensus_ratio is not None and (
                stock.per or stock.roe or stock.marge_op or stock.dette):
            return "complet"
        return "partiel"
