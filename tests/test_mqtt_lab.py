"""Check the development recorder using only a temporary loopback listener."""

import asyncio
import base64
import json
import shutil
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import aiomqtt
import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.orion_sleep_local.const import DOMAIN
from scripts import mqtt_lab

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mqtt_lab.py"
HOST = "127.0.0.1"
pytestmark = [
    pytest.mark.usefixtures("socket_enabled"),
    pytest.mark.skipif(
        not (shutil.which("mosquitto") or shutil.which("/opt/homebrew/sbin/mosquitto")),
        reason="Install Mosquitto to test the development recorder",
    ),
]


@asynccontextmanager
async def lab(port, output, *args):
    # Test the normal network permissions on loopback as well. No test
    # exposes a listener to the LAN, even when exercising the default CLI.
    program = [str(SCRIPT)]
    if "--demo" not in args and "--loopback" not in args:
        program = [
            "-c",
            "from scripts import mqtt_lab; mqtt_lab.ALL_IPV4 = mqtt_lab.LOOPBACK; mqtt_lab.main()",
        ]
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        *program,
        "--port",
        str(port),
        "--log-dir",
        str(output),
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        cwd=SCRIPT.parents[1],
    )
    try:
        async with asyncio.timeout(20):
            yield proc
    finally:
        if proc.returncode is None:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 5)


def read_logs(parent):
    (folder,) = parent.iterdir()
    assert folder.stat().st_mode & 0o077 == 0
    for item in folder.iterdir():
        assert item.stat().st_mode & 0o077 == 0
    messages = (folder / "messages.jsonl").read_text().splitlines()
    return [json.loads(line) for line in messages], (folder / "broker.log").read_text()


def test_rotation_keeps_complete_lines_and_enforces_bytes(tmp_path, capsys):
    path = tmp_path / "broker.log"
    line = "23°C\n".encode()
    with mqtt_lab.rolling_log(path, len(line) * 2) as write:
        write(line)
        write(line)
        assert path.read_bytes() == line * 2
        write(b"x" * 200)
        write(b"x" * 200)
        write(line)
    assert path.read_bytes() == line
    assert (tmp_path / "broker.log.1").read_bytes() == line * 2
    assert capsys.readouterr().err.count("Skipping records") == 1


async def test_recording_rotates_and_preserves_newest_json(tmp_path, unused_tcp_port):
    async with lab(
        unused_tcp_port, tmp_path, "--loopback", "--log-limit-mib", "1"
    ) as proc:
        await proc.stdout.readuntil(b"Press Ctrl-C to stop.")
        # The 1 MiB run budget gives each of four message files 192 KiB.
        async with aiomqtt.Client(HOST, unused_tcp_port) as client:
            for i in range(6):
                await client.publish("orion/SIM123/out", str(i) + "x" * 100_000, qos=1)
                await proc.stdout.readuntil(b"message  100001 bytes")
        proc.terminate()
        await proc.communicate()
        assert proc.returncode == 0
    (folder,) = tmp_path.iterdir()
    files = sorted(folder.glob("messages.jsonl*"))
    assert [p.name for p in files] == [
        "messages.jsonl",
        "messages.jsonl.1",
        "messages.jsonl.2",
        "messages.jsonl.3",
    ]
    assert [json.loads(p.read_bytes())["payload"][0] for p in files] == list("5432")
    assert all(
        p.stat().st_size <= 192 * 1024 and p.stat().st_mode & 0o077 == 0 for p in files
    )
    assert sum(p.stat().st_size for p in folder.iterdir()) <= 1024**2


async def test_summary_only_still_tracks_disconnects(tmp_path, unused_tcp_port):
    async with lab(unused_tcp_port, tmp_path, "--loopback", "--summary-only") as proc:
        intro = await proc.stdout.readuntil(b"Press Ctrl-C to stop.")
        assert b"Summary only" in intro
        async with aiomqtt.Client(
            HOST, unused_tcp_port, identifier="simulated-bed"
        ) as client:
            payload = json.dumps(
                {"type": "status", "serial": "SIM123", "extra": "private-test-value"}
            )
            for _ in range(3):
                await client.publish("orion/SIM123/out", payload, qos=1)
            await client.publish("orion/SIM123/in", "SET LEFT 21.5", qos=1)
            await proc.stdout.readuntil(b"command  13 bytes")
        await proc.stdout.readuntil(b"disconnected")
        proc.terminate()
        await proc.communicate()
        assert proc.returncode == 0
    (folder,) = tmp_path.iterdir()
    assert list(folder.iterdir()) == [folder / "broker.log"]
    events = (folder / "broker.log").read_text()
    assert "+2 status" in events and "disconnected" in events
    assert "private-test-value" not in events and "SET LEFT 21.5" not in events


