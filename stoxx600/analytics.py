"""Analyses transversales du portefeuille analysé (secteurs, risque, valorisation)."""

from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Iterable

from .models import AnalysisResult


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def sector_summary(results: Iterable[AnalysisResult]) -> list[dict]:
    """Agrégats par secteur : nombre de valeurs, score moyen, meilleure valeur."""
    by_sector: dict[str, list[AnalysisResult]] = defaultdict(list)
    for r in results:
        by_sector[r.stock.secteur or "Non classé"].append(r)
    out = []
    for secteur, rs in sorted(by_sector.items()):
        scores = [r.score for r in rs]
        best = max(rs, key=lambda r: r.score)
        out.append({
            "secteur": secteur,
            "nb_valeurs": len(rs),
            "score_moyen": round(statistics.mean(scores), 1),
            "score_median": round(statistics.median(scores), 1),
            "nb_achat": sum(1 for r in rs if r.recommendation.value == "ACHAT"),
            "meilleure_valeur": best.stock.societe,
            "meilleur_score": round(best.score, 1),
        })
    return sorted(out, key=lambda d: d["score_moyen"], reverse=True)


def portfolio_stats(results: list[AnalysisResult]) -> dict:
    """Statistiques globales de risque et de valorisation."""
    betas = [r.stock.beta for r in results if r.stock.beta is not None]
    per_ttm = [r.stock.per for r in results if r.stock.per]
    per_ntm = [r.stock.perf for r in results if r.stock.perf]
    dettes = [r.stock.dette for r in results if r.stock.dette is not None]
    perf12m = [r.stock.perf_12m for r in results if r.stock.perf_12m is not None]
    scores = [r.score for r in results]
    return {
        "nb_valeurs": len(results),
        "score_moyen": round(statistics.mean(scores), 1) if scores else None,
        "beta_moyen": round(statistics.mean(betas), 2) if betas else None,
        "part_beta_eleve": round(sum(1 for b in betas if b > 1.2) / len(betas) * 100, 1) if betas else None,
        "per_ttm_median": round(_median(per_ttm), 1) if per_ttm else None,
        "per_forward_median": round(_median(per_ntm), 1) if per_ntm else None,
        "dette_moyenne": round(statistics.mean(dettes), 1) if dettes else None,
        "part_momentum_positif": round(sum(1 for p in perf12m if p > 0) / len(perf12m) * 100, 1) if perf12m else None,
        "nb_achat": sum(1 for r in results if r.recommendation.value == "ACHAT"),
        "nb_conserver": sum(1 for r in results if r.recommendation.value == "CONSERVER"),
        "nb_vente": sum(1 for r in results if r.recommendation.value == "VENTE"),
    }


def top_per_sector(results: list[AnalysisResult]) -> list[AnalysisResult]:
    """Meilleure valeur (score le plus élevé) de chaque secteur."""
    best: dict[str, AnalysisResult] = {}
    for r in results:
        secteur = r.stock.secteur or "Non classé"
        if secteur not in best or r.score > best[secteur].score:
            best[secteur] = r
    return sorted(best.values(), key=lambda r: r.score, reverse=True)
