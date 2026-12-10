import pytest
from pydantic import SecretStr

from app.core.config import settings


@pytest.fixture(autouse=True)
def disable_live_ai(monkeypatch):
    # Tests must never spend a real key inherited from the developer's environment.
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "")


@pytest.fixture(autouse=True)
def disable_live_telegram(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_USE_BOT", False)
    monkeypatch.setattr(settings, "TELEGRAM_SESSION", SecretStr(""))
