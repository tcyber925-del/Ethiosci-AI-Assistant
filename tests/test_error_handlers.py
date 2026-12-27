"""Error handlers must log the request path without query-string PII."""

from types import SimpleNamespace

from starlette.requests import Request

from src.core.errors import AppError
from src.rag.embedding_space import EmbeddingDimensionMismatchError


class _RecordingLogger:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def warning(self, event: str, **fields):
        self.events.append((event, fields))

    def exception(self, event: str, **fields):
        self.events.append((event, fields))


def _request(path: str = "/api/v1/retrieval/search", route_path: str | None = None) -> Request:
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"q=private+student+question",
        "headers": [],
        "client": ("test", 123),
        "server": ("test", 80),
        "root_path": "",
    }
    if route_path is not None:
        scope["route"] = SimpleNamespace(path=route_path)
    return Request(scope)


async def test_app_error_handler_logs_path_without_query_string(monkeypatch):
    from src import main

    logger = _RecordingLogger()
    monkeypatch.setattr(main, "logger", logger)

    response = await main.app_error_handler(_request(), AppError("bad_request", "bad", status=400))

    assert response.status_code == 400
    event, fields = next(e for e in logger.events if e[0] == "app_error")
    assert fields["path"] == "/api/v1/retrieval/search"
    assert "private" not in str(fields)
    assert "q=" not in str(fields)


async def test_embedding_mismatch_handler_logs_path_without_query_string(monkeypatch):
    from src import main

    logger = _RecordingLogger()
    monkeypatch.setattr(main, "logger", logger)

    response = await main.embedding_mismatch_handler(
        _request(), EmbeddingDimensionMismatchError("dimension mismatch")
    )

    assert response.status_code == 409
    event, fields = next(e for e in logger.events if e[0] == "embedding_space_mismatch")
    assert fields["path"] == "/api/v1/retrieval/search"
    assert "private" not in str(fields)
    assert "q=" not in str(fields)


async def test_generic_error_handler_logs_path_without_query_string(monkeypatch):
    from src import main

    logger = _RecordingLogger()
    monkeypatch.setattr(main, "logger", logger)

    response = await main.generic_error_handler(_request(), RuntimeError("boom"))

    assert response.status_code == 500
    event, fields = next(e for e in logger.events if e[0] == "unhandled_error")
    assert fields["path"] == "/api/v1/retrieval/search"
    assert "private" not in str(fields)
    assert "q=" not in str(fields)


async def test_handlers_log_route_template_not_path_identifiers(monkeypatch):
    from src import main

    logger = _RecordingLogger()
    monkeypatch.setattr(main, "logger", logger)
    request = _request(
        path="/api/v1/parent/children/student-123/progress",
        route_path="/api/v1/parent/children/{student_id}/progress",
    )

    await main.app_error_handler(request, AppError("bad_request", "bad", status=400))
    await main.embedding_mismatch_handler(
        request, EmbeddingDimensionMismatchError("dimension mismatch")
    )
    await main.generic_error_handler(request, RuntimeError("boom"))

    for _, fields in logger.events:
        assert fields["path"] == "/api/v1/parent/children/{student_id}/progress"
        assert "student-123" not in str(fields)
