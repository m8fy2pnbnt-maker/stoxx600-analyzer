"""Tests unitaires de l'analyseur STOXX Europe 600."""

import json
import tempfile
import unittest
from pathlib import Path

from stoxx600.analytics import portfolio_stats, sector_summary, top_per_sector
from stoxx600.fetcher import (CollectReport, QuoteData, StooqQuoteProvider,
                              YahooChartProvider, collect, universe_coverage)
import stoxx600.fetcher as fetcher_mod
from stoxx600.loader import load_csv, load_json, ColumnMappingError, DataValidationError
from stoxx600.models import Stock, Recommendation
from stoxx600.recommend import Recommender
from stoxx600.scoring import (ScoringEngine, Weights, score_beta, score_dette,
                              score_drawdown, score_momentum, score_per,
                              score_per_forward, score_roe, score_upside)


def make_stock(**kw) -> Stock:
    base = dict(
        societe="Test SA", ticker="TEST.PA", devise="EUR", secteur="Technologie",
        capi=50000.0, cours=100.0, objectif=120.0, achats=10, conserve=4, vente=1,
        analystes=15, per=18.0, perf=16.0, roe=15.0, marge_op=22.0, marge_nette=12.0,
        croissance=8.0, dette=10.0, rendement=2.5, beta=1.0, perf_12m=12.0,
        plus_haut_52=130.0, plus_bas_52=85.0, volume=400000.0,
    )
    base.update(kw)
    return Stock(**base)


class TestStockDerived(unittest.TestCase):
    def test_upside(self):
        self.assertAlmostEqual(make_stock().upside, 20.0)
        self.assertIsNone(make_stock(cours=0).upside)

    def test_consensus_ratio(self):
        self.assertAlmostEqual(make_stock().consensus_ratio, (10 - 1) / 15)

    def test_analystes_fallback(self):
        s = make_stock(analystes=0, achats=5, conserve=3, vente=2)
        self.assertAlmostEqual(s.consensus_ratio, 0.3)

    def test_dist_plus_haut(self):
        self.assertAlmostEqual(make_stock().dist_plus_haut, (100 - 130) / 130 * 100)

    def test_position_52s(self):
        self.assertAlmostEqual(make_stock().position_52s, (100 - 85) / (130 - 85))

    def test_liquidite(self):
        s = make_stock()
        self.assertAlmostEqual(s.liquidite, 400000 * 100 / 50000 * 100)


class TestScoring(unittest.TestCase):
    def test_per_monotonic(self):
        self.assertGreater(score_per(10), score_per(20))
        self.assertGreater(score_per(20), score_per(40))

    def test_per_forward_monotonic(self):
        self.assertGreater(score_per_forward(8), score_per_forward(16))
        self.assertGreater(score_per_forward(16), score_per_forward(35))

    def test_roe_monotonic(self):
        self.assertLess(score_roe(5), score_roe(15))
        self.assertLess(score_roe(15), score_roe(30))

    def test_dette_monotonic(self):
        self.assertGreater(score_dette(-10), score_dette(10))
        self.assertGreater(score_dette(10), score_dette(40))

    def test_beta_monotonic(self):
        self.assertGreater(score_beta(0.4), score_beta(1.0))
        self.assertGreater(score_beta(1.0), score_beta(1.6))

    def test_momentum_monotonic(self):
        self.assertLess(score_momentum(-30), score_momentum(0))
        self.assertLess(score_momentum(0), score_momentum(40))

    def test_drawdown_monotonic(self):
        self.assertGreater(score_drawdown(-5), score_drawdown(-25))
        self.assertGreater(score_drawdown(-25), score_drawdown(-60))

    def test_upside_bounds(self):
        self.assertEqual(score_upside(-5), 0.0)
        self.assertEqual(score_upside(50), 100.0)
        self.assertEqual(score_upside(None), 50.0)

    def test_engine_range(self):
        engine = ScoringEngine()
        stocks = [
            make_stock(),
            make_stock(per=60, roe=2, beta=2.0, croissance=-10, dette=60, perf_12m=-40,
                       plus_haut_52=250.0),
            make_stock(objectif=200, achats=15, vente=0, per=8, perf=10, roe=35,
                       croissance=40, perf_12m=45, plus_haut_52=105.0),
        ]
        for stock in stocks:
            score, parts = engine.score(stock)
            self.assertGreaterEqual(score, 0.0)
            self.assertLessEqual(score, 100.0)
            self.assertEqual(len(parts), 12)

    def test_weights_normalized(self):
        engine = ScoringEngine(Weights(upside=50, consensus=50))
        score, _ = engine.score(make_stock())
        self.assertLessEqual(score, 100.0)


