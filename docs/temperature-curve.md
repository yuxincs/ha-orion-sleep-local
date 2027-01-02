# Daily temperature schedule

Each side has its own daily schedule. Tap **Schedule**, the graph or the next change under that side’s temperature. During a [hold](#temporary-changes), tap the small stepped curve. The tabs match the view from the foot of the bed facing the pillows. The [side mapping](../README.md#3-add-the-dashboard-card) keeps each schedule on its original Orion zone.

<img src="temperature-curve.png" width="390" alt="Sam’s schedule with a white line at 11 PM between Bedtime and Wind down, a Snooze point and Daytime shutoff by 9 AM">

## Edit the schedule

1. Choose a side. Every schedule has five built-in points, **Bedtime**, **Early night**, **Late night**, **Wake-up** and **Daytime**. Change their times and temperatures in the rows below the graph.
2. Tap **Add point** for another change. The card suggests an open time and a name like *Point 1*. Keep them or choose your own. Tap **×** beside a name to remove that point.
3. Drag a dot up or down, tap **−** or **+**, or type a temperature. Keyboard users can focus a dot and press the arrow keys.
4. Tap **Save**, then turn on the **Schedule** switch below the side tabs. The lavender **Bedtime** point starts that side. The gold **Daytime** point marks [when it turns off](#daytime).

The white line marks the current time in Home Assistant’s time zone. It moves every minute and crosses the right margin between the last point and the next Bedtime.

The bed card and schedule header follow Home Assistant’s clock. The sky shifts from indigo at night to peach in the morning, warm orange at midday and rose in the evening.

Under **Schedule**, you’ll see the next change or **Off**. If you see **Save before turning on**, tap **Save** or cancel the edits first. **Save** leaves the switch as it was and sends no bed commands. You can switch a schedule off even while editing. If the new target differs from a running side’s current setting, tap **Use … now** to apply it immediately.

Add up to 19 named points at any unused time of day, including [after the Daytime deadline](#daytime). Names can have up to 32 characters. Keep the five built-in points in order. The editor sorts extra points by time, starting at Bedtime. Scroll a long graph sideways to see more points.

To reuse the other side’s points, tap **Copy from …** (for example, **Copy from Alex**). Review the names, times and temperatures, then tap **Save** or **Cancel**. Copying leaves power and schedule switches alone. A new schedule still uses the listed times, even if you copy from a [Gradual schedule](#after-an-update).

### Example night

| Time | Point | What happens |
| --- | --- | --- |
| 10:45 PM | Bedtime | This side turns on at 78 °F. |
| 11:45 PM | Wind down | An extra point sets 76 °F. |
| 1:30 AM | Early night | The target drops to 74 °F. |
| 5 AM | Late night | The target returns to 76 °F. |
| 7:30 AM | Wake-up | The target rises to 80 °F if the bed is still occupied. |
| 8:15 AM | Snooze | Another extra point sets 77 °F if Daytime hasn’t already run. |
| By 9 AM | Daytime | This side turns off and saves 72 °F for the next start. |

New schedules change the target at the listed times. Here, the target stays at 78 °F until 11:45 PM, then drops to 76 °F. The pad takes time to reach the target.

A new schedule starts at the temperature shown on the card, or 72 °F or 22 °C if unavailable. Home Assistant stores whole degrees. Editing only times or names preserves the original unit and targets, even if the dashboard now uses another unit.

## Daytime

Choose the latest shutoff time after **Wake-up** and before the next **Bedtime**. The default is 9 AM. Daytime runs as soon as both pads report empty after Wake-up or the deadline arrives, even with **Follow occupancy** off.

With [**Follow occupancy**](controls.md#follow-occupancy) on, your countdown can finish Daytime sooner and save your Daytime temperature while the other side keeps running.

| In the example above | When this side turns off |
| --- | --- |
| The bed is already empty at Wake-up | 7:30 AM, skipping the Wake-up and Snooze temperatures |
| You get up first at 7:40 AM with **Follow occupancy** on | 30 seconds later by default, even if the other person stays in bed |
| The last person gets up at 7:40 AM | 7:40 AM, skipping Snooze |
| You stay in bed or the sensors are unavailable | 9 AM, provided the hub is online and the side is still running |

The dashed line leads to the **Daytime** temperature. Home Assistant waits for the bed to confirm shutoff, then saves 72 °F for the next manual or occupancy start. There’s no ramp or temperature command at shutoff. You can change the saved value while that side is off.

**After the Daytime deadline**, each extra point sets a target in one step. For example, add *Afternoon* at 3 PM with a target of 70 °F. An early shutoff cancels *Snooze* but leaves *Afternoon* scheduled. The 9 AM deadline and 78 °F Bedtime target stay the same.

- **Side on** — Home Assistant changes the target to 70 °F and waits for the bed to confirm it.
- **Side off** — Home Assistant saves 70 °F for the next manual or occupancy start. It sends no MQTT command and leaves the side off.

Adjusting the temperature after Wake-up keeps shutoff in place. An early Daytime ends a timed hold. With **Until I cancel**, Daytime turns that side off and saves the held temperature. Editing a pending deadline replaces it if the new time is still ahead. Turning on **Schedule** after Wake-up leaves the morning changes for the following day.

In the [offline simulation](../examples/card.html#afternoon), choose **Afternoon target** and press **Next change** twice. Sam’s side turns off at 9 AM and the saved temperature changes at 3 PM. Choose **Extra points** to edit Wind down and Snooze, or **After wake-up** to try **Leave bed**.

## Temporary changes

With **Schedule** on, adjusting a side’s temperature starts a hold until its next applicable point. On an off side, Home Assistant saves the target without sending an MQTT command.

<img src="hold-duration.png" width="390" alt="Sam is holding 78 °F until 3 PM. Alex is holding 68 °F until cancelled. Each side has a stepped curve button, a duration label and a separate × button.">

Tap the **duration label** to switch between the next point and **Until I cancel** without changing temperature or power. Tap **×** beside it to restore the scheduled target immediately. On an off side, this only updates the saved temperature. [Try both controls in the offline simulation](../examples/card.html#holds).

**Until I cancel** skips all scheduled temperature changes, including custom points. Further adjustments update the held temperature. **Follow occupancy** keeps working. Daytime turns the side off and saves the held temperature. Bedtime starts it at that temperature. The hold survives power changes, schedule edits and Home Assistant restarts.

| Control or event | What happens |
| --- | --- |
| **Until 3 PM** | The timed hold ends at the next applicable point, such as *Afternoon* at 3 PM. |
| **Until empty or 9 AM** | Daytime is next. The timed hold ends when the bed empties or at 9 AM, whichever comes first. |
| Edit during a hold | Tap that side’s stepped curve or, on very narrow cards, **Edit** above the duration. **Save** keeps the hold in place. A timed hold follows the next applicable point in the updated schedule. |
| Manually turn off a side during the night | Skip the remaining changes until the next Bedtime, even if you turn that side back on manually. |
| **Resume** in the schedule editor | Restore the schedule after a manual shutoff or safety pause. An off side stays off until Bedtime unless you start it another way. A running side gets the current target immediately during an active night. |
| Turn off **Schedule** | Clear the hold and stop future changes for that side. Keep the saved points and the bed’s current power and temperature. |
| Brief connection loss | **Reconnecting…** appears while the integration waits for a fresh report. A scheduled start can still run if the bed returns within 60 seconds of its last report. Older Gradual schedules go directly to the current step. |
| No reports for 60 seconds | Pending commands expire. Active nights pause. A future bedtime that has yet to arrive stays scheduled. |
| Home Assistant restart or integration reload | [Continue at the next change](#after-a-restart) after a fresh, healthy report. Both hold settings and manual shutoffs survive a restart. |
| Detected hub reboot, fault, safety alert or water warning | Pause the schedule. After the problem clears, check the current state and tap **Schedule → Resume**. |

## After a restart

While **Reconnecting…** is visible, the schedule waits for a new report from the bed. Once the hub reports healthy, Home Assistant sets the next timer. A timed hold ends at the next applicable point or an early Daytime shutoff. **Until I cancel** stays in effect. A manual shutoff keeps scheduled changes off until the next Bedtime. Expired overrides clear automatically.

- **Side on** — The current setting stays in place until the next change. Home Assistant skips changes missed while it was down.
- **Side off** — Only Bedtime can start this side on schedule. Points after the Daytime deadline can update the saved target unless **Until I cancel** is active. If bedtime was 10:30 PM and the first live report arrives at 10:31 PM, the schedule leaves that side off for the night.
- **Daytime pending** — If Wake-up already ran, the side is still running at the expected target and the deadline is ahead, Daytime can still run once. An early shutoff needs fresh readings from both pads. Home Assistant skips a missed Wake-up or Daytime deadline.
- **Schedule paused** — A restart preserves the pause. Check the bed and tap **Schedule → Resume** when ready.

Home Assistant stores each side’s schedule and overrides with the integration settings. You can leave the dashboard closed. Pending MQTT commands expire on restart.

## How timing works

The schedule lives in Home Assistant. The [local protocol](protocol.md#implemented-commands) supports individual setpoints. No upload of a complete schedule to the hub has been verified. Keep Home Assistant and the broker running. The dashboard can stay closed.

The integration schedules [one timer](https://contributors.home-assistant.io/core/integrations/events/#time) for each side's next change. It never polls. Saving edits replaces the pending timer. Enabling a saved schedule during an active night applies the current target if the side is already on. If you enable a schedule a minute after Bedtime, the schedule waits for the next Bedtime to start an off side. Repeated requests to turn on an enabled schedule respect holds and manual shutoffs.

Bedtime is the only schedule point that can start an off side. Bedtime uses the held temperature for **Until I cancel**. Otherwise its target takes precedence over a temperature you [saved while that side was off](controls.md#climate-controls-and-actions). A start requires recent reports with clear fault, safety and water checks. If both sides are due together, the integration sets both targets in one command. It waits for confirmation before turning on a stopped hub. If shared power might also start an unscheduled side, the integration blocks the start. Open the bed’s device page in Home Assistant and press **Turn off both sides** before retrying.

If the connection drops during a change, the integration checks the first fresh report and retries only missing steps. For example, if the bedtime target was accepted but shared power is still off, it rechecks the schedule and safety readings before starting the hub. Turning off **Schedule** or manually switching off that side cancels a delayed start.

The [Follow occupancy switch](../README.md#follow-occupancy) gives each side its own countdown. Bedtime starts a scheduled side even if it’s empty. An active night delays only that side’s countdown until its Wake-up. If the whole bed is empty at Wake-up, Daytime turns that side off immediately. If one side wakes at 7 AM and the other at 8 AM, each can turn off at its own wake time.

Near bedtime the schedule takes priority. The integration leaves 20 seconds per command for the hub to reply. It defers shutoff if bedtime is within 20 seconds and leaves startup to the schedule if there is too little time to finish it first (up to 40 seconds for two commands).

Times use Home Assistant's configured time zone. A repeated local time runs on its first occurrence. A missing time moves forward to the first valid instant. If several points coincide, the last target wins. A point that lands on the Daytime shutoff updates the saved target and leaves the side off. Changing the configured time zone pauses active plans.

## After an update

**Existing Gradual schedules** still change the target by 1 °F or 1 °C at a time, even after you edit or copy points. To change only at the listed times, tap **Use point times**, then **Save**. Tap **Cancel** to discard the change. Only Gradual schedules show this option.

**Daytime now turns that side off.** Existing schedules keep their times and temperatures. Check the Daytime deadline on each enabled schedule. The Daytime temperature is now the next-start setting.

Existing half-degree Celsius points round up once when the integration loads. For example, 20.5 °C becomes 21 °C. Your times, holds, manual shutoffs and safety pauses stay in place. Rounding sends no command to the bed.

Older four-point schedules gain a Daytime point with the same temperature as Wake-up. Its deadline is two hours later, or one minute before the next bedtime if that comes first. If Wake-up was already one minute before bedtime, it moves one minute earlier along with any directly adjacent points. Bedtime stays fixed. Existing five-point schedules keep their settings.

Restart Home Assistant and refresh the dashboard. Your points, timing and schedule switches carry over. Existing entity IDs keep working.

**Coming from v0.8.2 or earlier?** Those versions saved the schedule switch state without recording holds, manual shutoffs or safety pauses. To prevent an unexpected start, enabled schedules stay paused for this upgrade. Open **Schedule** on each side, check the bedtime and temperature, then tap **Resume** once. On a running side during the night, Resume applies the current target immediately. Future [routine restarts](#after-a-restart) need no action.

If you set up separate routines for power or temperature changes, disable any that would conflict. The integration leaves existing Home Assistant routines untouched.

## Entity and action reference

Home Assistant exposes **Left schedule** and **Right schedule** switches. Each side also has a schedule phase sensor and a timestamp sensor for its next change. The timestamp is unknown when no change is pending. The phase sensor carries the saved `curve`, `revision`, `status`, `active` and `starts_at_bedtime` attributes.

- An extra point reports phase `custom` with the chosen `phase_name`. Use the zero-based `point_index` to distinguish repeated names.
- `next_action` is `on`, `temperature`, `off` or null. `next_at` is the next timer. For a point after the Daytime deadline, `next_action` is `temperature`. Without a hold, the status for that point is `scheduled` if the side is off or `waiting` if it’s running. `starting` means the hub is powering up.
- Both durations report `status: hold`. **Until I cancel** also sets `hold_until_cancelled` to true and the phase to `hold`. The next timer checks for Wake-up or controls power. Skipped temperature points do not run. The climate entity shows the held target.
- `daytime_pending` becomes true at Wake-up. While extra points remain, `next_at` can still be a temperature change. When `next_action` is `off`, the timestamp is the **latest** shutoff time. After confirmation, the phase becomes `daytime` unless **Until I cancel** remains in effect. The next timer is the first applicable point after the deadline, or Bedtime if there are none.
- `planned_temperature` and `next_temperature` are in °C. The latter is null for a shutoff. Points in `curve` use the unit specified there.

Target the schedule switch for the side you want to control. Use `switch.turn_on` and `switch.turn_off` to enable and disable its schedule.

- `orion_sleep_local.hold_curve` keeps the current target until the next applicable point by default. Set the optional boolean `until_cancelled` to `true` for **Until I cancel** or `false` to return to a timed hold. Both skip intermediate Gradual changes.
- `orion_sleep_local.resume_curve` ends either hold or restores a schedule after a manual shutoff or safety pause.

The **Save schedule** action (`orion_sleep_local.save_curve`) takes all five built-in points in order, with whole-degree temperatures. Give every point a distinct local time. Include a `name` key only on extra points. Use `name: ""` for an automatic name. The action sorts named points from Bedtime, so you can list them in any order. To save through **Developer tools → Actions**, replace the example switch ID with your entity. Older installations may still use an ID such as `switch.bedroom_follow_left_curve`. Omit `mode` to use `steps` for a new schedule or keep an existing schedule’s timing. An optional `expected_revision` rejects a stale edit.

```yaml
action: orion_sleep_local.save_curve
target:
  entity_id: switch.bedroom_left_schedule
data:
  unit: "°F"
  points:
    - {time: "22:45", temperature: 78}
    - {time: "23:45", temperature: 76, name: "Wind down"}
    - {time: "01:30", temperature: 74}
    - {time: "05:00", temperature: 76}
    - {time: "07:30", temperature: 80}
    - {time: "08:15", temperature: 77, name: "Snooze"}
    - {time: "09:00", temperature: 72}
```
