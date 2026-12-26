"""Tests for the evaluation module and gold set."""

import json
import os

import pytest


def test_gold_set_exists():
    path = os.path.join(os.path.dirname(__file__), "..", "data", "evaluation", "gold_set.json")
    assert os.path.exists(path), "Gold set file not found"
    with open(path) as f:
        data = json.load(f)
    assert len(data) > 0, "Gold set is empty"
    for item in data:
        assert "id" in item
        assert "question" in item
        assert "expected_answer" in item
        assert "grade_level" in item


def test_ragas_module_imports():
    from src.evaluation.ragas_test import _heuristic_eval, evaluate_with_ragas, load_gold_set

    assert callable(evaluate_with_ragas)
    assert callable(load_gold_set)
    assert callable(_heuristic_eval)


def test_eval_path_reports_ragas_when_installed(monkeypatch):
    from src.evaluation import ragas_test

    monkeypatch.setattr(ragas_test, "_module_available", lambda name: True)
    assert ragas_test.eval_path() == "ragas"


def test_eval_path_reports_heuristic_when_ragas_missing(monkeypatch):
    from src.evaluation import ragas_test

    monkeypatch.setattr(ragas_test, "_module_available", lambda name: False)
    assert ragas_test.eval_path() == "heuristic"


@pytest.mark.asyncio
async def test_heuristic_evaluation(monkeypatch):
    from src.evaluation import ragas_test

    # Force the heuristic path: if ragas/datasets happen to be installed in a
    # developer environment this test must not make a real (network) Ragas run.
    monkeypatch.setattr(ragas_test, "_module_available", lambda name: False)

    results = await ragas_test.evaluate_with_ragas(
        questions=["What is a cell?"],
        answers=["A cell is the basic unit of life."],
        contexts=[["The cell is the basic unit of life in all living organisms."]],
        ground_truths=["The cell is the basic unit of life."],
    )
    assert "faithfulness" in results
    assert "answer_relevancy" in results
    assert "method" in results
    assert results["method"] == "heuristic"


@pytest.mark.asyncio
async def test_ragas_runtime_import_error_is_not_mislabelled_as_missing(monkeypatch):
    import sys
    import types

    from src.evaluation import ragas_test

    class _RaisesImportError:
        def __init__(self, *args, **kwargs):
            raise ImportError("optional backend missing at runtime")

    datasets_mod = types.ModuleType("datasets")
    datasets_mod.Dataset = types.SimpleNamespace(
        from_dict=lambda data: types.SimpleNamespace(data=data)
    )
    ragas_mod = types.ModuleType("ragas")
    ragas_mod.evaluate = _RaisesImportError
    metrics_mod = types.ModuleType("ragas.metrics")
    for name in ("answer_relevancy", "context_precision", "context_recall", "faithfulness"):
        setattr(metrics_mod, name, name)
    ragas_mod.metrics = metrics_mod
    monkeypatch.setitem(sys.modules, "datasets", datasets_mod)
    monkeypatch.setitem(sys.modules, "ragas", ragas_mod)
    monkeypatch.setitem(sys.modules, "ragas.metrics", metrics_mod)

    result = await ragas_test.evaluate_with_ragas(
        questions=["What is a cell?"],
        answers=["A cell is the basic unit of life."],
        contexts=[["Cells are the basic unit of life."]],
        ground_truths=["A cell is the basic unit of life."],
    )

    assert result["method"] == "error"
    assert "optional backend missing" in result["error"]


def test_ragas_docstring_does_not_reference_undeclared_eval_extra():
    from src.evaluation import ragas_test

    assert "the ``eval`` extra" not in (ragas_test.__doc__ or "")
    assert "the ``eval`` extra" not in (ragas_test.eval_path.__doc__ or "")


def test_gold_set_default():
    from src.evaluation.ragas_test import _default_gold_set

    items = _default_gold_set()
    assert len(items) >= 7, "Default gold set should have at least 7 items"
    types = {i["type"] for i in items}
    assert "tutor" in types
    assert "quiz" in types
    assert "lesson_plan" in types
