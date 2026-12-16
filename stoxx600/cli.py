"""Interface en ligne de commande de l'analyseur STOXX Europe 600.

Exemples :
  python -m stoxx600 analyze data/stoxx600_full.csv --skip-incomplete --out reports/
  python -m stoxx600 sectors data/stoxx600_sample.csv
  python -m stoxx600 coverage data/stoxx600_full.csv
  python -m stoxx600 collect --constituents data/stoxx600_full.csv --out data/stoxx600_collected.csv
  python -m stoxx600 template > mon_fichier.csv
"""

from __future__ import annotations

import argparse
import sys

from .analytics import portfolio_stats, sector_summary, top_per_sector
from .fetcher import (NetworkUnavailableError, collect, universe_coverage)
from .loader import load, ColumnMappingError, DataValidationError
from .models import Recommendation
from .recommend import Recommender
from .report import console_report, write_reports

TEMPLATE = (
    "Societe,Ticker,Devise,Secteur,Capi,Cours,Objectif,Achats,Conserve,Vente,Analystes,"
    "PER,PERF,ROE,MargeOp,MargeNette,Croissance,Dette,Rendement,Beta,Perf12M,PlusHaut52,PlusBas52,Volume\n"
    "Exemple SA,EX.PA,EUR,Technologie,50000,100.00,120.00,10,4,1,15,18.5,16.0,15.0,22.0,12.0,8.0,10.0,2.5,1.05,12.0,130.00,85.00,400000\n"
)


def _load_or_exit(path: str, skip_incomplete: bool = False, price_only: bool = False, partial: bool = False):
    try:
        return load(path, skip_incomplete=skip_incomplete, price_only=price_only, partial=partial)
    except (ColumnMappingError, DataValidationError, FileNotFoundError) as exc:
        print(f"Erreur de chargement : {exc}", file=sys.stderr)
        raise SystemExit(2)


def cmd_analyze(args: argparse.Namespace) -> int:
    stocks, skipped = _load_or_exit(args.input, skip_incomplete=args.skip_incomplete,
                                    price_only=args.price_only,
                                    partial=getattr(args, "partial", False))
    if args.price_only:
        from .price_analysis import PriceOnlyAnalyzer
        results = PriceOnlyAnalyzer().analyze_all(stocks)
    else:
        results = Recommender(partial=getattr(args, "partial", False)).analyze_all(stocks)

    if args.action:
        wanted = {Recommendation[args.action.upper()]}
        results = [r for r in results if r.recommendation in wanted]
    if args.min_score is not None:
        results = [r for r in results if r.score >= args.min_score]

    print(console_report(results, top=args.top))
    print()
    stats = portfolio_stats(results)
    modes = {}
    for r in results:
        m = r.details.get("mode", "complet") if isinstance(r.details, dict) else "complet"
        modes[m] = modes.get(m, 0) + 1
    print(f"Analysées : {stats['nb_valeurs']} valeurs"
          + (f" — {modes.get('complet', 0)} complètes, {modes.get('partiel', 0)} partielles" if modes.get('partiel') else "")
          + (f" ({skipped} constituants ignorés, données manquantes)" if skipped else "")
          + f" | score moyen {stats['score_moyen']} | "
          f"ACHAT {stats['nb_achat']} / CONSERVER {stats['nb_conserver']} / VENTE {stats['nb_vente']} | "
          f"bêta moyen {stats['beta_moyen']} | PER fwd médian {stats['per_forward_median']}x")

    if args.out:
        paths = write_reports(results, args.out, source=str(args.input))
        print(f"Rapports écrits : {paths['markdown']} , {paths['html']} , {paths['json']}")
    return 0


def cmd_sectors(args: argparse.Namespace) -> int:
    stocks, _ = _load_or_exit(args.input, skip_incomplete=args.skip_incomplete)
    results = Recommender().analyze_all(stocks)
    print(f"{'Secteur':<22}{'Nb':>4}{'Score moy.':>11}{'Nb ACHAT':>9}  Meilleure valeur")
    print("-" * 70)
    for s in sector_summary(results):
        print(f"{s['secteur'][:21]:<22}{s['nb_valeurs']:>4}{s['score_moyen']:>11}{s['nb_achat']:>9}  "
              f"{s['meilleure_valeur']} ({s['meilleur_score']})")
    print()
    print("Top par secteur :")
    for r in top_per_sector(results):
        print(f"  - {r.stock.secteur or 'Non classé'} : {r.stock.societe} ({r.stock.ticker}) — "
              f"score {r.score:.1f}, {r.recommendation.value}")
    return 0


def cmd_coverage(args: argparse.Namespace) -> int:
    cov = universe_coverage(args.input)
    print(f"Univers : {cov['total']} constituants STOXX Europe 600")
    print(f"  avec cours collecté    : {cov['avec_cours']} ({cov['avec_cours'] / cov['total'] * 100:.1f} %)")
    print(f"  avec consensus analystes : {cov['avec_consensus']} ({cov['avec_consensus'] / cov['total'] * 100:.1f} %)")
    print()
    print(f"{'Secteur':<24}{'Nb':>5}{'Poids cumulé n/a'}")
    for secteur, nb in list(cov["secteurs"].items()):
        print(f"  {secteur:<22}{nb:>5}")
    print()
    print("Top 10 par poids dans l'indice :")
    for poids, name in cov["top10_poids"]:
        print(f"  {name:<35} {poids:.2f} %")
    return 0


