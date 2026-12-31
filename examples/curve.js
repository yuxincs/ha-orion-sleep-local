// A simulated HA backend. Only the Next change button advances this UTC clock.
const demoCurves = (() => {
  const clock = document.querySelector("#demo-time");
  const advance = document.querySelector("#next-change");
  const leave = document.querySelector("#leave-bed");
  const phases = ["bedtime", "early_night", "late_night", "wake_up", "daytime"];
  const samples = {
    left: [
      ["22:30", 68],
      ["01:00", 66],
      ["04:30", 69],
      ["07:00", 74],
      ["09:00", 72],
    ],
    right: [
      ["22:45", 78],
      ["01:30", 74],
      ["05:00", 76],
      ["07:30", 80],
      ["09:00", 72],
    ],
  };
  const plans = {};
  const day = 86400000;
  const state = (key) => hass.states[ids[key]]?.state;
  const occupancy = () =>
    Object.keys(plans).map((side) => state(side + "_occupancy"));
  const empty = () => occupancy().every((value) => value === "off");
  const iso = (ms) => new Date(ms).toISOString();
  let now;

  function clockTime({ time }) {
    const [hour, minute] = time.split(":").map(Number);
    return (hour * 60 + minute) * 60000;
  }

  // Anchor a night at the most recent bedtime, including across midnight.
  function snapshot(curve, instant = now) {
    const { points, mode, unit } = curve;
    const times = points.map(clockTime);
    const bedtime = times[0] + day * Math.floor((instant - times[0]) / day);
    const starts = times.map((t) => bedtime + ((t - times[0] + day) % day));
    let fixed = 0;
    const kinds = points.map((p) => ("name" in p ? "custom" : phases[fixed++]));
    const wakeIndex = kinds.indexOf("wake_up");
    // Daytime is conditional. Points past its deadline are always steps.
    const daytimeIndex = kinds.indexOf("daytime");
    const i = starts.findLastIndex(
      (t, index) => t <= instant && index !== daytimeIndex,
    );
    const active = i + 1 < daytimeIndex;
    const start = starts[i];
    const idleIndex = starts.findIndex(
      (t, index) => index > daytimeIndex && t > instant,
    );
    const nextIdle = starts[idleIndex] ?? bedtime + day;
    const nextPhase = active ? starts[i + 1] : nextIdle;
    let at = nextPhase;
    let target = points[i].temperature;
    let next = points[active ? i + 1 : Math.max(idleIndex, 0)].temperature;

    const count = Math.abs(next - target);
    if (active && mode === "gradual" && count) {
      const delta = Math.sign(next - target);
      const done = Math.floor(((instant - start) * count) / (at - start));
      target += done * delta;
      at =
        start + 1000 * Math.ceil(((at - start) * (done + 1)) / (count * 1000));
      const due = Math.floor(((at - start) * count) / (nextPhase - start));
      next = target + (due - done) * delta;
    }
    const celsius = (v) =>
      unit === "°C" ? v : Math.round(((v - 32) * 100) / 1.8) / 100;
    return {
      phase: kinds[i],
      point_index: i,
      phase_name: points[i].name ?? null,
      active,
      wakeIndex,
      wakeAt: starts[wakeIndex],
      afterWake: i >= wakeIndex,
      daytimeIndex,
      afterDaytime: i > daytimeIndex,
      nextIdle,
      deadline: starts[daytimeIndex],
      saved: celsius(points[daytimeIndex].temperature),
      nextPhase,
      nextNight: bedtime + day,
      target: celsius(target),
      at,
      next: celsius(next),
    };
  }

  const running = (side) =>
    state("system") === "SYSTEM_ON" && state(side) === "heat_cool";
  const canStart = (side) =>
    state(side) === "off" &&
    ["SYSTEM_ON", "SYSTEM_OFF"].includes(state("system"));
  const offline = () => state("system") === "unavailable";
  const blocked = () =>
    ["safety_problem", "fault", "check_water"].some(
      (key) => state(key) !== "off",
    );

  // When the bed empties early, Daytime takes effect immediately and
  // replaces the remaining morning points, even on an off side.
  function period(plan) {
    const current = snapshot(plan.curve);
    if (!current.afterWake || current.afterDaytime) return current;
    if (plan.daytime === "armed") {
      current.nextPhase = Math.min(current.nextPhase, current.deadline);
    } else {
      current.nextPhase = current.nextIdle;
      if (plan.daytime === "done" || now >= current.deadline) {
        current.phase = "daytime";
        current.phase_name = null;
        current.point_index = current.daytimeIndex;
        current.target = current.saved;
        current.active = false;
      }
    }
    return current;
  }

  function view(side) {
    const { curve, enabled, override, daytime, untilCancelled } = plans[side];
    if (!enabled) return { status: curve ? "off" : "unconfigured" };
    if (!offline() && blocked()) return { status: "paused" };
    const current = period(plans[side]);
    if (untilCancelled) {
      const stop = daytime === "armed";
      const wake =
        !current.afterWake && running(side) && override?.status !== "skipped";
      const start =
        override?.status === "skipped" ? override.until : current.nextNight;
      const temperature = hass.states[ids[side]].attributes.temperature;
      return {
        ...current,
        status: "hold",
        phase: "hold",
        phase_name: null,
        point_index: null,
        target: null,
        active: wake || (stop && current.active),
        daytime_pending: stop,
        at: stop ? current.deadline : wake ? current.wakeAt : start,
        next:
          stop || wake
            ? null
            : unit.value === "°C"
              ? temperature
              : (temperature - 32) / 1.8,
        next_action: stop ? "off" : wake ? null : "on",
      };
    }
    if (override) {
      const { status, until } = override;
      const hold = status === "hold";
      const stop = daytime === "armed" && until === current.deadline;
      return {
        ...(hold ? current : {}),
        status,
        active: hold && running(side) && current.active,
        daytime_pending: hold && daytime === "armed",
        at: until,
        next: stop ? null : snapshot(curve, until).target,
        next_action: stop
          ? "off"
          : until >= current.nextNight
            ? "on"
            : "temperature",
      };
    }
    if (offline()) return { status: "reconnecting" };
    const idle = canStart(side);
    if (!idle && !running(side)) return { status: "starting" };
    if (idle || (current.afterWake && daytime !== "armed")) {
      const { afterDaytime, nextIdle, nextNight } = current;
      const done = daytime === "done";
      return {
        status: idle ? "scheduled" : "waiting",
        phase: afterDaytime
          ? "custom"
          : done
            ? "daytime"
            : idle
              ? "none"
              : "wake_up",
        phase_name: afterDaytime ? current.phase_name : null,
        point_index: afterDaytime
          ? current.point_index
          : done
            ? current.daytimeIndex
            : idle
              ? null
              : current.wakeIndex,
        at: nextIdle,
        next: snapshot(curve, nextIdle).target,
        next_action: nextIdle === nextNight ? "on" : "temperature",
      };
    }
    if (current.active)
      return {
        ...current,
        status: "following",
        daytime_pending: daytime === "armed",
        next_action: "temperature",
      };
    return {
      ...current,
      status: "waiting",
      daytime_pending: true,
      at: current.deadline,
      next: null,
      next_action: "off",
    };
  }

  function publish() {
    hass = { ...hass, states: { ...hass.states } };
    card.dataset.demoNow = clock.dateTime = iso(now);
    clock.textContent = new Date(now).toLocaleTimeString("en-US", {
      timeZone: "UTC",
      hour: "numeric",
      minute: "2-digit",
    });
    advance.disabled = true;
    leave.hidden = true;
    const occupants = occupancy();
    for (const [side, plan] of Object.entries(plans)) {
      const { curve, revision, enabled } = plan;
      const reading = view(side);
      const next_at = reading.at ? iso(reading.at) : null;
      if (next_at && !offline()) advance.disabled = false;
      if (
        reading.daytime_pending &&
        occupants.includes("on") &&
        occupants.every((value) => value === "on" || value === "off")
      )
        leave.hidden = false;
      add("switch", side + "_follow_curve", enabled ? "on" : "off");
      add("sensor", side + "_curve_next", next_at ?? "unknown", {
        device_class: "timestamp",
      });
      add("sensor", side + "_curve_phase", reading.phase ?? "none", {
        curve,
        revision,
        starts_at_bedtime: true,
        status: reading.status,
        hold_until_cancelled: plan.untilCancelled,
        point_index: reading.point_index ?? null,
        phase_name: reading.phase_name ?? null,
        next_action: reading.next_action ?? null,
        next_at,
        planned_temperature:
          reading.active || reading.status === "hold" ? reading.target : null,
        next_temperature: reading.next ?? null,
        active: reading.active ?? false,
        daytime_pending: reading.daytime_pending ?? false,
      });
    }
    card.hass = hass;
  }

  const display = (target) =>
    unit.value === "°F"
      ? Math.round(target * 1.8 + 32)
      : Math.round(target * 10) / 10;

  // A lasting hold keeps the climate target through scheduled power changes.
  const scheduledTarget = (side, target) =>
    plans[side].untilCancelled
      ? hass.states[ids[side]].attributes.temperature
      : display(target);

  function finishDaytime(side) {
    const plan = plans[side];
    plan.daytime = "done";
    plan.override = null;
    setState(side, "off", {
      temperature: scheduledTarget(side, snapshot(plan.curve).saved),
      control_enabled: false,
      target_status: "saved",
    });
  }

  function apply(side, timer = false, held = false) {
    if (blocked()) return;
    const plan = plans[side];
    const current = period(plan);
    if (!running(side)) {
      if ((!timer && !held) || !canStart(side)) return;
      if (
        current.afterDaytime ||
        (held && (!timer || now !== current.nextNight - day))
      ) {
        setState(side, "off", {
          temperature: display(current.target),
          target_status: "saved",
        });
        return;
      }
      // A saved next-start temperature never takes priority over Bedtime.
      if (now !== current.nextNight - day) return;
      if (state("system") === "SYSTEM_OFF") setState("system", "SYSTEM_ON");
    }
    // Only reaching Wake-up arms Daytime. An empty bed skips the wait.
    if (!current.afterWake) plan.daytime = null;
    else if (timer && current.phase === "wake_up") plan.daytime = "armed";
    if (plan.daytime === "armed" && (empty() || now >= current.deadline))
      return finishDaytime(side);
    setState(side, "heat_cool", {
      temperature: scheduledTarget(side, current.target),
      control_enabled: true,
      target_status: "reported",
    });
  }

  function occupancyChanged() {
    if (empty()) {
      for (const side of Object.keys(plans)) {
        if (view(side).daytime_pending) finishDaytime(side);
      }
    }
    publish();
  }

  leave.onclick = () => {
    scenario.value = "empty";
    for (const side of Object.keys(plans)) {
      if (state(side + "_occupancy") !== "on") continue;
      update(side + "_heart", "unknown");
      update(side + "_breathing", "unknown");
      update(side + "_occupancy", "off");
    }
  };

  advance.onclick = () => {
    const events = Object.keys(plans)
      .map((side) => [side, view(side).at])
      .filter(([, at]) => at);
    if (!events.length) return;
    now = Math.min(...events.map(([, at]) => at));
    for (const [side, at] of events) {
      if (at !== now) continue;
      const held = plans[side].override?.status === "hold";
      plans[side].override = null;
      apply(side, true, held);
    }
    publish();
  };

  // A timed hold ends at the next point. Powering off lasts until bedtime.
  function override(plan, status) {
    const { nextPhase, nextNight } = period(plan);
    plan.override = {
      status,
      until: status === "hold" ? nextPhase : nextNight,
    };
  }

  function command(side, service, data) {
    const plan = plans[side];
    if (service === "save_curve") {
      const {
        mode = plan.curve?.mode ?? "steps",
        unit,
        points,
        expected_revision,
      } = data;
      if (expected_revision != null && expected_revision !== plan.revision)
        throw new Error(
          "The schedule changed. Reopen it to edit the latest version.",
        );
      const fixed = points.filter((p) => !("name" in p));
      if (points.length > 24 || fixed.length !== phases.length)
        throw new Error("Keep all five fixed points from Bedtime to Daytime.");
      const offset = (p) => (clockTime(p) - clockTime(fixed[0]) + day) % day;
      if (fixed.some((p, i) => i > 0 && offset(p) <= offset(fixed[i - 1])))
        throw new Error("Keep the five fixed points in order.");
      if (new Set(points.map(clockTime)).size !== points.length)
        throw new Error("Choose a different time for each point.");
      if (!points.every((p) => Number.isInteger(p.temperature)))
        throw new Error("Use whole degrees.");
      plan.curve = {
        mode,
        unit,
        points: structuredClone(points).sort((a, b) => offset(a) - offset(b)),
      };
      const current = snapshot(plan.curve);
      if (
        !current.afterWake ||
        (plan.daytime === "armed" && now >= current.deadline)
      )
        plan.daytime = null;
      if (plan.override?.status === "hold") override(plan, "hold");
      if (plan.override?.status === "skipped") {
        // Moving Bedtime later tonight must not undo a manual shutoff.
        const { nextNight } = current;
        const days = Math.max(
          0,
          Math.round((plan.override.until - nextNight) / day),
        );
        plan.override.until = nextNight + days * day;
      }
      plan.revision++;
    } else if (service === "turn_off") {
      plan.enabled = false;
      plan.untilCancelled = false;
      plan.override = null;
      plan.daytime = null;
    } else {
      if (!plan.curve) throw new Error("Save a schedule first.");
      if (service === "turn_on" && plan.enabled) return;
      if (!plan.enabled && service !== "turn_on")
        throw new Error("Turn on the schedule first.");
      const current = snapshot(plan.curve);
      const active =
        current.active && (!current.afterWake || plan.daytime === "armed");
      if (blocked() || (!running(side) && !canStart(side)))
        throw new Error("The bed is not ready.");
      else if (service === "turn_on" || service === "resume_curve") {
        const held = plan.untilCancelled || plan.override?.status === "hold";
        plan.enabled = true;
        plan.untilCancelled = false;
        plan.override = null;
        if (held || (active && running(side))) apply(side, false, held);
      } else if (
        service === "hold_curve" &&
        (plan.untilCancelled || plan.override?.status !== "skipped")
      ) {
        plan.untilCancelled = data.until_cancelled === true;
        if (plan.override?.status === "skipped") {
          if (!plan.untilCancelled) plan.override.status = "hold";
        } else if (plan.untilCancelled) plan.override = null;
        else override(plan, "hold");
      } else throw new Error("This schedule action is unavailable.");
    }
    publish();
  }

  function manual(side, service) {
    const plan = plans[side];
    if (plan.enabled && !blocked() && plan.override?.status !== "skipped") {
      if (service === "turn_off") {
        if (plan.daytime === "armed") {
          plan.override = null;
          plan.daytime = null;
        } else if (!snapshot(plan.curve).afterWake) override(plan, "skipped");
      } else if (service === "set_temperature" && !plan.untilCancelled)
        override(plan, "hold");
    }
    publish();
  }

  function reset() {
    const morning = ["daytime", "afternoon"].includes(scenario.value);
    const holds = scenario.value === "holds";
    now = holds
      ? Date.UTC(2026, 0, 2, 13)
      : morning
        ? Date.UTC(2026, 0, 2, 7, 30)
        : Date.UTC(2026, 0, 1, 23);
    const configured = scenario.value !== "new";
    for (const [side, sample] of Object.entries(samples)) {
      const points = sample.map(([time, temperature]) => ({
        time,
        temperature,
      }));
      if (scenario.value === "custom" && side === "right") {
        points.splice(1, 0, {
          name: "Wind down",
          time: "23:45",
          temperature: 76,
        });
        points.splice(-1, 0, {
          name: "Snooze",
          time: "08:15",
          temperature: 77,
        });
      }
      if ((holds || scenario.value === "afternoon") && side === "right")
        points.push({ name: "Afternoon", time: "15:00", temperature: 70 });
      plans[side] = {
        curve: configured ? { mode: "steps", unit: "°F", points } : null,
        revision: configured ? 1 : 0,
        enabled: configured,
        untilCancelled: holds && side === "left",
        override: null,
        daytime: holds ? "done" : null,
      };
    }
    if (holds) override(plans.right, "hold");
    if (morning) {
      for (const side of Object.keys(plans)) apply(side, true);
    }
    publish();
  }

  return { reset, command, manual, occupancyChanged };
})();

if (["#daytime", "#custom", "#afternoon", "#holds"].includes(location.hash))
  scenario.value = location.hash.slice(1);
reset();
