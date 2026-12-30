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

  // Anchor a night at the most recent bedtime, including across midnight.
  function snapshot(curve, instant = now) {
    const { points, mode, unit } = curve;
    const times = points.map(({ time }) => {
      const [hour, minute] = time.split(":").map(Number);
      return (hour * 60 + minute) * 60000;
    });
    const bedtime = times[0] + day * Math.floor((instant - times[0]) / day);
    const starts = times.map((t) => bedtime + ((t - times[0] + day) % day));
    const i = starts.findLastIndex((t) => t <= instant);
    const active = i < 3;
    const start = starts[i];
    const nextPhase = starts[i + 1] ?? bedtime + day;
    let at = nextPhase;
    let target = points[i].temperature;
    let next = (points[i + 1] ?? points[0]).temperature;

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
      phase: phases[i],
      active,
      daytime_pending: i === 3,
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

  function view(side) {
    const { curve, enabled, override } = plans[side];
    if (!enabled) return { status: curve ? "off" : "unconfigured" };
    const current = snapshot(curve);
    const { active, phase } = current;
    if (!offline() && blocked()) return { status: "paused" };
    if (override) {
      const { status, until } = override;
      return {
        status,
        active: active && status === "hold",
        phase: status === "hold" ? phase : "none",
        at: until,
        next: snapshot(curve, until).target,
      };
    }
    if (offline()) return { status: "reconnecting" };
    if (canStart(side)) {
      return {
        status: "scheduled",
        at: current.nextNight,
        next: snapshot(curve, current.nextNight).target,
      };
    }
    if (!running(side)) return { status: "starting" };
    if (current.daytime_pending && !plans[side].daytimePending)
      return { ...snapshot(curve, current.at), status: "waiting" };
    return { ...current, status: active ? "following" : "waiting" };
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
        next_at,
        planned_temperature: reading.active ? snapshot(curve).target : null,
        next_temperature: reading.next ?? null,
        active: reading.active ?? false,
        daytime_pending: reading.daytime_pending ?? false,
      });
    }
    card.hass = hass;
  }

  function apply(side, timer = false) {
    if (blocked()) return;
    const plan = plans[side];
    const current = snapshot(plan.curve);
    if (!running(side)) {
      // Only the exact bedtime event can start an idle side, never an edit,
      // a resume action, or an intermediate point in the bedtime phase.
      if (!timer || now !== current.nextNight - day || !canStart(side)) return;
      if (state("system") === "SYSTEM_OFF") setState("system", "SYSTEM_ON");
    }
    // Only reaching Wake-up arms Daytime. A bed already empty skips the wait.
    plan.daytimePending = current.daytime_pending && !empty();
    const target =
      current.daytime_pending && !plan.daytimePending
        ? current.next
        : current.target;
    const temperature =
      unit.value === "°F"
        ? Math.round(target * 1.8 + 32)
        : Math.round(target * 10) / 10;
    // Publish climate and curve entities together, including on first load.
    setState(side, "heat_cool", { temperature, control_enabled: true });
  }

  function occupancyChanged() {
    if (empty()) {
      for (const side of Object.keys(plans)) {
        if (view(side).daytime_pending) apply(side);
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
      plans[side].override = null;
      apply(side, true);
    }
    publish();
  };

  // Holds end on a named phase. A daytime skip covers the upcoming night.
  function override(plan, status) {
    const { nextPhase, nextNight, active } = snapshot(plan.curve);
    const until =
      status === "hold" ? nextPhase : nextNight + (active ? 0 : day);
    plan.override = { status, until };
  }

  function command(side, service, data) {
    const plan = plans[side];
    if (service === "save_curve") {
      const { mode, unit, points, expected_revision } = data;
      if (expected_revision != null && expected_revision !== plan.revision)
        throw new Error(
          "The curve changed. Reopen it to edit the latest version.",
        );
      if (!Array.isArray(points) || points.length !== phases.length)
        throw new Error("A curve requires five points.");
      if (!points.every((p) => Number.isInteger(p.temperature)))
        throw new Error("Use whole degrees.");
      plan.curve = { mode, unit, points: structuredClone(points) };
      plan.daytimePending &&=
        running(side) && snapshot(plan.curve).daytime_pending;
      if (plan.override?.status === "hold") override(plan, "hold");
      if (plan.override?.status === "skipped") {
        const { nextNight } = snapshot(plan.curve);
        const days = Math.max(
          0,
          Math.round((plan.override.until - nextNight) / day),
        );
        plan.override.until = nextNight + days * day;
      }
      plan.revision++;
    } else if (service === "turn_off") {
      plan.enabled = false;
      plan.override = null;
      plan.daytimePending = false;
    } else {
      if (!plan.curve) throw new Error("Save a curve first.");
      if (service === "turn_on" && plan.enabled) return;
      if (!plan.enabled && service !== "turn_on")
        throw new Error("Start the curve first.");
      const { active } = snapshot(plan.curve);
      if (service === "skip_tonight") {
        plan.daytimePending = false;
        override(plan, "skipped");
      } else if (blocked() || (!running(side) && !canStart(side)))
        throw new Error("The bed is not ready.");
      else if (service === "turn_on" || service === "resume_curve") {
        plan.enabled = true;
        plan.override = null;
        if (active && running(side)) apply(side);
      } else if (
        service === "hold_curve" &&
        running(side) &&
        active &&
        plan.override?.status !== "skipped"
      )
        override(plan, "hold");
      else throw new Error("This curve action is unavailable.");
    }
    publish();
  }

  function manual(side, service) {
    const plan = plans[side];
    plan.daytimePending = false;
    if (
      plan.enabled &&
      !blocked() &&
      plan.override?.status !== "skipped" &&
      snapshot(plan.curve).active
    ) {
      if (service === "turn_off") override(plan, "skipped");
      else if (!plan.override) override(plan, "hold");
    }
    publish();
  }

  function reset() {
    const morning = scenario.value === "daytime";
    now = morning ? Date.UTC(2026, 0, 2, 7, 30) : Date.UTC(2026, 0, 1, 23);
    const configured = scenario.value !== "new";
    for (const [side, sample] of Object.entries(samples)) {
      const points = sample.map(([time, temperature]) => ({
        time,
        temperature,
      }));
      plans[side] = {
        curve: configured ? { mode: "steps", unit: "°F", points } : null,
        revision: configured ? 1 : 0,
        enabled: configured,
        override: null,
        daytimePending: false,
      };
    }
    if (morning) {
      for (const side of Object.keys(plans)) apply(side);
    }
    publish();
  }

  return { reset, command, manual, occupancyChanged };
})();

if (location.hash === "#daytime") scenario.value = "daytime";
reset();
