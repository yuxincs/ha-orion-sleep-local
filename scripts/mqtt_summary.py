"""Compact live view shared by the lab broker and the read-only MQTT monitor."""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

DEFAULT_SECONDS = 30
GAP_SECONDS = 3
_OUT = re.compile(r"orion/([A-Za-z0-9_-]{1,64})/out")


def timestamped(text: str) -> str:
    """Keep untrusted topic and client names on a single terminal line."""
    if not text.isprintable():
        text = text.encode("unicode_escape").decode("ascii")
    now = datetime.now(timezone.utc)
    return now.isoformat(timespec="milliseconds").replace("+00:00", "Z") + "  " + text


def _status(topic: str, payload: bytes) -> tuple[str, int | None] | None:
    """Compare controls and warnings. Clocks, vitals and measured temperatures drift."""
    match = _OUT.fullmatch(topic)
    if not match or len(payload) > 65536:
        return None
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    if (
        not isinstance(data, dict)
        or data.get("type") != "status"
        or data.get("serial") != match[1]
    ):
        return None

    def section(obj, key):
        value = obj.get(key)
        return value if isinstance(value, dict) else {}

    fields = ["status"]
    system = data.get("system_state")
    if isinstance(system, str):
        fields.append(system[:64])
    for side in ("left", "right"):
        zone = section(section(data, "tec"), side)
        active = zone.get("control_enabled")
        target = zone.get("setpoint")
        value = ""
        if active in (True, "true", False, "false"):
            value = "on" if active in (True, "true") else "off"
        if type(target) in (int, float):
            value += ("@" if value else "") + f"{target}°C"
        if value:
            fields.append(f"{side}={value}")
    if section(data, "fans").get("quiet_mode") in (True, "true"):
        fields.append("quiet")
    for key in ("safetyOk", "ptc_ok", "ltec_ok", "rtec_ok"):
        if data.get(key) in (False, "false"):
            fields.append(f"{key}=false")
    for key in ("reservoir", "ctank_left", "ctank_right"):
        level = section(data, "water").get(key)
        if type(level) is int and level != 1:
            fields.append(f"{key}={level}")
    for key, value in sorted(section(data, "errors").items()):
        if value not in (0, "false"):
            fields.append(f"fault={key[:64]}")
    uptime = data.get("uptime_ms")
    return " ".join(fields), uptime if type(uptime) is int else None


@dataclass
class _Bucket:
    state: str
    uptime: int | None
    start: float
    last: float
    deadline: float
    count: int = 0
    max_gap: float = 0
    timer: asyncio.TimerHandle | None = None


class Summary:
    """Show the first report immediately, then count additional reports per bed."""

    def __init__(self, emit: Callable[[str], None], seconds: int = DEFAULT_SECONDS):
        self.emit = emit
        self.seconds = seconds
        self.loop = asyncio.get_running_loop()
        self.beds: dict[str, _Bucket] = {}

    def message(self, topic: str, payload: bytes, *, retain: bool = False) -> None:
        result = _status(topic, payload)
        if result is None or retain:
            kind = "command" if topic.endswith("/in") else "message"
            self.emit(
                f"{topic}  {'retained ' if retain else ''}{kind}  {len(payload)} bytes"
            )
            return

        state, uptime = result
        now = self.loop.time()
        prev = self.beds.get(topic)
        reason = ""
        if prev is not None:
            gap = now - prev.last
            if gap >= GAP_SECONDS:
                reason += f"  gap {gap:.2f}s"
            if uptime is not None and prev.uptime is not None and uptime < prev.uptime:
                reason += "  uptime decreased"
            if self.seconds and not reason and state == prev.state:
                if prev.timer is not None and now >= prev.deadline:
                    self._flush(topic)
                prev.count += 1
                prev.max_gap = max(prev.max_gap, gap)
                prev.last, prev.uptime = now, uptime
                if prev.timer is None:
                    prev.timer = self.loop.call_at(prev.deadline, self._flush, topic)
                return
            self._flush(topic)
        elif len(self.beds) >= 128:
            oldest = min(self.beds, key=lambda key: self.beds[key].last)
            self._flush(oldest)
            del self.beds[oldest]
        self.beds[topic] = _Bucket(state, uptime, now, now, now + self.seconds)
        self.emit(f"{topic}  {state}{reason}")

    def _flush(self, topic: str) -> None:
        bucket = self.beds[topic]
        if bucket.timer is None:
            return
        bucket.timer.cancel()
        self.emit(
            f"{topic}  +{bucket.count} status in {bucket.last - bucket.start:.2f}s"
            f"  max gap {bucket.max_gap:.2f}s"
        )
        bucket.timer = None
        # Anchor the next window to the flush, not the last sample, which
        # would shorten each window by up to one sample interval.
        bucket.deadline = self.loop.time() + self.seconds
        bucket.start = bucket.last
        bucket.count = 0
        bucket.max_gap = 0

    def flush(self) -> None:
        for topic in self.beds:
            self._flush(topic)


async def _monitor() -> None:
    """Consume mosquitto_sub -F %j without importing Home Assistant or aiomqtt."""
    summary = Summary(lambda text: print(timestamped(text), flush=True))
    try:
        while line := await asyncio.to_thread(sys.stdin.buffer.readline):
            try:
                item = json.loads(line)
                topic, payload = item["topic"], item["payload"].encode()
                if not isinstance(topic, str):
                    raise ValueError
            except (ValueError, RecursionError, KeyError, AttributeError, TypeError):
                print(timestamped("Unreadable MQTT message"), flush=True)
                continue
            summary.message(topic, payload, retain=bool(item.get("retain")))
    finally:
        summary.flush()


if __name__ == "__main__":
    try:
        asyncio.run(_monitor())
    except KeyboardInterrupt:
        pass