async def test_lab_demo(tmp_path, unused_tcp_port):
    async with lab(unused_tcp_port, tmp_path, "--demo") as proc:
        out, _ = await proc.communicate()
        assert proc.returncode == 0, out
    frames, events = await asyncio.to_thread(read_logs, tmp_path)
    assert [(m["topic"], m["qos"]) for m in frames] == [
        ("orion/SIM123/out", 0),
        ("orion/SIM123/in", 1),
    ]
    assert json.loads(frames[0]["payload"])["serial"] == "SIM123"
    assert frames[1]["payload"] == "SET LEFT 21.5"
    assert "Received PINGREQ from simulated-bed" in events
    assert "Sending PINGRESP to simulated-bed" in events
    packets = await asyncio.to_thread(next(tmp_path.glob("*/packets.log")).read_text)
    assert "Received PUBLISH from simulated-bed" in packets
    assert "Received PUBLISH from lab-recorder" not in packets


async def test_grouped_broker_preserves_raw_messages(tmp_path, unused_tcp_port):
    async with lab(
        unused_tcp_port, tmp_path, "--loopback", "--bucket-seconds", "1"
    ) as proc:
        await proc.stdout.readuntil(b"Press Ctrl-C to stop.")
        async with aiomqtt.Client(
            HOST, unused_tcp_port, identifier="simulated-bed"
        ) as client:
            for i in range(6):
                status = {"serial": "SIM123", "type": "status", "uptime_ms": i * 500}
                await client.publish("orion/SIM123/out", json.dumps(status), qos=1)
            # A timer must flush the count even if no more data arrives.
            output = await proc.stdout.readuntil(b"+5 status in ")
            assert output.count(b"orion/SIM123/out") == 2
            assert b"PUBLISH" not in output and b"PUBACK" not in output
            await client.publish("orion/SIM123/out", json.dumps(status), qos=1)
            await client.publish("orion/SIM123/in", "SET LEFT 21.5", qos=1)
            await proc.stdout.readuntil(b"command  13 bytes")
        await proc.stdout.readuntil(b"disconnected")
        proc.terminate()
        out, _ = await proc.communicate()
        assert proc.returncode == 0, out
    frames, events = await asyncio.to_thread(read_logs, tmp_path)
    assert len(frames) == 8
    assert [json.loads(m["payload"])["uptime_ms"] for m in frames[:-1]] == [
        0,
        500,
        1000,
        1500,
        2000,
        2500,
        2500,
    ]
    assert frames[-1]["payload"] == "SET LEFT 21.5"
    assert events.count("+5 status") == events.count("+1 status") == 1
    assert events.index("+1 status") < events.index("disconnected")
    assert "Received PUBLISH" not in events
    packets = await asyncio.to_thread(next(tmp_path.glob("*/packets.log")).read_text)
    assert packets.count("Received PUBLISH from simulated-bed") == len(frames)


async def test_record_binary_text_and_stop(tmp_path, unused_tcp_port):
    async with lab(unused_tcp_port, tmp_path, "--loopback") as proc:
        await proc.stdout.readuntil(b"Press Ctrl-C to stop.")
        async with aiomqtt.Client(HOST, unused_tcp_port) as client:
            await client.publish("unrelated/ignored", b"test", qos=1)
            await client.publish("orion/SIM123/out", b"\xff\x00\n", qos=1)
            await client.publish(
                "orion/SIM123/in", "text\non two lines", qos=2, retain=True
            )
        # The recorder is a separate process. Its flushed JSON lines signal delivery.
        while len((await asyncio.to_thread(read_logs, tmp_path))[0]) < 2:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
        proc.terminate()
        out, _ = await proc.communicate()
        assert proc.returncode == 0, out
    frames, events = await asyncio.to_thread(read_logs, tmp_path)
    assert len(frames) == 2
    assert base64.b64decode(frames[0]["payload_base64"]) == b"\xff\x00\n"
    assert frames[0]["bytes"] == 3
    assert frames[1]["payload"] == "text\non two lines"
    assert frames[1]["qos"] == 2 and frames[1]["retain"]
    assert "terminating" in events


