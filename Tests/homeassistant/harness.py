"""In-process engine harness: real contract, real provider validation and APNs wire builder."""

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _load  # noqa: E402

core = _load.core()
apns = _load.provider().apns
contract, engine_module, storage, view = core.contract, core.engine, core.storage, core.view

USER = "fixture-user"
KEY = "custom:fixture:20261220T140000Z"


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


class FixtureAPNs:
    """Provider stand-in: validates each envelope as the provider does, then scripts APNs answers."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.transport = apns.FixtureTransport()
        self.sender = apns.Sender(transport=self.transport, environment="development",
                                  bundle_id="com.example.homeassistantaddon", signer=apns.FixtureSigner())
        self.envelopes = []
        self.raise_next = False

    def script(self, *responses):
        self.transport._responses.extend(responses)

    @property
    def pushes(self):
        return [request["body"]["aps"] for request in self.transport.requests]

    async def __call__(self, envelope):
        apns.validate_envelope(envelope, environment="development", now=self.clock().timestamp())
        self.envelopes.append(envelope)
        result = await self.sender.send(envelope)
        return engine_module.ProviderResult(result.outcome, result.status, result.reason, result.apns_id,
                                            result.retry_after)


def make(now=datetime(2026, 12, 20, 14, 30, tzinfo=timezone.utc), environment="development"):
    clock = Clock(now)
    provider = FixtureAPNs(clock)
    saves = []

    async def save():
        saves.append(1)

    engine = engine_module.Engine(storage.new_registry(), provider, environment, clock=clock, save=save)
    return engine, provider, clock


def run(coroutine):
    return asyncio.run(coroutine)


async def registered(engine, *, os_version="18.2", enabled=True, token="ab" * 32):
    status = await engine.register_device(USER, device_id=None, name="Fixture phone", app_id="com.example.homeassistantaddon",
                                          environment="development", os_version=os_version, activities_enabled=enabled,
                                          activity_types=["custom"], custom_layout=view.LAYOUT_VERSION)
    if token:
        await engine.set_push_to_start_token(USER, status["device_id"], token)
    return status["device_id"]


def content(items=("bio", "paper"), title="Fixture"):
    """A small view whose rows name ``items``, so tests can tell versions apart."""
    return {"template": "fixture", "blocks": [
        {"type": "rows", "items": [{"label": item, "value": "1"} for item in items]},
        {"type": "header", "symbol": "house.fill", "title": title},
    ]}


def labels(state):
    """The row labels of a ``HomeActivity.ContentState`` built from ``content``."""
    return [item["label"] for item in state["view"]["blocks"][0]["items"]]


def request(event, device_id, items=("bio", "paper"), key=KEY, **extra):
    raw = {"schema_version": 2, "device_id": device_id, "activity_key": key, "activity_type": "custom", **extra}
    if event != "end":
        raw["content"] = content(items)
    return contract.parse_request(event, raw)
