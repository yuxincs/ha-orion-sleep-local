"""Serialize hub changes and retry interrupted requests on fresh telemetry."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN, MAX_COMMAND_ATTEMPTS, RECONNECT_WINDOW
from .protocol import Status

if TYPE_CHECKING:
    from .coordinator import OrionCoordinator

type Operation = Callable[[Status, Status | None], Awaitable[None]]


def _error(key: str) -> HomeAssistantError:
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key)


class CommandQueue:
    """Keep callers pending in memory. Never store MQTT packets for replay."""

    def __init__(self, bed: OrionCoordinator) -> None:
        self.bed = bed
        self.lock = asyncio.Lock()
        self.generation = 0
        self._gap = 0
        self._reports = 0
        self._latest: dict[str, object] = {}
        self._wake: asyncio.Event | None = None
        self._before_publish: Callable[[Status], None] | None = None

    def before_publish(self, status: Status) -> None:
        """Recheck the active request at every step, including shared power."""
        assert self._before_publish is not None
        self._before_publish(status)

    def _notify(self) -> None:
        if self._wake is not None:
            self._wake.set()
            self._wake = None

    def report(self, *, gap: bool) -> None:
        """Unchanged reports count too. Retained messages never reach here."""
        self._reports += 1
        if gap:
            self._gap += 1
        self._notify()

    def invalidate(self) -> None:
        """Discard queued work on reboot, prolonged loss, shutdown or unload."""
        self.generation += 1
        self._notify()

    async def run(
        self, operation: Operation, *, controls: tuple[str, ...] = ()
    ) -> None:
        """Run against live state, passing the original state on recovery.

        Each request retains its caller and deadline while waiting outside the
        command lock. A newer manual request supersedes overlapping controls.
        Curves and occupancy have their own generation and eligibility checks.
        """
        self.bed.check_connection()
        original = self.bed.last_status
        if original is None:
            raise _error("offline")
        generation = self.generation
        gap = self._gap
        deadline = self.bed.hass.loop.time() + RECONNECT_WINDOW
        token = object()
        if controls:
            for key in controls:
                self._latest[key] = token
            self._notify()

        def check() -> None:
            if (
                self.bed.hass.is_stopping
                or generation != self.generation
                or self.bed.hass.loop.time() >= deadline
            ):
                raise _error("offline")
            if any(self._latest[key] is not token for key in controls):
                raise _error("state_changed")

        attempts = 0
        after = self._reports if self.bed.data is None else -1

        def sending(status: Status) -> None:
            nonlocal original, after
            check()
            # Compare recovery with the last confirmed step. A successful
            # SET followed by a lost SYSTEM ON must respect a later CLEAR.
            original = status
            after = self._reports

        while True:
            check()
            if (
                self.bed.data is None
                or self._reports <= after
                or (attempts and self.bed.reports_silent)
            ):
                if self._wake is None:
                    self._wake = asyncio.Event()
                try:
                    async with asyncio.timeout_at(deadline):
                        await self._wake.wait()
                except TimeoutError as err:
                    raise _error("offline") from err
                continue

            async with self.lock:
                self.bed.check_connection()
                check()
                current = self.bed.data
                if current is None or (attempts and self.bed.reports_silent):
                    continue
                retry = attempts > 0 or gap != self._gap
                if not retry:
                    original = current
                gap = self._gap
                attempts += 1
                self._before_publish = sending
                try:
                    await operation(current, original if retry else None)
                    return
                except HomeAssistantError as err:
                    if (
                        err.translation_key not in ("offline", "publish_failed")
                        or attempts >= MAX_COMMAND_ATTEMPTS
                    ):
                        raise
                    # Retry only after a report newer than the failed publish.
                finally:
                    self._before_publish = None