class TestRecommender(unittest.TestCase):
    def setUp(self):
        self.rec = Recommender()

    def test_buy(self):
        r = self.rec.analyze(make_stock())
        self.assertEqual(r.recommendation, Recommendation.ACHAT)
        self.assertGreaterEqual(r.score, 60.0)

    def test_sell_on_low_score(self):
        r = self.rec.analyze(make_stock(objectif=95, achats=1, conserve=2, vente=12,
                                        per=55, perf=40, roe=2, croissance=-15, dette=55,
                                        rendement=0.0, beta=2.0, perf_12m=-50,
                                        plus_haut_52=200.0))
        self.assertEqual(r.recommendation, Recommendation.VENTE)
        self.assertLess(r.score, 45.0)

    def test_hold_when_no_upside(self):
        r = self.rec.analyze(make_stock(objectif=101, per=8, perf=10, roe=35, croissance=40,
                                        achats=15, vente=0, dette=-5, rendement=6, beta=0.4,
                                        perf_12m=45, plus_haut_52=102.0))
        self.assertEqual(r.recommendation, Recommendation.CONSERVER)

    def test_sell_override_negative_consensus(self):
        r = self.rec.analyze(make_stock(objectif=90, achats=0, conserve=2, vente=13,
                                        per=10, perf=8, roe=30, croissance=30, dette=0,
                                        rendement=5, beta=0.5, perf_12m=40, plus_haut_52=95.0))
        self.assertEqual(r.recommendation, Recommendation.VENTE)

    def test_falling_knife_blocks_buy(self):
        r = self.rec.analyze(make_stock(achats=2, conserve=3, vente=10, per=8, perf=8,
                                        roe=30, croissance=30, dette=0, rendement=5,
                                        beta=0.5, perf_12m=-35.0, plus_haut_52=95.0))
        self.assertNotEqual(r.recommendation, Recommendation.ACHAT)


class TestAnalytics(unittest.TestCase):
    def setUp(self):
        self.results = Recommender().analyze_all([
            make_stock(societe="A", ticker="A.PA", secteur="Technologie"),
            make_stock(societe="B", ticker="B.PA", secteur="Technologie", objectif=105.0),
            make_stock(societe="C", ticker="C.PA", secteur="Sante", objectif=150.0, achats=14, vente=1),
        ])

    def test_sector_summary(self):
        s = sector_summary(self.results)
        self.assertEqual(len(s), 2)
        tech = next(x for x in s if x["secteur"] == "Technologie")
        self.assertEqual(tech["nb_valeurs"], 2)
        self.assertIn(tech["meilleure_valeur"], ("A", "B"))

    def test_portfolio_stats(self):
        stats = portfolio_stats(self.results)
        self.assertEqual(stats["nb_valeurs"], 3)
        self.assertEqual(stats["nb_achat"] + stats["nb_conserver"] + stats["nb_vente"], 3)
        self.assertIsNotNone(stats["beta_moyen"])

    def test_top_per_sector(self):
        tops = top_per_sector(self.results)
        self.assertEqual(len(tops), 2)