def cmd_prune(args: argparse.Namespace) -> int:
    """Filtre la liste de référence : ne garde que les valeurs réellement collectées
    (Cours renseigné dans le fichier collecté) -> fichier constituants réduit."""
    import csv
    from pathlib import Path as _P
    collected = _P(args.input)
    with collected.open(newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        ok = {r["Ticker"].strip() for r in rd if (r.get("Cours") or "").strip()}
    const = _P(args.constituents)
    with const.open(newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        fields = list(rd.fieldnames or [])
        const_rows = {r["Ticker"].strip(): r for r in rd}
    # lignes issues du fichier COLLECTÉ (avec Cours/données) pour les tickers retenus,
    # complétées par les colonnes de l'univers si absentes
    with collected.open(newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        fields = list(dict.fromkeys(list(rd.fieldnames or []) + fields))
        rows = []
        for r in rd:
            t = r.get("Ticker", "").strip()
            if t in ok:
                base = dict(const_rows.get(t, {}))
                base.update({k: v for k, v in r.items() if (v or "").strip() or k not in base})
                rows.append({k: base.get(k, "") for k in fields})
    out = _P(args.out)
    if out.exists():
        out.rename(out.with_suffix(out.suffix + ".bak"))
        print(f"Sauvegarde : {out.with_suffix(out.suffix + '.bak')}")
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"Univers pruned : {len(rows)} valeurs conservées sur {len(ok)} collectées "
          f"-> {out} (à utiliser avec --constituents {out})")
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    from .fetcher import StooqQuoteProvider, YahooChartProvider
    if args.provider == "yahoo":
        providers = [YahooChartProvider()]
    elif args.provider == "stooq":
        providers = [StooqQuoteProvider()]
    else:
        providers = [YahooChartProvider(), StooqQuoteProvider()]
    def _progress(done: int, total: int, ticker: str, statut: str) -> None:
        if args.quiet:
            return
        # Affiche chaque valeur en test (--limit), sinon tous les 10 + le dernier
        if args.limit and args.limit <= 50 or done % 10 == 0 or done == total or statut != "ok":
            cours = ""
            print(f"[{done}/{total}] {ticker:<22} {statut}{cours}", flush=True)

    from pathlib import Path as _P
    from .fetcher import merge_base
    if _P(args.out).exists() and _P(args.out).resolve() != _P(args.constituents).resolve():
        src = merge_base(args.constituents, args.out)  # 600 constituants + données déjà collectées
    else:
        src = args.constituents
    print("Sources interrogées en parallèle : " + ", ".join(getattr(p, "name", p.__class__.__name__) for p in providers)
          + " (timeout 20 s)")
    from .fetcher import PRIORITY_TOP20
    if args.priority == "top20":
        priority = PRIORITY_TOP20
    elif args.priority in ("", "none", "aucun"):
        priority = None
    else:
        priority = [t.strip().upper() for t in args.priority.split(",") if t.strip()]
    if args.no_backup:
        pass
    try:
        report = collect(src, args.out, providers=providers,
                         limit=args.limit, delay=args.delay, progress=_progress,
                         max_age_days=args.max_age_jours, force=args.force,
                         priority=priority, backup=not args.no_backup,
                         only={t.strip().upper() for t in args.only.split(",")} if args.only else None)
    except NetworkUnavailableError as exc:
        print(f"Collecte impossible : {exc}", file=sys.stderr)
        return 3
    print(f"Collecte terminée (depuis {src}) : {report.collected} collectées, {report.failed} échecs, "
          f"{report.skipped} ignorées (dont à jour < {args.max_age_jours} j) sur {report.total} "
          f"-> {args.out} | sources utilisées : {", ".join(sorted(report.sources)) or "-"}")
    if report.backup:
        print(f"Sauvegarde de l'ancienne version : {report.backup}")
    if report.integrity_ok is not None:
        if report.integrity_ok:
            print(f"Contrôle d'intégrité : OK — toutes les informations connues non modifiées sont conservées")
        else:
            print(f"Contrôle d'intégrité : ÉCHEC — valeurs perdues/modifiées : {', '.join(report.integrity_missing)}")
    for err in report.errors[:10]:
        print(f"  - {err}", file=sys.stderr)
    return 0


def cmd_app(args: argparse.Namespace) -> int:
    from pathlib import Path as _P
    html = _P(__file__).resolve().parent.parent / "stoxx600_app.html"
    if args.print_path:
        print(html)
        return 0
    if not html.exists():
        print(f"Fichier introuvable : {html}", file=sys.stderr)
        return 2
    import webbrowser
    webbrowser.open(html.as_uri())
    print(f"Application ouverte : {html}")
    return 0


def cmd_interactive(args: argparse.Namespace) -> int:
    from .interactive import run_interactive
    run_interactive(constituents=args.constituents, collected=args.collected,
                    reports_dir=args.reports, max_age_days=args.max_age_jours,
                    delay=args.delay)
    return 0


def cmd_template(_args: argparse.Namespace) -> int:
    sys.stdout.write(TEMPLATE)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stoxx600",
        description="Analyse les actions STOXX Europe 600 et émet des préconisations d'achat.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_an = sub.add_parser("analyze", help="analyse un fichier CSV ou JSON")
    p_an.add_argument("input", help="fichier CSV ou JSON avec les métriques")
    p_an.add_argument("--out", help="répertoire de sortie pour les rapports Markdown/HTML/JSON")
    p_an.add_argument("--top", type=int, default=None, help="limite l'affichage au top N")
    p_an.add_argument("--action", choices=["ACHAT", "CONSERVER", "VENTE"],
                      help="filtre par type de recommandation")
    p_an.add_argument("--min-score", type=float, default=None, help="score minimal requis")
    p_an.add_argument("--skip-incomplete", action="store_true",
                      help="ignore les constituants sans cours/objectif (fichier univers complet)")
    p_an.add_argument("--price-only", action="store_true",
                      help="analyse basée UNIQUEMENT sur les données de prix Yahoo "
                           "(cours, 52 semaines, perf 12M, volume) — fonctionne sans "
                           "objectif/consensus/fondamentaux")
    p_an.add_argument("--partial", action="store_true",
                      help="analyse TOUTES les valeurs : complète si toutes les données sont "
                           "présentes, partielle (poids renormalisés) sinon — au lieu de "
                           "ignorer les lignes incomplètes")
    p_an.set_defaults(func=cmd_analyze)

    p_sec = sub.add_parser("sectors", help="synthèse sectorielle du portefeuille")
    p_sec.add_argument("input", help="fichier CSV ou JSON")
    p_sec.add_argument("--skip-incomplete", action="store_true")
    p_sec.set_defaults(func=cmd_sectors)

    p_cov = sub.add_parser("coverage", help="couverture de l'univers des 600 constituants")
    p_cov.add_argument("input", help="fichier CSV de l'univers (constituants)")
    p_cov.set_defaults(func=cmd_coverage)

    p_col = sub.add_parser("collect", help="collecte automatique des données (réseau requis)")
    p_col.add_argument("--constituents", default="data/stoxx600_full.csv",
                       help="CSV de l'univers des constituants")
    p_col.add_argument("--out", default="data/stoxx600_collected.csv", help="CSV de sortie")
    p_col.add_argument("--limit", type=int, default=None, help="limite le nombre de valeurs (test)")
    p_col.add_argument("--delay", type=float, default=0.5, help="délai entre requêtes (s)")
    p_col.add_argument("--provider", choices=["auto", "yahoo", "stooq"], default="auto",
                       help="source de cours : auto = Yahoo Finance puis stooq en secours")
    p_col.add_argument("--quiet", action="store_true",
                       help="désactive l'affichage de la progression")
    p_col.add_argument("--max-age-jours", type=int, default=10,
                       help="âge max des données conservées sans re-collecte (défaut 10)")
    p_col.add_argument("--force", action="store_true",
                       help="re-collecte même les données récentes")
    p_col.add_argument("--priority", default="top20",
                       help="tickers prioritaires : 'top20' (défaut), 'none', ou liste 'T1,T2,...'")
    p_col.add_argument("--no-backup", action="store_true",
                       help="désactive la sauvegarde <out>.bak et le contrôle d'intégrité")
    p_col.add_argument("--only", default=None,
                       help="ne re-collecte que ces tickers (ex. --only TTE.PA,SAP.DE) ; le reste du fichier est conservé")
    p_col.set_defaults(func=cmd_collect)

    p_prune = sub.add_parser("prune", help="filtre la liste de référence aux valeurs réellement collectées (Cours renseigné)")
    p_prune.add_argument("--input", default="data/stoxx600_collected.csv",
                         help="fichier collecté (résultats de 'collect')")
    p_prune.add_argument("--constituents", default="data/stoxx600_full.csv",
                         help="liste de référence à filtrer")
    p_prune.add_argument("--out", default="data/stoxx600_full_filtered.csv",
                         help="fichier de sortie (univers réduit)")
    p_prune.set_defaults(func=cmd_prune)

    p_int = sub.add_parser("interactive", help="mode interactif (menu console)")
    p_int.add_argument("--constituents", default="data/stoxx600_full.csv")
    p_int.add_argument("--collected", default="data/stoxx600_collected.csv")
    p_int.add_argument("--reports", default="reports")
    p_int.add_argument("--max-age-jours", type=int, default=10)
    p_int.add_argument("--delay", type=float, default=0.5)
    p_int.set_defaults(func=cmd_interactive)

    p_app = sub.add_parser("app", help="ouvre l'application HTML locale dans le navigateur")
    p_app.add_argument("--print-path", action="store_true", help="affiche seulement le chemin du fichier HTML")
    p_app.set_defaults(func=cmd_app)

    p_tpl = sub.add_parser("template", help="affiche un modèle de fichier CSV")
    p_tpl.set_defaults(func=cmd_template)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
