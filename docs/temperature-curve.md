# Overnight temperature curve

Tap **Set curve** under a side of the bed. Once saved, its small graph shows the next temperature and time. Tap it to reopen the editor. Both sides have independent plans that repeat daily.

<img src="temperature-curve.png" width="390" alt="Temperature curve editor with the active bedtime point highlighted, four editable rows and a Follow curve switch">

## Edit a night

1. Select the side. A new curve starts flat at its reported target, or 72 °F or 22 °C if unavailable.
2. Drag a dot up or down, tap **−** or **+**, or type a temperature. Tap the time in the same row to move a change. Keyboard users can focus a dot and press the arrow keys.
3. Choose **Steps** to hold each target until the next point or **Gradual** to spread changes across the interval.
4. Tap **Save curve**. Saving never sends a bed command. If the side is already following a curve, **Use … now** lets you apply a changed target immediately.
5. Turn on **Follow curve** when ready. The large temperature on the main card controls power separately. A curve can only adjust an already powered side.

The sliders button opens **Curve options**. Shift the whole night by 15 minutes at a time, warm or cool all four points by one increment, or copy the other side's points and shape. Copying preserves each side's power and Follow settings. All edits preview before saving. **Cancel** restores the saved curve.

The four points follow [Orion's bedtime, early night, late night, and wake-up stages](https://orionsleep.com/pages/features). Enter them in order within 24 hours of bedtime. They may cross midnight. The graph shows targets. The pad takes time to reach them.

| Example night | Bedtime | Early night | Late night | Wake-up |
| --- | --- | --- | --- | --- |
| Time | 10:30 PM | 1:00 AM | 4:30 AM | 7:00 AM |
| Target | 68 °F | 66 °F | 69 °F | 74 °F |

With **Steps**, the first change is to 66 °F at 1 AM. With **Gradual**, the target drops to 67 °F at 11:45 PM and to 66 °F at 1 AM. A gradual curve uses 1 °F or 0.5 °C increments in the unit saved with the profile. At wake-up, adjustments end until the next bedtime. Power stays as it was.

Try the [offline simulation](../examples/card.html) in a browser. **Next change** advances to the earliest change on either side. **No curves yet** starts fresh. Reloading or changing scenarios resets the demo. All demo controls use synthetic data.

## Change plans for tonight

| Control or event | What happens |
| --- | --- |
| **Hold** or a manual temperature change during the night | The current setting lasts until the next named phase, even during a gradual change. |
| **Skip tonight** | Skip the rest of this night, or the upcoming night if tapped during the day. |
| Turn off a side during the night | Skip the remaining changes for that side. Turning it back on does not cancel the skip. |
| **Resume** | Clear a hold, skip or pause on a running side. During an active night, the integration applies the current target immediately. |
| Turn off **Follow curve** | Keep the saved plan and the current bed settings. Cancel future changes until enabled again. |
| Home Assistant restart, connection loss, hub reboot, fault or water warning | Pause an enabled curve. After the problem clears, check the current state and tap **Resume** on a powered side. Missed commands are never replayed. |

## How timing works

The profile lives in Home Assistant. The [local protocol](protocol.md#implemented-commands) supports individual setpoints. No whole-curve upload to the hub has been verified. Keep Home Assistant and the broker running. The dashboard can stay closed.

The integration schedules [one timer](https://contributors.home-assistant.io/core/integrations/events/#time) for each side's next change. It never polls. Editing the curve replaces the pending timer. Enabling a saved curve during an active night applies the current target if the side is already on. Otherwise the integration waits. Turning on an already enabled Follow switch respects holds and skips.

Times use Home Assistant's configured time zone. A repeated local time runs on its first occurrence. A missing time moves forward to the first valid instant. If several points coincide, the last one wins. Changing the configured time zone pauses active plans.

## Upgrading from 0.4

Your saved points, curve shape and Follow switch settings carry over. As after any restart, enabled curves start paused. If you previously set up a separate routine for each adjustment, disable it before tapping **Resume**. The integration handles every future change and leaves your existing Home Assistant routines untouched. Refresh your dashboard after upgrading.

## Entity and action reference

Each side exposes a **Follow** switch, a **curve phase** sensor and a **next curve change** timestamp sensor. The timestamp is unknown when no change is pending. Phase attributes include `status`, `active`, `curve`, `revision`, `planned_temperature`, `next_at` and `next_temperature`. The two temperature attributes are in °C. Points in `curve` use the unit specified there.

All curve actions target a Follow switch. Use `switch.turn_on` and `switch.turn_off` to enable and disable following. The integration also exposes `orion_sleep_local.hold_curve`, `orion_sleep_local.resume_curve` and `orion_sleep_local.skip_tonight`.

To save through **Developer tools → Actions**, replace the example switch ID with your entity. An optional `expected_revision` rejects a stale edit.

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
```
