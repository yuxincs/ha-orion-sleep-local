# Bed controls and sensors

Once you’ve [added the card](../README.md#3-add-the-dashboard-card), you can use it alongside Home Assistant’s standard entities and actions.

| Per side | Shared by the bed |
| --- | --- |
| Climate control with target, measured temperature, and on/off | [Follow occupancy](#follow-occupancy), quiet mode, RGB hub light, and brightness |
| Pad temperature, occupancy, heart rate, and breathing rate | Room humidity, hub state, firmware, and optional Wi-Fi signal |
| Daily schedule with temporary temperature changes | Fault, safety, and water checks plus a shared shutoff button on the Home Assistant device page |

## Dashboard card

The editor lets you choose a bed, set a title, name each side, and hide heart and breathing rates. With multiple beds, select one per card. Renaming an entity in Home Assistant won’t break the card.

<img src="bed-details.png" width="390" alt="Expanded card showing heart and breathing rates below each occupied pillow and room humidity in the header">

- **Sky** — The background follows the time of day in Home Assistant’s time zone, just like the [schedule editor](temperature-curve.md). Stars fade out in the morning and return in the evening.
- **Temperatures** — The large number shows the target rounded to the nearest degree. **Now** shows the measured pad temperature. Gray means the side is off or unavailable.
- **Pillows** — A person icon means occupied. A clear pillow means empty. A dash means uncertain or unavailable. Open **Bed details** to see whether the two sensors may be picking up the same sleeper. Occupancy is independent of heating, cooling and power.
- **Bedding** — Blue light moves toward the foot for cooling and coral light moves toward the pillows for heating. The card [estimates demand](protocol.md#bedding-animation) from confirmed readings. Actual heater and cooler activity is unverified. Enable reduced motion on your device to keep the colors still.
- **Controls** — Tap the large temperature to turn that side on or off. An off side shows its next temperature in gray. Tap **−** or **+** to change it by 1 °C or 1 °F. The change takes effect immediately on a running side and stays in Home Assistant on an off side. For example, a target of 21.5 °C displays as 22 °C. Tap **+** to set 23 °C. Consecutive taps send one request after a brief pause. To open Home Assistant’s climate panel, tap **•••** and then the **Now** reading.
- **Schedule** — Tap the schedule under either temperature to edit that side. Edit a time, drag a temperature dot or tap **Add point** to insert a named change. **Copy from …** loads the other side’s points for review. Tap **Save**, then turn on the **Schedule** switch to run it. [See the timing and override guide](temperature-curve.md).
- **Bed details (•••)** — Each occupied side shows heart rate in beats per minute and breathing rate in breaths per minute on the bedding. A dash marks a missing reading. Empty or uncertain sides show no rates. Room humidity appears in the header. Tap a reading for its history. Tap the up arrow or press Escape to collapse the details. Home Assistant saves your open or closed preference per account and restores it when you reopen the dashboard, including after a restart. The editor preview leaves this preference alone.
- **Bed settings (gear)** — Toggle [**Follow occupancy**](#follow-occupancy) and **Quiet mode**. Open **Hub light** to adjust color and brightness. Tap outside the popup or press Escape to close it.

## Left and right

**Stand at the foot of the bed facing the pillows.** Every card shows Home Assistant’s **Left occupancy** on the left pillow and **Right occupancy** on the right. Heart rate, breathing rate, signal overlap and history follow the same pillow.

Orion [names temperature zones from the sleeper’s perspective](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant#entities-per-bed). Power, temperature, schedules and saved names stay with those zones.

| Card side | Home Assistant sleep readings | Orion climate and schedule | Card YAML |
| --- | --- | --- | --- |
| Left (Sam) | Left | Right | `right_name` |
| Right (Alex) | Right | Left | `left_name` |

**Wrong pillow occupied?** Check with one side occupied and the other empty. Wait for any **Signal overlap** to clear. If Home Assistant shows the correct side, refresh the dashboard. Older cards can keep their saved YAML. The card ignores the old pillow setting.

If Home Assistant itself shows the wrong side, change **Swap sleep sensors** under **Settings → Devices & services → Orion Sleep Local → Configure**. The new mapping applies to **Follow occupancy** and every dashboard and automation using that bed. Temperature controls, names and schedules stay in place.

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

The card picker adds a `card_id` automatically. Keep it when editing a card. Cards without one share the **Bed details** preference for the same bed on the same dashboard view. If you copy a card and want an independent preference, give the copy a unique ID such as `card_id: bedroom_wall`.

## Follow occupancy

**One switch, two independent sides.** Each pillow controls the temperature zone beneath it on the card. For example, **Left occupancy** starts and stops Orion’s **Right** climate zone on the [left half of the bed](#left-and-right). New beds have **Follow occupancy** on by default. Updates preserve your switch setting.

Use **Bed settings** (the gear on the card) or **Controls** on the device page. Both show the same switch. It works with the dashboard closed and remembers your choice across restarts. Toggling it leaves the bed’s current power state alone.

<img src="bed-settings.png" width="348" alt="Bed settings with Follow occupancy, Quiet mode and Hub light">

To control it from a Home Assistant automation, target the bed’s **Follow occupancy** entity with `switch.turn_on`, `switch.turn_off` or `switch.toggle`.

- **Getting in** starts your side once its sensor confirms occupancy, usually after about three seconds. If both pads pick up the same movement, confirmation can take longer. Your side uses the temperature you saved while it was off, or the hub’s reported target. A side that’s already running stays as it is.
- **Getting out** starts a **30-second** countdown for your side, even if someone is still on the other side. Getting back in cancels your countdown. The other person can come and go without interrupting it.

Both sides use the same delay. To change it, open **Settings → Devices & services → Orion Sleep Local → Configure** and set **Shutoff delay** in seconds. Switching off **Follow occupancy** cancels both countdowns.

**Schedules take priority on their own side.** Bedtime starts your side even if it’s empty. If you leave during the night, your countdown waits until your Wake-up. [Daytime](temperature-curve.md#daytime) can turn your side off immediately when the whole bed empties after Wake-up or the deadline arrives. If your countdown finishes first, your side turns off and saves its Daytime temperature while the other side keeps running.

**Manual changes** to power or a running side’s temperature cancel that side’s countdown. Temperature changes leave a scheduled **Daytime** shutoff in place. Turning your side off keeps it off while you stay in bed, subject to the next [scheduled bedtime](temperature-curve.md#how-timing-works).

After setup or a disconnect, each side needs a fresh occupancy change. An unknown or unavailable reading never counts as an empty side. If the pillows show unreliable readings, turn off **Follow occupancy** while you check the sensors.

## Climate controls and actions

**While off**, the card and `climate.set_temperature` save your choice for that side in Home Assistant. Nothing is sent to the bed. The temperature survives a restart. Unless a scheduled point changes it first, it applies when you tap the number, call `climate.turn_on` or start the bed through **Follow occupancy**. A [scheduled start](temperature-curve.md#how-timing-works) uses the Bedtime temperature unless you chose **Until I cancel**. Once the hub reports the side on, Home Assistant clears the next-start value. **Until I cancel** stays in effect.

**While running**, `climate.set_temperature` changes the live target. The card marks a pending command and shows an error if the bed fails to confirm it. A running side then shows the hub’s reported target. If startup fails and the side stays off, the saved temperature remains available for the next attempt. **Now** always refers to the measured pad temperature.

**If an automation should turn on a side and set its target in one call**, include `hvac_mode: heat_cool`. For example, on a Celsius installation, replace the entity ID with the side you want to start.

```yaml
action: climate.set_temperature
target:
  entity_id: climate.orion_sleep_left
data:
  temperature: 22
  hvac_mode: heat_cool
```

Standard climate actions use Home Assistant’s configured temperature unit. The accepted range is 10–45 °C. A particular bed may apply narrower limits.

## Scheduled temperatures

Tap **Schedule**, the graph or the next change under the temperature for the side you want to edit. During a hold, tap the small stepped curve. On very narrow cards, tap **Edit** above the duration.

The **Schedule** switch below the tabs controls just that side. You can also use **Left schedule** or **Right schedule** on the bed’s Home Assistant device page. Check the [side mapping](#left-and-right) when matching the card to Home Assistant.

- **Save** keeps the schedule switch and any hold in place. A timed hold ends at the next applicable point in the updated schedule.
- **Schedule** shows the next change when enabled, such as **Starts at 10:45 PM**. Switching it off clears the hold, keeps the saved points and leaves the bed’s power and temperature alone.
- **Temperature changes** with **Schedule** on start a hold until the next applicable point. Tap the duration, such as **Until 3 PM** or **Until empty or 9 AM**, to switch to **Until I cancel**. Tap again to hold until the next point. Changing the duration leaves temperature and power alone.
- **×** beside the duration restores the scheduled temperature immediately. If that side is off, Home Assistant saves the target without starting it.
- **Turning off the side** manually during the night skips the remaining changes until the next Bedtime, even if you turn it back on. To rejoin it earlier, open the schedule and tap **Resume**.

**Daytime** turns off that side when both pads are empty after **Wake-up** or at the deadline, whichever comes first. With **Follow occupancy** on, that side’s countdown can finish Daytime earlier. After the bed confirms shutoff, Home Assistant saves the Daytime temperature for the next start, or the held temperature if you chose **Until I cancel**. [See an example](temperature-curve.md#daytime).

**After a restart** — Wait for a fresh bed report. A running side continues at its next scheduled change. An off side can receive a new saved target, but only Bedtime can start it on schedule. Both hold settings and manual shutoffs survive a restart. [See what happens to Daytime and paused schedules](temperature-curve.md#after-a-restart).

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

- **Unavailable entities** — A broker disconnect or 20 seconds without a valid report marks live readings and controls unavailable. Saved schedules remain editable. **Reconnecting…** means an enabled schedule is waiting for a fresh report. If the button returns to **Schedule**, open it to check whether you need to tap **Resume**. A frozen sleep sensor makes that side’s occupancy and vitals unavailable and cancels its **Follow occupancy** countdown.
- **Both pillows light up for one person** — One sleeper can trigger both pads, even minutes apart. Open **Bed details** and look for **Signal overlap**. The [occupancy filter](protocol.md#one-sleeper-two-signals) keeps an already confirmed sleeper visible. If both pads first appear together, as can happen after a restart, both may show `unknown` until one clears or the signals separate. Two people with similar readings can also trigger this warning. **Follow occupancy** waits for confirmation before starting a side. Turn it off if the wrong side starts. Check orientation when only one pad is active. Automations should check explicitly for `on` or `off`. Sleep readings are unsuitable for medical decisions.
- **Privacy** — Home Assistant may record the history of enabled sensors. Disable unwanted entities or [exclude them from Recorder](https://www.home-assistant.io/integrations/recorder/#configure-filter). Integration diagnostics omit credentials, network addresses, serials, occupancy, and vital signs. Avoid sharing raw MQTT output.
- **Wi-Fi signal** — Enable this diagnostic entity under the device’s entity settings if needed. Firmware appears on the device page.