def test_network_config_allows_anonymous_bed_topics(tmp_path):
    listener = mqtt_lab.configure(tmp_path, mqtt_lab.DEFAULT_PORT, local=False)
    config = (tmp_path / "mosquitto.conf").read_text()
    assert listener.host == "0.0.0.0"
    assert "listener 1883 0.0.0.0\n" in config
    assert "allow_anonymous true" in config
    assert "password_file users" in config and "acl_file topics.acl" in config
    assert "connection " not in config
    bed_rules = [
        "topic write orion/+/out",
        "topic write orion/+/historical/left",
        "topic write orion/+/historical/right",
        "topic read orion/+/in",
    ]
    example = SCRIPT.parents[1] / "examples" / "mosquitto" / "bed.acl"
    assert example.read_text().splitlines() == bed_rules
    assert (tmp_path / "topics.acl").read_text().splitlines() == [
        *bed_rules,
        "user lab",
        "topic readwrite orion/#",
        "user recorder",
        "topic read orion/#",
    ]
    users = (tmp_path / "users").read_text()
    assert listener.recorder_password and listener.recorder_password not in users
    assert (tmp_path / "client.password").read_text().strip() not in users


async def test_anonymous_bed_and_authenticated_controller(tmp_path, unused_tcp_port):
    async with lab(unused_tcp_port, tmp_path) as proc:
        output = await proc.stdout.readuntil(b"Press Ctrl-C to stop.")
        password_file = next(tmp_path.glob("*/access-*/client.password"))
        assert password_file.stat().st_mode & 0o077 == 0
        password = (await asyncio.to_thread(password_file.read_text)).strip()
        assert password and password.encode() not in output
        assert b"Anonymous beds" in output
        incoming, outgoing = "orion/SIM123/in", "orion/SIM123/out"
        async with (
            aiomqtt.Client(
                HOST, unused_tcp_port, protocol=aiomqtt.ProtocolVersion.V311
            ) as bed,
            aiomqtt.Client(
                HOST, unused_tcp_port, username="lab", password=password
            ) as controller,
        ):
            await bed.subscribe(incoming, qos=1)
            await bed.subscribe(outgoing, qos=1)
            await bed.subscribe("orion/SIM123/historical/#", qos=1)
            await controller.subscribe("orion/SIM123/#", qos=1)
            # ACLs apply at delivery. Valid messages serve as ordered markers
            # so that rejected commands and unauthorized reads need no sleeps.
            await bed.publish(incoming, "denied", qos=1)
            await bed.publish(outgoing, "synthetic", qos=1)
            assert (await anext(controller.messages)).payload == b"synthetic"
            await controller.publish("orion/SIM123/historical/right", "private", qos=1)
            await controller.publish(incoming, "SET LEFT 21.5", qos=1)
            assert (await anext(bed.messages)).payload == b"SET LEFT 21.5"
        while len((await asyncio.to_thread(read_logs, tmp_path))[0]) < 3:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
        proc.terminate()
        out, _ = await proc.communicate()
        assert proc.returncode == 0, out
    assert not password_file.parent.exists()
    frames, events = await asyncio.to_thread(read_logs, tmp_path)
    assert [m["payload"] for m in frames] == ["synthetic", "private", "SET LEFT 21.5"]
    assert password not in events


