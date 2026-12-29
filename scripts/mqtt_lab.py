"""Run a standalone Mosquitto broker with private payload and event logs."""

import argparse
import asyncio
import base64
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import ExitStack, asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import aiomqtt
from paho.mqtt.subscribeoptions import SubscribeOptions

if __package__:
    from .mqtt_summary import DEFAULT_SECONDS, Summary, timestamped
else:
    from mqtt_summary import DEFAULT_SECONDS, Summary, timestamped

LOOPBACK = "127.0.0.1"
ALL_IPV4 = "0.0.0.0"
DEFAULT_PORT = 1883
LOG_ROOT = Path(__file__).resolve().parents[1] / "dist" / "mqtt-lab"
DEFAULT_LOG_MIB = 256
# Separate budgets keep high-rate data from crowding out connection events.
LOG_SHARES = {"messages.jsonl": 12, "packets.log": 3, "broker.log": 1}
LOG_COPIES = 4
type WriteLine = Callable[[bytes], None]


@contextmanager
def rolling_log(path: Path, max_bytes: int) -> Iterator[WriteLine]:
    """Rotate whole lines within this run. Keep .1 as the newest backup."""
    files = [path, *(path.with_name(f"{path.name}.{n}") for n in range(1, LOG_COPIES))]
    stream = path.open("xb")
    warned = False

    def write(line: bytes) -> None:
        nonlocal stream, warned
        if len(line) > max_bytes:
            if not warned:
                print(
                    f"Skipping records larger than {max_bytes} bytes in {path.name}.",
                    file=sys.stderr,
                    flush=True,
                )
                warned = True
            return
        if stream.tell() + len(line) > max_bytes:
            stream.close()
            for n in range(LOG_COPIES - 1, 0, -1):
                if files[n - 1].exists():
                    files[n - 1].replace(files[n])
            stream = path.open("xb")
        stream.write(line)
        stream.flush()

    try:
        yield write
    finally:
        stream.close()


@dataclass(frozen=True, slots=True)
class Listener:
    """The recorder always connects over loopback, regardless of the bind address."""

    host: str
    port: int
    directory: Path
    recorder_password: str | None = field(default=None, repr=False)


def configure(directory: Path, port: int, *, local: bool) -> Listener:
    """Allow anonymous beds on the LAN and unrestricted clients on loopback."""
    host = LOOPBACK if local else ALL_IPV4
    auth = "allow_anonymous true\n"
    recorder_password = None
    if not local:
        tool = shutil.which("mosquitto_passwd") or shutil.which(
            "/opt/homebrew/bin/mosquitto_passwd"
        )
        if not tool:
            raise RuntimeError("Install mosquitto_passwd to run the network listener.")
        client_password = secrets.token_urlsafe(24)
        recorder_password = secrets.token_urlsafe(24)
        # Hash in a private temporary directory. No passwords in argv or stdout.
        (directory / "users").write_text(
            f"lab:{client_password}\nrecorder:{recorder_password}\n", encoding="ascii"
        )
        subprocess.run(
            [tool, "-U", "users"],
            cwd=directory,
            check=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
        )
        (directory / "client.password").write_text(
            client_password + "\n", encoding="ascii"
        )
        # Mosquitto applies rules before the first user to anonymous clients.
        (directory / "topics.acl").write_text(
            "topic write orion/+/out\n"
            "topic write orion/+/historical/left\n"
            "topic write orion/+/historical/right\n"
            "topic read orion/+/in\n"
            "user lab\ntopic readwrite orion/#\n"
            "user recorder\ntopic read orion/#\n",
            encoding="ascii",
        )
        auth += "password_file users\nacl_file topics.acl\n"
    (directory / "mosquitto.conf").write_text(
        f"listener {port} {host}\n{auth}persistence false\n"
        "log_dest stderr\nlog_type all\nlog_timestamp true\nconnection_messages true\n",
        encoding="ascii",
    )
    return Listener(host, port, directory, recorder_password)


def record(message: aiomqtt.Message) -> str:
    """Keep one line per delivery, including malformed UTF-8 and binary data."""
    entry = {
        "at": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "topic": str(message.topic),
        "qos": message.qos,
        "retain": message.retain,
        "bytes": len(message.payload),
    }
    try:
        entry["payload"] = message.payload.decode("utf-8")
    except UnicodeDecodeError:
        entry["payload_base64"] = base64.b64encode(message.payload).decode("ascii")
    return json.dumps(entry, ensure_ascii=True)


