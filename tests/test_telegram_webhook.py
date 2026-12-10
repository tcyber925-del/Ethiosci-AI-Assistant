import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from src.config import settings
from src.main import app
from telegram import Bot

TOKEN = "123456:TEST_TOKEN"


class _FakeTelegramApp:
    def __init__(self):
        self.bot = Bot(TOKEN)
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.done = asyncio.Event()
        self.processed = []

    async def process_update(self, update):
        self.started.set()
        await self.release.wait()
        self.processed.append(update)
        self.done.set()

    def create_task(self, coro, update=None, **_kwargs):
        return asyncio.create_task(coro)


def _message_update(update_id: int = 1, chat_id: int = 42) -> dict:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": 0,
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": chat_id, "is_bot": False, "first_name": "Test"},
            "text": "What is photosynthesis?",
        },
    }


@pytest.fixture
def telegram_app():
    fake = _FakeTelegramApp()
    app.state.telegram_bot = fake
    app.state.telegram_chat_locks = {}
    app.state.telegram_chat_counts = {}
    yield fake
    del app.state.telegram_bot
    del app.state.telegram_chat_locks
    del app.state.telegram_chat_counts


@pytest.fixture(autouse=True)
def no_webhook_secret(monkeypatch):
    monkeypatch.setattr(settings, "telegram_webhook_secret", "")


@pytest.mark.asyncio
async def test_webhook_acknowledges_before_slow_handler_finishes(telegram_app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/webhook", json=_message_update())

    assert response.status_code == 200
    await asyncio.wait_for(telegram_app.started.wait(), timeout=1)
    assert telegram_app.processed == []

    telegram_app.release.set()
    await asyncio.wait_for(telegram_app.done.wait(), timeout=1)
    assert len(telegram_app.processed) == 1


@pytest.mark.asyncio
async def test_webhook_rejects_wrong_secret(telegram_app, monkeypatch):
    monkeypatch.setattr(settings, "telegram_webhook_secret", "expected")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/webhook", json=_message_update())

    assert response.status_code == 403
    assert telegram_app.processed == []


@pytest.mark.asyncio
async def test_webhook_returns_503_without_bot_app(monkeypatch):
    monkeypatch.setattr(app.state, "telegram_bot", None, raising=False)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/webhook", json=_message_update())

    assert response.status_code == 503
