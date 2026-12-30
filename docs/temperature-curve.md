# Overnight temperature curve

Tap **Schedule** under either temperature. The tabs match the view from the foot of the bed facing the pillows. The [side mapping](../README.md#3-add-the-dashboard-card) keeps each profile on its original Orion zone. Both sides have independent plans that repeat daily. Tap the time or graph to reopen the editor.

<img src="temperature-curve.png" width="390" alt="Temperature curve editor showing Wake-up at 80 °F and a dashed step to Daytime at 72 °F when the bed empties or by 9 AM">

## Edit a night

1. Select the side. A new curve starts flat at the reported target rounded to the nearest degree, or 72 °F or 22 °C if unavailable.
2. Drag a dot up or down, tap **−** or **+**, or type a temperature. Tap the time in the same row to move a change. Keyboard users can focus a dot and press the arrow keys.
3. Choose **Steps** to hold each target until the next point or **Gradual** to spread changes across each interval through **Wake-up**. The dashed line shows the final [Daytime](#daytime) step.
4. Tap **Save curve**. Saving never sends a bed command. If the side is already following a curve, **Use … now** lets you apply a changed target immediately.
5. Turn on **Follow curve** to start that side automatically at bedtime. The card shows **Starts at** with the next bedtime. Open the curve to see the starting temperature too. You can still tap the large temperature on the main card to control power manually.

The sliders button opens **Curve options**. Shift all times by 15 minutes, warm or cool every point by 1 °C or 1 °F, or copy the other side's points and shape. Copying preserves each side's power and Follow settings. All edits preview before saving. **Cancel** restores the saved curve.

The first four points follow [Orion's bedtime, early night, late night, and wake-up stages](https://orionsleep.com/pages/features). Enter all five points in order within 24 hours of bedtime. They may cross midnight. The graph shows targets. The pad takes time to reach them.

| Example night | Bedtime | Early night | Late night | Wake-up | Daytime |
| --- | --- | --- | --- | --- | --- |
| Time | 10:30 PM | 1:00 AM | 4:30 AM | 7:00 AM | When empty or by 9 AM |
| Target | 68 °F | 66 °F | 69 °F | 74 °F | 72 °F |

At 10:30 PM this side turns on at 68 °F, even if the hub is off. With **Steps**, the first change is to 66 °F at 1 AM. With **Gradual**, the target drops to 67 °F at 11:45 PM and to 66 °F at 1 AM. A gradual curve changes by 1 °F or 1 °C at a time, using the unit saved with the profile.

Home Assistant saves whole degrees in the unit you choose. A time-only edit keeps the original unit and targets even if you’ve switched the dashboard to another unit.

## Daytime

**Daytime** is the fifth point on every curve. Set its temperature and choose a deadline after **Wake-up** and before the next bedtime. New curves default to 9 AM. To keep the wake-up temperature all day, set both points to the same temperature.

In the example above, **Wake-up** sets 74 °F at 7 AM. The target changes to 72 °F **once**, in a single step even in **Gradual** mode.

| What happens | When Daytime starts |
| --- | --- |
| The bed is already empty at 7 AM | At 7 AM, going straight to 72 °F |
| The last person gets up at 7:40 AM | At 7:40 AM |
| Someone stays in bed past 9 AM, or a sensor is unavailable | At 9 AM, provided the hub is online and the side is still running |

Each side waits for its own **Wake-up**. Both sensors must give fresh, clear readings for an early change. **Follow occupancy** can stay off. If enabled, it still handles power separately and the daytime target goes to the bed before the delayed shutoff. The point never turns a side back on.

A manual temperature or power change after **Wake-up** cancels that side’s pending Daytime change. After a brief disconnect, the integration waits for fresh occupancy readings or the deadline. Editing a pending point replaces the deadline if the new time is still ahead. Turning **Follow curve** on after **Wake-up** leaves Daytime for the following morning.

In the [offline simulation](../examples/card.html#daytime), choose **After wake-up** to start at Sam's 7:30 AM wake-up. Tap **Leave bed** to apply 72 °F immediately, or **Next change** to wait until 9 AM. Reload to try the other path.

## Change plans for tonight

| Control or event | What happens |
| --- | --- |
| **Hold** or a manual temperature change during the night | The current setting lasts until the next named phase, even during a gradual change. |
| **Skip tonight** | Skip the rest of this night, or the upcoming night including startup if tapped during the day. Power stays as it was. |
| Turn off a side during the night | Skip the remaining changes for that side. Automatic power returns at the next bedtime. Turning it back on manually does not cancel the skip. |
| **Resume** | Clear a hold, skip or pause. An off side waits for the next bedtime. A running side gets the current target immediately during an active night. |
| Turn off **Follow curve** | Keep the saved plan and the current bed settings. Cancel future changes until enabled again. |
| Brief connection loss | **Reconnecting…** appears while the integration waits for a fresh report. A scheduled start can still run if the bed returns within 60 seconds of its last report. Gradual curves go directly to the current step. |
| No reports for 60 seconds | Pending commands expire. Active nights pause. A future bedtime that has yet to arrive stays scheduled. |
| Home Assistant restart or integration reload | [Continue at the next change](#after-a-restart) after a fresh, healthy report. Holds and skips keep their original end times. |
| Detected hub reboot, fault, safety alert or water warning | Pause the schedule. After the problem clears, check the current state and tap **Resume**. |

## After a restart

While **Reconnecting…** is visible, the schedule waits for a new report from the bed. Once the hub reports healthy, Home Assistant sets the next timer. **Hold** still ends at the next named phase. **Skip tonight** and a manual shutoff still protect the rest of the skipped night. Expired overrides clear automatically.

- **Side on** — The current setting stays in place until the next change, including the next step of a gradual curve. Home Assistant skips any steps missed while it was down.
- **Side off** — The schedule waits for the next bedtime. If bedtime was 10:30 PM and the first live report arrives at 10:31 PM, the schedule leaves that side off for the night.
- **Daytime pending** — If Wake-up already ran, the side is still running at its wake-up target and the deadline is ahead, Daytime can still run once. An early change needs fresh readings from both pads. Home Assistant skips a missed Wake-up or Daytime deadline.
- **Schedule paused** — A restart preserves the pause. Check the bed and tap **Schedule → Resume** when ready.

Home Assistant stores each side’s schedule and overrides with the integration settings. You can leave the dashboard closed. Pending MQTT commands expire on restart.

## How timing works

The profile lives in Home Assistant. The [local protocol](protocol.md#implemented-commands) supports individual setpoints. No whole-curve upload to the hub has been verified. Keep Home Assistant and the broker running. The dashboard can stay closed.

The integration schedules [one timer](https://contributors.home-assistant.io/core/integrations/events/#time) for each side's next change. It never polls. Editing the curve replaces the pending timer. Enabling a saved curve during an active night applies the current target if the side is already on. An off side waits for the next bedtime, even if you enable it a minute after bedtime. Turning on an already enabled Follow switch respects holds and skips.

Within a curve, only the bedtime timer can start an off side. A start requires recent reports with clear fault, safety and water checks. If both sides are due together, the integration sets both targets in one command. It waits for confirmation before turning on a stopped hub. If shared power might also start an unscheduled side, the integration blocks the start. Check the settings and use **Bed settings → Turn off both sides** to clear both sides before retrying.

If the connection drops during a change, the integration checks the first fresh report and retries only missing steps. For example, if the bedtime target was accepted but shared power is still off, it rechecks the schedule and safety readings before starting the hub. Turning off **Follow curve**, skipping the night or manually switching off that side cancels a delayed start.

The [Follow occupancy switch](../README.md#follow-occupancy) applies to the whole bed. Bedtime starts each scheduled side regardless of occupancy. While a curve is running, including during a hold, occupancy changes leave its targets and power alone. If the last person leaves at 6:45 AM and the last active curve wakes at 7 AM, the default 30-second countdown starts at 7 AM. If anyone returns before 7:00:30, the bed stays on.

Near bedtime the schedule takes priority. The integration leaves 20 seconds per command for the hub to reply. It defers shutoff if bedtime is within 20 seconds and leaves startup to the curve if there is too little time to finish it first (up to 40 seconds for two commands). Skipping a curve leaves **Follow occupancy** unchanged.

Times use Home Assistant's configured time zone. A repeated local time runs on its first occurrence. A missing time moves forward to the first valid instant. If several points coincide, the last one wins. Changing the configured time zone pauses active plans.

## After an update

Existing half-degree Celsius points round up once when the integration loads. For example, 20.5 °C becomes 21 °C. Your times, holds, skips and safety pauses stay in place. Rounding sends no command to the bed.

Older four-point curves gain a Daytime point with the same temperature as Wake-up. Its deadline is two hours later, or one minute before the next bedtime if that comes first. If Wake-up was already one minute before bedtime, it moves one minute earlier along with any directly adjacent points. Bedtime stays fixed. Existing five-point curves keep their settings.

Restart Home Assistant and refresh the dashboard. Your points, curve shape and Follow switches carry over.

**Coming from v0.8.2 or earlier?** Those versions saved the Follow switch without recording holds, skips or safety pauses. To prevent an unexpected start, enabled schedules stay paused for this upgrade. Open **Schedule** on each side, check the bedtime and temperature, then tap **Resume** once. On a running side during the night, Resume applies the current target immediately. Future [routine restarts](#after-a-restart) need no action.

Turn off **Follow curve** to leave a schedule disabled. If you set up separate routines for power or temperature changes, disable any that would conflict. The integration leaves existing Home Assistant routines untouched.

## Entity and action reference

Each side exposes a **Follow** switch, a **curve phase** sensor and a **next curve change** timestamp sensor. The timestamp is unknown when no change is pending. Phase attributes include `status`, `active`, `starts_at_bedtime`, `daytime_pending`, `curve`, `revision`, `planned_temperature`, `next_at` and `next_temperature`. The `scheduled` status shows the next automatic start for an off side. The `starting` status means the hub is powering up. The two temperature attributes are in °C. Points in `curve` use the unit specified there.

When `daytime_pending` is true, the phase is `wake_up` and `next_at` is the **latest** time for the change. After either trigger, the phase becomes `daytime` and the timestamp advances to the next bedtime.

All curve actions target a Follow switch. Use `switch.turn_on` and `switch.turn_off` to enable and disable following. The integration also exposes `orion_sleep_local.hold_curve`, `orion_sleep_local.resume_curve` and `orion_sleep_local.skip_tonight`.

The `save_curve` action requires all five points in whole degrees. If a script or automation sends half degrees, update those values before calling the action. To save through **Developer tools → Actions**, replace the example switch ID with your entity. An optional `expected_revision` rejects a stale edit.

```yaml
action: orion_sleep_local.save_curve
target:
  entity_id: switch.bedroom_follow_left_curve
data:
  unit: "°F"
  mode: steps
  points:
    - {time: "22:30", temperature: 68}
    - {time: "01:00", temperature: 66}
    - {time: "04:30", temperature: 69}
    - {time: "07:00", temperature: 74}
    - {time: "09:00", temperature: 72}
```
