"""Génération des rapports : console, Markdown, HTML et JSON."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .analytics import portfolio_stats, sector_summary, top_per_sector
from .models import AnalysisResult, Recommendation

EMOJI = {Recommendation.ACHAT: "🟢", Recommendation.CONSERVER: "🟡", Recommendation.VENTE: "🔴"}


def _fmt(v, suffix: str = "", digits: int = 2) -> str:
    if v is None:
        return "-"
    return f"{v:.{digits}f}{suffix}"


def _num(v, width: int, dec: int) -> str:
    """Formate un nombre pour le rapport console/Markdown, '—' si absent."""
    if v is None:
        return "—" if width == 0 else f"{'—':>{width}}"
    return f"{v:>{width}.{dec}f}"


def console_report(results: Iterable[AnalysisResult], top: int | None = None) -> str:
    results = sorted(results, key=lambda r: r.score, reverse=True)
    if top:
        results = results[:top]
    lines = [
        f"{'Société':<15}{'Secteur':<13}{'Cours':>9}{'Obj.':>9}{'Upside':>8}{'A/C/V':>9}"
        f"{'PER':>6}{'PERF':>6}{'ROE':>6}{'M.Op':>6}{'Croiss':>8}{'Dette':>7}{'Rend':>6}{'Beta':>5}"
        f"{'12M':>7}{'52w%':>7}{'Score':>7}  Avis"
    ]
    lines.append("-" * len(lines[0]))
    for r in results:
        s = r.stock
        acv = f"{s.achats}/{s.conserve}/{s.vente}"
        lines.append(
            f"{s.societe[:14]:<15}{(s.secteur or '-')[:12]:<13}{s.cours:>9.2f}{_num(s.objectif, 9, 2)}"
            f"{_fmt(s.upside, '%', 1):>8}{acv:>9}{_fmt(s.per, '', 1):>6}{_fmt(s.perf, '', 1):>6}"
            f"{_fmt(s.roe, '%', 1):>6}{_fmt(s.marge_op, '%', 1):>6}{_fmt(s.croissance, '%', 1):>8}"
            f"{_fmt(s.dette, '%', 1):>7}{_fmt(s.rendement, '%', 1):>6}{_fmt(s.beta, '', 2):>5}"
            f"{_fmt(s.perf_12m, '%', 1):>7}{_fmt(s.dist_plus_haut, '%', 1):>7}{r.score:>7.1f}"
            f"  {EMOJI[r.recommendation]} {r.recommendation.value} ({r.conviction})"
        )
    return "\n".join(lines)


def _row_md(i: int, r: AnalysisResult) -> str:
    s = r.stock
    return (
        f"| {i} | {s.societe} | {s.ticker} | {s.secteur or '-'} | {_num(s.cours, 0, 2)} {s.devise} | {_num(s.objectif, 0, 2)} | "
        f"{_fmt(s.upside, '%', 1)} | {s.achats}/{s.conserve}/{s.vente} | {_fmt(s.per, '', 1)} | {_fmt(s.perf, '', 1)} | "
        f"{_fmt(s.roe, '%', 1)} | {_fmt(s.marge_op, '%', 1)} | {_fmt(s.croissance, '%', 1)} | {_fmt(s.dette, '%', 1)} | "
        f"{_fmt(s.rendement, '%', 2)} | {_fmt(s.beta, '', 2)} | {_fmt(s.perf_12m, '%', 1)} | "
        f"{_fmt(s.dist_plus_haut, '%', 1)} | **{r.score:.1f}** | "
        f"{EMOJI[r.recommendation]} {r.recommendation.value} | {r.conviction} |"
    )


def markdown_report(results: list[AnalysisResult], source: str = "") -> str:
    results = sorted(results, key=lambda r: r.score, reverse=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    stats = portfolio_stats(results)
    sectors = sector_summary(results)
    tops = top_per_sector(results)
    out = [
        "# Rapport d'analyse STOXX Europe 600 — Préconisations d'achat",
        "",
        f"Généré le {now} — source : {source or 'fichier fourni'} — {stats['nb_valeurs']} valeurs analysées",
        "",
        "## Synthèse",
        "",
        f"- 🟢 {stats['nb_achat']} ACHAT · 🟡 {stats['nb_conserver']} CONSERVER · 🔴 {stats['nb_vente']} VENTE",
        f"- Score moyen : **{stats['score_moyen']}/100** · bêta moyen : {stats['beta_moyen']} "
        f"({stats['part_beta_eleve']} % de valeurs à bêta > 1,2)",
        f"- PER médian (trailing / forward) : {stats['per_ttm_median']}x / {stats['per_forward_median']}x",
        f"- Dette nette/capi moyenne : {stats['dette_moyenne']} % · momentum 12 mois positif pour "
        f"{stats['part_momentum_positif']} % des valeurs",
        "",
        "## Analyse sectorielle",
        "",
        "| Secteur | Nb valeurs | Score moyen | Nb ACHAT | Meilleure valeur (score) |",
        "|---|---|---|---|---|",
    ]
    for s in sectors:
        out.append(f"| {s['secteur']} | {s['nb_valeurs']} | {s['score_moyen']} | {s['nb_achat']} | "
                   f"{s['meilleure_valeur']} ({s['meilleur_score']}) |")
    out += [
        "",
        "## Classement par score",
        "",
        "| # | Société | Ticker | Secteur | Cours | Objectif | Upside | A/C/V | PER | PERF | ROE | M.Op | Croiss. | Dette/capi | Rend. | Bêta | Perf 12M | Dist. +haut 52s | Score | Avis | Conviction |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(results, start=1):
        out.append(_row_md(i, r))
    out += ["", "## Détail des préconisations d'achat", ""]
    buys = [r for r in results if r.recommendation is Recommendation.ACHAT]
    if not buys:
        out.append("Aucun achat recommandé dans cet échantillon.")
    for r in buys:
        s = r.stock
        out.append(
            f"### {EMOJI[r.recommendation]} {s.societe} ({s.ticker}) — {s.secteur} — score {r.score:.1f}/100, conviction {r.conviction}\n"
            f"- Cours {_num(s.cours, 0, 2)} {s.devise} → objectif {_num(s.objectif, 0, 2)} (upside {_fmt(s.upside, '%', 1)}), capi {_fmt(s.capi, '', 0)} M{s.devise}\n"
            f"- Consensus : {s.achats} achats / {s.conserve} conserver / {s.vente} vente sur {s.analystes} analystes\n"
            f"- PER {_fmt(s.per, '', 1)} (forward {_fmt(s.perf, '', 1)}) | ROE {_fmt(s.roe, '%', 1)} | marge op. {_fmt(s.marge_op, '%', 1)} | "
            f"croissance {_fmt(s.croissance, '%', 1)}\n"
            f"- Dette nette/capi {_fmt(s.dette, '%', 1)} | rendement {_fmt(s.rendement, '%', 2)} | bêta {_fmt(s.beta, '', 2)} | "
            f"perf 12M {_fmt(s.perf_12m, '%', 1)} | position 52 sem. {_fmt(s.position_52s, '', 2)}"
        )
    out += [
        "",
        "## Top par secteur",
        "",
    ]
    for r in tops:
        out.append(f"- **{r.stock.secteur or 'Non classé'}** : {r.stock.societe} ({r.stock.ticker}) — score {r.score:.1f}, "
                   f"{EMOJI[r.recommendation]} {r.recommendation.value}")
    out += [
        "",
        "## Méthodologie",
        "",
        "Score composite 0-100, pondéré : upside (Objectif vs Cours) 20 %, consensus analystes 15 %, "
        "PER trailing 10 %, PER forward 5 %, ROE 10 %, marge opérationnelle 5 %, croissance du BPA 10 %, "
        "dette nette/capi 10 %, rendement 5 %, bêta 5 %, momentum 12 mois 3 %, distance au plus haut 52 sem. 2 %.",
        "Avis : ACHAT si score ≥ 60 et upside > 5 % (sauf chute de plus de 25 % sur 12 mois avec consensus négatif) ; "
        "VENTE si score < 45 (ou consensus < -0,2 et upside < 0) ; sinon CONSERVER.",
        "",
        "> Données de marché indicatives ; ne constituent pas un conseil en investissement.",
        "",
    ]
    return "\n".join(out)


def html_report(results: list[AnalysisResult], source: str = "") -> str:
    results = sorted(results, key=lambda r: r.score, reverse=True)
    stats = portfolio_stats(results)
    sectors = sector_summary(results)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def esc(x) -> str:
        return html.escape("" if x is None else str(x))

    rows = []
    for i, r in enumerate(results, start=1):
        s = r.stock
        cls = {"ACHAT": "buy", "CONSERVER": "hold", "VENTE": "sell"}[r.recommendation.value]
        rows.append(
            "<tr>"
            f"<td>{i}</td><td><b>{esc(s.societe)}</b><br><small>{esc(s.ticker)}</small></td>"
            f"<td>{esc(s.secteur or '-')}</td>"
            f"<td>{_num(s.cours, 0, 2)} {esc(s.devise)}</td><td>{_num(s.objectif, 0, 2)}</td>"
            f"<td>{_fmt(s.upside, '%', 1)}</td><td>{s.achats}/{s.conserve}/{s.vente}</td>"
            f"<td>{_fmt(s.per, '', 1)}</td><td>{_fmt(s.perf, '', 1)}</td><td>{_fmt(s.roe, '%', 1)}</td>"
            f"<td>{_fmt(s.marge_op, '%', 1)}</td><td>{_fmt(s.croissance, '%', 1)}</td>"
            f"<td>{_fmt(s.dette, '%', 1)}</td><td>{_fmt(s.rendement, '%', 2)}</td><td>{_fmt(s.beta, '', 2)}</td>"
            f"<td>{_fmt(s.perf_12m, '%', 1)}</td><td>{_fmt(s.dist_plus_haut, '%', 1)}</td>"
            f"<td><b>{r.score:.1f}</b></td>"
            f'<td class="{cls}">{EMOJI[r.recommendation]} {r.recommendation.value}<br><small>{r.conviction}</small></td>'
            "</tr>"
        )
    sector_rows = "".join(
        f"<tr><td>{esc(s['secteur'])}</td><td>{s['nb_valeurs']}</td><td>{s['score_moyen']}</td>"
        f"<td>{s['nb_achat']}</td><td>{esc(s['meilleure_valeur'])} ({s['meilleur_score']})</td></tr>"
        for s in sectors
    )
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<title>Rapport STOXX 600 — {esc(now)}</title>
<style>
body {{ font-family: -apple-system, Segoe UI, Roboto, sans-serif; margin: 2rem; color: #1a1a2e; }}
h1 {{ color: #16213e; }} h2 {{ border-bottom: 2px solid #e94560; padding-bottom: .3rem; }}
table {{ border-collapse: collapse; width: 100%; font-size: .82rem; }}
th, td {{ border: 1px solid #ddd; padding: .35rem .5rem; text-align: right; }}
th {{ background: #16213e; color: #fff; position: sticky; top: 0; }}
td:first-child, td:nth-child(2) {{ text-align: left; }}
.buy {{ background: #d4f7dc; }} .hold {{ background: #fdf3d0; }} .sell {{ background: #fbd5d5; }}
.cards {{ display: flex; gap: 1rem; flex-wrap: wrap; margin: 1rem 0; }}
.card {{ background: #f4f6fb; border-radius: 8px; padding: .8rem 1.2rem; min-width: 150px; }}
.card b {{ font-size: 1.3rem; color: #e94560; }}
footer {{ margin-top: 2rem; font-size: .8rem; color: #777; }}
</style></head><body>
<h1>📈 Rapport d'analyse STOXX Europe 600</h1>
<p>Généré le {esc(now)} — source : {esc(source or 'fichier fourni')} — {stats['nb_valeurs']} valeurs</p>
<div class="cards">
<div class="card">🟢 ACHAT<b>{stats['nb_achat']}</b></div>
<div class="card">🟡 CONSERVER<b>{stats['nb_conserver']}</b></div>
<div class="card">🔴 VENTE<b>{stats['nb_vente']}</b></div>
<div class="card">Score moyen<b>{stats['score_moyen']}</b></div>
<div class="card">Bêta moyen<b>{stats['beta_moyen']}</b></div>
<div class="card">PER médian (fwd)<b>{stats['per_forward_median']}x</b></div>
</div>
<h2>Analyse sectorielle</h2>
<table><tr><th>Secteur</th><th>Nb valeurs</th><th>Score moyen</th><th>Nb ACHAT</th><th>Meilleure valeur</th></tr>
{sector_rows}</table>
<h2>Classement par score</h2>
<table><tr><th>#</th><th>Société</th><th>Secteur</th><th>Cours</th><th>Objectif</th><th>Upside</th><th>A/C/V</th>
<th>PER</th><th>PERF</th><th>ROE</th><th>M.Op</th><th>Croiss.</th><th>Dette/capi</th><th>Rend.</th><th>Bêta</th>
<th>Perf 12M</th><th>Dist. +haut 52s</th><th>Score</th><th>Avis</th></tr>
{''.join(rows)}</table>
<footer>Données de marché indicatives — ne constituent pas un conseil en investissement.</footer>
</body></html>"""


def write_reports(results: list[AnalysisResult], out_dir: str | Path, source: str = "") -> dict[str, str]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "markdown": str(out_dir / "rapport_stoxx600.md"),
        "html": str(out_dir / "rapport_stoxx600.html"),
        "json": str(out_dir / "rapport_stoxx600.json"),
    }
    ordered = sorted(results, key=lambda r: r.score, reverse=True)
    Path(paths["markdown"]).write_text(markdown_report(ordered, source), encoding="utf-8")
    Path(paths["html"]).write_text(html_report(ordered, source), encoding="utf-8")
    Path(paths["json"]).write_text(
        json.dumps(
            {
                "genere_le": datetime.now(timezone.utc).isoformat(),
                "source": source,
                "statistiques_portefeuille": portfolio_stats(ordered),
                "synthese_sectorielle": sector_summary(ordered),
                "resultats": [r.to_dict() for r in ordered],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return paths