@asynccontextmanager
async def broker(
    executable: str, listener: Listener, packets: WriteLine | None, summary: Summary
) -> AsyncIterator[asyncio.Event]:
    """Subscribe only after our own process confirms it bound the new listener."""
    process = await asyncio.create_subprocess_exec(
        executable,
        "-c",
        "mosquitto.conf",
        cwd=listener.directory,
        stdin=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    assert process.stderr is not None
    ready = asyncio.Event()
    pong = asyncio.Event()

    async def log_events() -> None:
        async for line in process.stderr:
            if packets is not None:
                packets(line)
            if b"mosquitto version" in line and line.rstrip().endswith(b" running"):
                ready.set()
            if b"Sending PINGRESP to simulated-bed" in line:
                pong.set()
            # Count deliveries once at the subscriber. Mosquitto also logs a
            # PUBLISH for every recipient and each individual acknowledgement.
            event = line.decode(errors="replace").rstrip()
            stamp, _, body = event.partition(": ")
            if stamp.isdigit():
                event = body
            if event.startswith(("Received PUB", "Sending PUB")):
                continue
            if any(
                word in event.lower()
                for word in ("disconnect", "timeout", "taken over", "terminating")
            ):
                summary.flush()
            summary.emit(event)
        ready.set()  # Fail promptly on a bind or configuration error.

    logger = asyncio.create_task(log_events())
    try:
        async with asyncio.timeout(5):
            await ready.wait()
        if logger.done():
            await logger
            raise RuntimeError(
                f"Broker startup failed on {listener.host}:{listener.port}. See broker.log."
            )
        yield pong
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
        try:
            async with asyncio.timeout(3):
                await process.wait()
        except TimeoutError:
            process.kill()
            await process.wait()
        await logger


async def simulate(port: int, pong: asyncio.Event) -> None:
    """Exercise both topics with synthetic MQTT 3.1.1 clients and a short keepalive."""
    incoming, outgoing = "orion/SIM123/in", "orion/SIM123/out"
    status = b'{"type":"status","serial":"SIM123","system_state":"SYSTEM_ON"}'
    command = b"SET LEFT 21.5"
    async with (
        aiomqtt.Client(
            LOOPBACK,
            port,
            identifier="simulated-bed",
            protocol=aiomqtt.ProtocolVersion.V311,
            keepalive=5,
        ) as bed,
        aiomqtt.Client(
            LOOPBACK,
            port,
            identifier="simulated-controller",
            protocol=aiomqtt.ProtocolVersion.V311,
        ) as controller,
    ):
        await bed.subscribe(incoming, qos=1)
        await controller.subscribe(outgoing)
        await bed.publish(outgoing, status, qos=0)
        if (await anext(controller.messages)).payload != status:
            raise RuntimeError("Unexpected simulated status.")
        await controller.publish(incoming, command, qos=1)
        if (await anext(bed.messages)).payload != command:
            raise RuntimeError("Unexpected simulated command.")
        await pong.wait()


async def observe(
    listener: Listener,
    demo: bool,
    messages: WriteLine | None,
    pong: asyncio.Event,
    summary: Summary,
) -> None:
    """Keep the recorder read-only even in the demo."""
    async with aiomqtt.Client(
        LOOPBACK,
        listener.port,
        username="recorder" if listener.recorder_password else None,
        password=listener.recorder_password,
        identifier="lab-recorder",
        protocol=aiomqtt.ProtocolVersion.V5,
    ) as client:
        grants = await client.subscribe(
            "orion/#", options=SubscribeOptions(qos=2, retainAsPublished=True)
        )
        if not grants or any(code.is_failure for code in grants):
            raise RuntimeError("Local subscription was refused.")

        def capture(message: aiomqtt.Message) -> None:
            if messages is not None:
                messages((record(message) + "\n").encode())
            summary.message(str(message.topic), message.payload, retain=message.retain)

        print(f"Recording orion/# on {listener.host}:{listener.port}", flush=True)
        if listener.recorder_password:
            print(
                "Anonymous beds can publish status and left/right history and receive commands.",
                flush=True,
            )
            print(
                "Home Assistant needs a login to read status. Use the LAN address, "
                f"port {listener.port}, TLS off, username lab.",
                flush=True,
            )
            print(
                f"Temporary password file: {listener.directory / 'client.password'}",
                flush=True,
            )
        if demo:
            async with asyncio.TaskGroup() as group:
                group.create_task(simulate(listener.port, pong))
                for _ in range(2):
                    capture(await anext(client.messages))
            print("Recorded two simulated messages and a PINGREQ/PINGRESP exchange.")
            return
        print("Press Ctrl-C to stop.", flush=True)
        async for message in client.messages:
            capture(message)


async def run(
    executable: str,
    listener: Listener,
    demo: bool,
    folder: Path,
    seconds: int,
    *,
    log_limit_mib: int,
    summary_only: bool,
) -> None:
    task = asyncio.current_task()
    assert task is not None
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    with ExitStack() as logs:

        def open_log(name: str) -> WriteLine:
            budget = (
                log_limit_mib * 1024**2 * LOG_SHARES[name] // sum(LOG_SHARES.values())
            )
            return logs.enter_context(rolling_log(folder / name, budget // LOG_COPIES))

        events = open_log("broker.log")
        packets = None if summary_only else open_log("packets.log")
        messages = None if summary_only else open_log("messages.jsonl")
        if summary_only:
            print("Summary only. Raw messages and packet logging are off.", flush=True)
        else:
            print(f"Rotating logs, up to {log_limit_mib} MiB for this run.", flush=True)

        def emit(text: str) -> None:
            line = timestamped(text)
            events((line + "\n").encode())
            if text.startswith(
                (
                    "orion/",
                    "Client ",
                    "New client",
                    "Received PING",
                    "Sending PING",
                    "Error",
                    "Warning",
                    "Denied",
                    "Socket error",
                    "Disconnecting",
                )
            ):
                print(line, flush=True)

        summary = Summary(emit, seconds)
        try:
            async with broker(executable, listener, packets, summary) as pong:
                async with asyncio.timeout(15 if demo else None):
                    await observe(listener, demo, messages, pong, summary)
        finally:
            summary.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="TCP port (default %(default)s)"
    )
    parser.add_argument(
        "--loopback",
        action="store_true",
        help="Allow unrestricted anonymous clients on 127.0.0.1. By default 0.0.0.0 allows anonymous bed access only.",
    )
    parser.add_argument(
        "--demo", action="store_true", help="Simulate an exchange on loopback and exit"
    )
    parser.add_argument(
        "--bucket-seconds",
        type=int,
        default=DEFAULT_SECONDS,
        help="Group repeated status reports for this many seconds (default %(default)s, 0 shows each report)",
    )
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=LOG_ROOT,
        help="Parent of the private run directory",
    )
    parser.add_argument(
        "--log-limit-mib",
        type=int,
        default=DEFAULT_LOG_MIB,
        help="Total rotating log budget per run in MiB (default %(default)s)",
    )
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="Write only broker.log with connection events and grouped telemetry",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    if not 0 <= args.bucket_seconds <= 86400:
        parser.error("--bucket-seconds must be between 0 and 86400.")
    if args.log_limit_mib < 1:
        parser.error("--log-limit-mib must be at least 1.")
    executable = shutil.which("mosquitto") or shutil.which(
        "/opt/homebrew/sbin/mosquitto"
    )
    if not executable:
        parser.error("Install Mosquitto 2.x first.")
    os.umask(0o077)
    args.log_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(
        tempfile.mkdtemp(
            prefix=datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-"), dir=args.log_dir
        )
    )
    print(f"Logs in {folder}", flush=True)
    try:
        with tempfile.TemporaryDirectory(prefix="access-", dir=folder) as work:
            listener = configure(
                Path(work), args.port, local=args.demo or args.loopback
            )
            asyncio.run(
                run(
                    executable,
                    listener,
                    args.demo,
                    folder,
                    args.bucket_seconds,
                    log_limit_mib=args.log_limit_mib,
                    summary_only=args.summary_only,
                )
            )
    except KeyboardInterrupt, asyncio.CancelledError:
        print("Stopped.")
    except TimeoutError:
        parser.exit(1, "Timed out waiting for local Mosquitto. See broker.log.\n")
    except (
        aiomqtt.MqttError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as err:
        parser.exit(1, f"{err}\n")


if __name__ == "__main__":
    main()
