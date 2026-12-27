import base64
import json

import httpx
import pytest

from src.config import settings
from src.voice.catalog import (
    DEFAULT_VOICE_BY_LANGUAGE,
    VOICE_CATALOG,
    default_voice_for_language,
    get_voice,
    is_valid_voice,
    voice_language,
    voices_for_language,
)
from src.voice.providers import AddisProvider, addis_realtime
from src.voice.providers.addis_realtime import (
    AddisRealtimeSession,
    build_realtime_url,
    decode_realtime_event,
    encode_audio_chunk,
)
from src.voice.providers.registry import SpeechProviderRegistry
from src.voice.providers.types import SynthesisResult


class _FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return self._responses.pop(0)

    async def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return self._responses.pop(0)


class TestVoiceCatalog:
    def test_has_28_voices_with_language_split(self):
        assert len(VOICE_CATALOG) == 28
        assert len(voices_for_language("am")) == 19
        assert len(voices_for_language("om")) == 9
        assert len({v.id for v in VOICE_CATALOG}) == 28

    def test_defaults_and_lookups(self):
        assert default_voice_for_language("am") == "am-hamen"
        assert default_voice_for_language("om") == "om-bikila"
        assert DEFAULT_VOICE_BY_LANGUAGE == {"am": "am-hamen", "om": "om-bikila"}
        assert get_voice("am-hamen").name == "Hamen"
        assert get_voice("om-bikila").language == "om"
        assert is_valid_voice("am-hamen") is True
        assert is_valid_voice("bogus") is False
        assert voice_language("om-leta") == "om"
        assert voice_language("bogus") is None

    def test_voice_label_contains_metadata(self):
        voice = get_voice("am-hamen")
        assert "Hamen" in voice.label()
        assert "Amharic" in voice.label()
        assert "female" in voice.label()


