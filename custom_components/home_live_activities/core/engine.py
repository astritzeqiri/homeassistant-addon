"""Device registry and idempotent Live Activity lifecycle.

The engine owns the persisted registry (see ``storage.py``) and is the only code
that decides whether a push is sent. It runs on the Home Assistant event loop.
Each activity on each phone has its own lock, held while its push is with the provider,
so a slow push delays only that activity. Registry changes between two awaits need no
lock. Each dispatch is persisted before the provider is called, so a restart cannot
repeat a start that may have been sent.

Identifiers are kept apart:

* ``device_id`` is this integration's opaque phone registration, bound to an HA user.
* ``activity_key`` is the business key, such as ``custom:washer:20261220T140000Z``. A record is
  scoped to ``(installation, device_id, activity_key)``.
* ``lifecycle_id`` is issued for each start and is placed in the ActivityKit attributes.
* ``activitykit_id`` and push tokens come from the phone and are stored separately.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from secrets import token_hex
from typing import Any
from uuid import uuid4
from weakref import WeakValueDictionary

from . import contract, notifications, view
from .contract import ContractError, DispatchRequest

MAX_DEVICES_PER_USER = 8
MAX_DEVICES = 32
# Only for one-off starts sent by an action; see ``_schedule_retry``.
MAX_ATTEMPTS = 5
# How many due activities one ``process_due`` pushes at the same time.
DUE_CONCURRENCY = 8
ONE_OFF_PREFIX = "custom:live_update:"
REQUEST_ID_MEMORY = 32
HISTORY_LIMIT = 20
END_GRACE = timedelta(hours=1)
TERMINAL_RETENTION = timedelta(days=7)
# When a phone has not confirmed a start, the optional ordinary notification goes out in this window.
FALLBACK_AFTER = timedelta(minutes=3)
FALLBACK_UNTIL = timedelta(minutes=15)
DEVICE_TOMBSTONE_RETENTION = timedelta(days=30)
OPEN_PHASES = ("starting", "active", "ending")
TERMINAL_PHASES = ("ended", "expired", "failed")
DEVICE_STATES = ("active", "stale", "ended", "dismissed")
BLOCKED_START = (
    "awaiting_push_to_start_token", "provider_not_configured", "environment_mismatch",
    "live_activities_disabled", "push_to_start_token_rejected", "not_supported_by_app",
)
# A phone registered before the app reported capabilities can draw nothing this
# integration sends.
LEGACY_CAPABILITIES = {"activity_types": [], "custom_layout": 0}


def capabilities(activity_types: Any = None, custom_layout: Any = None) -> dict[str, Any]:
    """Validate what the app on a phone can draw."""
    if activity_types is None:
        return dict(LEGACY_CAPABILITIES)
    if not isinstance(activity_types, (list, tuple)) or len(activity_types) > 16 or not all(
            isinstance(item, str) and 0 < len(item) <= 32 for item in activity_types):
        raise ContractError("invalid_field", "activity_types must list activity type names")
    if isinstance(custom_layout, bool) or not isinstance(custom_layout, int) or not 0 <= custom_layout <= 1000:
        custom_layout = 0
    # Unknown names from a newer app are kept, so the registry needs no change to learn them.
    return {"activity_types": sorted(set(activity_types)), "custom_layout": custom_layout}


def supports(device: dict[str, Any], activity_type: str = "custom") -> bool:
    """Whether the app on this phone can draw the blocks this integration sends."""
    caps = device.get("capabilities", LEGACY_CAPABILITIES)
    return activity_type in caps["activity_types"] and caps["custom_layout"] >= view.MIN_LAYOUT_VERSION


@dataclass(frozen=True)
class ProviderResult:
    """A classified provider answer. ``accepted`` means APNs accepted the request, not delivery."""

    outcome: str  # accepted | retry | ambiguous | rejected | token_invalid
    status: int | None = None
    reason: str | None = None
    apns_id: str | None = None
    retry_after: int | None = None


Provider = Callable[[dict[str, Any]], Awaitable[ProviderResult]]


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def scope(device_id: str, activity_key: str) -> str:
    return f"{device_id}|{activity_key}"


class Engine:
    def __init__(
        self,
        data: dict[str, Any],
        provider: Provider | None,
        provider_environment: str | None,
        *,
        clock: Callable[[], datetime] = _now_utc,
        save: Callable[[], Awaitable[None]] | None = None,
        new_id: Callable[[], str] = lambda: str(uuid4()).upper(),
    ) -> None:
        self.data = data
        self.provider = provider
        self.provider_environment = provider_environment
        # What the provider said it accepts beyond the first envelope version; see its FEATURES.
        self.provider_features: frozenset[str] = frozenset()
        # Gives the phone short access to a protected picture. Set by the runtime.
        self.sign_image: Callable[[str], str] = lambda path: path
        self._clock = clock
        self._save = save
        self._new_id = new_id
        # One lock per activity and phone, or per live update tag, for as long as someone uses it.
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._removing: set[str] = set()
        for record in self._open_records():
            self._recover_interrupted(record)

    # Registry -------------------------------------------------------------

    @property
    def installation_id(self) -> str:
        return self.data["installation_id"]

    def _lock(self, name: str) -> asyncio.Lock:
        lock = self._locks.get(name)
        if lock is None:
            lock = self._locks[name] = asyncio.Lock()
        return lock

    def _record_lock(self, record: dict[str, Any]) -> asyncio.Lock:
        return self._lock(scope(record["device_id"], record["activity_key"]))

    def live_lock(self, tag: str) -> asyncio.Lock:
        """Serialises live updates sent by action, so two calls for one tag start one activity."""
        return self._lock(f"live|{tag}")

    def _device(self, user_id: str | None, device_id: Any) -> dict[str, Any]:
        """Return a device owned by ``user_id``. ``None`` is an admin or system caller."""
        device = self.data["devices"].get(device_id) if isinstance(device_id, str) else None
        if (device is None or device_id in self._removing
                or (user_id is not None and device["user_id"] != user_id)):
            raise ContractError("not_found", "device is not registered for this user")
        return device

    async def register_device(
        self, user_id: str, *, device_id: str | None, name: str, app_id: str, environment: str,
        os_version: str, activities_enabled: bool, activity_types: list[str] | None = None,
        custom_layout: int | None = None,
    ) -> dict[str, Any]:
        if environment not in contract.ENVIRONMENTS:
            raise ContractError("invalid_field", "environment must be development or production")
        caps = capabilities(activity_types, custom_layout)
        now = contract.iso(self._clock())
        devices = self.data["devices"]
        device = devices.get(device_id) if device_id else None
        if device is None or device["user_id"] != user_id:
            if sum(item["user_id"] == user_id for item in devices.values()) >= MAX_DEVICES_PER_USER or len(devices) >= MAX_DEVICES:
                raise ContractError("not_allowed", "too many registered devices")
            device_id = token_hex(16)
            device = devices[device_id] = {
                "user_id": user_id, "registered_at": now, "push_to_start": None,
                "push_to_start_generation": 0, "display_name": None, "notifications": None, "offered": [],
            }
        device.update(
            name=name[:64], app_id=app_id[:155], environment=environment, os_version=os_version[:16],
            activities_enabled=activities_enabled, updated_at=now, capabilities=caps,
        )
        await self._persist()
        await self.flush_device(device_id)
        return self.device_status(user_id, device_id)

    async def set_push_to_start_token(self, user_id: str, device_id: str, token: str) -> dict[str, Any]:
        token = self._token(token)
        device = self._device(user_id, device_id)
        current = device.get("push_to_start")
        if current is None or current["token"] != token:
            device["push_to_start_generation"] += 1
            device["push_to_start"] = {
                "token": token, "generation": device["push_to_start_generation"],
                "updated_at": contract.iso(self._clock()),
            }
        # Read before saving: a push in flight can reject this token meanwhile.
        generation = device["push_to_start"]["generation"]
        await self._persist()
        await self.flush_device(device_id)
        return {"generation": generation}

    async def associate(
        self, user_id: str, device_id: str, lifecycle_id: str, *, activitykit_id: str | None,
        token: str | None, state: str,
    ) -> dict[str, Any]:
        """Bind a phone-observed activity and its current update token to a lifecycle."""
        if state not in DEVICE_STATES:
            raise ContractError("invalid_field", "state must be active, stale, ended or dismissed")
        token = self._token(token) if token is not None else None
        lifecycle_id = lifecycle_id.upper()
        self._device(user_id, device_id)["updated_at"] = contract.iso(self._clock())
        record = self._by_lifecycle(device_id, lifecycle_id)
        if record is None:
            return {"status": "unknown"}
        async with self._record_lock(record):
            if record["lifecycle_id"] != lifecycle_id:
                return {"status": "unknown"}  # Replaced by a restore while waiting.
            now = self._clock()
            record["observed_at"] = contract.iso(now)
            record["device_state"] = state
            if activitykit_id:
                record["activitykit_id"] = activitykit_id[:64]
            if record["phase"] in TERMINAL_PHASES:
                await self._persist()
                return {"status": "ended"}
            if state in ("ended", "dismissed"):
                self._finish(record, "ended", f"{state}_on_device")
                record["update_token"] = None
                await self._persist()
                return {"status": "ended"}
            if record["status"] in ("accepted_by_provider", "start_unconfirmed", "awaiting_update_token"):
                self._note(record, "observed_on_device")
            if token is not None and (record["update_token"] or {}).get("token") != token:
                record["update_token_generation"] += 1
                record["update_token"] = {"token": token, "generation": record["update_token_generation"]}
            await self._persist()
            generation = (record["update_token"] or {}).get("generation")
            if record["pending"] is not None and record["update_token"] is not None:
                await self._deliver(record)
            return {"status": "ended" if record["phase"] in TERMINAL_PHASES else "active", "token_generation": generation}

    async def remove_device(self, user_id: str | None, device_id: str) -> None:
        """End what can still be ended, then purge tokens and keep a bounded tombstone."""
        self._device(user_id, device_id)
        # Refuse new activities and tokens while pushes already in flight finish.
        self._removing.add(device_id)
        try:
            for record in self._open_records(device_id=device_id):
                async with self._record_lock(record):
                    if record["phase"] in OPEN_PHASES:
                        await self._end_record(record, "immediate", reason="device_removed")
            for record in self._records(device_id=device_id):
                record["update_token"] = None
                record["pending"] = None
                record["outbox"] = None
                if record["phase"] in OPEN_PHASES:
                    self._finish(record, "expired", "device_removed")
            del self.data["devices"][device_id]
            self.data["removed_devices"][device_id] = contract.iso(self._clock())
            await self._persist()
        finally:
            self._removing.discard(device_id)

    async def remove_users(self, known: set[str]) -> list[str]:
        """Remove the phones of Home Assistant users that no longer exist, and return their IDs."""
        gone = [ident for ident, device in self.data["devices"].items()
                if device["user_id"] not in known and ident not in self._removing]
        for device_id in gone:
            await self.remove_device(None, device_id)
        return gone

    def device_ready(self, device: dict[str, Any]) -> str | None:
        """Why a new activity cannot be sent to this phone now, or None when it can."""
        if self.provider is None or self.provider_environment is None:
            return "provider_not_configured"
        if device["environment"] != self.provider_environment:
            return "environment_mismatch"
        if not device["activities_enabled"]:
            return "live_activities_disabled"
        if not supports(device):
            # An older app cannot decode this type, so nothing would appear. Updating
            # the app re-registers it, and flush_device then retries the start.
            return "not_supported_by_app"
        if device["push_to_start"] is None:
            return "awaiting_push_to_start_token"
        return None

    def device_status(self, user_id: str | None, device_id: str) -> dict[str, Any]:
        device = self._device(user_id, device_id)
        activities = [
            self._summary(record) for record in sorted(
                self._records(device_id=device_id), key=lambda item: item["created_at"], reverse=True)
        ][:10]
        return {
            "installation_id": self.installation_id,
            "device_id": device_id,
            "environment": device["environment"],
            "provider_environment": self.provider_environment,
            "activities_enabled": device["activities_enabled"],
            "push_to_start_token": "registered" if device["push_to_start"] else "missing",
            "push_to_start_generation": (device["push_to_start"] or {}).get("generation"),
            "capabilities": device.get("capabilities", LEGACY_CAPABILITIES),
            "activities": activities,
            "name": notifications.display_name(device),
            "notifications": notifications.blocker(device, self.provider_environment) or "ready",
        }

    # Phones and ordinary notifications ----------------------------------------

    async def set_notifications(self, user_id: str, device_id: str, allowed: bool, token: str | None) -> dict[str, Any]:
        """Store whether this phone allows notifications and its current APNs device token."""
        token = self._token(token) if token is not None else None
        device = self._device(user_id, device_id)
        current = device.get("notifications") or {}
        if current.get("allowed") != allowed or current.get("token") != token:
            device["notifications"] = {"allowed": bool(allowed), "token": token,
                                       "updated_at": contract.iso(self._clock())}
            await self._persist()
        return {"notifications": notifications.blocker(device, self.provider_environment) or "ready"}

    async def rename_device(self, device_id: str, name: str | None) -> dict[str, Any]:
        """Give a phone an administrator's name, or ``None`` to use the name the app reports.

        The app's own name is kept separately, so a later registration does not undo a rename.
        """
        name = name.strip() if isinstance(name, str) else None
        if name is not None and len(name) > notifications.NAME_LIMIT:
            raise ContractError("invalid_field", f"a phone name is at most {notifications.NAME_LIMIT} characters")
        device = self._device(None, device_id)
        if name and any(notifications.display_name(other).casefold() == name.casefold()
                        for ident, other in self.data["devices"].items() if ident != device_id):
            raise ContractError("invalid_field", "another phone already has this name")
        device["display_name"] = name or None
        await self._persist()
        return {"device_id": device_id, "name": notifications.display_name(device)}

    async def notify(self, note: notifications.Notification) -> dict[str, Any]:
        """Send one ordinary notification to each selected phone. Nothing is queued or retried later."""
        ids = notifications.resolve(self.data["devices"], note.targets)
        features = self.provider_features
        image = note.image
        if image and image.startswith(notifications.SIGNED_IMAGES):
            image = self.sign_image(image)
        results = []
        for device_id in ids:
            device = self.data["devices"].get(device_id)
            if device is None:
                continue  # Removed while an earlier phone's notification was being sent.
            entry = {"device_id": device_id, "name": notifications.display_name(device)}
            reason = notifications.blocker(device, self.provider_environment if self.provider else None)
            if reason:
                results.append({**entry, "status": reason})
                continue
            token = device["notifications"]["token"]
            envelope = notifications.envelope(
                note, dispatch_id=self._new_id(), environment=device["environment"], token=token,
                sent_at=self._clock(), installation_id=self.installation_id, features=features, image=image)
            if "actions" in envelope["notification"]:
                notifications.offer(device, envelope["dispatch_id"], note, contract.iso(self._clock()))
                await self._persist()  # The phone may answer before the provider does.
            result = await self._call(envelope)
            if result.outcome == "retry":
                # The provider refused before sending, so the same dispatch ID is safe to try once more.
                await asyncio.sleep(min(result.retry_after or 1, 2))
                result = await self._call(envelope)
            status = {"accepted": "accepted_by_provider", "token_invalid": "notification_token_rejected",
                      "ambiguous": "uncertain", "rejected": "apns_rejected"}.get(result.outcome, "delivery_failed")
            if result.outcome == "token_invalid" and device["notifications"].get("token") == token:
                device["notifications"]["token"] = None
            device["last_notification"] = {"at": contract.iso(self._clock()), "status": status}
            results.append({**entry, "status": status, **({"reason": result.reason} if result.reason and status != "accepted_by_provider" else {})})
        await self._persist()
        dropped = notifications.unsupported(note, features)
        return {"sent": sum(item["status"] == "accepted_by_provider" for item in results), "devices": results,
                **({"not_supported_by_provider": dropped} if dropped else {})}

    async def press_notification(self, user_id: str, device_id: str, notification_id: str, action: str,
                                 request_id: str) -> tuple[str, dict[str, Any] | None]:
        """Check a notification button pressed on this user's phone. The event data is returned once."""
        device = self._device(user_id, device_id)
        status, data = notifications.pressed(device, notification_id, action, request_id)
        if data is not None:
            data["device_id"] = device_id
            await self._persist()
        return status, data

    # Dispatch ---------------------------------------------------------------

    async def restore(self, user_id: str, device_id: str, lifecycle_id: str,
                      content: dict[str, Any]) -> dict[str, Any]:
        """Explicitly replace a dismissed lifecycle, once, without extending its deadline.

        The runner must first check the definition, current condition and run.
        Comparing the old lifecycle makes a double tap or uncertain retry harmless.
        """
        self._device(user_id, device_id)
        record = self._by_lifecycle(device_id, lifecycle_id.upper())
        if record is None:
            return {"status": "closed"}
        async with self._record_lock(record):
            device = self._device(user_id, device_id)
            if record["lifecycle_id"] != lifecycle_id.upper():
                return {"status": "closed"}  # Another tap restored it while this one waited.
            if record["status"] != "dismissed_on_device":
                return {"status": "not_dismissed"}
            if contract.parse_utc(record["deadline"], "deadline") <= self._clock():
                return {"status": "closed"}
            state = contract.content_state(content)
            new_id = self._new_id()
            attrs = contract.attributes(new_id, content["template"], self.installation_id)
            contract.check_activity_size(attrs, state)
            record.update(lifecycle_id=new_id, attributes=attrs, content=content, content_state=state,
                          phase="starting", ended_at=None, observed_at=None, device_state=None,
                          activitykit_id=None, update_token=None, update_token_generation=0,
                          pending=None, outbox=None, request_ids=[], pushed_at=None, fallback=None)
            self._note(record, "scheduled")
            await self._attempt_start(record, device)
            return self._result(record, "scheduled")

    async def start(self, request: DispatchRequest) -> dict[str, Any]:
        async with self._lock(scope(request.device_id, request.activity_key)):
            device = self._device(None, request.device_id)
            key = scope(request.device_id, request.activity_key)
            record = self.data["activities"].get(key)
            if record and request.request_id and request.request_id in record["request_ids"]:
                return self._result(record, "duplicate")
            if record and record["phase"] in (*TERMINAL_PHASES, "ending"):
                # A finished business key is never reopened, so a late retry cannot
                # resurrect yesterday's reminder. A new key starts a new activity.
                return self._result(record, "rejected", "ended")
            assert request.content is not None
            state = contract.content_state(request.content)
            now = self._clock()
            if record:
                self._remember(record, request.request_id)
                if record["content_state"] == state:
                    await self._persist()
                    return self._result(record, "duplicate")
                return await self._update_record(record, request, state)

            deadline = min(request.deadline or now + contract.MAX_ACTIVE_LIFETIME, now + contract.MAX_ACTIVE_LIFETIME)
            if deadline <= now:
                raise ContractError("expired", "deadline has passed")
            lifecycle_id = self._new_id()
            attrs = contract.attributes(lifecycle_id, request.content["template"], self.installation_id)
            contract.check_activity_size(attrs, state)
            alert = request.alert or contract.default_alert(request.content)
            record = self.data["activities"][key] = {
                "device_id": request.device_id, "activity_key": request.activity_key,
                "activity_type": request.activity_type, "lifecycle_id": lifecycle_id,
                "phase": "starting", "status": "scheduled", "created_at": contract.iso(now),
                "updated_at": contract.iso(now), "deadline": contract.iso(deadline), "ended_at": None,
                "content": request.content, "content_state": state, "attributes": attrs,
                "alert": alert.wire(),
                "stale_minutes": request.stale_minutes or contract.STALE_MINUTES, "pushed_at": None,
                "fallback": "armed" if request.fallback_notification else None,
                "last_issued_at": contract.iso(request.issued_at), "activitykit_id": None,
                "observed_at": None, "device_state": None, "update_token": None,
                "update_token_generation": 0, "pending": None, "outbox": None,
                "request_ids": [], "history": [],
            }
            self._remember(record, request.request_id)
            self._note(record, "scheduled")
            await self._attempt_start(record, device)
            return self._result(record, "scheduled")

    async def update(self, request: DispatchRequest) -> dict[str, Any]:
        async with self._lock(scope(request.device_id, request.activity_key)):
            self._device(None, request.device_id)
            record = self.data["activities"].get(scope(request.device_id, request.activity_key))
            if record is None:
                raise ContractError("not_found", "no activity with this key")
            if request.request_id and request.request_id in record["request_ids"]:
                return self._result(record, "duplicate")
            if record["phase"] in TERMINAL_PHASES or record["phase"] == "ending":
                return self._result(record, "rejected", "ended")
            assert request.content is not None
            self._remember(record, request.request_id)
            return await self._update_record(record, request, contract.content_state(request.content))

    async def end(self, request: DispatchRequest) -> dict[str, Any]:
        async with self._lock(scope(request.device_id, request.activity_key)):
            self._device(None, request.device_id)
            record = self.data["activities"].get(scope(request.device_id, request.activity_key))
            if record is None:
                return {"status": "not_found", "activity_key": request.activity_key}
            if request.request_id and request.request_id in record["request_ids"]:
                return self._result(record, "duplicate")
            if record["phase"] in TERMINAL_PHASES or record["phase"] == "ending":
                return self._result(record, "duplicate")
            if self._is_stale(record, request.issued_at):
                return self._result(record, "rejected", "stale")
            self._remember(record, request.request_id)
            state = contract.content_state(request.content) if request.content else None
            await self._end_record(record, request.dismissal, state=state)
            return self._result(record, "ending" if record["phase"] == "ending" else "ended")

    async def flush_device(self, device_id: str) -> None:
        """Retry blocked starts after a registration change."""
        def blocked(record: dict[str, Any]) -> bool:
            return (record["phase"] == "starting" and record["outbox"] is None
                    and record["status"] in BLOCKED_START + ("scheduled",))

        for record in self._open_records(device_id=device_id):
            if not blocked(record):
                continue
            async with self._record_lock(record):
                device = self.data["devices"].get(device_id)
                if device is not None and device_id not in self._removing and blocked(record):
                    await self._attempt_start(record, device)

    async def process_due(self) -> None:
        """Apply deadlines, bounded retries and retention. Call about once a minute."""
        limit = asyncio.Semaphore(DUE_CONCURRENCY)

        async def due(record: dict[str, Any]) -> None:
            async with limit:
                lock = self._record_lock(record)
                if lock.locked():
                    return  # Its push is with the provider now; look again next minute.
                async with lock:
                    await self._process_record(record)

        results = await asyncio.gather(*(due(record) for record in self._open_records()), return_exceptions=True)
        self._prune(self._clock())
        await self._persist()
        for error in results:
            if isinstance(error, BaseException):
                raise error

    async def _process_record(self, record: dict[str, Any]) -> None:
        device = self.data["devices"].get(record["device_id"])
        if record["phase"] not in OPEN_PHASES or device is None or record["device_id"] in self._removing:
            return
        self._recover_interrupted(record)
        now = self._clock()
        deadline = contract.parse_utc(record["deadline"], "deadline")
        outbox = record["outbox"]
        if record["phase"] == "starting" and now >= deadline:
            record["outbox"] = None
            self._finish(record, "expired", "start_window_closed")
        elif record["phase"] == "active" and now >= deadline:
            await self._end_record(record, "immediate", reason="deadline")
        elif record["phase"] == "ending" and now >= deadline + END_GRACE and outbox is None:
            self._finish(record, "expired", "expired_without_update_token")
        elif outbox and (outbox["next_attempt_at"] is None
                         or contract.parse_utc(outbox["next_attempt_at"], "next") <= now):
            if record["phase"] == "starting":
                await self._attempt_start(record, device, retry=True)
            else:
                await self._deliver(record, retry=True)
        elif record["phase"] == "starting" and outbox is None and record["status"] in BLOCKED_START:
            await self._attempt_start(record, device)
        elif self._needs_refresh(record, now, deadline):
            record["pending"] = {"event": "update", "content_state": record["content_state"], "dismissal": None,
                                 "refresh": True}
            await self._deliver(record)
        if record["fallback"] == "armed" and record["phase"] in ("starting", "active", "failed"):
            await self._send_fallback(record, now)

    @staticmethod
    def _needs_refresh(record: dict[str, Any], now: datetime, deadline: datetime) -> bool:
        """Whether to repeat the current content so the phone does not mark it as out of date."""
        if (record["phase"] != "active" or record["pending"] is not None or record["outbox"] is not None
                or record["update_token"] is None):
            return False
        limit = timedelta(minutes=record["stale_minutes"])
        pushed = contract.parse_utc(record["pushed_at"] or record["created_at"], "pushed_at")
        return pushed + limit < deadline and pushed + limit / 2 <= now

    async def _send_fallback(self, record: dict[str, Any], now: datetime) -> None:
        """Send the start's alert as an ordinary notification when the phone never confirmed the start."""
        age = now - contract.parse_utc(record["created_at"], "created_at")
        if record["observed_at"] or age > FALLBACK_UNTIL:
            record["fallback"] = None
            return
        if age < FALLBACK_AFTER and record["phase"] != "failed":
            return
        note = notifications.Notification(
            targets=(record["device_id"],), title=record["alert"]["title"], message=record["alert"]["body"],
            url=record["content"].get("url"))
        result = await self.notify(note)
        status = result["devices"][0]["status"] if result["devices"] else "not_found"
        if status in ("accepted_by_provider", "uncertain", "apns_rejected"):
            record["fallback"] = "sent" if status != "apns_rejected" else "failed"

    def can_alert(self, record: dict[str, Any]) -> bool:
        """Whether an update to this activity can light up the phone with an alert now."""
        return (record["phase"] == "active" and record["update_token"] is not None
                and "update_alert" in self.provider_features)

    def open_records(self, activity_type: str | None = None) -> list[dict[str, Any]]:
        return [record for record in self._open_records() if activity_type in (None, record["activity_type"])]

    def record(self, device_id: str, activity_key: str) -> dict[str, Any] | None:
        return self.data["activities"].get(scope(device_id, activity_key))

    def pressable(self, user_id: str, device_id: str, lifecycle_id: str) -> dict[str, Any] | None:
        """This owned phone's activity, open or not, if any. Raises not_found for another user's phone."""
        self._device(user_id, device_id)
        return self._by_lifecycle(device_id, lifecycle_id.upper())

    @staticmethod
    def shows(record: dict[str, Any], button_id: str) -> bool:
        """Whether the activity is open and the content last sent to the phone has this button."""
        return record["phase"] in ("starting", "active") and button_id in view.buttons(record["content"])

    # Internals --------------------------------------------------------------

    def _token(self, token: Any) -> str:
        if not isinstance(token, str) or not contract.TOKEN_PATTERN.match(token.lower()):
            raise ContractError("invalid_field", "push token must be hexadecimal")
        return token.lower()

    def _records(self, device_id: str | None = None) -> list[dict[str, Any]]:
        return [item for item in self.data["activities"].values() if device_id in (None, item["device_id"])]

    def _by_lifecycle(self, device_id: str, lifecycle_id: str) -> dict[str, Any] | None:
        return next((item for item in self._records(device_id) if item["lifecycle_id"] == lifecycle_id), None)

    def _open_records(self, device_id: str | None = None) -> list[dict[str, Any]]:
        return [item for item in self._records(device_id) if item["phase"] in OPEN_PHASES]

    def _remember(self, record: dict[str, Any], request_id: str | None) -> None:
        if request_id:
            record["request_ids"] = (record["request_ids"] + [request_id])[-REQUEST_ID_MEMORY:]

    def _note(self, record: dict[str, Any], status: str, detail: str | None = None) -> None:
        now = contract.iso(self._clock())
        record["status"] = status
        record["updated_at"] = now
        entry = {"at": now, "status": status}
        if detail:
            entry["detail"] = detail[:80]
        record["history"] = (record["history"] + [entry])[-HISTORY_LIMIT:]

    def _finish(self, record: dict[str, Any], phase: str, status: str) -> None:
        record["phase"] = phase
        record["pending"] = None
        record["ended_at"] = contract.iso(self._clock())
        self._note(record, status)

    def _is_stale(self, record: dict[str, Any], issued_at: datetime | None) -> bool:
        if issued_at is None or record["last_issued_at"] is None:
            return False
        return issued_at < contract.parse_utc(record["last_issued_at"], "last_issued_at")

    def _result(self, record: dict[str, Any], status: str, reason: str | None = None) -> dict[str, Any]:
        result = {"status": status, **self._summary(record)}
        if reason:
            result["reason"] = reason
        return result

    def _summary(self, record: dict[str, Any]) -> dict[str, Any]:
        return {
            "activity_key": record["activity_key"], "lifecycle_id": record["lifecycle_id"],
            "phase": record["phase"], "delivery": record["status"], "deadline": record["deadline"],
            "update_token": "registered" if record["update_token"] else "missing",
            "observed_on_device": record["observed_at"],
        }

    def _recover_interrupted(self, record: dict[str, Any]) -> None:
        """Settle a start whose provider call never returned, such as after a crash.

        A reservation without a next attempt means the call was cut off. APNs may have
        accepted it, so the start is unconfirmed and never sent again. An interrupted
        update or end is safe to repeat; ``process_due`` resends it. Callers hold the
        lock (or are the constructor), so no call can still be in flight.
        """
        outbox = record["outbox"]
        if record["phase"] == "starting" and outbox and outbox["next_attempt_at"] is None:
            record["outbox"] = None
            record["phase"] = "active"
            self._note(record, "start_unconfirmed", "interrupted")

    async def _persist(self) -> None:
        if self._save is not None:
            await self._save()

    async def _update_record(self, record: dict[str, Any], request: DispatchRequest, state: dict[str, Any]) -> dict[str, Any]:
        self._recover_interrupted(record)
        now = self._clock()
        if self._is_stale(record, request.issued_at):
            return self._result(record, "rejected", "stale")
        if now >= contract.parse_utc(record["deadline"], "deadline"):
            await self._end_record(record, "immediate", reason="deadline")
            return self._result(record, "rejected", "expired")
        if request.issued_at is not None:
            record["last_issued_at"] = contract.iso(request.issued_at)
        if state == record["content_state"] and record["pending"] is None and request.alert is None:
            await self._persist()
            return self._result(record, "duplicate")
        contract.check_activity_size(None, state)
        record["content_state"] = state
        record["content"] = request.content or record["content"]
        if record["phase"] == "starting":
            # The start has not been sent yet, so it simply carries the newer state and alert.
            if request.alert is not None:
                record["alert"] = request.alert.wire()
            await self._persist()
            return self._result(record, "updated")
        # A newer update replaces one that is still waiting, but not the alert it carried.
        alert = request.alert.wire() if request.alert else (record["pending"] or {}).get("alert")
        record["pending"] = {"event": "update", "content_state": state, "dismissal": None,
                             **({"alert": alert} if alert else {})}
        await self._deliver(record)
        return self._result(record, "updated")

    async def _end_record(
        self, record: dict[str, Any], dismissal: str | datetime, *, state: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> None:
        self._recover_interrupted(record)
        if record["phase"] == "starting":
            # APNs has not accepted the start, so there is nothing to end on the phone.
            record["outbox"] = None
            self._finish(record, "ended", reason or "cancelled_before_start")
            await self._persist()
            return
        if state is not None:
            record["content_state"] = state
        dismissal_value = contract.iso(dismissal) if isinstance(dismissal, datetime) else dismissal
        record["phase"] = "ending"
        record["pending"] = {"event": "end", "content_state": record["content_state"], "dismissal": dismissal_value}
        if reason:
            self._note(record, "ending", reason)
        await self._deliver(record)

    async def _attempt_start(self, record: dict[str, Any], device: dict[str, Any], retry: bool = False) -> None:
        blocker = self.device_ready(device)
        if blocker:
            if record["status"] != blocker:
                self._note(record, blocker)
            record["outbox"] = None
            await self._persist()
            return

        now = self._clock()
        token = device["push_to_start"]
        outbox = record["outbox"] if retry and record["outbox"] else {
            "dispatch_id": self._new_id(), "event": "start", "attempts": 0,
        }
        outbox.update(attempts=outbox["attempts"] + 1, token_kind="push_to_start", token_generation=token["generation"],
                      next_attempt_at=None, sent_at=contract.iso(now))
        record["outbox"] = outbox
        deadline = contract.parse_utc(record["deadline"], "deadline")
        saved = record["alert"]
        # Only a provider that accepts alerts on updates knows the sound field.
        alert = contract.Alert(saved["title"], saved["body"],
                               bool(saved.get("sound")) and "update_alert" in self.provider_features)
        envelope = contract.provider_envelope(
            dispatch_id=outbox["dispatch_id"], environment=device["environment"], token=token["token"],
            token_kind="push_to_start", event="start", sent_at=now, state=record["content_state"],
            attrs=record["attributes"], expires_at=deadline, stale_at=self._stale_at(record, now, deadline), alert=alert,
            input_push_token=_major(device["os_version"]) >= 18,
        )
        # Persist the reservation before the provider sees it.
        await self._persist()
        result = await self._call(envelope)

        if result.outcome == "accepted":
            record["outbox"] = None
            record["phase"] = "active"
            record["pushed_at"] = contract.iso(now)
            self._note(record, "accepted_by_provider", result.apns_id)
            if record["update_token"] is None:
                self._note(record, "awaiting_update_token")
        elif result.outcome == "ambiguous":
            # The start may have reached APNs. Never send it blindly again.
            record["outbox"] = None
            record["phase"] = "active"
            record["pushed_at"] = contract.iso(now)
            self._note(record, "start_unconfirmed", result.reason)
        elif result.outcome == "token_invalid":
            record["outbox"] = None
            if device["push_to_start"] and device["push_to_start"]["generation"] == token["generation"]:
                device["push_to_start"] = None
            self._note(record, "push_to_start_token_rejected", result.reason)
        elif result.outcome == "retry" and self._schedule_retry(record, deadline, result):
            pass
        else:
            record["outbox"] = None
            self._finish(record, "failed", "apns_rejected" if result.outcome == "rejected" else "delivery_failed")
            record["history"][-1]["detail"] = (result.reason or str(result.status))[:80]
            if record["fallback"] == "armed":
                await self._send_fallback(record, self._clock())
        await self._persist()

    @staticmethod
    def _stale_at(record: dict[str, Any], now: datetime, deadline: datetime) -> datetime:
        return min(deadline, now + timedelta(minutes=record["stale_minutes"]))

    async def _deliver(self, record: dict[str, Any], retry: bool = False) -> None:
        """Send the latest pending update or end with the record's current update token."""
        pending = record["pending"]
        if pending is None:
            record["outbox"] = None
            return
        token = record["update_token"]
        device = self.data["devices"].get(record["device_id"])
        blocker = None
        if device is None or self.provider is None or self.provider_environment is None:
            blocker = "provider_not_configured"
        elif device["environment"] != self.provider_environment:
            blocker = "environment_mismatch"
        elif token is None:
            blocker = "awaiting_update_token"
        if blocker:
            if record["status"] != blocker:
                self._note(record, blocker)
            record["outbox"] = None
            await self._persist()
            return

        now = self._clock()
        deadline = contract.parse_utc(record["deadline"], "deadline")
        previous = record["outbox"] if retry and record["outbox"] else None
        if previous and previous["event"] != pending["event"]:
            previous = None
        outbox = previous or {"dispatch_id": self._new_id(), "event": pending["event"], "attempts": 0}
        outbox.update(attempts=outbox["attempts"] + 1, token_kind="update", token_generation=token["generation"],
                      next_attempt_at=None, sent_at=contract.iso(now))
        record["outbox"] = outbox
        dismiss_at = None
        if pending["event"] == "end":
            dismissal = pending["dismissal"]
            dismiss_at = now if dismissal == "immediate" else (
                None if dismissal == "default" else contract.parse_utc(dismissal, "dismissal"))
            expires_at = now + timedelta(hours=8)
        else:
            expires_at = deadline
        alert = pending.get("alert") if "update_alert" in self.provider_features else None
        envelope = contract.provider_envelope(
            dispatch_id=outbox["dispatch_id"], environment=device["environment"], token=token["token"],
            token_kind="update", event=pending["event"], sent_at=now, state=pending["content_state"],
            expires_at=max(expires_at, now + timedelta(minutes=1)),
            stale_at=self._stale_at(record, now, deadline) if pending["event"] == "update" else None,
            dismiss_at=dismiss_at, alert=contract.Alert(**alert) if alert else None,
        )
        await self._persist()
        result = await self._call(envelope)

        retry_limit = deadline + END_GRACE if pending["event"] == "end" else deadline
        if result.outcome == "accepted":
            record["outbox"] = None
            record["pending"] = None
            if pending["event"] == "end":
                self._finish(record, "ended", "accepted_by_provider")
            else:
                record["pushed_at"] = contract.iso(now)
                # A refresh repeats known content, so it does not push real events out of the history.
                if not pending.get("refresh") or record["status"] != "accepted_by_provider":
                    self._note(record, "accepted_by_provider", result.apns_id)
        elif result.outcome == "token_invalid":
            # Drop only the generation APNs rejected and keep the coalesced state.
            record["outbox"] = None
            if record["update_token"] and record["update_token"]["generation"] == token["generation"]:
                record["update_token"] = None
            self._note(record, "update_token_rejected", result.reason)
        elif result.outcome in ("retry", "ambiguous") and self._schedule_retry(record, retry_limit, result):
            pass
        else:
            record["outbox"] = None
            record["pending"] = None
            reason = "apns_rejected" if result.outcome == "rejected" else "delivery_failed"
            if pending["event"] == "end":
                self._finish(record, "expired", f"end_{reason}")
            else:
                self._note(record, reason, result.reason or str(result.status))
        await self._persist()

    def _schedule_retry(self, record: dict[str, Any], limit: datetime, result: ProviderResult) -> bool:
        """Back off up to five minutes, until ``limit``, so an outage only delays delivery.

        The latest state is what gets sent, and a run whose condition turns false cancels
        its start. A one-off start from an action has no condition to cancel it, so it
        stops after ``MAX_ATTEMPTS`` instead of appearing long after its moment.
        """
        outbox = record["outbox"]
        if (record["phase"] == "starting" and record["activity_key"].startswith(ONE_OFF_PREFIX)
                and outbox["attempts"] >= MAX_ATTEMPTS):
            return False
        delay = max(result.retry_after or 0, min(5 * 2 ** min(outbox["attempts"] - 1, 6), 300))
        when = self._clock() + timedelta(seconds=delay)
        if when >= limit:
            return False
        outbox["next_attempt_at"] = contract.iso(when)
        self._note(record, "retry_scheduled", result.reason or (str(result.status) if result.status else None))
        return True

    async def _call(self, envelope: dict[str, Any]) -> ProviderResult:
        assert self.provider is not None
        try:
            return await self.provider(envelope)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # A provider client bug must not corrupt the registry.
            return ProviderResult("ambiguous", reason=type(err).__name__)

    def _prune(self, now: datetime) -> None:
        for key, record in list(self.data["activities"].items()):
            if record["phase"] in TERMINAL_PHASES and record["ended_at"]:
                if contract.parse_utc(record["ended_at"], "ended_at") + TERMINAL_RETENTION < now:
                    del self.data["activities"][key]
        for device_id, removed in list(self.data["removed_devices"].items()):
            if contract.parse_utc(removed, "removed") + DEVICE_TOMBSTONE_RETENTION < now:
                del self.data["removed_devices"][device_id]


def _major(version: str) -> int:
    head = version.split(".", 1)[0]
    return int(head) if head.isdigit() else 0
