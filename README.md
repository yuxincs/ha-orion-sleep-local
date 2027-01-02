# Orion Sleep Local

Control your Orion Sleep topper from Home Assistant. Set a temperature for each side, schedule changes throughout the day and night and see which side is occupied.

> **Local MQTT only.** This unofficial integration can’t connect through Orion’s cloud. You’ll need to point the bed’s hub at your own MQTT broker using [local DNS](#1-connect-the-bed).
>
> **The official Orion app loses access to the bed** until you [switch back](#switch-back-to-the-orion-app).

[Set up your bed](#1-connect-the-bed) · [Offline demo](https://github.com/yuxincs/ha-orion-sleep-local/releases/latest/download/orion-sleep-preview.html) · [Latest release](https://github.com/yuxincs/ha-orion-sleep-local/releases/latest)

<img src="docs/orion-sleep-card.png" width="390" alt="Orion Sleep dashboard showing two temperature controls, occupancy on the pillows and a separate schedule for each side.">

To try the card before changing your network, download the offline demo and open the HTML file in a browser. It uses a simulated bed.

## 1. Connect the bed

You’ll need **Home Assistant Core 2026.10 or later**, a broker such as Mosquitto to pass messages between the bed and Home Assistant, and access to your local DNS settings. If your broker already receives `orion/+/out` reports, [skip to installation](#2-install-and-configure).

Already using MQTT with Zigbee2MQTT? Keep your existing login rules. If port 1883 requires a password, run a separate bed broker on a different IP address.

1. **Prepare the broker.** Reserve local IP addresses for the hub and broker. The hub uses **TCP 1883** without a password or encryption. Only allow the hub to reach this port. Never forward it from the internet. Our [Mosquitto example](examples/mosquitto/README.md) gives Home Assistant a password-protected connection on **1884**.
2. **Update local DNS.** Point `dev.orionbed.com` to the broker’s local IP with an A record. See [Ember & Tide’s DNS examples](https://github.com/ncbudd/ember-tide/blob/main/docs/bed-cutover.md#1-add-the-dns-record) for UniFi, Pi-hole, AdGuard Home and other setups. You can use the guide without installing Ember & Tide.
3. **Reconnect the hub.** Unplug it for 10 seconds, then plug it back in. Within a minute, look for fresh `orion/<serial>/out` messages on the broker. Check both sides’ power and temperatures after restarting.

## 2. Install and configure

In HACS, open **⋮ → [Custom repositories](https://www.hacs.xyz/docs/faq/custom_repositories/)** and add this URL as an **Integration**. Find **Orion Sleep Local** and download it. The dashboard card is included.

```text
https://github.com/yuxincs/ha-orion-sleep-local
```

**Manual install** — Extract `orion_sleep_local-<version>.zip` from the [latest release](https://github.com/yuxincs/ha-orion-sleep-local/releases/latest) into `/config`.

Restart Home Assistant and open **Settings → Devices & services → Add integration → Orion Sleep Local**.

| Choose | When to use it |
| --- | --- |
| **Connect to a separate broker** | You set up a broker for the bed. Enter its local address, credentials and the port reserved for Home Assistant (**1884** in our example). |
| **Use Home Assistant’s MQTT connection** | Home Assistant’s [MQTT integration](https://www.home-assistant.io/integrations/mqtt/) already has access to the bed’s reports and commands. This reuses its broker connection. |

Without Home Assistant’s MQTT integration, the separate broker form opens directly. Leave **Bed serial number** blank to discover your bed. Setup sends no commands. Once connected, the bed can [start and stop automatically](#follow-occupancy).

## 3. Add the dashboard card

Refresh your browser or reopen the Home Assistant app. Edit the dashboard, choose **Add card → By card** and search for **Orion Sleep**. Pick the bed, name each side and save.

The card shows the bed **from the foot, facing the pillows**. Home Assistant’s **Left occupancy** lights the left pillow and **Right occupancy** lights the right. Temperature controls and schedules use Orion’s zone names. If a pillow looks reversed, [check the bed’s sensor mapping](docs/controls.md#left-and-right).

## 4. Use the controls

- **Power and temperature** — Tap the large temperature to turn that side on or off. Each tap of **−** or **+** changes the target by 1 °C or 1 °F. While a side is off, this [saves its next temperature](docs/controls.md#climate-controls-and-actions) without starting it. **Now** shows the measured pad temperature.
- **Bed details** — Tap **•••** to see heart and breathing rates [under each occupied pillow](docs/controls.md#dashboard-card) and room humidity in the header. Tap a reading for its history. Home Assistant remembers whether you left details open or closed, even after a restart. Tap the gear for **Follow occupancy**, **Quiet mode** and **Hub light**.
- **Daily schedule** — Tap **Schedule**, the graph or the next change under either temperature. Edit the five built-in points or use **Add point** for a named change at any unused time. Points sort automatically from Bedtime. Tap **Save**, then turn on the **Schedule** switch below the side tabs. Home Assistant runs it with the dashboard closed.
- **Temporary changes** — With **Schedule** on, **−** and **+** hold your temperature until the next point. Tap the duration, such as **Until 3 PM**, to switch to **Until I cancel** or back. Tap the small stepped curve to edit that side’s schedule without ending the hold. Tap **×** to [resume the scheduled temperature](docs/temperature-curve.md#temporary-changes) immediately.
- **Bedtime and Daytime** — Bedtime starts that side at the scheduled time. Daytime turns it off when the bed empties after Wake-up or at the deadline, whichever comes first. Daytime saves a temperature for the next start. [Points after the deadline](docs/temperature-curve.md#daytime) can update it without turning the bed on. **Until I cancel** keeps your temperature through Daytime and Bedtime.

### Follow occupancy

**Follow occupancy** is on by default for new beds. Each side works independently. When you get in, only your side starts. When you get out, your side turns off after **30 seconds** even if someone is still on the other side. Getting back in cancels your countdown. Your schedule takes priority from Bedtime to Wake-up.

Turn it off in **Bed settings** or on the bed’s device page. Updates preserve the existing switch state. [Change the delay or use the switch in automations](docs/controls.md#follow-occupancy).

## Troubleshooting and privacy

- **No fresh Orion reports?** Check that `dev.orionbed.com` resolves to your broker’s local IP on the bed’s network. [Check ports, permissions and discovery](docs/controls.md#broker-connection).
- **Brief disconnect?** Home Assistant [retries pending changes](docs/controls.md#reconnecting) after a fresh report, with up to three attempts in 60 seconds for manual and scheduled commands.
- **Restarted Home Assistant?** Enabled schedules continue after a fresh, healthy bed report. Missed bedtimes stay missed. [Upgrading from v0.8.2 or earlier?](docs/temperature-curve.md#after-an-update) Tap **Schedule → Resume** once on each enabled side.
- **Privacy** — Keep raw MQTT messages private. They can include your serial number, Wi-Fi details and sleep readings. [Manage sensor history](docs/controls.md#troubleshooting-and-privacy).

### Switch back to the Orion app

Remove the local DNS override and any internet block you added for the hub. Unplug it for 10 seconds, reconnect it and check both sides in the Orion app. Local controls and schedules will no longer reach the bed.

## Community credits

Thank you to everyone who documented how Orion works locally.

- **u/jMeo3jFRCHmp** shared the [local MQTT setup and commands](https://www.reddit.com/r/Orion_Sleep/comments/1va4pe0/comment/p1kxqeu/) and [sleep sensor notes](https://www.reddit.com/r/Orion_Sleep/comments/1va4pe0/comment/phz4axj/) in r/Orion_Sleep.
- **ncbudd** documented how to [switch to a local broker and back](https://github.com/ncbudd/ember-tide/blob/main/docs/bed-cutover.md) in Ember & Tide.
- **tdickman** published [hardware test results](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant/blob/main/docs/live-test-report.md) and [investigated occupancy readings](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant/blob/main/docs/sensor-investigation.md).

We [checked live readings](docs/protocol.md#evidence) on firmware 2.6.3 and tested commands with a simulated hub.

[Controls and sensors](docs/controls.md) · [Temperature schedules](docs/temperature-curve.md) · [Development](docs/development.md)
