"""Module interactif : menu en console pour piloter l'analyseur STOXX 600.

Menu :
  1. Synthèse du dernier rapport (statistiques, secteurs, top 5)
  2. Collecte : choisir parmi les valeurs non à jour (< DateCollecte manquante
     ou plus vieille que le seuil) puis lancer la collecte avec progression
  3. Lancer l'analyse (rapport console + fichiers dans reports/)
  4. Consulter les résultats (classement, filtre ACHAT, détail d'une valeur)
  0. Quitter
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .analytics import portfolio_stats, sector_summary
from .fetcher import YahooChartProvider, StooqQuoteProvider, collect
from .loader import load
from .models import Recommendation
from .recommend import Recommender
from .report import console_report, write_reports

DEFAULT_CONSTITUENTS = "data/stoxx600_full.csv"
DEFAULT_COLLECTED = "data/stoxx600_collected.csv"
DEFAULT_REPORTS = "reports"


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _stale_rows(csv_path: str, max_age_days: int) -> list[dict]:
    """Lignes du CSV dont DateCollecte est absente ou plus vieille que max_age_days."""
    path = Path(csv_path)
    if not path.exists():
        return []
    today = datetime.strptime(_today(), "%Y-%m-%d").date()
    limit = today - timedelta(days=max_age_days)
    stale = []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            d = (row.get("DateCollecte") or "").strip()
            try:
                if not d or datetime.strptime(d, "%Y-%m-%d").date() <= limit:
                    stale.append(row)
            except ValueError:
                stale.append(row)
    return stale


def _parse_selection(text: str, n: int) -> list[int]:
    """Parse '1,3-5,7' en indices 0-based valides. 'all'/'tout' -> tout. Vide -> []."""
    text = text.strip().lower()
    if text in ("all", "tout", "*"):
        return list(range(n))
    out = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            a, b = int(a), int(b)
            out.extend(range(a - 1, b))
        else:
            out.append(int(part) - 1)
    return sorted(set(i for i in out if 0 <= i < n))


def _menu_synthese(reports_dir: str) -> None:
    path = Path(reports_dir) / "rapport_stoxx600.json"
    if not path.exists():
        print(f"Aucun rapport trouvé ({path}). Lancez d'abord l'analyse (option 3).")
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    stats = data.get("statistiques_portefeuille", {})
    print("\n=== Synthèse du rapport ===")
    print(f"Généré le : {data.get('genere_le')} — source : {data.get('source')}")
    print(f"Valeurs analysées : {stats.get('nb_valeurs')} | score moyen : {stats.get('score_moyen')}")
    print(f"🟢 ACHAT {stats.get('nb_achat')} | 🟡 CONSERVER {stats.get('nb_conserver')} | 🔴 VENTE {stats.get('nb_vente')}")
    print(f"Bêta moyen : {stats.get('beta_moyen')} | PER fwd médian : {stats.get('per_forward_median')}x | "
          f"dette moyenne : {stats.get('dette_moyenne')} %")
    print("\nSecteurs (score moyen) :")
    for s in data.get("synthese_sectorielle", []):
        print(f"  {s['secteur']:<24} {s['nb_valeurs']:>3} val.  score {s['score_moyen']:>5}  "
              f"ACHAT {s['nb_achat']}  top: {s['meilleure_valeur']}")
    print("\nTop 5 :")
    for r in data.get("resultats", [])[:5]:
        print(f"  {r['score']:>5}  {r['recommandation']:<10} {r['societe']} ({r['ticker']})")


def _menu_collecte(constituents: str, out: str, max_age_days: int, delay: float) -> None:
    src = out if Path(out).exists() else constituents
    stale = _stale_rows(src, max_age_days)
    print(f"\n=== Collecte ===")
    print(f"Source : {src}")
    print(f"{len(stale)} valeur(s) non à jour (DateCollecte absente ou > {max_age_days} j).")
    if not stale:
        print("Tout est à jour. Rien à collecter (utilisez --force via la CLI pour forcer).")
        return
    for i, row in enumerate(stale[:50], start=1):
        print(f"  {i:>3}. {row.get('Ticker','?'):<26} {row.get('Societe','?'):<30} "
              f"DateCollecte={row.get('DateCollecte') or '-'}")
    if len(stale) > 50:
        print(f"  ... et {len(stale) - 50} autres (sélection 'all' pour tout prendre)")
    choix = input("Numéros à collecter (ex. 1,3-5 ; 'all' = tout, vide = annuler) : ").strip()
    if not choix:
        print("Collecte annulée.")
        return
    try:
        sel = _parse_selection(choix, len(stale))
    except ValueError:
        print("Saisie invalide.")
        return
    if not sel:
        print("Aucune sélection valide.")
        return
    picked = [stale[i] for i in sel]
    tmp = Path(out).parent / "_collect_selection.csv"
    fields = list(stale[0].keys())
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(picked)
    print(f"Collecte de {len(picked)} valeur(s)...")
    report = collect(tmp, out, providers=[YahooChartProvider(), StooqQuoteProvider()],
                     delay=delay, max_age_days=max_age_days,
                     progress=lambda d, t, tk, st: print(f"[{d}/{t}] {tk:<26} {st}", flush=True))
    tmp.unlink(missing_ok=True)
    print(f"Terminé : {report.collected} collectées, {report.failed} échecs -> {out}")


def _menu_analyse(constituents: str, collected: str, reports_dir: str) -> None:
    src = collected if Path(collected).exists() else constituents
    try:
        stocks, skipped = load(src, skip_incomplete=True)
    except Exception as exc:
        print(f"Erreur de chargement de {src} : {exc}")
        return
    results = Recommender().analyze_all(stocks)
    print(console_report(results))
    paths = write_reports(results, reports_dir, source=src)
    print(f"\nRapports écrits : {paths['markdown']} , {paths['html']} , {paths['json']}")
    print(f"{len(results)} analysées, {skipped} ignorées (données manquantes)")


def _menu_resultats(reports_dir: str) -> None:
    path = Path(reports_dir) / "rapport_stoxx600.json"
    if not path.exists():
        print(f"Aucun rapport trouvé ({path}). Lancez d'abord l'analyse (option 3).")
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    results = data.get("resultats", [])
    if not results:
        print("Rapport vide.")
        return
    while True:
        print("\n=== Résultats ===")
        print("  1. Classement complet   2. Uniquement ACHAT   3. Détail d'une valeur   0. Retour")
        choix = input("Choix : ").strip()
        if choix == "0":
            return
        if choix == "1":
            rows = results
        elif choix == "2":
            rows = [r for r in results if r["recommandation"] == "ACHAT"]
            if not rows:
                print("Aucun ACHAT dans le rapport.")
                continue
        elif choix == "3":
            for i, r in enumerate(results, 1):
                print(f"  {i:>3}. {r['societe']} ({r['ticker']}) — {r['score']} {r['recommandation']}")
            try:
                idx = int(input("Numéro : ")) - 1
                r = results[idx]
            except (ValueError, IndexError):
                print("Numéro invalide.")
                continue
            print(json.dumps(r, ensure_ascii=False, indent=2))
            continue
        else:
            print("Choix invalide.")
            continue
        for r in rows:
            print(f"  {r['score']:>5}  {r['recommandation']:<10} {r['conviction']:<8} "
                  f"{r['societe']} ({r['ticker']})  upside {r['upside_pct']}%")
        html = Path(reports_dir) / "rapport_stoxx600.html"
        if html.exists():
            ouvrir = input("Ouvrir le rapport HTML dans le navigateur ? (o/n) : ").strip().lower()
            if ouvrir == "o":
                try:
                    if sys.platform.startswith("win"):
                        subprocess.run(["cmd", "/c", "start", "", str(html)], check=False)
                    elif sys.platform == "darwin":
                        subprocess.run(["open", str(html)], check=False)
                    else:
                        subprocess.run(["xdg-open", str(html)], check=False)
                except Exception as exc:
                    print(f"Ouverture impossible : {exc} — ouvrez {html} manuellement.")


MENU = """
===== STOXX 600 Analyzer — mode interactif =====
  1. Synthèse du dernier rapport
  2. Collecte (valeurs non à jour)
  3. Lancer l'analyse
  4. Consulter les résultats
  0. Quitter
"""


def run_interactive(constituents: str = DEFAULT_CONSTITUENTS,
                    collected: str = DEFAULT_COLLECTED,
                    reports_dir: str = DEFAULT_REPORTS,
                    max_age_days: int = 10,
                    delay: float = 0.5) -> None:
    while True:
        print(MENU)
        choix = input("Choix : ").strip()
        try:
            if choix == "0":
                print("Au revoir.")
                return
            elif choix == "1":
                _menu_synthese(reports_dir)
            elif choix == "2":
                _menu_collecte(constituents, collected, max_age_days, delay)
            elif choix == "3":
                _menu_analyse(constituents, collected, reports_dir)
            elif choix == "4":
                _menu_resultats(reports_dir)
            else:
                print("Choix invalide.")
        except (EOFError, KeyboardInterrupt):
            print("\nAu revoir.")
            return
        except Exception as exc:
            print(f"Erreur : {exc}")
