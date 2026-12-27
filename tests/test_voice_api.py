import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from src.api import export as export_api
from src.api import voice as voice_api
from src.api.auth import get_current_user, get_optional_current_user
from src.config import settings
from src.database.models import User, UserRole
from src.database.session import get_session
from src.main import app
from src.voice.providers.addis_realtime import RealtimeEvent
from src.voice.providers.registry import SpeechProviderRegistry
from src.voice.providers.types import SynthesisResult, TranscriptResult


@pytest.fixture(autouse=True)
def _override_auth():
    async def mock_get_current_user():
        return User(
            id=uuid4(),
            email="test@example.com",
            role=UserRole.teacher,
            is_active=True,
        )

    app.dependency_overrides[get_current_user] = mock_get_current_user
    app.dependency_overrides[get_optional_current_user] = mock_get_current_user
    yield
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_optional_current_user, None)


@pytest.fixture
def fake_speech(monkeypatch):
    fake = SimpleNamespace(
        synthesize=AsyncMock(
            return_value=SynthesisResult(
                audio_bytes=b"ID3fake-mp3",
                format="mp3",
                duration_seconds=1.5,
            )
        ),
        transcribe=AsyncMock(
            return_value=TranscriptResult(
                text="ሰላም ዓለም",
                language="am",
                language_confidence=0.98,
                duration_seconds=2.0,
            )
        ),
    )
    monkeypatch.setattr(voice_api, "_speech_registry", fake)
    monkeypatch.setattr(export_api, "_speech_registry", fake)
    return fake


@pytest.fixture
def mock_session_override():
    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_session.execute.return_value = mock_result
    mock_session.get.return_value = None

    async def _override():
        yield mock_session

    app.dependency_overrides[get_session] = _override
    yield mock_session
    app.dependency_overrides.pop(get_session, None)


class TestVoiceCatalogEndpoint:
    async def test_lists_28_voices(self):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/voice/voices")
        assert response.status_code == 200
        data = response.json()
        assert data["count"] == 28
        assert len(data["voices"]) == 28
        ids = {v["id"] for v in data["voices"]}
        assert {"am-hamen", "am-nejat", "om-bikila"}.issubset(ids)

    async def test_filters_by_language(self):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/voice/voices?language=om")
        assert response.status_code == 200
        data = response.json()
        assert data["count"] == 9
        assert all(v["language"] == "om" for v in data["voices"])

    async def test_unsupported_language_returns_400(self):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/voice/voices?language=swahili")
        assert response.status_code == 400


class TestVoiceSynthesizeEndpoint:
    async def test_synthesizes_audio(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/synthesize",
                json={"text": "ሰላም", "language": "am", "voice": "am-nejat"},
            )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("audio/mpeg")
        assert response.content == b"ID3fake-mp3"
        fake_speech.synthesize.assert_awaited_once_with("ሰላም", language="am", voice="am-nejat")

    async def test_empty_text_returns_400(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/synthesize", json={"text": "   ", "language": "am"}
            )
        assert response.status_code == 400

    async def test_invalid_voice_returns_400(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/synthesize",
                json={"text": "ሰላም", "language": "am", "voice": "nope"},
            )
        assert response.status_code == 400

    async def test_invalid_language_returns_400(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/synthesize", json={"text": "hello", "language": "fr"}
            )
        assert response.status_code == 400

    async def test_oromo_voice_without_language_selects_oromo(self, monkeypatch):
        calls = []

        class _CapturingAddis:
            async def is_available(self):
                return True

            async def synthesize(self, text, voice=None, language=None):
                calls.append((text, voice, language))
                return SynthesisResult(audio_bytes=b"ID3oromo", format="mp3")

        registry = SpeechProviderRegistry.__new__(SpeechProviderRegistry)
        registry._stt_providers = {}
        registry._tts_providers = {"addis": _CapturingAddis()}
        registry._stt_fallback_chain = []
        registry._tts_fallback_chain = ["addis"]
        registry._breakers = {}
        monkeypatch.setattr(voice_api, "_speech_registry", registry)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/synthesize",
                json={"text": "Akkam", "voice": "om-bikila"},
            )

        assert response.status_code == 200
        assert calls == [("Akkam", "om-bikila", "om")]


    async def test_text_too_long_returns_400(self, fake_speech, monkeypatch):
        monkeypatch.setattr(settings, "voice_tts_max_chars", 10)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/synthesize", json={"text": "a" * 11, "language": "am"}
            )
        assert response.status_code == 400
        fake_speech.synthesize.assert_not_awaited()

    async def test_mismatched_language_and_voice_returns_400(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/synthesize",
                json={"text": "Akkam", "language": "om", "voice": "am-hamen"},
            )
        assert response.status_code == 400
        fake_speech.synthesize.assert_not_awaited()

    async def test_provider_error_hides_upstream_detail(self, fake_speech):
        fake_speech.synthesize.side_effect = RuntimeError("upstream body secret")
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/synthesize", json={"text": "ሰላም", "language": "am"}
            )
        assert response.status_code == 500
        assert "upstream body secret" not in response.text


