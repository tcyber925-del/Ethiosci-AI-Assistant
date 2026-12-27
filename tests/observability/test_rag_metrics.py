from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from structlog.testing import capture_logs

from src.observability import rag_metrics


def _capture(monkeypatch):
    counters = []
    gauges = []
    histograms = []
    monkeypatch.setattr(
        rag_metrics,
        "inc_counter",
        lambda name, labels=None: counters.append((name, labels)),
    )
    monkeypatch.setattr(
        rag_metrics,
        "set_gauge",
        lambda name, value, labels=None: gauges.append((name, value, labels)),
    )
    monkeypatch.setattr(
        rag_metrics,
        "observe_histogram",
        lambda name, value, labels=None: histograms.append((name, value, labels)),
    )
    return counters, gauges, histograms


def test_failure_metric_helpers_emit_expected_names(monkeypatch):
    counters, gauges, histograms = _capture(monkeypatch)

    rag_metrics.record_embedding_space_mismatch("http")
    rag_metrics.record_embedding_space_mismatch("stream")
    rag_metrics.record_topic_filter_fallback()
    rag_metrics.record_bm25_index_cleared()
    rag_metrics.record_bm25_built_from_store()
    rag_metrics.record_bm25_no_documents()
    rag_metrics.record_bm25_unreadable()
    rag_metrics.record_bm25_not_found()
    rag_metrics.record_bm25_rebuild_failed()
    rag_metrics.record_bm25_rebuild_duration(12.5)
    rag_metrics.record_reranker_skipped()
    rag_metrics.record_reranker_model_load_error()
    rag_metrics.record_reranker_fallback()

    names = [name for name, _ in counters]
    assert names == [
        "rag.embedding_space_mismatch",
        "rag.embedding_space_mismatch",
        "rag.topic_filter_excluded_all",
        "rag.bm25_index_cleared",
        "rag.bm25_built_from_store",
        "rag.bm25_build_no_documents",
        "rag.bm25_index_unreadable",
        "rag.bm25_index_not_found",
        "rag.bm25_rebuild_failed",
        "rag.reranker_skipped",
        "rag.reranker_model_load_error",
        "rag.reranker_failed_falling_back",
    ]
    assert counters[0][1] == {"source": "http"}
    assert counters[-1][1] == {"backend": "jina"}
    assert histograms == [("rag.bm25_rebuild_duration_ms", 12.5, None)]


def test_reranker_backend_records_info_gauge(monkeypatch):
    _, gauges, _ = _capture(monkeypatch)
    rag_metrics.record_reranker_backend(
        backend="none",
        gateway_backend="jina",
        enabled=True,
        cross_encoder_available=False,
    )
    name, value, labels = gauges[0]
    assert name == "rag.reranker.backend"
    assert value == 1.0
    assert labels == {
        "backend": "none",
        "gateway_backend": "jina",
        "enabled": "true",
        "cross_encoder_available": "false",
    }


def test_retrieval_eval_records_current_and_baseline_gauges(monkeypatch):
    _, gauges, _ = _capture(monkeypatch)
    report = {
        "metrics": {"recall_at_k": 1.0, "mrr": 0.833, "hit_rate": 1.0},
        "passed": False,
        "regressions": ["one"],
        "baseline": {"metrics": {"recall_at_k": 1.0, "mrr": 0.9}},
    }

    rag_metrics.record_retrieval_eval(report)

    values = {name: value for name, value, _ in gauges}
    assert values["rag.eval.recall_at_k"] == 1.0
    assert values["rag.eval.mrr"] == 0.833
    assert values["rag.eval.baseline_mrr"] == 0.9
    assert values["rag.eval.passed"] == 0.0
    assert values["rag.eval.regressions"] == 1.0


def test_publish_rag_eval_baseline_reads_committed_file(monkeypatch, tmp_path):
    _, gauges, _ = _capture(monkeypatch)
    baseline = tmp_path / "baseline.json"
    baseline.write_text('{"metrics": {"recall_at_k": 1.0, "mrr": 0.833}}')

    rag_metrics.publish_rag_eval_baseline_metrics(baseline)

    values = {name: value for name, value, _ in gauges}
    assert values == {
        "rag.eval.baseline_recall_at_k": 1.0,
        "rag.eval.baseline_mrr": 0.833,
    }


def test_publish_rag_eval_baseline_ignores_missing_file(monkeypatch, tmp_path):
    _, gauges, _ = _capture(monkeypatch)
    rag_metrics.publish_rag_eval_baseline_metrics(tmp_path / "missing.json")
    assert gauges == []


