"""Socratic-first mode resolution across tutoring entry points."""

import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.schemas.chat import TutorRequest
from src.schemas.conversation import (
    SOCRATIC_FIRST_DEFAULT,
    ConversationRequest,
    resolve_socratic_mode,
)


class TestResolveSocraticMode:
    def test_omitted_flag_uses_socratic_default(self):
        assert resolve_socratic_mode(None) is SOCRATIC_FIRST_DEFAULT is True

    def test_explicit_socratic_mode_is_honored(self):
        assert resolve_socratic_mode(True) is True

    def test_explicit_direct_mode_is_honored(self):
        assert resolve_socratic_mode(False) is False

    def test_reveal_answer_forces_direct_mode(self):
        assert resolve_socratic_mode(True, reveal_answer=True) is False
        assert resolve_socratic_mode(None, reveal_answer=True) is False

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("true", True),
            ("1", True),
            ("false", False),
            ("0", False),
            ("", True),
            ("unknown", True),
        ],
    )
    def test_string_metadata_values(self, raw, expected):
        assert resolve_socratic_mode(raw) is expected


class TestRequestSchemas:
    def test_tutor_request_omitted_mode_is_none(self):
        assert TutorRequest(question="What is a cell?").socratic_mode is None

    def test_tutor_request_explicit_direct_mode_is_preserved(self):
        assert TutorRequest(question="What is a cell?", socratic_mode=False).socratic_mode is False


class TestGatewayPropagation:
    def test_web_adapter_preserves_omitted_mode(self):
        from src.voice.gateways.web import WebVoiceAdapter

        conv = WebVoiceAdapter().build_request(TutorRequest(question="What is a cell?"))
        assert conv.metadata["socratic_mode"] is None

    def test_web_adapter_preserves_explicit_direct_mode(self):
        from src.voice.gateways.web import WebVoiceAdapter

        conv = WebVoiceAdapter().build_request(
            TutorRequest(question="What is a cell?", socratic_mode=False)
        )
        assert conv.metadata["socratic_mode"] is False

    def test_telegram_text_adapter_preserves_omitted_mode(self):
        from src.voice.gateways.telegram import TelegramTextAdapter

        adapter = TelegramTextAdapter(SimpleNamespace(user_data={}))
        assert adapter.build_request("What is a cell?").metadata["socratic_mode"] is None

    def test_telegram_text_adapter_preserves_explicit_direct_mode(self):
        from src.voice.gateways.telegram import TelegramTextAdapter

        adapter = TelegramTextAdapter(SimpleNamespace(user_data={"socratic_mode": False}))
        assert adapter.build_request("What is a cell?").metadata["socratic_mode"] is False

    def test_mobile_adapter_preserves_omitted_mode(self):
        from src.voice.gateways.mobile import MobileVoiceAdapter

        conv = MobileVoiceAdapter().build_request((b"audio", {}))
        assert conv.metadata["socratic_mode"] is None

    def test_mobile_adapter_preserves_explicit_direct_mode(self):
        from src.voice.gateways.mobile import MobileVoiceAdapter

        conv = MobileVoiceAdapter().build_request((b"audio", {"socratic_mode": False}))
        assert conv.metadata["socratic_mode"] is False

    def test_telegram_bot_effective_mode_defaults_on(self):
        from src.telegram.bot import _effective_socratic_mode

        assert _effective_socratic_mode(SimpleNamespace(user_data={})) is True
        assert (
            _effective_socratic_mode(SimpleNamespace(user_data={"socratic_mode": False})) is False
        )


def _graph_output():
    return SimpleNamespace(
        answer="Guiding question?",
        sources=[],
        model_used="test-model",
        confidence=0.9,
        status="approved",
        requires_teacher_review=False,
        session_id="",
        socratic_mode=True,
        socratic_stage="",
        socratic_focus="",
        socratic_understanding="",
        socratic_next_question="",
        hint_level=0,
        reveal_answer=False,
        misconception_detected=False,
        misconception_correction="",
    )


class TestConversationServiceResolution:
    async def _run(self, metadata):
        import src.core.conversation.service as conv_service_module

        with patch.object(
            conv_service_module, "run_graph", new_callable=AsyncMock
        ) as mock_run_graph:
            mock_run_graph.return_value = _graph_output()
            service = conv_service_module.ConversationService()
            request = ConversationRequest(
                user_id="",
                conversation_id="",
                session_id="",
                transcript="What is a cell?",
                metadata=metadata,
            )
            await service.process(request, AsyncMock())
            return mock_run_graph.call_args.kwargs

    @pytest.mark.asyncio
    async def test_omitted_mode_uses_socratic(self):
        kwargs = await self._run({})
        assert kwargs["socratic_mode"] is True

    @pytest.mark.asyncio
    async def test_explicit_socratic_mode(self):
        kwargs = await self._run({"socratic_mode": True})
        assert kwargs["socratic_mode"] is True

    @pytest.mark.asyncio
    async def test_explicit_direct_mode(self):
        kwargs = await self._run({"socratic_mode": False})
        assert kwargs["socratic_mode"] is False

    @pytest.mark.asyncio
    async def test_reveal_answer_uses_direct_mode(self):
        kwargs = await self._run({"reveal_answer": True})
        assert kwargs["socratic_mode"] is False
        assert kwargs["reveal_answer"] is True


def test_run_graph_default_matches_policy():
    from src.graph.orchestrator import run_graph

    default = inspect.signature(run_graph).parameters["socratic_mode"].default
    assert default is SOCRATIC_FIRST_DEFAULT


def test_agent_state_default_matches_policy():
    from src.graph.state import AgentState

    assert AgentState().socratic_mode is SOCRATIC_FIRST_DEFAULT