class TestVoiceTranscribeEndpoint:
    async def test_transcribes_audio(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/transcribe",
                files={"audio": ("sample.wav", b"RIFF" + b"\x00" * 40, "audio/wav")},
                data={"language": "am"},
            )
        assert response.status_code == 200
        data = response.json()
        assert data["text"] == "ሰላም ዓለም"
        assert data["language"] == "am"
        fake_speech.transcribe.assert_awaited_once()
        kwargs = fake_speech.transcribe.await_args.kwargs
        assert kwargs["language"] == "am"
        assert kwargs["mime_type"] == "audio/wav"

    async def test_empty_audio_returns_400(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/transcribe",
                files={"audio": ("empty.wav", b"", "audio/wav")},
            )
        assert response.status_code == 400

    async def test_invalid_language_returns_400(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/transcribe",
                files={"audio": ("sample.wav", b"RIFF" + b"\x00" * 40, "audio/wav")},
                data={"language": "fr"},
            )
        assert response.status_code == 400
        fake_speech.transcribe.assert_not_awaited()

    async def test_oromo_voice_infers_stt_language(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/transcribe",
                files={"audio": ("sample.wav", b"RIFF" + b"\x00" * 40, "audio/wav")},
                data={"voice": "om-bikila"},
            )
        assert response.status_code == 200
        assert fake_speech.transcribe.await_args.kwargs["language"] == "om"


    async def test_upload_over_api_limit_returns_400(self, fake_speech, monkeypatch):
        monkeypatch.setattr(settings, "voice_api_max_upload_bytes", 10)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/transcribe",
                files={"audio": ("sample.wav", b"RIFF" + b"\x00" * 20, "audio/wav")},
            )
        assert response.status_code == 400
        fake_speech.transcribe.assert_not_awaited()

    async def test_mismatched_language_and_voice_returns_400(self, fake_speech):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/voice/transcribe",
                files={"audio": ("sample.wav", b"RIFF" + b"\x00" * 40, "audio/wav")},
                data={"language": "am", "voice": "om-bikila"},
            )
        assert response.status_code == 400
        fake_speech.transcribe.assert_not_awaited()


class _FakeRealtimeSession:
    def __init__(self, *, ready_error=None, responses=None):
        self.model = "test-realtime-model"
        self.connected = False
        self.closed = False
        self.sent_audio: list[bytes] = []
        self._ready_error = ready_error
        self._responses = list(responses or [])
        self._queue = None

    async def connect(self):
        self.connected = True
        self._queue = asyncio.Queue()
        return self

    async def wait_ready(self, timeout=10.0):
        if self._ready_error:
            raise self._ready_error
        return RealtimeEvent(setup_complete=True)

    async def send_audio(self, data: bytes):
        self.sent_audio.append(data)
        if self._responses:
            await self._queue.put(self._responses.pop(0))

    async def recv_event(self):
        return await self._queue.get()

    async def close(self):
        self.closed = True


class TestVoiceRealtimeWebSocket:
    def _patch_auth(self, monkeypatch):
        async def fake_auth(websocket):
            return SimpleNamespace(id=uuid4())

        monkeypatch.setattr(voice_api, "_authenticate_websocket", fake_auth)

    def test_bridges_client_audio_and_provider_events(self, monkeypatch):
        self._patch_auth(monkeypatch)
        fake_session = _FakeRealtimeSession(
            responses=[
                RealtimeEvent(
                    audio=b"\x03\x04",
                    text="hi",
                    turn_complete=True,
                    usage={"total": 1},
                )
            ]
        )
        monkeypatch.setattr(voice_api, "_create_realtime_session", lambda: fake_session)

        client = TestClient(app)
        try:
            with client.websocket_connect("/voice/realtime?token=test-token") as ws:
                assert ws.receive_json() == {
                    "type": "ready",
                    "model": "test-realtime-model",
                }
                ws.send_bytes(b"\x00\x01")
                response = ws.receive_json()
                assert response["type"] == "response"
                assert response["audio_b64"] == base64.b64encode(b"\x03\x04").decode()
                assert response["text"] == "hi"
                assert response["turn_complete"] is True
                assert response["usage"] == {"total": 1}

                ws.send_json({"type": "ping"})
                assert ws.receive_json() == {"type": "pong"}
                ws.send_json(
                    {
                        "type": "audio",
                        "data": base64.b64encode(b"\x05\x06").decode(),
                    }
                )
        finally:
            client.close()

        assert fake_session.connected is True
        assert fake_session.sent_audio == [b"\x00\x01", b"\x05\x06"]
        assert fake_session.closed is True

    def test_missing_token_is_rejected(self):
        client = TestClient(app)
        try:
            with client.websocket_connect("/voice/realtime") as ws:
                error = ws.receive_json()
                assert error["type"] == "error"
                assert error["code"] == "auth_missing_token"
                with pytest.raises(WebSocketDisconnect) as exc_info:
                    ws.receive_json()
        finally:
            client.close()
        assert exc_info.value.code == 4401

    def test_provider_connect_error_is_reported(self, monkeypatch):
        self._patch_auth(monkeypatch)
        fake_session = _FakeRealtimeSession(ready_error=RuntimeError("upstream down"))
        monkeypatch.setattr(voice_api, "_create_realtime_session", lambda: fake_session)

        client = TestClient(app)
        try:
            with client.websocket_connect("/voice/realtime?token=test-token") as ws:
                error = ws.receive_json()
                assert error == {"type": "error", "error": "Realtime service unavailable"}
                with pytest.raises(WebSocketDisconnect) as exc_info:
                    ws.receive_json()
        finally:
            client.close()
        assert exc_info.value.code == 1011
        assert fake_session.closed is True