def test_stream_embedding_mismatch_is_counted(monkeypatch):
    from src.core.conversation.service import _stream_error_chunk
    from src.rag.embedding_space import EmbeddingDimensionMismatchError

    recorded = []
    monkeypatch.setattr(
        rag_metrics, "record_embedding_space_mismatch", lambda source: recorded.append(source)
    )

    chunk = _stream_error_chunk(EmbeddingDimensionMismatchError("mismatch"))

    assert chunk.metadata["error_code"] == "embedding_space_mismatch"
    assert recorded == ["stream"]


def test_embedding_mismatch_http_handler_is_counted(monkeypatch):
    import src.main as main_module
    from src.rag.embedding_space import EmbeddingDimensionMismatchError

    recorded = []
    monkeypatch.setattr(
        rag_metrics, "record_embedding_space_mismatch", lambda source: recorded.append(source)
    )
    request = SimpleNamespace(url="http://test/chat")

    import asyncio

    result = asyncio.run(
        main_module.embedding_mismatch_handler(
            request, EmbeddingDimensionMismatchError("dimension mismatch")
        )
    )

    assert result.status_code == 409
    assert recorded == ["http"]


def test_log_embedding_space_profile_logs_configured_and_stored(monkeypatch):
    from src.rag import embedding_space

    monkeypatch.setattr(embedding_space, "configured_embedding_model", lambda: "model-a")
    monkeypatch.setattr(embedding_space.settings, "embedding_dimension", 2048)
    spaces = [
        embedding_space.EmbeddingSpace(dimension=2048, model="model-a", count=10),
    ]
    vector_store = SimpleNamespace(embedding_spaces=AsyncMock(return_value=spaces))

    import asyncio

    with capture_logs() as logs:
        fields = asyncio.run(embedding_space.log_embedding_space_profile(vector_store))

    event = next(e for e in logs if e["event"] == "embedding_space_profile")
    assert event["log_level"] == "info"
    assert event["configured_model"] == "model-a"
    assert event["configured_dimension"] == 2048
    assert event["dimension"] == 2048
    assert event["models"] == ["model-a"]
    assert event["chunk_count"] == 10
    assert fields["configured_model_in_store"] is True


def test_log_embedding_space_profile_warns_on_mismatch(monkeypatch):
    from src.rag import embedding_space

    monkeypatch.setattr(embedding_space, "configured_embedding_model", lambda: "model-b")
    spaces = [embedding_space.EmbeddingSpace(dimension=384, model="model-a", count=5)]
    vector_store = SimpleNamespace(embedding_spaces=AsyncMock(return_value=spaces))

    import asyncio

    with capture_logs() as logs:
        asyncio.run(embedding_space.log_embedding_space_profile(vector_store))

    event = next(e for e in logs if e["event"] == "embedding_space_profile")
    assert event["log_level"] == "warning"
    assert event["configured_model_in_store"] is False


def test_log_embedding_space_profile_survives_db_failure(monkeypatch):
    from src.rag import embedding_space

    class BrokenStore:
        async def embedding_spaces(self):
            raise RuntimeError("db down")

    import asyncio

    with capture_logs() as logs:
        fields = asyncio.run(embedding_space.log_embedding_space_profile(BrokenStore()))

    event = next(e for e in logs if e["event"] == "embedding_space_profile")
    assert event["stored_error"] == "RuntimeError"
    assert fields["stored_error"] == "RuntimeError"


def test_retriever_topic_fallback_counts_metric(monkeypatch):
    from src.rag import retriever as retriever_module
    from src.rag.retriever import Retriever

    counter = MagicMock()
    monkeypatch.setattr(retriever_module, "record_topic_filter_fallback", counter)
    retriever = Retriever()
    retriever.embedder = AsyncMock()
    retriever.embedder.embed_text.return_value = [0.1] * 384
    retriever.vector_store = AsyncMock()
    retriever.vector_store.query.return_value = {
        "documents": [],
        "metadatas": [],
        "distances": [],
        "ids": [],
    }
    monkeypatch.setattr(retriever_module, "logger", MagicMock())

    import asyncio

    asyncio.run(retriever.retrieve("question", grade_level=10, topic="Missing"))

    counter.assert_called_once()


