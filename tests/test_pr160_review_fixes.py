"""Regression tests for PR #160 review findings (Medium/High)."""

import base64
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from structlog.testing import capture_logs

from src.config import settings
from src.llm.manager import ProviderManager
from src.llm.providers.addis_ai import AddisAIProvider
from src.voice.providers.addis import AddisProvider
from src.voice.providers.registry import SpeechProviderRegistry
from src.voice.providers.types import SynthesisResult, detect_transcript_language


class _FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return self._responses.pop(0)

    async def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return self._responses.pop(0)


class _FakeStreamResponse:
    def __init__(self, lines, status_code=200):
        self._lines = lines
        self.status_code = status_code

    async def aiter_lines(self):
        for line in self._lines:
            yield line


def _addis_llm(monkeypatch, responses):
    monkeypatch.setattr(settings, "addis_ai_api_key", "sk-test")
    monkeypatch.setattr(settings, "addis_api_key", "")
    provider = AddisAIProvider()

    class _Client:
        def __init__(self):
            self.responses = list(responses)
            self.calls = []

        async def post(self, url, **kwargs):
            self.calls.append(("post", url, kwargs))
            return self.responses.pop(0)

        def stream(self, method, url, **kwargs):
            self.calls.append(("stream", url, kwargs))
            response = self.responses.pop(0)

            class _Ctx:
                async def __aenter__(self):
                    return response

                async def __aexit__(self, *args):
                    return False

            return _Ctx()

        async def aclose(self):
            return None

    fake = _Client()
    provider._client = fake
    return provider, fake


