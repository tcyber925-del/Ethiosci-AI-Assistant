from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from src.api import export as export_api
from src.api import voice as voice_api
from src.api.auth import get_current_user
from src.database.models import User, UserRole
from src.database.session import get_session
from src.main import app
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
    yield
    app.dependency_overrides.pop(get_current_user, None)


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