def test_bm25_missing_and_unreadable_are_counted(monkeypatch, tmp_path):
    from src.retrieval import bm25

    not_found = MagicMock()
    unreadable = MagicMock()
    cleared = MagicMock()
    monkeypatch.setattr(bm25, "record_bm25_not_found", not_found)
    monkeypatch.setattr(bm25, "record_bm25_unreadable", unreadable)
    monkeypatch.setattr(bm25, "record_bm25_index_cleared", cleared)

    index = bm25.BM25Index(persist_path=str(tmp_path / "missing.pkl"))
    index._load()
    assert not_found.call_count == 1

    bad = tmp_path / "bad.pkl"
    bad.write_bytes(b"not a pickle")
    bad_index = bm25.BM25Index(persist_path=str(bad))
    assert bad_index.is_stale("stamp") is True
    assert unreadable.call_count == 1

    bad_index.clear()
    assert cleared.call_count == 1


def test_publish_latest_rag_eval_report_ignores_expired_report(monkeypatch, tmp_path):
    import json

    _, gauges, _ = _capture(monkeypatch)
    report_path = tmp_path / "rag_retrieval_report.json"
    report_path.write_text(
        json.dumps(
            {
                "generated_at": "2020-01-01T00:00:00+00:00",
                "metrics": {"recall_at_k": 0.0, "mrr": 0.0, "hit_rate": 0.0},
                "passed": False,
                "regressions": ["old failure"],
            }
        )
    )

    rag_metrics.publish_latest_rag_eval_report(report_path)

    assert gauges == []


def test_publish_latest_rag_eval_report_publishes_fresh_report(monkeypatch, tmp_path):
    import json
    from datetime import datetime, timezone

    _, gauges, _ = _capture(monkeypatch)
    report_path = tmp_path / "rag_retrieval_report.json"
    report_path.write_text(
        json.dumps(
            {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "metrics": {"recall_at_k": 1.0, "mrr": 0.833, "hit_rate": 1.0},
                "passed": False,
                "regressions": ["fresh failure"],
            }
        )
    )

    rag_metrics.publish_latest_rag_eval_report(report_path)

    values = {name: value for name, value, _ in gauges}
    assert values["rag.eval.recall_at_k"] == 1.0
    assert values["rag.eval.passed"] == 0.0


def test_publish_latest_rag_eval_report_uses_mtime_for_legacy_report(monkeypatch, tmp_path):
    import json
    import os
    import time

    _, gauges, _ = _capture(monkeypatch)
    report_path = tmp_path / "rag_retrieval_report.json"
    report_path.write_text(
        json.dumps(
            {
                "metrics": {"recall_at_k": 0.0, "mrr": 0.0, "hit_rate": 0.0},
                "passed": False,
                "regressions": ["legacy failure"],
            }
        )
    )
    stale = time.time() - 30 * 24 * 60 * 60
    os.utime(report_path, (stale, stale))

    rag_metrics.publish_latest_rag_eval_report(report_path)

    assert gauges == []


def test_write_retrieval_report_stamps_generated_at(tmp_path):
    from datetime import datetime

    from evaluation.rag.gate import write_retrieval_report

    path = write_retrieval_report(
        {
            "metrics": {"recall_at_k": 1.0, "mrr": 1.0, "hit_rate": 1.0},
            "passed": True,
            "regressions": [],
        },
        tmp_path,
    )

    import json

    report = json.loads(path.read_text())
    generated_at = datetime.fromisoformat(report["generated_at"])
    assert generated_at.tzinfo is not None


def test_publish_rag_eval_report_rejects_stale_report(monkeypatch, tmp_path):
    _, gauges, _ = _capture(monkeypatch)

    recorded = rag_metrics.publish_rag_eval_report(
        {
            "generated_at": "2020-01-01T00:00:00+00:00",
            "metrics": {"recall_at_k": 0.0, "mrr": 0.0, "hit_rate": 0.0},
            "passed": False,
            "regressions": ["old"],
        }
    )

    assert recorded is False
    assert gauges == []


async def test_admin_rag_eval_endpoint_records_fresh_report(monkeypatch):
    from fastapi import HTTPException

    from src.api import admin
    from src.observability import rag_metrics

    captured = []

    def fake_publish(report):
        captured.append(report)
        return True

    monkeypatch.setattr(rag_metrics, "publish_rag_eval_report", fake_publish)
    report = {
        "generated_at": "2026-12-27T00:00:00+00:00",
        "metrics": {"recall_at_k": 1.0, "mrr": 0.9, "hit_rate": 1.0},
        "passed": True,
        "regressions": [],
    }

    result = await admin.publish_rag_eval_report_endpoint(report, None)
    assert result["recorded"] is True
    assert captured == [report]

    monkeypatch.setattr(rag_metrics, "publish_rag_eval_report", lambda report: False)
    import pytest

    with pytest.raises(HTTPException) as exc:
        await admin.publish_rag_eval_report_endpoint(report, None)
    assert exc.value.status_code == 400
