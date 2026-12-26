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
    baseline = {
        "k": 5,
        "retrieval_path": "bm25",
        "metrics": {"recall_at_k": 1.0, "mrr": 0.9},
        "cases": {"q": {"recall_at_k": 1.0, "reciprocal_rank": 0.9}},
    }
    report = {
        "k": 5,
        "retrieval_path": "bm25",
        "metrics": {"recall_at_k": 1.0, "mrr": 0.5},
        "cases": [{"id": "q", "recall_at_k": 1.0, "reciprocal_rank": 0.5}],
    }

    regressions = compare_to_baseline(report, baseline)

    assert any("MRR" in regression for regression in regressions)
    assert any("reciprocal rank" in regression for regression in regressions)


def test_removed_case_is_a_regression():
    baseline = {
        "metrics": {"recall_at_k": 1.0, "mrr": 1.0},
        "cases": {"q": {"recall_at_k": 1.0, "reciprocal_rank": 1.0}},
    }
    report = {
        "k": 5,
        "metrics": {"recall_at_k": 1.0, "mrr": 1.0},
        "cases": [],
    }

    regressions = compare_to_baseline(report, baseline)

    assert any("q: case was removed" in regression for regression in regressions)


def test_k_or_path_change_is_a_regression():
    baseline = {
        "k": 5,
        "retrieval_path": "bm25",
        "metrics": {"recall_at_k": 1.0, "mrr": 1.0},
        "cases": {"q": {"recall_at_k": 1.0, "reciprocal_rank": 1.0}},
    }
    report = {
        "k": 10,
        "retrieval_path": "dense",
        "metrics": {"recall_at_k": 1.0, "mrr": 1.0},
        "cases": [{"id": "q", "recall_at_k": 1.0, "reciprocal_rank": 1.0}],
    }

    regressions = compare_to_baseline(report, baseline)

    assert any("k changed" in regression for regression in regressions)
    assert any("retrieval path changed" in regression for regression in regressions)


def test_per_case_rank_drop_is_not_masked_by_aggregate_tolerance():
    # Aggregate MRR is within 0.05, but one case fell from rank 1 to rank 5.
    baseline = {
        "k": 5,
        "metrics": {"recall_at_k": 1.0, "mrr": 0.8},
        "cases": {"q": {"recall_at_k": 1.0, "reciprocal_rank": 1.0}},
    }
    report = {
        "k": 5,
        "metrics": {"recall_at_k": 1.0, "mrr": 0.79},
        "cases": [{"id": "q", "recall_at_k": 1.0, "reciprocal_rank": 0.2}],
    }

    regressions = compare_to_baseline(report, baseline)

    assert any("q: reciprocal rank dropped" in regression for regression in regressions)


@pytest.mark.parametrize("bad_k", [0, -1, "0", "-5"])
def test_invalid_k_is_rejected(dataset, corpus, bad_k):
    with pytest.raises(RetrievalGateError, match="k"):
        evaluate_retrieval(dataset, corpus, k=bad_k)


def test_dataset_k_is_validated_when_function_k_unset(dataset, corpus):
    broken = {**dataset, "k": 0}
    with pytest.raises(RetrievalGateError, match="k"):
        evaluate_retrieval(broken, corpus)


def test_explicit_k_overrides_dataset_k(dataset, corpus):
    report = evaluate_retrieval(dataset, corpus, k=1)

    assert report["k"] == 1
    assert all(len(case["retrieved_source_ids"]) <= 1 for case in report["cases"])


def test_missing_function_and_dataset_k_defaults_to_five(corpus):
    report = evaluate_retrieval({"cases": []}, corpus)

    assert report["k"] == 5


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