class TestAddisProviderExtended:
    async def test_synthesize_oromo_uses_oromo_default_voice(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        payload = base64.b64encode(b"audio").decode()
        fake = _FakeClient(
            [
                httpx.Response(
                    201,
                    json={
                        "status": "success",
                        "data": {
                            "audio": f"data:audio/mpeg;base64,{payload}",
                            "duration_seconds": 1.0,
                        },
                    },
                )
            ]
        )
        monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: fake)

        result = await AddisProvider().synthesize("Akkam", language="om")

        assert result.audio_bytes == b"audio"
        body = fake.calls[0][2]["json"]
        assert body["language"] == "om"
        assert body["voice_id"] == "om-bikila"

    async def test_synthesize_infers_oromo_from_voice(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        payload = base64.b64encode(b"audio").decode()
        fake = _FakeClient(
            [
                httpx.Response(
                    201,
                    json={"data": {"audio": f"data:audio/mpeg;base64,{payload}"}},
                )
            ]
        )
        monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: fake)

        await AddisProvider().synthesize("Akkam", voice="om-leensaa")

        body = fake.calls[0][2]["json"]
        assert body["language"] == "om"
        assert body["voice_id"] == "om-leensaa"

    async def test_unknown_voice_raises_value_error(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        with pytest.raises(ValueError, match="Unknown Addis voice_id"):
            await AddisProvider().synthesize("ሰላም", voice="bogus", language="am")

    async def test_transcribe_oromo_sends_om_language_code(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        fake = _FakeClient(
            [
                httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "data": {
                            "transcription": "Akkam",
                            "usage_metadata": {"totalBilledDuration": "3s"},
                        },
                        "confidence": 0.9,
                    },
                )
            ]
        )
        monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: fake)

        result = await AddisProvider().transcribe(b"audio", language="om")

        assert result.language == "om"
        request_data = json.loads(fake.calls[0][2]["data"]["request_data"])
        assert request_data == {"language_code": "om"}

    async def test_transcribe_none_tags_oromo_transcript(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        fake = _FakeClient(
            [
                httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "data": {
                            "transcription": "Akkam, akkam jirta? Ani barataa dha.",
                            "usage_metadata": {"totalBilledDuration": "3s"},
                        },
                        "confidence": 0.9,
                    },
                )
            ]
        )
        monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: fake)

        result = await AddisProvider().transcribe(b"audio")

        request_data = json.loads(fake.calls[0][2]["data"]["request_data"])
        assert request_data == {"language_code": "am"}
        assert result.language == "om"

    async def test_transcribe_none_still_tags_english_as_en(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        fake = _FakeClient(
            [
                httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "data": {
                            "transcription": "Good morning, how are you today?",
                            "usage_metadata": {"totalBilledDuration": "2s"},
                        },
                        "confidence": 0.9,
                    },
                )
            ]
        )
        monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: fake)

        result = await AddisProvider().transcribe(b"audio")

        assert result.language == "en"

    async def test_provider_get_voices_and_info(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_api_key", "sk-test")
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        provider = AddisProvider()
        assert len(provider.get_voices()) == 28
        assert len(provider.get_voices("om")) == 9
        info = provider.get_info()
        assert "om" in info.supported_languages


class TestRealtimeProtocol:
    def test_build_url_encodes_key(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_ai_realtime_url", "wss://relay.example/ws")
        url = build_realtime_url("sk test/key")
        assert url == "wss://relay.example/ws?apiKey=sk%20test%2Fkey"

    def test_build_url_requires_key(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        monkeypatch.setattr(settings, "addis_api_key", "")
        with pytest.raises(RuntimeError, match="not configured"):
            build_realtime_url()

    def test_encode_audio_chunk_envelope(self):
        envelope = json.loads(encode_audio_chunk(b"\x01\x02", sample_rate=16000))
        assert envelope["mimeType"] == "audio/pcm;rate=16000"
        assert base64.b64decode(envelope["data"]) == b"\x01\x02"

    def test_decode_setup_and_status_handshake(self):
        assert decode_realtime_event({"setupComplete": True}).setup_complete is True
        status = decode_realtime_event({"type": "status", "message": "Ready to start conversation"})
        assert status.setup_complete is True

    def test_decode_audio_text_turn_usage(self):
        audio = base64.b64encode(b"\x03\x04").decode()
        event = decode_realtime_event(
            {
                "serverContent": {
                    "turnComplete": True,
                    "modelTurn": {
                        "parts": [
                            {"inlineData": {"data": audio}},
                            {"text": "hi"},
                        ]
                    },
                },
                "usageMetadata": {"totalBilledAudioDurationSeconds": 1.2},
            }
        )
        assert event.audio == b"\x03\x04"
        assert event.text == "hi"
        assert event.turn_complete is True
        assert event.usage["totalBilledAudioDurationSeconds"] == 1.2

    def test_decode_error_and_invalid_json(self):
        event = decode_realtime_event(
            {"error": {"message": "bad key", "status": "UNAUTHENTICATED"}}
        )
        assert event.error == "bad key"
        invalid = decode_realtime_event("not-json")
        assert invalid.error

    async def test_session_connect_send_receive_close(self, monkeypatch):
        sent = []
        incoming = [
            json.dumps({"setupComplete": True}),
            json.dumps(
                {
                    "serverContent": {
                        "modelTurn": {
                            "parts": [{"inlineData": {"data": base64.b64encode(b"out").decode()}}]
                        },
                        "turnComplete": True,
                    }
                }
            ),
        ]

        class _FakeWS:
            async def send(self, data):
                sent.append(data)

            async def recv(self):
                return incoming.pop(0)

            async def close(self):
                sent.append("closed")

        class _FakeWebsockets:
            async def connect(self, url):
                sent.append(("connect", url))
                return _FakeWS()

        monkeypatch.setattr(addis_realtime, "websockets", _FakeWebsockets())
        session = AddisRealtimeSession(api_key="sk-test")
        async with session:
            ready = await session.wait_ready(timeout=1.0)
            assert ready.setup_complete is True
            await session.send_audio(b"\x00\x01")
            events = [event async for event in session.receive_audio()]
            assert events[0].audio == b"out"
            assert events[0].turn_complete is True

        assert sent[0] == ("connect", "wss://relay.addisassistant.com/ws?apiKey=sk-test")
        envelope = json.loads(sent[1])
        assert envelope["mimeType"] == "audio/pcm;rate=16000"
        assert sent[-1] == "closed"

    async def test_session_missing_websockets_package(self, monkeypatch):
        monkeypatch.setattr(addis_realtime, "websockets", None)
        session = AddisRealtimeSession(api_key="sk-test")
        with pytest.raises(RuntimeError, match="websockets package"):
            await session.connect()


class TestRegistryRouting:
    async def test_om_voice_without_language_resolves_oromo(self):
        calls = []

        class _CapturingAddis:
            async def is_available(self):
                return True

            async def synthesize(self, text, voice=None, language=None):
                calls.append((text, voice, language))
                return SynthesisResult(audio_bytes=b"mp3", format="mp3")

        registry = SpeechProviderRegistry.__new__(SpeechProviderRegistry)
        registry._stt_providers = {}
        registry._tts_providers = {"addis": _CapturingAddis()}
        registry._stt_fallback_chain = []
        registry._tts_fallback_chain = ["addis"]
        registry._breakers = {}

        await registry.synthesize("Akkam", voice="om-bikila")

        assert calls == [("Akkam", "om-bikila", "om")]

    async def test_addis_voice_not_forwarded_and_om_clamped_on_fallback(self):
        calls = []

        class _FailingAddis:
            async def is_available(self):
                return True

            async def synthesize(self, text, voice=None, language=None):
                calls.append(("addis", text, voice, language))
                raise RuntimeError("addis down")

        class _FallbackTTS:
            async def is_available(self):
                return True

            async def synthesize(self, text, voice=None, language=None):
                calls.append(("edge-tts", text, voice, language))
                return SynthesisResult(audio_bytes=b"mp3", format="mp3")

        registry = SpeechProviderRegistry.__new__(SpeechProviderRegistry)
        registry._stt_providers = {}
        registry._tts_providers = {
            "addis": _FailingAddis(),
            "edge-tts": _FallbackTTS(),
        }
        registry._stt_fallback_chain = []
        registry._tts_fallback_chain = ["addis", "edge-tts"]
        registry._breakers = {}

        result = await registry.synthesize("Akkam", language="om", voice="om-bikila")

        assert result.audio_bytes == b"mp3"
        assert calls[0] == ("addis", "Akkam", "om-bikila", "om")
        assert calls[1] == ("edge-tts", "Akkam", None, "en")
