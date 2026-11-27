import asyncio
from typing import ClassVar

import pytest

from rsi import models as models_module
from rsi.config import load_config
from rsi.models import Models, Plan

GOOD = '{"strokes": [{"points": [{"x": 1, "y": 1}, {"x": 2, "y": 2}]}]}'


class FlakyProvider:
    """Fails the way a live endpoint does, reply by reply."""

    replies: ClassVar[list] = []

    def __init__(self, timeout_seconds: float) -> None:
        self.calls = 0

    async def complete(self, model, system, contents, schema) -> str:
        self.calls += 1
        reply = self.replies[self.calls - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply


def _models(monkeypatch, replies, timeout_seconds=5.0) -> Models:
    async def no_wait(seconds):
        return None

    monkeypatch.setattr(models_module.asyncio, "sleep", no_wait)
    monkeypatch.setitem(models_module.PROVIDERS, "flaky", FlakyProvider)
    FlakyProvider.replies = replies
    config = load_config()
    config["models"] |= {"flaky": {"planner": "p"}, "timeout_seconds": timeout_seconds, "attempts": 3}
    return Models(config, "flaky")


def test_a_failed_call_and_a_reply_off_the_schema_are_each_tried_again(monkeypatch):
    models = _models(monkeypatch, [ConnectionError("reset"), "not json", GOOD])
    plan, raw = asyncio.run(models.plan("draw a cat"))
    assert isinstance(plan, Plan) and raw == GOOD and models.provider.calls == 3


def test_the_last_failure_is_raised(monkeypatch):
    models = _models(monkeypatch, [ConnectionError("1"), ConnectionError("2"), ConnectionError("3")])
    with pytest.raises(ConnectionError, match="3"):
        asyncio.run(models.plan("draw a cat"))
