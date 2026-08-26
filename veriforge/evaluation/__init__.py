"""VeriForge evaluation: golden dataset, deterministic metrics, CI gates."""

from veriforge.evaluation.dataset import GOLDEN_VERSION, GoldenCase, GoldenDataset, corpus_files, load_golden
from veriforge.evaluation.harness import DEFAULT_GATES, EvalRunner, print_report, setup_corpus

__all__ = [
    "DEFAULT_GATES",
    "EvalRunner",
    "GOLDEN_VERSION",
    "GoldenCase",
    "GoldenDataset",
    "corpus_files",
    "load_golden",
    "print_report",
    "setup_corpus",
]
