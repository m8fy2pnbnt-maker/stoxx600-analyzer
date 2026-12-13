"""Analyseur STOXX Europe 600 : scoring fondamental et préconisations d'achat."""

from .models import Stock, Recommendation, AnalysisResult
from .scoring import ScoringEngine, Weights
from .recommend import Recommender
from .loader import load_csv, load_json, ColumnMappingError, DataValidationError
from .analytics import portfolio_stats, sector_summary, top_per_sector
from .fetcher import (StooqQuoteProvider, YahooChartProvider, FundamentalsProvider,
                      collect, universe_coverage, NetworkUnavailableError)
from .interactive import run_interactive

__version__ = "3.0.0"

__all__ = [
    "Stock",
    "Recommendation",
    "AnalysisResult",
    "ScoringEngine",
    "Weights",
    "Recommender",
    "load_csv",
    "load_json",
    "ColumnMappingError",
    "DataValidationError",
    "portfolio_stats",
    "sector_summary",
    "top_per_sector",
    "StooqQuoteProvider",
    "YahooChartProvider",
    "FundamentalsProvider",
    "collect",
    "universe_coverage",
    "NetworkUnavailableError",
    "run_interactive",
]