class TestLoader(unittest.TestCase):
    CSV = (
        "Societe,Ticker,Devise,Secteur,Capi,Cours,Objectif,Achats,Conserve,Vente,Analystes,"
        "PER,PERF,ROE,MargeOp,MargeNette,Croissance,Dette,Rendement,Beta,Perf12M,PlusHaut52,PlusBas52,Volume\n"
        "Test SA,TEST.PA,EUR,Technologie,50000,100,120,10,4,1,15,18,16,15,22,12,8,10,2.5,1.0,12,130,85,400000\n"
    )

    def test_load_csv_fr(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "data.csv"
            p.write_text(self.CSV, encoding="utf-8")
            stocks, skipped = load_csv(p)
        self.assertEqual(len(stocks), 1)
        self.assertEqual(skipped, 0)
        s = stocks[0]
        self.assertEqual(s.societe, "Test SA")
        self.assertEqual(s.secteur, "Technologie")
        self.assertAlmostEqual(s.upside, 20.0)
        self.assertAlmostEqual(s.perf, 16.0)
        self.assertAlmostEqual(s.perf_12m, 12.0)
        self.assertAlmostEqual(s.position_52s, (100 - 85) / (130 - 85))

    def test_load_json(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "data.json"
            p.write_text(json.dumps({"stocks": [{
                "name": "Test SA", "symbol": "TEST.PA", "sector": "Technologie",
                "price": 100, "target": 120, "buy": 10, "hold": 4, "sell": 1,
                "analysts": 15, "pe": 18, "forward pe": 16, "52w high": 130, "52w low": 85,
            }]}), encoding="utf-8")
            stocks, _ = load_json(p)
        self.assertEqual(stocks[0].ticker, "TEST.PA")
        self.assertEqual(stocks[0].secteur, "Technologie")
        self.assertAlmostEqual(stocks[0].plus_haut_52, 130.0)

    def test_skip_incomplete(self):
        csv_data = (
            "Societe,Ticker,Cours,Objectif,Achats,Conserve,Vente\n"
            "A,AAA.PA,100,120,5,2,1\n"
            "B,BBB.PA,,,,,\n"
        )
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "data.csv"
            p.write_text(csv_data, encoding="utf-8")
            with self.assertRaises(DataValidationError):
                load_csv(p)
            stocks, skipped = load_csv(p, skip_incomplete=True)
        self.assertEqual(len(stocks), 1)
        self.assertEqual(skipped, 1)

    def test_missing_column(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.csv"
            p.write_text("Societe,Ticker,Cours\nX,Y,1\n", encoding="utf-8")
            with self.assertRaises(ColumnMappingError):
                load_csv(p)

    def test_invalid_cours(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.csv"
            p.write_text(
                "Societe,Ticker,Cours,Objectif,Achats,Conserve,Vente\nX,Y,abc,10,1,1,1\n",
                encoding="utf-8")
            with self.assertRaises(DataValidationError):
                load_csv(p)


class TestFetcher(unittest.TestCase):
    class FakeProvider(StooqQuoteProvider):
        def fetch(self, ticker: str) -> QuoteData:
            return QuoteData(cours=42.0, plus_haut_52=50.0, plus_bas_52=30.0,
                             perf_12m=5.0, volume=1000.0)

    def test_collect_merges_quotes(self):
        constituents = (
            "Societe,Ticker,Devise,Secteur\n"
            "A,AAA.PA,EUR,Technologie\n"
            "B,BBB.PA,EUR,Santé\n"
        )
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "out.csv"
            report = collect(src, out, quote_provider=self.FakeProvider(), delay=0)
            self.assertEqual(report.total, 2)
            self.assertEqual(report.collected, 2)
            content = out.read_text(encoding="utf-8")
            self.assertIn("42.0", content)
            self.assertIn("50.0", content)

    def test_yahoo_provider_parsing(self):
        payload = {
            "chart": {"result": [{
                "indicators": {"quote": [{
                    "close": [100.0, 110.0, 121.0],
                    "high": [101.0, 112.0, 125.0],
                    "low": [99.0, 108.0, 118.0],
                    "volume": [1000, 2000, 3000],
                }]},
            }], "error": None}
        }
        import json as _json
        original = fetcher_mod._http_get
        fetcher_mod._http_get = lambda url, timeout=15.0: _json.dumps(payload)
        try:
            q = YahooChartProvider().fetch("TEST.PA")
        finally:
            fetcher_mod._http_get = original
        self.assertEqual(q.cours, 121.0)
        self.assertEqual(q.plus_haut_52, 125.0)
        self.assertEqual(q.plus_bas_52, 99.0)
        self.assertAlmostEqual(q.perf_12m, 21.0)
        self.assertEqual(q.volume, 2000.0)

    def test_collect_fallback_providers(self):
        class FailProvider(StooqQuoteProvider):
            def fetch(self, ticker):
                from stoxx600.fetcher import NetworkUnavailableError
                raise NetworkUnavailableError("indisponible")

        class OkProvider(StooqQuoteProvider):
            def fetch(self, ticker):
                return QuoteData(cours=10.0, plus_haut_52=12.0, plus_bas_52=8.0,
                                 perf_12m=1.0, volume=100.0)

        constituents = "Societe,Ticker,Devise,Secteur\nA,AAA.PA,EUR,Technologie\n"
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "out.csv"
            report = collect(src, out, providers=[FailProvider(), OkProvider()], delay=0)
            self.assertEqual(report.collected, 1)
            self.assertIn("10.0", out.read_text(encoding="utf-8"))

    def test_collect_progress_callback(self):
        events = []
        constituents = (
            "Societe,Ticker,Devise,Secteur\n"
            "A,AAA.PA,EUR,Technologie\n"
            "B,BBB.PA,EUR,Santé\n"
            "C,,EUR,Santé\n"
        )
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "out.csv"
            collect(src, out, providers=[self.FakeProvider()], delay=0,
                    progress=lambda done, total, ticker, statut: events.append((done, total, ticker, statut)))
        self.assertEqual(len(events), 3)
        self.assertEqual(events[-1][0], 3)
        self.assertEqual(events[-1][1], 3)
        self.assertTrue(events[0][3].startswith("ok"))
        self.assertEqual(events[2][3], "ignoré")

    def test_collect_skip_fresh_data(self):
        constituents = (
            "Societe,Ticker,Devise,Secteur,DateCollecte,Cours\n"
            "Recente,REC.PA,EUR,Technologie,2026-12-10,50.0\n"   # 2 jours -> conservée
            "Ancienne,ANC.PA,EUR,Technologie,2026-11-01,50.0\n"   # 41 jours -> re-collectée
            "SansDate,NOD.PA,EUR,Technologie,,50.0\n"             # pas de date -> collectée
        )
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "out.csv"
            report = collect(src, out, providers=[self.FakeProvider()], delay=0,
                             max_age_days=10, today="2026-12-12")
            content = out.read_text(encoding="utf-8")
        self.assertEqual(report.collected, 2)
        self.assertEqual(report.skipped, 1)
        self.assertIn("REC.PA,EUR,Technologie,2026-12-10,50.0", content)  # inchangée
        self.assertIn("ANC.PA,EUR,Technologie,2026-12-12,42.0", content)  # re-collectée + datée
        self.assertIn("NOD.PA,EUR,Technologie,2026-12-12,42.0", content)

    def test_collect_force_recollects_fresh(self):
        constituents = "Societe,Ticker,Devise,Secteur,DateCollecte\nA,AAA.PA,EUR,Tech,2026-12-12\n"
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "out.csv"
            report = collect(src, out, providers=[self.FakeProvider()], delay=0,
                             force=True, today="2026-12-12")
        self.assertEqual(report.collected, 1)
        self.assertEqual(report.skipped, 0)

    def test_alias_normalization(self):
        from stoxx600.fetcher import _alias_for
        self.assertEqual(_alias_for("CIEFINANCIERERICHEMONT.SW"), "CFR.SW")
        self.assertEqual(_alias_for("AIRBUS.PA"), "AIR.PA")
        self.assertEqual(_alias_for("HSBC.L"), "HSBA.L")
        self.assertEqual(_alias_for("ASML.AS"), "ASML.AS")  # pas d'alias -> inchangé

    def test_collect_freshness_from_out_file(self):
        constituents = "Societe,Ticker,Devise,Secteur\nA,AAA.PA,EUR,Tech\nB,BBB.PA,EUR,Tech\n"
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "out.csv"
            r1 = collect(src, out, providers=[self.FakeProvider()], delay=0, today="2026-12-12")
            r2 = collect(out, out, providers=[self.FakeProvider()], delay=0,
                        max_age_days=10, today="2026-12-12")
        self.assertEqual(r1.collected, 2)
        self.assertEqual(r2.collected, 0)
        self.assertEqual(r2.skipped, 2)

    def test_parse_selection(self):
        from stoxx600.interactive import _parse_selection
        self.assertEqual(_parse_selection("all", 5), [0, 1, 2, 3, 4])
        self.assertEqual(_parse_selection("1,3-4", 5), [0, 2, 3])
        self.assertEqual(_parse_selection("", 5), [])
        self.assertEqual(_parse_selection("9", 5), [])

    def test_stale_rows(self):
        from stoxx600.interactive import _stale_rows
        csv_data = (
            "Societe,Ticker,DateCollecte\n"
            "Recente,R.PA,2999-12-31\n"
            "Ancienne,A.PA,2000-01-01\n"
            "SansDate,S.PA,\n"
        )
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "u.csv"
            p.write_text(csv_data, encoding="utf-8")
            stale = _stale_rows(str(p), max_age_days=10)
        self.assertEqual({r["Ticker"] for r in stale}, {"A.PA", "S.PA"})

    def test_run_interactive_quit(self):
        import builtins
        from stoxx600.interactive import run_interactive
        inputs = iter(["0"])
        original = builtins.input
        builtins.input = lambda *a: next(inputs)
        try:
            run_interactive()  # doit quitter sans erreur
        finally:
            builtins.input = original

    def test_collect_parallel_sources(self):
        import time as _time
        from stoxx600.fetcher import _fetch_parallel

        class SlowFail(StooqQuoteProvider):
            name = "source-lente"
            def fetch(self, ticker):
                _time.sleep(1.5)
                from stoxx600.fetcher import NetworkUnavailableError
                raise NetworkUnavailableError("trop lent")

        class FastOk(StooqQuoteProvider):
            name = "source-rapide"
            def fetch(self, ticker):
                return QuoteData(cours=99.0, plus_haut_52=100.0, plus_bas_52=90.0,
                                 perf_12m=5.0, volume=500.0)

        t0 = _time.time()
        q, source = _fetch_parallel([SlowFail(), FastOk()], "XXX.PA", timeout=25.0)
        elapsed = _time.time() - t0
        self.assertEqual(q.cours, 99.0)
        self.assertEqual(source, "source-rapide")
        self.assertLess(elapsed, 1.4)  # le lent n'attend pas

        constituents = "Societe,Ticker,Devise,Secteur\nA,AAA.PA,EUR,Tech\n"
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "u.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "o.csv"
            report = collect(src, out, providers=[SlowFail(), FastOk()], delay=0)
            self.assertEqual(report.collected, 1)
            self.assertIn("source-rapide", report.sources)

    def test_http_timeout_20s(self):
        import inspect
        from stoxx600 import fetcher as fm
        sig = inspect.signature(fm._http_get)
        self.assertEqual(sig.parameters["timeout"].default, 20.0)

    def test_collect_backup_and_integrity(self):
        from stoxx600.fetcher import _check_integrity, PRIORITY_TOP20
        constituents = (
            "Societe,Ticker,Devise,Secteur,Cours,PER\n"
            "A,AAA.PA,EUR,Tech,50.0,12.0\n"
            "B,BBB.PA,EUR,Tech,60.0,14.0\n"
        )
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "out.csv"
            r1 = collect(src, out, providers=[self.FakeProvider()], delay=0, today="2026-12-12")
            self.assertIsNone(r1.backup)  # 1er passage : rien à sauvegarder
            self.assertTrue(r1.integrity_ok)
            bak = Path(str(out) + ".bak")
            r2 = collect(out, out, providers=[self.FakeProvider()], delay=0,
                         today="2026-12-12", force=True)
            self.assertTrue(bak.exists())  # sauvegarde de l'ancienne version
            self.assertEqual(r2.backup, str(bak))
            self.assertTrue(r2.integrity_ok)
            self.assertEqual(r2.integrity_missing, [])
            # intégrité : valeur présente et identique -> OK ; valeur absente -> ÉCHEC
            ok, missing = _check_integrity({"AAA.PA": {"Ticker": "AAA.PA", "Cours": "42.0"}},
                                           out, touched=set())
            self.assertTrue(ok)
            ok2, missing2 = _check_integrity({"ZZZ.PA": {"Ticker": "ZZZ.PA"}}, out, touched=set())
            self.assertFalse(ok2)
            self.assertEqual(missing2, ["ZZZ.PA"])
            # une valeur modifiée sans être dans touched est signalée
            ok3, missing3 = _check_integrity({"AAA.PA": {"Ticker": "AAA.PA", "Cours": "999.0"}},
                                             out, touched=set())
            self.assertFalse(ok3)
            self.assertEqual(missing3, ["AAA.PA"])
            # ... mais ignorée si elle a été re-collectée (touched)
            ok4, _ = _check_integrity({"AAA.PA": {"Ticker": "AAA.PA", "Cours": "50.0"}},
                                      out, touched={"AAA.PA"})
            self.assertTrue(ok4)
        self.assertEqual(len(PRIORITY_TOP20), 20)
        self.assertIn("NESN.SW", PRIORITY_TOP20)

    def test_collect_priority_order(self):
        events = []
        constituents = (
            "Societe,Ticker,Devise,Secteur\n"
            "Z,ZZZ.PA,EUR,Tech\n"
            "A,NESN.SW,CHF,Tech\n"
            "M,MMM.PA,EUR,Tech\n"
        )
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            out = Path(d) / "out.csv"
            collect(src, out, providers=[self.FakeProvider()], delay=0,
                    priority=["NESN.SW"],
                    progress=lambda done, total, ticker, statut: events.append(ticker))
        self.assertEqual(events[0], "NESN.SW")  # prioritaire en premier

    def test_collect_only_keeps_other_rows(self):
        base = ("Societe,Ticker,Devise,Secteur,Cours\n"
                "A,AAA.PA,EUR,T,50.0\n"
                "B,BASF.DE,EUR,T,60.0\n"
                "C,CCC.PA,EUR,T,70.0\n")
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "full.csv"
            src.write_text(base, encoding="utf-8")
            out = Path(d) / "collected.csv"
            collect(src, out, providers=[self.FakeProvider()], delay=0, today="2026-12-12")
            # 2e passage : on ne re-collecte QUE BASF.DE -> AAA et CCC doivent rester
            report = collect(out, out, providers=[self.FakeProvider()], delay=0,
                             today="2026-12-12", force=True, only={"BASF.DE"})
            lines = out.read_text(encoding="utf-8").strip().splitlines()
            tickers = [l.split(",")[1] for l in lines[1:]]
            self.assertEqual(report.collected, 1)
            self.assertEqual(set(tickers), {"AAA.PA", "BASF.DE", "CCC.PA"})  # rien n'est perdu
            self.assertTrue(report.integrity_ok)

    def test_merge_base(self):
        from stoxx600.fetcher import merge_base
        constituents = ("Societe,Ticker,Devise,Secteur\n"
                        "A,AAA.PA,EUR,T\nB,BBB.PA,EUR,T\nC,CCC.PA,EUR,T\n")
        collected = ("Societe,Ticker,Devise,Secteur,DateCollecte,Cours\n"
                     "B,BBB.PA,EUR,T,2026-12-13,42.0\n")
        with tempfile.TemporaryDirectory() as d:
            c = Path(d) / "full.csv"; c.write_text(constituents, encoding="utf-8")
            o = Path(d) / "collected.csv"; o.write_text(collected, encoding="utf-8")
            merged = merge_base(c, o)
            import csv as _csv
            rows = {r["Ticker"]: r for r in _csv.DictReader(open(merged, encoding="utf-8"))}
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows["BBB.PA"]["Cours"], "42.0")  # version collectée prime
        self.assertEqual(rows["AAA.PA"].get("Cours", ""), "")

    def test_html_app_present(self):
        from pathlib import Path as _P
        html = _P(__file__).resolve().parent.parent / "stoxx600_app.html"
        self.assertTrue(html.exists())
        content = html.read_text(encoding="utf-8")
        for marker in ("tab-synthese", "tab-collecte", "tab-analyse", "tab-resultats", "tab-commandes", "parseCSV", "ALL_CMDS", "--partial", "--price-only", "collect_fmp", "finance.yahoo.com/quote/", "zonebourse.com/recherche"):
            self.assertIn(marker, content)

    def test_price_only_analysis(self):
        from stoxx600.price_analysis import PriceOnlyAnalyzer, position_52w, perf_score
        from stoxx600.models import Stock, Recommendation
        up = Stock(societe="Hausse", ticker="UP.PA", cours=90, plus_haut_52=100, plus_bas_52=50, perf_12m=40.0)
        down = Stock(societe="Baisse", ticker="DOWN.PA", cours=20, plus_haut_52=100, plus_bas_52=10, perf_12m=-60.0)
        mid = Stock(societe="Neutre", ticker="MID.PA", cours=50, plus_haut_52=100, plus_bas_52=0, perf_12m=0.0)
        an = PriceOnlyAnalyzer()
        self.assertEqual(an.analyze(up).recommendation, Recommendation.ACHAT)
        self.assertEqual(an.analyze(down).recommendation, Recommendation.VENTE)
        self.assertEqual(an.analyze(mid).recommendation, Recommendation.CONSERVER)
        self.assertAlmostEqual(position_52w(up), 80.0)
        self.assertEqual(perf_score(None), 50.0)
        self.assertEqual(perf_score(-50.0), 0.0)
        self.assertEqual(perf_score(100.0), 100.0)

    def test_load_price_only(self):
        import tempfile
        from pathlib import Path as _P
        from stoxx600.loader import load
        csv_data = "Societe,Ticker,Cours,PlusHaut52,PlusBas52,Perf12M\nA,AAA.PA,50,100,10,5.0\n"
        with tempfile.TemporaryDirectory() as d:
            p = _P(d) / "u.csv"
            p.write_text(csv_data, encoding="utf-8")
            stocks, skipped = load(p, skip_incomplete=True, price_only=True)
        self.assertEqual(len(stocks), 1)

    def test_partial_analysis(self):
        from stoxx600.scoring import ScoringEngine
        from stoxx600.recommend import Recommender
        from stoxx600.models import Stock
        full = Stock(societe="A", ticker="A.PA", cours=100, objectif=130, achats=10, conserve=2, vente=0,
                     per=15.0, roe=20.0, perf_12m=25.0, plus_haut_52=120, plus_bas_52=80)
        partial = Stock(societe="B", ticker="B.PA", cours=90, plus_haut_52=100, plus_bas_52=50, perf_12m=40.0)
        engine = ScoringEngine()
        self.assertEqual(engine.mode(full), "complet")
        self.assertEqual(engine.mode(partial), "partiel")
        s_full, _ = engine.score(full, partial=True)
        s_part, _ = engine.score(partial, partial=True)
        self.assertTrue(0 <= s_full <= 100 and 0 <= s_part <= 100)
        rec = Recommender(partial=True)
        r = rec.analyze(partial)
        self.assertEqual(r.details["mode"], "partiel")
        # sans partial, une valeur sans objectif n aurait pas de sens ; le flag desactive juste la règle upside<0
        r2 = Recommender(partial=False).analyze(full)
        self.assertEqual(r2.details["mode"], "complet")

    def test_load_partial(self):
        import tempfile
        from pathlib import Path as _P
        from stoxx600.loader import load
        csv_data = "Societe,Ticker,Cours,Perf12M\nA,AAA.PA,50,5.0\n"
        with tempfile.TemporaryDirectory() as d:
            p = _P(d) / "u.csv"
            p.write_text(csv_data, encoding="utf-8")
            stocks, _ = load(p, partial=True)
        self.assertEqual(len(stocks), 1)

    def test_secret_store(self):
        from stoxx600.secret_store import encrypt_secret, decrypt_secret, save_encrypted, load_encrypted
        import tempfile
        from pathlib import Path as _P
        token = encrypt_secret("CLE_TEST", "pass")
        self.assertEqual(decrypt_secret(token, "pass"), "CLE_TEST")
        try:
            decrypt_secret(token, "mauvais")
            self.fail("mauvaise passphrase aurait dû échouer")
        except Exception:
            pass
        with tempfile.TemporaryDirectory() as d:
            p = save_encrypted(_P(d) / "k.enc", "CLE2", "p2")
            self.assertEqual(load_encrypted(p, "p2"), "CLE2")

    def test_prune_command(self):
        import csv, tempfile
        from pathlib import Path as _P
        from stoxx600.cli import cmd_prune
        class A: pass
        with tempfile.TemporaryDirectory() as d:
            coll = _P(d) / "collected.csv"
            with coll.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["Societe", "Ticker", "Cours", "DateCollecte"])
                w.writeheader()
                w.writerow({"Societe": "A", "Ticker": "AAA.PA", "Cours": "10", "DateCollecte": "2026-01-01"})
                w.writerow({"Societe": "B", "Ticker": "BBB.PA", "Cours": "", "DateCollecte": ""})
            const = _P(d) / "full.csv"
            with const.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["Societe", "Ticker", "Cours"])
                w.writeheader()
                w.writerow({"Societe": "A", "Ticker": "AAA.PA", "Cours": ""})
                w.writerow({"Societe": "B", "Ticker": "BBB.PA", "Cours": ""})
            out = _P(d) / "filtered.csv"
            args = A(); args.input = str(coll); args.constituents = str(const); args.out = str(out)
            self.assertEqual(cmd_prune(args), 0)
            rows = list(csv.DictReader(out.open(encoding="utf-8")))
            self.assertEqual([r["Ticker"] for r in rows], ["AAA.PA"])

    def test_universe_coverage(self):
        constituents = (
            "Societe,Ticker,Devise,Secteur,Pays,Poids,Cours,Analystes\n"
            "A,AAA.PA,EUR,Technologie,France,1.5,100,10\n"
            "B,BBB.L,GBP,Finance,Great Britain,0.5,,,\n"
        )
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "univ.csv"
            src.write_text(constituents, encoding="utf-8")
            cov = universe_coverage(src)
        self.assertEqual(cov["total"], 2)
        self.assertEqual(cov["avec_cours"], 1)
        self.assertEqual(cov["avec_consensus"], 1)
        self.assertEqual(cov["secteurs"]["Technologie"], 1)
        self.assertEqual(cov["top10_poids"][0][1], "A")


if __name__ == "__main__":
    unittest.main()
