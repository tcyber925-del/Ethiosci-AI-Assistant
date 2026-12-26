from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.telegram import bot
from src.telegram.keyboards import main_menu_keyboard, voice_menu_keyboard
from src.voice.gateways.telegram import TelegramVoiceAdapter
from src.voice.providers.types import SynthesisResult


def _callbacks(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


class TestVoiceKeyboard:
    def test_main_menu_has_voice_entry(self):
        callbacks = _callbacks(main_menu_keyboard())
        assert "voice_menu" in callbacks

    def test_voice_menu_has_all_28_voices(self):
        markup = voice_menu_keyboard()
        callbacks = _callbacks(markup)
        voice_callbacks = [c for c in callbacks if c.startswith("voice_select:")]
        assert len(voice_callbacks) == 28
        assert "voice_select:am-hamen" in voice_callbacks
        assert "voice_select:om-bikila" in voice_callbacks
        assert "voice_quiz_toggle" in callbacks
        assert "menu" in callbacks

    def test_voice_menu_marks_selected_and_quiz_mode(self):
        markup = voice_menu_keyboard(language="en", current_voice="am-nejat", voice_quiz_mode=True)
        labels = [button.text for row in markup.inline_keyboard for button in row]
        assert any("Nejat" in label and label.startswith("✅") for label in labels)
        assert any("ON" in label for label in labels)

    def test_quiz_toggle_label_off_by_default(self):
        markup = voice_menu_keyboard(language="en", voice_quiz_mode=False)
        labels = [button.text for row in markup.inline_keyboard for button in row]
        assert any("OFF" in label for label in labels)


class TestVoiceHandlers:
    async def test_voice_command_shows_menu(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(message=message)
        context = SimpleNamespace(user_data={"language": "en", "voice_id": "am-hamen"})

        await bot.voice_command(update, context)

        args, kwargs = message.reply_text.await_args
        assert "Voice Settings" in args[0]
        assert "Hamen" in args[0]
        callbacks = _callbacks(kwargs["reply_markup"])
        assert len([c for c in callbacks if c.startswith("voice_select:")]) == 28

    async def test_handle_voice_menu_replies_with_keyboard(self):
        query = SimpleNamespace(answer=AsyncMock(), message=SimpleNamespace(reply_text=AsyncMock()))
        update = SimpleNamespace(callback_query=query)
        context = SimpleNamespace(user_data={"language": "en"})

        await bot.handle_voice_menu(update, context)

        query.answer.assert_awaited_once()
        markup = query.message.reply_text.await_args.kwargs["reply_markup"]
        assert "voice_select:am-hamen" in _callbacks(markup)

    async def test_handle_voice_select_sets_voice(self):
        query = SimpleNamespace(
            answer=AsyncMock(),
            data="voice_select:om-bikila",
            edit_message_text=AsyncMock(),
            message=SimpleNamespace(reply_text=AsyncMock()),
        )
        update = SimpleNamespace(callback_query=query)
        context = SimpleNamespace(user_data={"language": "en"})

        await bot.handle_voice_select(update, context)

        assert context.user_data["voice_id"] == "om-bikila"
        query.edit_message_text.assert_awaited_once()
        assert "Bikila" in query.edit_message_text.await_args.args[0]

    async def test_handle_voice_select_rejects_unknown_voice(self):
        query = SimpleNamespace(
            answer=AsyncMock(),
            data="voice_select:not-a-voice",
            edit_message_text=AsyncMock(),
            message=SimpleNamespace(reply_text=AsyncMock()),
        )
        update = SimpleNamespace(callback_query=query)
        context = SimpleNamespace(user_data={"language": "en"})

        await bot.handle_voice_select(update, context)

        assert "voice_id" not in context.user_data
        query.message.reply_text.assert_awaited_once()

    async def test_handle_voice_quiz_toggle_flips_state(self):
        query = SimpleNamespace(
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
            message=SimpleNamespace(reply_text=AsyncMock()),
        )
        update = SimpleNamespace(callback_query=query)
        context = SimpleNamespace(user_data={"language": "en", "voice_id": "am-hamen"})

        await bot.handle_voice_quiz_toggle(update, context)
        assert context.user_data["voice_quiz_mode"] is True

        await bot.handle_voice_quiz_toggle(update, context)
        assert context.user_data["voice_quiz_mode"] is False


class TestVoiceQuizSynthesis:
    async def test_speaks_quiz_question_when_enabled(self, monkeypatch):
        fake_registry = SimpleNamespace(
            synthesize=AsyncMock(return_value=SynthesisResult(audio_bytes=b"mp3", format="mp3"))
        )
        monkeypatch.setattr(bot, "_speech_registry", fake_registry)
        message = SimpleNamespace(reply_voice=AsyncMock())
        update = SimpleNamespace(effective_message=message)
        context = SimpleNamespace(
            user_data={
                "language": "en",
                "voice_quiz_mode": True,
                "voice_id": "om-leensaa",
            }
        )

        await bot._speak_quiz_question(update, context, {"question_text": "What is a cell?"})

        fake_registry.synthesize.assert_awaited_once_with(
            "What is a cell?", language="om", voice="om-leensaa"
        )
        message.reply_voice.assert_awaited_once()

    async def test_does_not_speak_when_disabled(self, monkeypatch):
        fake_registry = SimpleNamespace(synthesize=AsyncMock())
        monkeypatch.setattr(bot, "_speech_registry", fake_registry)
        message = SimpleNamespace(reply_voice=AsyncMock())
        update = SimpleNamespace(effective_message=message)
        context = SimpleNamespace(user_data={"language": "en"})

        await bot._speak_quiz_question(update, context, {"question_text": "What is a cell?"})

        fake_registry.synthesize.assert_not_awaited()
        message.reply_voice.assert_not_awaited()


class TestTelegramAdapterVoiceMetadata:
    def test_voice_id_in_metadata(self):
        context = SimpleNamespace(
            user_data={"language": "om", "voice_id": "om-bikila", "grade_level": 10}
        )
        adapter = TelegramVoiceAdapter(context, "om")
        request = adapter.build_request((b"audio", "Akkam"))
        assert request.metadata["voice_id"] == "om-bikila"