class TestProviderErrorSanitization:
    async def test_addis_llm_chat_error_omits_response_body(self, monkeypatch):
        body = "student secret prompt echo"
        provider, _ = _addis_llm(
            monkeypatch, [httpx.Response(400, text=body)]
        )
        with capture_logs() as logs:
            with pytest.raises(RuntimeError) as exc_info:
                await provider.chat([{"role": "user", "content": "Hi"}])
        assert body not in str(exc_info.value)
        assert all(body not in json.dumps(log) for log in logs)

    async def test_addis_llm_stream_error_omits_upstream_message(self, monkeypatch):
        lines = [json.dumps({"error": {"message": "student PII echo"}})]
        provider, _ = _addis_llm(monkeypatch, [_FakeStreamResponse(lines)])

        async def _consume():
            async for _ in provider.chat_stream([{"role": "user", "content": "Hi"}]):
                pass

        with pytest.raises(RuntimeError) as exc_info:
            await _consume()
        assert "student PII echo" not in str(exc_info.value)

    async def test_addis_voice_stt_error_omits_response_body(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        body = "student PII echo"
        fake = _FakeClient([httpx.Response(500, text=body)])
        monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: fake)
        with capture_logs() as logs:
            with pytest.raises(RuntimeError) as exc_info:
                await AddisProvider().transcribe(b"audio", language="am")
        assert body not in str(exc_info.value)
        assert all(body not in json.dumps(log) for log in logs)

    async def test_addis_voice_tts_error_omits_response_body(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        body = "student PII echo"
        fake = _FakeClient([httpx.Response(500, text=body)])
        monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: fake)
        with capture_logs() as logs:
            with pytest.raises(RuntimeError) as exc_info:
                await AddisProvider().synthesize("ሰላም", language="am")
        assert body not in str(exc_info.value)
        assert all(body not in json.dumps(log) for log in logs)

    async def test_manager_failure_omits_raw_provider_error(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        monkeypatch.setattr(settings, "addis_api_key", "")
        monkeypatch.setattr(settings, "openrouter_api_key", None)
        manager = ProviderManager()

        class _LeakyProvider:
            name = "ollama"

            async def is_available(self):
                return True

            async def chat(self, **kwargs):
                raise RuntimeError("apiKey=sk-secret student PII echo")

        manager._providers = {"ollama": _LeakyProvider()}
        manager._fallback_chain = ["ollama"]
        with capture_logs() as logs:
            with pytest.raises(ConnectionError) as exc_info:
                await manager.route([{"role": "user", "content": "Hi"}])
        assert "sk-secret" not in str(exc_info.value)
        assert "student PII" not in str(exc_info.value)
        assert all("sk-secret" not in json.dumps(log) for log in logs)
        assert all("student PII" not in json.dumps(log) for log in logs)


class TestAddisLlmLanguage:
    async def test_language_marker_sets_target_language(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_ai_target_language", "am")
        provider, fake = _addis_llm(
            monkeypatch,
            [httpx.Response(200, json={"response_text": "Akkam"})],
        )
        await provider.chat(
            [
                {"role": "system", "content": "__language__:om"},
                {"role": "system", "content": "Be concise"},
                {"role": "user", "content": "Hi"},
            ]
        )
        payload = fake.calls[0][2]["json"]
        assert payload["target_language"] == "om"
        assert "__language__" not in payload.get("system", "")

    async def test_english_marker_raises_not_implemented(self, monkeypatch):
        provider, _ = _addis_llm(monkeypatch, [])
        with pytest.raises(NotImplementedError):
            await provider.chat(
                [
                    {"role": "system", "content": "__language__:en"},
                    {"role": "user", "content": "Hi"},
                ]
            )

    async def test_manager_skips_addis_for_english_request(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_ai_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_api_key", "")
        monkeypatch.setattr(settings, "openrouter_api_key", None)
        manager = ProviderManager()

        class _FailingOllama:
            name = "ollama"

            async def is_available(self):
                return True

            async def chat(self, **kwargs):
                raise RuntimeError("ollama down")

        class _RecordingAddis:
            name = "addis"

            def __init__(self):
                self.calls = []

            async def is_available(self):
                return True

            async def chat(self, **kwargs):
                self.calls.append(kwargs)
                return SimpleNamespace(content="wrong", model="addis/x", usage={})

        addis = _RecordingAddis()
        manager._providers = {"ollama": _FailingOllama(), "addis": addis}
        manager._fallback_chain = ["ollama", "addis"]
        with pytest.raises(ConnectionError):
            await manager.route(
                [
                    {
                        "role": "system",
                        "content": "Generate all content in English.",
                    },
                    {"role": "user", "content": "Explain cells"},
                ]
            )
        assert addis.calls == []

    async def test_manager_passes_language_marker_to_addis_for_oromo(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_ai_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_api_key", "")
        monkeypatch.setattr(settings, "openrouter_api_key", None)
        manager = ProviderManager()

        class _FailingOllama:
            name = "ollama"

            async def is_available(self):
                return True

            async def chat(self, **kwargs):
                raise RuntimeError("ollama down")

        class _RecordingAddis:
            name = "addis"

            def __init__(self):
                self.messages = None

            async def is_available(self):
                return True

            async def chat(self, messages, **kwargs):
                self.messages = messages
                return SimpleNamespace(content="Akkam", model="addis/x", usage={})

        addis = _RecordingAddis()
        manager._providers = {"ollama": _FailingOllama(), "addis": addis}
        manager._fallback_chain = ["ollama", "addis"]
        result = await manager.route(
            [
                {"role": "system", "content": "Respond entirely in Afaan Oromo."},
                {"role": "user", "content": "Kana ibsi"},
            ]
        )
        assert result["content"] == "Akkam"
        assert any(
            msg.get("content") == "__language__:om" for msg in addis.messages
        )


class TestOromoHeuristic:
    @pytest.mark.parametrize(
        "text",
        [
            "Good question about blood",
            "Look at the food and blood",
            "The roots absorb water and minerals",
            "Blood is pumped by the heart",
        ],
    )
    def test_english_science_sentences_are_not_oromo(self, text):
        assert detect_transcript_language(text) == "en"

    @pytest.mark.parametrize(
        "text",
        [
            "Akkam, akkam jirta? Ani barataa dha.",
            "Magaalaa guddaa dha",
            "Barsiisaan barattoota barsiisa",
        ],
    )
    def test_oromo_sentences_still_detected(self, text):
        assert detect_transcript_language(text) == "om"


class TestRegistryInputValidation:
    async def test_invalid_voice_does_not_trip_breaker(self):
        class _Addis:
            async def is_available(self):
                return True

            async def synthesize(self, text, voice=None, language=None):
                if voice and voice != "am-hamen":
                    raise ValueError("Unknown Addis voice_id")
                return SynthesisResult(audio_bytes=b"mp3", format="mp3")

        registry = SpeechProviderRegistry.__new__(SpeechProviderRegistry)
        registry._stt_providers = {}
        registry._tts_providers = {"addis": _Addis()}
        registry._stt_fallback_chain = []
        registry._tts_fallback_chain = ["addis"]
        registry._breakers = {}

        with pytest.raises(ValueError, match="Unknown voice_id"):
            await registry.synthesize("ሰላም", voice="bogus")
        breaker = registry._breakers.get("addis")
        assert breaker is None or breaker.failure_count == 0

    async def test_mismatched_voice_language_rejected_without_breaker(self):
        async def synthesize(self, text, voice=None, language=None):  # pragma: no cover
            return SynthesisResult(audio_bytes=b"mp3", format="mp3")

        registry = SpeechProviderRegistry.__new__(SpeechProviderRegistry)
        registry._stt_providers = {}
        registry._tts_providers = {"addis": SimpleNamespace(is_available=AsyncMock(return_value=True), synthesize=synthesize)}
        registry._stt_fallback_chain = []
        registry._tts_fallback_chain = ["addis"]
        registry._breakers = {}

        with pytest.raises(ValueError, match="does not match"):
            await registry.synthesize("ሰላም", language="om", voice="am-hamen")
        assert "addis" not in registry._breakers


class TestOromoAgentsAndSafety:
    async def test_diagnostic_agent_oromo_instruction(self):
        from src.agents.diagnostic_assessment import DiagnosticAgent

        router = AsyncMock()
        router.route.return_value = {"content": '{"assessments": [], "answer_key": ""}'}
        agent = DiagnosticAgent(llm_router=router)
        await agent.generate(grade_level=10, topics=["Cells"], language="om")
        messages = router.route.await_args.kwargs["messages"]
        assert "Afaan Oromo" in messages[1]["content"]

    async def test_quiz_agent_oromo_instruction(self):
        from src.agents.quiz import QuizAgent

        router = AsyncMock()
        agent = QuizAgent(llm_router=router, adapter=AsyncMock())
        agent.adapter.search = AsyncMock(return_value=[])
        agent._call_llm = AsyncMock(
            return_value={"content": '{"title": "Q", "questions": []}', "model": "m"}
        )
        await agent.generate(grade_level=10, topic="Cells", language="om")
        assert "Afaan Oromo" in agent._call_llm.await_args.kwargs["user_message"]

    async def test_lesson_planner_oromo_instruction(self):
        from src.agents.lesson_planner import LessonPlannerAgent

        router = AsyncMock()
        agent = LessonPlannerAgent(llm_router=router)
        agent._call_llm = AsyncMock(
            return_value={
                "content": json.dumps(
                    {
                        "objective": "o",
                        "prior_knowledge": "p",
                        "explanation": "e",
                        "activities": [],
                        "assessment": "a",
                    }
                ),
                "model": "m",
            }
        )
        await agent.generate(grade_level=10, topic="Cells", language="om")
        assert "Afaan Oromo" in agent._call_llm.await_args.kwargs["user_message"]

    async def test_parent_summary_oromo_instruction(self):
        from src.agents.parent_summary import ParentSummaryAgent

        router = AsyncMock()
        agent = ParentSummaryAgent(llm_router=router)
        agent._call_llm = AsyncMock(return_value={"content": "summary", "model": "m"})
        await agent.generate_summary(
            student_name="Ada",
            grade_level=10,
            records=[],
            profile=SimpleNamespace(weak_areas=[]),
            week_start=datetime(2026, 1, 1),
            week_end=datetime(2026, 1, 7),
            language="om",
        )
        assert "Afaan Oromo" in agent._call_llm.await_args.kwargs["user_message"]

    async def test_safety_agent_recognizes_oromo(self):
        from src.agents.safety import SafetyAgent

        router = AsyncMock()
        router.route.return_value = {
            "content": '{"safe": true, "issues": [], "score": 1.0, "suggestions": []}',
            "model": "m",
        }
        agent = SafetyAgent(llm_router=router)
        await agent.review("Akkam", language="om")
        prompt = router.route.await_args.kwargs["messages"][0]["content"]
        assert "Afaan Oromo" in prompt

    async def test_safety_node_oromo_prompt(self):
        from src.graph.nodes.safety import SAFETY_PROMPT_OM, SafetyNode
        from src.graph.state import AgentState

        router = AsyncMock()
        router.route.return_value = {
            "content": '{"safe": true, "issues": [], "score": 1.0, "suggestions": []}',
            "model": "m",
        }
        state = AgentState(user_message="q", draft="Akkam", language="om")
        await SafetyNode(router)(state)
        prompt = router.route.await_args.args[0][0]["content"]
        assert prompt == SAFETY_PROMPT_OM.format(language="Afaan Oromo")


class TestStartupCanonicalKey:
    async def test_startup_uses_canonical_addis_key(self, monkeypatch):
        monkeypatch.setattr(settings, "secret_key", "test-secret-not-default")
        monkeypatch.setattr(settings, "addis_api_key", "")
        monkeypatch.setattr(settings, "addis_ai_api_key", "sk-canonical")

        class _FakeResponse:
            status_code = 200

        class _FakeAsyncClient:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url):
                return _FakeResponse()

        import src.guardrails.startup as startup

        monkeypatch.setattr(startup.httpx, "AsyncClient", _FakeAsyncClient)
        with capture_logs() as logs:
            await startup.run_startup_checks()
        events = {entry.get("event") for entry in logs}
        assert "voice_addis_available" in events


class TestTelegramAudioFormat:
    async def test_reply_audio_uses_result_format_and_mime(self, monkeypatch):
        from src.telegram import voice_handler

        saved = {}
        monkeypatch.setattr(
            voice_handler._audio_storage,
            "save",
            AsyncMock(side_effect=lambda **kwargs: saved.update(kwargs)),
        )
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        monkeypatch.setattr(
            voice_handler,
            "async_session_factory",
            MagicMock(return_value=MagicMock(return_value=session)),
        )
        reply_voice = AsyncMock()
        message = SimpleNamespace(reply_voice=reply_voice)
        await voice_handler._reply_audio(
            message, b"RIFFfake", "hello", "am", audio_format="wav"
        )
        sent_audio = reply_voice.await_args.kwargs["voice"]
        assert sent_audio.name == "reply.wav"
        assert saved["mime_type"] == "audio/wav"

    async def test_stream_voice_turn_returns_audio_format(self, monkeypatch):
        from src.telegram import voice_handler

        b64 = base64.b64encode(b"audio").decode()

        async def fake_stream(conv_request, db):
            yield f"data: {json.dumps({'delta': '', 'node': 'audio', 'done': False, 'error': None, 'status': False, 'audio_b64': b64, 'metadata': {'audio_format': 'wav'}})}\n\n"
            yield f"data: {json.dumps({'delta': '', 'done': True, 'error': None, 'status': False, 'metadata': {'session_id': 's'}})}\n\n"

        monkeypatch.setattr(voice_handler._conversation_service, "voice_turn_stream", fake_stream)
        processing = SimpleNamespace(edit_text=AsyncMock())
        text, audio, session_id, audio_format = await voice_handler._stream_voice_turn(
            "req", None, processing
        )
        assert audio == b"audio"
        assert session_id == "s"
        assert audio_format == "wav"


class TestQuizReadAloudOromo:
    async def test_quiz_read_aloud_preserves_oromo_without_voice(self, monkeypatch):
        import io

        from src.telegram import bot

        captured = {}

        async def fake_synthesize(text, language=None, voice=None):
            captured["language"] = language
            captured["voice"] = voice
            return SynthesisResult(audio_bytes=b"mp3", format="mp3")

        monkeypatch.setattr(bot._speech_registry, "synthesize", fake_synthesize)
        message = SimpleNamespace(reply_voice=AsyncMock())
        update = SimpleNamespace(effective_message=message)
        context = SimpleNamespace(
            user_data={"voice_quiz_mode": True, "language": "om"}
        )
        await bot._speak_quiz_question(
            update, context, {"question_text": "Maali?"}
        )
        assert captured["language"] == "om"
        assert message.reply_voice.await_args.kwargs["voice"] is not None
        # sanity: BytesIO is importable
        assert io.BytesIO
