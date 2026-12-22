"""CLI for the offline RAG retrieval regression gate.

Usage:
    python -m evaluation.rag
    python -m evaluation.rag --save-baseline
    python -m evaluation.rag --dataset evaluation/datasets/retrieval.json
"""

from __future__ import annotations

import argparse
import sys

from evaluation.rag.corpus import DEFAULT_VECTOR_DB
from evaluation.rag.gate import (
    DEFAULT_BASELINE,
    DEFAULT_DATASET,
    run_retrieval_gate,
    write_retrieval_report,
)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="RAG retrieval regression gate")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET), help="Fixed query dataset")
    parser.add_argument("--db", default=str(DEFAULT_VECTOR_DB), help="Chroma SQLite corpus")
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE), help="Baseline score file")
    parser.add_argument("--k", type=int, default=None, help="Override the dataset top-k")
    parser.add_argument(
        "--save-baseline",
        action="store_true",
        help="Record the current scores as the new baseline",
    )
    parser.add_argument(
        "--report-dir",
        default="evaluation/reports",
        help="Directory for the JSON report",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    report = run_retrieval_gate(
        dataset_path=args.dataset,
        db_path=args.db,
        baseline_path=args.baseline,
        k=args.k,
        save_baseline=args.save_baseline,
    )
    report_path = write_retrieval_report(report, args.report_dir)

    metrics = report["metrics"]
    print(f"Retrieval path: {report['retrieval_path']}")
    print(f"Corpus chunks: {report['corpus_chunks']} | k: {report['k']}")
    print(
        f"Recall@{report['k']}: {metrics['recall_at_k']:.3f} | "
        f"MRR: {metrics['mrr']:.3f} | Hit rate: {metrics['hit_rate']:.3f}"
    )
    if args.save_baseline:
        print(f"Baseline saved to {args.baseline}")
    for regression in report["regressions"]:
        print(f"REGRESSION: {regression}")
    print(f"Report: {report_path}")
    print("PASSED" if report["passed"] else "FAILED")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
