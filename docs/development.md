# Development

[![CI](https://github.com/yuxincs/ha-orion-sleep-local/actions/workflows/ci.yml/badge.svg)](https://github.com/yuxincs/ha-orion-sleep-local/actions/workflows/ci.yml)

Run the commands below from the repository root. For installation and everyday use, see the [setup guide](../README.md#1-connect-the-bed).

## Integration tests

Use Python 3.14 and install Mosquitto locally for the loopback test. No bed, DNS changes, or existing MQTT server are needed for the suite.

```sh
uv venv --python 3.14
uv pip install -r requirements-test.txt
.venv/bin/python -m pytest
.venv/bin/ruff check custom_components tests scripts
.venv/bin/ruff format --check custom_components tests scripts
.venv/bin/python scripts/package.py
```

The loopback test runs a temporary broker on an OS-assigned port at `127.0.0.1` and skips when Mosquitto is missing. Other tests use synthetic frames and mocks. The packaging script writes a versioned ZIP and a standalone `orion-sleep-preview.html` under `dist/`.

### Replays and snapshots

Start new behavior tests with the [synthetic MQTT fixtures](../testdata/README.md). The [replays](../tests/test_replay.py) pair a bed through the Home Assistant config flow, feed reports through shared MQTT, invoke services, and check entity states and outgoing commands. The [loopback suite](../tests/test_loopback.py) also sends the solo reconnect scenario through Mosquitto and the dedicated MQTT client.

```sh
.venv/bin/python -m pytest tests/test_replay.py tests/test_loopback.py
```

The Home Assistant Syrupy extension normalizes generated IDs and timestamps. [Snapshots](../tests/snapshots/) include native entity states and compact timelines. Each timeline shows elapsed seconds, each pad's occupancy and heart/breathing readings, hub state, left and right climate modes, and any active schedule phase. Command lines show the MQTT payload.

To update an intentionally changed scenario, run its test with `--snapshot-update`, review the generated `.ambr` file alongside the fixture, then rerun without that flag. For example, to change the solo reconnect scenario, run these commands.

```sh
.venv/bin/python -m pytest tests/test_replay.py tests/test_loopback.py -k solo_reconnect --snapshot-update
git diff -- tests/snapshots
.venv/bin/python -m pytest tests/test_replay.py tests/test_loopback.py -k solo_reconnect
```

## Dashboard tests

Open [examples/card.html](../examples/card.html) from your local checkout to try the card with simulated data.

The card ships directly from `custom_components/orion_sleep_local/frontend/orion-sleep-card.js`. No build is required. To run the offline card tests, use Node.js 20 or later.

```sh
npm ci
npx playwright install chromium webkit
npm test
npm test -- --browser=webkit
npm run check:format
```

An optional end-to-end test starts a temporary Home Assistant dashboard on loopback, signs in as a test user, and exercises the card picker, visual editor, curve storage, and controls with an in-memory hub. Run it after setting up the browser tests.

```sh
uv pip install -r requirements-dashboard.txt
.venv/bin/python -m pytest tests/dashboard_smoke.py
```

## Read-only monitor on macOS

With Homebrew Mosquitto installed, substitute the Mac’s LAN IP in this command.

```sh
zsh scripts/mqtt-monitor.zsh 192.168.1.20
```

The monitor uses a private Unix socket. With Python 3.9 or later, it shows the first status for each bed immediately and groups repeated reports every 30 seconds. Use `zsh scripts/mqtt-monitor.zsh --raw 192.168.1.20` to print every payload. Any client that reaches the TCP listener can publish. Keep the terminal output private. **Stop the monitor with Ctrl-C before starting the regular broker on the same IP and port.** Its temporary listener cannot deliver commands to the hub or supply reports to Home Assistant over TCP.

## Local MQTT recorder

To record messages from test clients, install Mosquitto 2.x (including `mosquitto_passwd`) and the [integration test dependencies](#integration-tests). Start the [standalone recorder](../scripts/mqtt_lab.py) on a trusted, firewalled network.

```sh
.venv/bin/python scripts/mqtt_lab.py
```

The broker listens on all IPv4 interfaces (`0.0.0.0:1883`). **Beds can connect without a username or password.** Anonymous clients can publish to `orion/+/out`, `orion/+/historical/left` and `orion/+/historical/right`, and receive commands on `orion/+/in`. Restrict access to trusted devices because any reachable client can submit readings or read commands.

In Home Assistant, choose **Connect to a separate broker** and enter the dev machine’s LAN address, port `1883`, TLS off, username `lab` and the password from the file shown at startup. Leave the serial blank for discovery. An anonymous connection can subscribe but receives no status, so discovery reports “No fresh Orion reports arrived.” Each broker restart generates a new password. Use **Reconfigure** to update an existing entry.

The `lab` account can read and write `orion/#`. The recorder has a separate read-only account. Credentials and payloads travel in plaintext. Press Ctrl-C to stop the broker and remove its temporary credentials.

Use `--port` to select another free port. Use `--loopback` for unrestricted anonymous clients on `127.0.0.1` or `--demo` to simulate a status, command and ping exchange on loopback and exit. All modes run without an upstream connection.

The terminal and `broker.log` show the first status per bed, then a count of additional reports and the longest gap every 30 seconds. Use `--bucket-seconds 10` for shorter summaries or `--bucket-seconds 0` to see every report. Changing readings such as temperature and uptime stay grouped. Commands, power or target changes, warnings and disconnects appear immediately. The next report flags any pause of at least three seconds and any drop in uptime.

For longer disconnect tests, use `--summary-only`. This saves only `broker.log`, including connections, disconnects, ping events, status counts and telemetry gaps. It skips raw payload and packet recording. The broker still delivers messages normally.

Each run creates a private directory under `dist/mqtt-lab/` or your chosen `--log-dir`. In full mode, `packets.log` keeps Mosquitto’s debug output. The `messages.jsonl` file records `orion/#` deliveries with UTC timestamps, QoS, retain flags and byte counts. Non-UTF-8 payloads use `payload_base64`. Keep these files private.

Logs rotate within a **256 MiB budget per run**. Use `--log-limit-mib 64` to reduce the budget. Each log keeps its current file and up to three backups, from `.1` (newest) to `.3` (oldest). At the default limit, the four message files together retain up to 192 MiB, packet logs 48 MiB and event logs 16 MiB. Summary-only mode uses just the event budget. A record larger than one file is skipped with a warning. Previous run directories are left intact. Use `tail -F` to follow the current file across rotations.

## Publishing a release

1. Set the stable `X.Y.Z` version in [manifest.json](../custom_components/orion_sleep_local/manifest.json). Optionally add `docs/releases/X.Y.Z.md` for the release notes. GitHub generates notes when the file is absent.
2. Push the changes to `main` and wait for [CI](https://github.com/yuxincs/ha-orion-sleep-local/actions/workflows/ci.yml) to pass.
3. Tag the tested commit with `git tag -a vX.Y.Z -m "Orion Sleep Local vX.Y.Z"` and run `git push origin vX.Y.Z`, substituting the version.

The [release workflow](../.github/workflows/release.yml) checks that the tag matches the manifest and reruns CI on the tagged commit. It publishes the ZIP, offline preview, and `SHA256SUMS` only after all checks pass.