async def test_bed_can_publish_only_left_and_right_history(tmp_path, unused_tcp_port):
    history = "orion/SIM123/historical"
    async with lab(unused_tcp_port, tmp_path) as proc:
        await proc.stdout.readuntil(b"Press Ctrl-C to stop.")
        async with aiomqtt.Client(
            HOST, unused_tcp_port, protocol=aiomqtt.ProtocolVersion.V311
        ) as bed:
            await bed.publish(f"{history}/other", b"ignored", qos=0)
            await bed.publish(f"{history}/right", b"\xff\x00\x01", qos=0)
            await bed.publish(f"{history}/left", b"\xff\x00\x02", qos=0)
            # Same connection, so this marker follows both QoS 0 deliveries.
            await bed.publish("orion/SIM123/out", "marker", qos=1)
            await proc.stdout.readuntil(b"orion/SIM123/out  ")
        proc.terminate()
        out, _ = await proc.communicate()
        assert proc.returncode == 0, out
    frames, _ = await asyncio.to_thread(read_logs, tmp_path)
    assert [m["topic"] for m in frames] == [
        f"{history}/right",
        f"{history}/left",
        "orion/SIM123/out",
    ]
    assert [base64.b64decode(m["payload_base64"]) for m in frames[:2]] == [
        b"\xff\x00\x01",
        b"\xff\x00\x02",
    ]
    assert all(m["qos"] == 0 and not m["retain"] for m in frames[:2])


async def test_home_assistant_lab_discovery(hass, tmp_path, unused_tcp_port):
    """Exercise the HA setup form and runtime against the lab's real access rules."""
    async with lab(unused_tcp_port, tmp_path) as proc:
        output = await proc.stdout.readuntil(b"Press Ctrl-C to stop.")
        assert b"Home Assistant needs a login" in output
        password_file = next(tmp_path.glob("*/access-*/client.password"))
        password = (await asyncio.to_thread(password_file.read_text)).strip()
        async with aiomqtt.Client(
            HOST,
            unused_tcp_port,
            identifier="simulated-bed",
            protocol=aiomqtt.ProtocolVersion.V311,
            keepalive=65535,
        ) as bed:
            await bed.subscribe("orion/SIM123/in")
            report = json.dumps(
                {"type": "status", "serial": "SIM123", "temps": {"ib_left": 23}}
            )

            async def telemetry():
                while True:
                    await bed.publish("orion/SIM123/out", report, qos=0)
                    await asyncio.sleep(0.53)

            flow = hass.config_entries.flow
            result = await flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            flow_id = result["flow_id"]
            broker = {"host": HOST, "port": unused_tcp_port, "ssl": False}
            async with asyncio.TaskGroup() as group:
                publisher = group.create_task(telemetry())
                result = await flow.async_configure(flow_id, broker)
                assert result["errors"] == {"base": "no_status"}
                result = await flow.async_configure(
                    flow_id, broker | {"username": "lab", "password": password}
                )
                assert result["step_id"] == "select"
                result = await flow.async_configure(flow_id, {"serial": "SIM123"})
                assert result["type"] is FlowResultType.CREATE_ENTRY
                entry = result["result"]
                await hass.async_block_till_done()
                try:
                    coordinator = entry.runtime_data
                    ready = asyncio.Event()
                    remove = coordinator.async_add_listener(ready.set)
                    try:
                        if coordinator.data is None:
                            await asyncio.wait_for(ready.wait(), 4)
                        assert coordinator.data.zones["left"].temperature == 23
                        assert not len(bed.messages)
                    finally:
                        remove()
                finally:
                    publisher.cancel()
                    assert await hass.config_entries.async_unload(entry.entry_id)
    frames, events = await asyncio.to_thread(read_logs, tmp_path)
    assert frames and all(m["topic"] == "orion/SIM123/out" for m in frames)
    assert "session taken over" not in events


def test_missing_password_tool_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(mqtt_lab.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="mosquitto_passwd"):
        mqtt_lab.configure(tmp_path, mqtt_lab.DEFAULT_PORT, local=False)
    assert not (tmp_path / "mosquitto.conf").exists()


async def test_busy_port_never_connects_to_existing_service(tmp_path):
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        listener.listen()
        listener.setblocking(False)
        async with lab(listener.getsockname()[1], tmp_path, "--demo") as proc:
            out, _ = await proc.communicate()
            assert proc.returncode == 1 and b"Broker startup failed" in out
        with pytest.raises(BlockingIOError):
            listener.accept()
