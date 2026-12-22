"""Tests for the offline RAG retrieval regression gate."""

import json
from pathlib import Path

import pytest

from evaluation.rag.corpus import (
    RetrievalGateError,
    load_chroma_corpus,
)
from evaluation.rag.gate import (
    compare_to_baseline,
    evaluate_retrieval,
    load_retrieval_dataset,
    run_retrieval_gate,
)


@pytest.fixture(scope="module")
def corpus():
    return load_chroma_corpus()


@pytest.fixture(scope="module")
def dataset():
    return load_retrieval_dataset()


@pytest.fixture(scope="module")
def report():
    return run_retrieval_gate()


def test_corpus_snapshot_loads(corpus):
    ids = [chunk.id for chunk in corpus]
    assert len(ids) == len(set(ids)), "corpus source ids must be unique"
    assert len(ids) >= 1000
    assert all(chunk.document for chunk in corpus)
    assert {chunk.metadata.get("grade_level") for chunk in corpus} >= {9, 10, 11, 12}


def test_dataset_source_ids_exist_in_corpus(dataset, corpus):
    known = {chunk.id for chunk in corpus}
    for case in dataset["cases"]:
        assert set(case["expected_source_ids"]) <= known, case["id"]


def test_dataset_gold_ids_reference_real_gold_set(dataset):
    gold_path = Path(__file__).resolve().parents[2] / "data" / "evaluation" / "gold_set.json"
    gold_ids = {item["id"] for item in json.loads(gold_path.read_text())}
    for case in dataset["cases"]:
        if "gold_id" in case:
            assert case["gold_id"] in gold_ids, case["id"]


def test_gate_passes_baseline(report):
    assert report["retrieval_path"] == "bm25"
    assert report["regressions"] == []
    assert report["passed"] is True
    assert report["metrics"]["recall_at_k"] >= 1.0


def test_gate_reports_the_path_that_ran(report):
    assert report["retrieval_path"] == "bm25"
    assert report["dense_skipped_reason"]


def test_compare_to_baseline_detects_recall_regression():
    baseline = {"metrics": {"recall_at_k": 1.0, "mrr": 0.8}, "cases": {"q": {"recall_at_k": 1.0}}}
    report = {
        "k": 5,
        "metrics": {"recall_at_k": 0.5, "mrr": 0.8},
        "cases": [{"id": "q", "recall_at_k": 0.5}],
    }

    regressions = compare_to_baseline(report, baseline)

    assert any("recall" in regression for regression in regressions)


def test_compare_to_baseline_detects_mrr_regression():
    baseline = {"metrics": {"recall_at_k": 1.0, "mrr": 0.9}, "cases": {"q": {"recall_at_k": 1.0}}}
    report = {
        "k": 5,
        "metrics": {"recall_at_k": 1.0, "mrr": 0.5},
        "cases": [{"id": "q", "recall_at_k": 1.0}],
    }

    regressions = compare_to_baseline(report, baseline)

    assert any("MRR" in regression for regression in regressions)


def test_unknown_expected_source_id_fails(dataset, corpus):
    broken = {
        "k": dataset["k"],
        "cases": [
            {
                "id": "broken",
                "query": "What is a cell?",
                "expected_source_ids": ["does-not-exist"],
            }
        ],
    }

    with pytest.raises(RetrievalGateError):
        evaluate_retrieval(broken, corpus)


def test_missing_baseline_is_a_failure(tmp_path):
    report = run_retrieval_gate(baseline_path=tmp_path / "missing.json")

    assert report["passed"] is False
    assert report["regressions"]
