import { readFileSync } from "node:fs";
import { chromium, expect } from "@playwright/test";

const url = new URL(process.argv[2]);
if (url.protocol !== "http:" || url.hostname !== "127.0.0.1") {
  throw new Error("Only the simulated loopback dashboard is supported.");
}

const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    viewport: { width: 430, height: 840 },
    locale: "en-US",
    reducedMotion: "no-preference",
    serviceWorkers: "block",
  });
  page.setDefaultTimeout(15000);
  const moduleLog = [];
  page.on("pageerror", (err) => moduleLog.push(err.message.slice(0, 250)));
  page.on("console", (event) => {
    if (event.text().includes("orion-sleep-card.js"))
      moduleLog.push(event.text().slice(0, 250));
  });
  page.on("framenavigated", (frame) => {
    if (frame === page.mainFrame())
      moduleLog.push(new URL(frame.url()).pathname);
  });
  page.on("response", (response) => {
    if (response.url().includes("orion-sleep-card.js"))
      moduleLog.push([
        response.status(),
        response.headers()["content-type"],
        response.headers()["content-length"],
      ]);
  });
  page.on("requestfailed", (request) => {
    if (request.url().includes("orion-sleep-card.js"))
      moduleLog.push(request.failure()?.errorText);
  });
  await page.route(
    (request) => request.origin !== url.origin,
    (route) => route.abort(),
  );
  await page.routeWebSocket(
    (request) => request.host !== url.host,
    (socket) => socket.close(),
  );

  await page.goto(url.href);
  await page.locator("input[type=text]").first().fill("tester");
  const password = page.locator("input[type=password]").first();
  await password.fill(readFileSync(0, "utf8"));
  await password.press("Enter");

  const card = page.locator("orion-sleep-card").first();
  const control = (name) => card.getByRole("button", { name, exact: true });
  try {
    await page.waitForFunction(
      () => Boolean(customElements.get("orion-sleep-card")),
      undefined,
      { timeout: 20000 },
    );
    await expect(card.getByRole("heading", { name: "Bedroom" })).toBeVisible({
      timeout: 15000,
    });
  } catch (error) {
    const errors = await page
      .locator("hui-error-card")
      .evaluateAll((cards) =>
        cards.map((item) => item._config?.message ?? item._config?.error),
      );
    const registered = await page.evaluate(() =>
      Boolean(customElements.get("orion-sleep-card")),
    );
    console.error("Orion card startup failed", {
      registered,
      errors,
      moduleLog,
    });
    throw error;
  }

  // HA Left occupancy appears on the left. Orion Left heat stays on the right.
  await expect(card.locator(".zones h3")).toHaveText(["Left", "Right"]);
  const target = card.locator("[data-side=left] .target");
  const leftPad = card.locator("[data-pad=left]");
  const leftPillow = card.locator('svg.bed [data-pillow="left"]');
  const rightPillow = card.locator('svg.bed [data-pillow="right"]');
  const flow = leftPad.locator(".flow");
  await expect(leftPad).toHaveAttribute("data-tone", "warm");
  await expect(card.locator("[data-pad=right] .flow")).toBeHidden();
  await expect(flow).toBeVisible();
  await expect(leftPillow).toHaveAttribute("data-occupancy", "occupied", {
    timeout: 9000,
  });
  await expect(rightPillow).toHaveAttribute("data-occupancy", "unknown");
  expect((await leftPillow.boundingBox()).x).toBeLessThan(
    (await rightPillow.boundingBox()).x,
  );
  const raise = control("Raise Right temperature");
  await expect(target).toHaveText("22°C");
  await raise.click();
  await expect(target).toHaveText("23°C");
  await expect(target).toHaveAttribute("aria-busy", "false");
  await expect(raise).toBeEnabled();
  await expect(target).toHaveText("23°C");
  await expect(rightPillow).toHaveAttribute("data-occupancy", "empty");

  // Edit the locally stored plan, then re-open it via HA state, not the draft.
  const editor = card.getByRole("dialog", { name: "Schedule" });
  const scheduleSwitch = editor.getByRole("switch", { name: /^Schedule for / });
  await control("Right schedule").click();
  await expect(
    editor.getByRole("img", { name: /^Current time / }),
  ).toBeVisible();
  await expect(scheduleSwitch).toHaveAccessibleName("Schedule for Right");
  await expect(scheduleSwitch).toBeDisabled();
  await editor.getByLabel("Early night time").fill("00:45");
  await editor.getByLabel("Daytime time").fill("09:15");
  await control("Raise Daytime temperature").click();
  await control("Lower Early night temperature").click();
  await expect(
    editor.getByRole("button", { name: /^(Steps|Gradual|Use point times)$/ }),
  ).toHaveCount(0);
  await control("Add point").click();
  const name = editor.getByLabel("Point 1 name", { exact: true });
  await name.fill("Snooze");
  await name.blur();
  await editor.getByLabel("Snooze time").fill("08:00");
  await control("Add point").click();
  await name.fill("Afternoon");
  await name.blur();
  await editor.getByLabel("Afternoon time").fill("14:00");
  await editor.getByLabel("Afternoon temperature", { exact: true }).fill("25");
  await expect(editor.getByRole("slider").last()).toHaveAccessibleName(
    "Afternoon schedule point",
  );
  await control("Save").click();
  await expect(scheduleSwitch).toHaveAttribute("aria-checked", "false");
  await expect(control("Right schedule")).toHaveAttribute(
    "aria-description",
    "Schedule off",
  );
  await control("Close schedule").click();
  await expect(control("Right schedule")).toHaveText("Schedule");
  await control("Right schedule").click();
  await expect(editor.getByLabel("Snooze time")).toHaveValue("08:00");
  await expect(editor.getByLabel("Afternoon time")).toHaveValue("14:00");
  await expect(editor.getByLabel("Early night time")).toHaveValue("00:45");
  await expect(editor.getByLabel("Daytime time")).toHaveValue("09:15");
  await expect(
    editor.getByRole("spinbutton", {
      name: "Daytime temperature",
      exact: true,
    }),
  ).toHaveValue("24");
  await expect(
    editor.getByRole("spinbutton", {
      name: "Early night temperature",
      exact: true,
    }),
  ).toHaveValue("22");
  await expect(editor.locator(".line")).toHaveAttribute("d", /^M.*H.*V/);
  await control("Left").click();
  await expect(scheduleSwitch).toHaveAccessibleName("Schedule for Left");
  await control("Copy from Right").click();
  await expect(editor.getByLabel("Snooze time")).toHaveValue("08:00");
  await expect(editor.getByLabel("Daytime time")).toHaveValue("09:15");
  await control("Save").click();
  await expect(scheduleSwitch).toHaveAccessibleDescription("Off");
  await scheduleSwitch.click();
  await expect(scheduleSwitch).toHaveAttribute("aria-checked", "true");
  // While off, an upcoming target change must not be labelled as a start.
  await expect(editor.locator(".when")).toHaveText(/^25° at (2 PM|14:00)$/);
  await control("Remove Afternoon").click();
  await control("Save").click();
  await expect(editor.locator(".when")).toHaveText(/^Starts at .+ · 23°C$/);
  await control("Close schedule").click();
  // An off-side hold and its dismissal change only the next-start target.
  const idleTarget = card.locator("[data-side=right] .target");
  await expect(idleTarget).toHaveText("24°C");
  await control("Raise Left temperature").click();
  const idleResume = control("Resume Left schedule");
  const idleDuration = control("Hold Left until cancelled");
  await expect(idleDuration).toHaveText(/^Until (12:45 AM|00:45)$/);
  await idleDuration.click();
  await expect(idleDuration).toHaveAttribute("aria-pressed", "true");
  await expect(idleDuration).toHaveText("Until I cancel");
  await expect(idleTarget).toHaveText("25°C");
  await expect(idleTarget).toHaveAttribute("aria-pressed", "false");
  await control("Left schedule").locator(".mini").click();
  await expect(scheduleSwitch).toHaveAccessibleName("Schedule for Left");
  await expect(scheduleSwitch).toHaveAccessibleDescription("Until I cancel");
  await control("Close schedule").click();
  await expect(idleDuration).toHaveText("Until I cancel");
  await expect(idleTarget).toHaveAttribute("aria-pressed", "false");
  await idleResume.click();
  await expect(idleTarget).toHaveText("23°C");
  await expect(idleResume).toBeHidden();
  await control("Left schedule").click();
  await expect(idleTarget).toHaveAttribute("aria-pressed", "false");
  await scheduleSwitch.click();
  await expect(scheduleSwitch).toHaveAttribute("aria-checked", "false");

  // A manual temperature change lasts until the next point across reloads.
  await control("Right").click();
  await scheduleSwitch.click();
  await expect(scheduleSwitch).toBeChecked();
  await control("Close schedule").click();
  await expect(card.getByRole("button", { name: /^Hold / })).toHaveCount(0);
  await raise.click();
  await expect(target).toHaveText("24°C");
  await expect(target).toHaveAttribute("aria-busy", "false");
  await expect(editor).toBeHidden();
  const resume = control("Resume Right schedule");
  const until = /^Until (12:45 AM|0?0:45)$/;
  const duration = control("Hold Right until cancelled");
  await expect(duration).toHaveText(until);
  const rightCurve = control("Right schedule").locator(".mini");
  await expect(rightCurve).toBeVisible();
  await duration.click();
  await expect(duration).toHaveText("Until I cancel");
  await expect(duration).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(duration).toHaveText("Until I cancel");
  await expect(duration).toHaveAttribute("aria-pressed", "true");
  await expect(target).toHaveText("24°C");
  await duration.click();
  await expect(duration).toHaveAttribute("aria-pressed", "false");
  await expect(duration).toHaveText(until);
  await expect(target).toHaveText("24°C");
  await rightCurve.click();
  await expect(scheduleSwitch).toHaveAccessibleName("Schedule for Right");
  await expect(scheduleSwitch).toBeChecked();
  await expect(scheduleSwitch).toHaveAccessibleDescription(until);
  await expect(editor.getByLabel("Snooze time")).toHaveValue("08:00");
  await expect(editor.getByLabel("Afternoon time")).toHaveValue("14:00");
  await control("Close schedule").click();
  await expect(duration).toHaveText(until);
  await expect(target).toHaveText("24°C");
  await resume.click();
  await expect(control("Right schedule")).toBeVisible();
  await expect(resume).toBeHidden();
  await expect(target).toHaveText("23°C");
  await expect(target).toHaveAttribute("aria-busy", "false");
  await expect(editor).toBeHidden();
  await control("Right schedule").click();
  await expect(scheduleSwitch).toBeChecked();
  await scheduleSwitch.click();
  await expect(scheduleSwitch).not.toBeChecked();
  await control("Close schedule").click();
  await expect(target).toHaveText("23°C");

  await expect(target).toHaveAttribute("aria-pressed", "true");
  await target.click();
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await expect(target).toHaveText("23°C");
  await expect(flow).toBeHidden();

  // Save a cooler target while off, then reload to discard any card draft.
  await control("Lower Right temperature").click();
  await expect(target).toHaveText("22°C");
  await expect(target).toHaveAttribute("aria-busy", "false");
  await page.goto(url.href);
  await expect(target).toHaveText("22°C");
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await expect(flow).toBeHidden();
  await target.click();
  await expect(target).toHaveAttribute("aria-pressed", "true");
  await expect(target).toHaveText("22°C");
  await expect(flow).toBeVisible();

  const settingsButton = control("Bed settings");
  const settings = card.getByRole("dialog", { name: "Bed settings" });
  const quiet = settings.getByRole("switch", { name: "Quiet mode" });
  const followBed = settings.getByRole("switch", { name: "Follow occupancy" });
  const dialog = page.getByRole("dialog").first();
  await expect(settings).toBeHidden();
  await settingsButton.click();
  await expect(settings).toBeVisible();
  await expect(quiet).not.toBeChecked();
  await expect(followBed).not.toBeChecked();
  await expect(followBed).toHaveAccessibleDescription(/30 seconds/);
  await followBed.click();
  await expect(followBed).toBeChecked();
  await control("Close bed settings").click();
  await expect(settings).toBeHidden();
  const details = control("Bed details");
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await details.click();
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await expect(card.getByRole("switch", { name: "Quiet mode" })).toBeHidden();
  await expect(
    card.getByRole("switch", { name: "Follow occupancy" }),
  ).toBeHidden();
  await control("Right climate controls").click();
  await expect(dialog).toBeVisible();
  await expect(page.locator("more-info-climate")).toBeAttached();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await settingsButton.click();
  await expect(followBed).toBeChecked();
  await quiet.click();
  await expect(quiet).toBeChecked();
  await expect(control("Turn off both sides")).toHaveCount(0);
  await expect(target).toHaveAttribute("aria-pressed", "true");
  await control("Hub light, color and brightness").click();
  await expect(settings).toBeHidden();
  await expect(dialog).toBeVisible();
  await expect(page.locator("more-info-light")).toBeAttached();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  await target.click();
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await expect(flow).toBeHidden();
  await expect(leftPillow).toHaveAttribute("data-occupancy", "occupied");
  await expect(rightPillow).toHaveAttribute("data-occupancy", "empty");

  // Check the defaults on first open, then the saved settings on the second.
  const setBedOptions = async (enabled) => {
    await page.goto(
      new URL("/config/integrations/integration/orion_sleep_local", url).href,
    );
    await page.getByRole("button", { name: "Configure", exact: true }).click();
    const swap = page.getByRole("checkbox", { name: "Swap sleep sensors" });
    await expect(swap).toBeChecked({ checked: !enabled });
    await swap.press("Space");
    await expect(swap).toBeChecked({ checked: enabled });
    const delay = page.getByRole("spinbutton", { name: "Shutoff delay" });
    await expect(delay).toHaveValue(enabled ? "30" : "45");
    await delay.fill(enabled ? "45" : "30");
    await delay.press("Tab");
    await page.getByRole("button", { name: "Submit", exact: true }).click();
    await expect(delay).toBeHidden();
    await page.goto(url.href);
  };
  await setBedOptions(true);
  await expect(rightPillow).toHaveAccessibleName("Right side occupied");
  await expect(leftPillow).toHaveAccessibleName("Left side empty");
  await expect(target).toHaveText("22°C");
  // Returning from integration settings must restore the open card.
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await expect(card.locator(".bed-scene #left-vitals")).toBeHidden();
  await expect(card.locator(".bed-scene #right-vitals button")).toHaveText([
    "68",
    "15",
  ]);
  await expect(control("Right heart rate, 68 bpm")).toBeVisible();
  await expect(
    control("Right breathing rate, 15 breaths per minute"),
  ).toBeVisible();
  await settingsButton.click();
  await expect(followBed).toBeChecked();
  await expect(followBed).toHaveAccessibleDescription(/45 seconds/);
  await followBed.press("Space");
  await expect(followBed).not.toBeChecked();
  await page.keyboard.press("Escape");
  await expect(settings).toBeHidden();
  await expect(settingsButton).toBeFocused();

  const button = (name) => page.getByRole("button", { name, exact: true });
  const vitals = page
    .getByText("Show heart and breathing rates", { exact: true })
    .first();
  await button("Open dashboard menu").click();
  await page.getByText("Edit dashboard", { exact: true }).first().click();
  await button("Edit").click();
  await expect(vitals).toBeVisible();
  // Editing the card title must leave the integration's side assignment intact.
  await expect(
    page.getByText("Match pillows to Home Assistant sides", { exact: true }),
  ).toHaveCount(0);
  const preview = page.locator("orion-sleep-card").nth(1);
  await page.getByRole("textbox", { name: /^Title\b/ }).fill("Bed");
  await expect(
    preview.getByRole("heading", { name: "Bed", exact: true }),
  ).toBeVisible();
  await expect(
    preview.getByRole("img", { name: "Right side occupied" }),
  ).toBeVisible();
  // The preview starts with its own state. Leave it opposite the saved state.
  const previewDetails = preview.getByRole("button", { name: "Bed details" });
  await expect(previewDetails).toHaveAttribute("aria-expanded", "false");
  await previewDetails.click();
  await expect(previewDetails).toHaveAttribute("aria-expanded", "true");
  await previewDetails.click();
  await expect(previewDetails).toHaveAttribute("aria-expanded", "false");
  await button("Save").click();
  await expect(vitals).toBeHidden();
  await expect(rightPillow).toHaveAccessibleName("Right side occupied");
  await expect(leftPillow).toHaveAccessibleName("Left side empty");
  await expect(target).toHaveText("22°C");

  await button("Add card").click();
  await page.getByRole("tab", { name: "By card", exact: true }).click();
  await page.getByPlaceholder("Search cards").fill("Orion");
  await page
    .locator('.overlay:has(+ .card-header:text-is("Orion Sleep"))')
    .click();
  await expect(vitals).toBeVisible();
  // The new card gets an independent preference even on the same dashboard.
  await page.getByRole("textbox", { name: /^Title\b/ }).fill("Second bed card");
  await expect(
    preview.getByRole("heading", { name: "Second bed card", exact: true }),
  ).toBeVisible();
  await button("Save").click();
  await expect(vitals).toBeHidden();
  await page.goto(url.href);
  const second = page.locator("orion-sleep-card").nth(1);
  const secondDetails = second.getByRole("button", { name: "Bed details" });
  await expect(
    second.getByRole("heading", { name: "Second bed card", exact: true }),
  ).toBeVisible();
  await expect(secondDetails).toHaveAttribute("aria-expanded", "false");
  await expect(
    card.getByRole("heading", { name: "Bed", exact: true }),
  ).toBeVisible();
  await expect(rightPillow).toHaveAccessibleName("Right side occupied");
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await expect(control("Right heart rate, 68 bpm")).toBeVisible();
  await expect(target).toHaveText("22°C");

  // With HA Left occupied, the left pillow and details must follow it.
  await setBedOptions(false);
  await expect(leftPillow).toHaveAccessibleName("Left side occupied");
  await expect(rightPillow).toHaveAccessibleName("Right side empty");
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await expect(card.locator(".bed-scene #left-vitals button")).toHaveText([
    "68",
    "15",
  ]);
  await expect(card.locator(".bed-scene #right-vitals")).toBeHidden();
  await expect(control("Left heart rate, 68 bpm")).toBeVisible();
  await expect(
    control("Left breathing rate, 15 breaths per minute"),
  ).toBeVisible();
  await expect(control("Right power, target 22°C")).toBeVisible();
  await details.press("Escape");
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await expect(card.locator(".bed-scene .vitals:visible")).toHaveCount(0);
  await secondDetails.click();
  await expect(secondDetails).toHaveAttribute("aria-expanded", "true");
  await settingsButton.click();
  await expect(followBed).not.toBeChecked();
  await expect(followBed).toHaveAccessibleDescription(/30 seconds/);
  await control("Close bed settings").click();

  // The native device control and the card must follow the same switch.
  const device = new URL("/config/devices/device/" + process.argv[3], url);
  await page.goto(device.href);
  const controls = page.locator("ha-card").filter({
    has: page.getByRole("heading", { name: "Controls", exact: true }),
  });
  const toggle = controls
    .locator("hui-toggle-entity-row")
    .filter({ hasText: "Follow occupancy" })
    .locator("ha-entity-toggle");
  const native = toggle.getByRole("switch");
  await expect(native).toBeVisible();
  await expect(native).not.toBeChecked();
  await toggle.click();
  await expect(native).toBeChecked();
  await page.goto(url.href);
  await expect(secondDetails).toHaveAttribute("aria-expanded", "true");
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await settingsButton.click();
  await expect(followBed).toBeChecked();
  await followBed.click();
  await expect(followBed).not.toBeChecked();
  await control("Close bed settings").click();
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await expect(card.locator(".bed-scene .vitals:visible")).toHaveCount(0);
  await page.goto(device.href);
  await expect(native).toBeVisible();
  await expect(native).not.toBeChecked();
} finally {
  await browser.close();
}
