# Bed controls and sensors

Once you’ve [added the card](../README.md#3-add-the-dashboard-card), you can use it alongside Home Assistant’s standard entities and actions.

| Per side | Shared by the bed |
| --- | --- |
| Climate control with target, measured temperature, and on/off | [Follow occupancy](#follow-occupancy), quiet mode, RGB hub light, and brightness |
| Pad temperature, occupancy, heart rate, and breathing rate | Room humidity, hub state, firmware, and optional Wi-Fi signal |
| Nightly temperature curve, manual holds and skips | Fault, safety, and water checks plus a button to turn off both sides |

## Dashboard card

The editor lets you choose a bed, set a title, name each side, and hide heart and breathing rates. With multiple beds, select one per card. Renaming an entity in Home Assistant won’t break the card.

- **Temperatures** — The large number shows the target rounded to the nearest degree. **Now** shows the measured pad temperature. Gray means the side is off or unavailable.
- **Pillows** — A person icon means occupied. A clear pillow means empty. A dash means uncertain or unavailable. Open **Bed details** to see whether the two sensors may be picking up the same sleeper. Occupancy is independent of heating, cooling and power.
- **Bedding** — Blue light moves toward the foot for cooling and coral light moves toward the pillows for heating. The card [estimates demand](protocol.md#bedding-animation) from confirmed readings. Actual heater and cooler activity is unverified. Enable reduced motion on your device to keep the colors still.
- **Controls** — Tap the large temperature to turn that side on or off. An off side shows its last reported target in gray. Tap **−** or **+** to change an active side by 1 °C or 1 °F. For example, a target of 21.5 °C displays as 22 °C. Tap **+** to set 23 °C. Consecutive taps send one request after a brief pause. To open Home Assistant’s climate panel, tap **•••** and then the **Now** reading.
- **Temperature curve** — Drag a point, tap a time or adjust a temperature. The sliders button shifts all points together and lets you copy the other side. **Save curve** stores the plan. **Follow curve** turns that side on at bedtime and follows the saved temperatures. [See the timing and override guide](temperature-curve.md).
- **Bed details (•••)** — See occupancy, heart rate, breathing rate and room humidity. Tap a reading for its history. Tap the up arrow or press Escape to collapse the details.
- **Bed settings (gear)** — Toggle [**Follow occupancy**](#follow-occupancy) or **Quiet mode**, open **Hub light** to adjust color and brightness, or **Turn off both sides**. Tap outside the popup or press Escape to close it.

## Left and right

**Stand at the foot of the bed facing the pillows.** The card and its curve editor match what you see. Orion [names the sides from the sleeper’s perspective](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant#entities-per-bed). By default, each pillow follows its temperature zone. Home Assistant entities, YAML keys and automation targets keep Orion’s convention.

| Card side | Home Assistant entity | Card YAML |
| --- | --- | --- |
| Left (Sam) | Right | `right_name` |
| Right (Alex) | Left | `left_name` |

**Wrong pillow occupied?** Check with one side occupied and the other empty. Wait for any **Signal overlap** to clear.

- **Home Assistant is correct, but the card is reversed.** Edit the card and enable **Match pillows to Home Assistant sides** (`match_sleep_entities: true`). The left pillow now shows HA Left and the right pillow shows HA Right. Occupancy, heart rate, breathing rate and their history links move together on this card. Home Assistant entities and automations stay unchanged.
- **The Home Assistant entities themselves are reversed.** Open **Settings → Devices & services → Orion Sleep Local → Configure** for that bed and change **Swap sleep sensors**. This changes the readings available to all dashboards and automations for that bed.

Both settings leave temperatures, power, names and curves in place.

### Card YAML

For a single bed, the minimal YAML is `type: custom:orion-sleep-card`. All other fields are optional.

```yaml
type: custom:orion-sleep-card
title: Bedroom
right_name: Sam
left_name: Alex
show_vitals: true
# device_id: YOUR_HOME_ASSISTANT_DEVICE_ID
```

## Follow occupancy

Open **Bed settings** (the gear on the card) or **Controls** on the bed’s Home Assistant device page. Both show the same **Follow occupancy** switch. It starts off, remembers your choice across restarts and works with the dashboard closed. Flipping the switch leaves the current power settings alone.

<img src="bed-settings.png" width="348" alt="Bed settings with Follow occupancy, Quiet mode, Hub light and Turn off both sides">

To control it from a Home Assistant automation, target the bed’s **Follow occupancy** entity with `switch.turn_on`, `switch.turn_off` or `switch.toggle`.

- **First arrival** starts both sides after about three seconds of confirmed occupancy. Each side uses its own target reported by the hub. If either side is already on, the integration leaves both sides as they are.
- **Last departure** starts a **30-second** countdown. Both sides turn off together if both sensors stay clear. A return on either side or switching off **Follow occupancy** cancels the countdown.

To change the delay, open **Settings → Devices & services → Orion Sleep Local → Configure** and set **Shutoff delay** in seconds.

**Temperature curves take priority.** A scheduled side still starts at bedtime in an empty bed. If everyone leaves during a curve, the countdown waits for the last active curve to reach wake-up. An empty bed preheating before anyone gets in has no departure to trigger shutoff.

Manual power and target changes cancel a pending shutoff. Turning the bed off manually keeps it off while someone remains in bed, subject to the next [scheduled bedtime](temperature-curve.md#how-timing-works). Occupancy controls require a new occupancy change after setup or a disconnect. Unknown or unavailable readings never count as an empty bed. Check that your occupancy readings are reliable before enabling automatic power.

## Climate controls and actions

Use the left and right climate entities with the dashboard or standard `climate` actions. Each accepts one target. The hub decides when to heat or cool. Setting a target enables the side. Turning a side back on reuses its current reported target. Turning it off leaves the other side alone. Verify side assignment on your installation.

**Set both temperatures** sends both targets together. In **Developer tools → Actions**, select the bed and enter degrees Celsius. Omitting `right` uses the left target for both sides.

```yaml
action: orion_sleep_local.set_temperatures
data:
  device_id: YOUR_HOME_ASSISTANT_DEVICE_ID
  left: 22
  right: 23
```

Standard climate actions use Home Assistant’s configured temperature unit. The two-side action always uses °C. The accepted range is 10–45 °C. A particular bed may apply narrower limits.

## Scheduled temperatures

Tap **Schedule** under either temperature to open the editor. Turn on **Follow curve** there or use the **Follow left curve** or **Follow right curve** switch in Home Assistant. Once a side is set to start automatically, the card shows **Starts at** with its next bedtime. **Skip tonight** cancels one night. Turning off a side during the night keeps it off until the next bedtime.

**Daytime** is the fifth point on every curve. After **Wake-up**, that side changes to your chosen temperature when the whole bed is empty or at the time you set, whichever comes first. It works independently of **Follow occupancy** and never turns on an off side. To keep the Wake-up temperature, choose that same temperature for Daytime. [See an example](temperature-curve.md#daytime).

**After a restart** — Wait for a fresh bed report. A running side continues at its next scheduled change. An off side waits for its next bedtime. **Hold** and **Skip tonight** keep their original end times. [See what happens to Daytime and paused schedules](temperature-curve.md#after-a-restart).

**Upgrading from v0.8.2 or earlier** — [Review each enabled side](temperature-curve.md#after-an-update) and tap **Schedule → Resume** once.

## Reconnecting

**Brief disconnects** — If the hub stops reporting during a command, Home Assistant keeps the request in memory for up to 60 seconds. When reports return, it checks whether the change already took effect. It retries only missing steps, with up to three attempts in total. A newer request for the same control replaces a waiting one. A scheduled bedtime can still start the bed during this recovery window.

Requests expire on a longer outage, hub reboot, Home Assistant restart or integration reload. If a command fails, check the current state before trying again. The temperature target can be accepted well before the pad reaches it.

## Broker connection

If setup shows **No fresh Orion reports arrived**, check the path from the bed to Home Assistant.

1. Run `nslookup dev.orionbed.com` from a device using the same DNS server as the hub. Expect your broker’s private IP. Check for other DNS servers, a public alias or an IPv6 address that might send the hub elsewhere.
2. Look for the hub in the broker log on TCP 1883. The [Mosquitto example](../examples/mosquitto/README.md) allows the hub to send status and history and receive commands. Keep its anonymous port restricted to the hub.
3. For a separate connection, enter the broker’s own hostname or IP address. Home Assistant uses **1884** in the example. Enter your actual port and credentials. Enable TLS only if this port supports TLS and has a trusted certificate matching the hostname.
4. Make sure Home Assistant can read `orion/+/out` and publish to `orion/+/in`. Discovery listens for four seconds. If your broker blocks wildcard subscriptions, enter the serial from `orion/<serial>/out`. Only a fresh status report completes setup. A retained message won’t work.

Add each bed separately. To change brokers, choose **Reconfigure** and enter the password again if needed. The bed keeps its serial and entity IDs.

For a manual installation, confirm that `/config/custom_components/orion_sleep_local/manifest.json` exists and restart Home Assistant.

## Troubleshooting and privacy

- **Unavailable entities** — A broker disconnect or 20 seconds without a valid report marks live readings and controls unavailable. Saved curves remain editable. **Reconnecting…** means an enabled curve is waiting for a fresh report. If the button returns to **Schedule**, open it to check whether you need to tap **Resume**. A frozen sleep sensor makes that side’s occupancy and vitals unavailable and cancels automatic shutoff.
- **Signal overlap** — One sleeper can trigger both sensors. When the [occupancy filter](protocol.md#sleep-readings) suspects an echo, Home Assistant shows the second side as `unknown` with `possible_echo: true` and hides its rates. The first sensor to respond can be on the other half of the bed. Check orientation when one pillow shows occupied and the other is empty. Automations should check explicitly for `on` or `off`. Sleep readings are unsuitable for medical decisions.
- **Privacy** — Home Assistant may record the history of enabled sensors. Disable unwanted entities or [exclude them from Recorder](https://www.home-assistant.io/integrations/recorder/#configure-filter). Integration diagnostics omit credentials, network addresses, serials, occupancy, and vital signs. Avoid sharing raw MQTT output.
- **Wi-Fi signal** — Enable this diagnostic entity under the device’s entity settings if needed. Firmware appears on the device page.