class TestAudioExport:
    async def test_quiz_audio_export(self, fake_speech, mock_session_override, monkeypatch):
        quiz_id = uuid4()
        question = SimpleNamespace(
            question_type="multiple_choice",
            question_text="What is a cell?",
            options=["A) Nucleus", "B) Cytoplasm"],
            correct_answer="A",
            explanation="The nucleus is the control center.",
        )
        mock_session_override.get.return_value = SimpleNamespace(
            title="Cell Quiz", grade_level=10, topic="Cell Biology"
        )
        result = MagicMock()
        result.scalars.return_value.all.return_value = [question]
        mock_session_override.execute.return_value = result

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(f"/export/quiz/{quiz_id}?format=audio&language=am")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("audio/mpeg")
        assert f'filename="quiz_{quiz_id}.mp3"' in response.headers["content-disposition"]
        fake_speech.synthesize.assert_awaited_once()
        text = fake_speech.synthesize.await_args.args[0]
        assert "What is a cell?" in text
        assert "The nucleus is the control center." in text
        assert "A) Nucleus" in text
        assert "A) A)" not in text

    async def test_lesson_plan_audio_export(self, fake_speech, mock_session_override):
        lesson_id = uuid4()
        mock_session_override.get.return_value = SimpleNamespace(
            grade_level=9,
            topic="Photosynthesis",
            objective="Understand photosynthesis",
            prior_knowledge="Plants",
            explanation="Plants convert light to energy.",
            activities=[{"title": "Leaf experiment", "duration": "20 min"}],
            assessment="Short quiz",
            homework="Read chapter 2",
            teacher_notes="Prepare leaves",
        )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(
                f"/export/lesson-plan/{lesson_id}?format=audio&voice=am-hamen"
            )

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("audio/mpeg")
        assert f'filename="lesson_plan_{lesson_id}.mp3"' in response.headers["content-disposition"]
        kwargs = fake_speech.synthesize.await_args.kwargs
        assert kwargs["voice"] == "am-hamen"
        text = fake_speech.synthesize.await_args.args[0]
        assert "Photosynthesis" in text
        assert "Leaf experiment" in text


    async def test_audio_export_requires_authentication(
        self, fake_speech, mock_session_override
    ):
        quiz_id = uuid4()
        mock_session_override.get.return_value = SimpleNamespace(
            title="Cell Quiz", grade_level=10, topic="Cell Biology"
        )
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        mock_session_override.execute.return_value = result
        saved = app.dependency_overrides.pop(get_optional_current_user, None)
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.get(f"/export/quiz/{quiz_id}?format=audio&language=am")
        finally:
            if saved is not None:
                app.dependency_overrides[get_optional_current_user] = saved
        assert response.status_code == 401
        fake_speech.synthesize.assert_not_awaited()

    async def test_audio_export_rejects_invalid_voice(
        self, fake_speech, mock_session_override
    ):
        quiz_id = uuid4()
        mock_session_override.get.return_value = SimpleNamespace(
            title="Cell Quiz", grade_level=10, topic="Cell Biology"
        )
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        mock_session_override.execute.return_value = result
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(
                f"/export/quiz/{quiz_id}?format=audio&language=am&voice=bogus"
            )
        assert response.status_code == 400
        fake_speech.synthesize.assert_not_awaited()

    async def test_audio_export_rejects_mismatched_language_and_voice(
        self, fake_speech, mock_session_override
    ):
        quiz_id = uuid4()
        mock_session_override.get.return_value = SimpleNamespace(
            title="Cell Quiz", grade_level=10, topic="Cell Biology"
        )
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        mock_session_override.execute.return_value = result
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(
                f"/export/quiz/{quiz_id}?format=audio&language=om&voice=am-hamen"
            )
        assert response.status_code == 400
        fake_speech.synthesize.assert_not_awaited()

    async def test_audio_export_hides_provider_error_detail(
        self, fake_speech, mock_session_override
    ):
        quiz_id = uuid4()
        mock_session_override.get.return_value = SimpleNamespace(
            title="Cell Quiz", grade_level=10, topic="Cell Biology"
        )
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        mock_session_override.execute.return_value = result
        fake_speech.synthesize.side_effect = RuntimeError("upstream body secret")
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(f"/export/quiz/{quiz_id}?format=audio&language=am")
        assert response.status_code == 500
        assert "upstream body secret" not in response.text
