"""Device registry and idempotent Live Activity lifecycle.

The engine owns the persisted registry (see ``storage.py``) and is the only code
that decides whether a push is sent. It runs on the Home Assistant event loop.
All mutations are serialized by one lock, and each dispatch is persisted before
the provider is called, so a restart cannot repeat a start that may have been sent.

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

from . import contract, notifications, view
from .contract import ContractError, DispatchRequest

MAX_DEVICES_PER_USER = 8
MAX_DEVICES = 32
MAX_ATTEMPTS = 5
REQUEST_ID_MEMORY = 32
HISTORY_LIMIT = 20
END_GRACE = timedelta(hours=1)
TERMINAL_RETENTION = timedelta(days=7)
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
        self._clock = clock
        self._save = save
        self._new_id = new_id
        self._lock = asyncio.Lock()
        # Serialises live updates sent by action, so two calls for one tag start one activity.
        self.live_lock = asyncio.Lock()

    # Registry -------------------------------------------------------------

    @property
    def installation_id(self) -> str:
        return self.data["installation_id"]

    def _device(self, user_id: str | None, device_id: Any) -> dict[str, Any]:
        """Return a device owned by ``user_id``. ``None`` is an admin or system caller."""
        device = self.data["devices"].get(device_id) if isinstance(device_id, str) else None
        if device is None or (user_id is not None and device["user_id"] != user_id):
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
        async with self._lock:
            now = contract.iso(self._clock())
            devices = self.data["devices"]
            device = devices.get(device_id) if device_id else None
            if device is None or device["user_id"] != user_id:
                if sum(item["user_id"] == user_id for item in devices.values()) >= MAX_DEVICES_PER_USER or len(devices) >= MAX_DEVICES:
                    raise ContractError("not_allowed", "too many registered devices")
                device_id = token_hex(16)
                device = devices[device_id] = {
                    "user_id": user_id, "registered_at": now, "push_to_start": None,
                    "push_to_start_generation": 0, "display_name": None, "notifications": None,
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
        async with self._lock:
            device = self._device(user_id, device_id)
            current = device.get("push_to_start")
            if current is None or current["token"] != token:
                device["push_to_start_generation"] += 1
                device["push_to_start"] = {
                    "token": token, "generation": device["push_to_start_generation"],
                    "updated_at": contract.iso(self._clock()),
                }
                await self._persist()
            generation = device["push_to_start"]["generation"]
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
        async with self._lock:
            self._device(user_id, device_id)
            record = next(
                (item for item in self.data["activities"].values()
                 if item["device_id"] == device_id and item["lifecycle_id"] == lifecycle_id),
                None,
            )
            if record is None:
                return {"status": "unknown"}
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
        async with self._lock:
            self._device(user_id, device_id)
            for record in self._open_records(device_id=device_id):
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
        async with self._lock:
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
        async with self._lock:
            device = self._device(None, device_id)
            if name and any(notifications.display_name(other).casefold() == name.casefold()
                            for ident, other in self.data["devices"].items() if ident != device_id):
                raise ContractError("invalid_field", "another phone already has this name")
            device["display_name"] = name or None
            await self._persist()
            return {"device_id": device_id, "name": notifications.display_name(device)}

    async def notify(self, note: notifications.Notification) -> dict[str, Any]:
        """Send one ordinary notification to each selected phone. Nothing is queued or retried later."""
        async with self._lock:
            ids = notifications.resolve(self.data["devices"], note.targets)
            results = []
            for device_id in ids:
                device = self.data["devices"][device_id]
                entry = {"device_id": device_id, "name": notifications.display_name(device)}
                reason = notifications.blocker(device, self.provider_environment if self.provider else None)
                if reason:
                    results.append({**entry, "status": reason})
                    continue
                token = device["notifications"]["token"]
                envelope = notifications.envelope(
                    note, dispatch_id=self._new_id(), environment=device["environment"], token=token,
                    sent_at=self._clock(), installation_id=self.installation_id)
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
        return {"sent": sum(item["status"] == "accepted_by_provider" for item in results), "devices": results}

    # Dispatch ---------------------------------------------------------------

    async def restore(self, user_id: str, device_id: str, lifecycle_id: str,
                      content: dict[str, Any]) -> dict[str, Any]:
        """Explicitly replace a dismissed lifecycle, once, without extending its deadline.

        The runner must first check the definition, current condition and run.
        Comparing the old lifecycle makes a double tap or uncertain retry harmless.
        """
        async with self._lock:
            device = self._device(user_id, device_id)
            record = next((item for item in self._records(device_id)
                           if item["lifecycle_id"] == lifecycle_id.upper()), None)
            if record is None:
                return {"status": "closed"}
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
                          pending=None, outbox=None, request_ids=[])
            self._note(record, "scheduled")
            await self._attempt_start(record, device)
            return self._result(record, "scheduled")

    async def start(self, request: DispatchRequest) -> dict[str, Any]:
        async with self._lock:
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
                "alert": {"title": alert.title, "body": alert.body},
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
        async with self._lock:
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
        async with self._lock:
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
        """Retry blocked starts and pending updates after a registration change."""
        async with self._lock:
            device = self.data["devices"].get(device_id)
            if device is None:
                return
            for record in self._open_records(device_id=device_id):
                if record["phase"] == "starting" and record["outbox"] is None and record["status"] in BLOCKED_START + ("scheduled",):
                    await self._attempt_start(record, device)

    async def process_due(self) -> None:
        """Apply deadlines, bounded retries and retention. Call about once a minute."""
        async with self._lock:
            now = self._clock()
            for record in self._open_records():
                deadline = contract.parse_utc(record["deadline"], "deadline")
                outbox = record["outbox"]
                if record["phase"] == "starting" and now >= deadline:
                    record["outbox"] = None
                    self._finish(record, "expired", "start_window_closed")
                elif record["phase"] == "active" and now >= deadline:
                    await self._end_record(record, "immediate", reason="deadline")
                elif record["phase"] == "ending" and now >= deadline + END_GRACE and outbox is None:
                    self._finish(record, "expired", "expired_without_update_token")
                elif outbox and contract.parse_utc(outbox["next_attempt_at"], "next") <= now:
                    if record["phase"] == "starting":
                        await self._attempt_start(record, self.data["devices"][record["device_id"]], retry=True)
                    else:
                        await self._deliver(record, retry=True)
                elif record["phase"] == "starting" and record["outbox"] is None and record["status"] in BLOCKED_START:
                    await self._attempt_start(record, self.data["devices"][record["device_id"]])
            self._prune(now)
            await self._persist()

    def open_records(self, activity_type: str | None = None) -> list[dict[str, Any]]:
        return [record for record in self._open_records() if activity_type in (None, record["activity_type"])]

    def record(self, device_id: str, activity_key: str) -> dict[str, Any] | None:
        return self.data["activities"].get(scope(device_id, activity_key))

    def pressable(self, user_id: str, device_id: str, lifecycle_id: str) -> dict[str, Any] | None:
        """This owned phone's activity, open or not, if any. Raises not_found for another user's phone."""
        self._device(user_id, device_id)
        lifecycle_id = lifecycle_id.upper()
        return next((item for item in self._records(device_id) if item["lifecycle_id"] == lifecycle_id), None)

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

    async def _persist(self) -> None:
        if self._save is not None:
            await self._save()

    async def _update_record(self, record: dict[str, Any], request: DispatchRequest, state: dict[str, Any]) -> dict[str, Any]:
        now = self._clock()
        if self._is_stale(record, request.issued_at):
            return self._result(record, "rejected", "stale")
        if now >= contract.parse_utc(record["deadline"], "deadline"):
            await self._end_record(record, "immediate", reason="deadline")
            return self._result(record, "rejected", "expired")
        if request.issued_at is not None:
            record["last_issued_at"] = contract.iso(request.issued_at)
        if state == record["content_state"] and record["pending"] is None:
            await self._persist()
            return self._result(record, "duplicate")
        contract.check_activity_size(None, state)
        record["content_state"] = state
        record["content"] = request.content or record["content"]
        if record["phase"] == "starting":
            # The start has not been sent yet, so it simply carries the newer state.
            await self._persist()
            return self._result(record, "updated")
        record["pending"] = {"event": "update", "content_state": state, "dismissal": None}
        await self._deliver(record)
        return self._result(record, "updated")

    async def _end_record(
        self, record: dict[str, Any], dismissal: str | datetime, *, state: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> None:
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
        blocker = None
        if self.provider is None or self.provider_environment is None:
            blocker = "provider_not_configured"
        elif device["environment"] != self.provider_environment:
            blocker = "environment_mismatch"
        elif not device["activities_enabled"]:
            blocker = "live_activities_disabled"
        elif not supports(device, record["activity_type"]):
            # An older app cannot decode this type, so nothing would appear. Updating
            # the app re-registers it, and flush_device then retries the start.
            blocker = "not_supported_by_app"
        elif device["push_to_start"] is None:
            blocker = "awaiting_push_to_start_token"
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
        alert = contract.Alert(**record["alert"])
        envelope = contract.provider_envelope(
            dispatch_id=outbox["dispatch_id"], environment=device["environment"], token=token["token"],
            token_kind="push_to_start", event="start", sent_at=now, state=record["content_state"],
            attrs=record["attributes"], expires_at=deadline, stale_at=deadline, alert=alert,
            input_push_token=_major(device["os_version"]) >= 18,
        )
        # Persist the reservation before the provider sees it.
        await self._persist()
        result = await self._call(envelope)

        if result.outcome == "accepted":
            record["outbox"] = None
            record["phase"] = "active"
            self._note(record, "accepted_by_provider", result.apns_id)
            if record["update_token"] is None:
                self._note(record, "awaiting_update_token")
        elif result.outcome == "ambiguous":
            # The start may have reached APNs. Never send it blindly again.
            record["outbox"] = None
            record["phase"] = "active"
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
        await self._persist()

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
        envelope = contract.provider_envelope(
            dispatch_id=outbox["dispatch_id"], environment=device["environment"], token=token["token"],
            token_kind="update", event=pending["event"], sent_at=now, state=pending["content_state"],
            expires_at=max(expires_at, now + timedelta(minutes=1)),
            stale_at=deadline if pending["event"] == "update" else None, dismiss_at=dismiss_at,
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
        outbox = record["outbox"]
        if outbox["attempts"] >= MAX_ATTEMPTS:
            return False
        delay = max(result.retry_after or 0, min(5 * 2 ** (outbox["attempts"] - 1), 300))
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
