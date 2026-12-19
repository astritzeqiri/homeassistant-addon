"""Short-lived proofs shared by the TLS origins of one running installation."""

from collections.abc import Callable
from dataclasses import dataclass
from secrets import token_urlsafe
from time import monotonic


@dataclass(frozen=True)
class EndpointProof:
    user_id: str
    value: str
    expires_at: float


class EndpointProofs:
    """Use from the Home Assistant event loop without retaining credentials."""

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._active: dict[str, EndpointProof] = {}

    def create(self, user_id: str) -> tuple[str, str] | None:
        """Issue a one-use proof subject to global and per-user bounds."""
        now = self._clock()
        self._active = {
            key: proof for key, proof in self._active.items() if proof.expires_at > now
        }
        if len(self._active) >= 128:
            return None
        if sum(proof.user_id == user_id for proof in self._active.values()) >= 4:
            return None
        key, value = token_urlsafe(24), token_urlsafe(32)
        self._active[key] = EndpointProof(user_id, value, now + 90)
        return key, value

    def consume(self, user_id: str, key: str) -> str | None:
        """Return the proof once to the same authenticated user."""
        proof = self._active.get(key)
        if proof is None or proof.user_id != user_id:
            return None
        del self._active[key]
        if proof.expires_at <= self._clock():
            return None
        return proof.value
