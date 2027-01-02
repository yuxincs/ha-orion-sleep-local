import { test, expect } from "@playwright/test";
import { fileURLToPath } from "node:url";

const demo = new URL("../examples/card.html", import.meta.url);
const source = fileURLToPath(
  new URL(
    "../custom_components/orion_sleep_local/frontend/orion-sleep-card.js",
    import.meta.url,
  ),
);
const action = (page, name) => page.getByRole("button", { name, exact: true });
const holdDuration = (page, name) =>
  action(page, "Hold " + name + " until cancelled");
const zone = (page, side = "left") => page.locator(`[data-side="${side}"]`);
const bedVitals = (page, side) => page.locator(`.bed-scene #${side}-vitals`);
const published = (page) => page.evaluate(() => calls);
const bedSettings = (page) =>
  page.getByRole("dialog", { name: "Bed settings", exact: true });
const quietMode = (page) =>
  bedSettings(page).getByRole("switch", { name: "Quiet mode" });

test.beforeEach(async ({ page }) => {
  await page.route(/^https?:/, (route) => route.abort());
  await page.goto(demo.href);
  await expect(page.getByRole("heading", { name: "Bedroom" })).toBeVisible();
});

test("waits for Home Assistant when the card script loads first", async ({
  page,
}) => {
  // A fresh document starts without the preview's registered elements.
  await page.goto("about:blank");
  await page.setContent("<home-assistant></home-assistant>");
  await page.addScriptTag({ path: source });
  const registered = () =>
    page.evaluate(() => Boolean(customElements.get("orion-sleep-card")));
  expect(await registered()).toBe(false);
  await page.evaluate(() => {
    customElements.define("home-assistant", class extends HTMLElement {});
  });
  expect(await registered()).toBe(true);
  expect(await page.evaluate(() => window.customCards.length)).toBe(1);
});

test("registers once, offers a native visual form and selects this integration only", async ({
  page,
}) => {
  await page.addScriptTag({ path: source });
  const result = await page.evaluate(() => {
    const Card = customElements.get("orion-sleep-card");
    const form = Card.getConfigForm();
    const suggestion = window.customCards[0].getEntitySuggestion;
    return {
      count: window.customCards.length,
      label: window.customCards[0].name,
      stub: Card.getStubConfig(hass),
      selector: form.schema[0].selector,
      toggle: form.computeLabel({ name: "show_vitals" }),
      toggles: form.schema
        .filter((field) => field.selector?.boolean)
        .map((field) => [field.name, field.default]),
      names: form.schema
        .find((field) => field.type === "grid")
        .schema.map((field) => [field.name, form.computeLabel(field)]),
      suggested: suggestion(hass, ids.left),
      ignored: suggestion(hass, ids.humidity),
      size: card.getGridOptions(),
    };
  });
  expect(result).toMatchObject({
    count: 1,
    label: "Orion Sleep",
    stub: { device_id: "demo", card_id: expect.any(String) },
    selector: { device: { filter: { integration: "orion_sleep_local" } } },
    toggle: "Show heart and breathing rates",
    toggles: [["show_vitals", true]],
    names: [
      ["right_name", "Left side"],
      ["left_name", "Right side"],
    ],
    suggested: {
      config: {
        type: "custom:orion-sleep-card",
        device_id: "demo",
        card_id: expect.any(String),
      },
    },
    ignored: null,
    size: { columns: 12, rows: "auto" },
  });
  expect(result.stub.card_id).not.toBe(result.suggested.config.card_id);
  await expect(zone(page)).toHaveAttribute("data-tone", "cool");
  await expect(zone(page, "right")).toHaveAttribute("data-tone", "warm");
  await action(page, "Bed details").click();
  await expect(action(page, "Alex heart rate, 64 bpm")).toBeVisible();
  await expect(
    action(page, "Sam breathing rate, 14 breaths per minute"),
  ).toBeVisible();
  await expect(action(page, "Room humidity, 46%")).toBeVisible();
  await page.evaluate(() => {
    card.preview = true;
    card.setConfig({
      type: "custom:orion-sleep-card",
      show_vitals: false,
      title: "<i>Bed</i>",
    });
  });
  await expect(page.locator("orion-sleep-card header h2")).toHaveText(
    "<i>Bed</i>",
  );
  await expect(page.locator(".vitals:visible")).toHaveCount(0);
  await expect(zone(page).locator("h3")).toHaveText("Right");
  await action(page, "Right power, target 68°F").click();
  await page.evaluate(() =>
    update("left_curve_phase", "bedtime", { status: "hold" }),
  );
  await page.locator("[data-plan=left]").evaluate((button) => button.click());
  await page
    .locator("[data-duration=left]")
    .evaluate((button) => button.click());
  await page.locator("[data-resume=left]").evaluate((button) => button.click());
  await expect(editor(page)).toBeHidden();
  expect(await published(page)).toEqual([]);
});

test("keeps live readings separate from the bed settings popup", async ({
  page,
}) => {
  const details = action(page, "Bed details");
  const extras = page.locator(
    "orion-sleep-card :is(.vitals,.occupancy,#humidity,.measured button):visible",
  );
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await expect(extras).toHaveCount(0);
  await expect(page.locator("orion-sleep-card button:visible")).toHaveCount(10);
  await expect(page.locator('[data-action="schedules"]')).toHaveCount(0);
  await expect(action(page, "Schedules")).toHaveCount(0);
  for (const name of ["Sam", "Alex"]) {
    const plan = action(page, name + " schedule");
    await expect(plan).toHaveAttribute("aria-haspopup", "dialog");
    await expect(plan).toHaveAttribute("aria-controls", "schedule-editor");
  }
  await expect(page.locator("[data-hold]")).toHaveCount(0);
  await expect(page.locator("[data-duration]:visible")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /^Hold .* temperature$/ }),
  ).toHaveCount(0);
  await details.press("Enter");
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await expect(extras).toHaveCount(7);
  await page.evaluate(() => update("humidity", "51"));
  await expect(action(page, "Room humidity, 51%")).toBeVisible();
  await expect(quietMode(page)).toBeHidden();
  const gear = action(page, "Bed settings");
  await expect(gear).toHaveAttribute("aria-haspopup", "dialog");
  await gear.press("Enter");
  const settings = bedSettings(page);
  await expect(settings).toBeVisible();
  await expect(settings.locator("button:visible")).toHaveCount(4);
  await expect(action(page, "Close bed settings")).toBeVisible();
  await expect(
    settings.getByRole("switch", { name: "Follow occupancy" }),
  ).toBeChecked();
  await expect(quietMode(page)).toBeChecked();
  await expect(action(page, "Hub light, color and brightness")).toBeVisible();
  await expect(action(page, "Schedules")).toHaveCount(0);
  await expect(action(page, "Turn off both sides")).toHaveCount(0);
  await quietMode(page).focus();
  await page.keyboard.press("Escape");
  await expect(bedSettings(page)).toBeHidden();
  await expect(gear).toBeFocused();
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Escape");
  await expect(details).toBeFocused();
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await expect(extras).toHaveCount(0);
  await page.locator("#scenario").selectOption("fault");
  await expect(page.getByRole("status")).toHaveText("Safety fault");
  await gear.click();
  await expect(bedSettings(page).getByRole("status")).toHaveText(
    "Safety fault",
  );
  await expect(action(page, "Turn off both sides")).toHaveCount(0);
  await page.mouse.click(4, 4);
  await expect(bedSettings(page)).toBeHidden();
  await expect(gear).toBeFocused();
  await expect(extras).toHaveCount(0);
  expect(await published(page)).toEqual([]);
});

test("restores Bed details after reloading the standalone demo", async ({
  page,
}) => {
  const details = action(page, "Bed details");
  await details.click();
  await page.reload();
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await expect(bedVitals(page, "left")).toBeVisible();
  await details.click();
  await page.reload();
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await expect(bedVitals(page, "left")).toBeHidden();
  expect(await published(page)).toEqual([]);
});

test("keeps Bed details separate for each account and card without saving previews or telemetry", async ({
  page,
}) => {
  const details = action(page, "Bed details");
  await page.evaluate(() => {
    const store = new Map();
    window.preferences = [];
    window.signIn = (id) => {
      card.hass = hass = {
        ...hass,
        user: { id },
        async callWS(msg) {
          preferences.push(msg);
          const key = id + "/" + msg.key;
          if (msg.type === "frontend/get_user_data")
            return { value: store.get(key) ?? null };
          store.set(key, msg.value);
        },
      };
    };
    card.setConfig({ card_id: "one" });
    signIn("sam");
  });
  await details.click();
  await page.evaluate(() => {
    update("left_heart", "93");
    card.hass = hass = { ...hass, entities: { ...hass.entities } };
    card.setConfig({ card_id: "one", title: "Guest room" });
    card.preview = true;
  });
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await details.click();
  await expect(details).toHaveAttribute("aria-expanded", "false");
  const key = "orion_sleep_local.bed_details.demo.card.one";
  expect(await page.evaluate(() => preferences)).toEqual([
    { type: "frontend/get_user_data", key },
    { type: "frontend/set_user_data", key, value: true },
  ]);
  await page.evaluate(() => {
    card.preview = false;
    card.setConfig({ card_id: "two" });
  });
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await page.evaluate(() => card.setConfig({ card_id: "one" }));
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await page.evaluate(() => signIn("alex"));
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await page.evaluate(() => signIn("sam"));
  await expect(details).toHaveAttribute("aria-expanded", "true");
  expect(await published(page)).toEqual([]);
});

test("a delayed restore never overrides a tap and rapid changes save in order", async ({
  page,
}) => {
  await page.evaluate(() => {
    window.writes = [];
    card.hass = hass = {
      ...hass,
      user: { id: "sam" },
      callWS({ type, value }) {
        if (type === "frontend/get_user_data")
          return new Promise((resolve) => (window.finishLoad = resolve));
        writes.push(value);
        if (writes.length === 1)
          return new Promise((resolve) => (window.finishSave = resolve));
      },
    };
  });
  const details = action(page, "Bed details");
  await details.click();
  await page.evaluate(() => finishLoad({ value: false }));
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await details.press("Escape");
  await expect(details).toHaveAttribute("aria-expanded", "false");
  expect(await page.evaluate(() => writes)).toEqual([true]);
  await page.evaluate(() => finishSave());
  expect(await page.evaluate(() => writes)).toEqual([true, false]);
  expect(await published(page)).toEqual([]);
});

test("keeps details usable while disconnected and saves the latest choice on reconnect", async ({
  page,
}) => {
  const details = action(page, "Bed details");
  await page.evaluate(() => {
    window.writes = [];
    card.hass = hass = {
      ...hass,
      connected: false,
      async callWS({ value }) {
        writes.push(value);
      },
    };
  });
  await details.click();
  await expect(details).toHaveAttribute("aria-expanded", "true");
  expect(await page.evaluate(() => writes)).toEqual([]);
  await page.evaluate(() => {
    card.hass = hass = { ...hass, connected: true };
  });
  expect(await page.evaluate(() => writes)).toEqual([true]);
  await expect(details).toHaveAttribute("aria-expanded", "true");
  expect(await published(page)).toEqual([]);
});

test("keeps the title, humidity and settings usable on narrow cards", async ({
  page,
}) => {
  const details = action(page, "Bed details");
  const header = page.locator("orion-sleep-card header");
  const title = header.locator("h2");
  const settings = action(page, "Bed settings");
  for (const width of [265, 295, 320, 350, 390]) {
    await page.setViewportSize({ width, height: 760 });
    for (const expanded of [false, true]) {
      if (expanded) await details.click();
      await expect(title).toBeVisible();
      expect(
        await title.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
      ).toBe(true);
      await expect(settings).toBeInViewport({ ratio: 1 });
      const buttons = await header
        .locator("button:visible")
        .evaluateAll((buttons) =>
          buttons.map((el) => {
            const { x, right, width, height } = el.getBoundingClientRect();
            return { x, right, width, height };
          }),
        );
      expect(buttons).toHaveLength(expanded ? 3 : 2);
      for (const [i, box] of buttons.entries()) {
        expect(box.width).toBeGreaterThanOrEqual(44);
        expect(box.height).toBeGreaterThanOrEqual(44);
        if (i) expect(box.x).toBeGreaterThanOrEqual(buttons[i - 1].right - 0.5);
      }
    }
    await details.click();
  }
  expect(await published(page)).toEqual([]);
});

test("bed settings fit narrow and short screens without moving the card", async ({
  page,
}) => {
  const gear = action(page, "Bed settings");
  const modal = bedSettings(page);
  const cardHeight = () =>
    page
      .locator("orion-sleep-card")
      .evaluate((el) => el.getBoundingClientRect().height);
  for (const [width, height] of [
    [300, 620],
    [390, 700],
    [620, 280],
  ]) {
    await page.setViewportSize({ width, height });
    const before = await cardHeight();
    await gear.click();
    await expect(modal).toBeVisible();
    const fits = await modal.evaluate((el) => {
      const rect = el.getBoundingClientRect();
      return (
        rect.left >= 0 &&
        rect.right <= innerWidth &&
        rect.top >= 0 &&
        rect.bottom <= innerHeight &&
        el.scrollWidth <= el.clientWidth + 1 &&
        [...el.querySelectorAll("button")].every(
          (item) => !item.offsetHeight || item.offsetHeight >= 40,
        )
      );
    });
    expect(fits, `${width}×${height}`).toBe(true);
    const light = action(page, "Hub light, color and brightness");
    await light.scrollIntoViewIfNeeded();
    await expect(light).toBeInViewport();
    await action(page, "Close bed settings").click();
    await expect(modal).toBeHidden();
    await expect(gear).toBeFocused();
    expect(await cardHeight()).toEqual(before);
  }
  expect(await published(page)).toEqual([]);
});

test("a failed settings action stays visible and leaves the reported state intact", async ({
  page,
}) => {
  await page.evaluate(() => {
    card.hass = {
      ...hass,
      callService: (domain, service, data) =>
        new Promise((resolve, reject) => {
          calls.push({ domain, service, data });
          window.failSettings = () =>
            reject({ message: "Could not change <quiet>" });
        }),
    };
  });
  await action(page, "Bed settings").click();
  const quiet = quietMode(page);
  await quiet.click();
  await expect(quiet).toBeDisabled();
  await expect(quiet).toHaveAttribute("aria-busy", "true");
  await page.evaluate(() => window.failSettings());
  const alert = bedSettings(page).getByRole("alert");
  await expect(alert).toHaveText("Could not change <quiet>");
  await expect(quiet).toBeEnabled();
  await expect(quiet).toBeChecked();
  await action(page, "Dismiss").click();
  await expect(alert).toBeHidden();
  await page.evaluate(() => card.setConfig({ device_id: "different-bed" }));
  await expect(bedSettings(page)).toBeHidden();
  expect(await published(page)).toHaveLength(1);
});

const pad = (page, side = "left") => page.locator('[data-pad="' + side + '"]');
const pillow = (page, side) =>
  page.locator('svg.bed [data-pillow="' + side + '"]');

async function expectPillow(page, side, state) {
  const graphic = pillow(page, side);
  const label = side === "left" ? "Left" : "Right";
  const description = state === "unknown" ? "occupancy unavailable" : state;
  await expect(graphic).toHaveAccessibleName(label + " side " + description);
  await expect(graphic).toHaveAttribute("data-occupancy", state);
  await expect(graphic.locator(".person")).toBeVisible({
    visible: state === "occupied",
  });
  await expect(graphic.locator(".no-reading")).toBeVisible({
    visible: state === "unknown",
  });
}

test("shows independent occupancy directly on the pillows without opening details", async ({
  page,
}) => {
  await expect(
    page.getByRole("group", { name: "Bed occupancy" }),
  ).toBeVisible();
  for (const [scenario, left, right] of [
    ["occupied", "occupied", "occupied"],
    [{ label: "Left in bed" }, "occupied", "empty"],
    [{ label: "Right in bed" }, "empty", "occupied"],
    ["empty", "empty", "empty"],
    ["single", "occupied", "occupied"],
    ["sensor", "occupied", "unknown"],
    ["offline", "unknown", "unknown"],
  ]) {
    await page.locator("#scenario").selectOption(scenario);
    await expectPillow(page, "left", left);
    await expectPillow(page, "right", right);
  }
  await expect(action(page, "Bed details")).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  expect(await published(page)).toEqual([]);
});

test("places tappable rates under each pillow only while details are open", async ({
  page,
}) => {
  const details = action(page, "Bed details");
  const rates = page.locator(".bed-scene .vitals button:visible");
  await expect(rates).toHaveCount(0);
  await details.click();
  await page.evaluate(() => update("left_heart", "123"));
  await expect(rates).toHaveText(["123", "14", "64", "16"]);
  await expect(page.locator(".zones .vitals")).toHaveCount(0);
  // WebKit's Playwright bounds include the full SVG blur filter region.
  // Measure the artwork itself to check the gap below each pillow.
  const bounds = (locator) =>
    locator.evaluate((el) => el.getBoundingClientRect().toJSON());
  for (const width of [241, 265, 320, 360, 390, 620]) {
    await page.setViewportSize({ width: width + 24, height: 840 });
    await page
      .locator("main")
      .evaluate((el, w) => (el.style.width = w + "px"), width);
    const bed = await bounds(page.locator("svg.bed"));
    const seam = bed.x + (bed.width * 207) / 400;
    const foot = bed.y + (bed.height * 129) / 184;
    for (const side of ["left", "right"]) {
      const cushion = await bounds(pillow(page, side));
      const values = bedVitals(page, side);
      const box = await bounds(values);
      expect(box.top).toBeGreaterThan(cushion.bottom);
      expect(box.bottom).toBeLessThan(foot);
      expect(box.x).toBeLessThan(cushion.x + cushion.width / 2);
      expect(box.right).toBeGreaterThan(cushion.x + cushion.width / 2);
      if (side === "left") expect(box.right).toBeLessThan(seam);
      else expect(box.x).toBeGreaterThan(seam);
      for (const button of await values.locator("button").all()) {
        const target = await bounds(button);
        expect(target.width).toBeGreaterThanOrEqual(44);
        expect(target.height).toBeGreaterThanOrEqual(44);
      }
    }
  }
  await page.evaluate(() => update("left_breathing", "unknown"));
  await expect(rates).toHaveText(["123", "—", "64", "16"]);
  await expect(action(page, "Sam breathing rate, unavailable")).toBeDisabled();
  await action(page, "Sam heart rate, 123 bpm").focus();
  await page.keyboard.press("Escape");
  await expect(details).toBeFocused();
  await expect(rates).toHaveCount(0);
  expect(await published(page)).toEqual([]);
});

test("always matches HA sleep entities to screen sides without moving climate controls or curves", async ({
  page,
}) => {
  await page.evaluate(() => {
    update("right_occupancy", "off");
    card.setConfig({ device_id: "demo" });
  });
  const pillows = page.locator("svg.bed [data-pillow]");
  const columns = page.locator(".zones section");
  await expect(pillows.first()).toHaveAccessibleName("Left side occupied");
  await expect(pillows.last()).toHaveAccessibleName("Right side empty");
  await action(page, "Bed details").click();
  await expect(columns.first().locator(".occupancy")).toHaveText("In bed");
  await expect(columns.last().locator(".occupancy")).toHaveText("Empty");
  for (const [button, id] of [
    ["Left heart rate, 58 bpm", "sensor.demo_left_heart"],
    [
      "Left breathing rate, 14 breaths per minute",
      "sensor.demo_left_breathing",
    ],
    ["Left climate controls", "climate.demo_right"],
  ]) {
    await action(page, button).click();
    await expect(page.getByRole("dialog")).toContainText(id);
    await page.getByText("Done", { exact: true }).click();
  }
  await page.evaluate(() => {
    update("left_occupancy", "off");
    update("right_occupancy", "on");
  });
  await expect(pillows.first()).toHaveAccessibleName("Left side empty");
  await expect(pillows.last()).toHaveAccessibleName("Right side occupied");
  for (const [button, id] of [
    ["Right heart rate, 64 bpm", "sensor.demo_right_heart"],
    [
      "Right breathing rate, 16 breaths per minute",
      "sensor.demo_right_breathing",
    ],
    ["Right climate controls", "climate.demo_left"],
  ]) {
    await action(page, button).click();
    await expect(page.getByRole("dialog")).toContainText(id);
    await page.getByText("Done", { exact: true }).click();
  }
  await expect(bedVitals(page, "left")).toBeHidden();
  await expect(action(page, "Left power, target 78°F")).toBeVisible();
  await openCurve(page, "Left");
  await expect(degree(page, "Bedtime")).toHaveValue("78");
  await action(page, "Close schedule").click();
  expect(await published(page)).toEqual([]);
  await action(page, "Left power, target 78°F").click();
  expect((await published(page))[0].data.entity_id).toBe("climate.demo_right");
});

test("ignores both legacy pillow settings through overlap and registry updates", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("echo");
  await page.evaluate(() => {
    card.setConfig({ ...card.config, match_sleep_entities: true });
    card.hass = hass = { ...hass, entities: { ...entities } };
  });
  await expectPillow(page, "left", "occupied");
  await expect(pillow(page, "right")).toHaveAccessibleName(
    "Right side possible signal overlap",
  );
  await action(page, "Bed details").click();
  await expect(zone(page).locator(".occupancy")).toHaveText("Signal overlap");
  await expect(action(page, "Sam heart rate, 58 bpm")).toBeVisible();
  await page.evaluate(() => {
    const entries = { ...entities };
    delete entries[ids.left_occupancy];
    card.hass = hass = { ...hass, entities: entries };
  });
  await expectPillow(page, "left", "unknown");
  await expect(bedVitals(page, "left")).toBeHidden();
  await page.evaluate(() => {
    card.hass = hass = { ...hass, entities };
    card.setConfig({ ...card.config, match_sleep_entities: false });
  });
  await expectPillow(page, "left", "occupied");
  await expect(pillow(page, "right")).toHaveAccessibleName(
    "Right side possible signal overlap",
  );
  await expect(action(page, "Sam heart rate, 58 bpm")).toBeVisible();
  expect(await published(page)).toEqual([]);
});

test("refreshes pillow readings without inferring them from power, vitals or the side name", async ({
  page,
}) => {
  await page.evaluate(() => {
    card.setConfig({
      left_name: "Alex",
      right_name: "Sam",
      show_vitals: false,
    });
    update("right", "off");
    update("left_heart", "unavailable");
    update("left_breathing", "unknown");
    update("right_occupancy", "off");
  });
  await expectPillow(page, "left", "occupied");
  await expect(pad(page, "left")).toHaveAttribute("data-tone", "cool");
  await expectPillow(page, "right", "empty");
  await page.evaluate(() => update("left_occupancy", "unknown"));
  await expectPillow(page, "left", "unknown");
  await page.evaluate(() => {
    update("left_occupancy", "on");
    const states = { ...hass.states };
    delete states[ids.right_occupancy];
    card.hass = hass = { ...hass, states };
  });
  await expectPillow(page, "left", "occupied");
  await expectPillow(page, "right", "unknown");
  await page.evaluate(() => {
    card.hass = { ...hass, connected: false };
  });
  await expectPillow(page, "left", "unknown");
  await page.evaluate(() => {
    card.hass = hass;
  });
  await expectPillow(page, "left", "occupied");
  expect(await published(page)).toEqual([]);
});

test("explains a possible echo without showing a second sleeper or stale vitals", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("echo");
  const suspect = zone(page, "left");
  await expectPillow(page, "left", "occupied");
  await expect(pillow(page, "right")).toHaveAccessibleName(
    "Right side possible signal overlap",
  );
  await expect(pillow(page, "right").locator(".person")).toBeHidden();
  await expect(pillow(page, "right").locator(".no-reading")).toBeVisible();
  await expect(suspect.locator(".occupancy")).toBeHidden();
  await action(page, "Bed details").click();
  await expect(suspect.locator(".occupancy")).toHaveText("Signal overlap");
  await expect(zone(page, "right").locator(".occupancy")).toHaveText("In bed");
  await page.evaluate(() => update("right_heart", "64"));
  const readings = bedVitals(page, "right");
  const heart = readings.locator("[data-action=heart]");
  await expect(readings).toBeHidden();
  await expect(heart).toBeDisabled();
  await expect(heart).toHaveText("—");
  await page.evaluate(() => update("right_occupancy", "unavailable"));
  await expectPillow(page, "right", "unknown");
  await expect(suspect.locator(".occupancy")).toBeHidden();
  await page.evaluate(() => update("right_occupancy", "on"));
  await expectPillow(page, "right", "occupied");
  await expect(heart).toBeVisible();
  await expect(heart).toHaveText("64");
  await page.evaluate(() => (card.hass = { ...hass, connected: false }));
  await expect(page.locator(".vitals:visible")).toHaveCount(0);
  await expect(heart).toHaveText("—");
  expect(await published(page)).toEqual([]);
});

const useHassZone = (page, zone) =>
  page.evaluate((time_zone) => {
    delete card.dataset.demoNow;
    hass = { ...hass, config: { ...hass.config, time_zone } };
    card.hass = hass;
  }, zone);

test("the bed sky follows local time before and after closing the schedule editor", async ({
  page,
}) => {
  // In July, noon UTC is midnight in Auckland.
  await page.clock.install({ time: new Date("2026-07-02T12:00:00Z") });
  await useHassZone(page, "Pacific/Auckland");
  const panel = page.locator("orion-sleep-card .panel");
  const stars = panel.locator(".sky");
  const halfDay = 12 * 60 * 60 * 1000;
  await expect(stars).toHaveCSS("opacity", "1");
  const midnight = await panel.evaluate(
    (el) => getComputedStyle(el).backgroundImage,
  );
  await page.clock.fastForward(halfDay);
  await expect(stars).toHaveCSS("opacity", "0");
  await expect(panel).not.toHaveCSS("background-image", midnight);
  const [red, green, blue] = await panel.evaluate((el) => {
    const ctx = document.createElement("canvas").getContext("2d");
    ctx.fillStyle = getComputedStyle(el).getPropertyValue("--sky-now");
    ctx.fillRect(0, 0, 1, 1);
    return Array.from(ctx.getImageData(0, 0, 1, 1).data);
  });
  // Midday is orange. Allow shade changes without drifting into yellow.
  expect(red).toBeGreaterThan(green);
  expect(green).toBeGreaterThan(blue);
  const hue = (60 * (green - blue)) / (red - blue);
  expect(hue).toBeGreaterThan(15);
  expect(hue).toBeLessThan(38);

  await openCurve(page);
  await action(page, "Close schedule").click();
  await expect(editor(page)).toBeHidden();
  await page.clock.fastForward(halfDay);
  await expect(stars).toHaveCSS("opacity", "1");
  await expect(panel).toHaveCSS("background-image", midnight);
  await useHassZone(page, "UTC");
  await expect(stars).toHaveCSS("opacity", "0");
  await expect(panel).not.toHaveCSS("background-image", midnight);
  expect(await published(page)).toEqual([]);
});

const movement = (page) =>
  page
    .locator("orion-sleep-card .flow")
    .evaluateAll((flows) =>
      flows.map((layer) =>
        layer
          .getAnimations({ subtree: true })
          .map((animation) => animation.effect.getTiming().direction),
      ),
    );

test("the pad and its dots move together in the correct direction for each active side", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  const cool = ["normal", "normal"],
    warm = ["reverse", "reverse"];
  expect(await movement(page)).toEqual([warm, cool]);
  await expect(action(page, "Alex power, target 68°F")).toHaveAttribute(
    "aria-description",
    "Cooling demand",
  );
  await expect(action(page, "Sam power, target 78°F")).toHaveAttribute(
    "aria-description",
    "Heating demand",
  );
  const uninterrupted = await page.evaluate(() => {
    const flow = card.shadowRoot.querySelector("[data-pad=left] .flow");
    const start = flow.getAnimations({ subtree: true });
    update("humidity", "50");
    update("left", "heat_cool", { current_temperature: 71 });
    return flow
      .getAnimations({ subtree: true })
      .every((a, i) => a === start[i]);
  });
  expect(uninterrupted).toBe(true);
  await action(page, "Alex power, target 68°F").click();
  expect(await movement(page)).toEqual([warm, []]);
  await expect(pad(page)).toHaveAttribute("data-tone", "inactive");
  await page.evaluate(() => update("right", "heat_cool", { temperature: 74 }));
  expect(await movement(page)).toEqual([[], []]);
  await expect(pad(page, "right")).toHaveAttribute("data-tone", "neutral");
  await page.evaluate(() => update("right", "heat_cool", { temperature: 73 }));
  expect(await movement(page)).toEqual([cool, []]);
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await movement(page)).toEqual([[], []]);
  await expect(pad(page, "right")).toHaveAttribute("data-tone", "cool");
  await expect(action(page, "Lower Sam temperature")).toBeEnabled();
  await page.emulateMedia({ reducedMotion: "no-preference" });
  expect(await movement(page)).toEqual([cool, []]);
});

test("animates preheating on an empty bed only on the enabled side", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.locator("#scenario").selectOption("empty");
  await action(page, "Sam power, target 78°F").click();
  await action(page, "Bed details").click();
  await expect(zone(page, "right").locator(".occupancy")).toHaveText("Empty");
  expect(await movement(page)).toEqual([["reverse", "reverse"], []]);
  await action(page, "Sam power, target 78°F").click();
  expect(await movement(page)).toEqual([[], []]);
  expect((await published(page)).map(({ service }) => service)).toEqual([
    "turn_on",
    "turn_off",
  ]);
});

test("pauses the light when the card is outside the viewport", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  const card = page.locator("orion-sleep-card");
  const wave = pad(page).locator(".wave").first();
  await expect(wave).toHaveCSS("animation-play-state", "running");
  await card.evaluate((el) => {
    el.style.transform = "translateY(200vh)";
  });
  await expect(wave).toHaveCSS("animation-play-state", "paused");
  await card.evaluate((el) => {
    el.style.transform = "";
  });
  await expect(wave).toHaveCSS("animation-play-state", "running");
});

test("stops motion without fresh running data and avoids flicker near the target", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  for (const scenario of ["starting", "fault", "offline", "empty", "idle"]) {
    await page.locator("#scenario").selectOption(scenario);
    expect(await movement(page), scenario).toEqual([[], []]);
  }
  await page.locator("#scenario").selectOption("occupied");
  await page.locator("#unit").selectOption("°C");
  await page.evaluate(() => {
    update("left", "heat_cool", { current_temperature: 20.4 });
    update("right", "heat_cool", { current_temperature: 25 });
  });
  expect(await movement(page)).toEqual([["reverse", "reverse"], []]);
  await page.evaluate(() =>
    update("left", "heat_cool", { current_temperature: 20.5 }),
  );
  await expect(pad(page)).toHaveAttribute("data-tone", "cool");
  await page.evaluate(() => {
    update("left", "heat_cool", { current_temperature: null });
    update("right", "heat_cool", { temperature: null });
  });
  expect(await movement(page)).toEqual([[], []]);
  for (const [key, state] of [
    ["system", "SYSTEM_OFF"],
    ["system", "unknown"],
    ["system", "unavailable"],
    ["fault", "on"],
  ]) {
    await page.evaluate(
      ([key, state]) => {
        reset();
        update(key, state);
      },
      [key, state],
    );
    expect(await movement(page), key + " " + state).toEqual([[], []]);
  }
  await page.evaluate(() => {
    reset();
    card.hass = { ...hass, connected: false };
  });
  expect(await movement(page)).toEqual([[], []]);
  expect(await published(page)).toEqual([]);
});

test("prefers a reported climate action to the temperature difference", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.evaluate(() => {
    update("left", "heat_cool", { hvac_action: "heating" });
    update("right", "heat_cool", { hvac_action: "cooling" });
  });
  await expect(pad(page)).toHaveAttribute("data-tone", "warm");
  await expect(pad(page, "right")).toHaveAttribute("data-tone", "cool");
  await expect(action(page, "Alex power, target 68°F")).toHaveAttribute(
    "aria-description",
    "Heating",
  );
  await page.evaluate(() => {
    update("left", "heat_cool", { hvac_action: "idle" });
    update("right", "heat_cool", { hvac_action: "unknown" });
  });
  expect(await movement(page)).toEqual([[], []]);
  await page.evaluate(() => {
    update("left", "off", { hvac_action: "heating" });
    update("right", "heat_cool", { hvac_action: "off" });
  });
  expect(await movement(page)).toEqual([[], []]);
});

test("waits for confirmation before reversing the direction of a pad", async ({
  page,
}) => {
  await page.clock.install();
  await page.evaluate(() => {
    update("left", "heat_cool", { current_temperature: 69 });
    hass = {
      ...hass,
      callService: () =>
        new Promise((resolve) => {
          window.confirmChange = resolve;
        }),
    };
    card.hass = hass;
    card.buttons.left_plus.click();
    card.buttons.left_plus.click();
  });
  await expect(action(page, "Alex power, target 70°F")).toBeVisible();
  await expect(pad(page)).toHaveAttribute("data-tone", "cool");
  await page.clock.fastForward(500);
  await expect(action(page, "Raise Alex temperature")).toBeDisabled();
  await expect(pad(page)).toHaveAttribute("data-tone", "cool");
  await page.evaluate(() => window.confirmChange());
  await expect(pad(page)).toHaveAttribute("data-tone", "cool");
  await page.evaluate(() => update("left", "heat_cool", { temperature: 70 }));
  await expect(pad(page)).toHaveAttribute("data-tone", "warm");
});

test("prevents guessing between beds and follows renamed entities", async ({
  page,
}) => {
  await page.evaluate(() => {
    const entity_id = "climate.renamed_pad";
    const entries = {
      ...entities,
      [entity_id]: { ...entities[ids.left], entity_id, device_id: "other" },
    };
    const states = {
      ...hass.states,
      [entity_id]: { ...hass.states[ids.left], entity_id },
    };
    hass = {
      ...hass,
      entities: entries,
      states,
      callService: async (domain, service, data) =>
        calls.push({ domain, service, data }),
    };
    card.hass = hass;
    card.setConfig({ type: "custom:orion-sleep-card" });
  });
  await expect(
    page.getByText("Choose an Orion bed in the card settings."),
  ).toBeVisible();
  await expect(
    page.evaluate(() => card.constructor.getStubConfig(hass)),
  ).resolves.toEqual({ card_id: expect.any(String) });
  await page.evaluate(() => card.setConfig({ device_id: "missing" }));
  await expect(
    page.getByText(/selected Orion bed is unavailable/),
  ).toBeVisible();
  await page.evaluate(() =>
    card.setConfig({ device_id: "other", title: "Guest bed" }),
  );
  await expect(page.getByRole("heading", { name: "Guest bed" })).toBeVisible();
  await expect(action(page, "Left power")).toBeDisabled();
  await action(page, "Right power, target 68°F").click();
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "turn_off",
      data: { entity_id: "climate.renamed_pad" },
    },
  ]);
});

test("batches repeated Fahrenheit taps and converts no units in the browser", async ({
  page,
}) => {
  await page.clock.install();
  const raise = action(page, "Raise Alex temperature");
  await raise.focus();
  await page.keyboard.press("Enter");
  await expect(action(page, "Alex power, target 69°F")).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(action(page, "Alex power, target 70°F")).toBeVisible();
  await page.evaluate(() => update("humidity", "51"));
  await expect(raise).toBeFocused();
  await page.clock.fastForward(450);
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "set_temperature",
      data: { entity_id: "climate.demo_left", temperature: 70 },
    },
  ]);
  await page.evaluate(() => update("left", "heat_cool", { temperature: 112 }));
  await raise.click();
  await expect(raise).toBeDisabled();
  await page.clock.fastForward(450);
  expect((await published(page)).at(-1).data.temperature).toBe(113);
});

test("changes Celsius targets by one degree and respects climate limits", async ({
  page,
}) => {
  await page.clock.install();
  await page.locator("#unit").selectOption("°C");
  await page.evaluate(() =>
    update("right", "heat_cool", {
      temperature: 25.5,
      current_temperature: 23.3,
    }),
  );
  const target = zone(page, "right").locator(".target");
  await expect(target).toHaveText("26°C");
  await expect(target).toHaveAccessibleName("Sam power, target 26°C");
  await expect(zone(page, "right").locator(".measured > span")).toHaveText(
    "Now 23.3°C",
  );
  expect(await published(page)).toEqual([]);
  await action(page, "Raise Sam temperature").click();
  await expect(target).toHaveText("27°C");
  await page.clock.fastForward(450);
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "set_temperature",
      data: { entity_id: "climate.demo_right", temperature: 27 },
    },
  ]);
  await action(page, "Lower Sam temperature").click();
  await page.clock.fastForward(450);
  await expect(target).toHaveText("26°C");
  expect((await published(page)).at(-1).data.temperature).toBe(26);
  await page.evaluate(() =>
    update("right", "heat_cool", { temperature: 10.2 }),
  );
  await expect(target).toHaveText("10°C");
  await expect(action(page, "Lower Sam temperature")).toBeDisabled();
  await page.evaluate(() => update("left", "heat_cool", { temperature: 44.5 }));
  await expect(action(page, "Raise Alex temperature")).toBeDisabled();
  await page.clock.fastForward(450);
  expect(await published(page)).toHaveLength(2);
});

test("the number toggles only its own side and retains the target while off", async ({
  page,
}) => {
  const left = zone(page).locator(".target");
  const right = zone(page, "right").locator(".target");
  await expect(left).toHaveAccessibleName("Alex power, target 68°F");
  await expect(left).toHaveAttribute("aria-pressed", "true");
  await expect(left).toHaveText("68°F");
  await expect(action(page, "Alex climate controls")).toBeHidden();
  await left.locator("span").click();
  await expect(left).toHaveAttribute("aria-pressed", "false");
  await expect(left).toHaveText("68°F");
  await expect(zone(page).locator(".measured > span")).toHaveText(
    "Off · Now 72°F",
  );
  await expect(action(page, "Raise Alex temperature")).toBeEnabled();
  await expect(action(page, "Lower Alex temperature")).toBeEnabled();
  await expect(right).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("dialog")).toBeHidden();
  await left.press("Space");
  await expect(left).toHaveAttribute("aria-pressed", "true");
  await expect(left).toHaveText("68°F");
  await expect(action(page, "Raise Alex temperature")).toBeEnabled();
  await expect(right).toHaveAttribute("aria-pressed", "true");
  expect(await published(page)).toEqual(
    ["turn_off", "turn_on"].map((service) => ({
      domain: "climate",
      service,
      data: { entity_id: "climate.demo_left" },
    })),
  );
});

test("edits an idle side without starting it or changing the next bedtime", async ({
  page,
}) => {
  await page.clock.install();
  await page.locator("#scenario").selectOption("empty");
  const target = zone(page).locator(".target");
  const next = action(page, "Alex schedule");
  await expect(next).toHaveText("Starts at 10:30 PM");
  await action(page, "Raise Alex temperature").click();
  await action(page, "Raise Alex temperature").click();
  await page.clock.fastForward(450);
  await expect(target).toHaveText("70°F");
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await expect(target).toHaveAttribute("aria-busy", "false");
  await expect(pad(page)).toHaveAttribute("data-tone", "inactive");
  await expect(zone(page).locator(".measured > span")).toHaveText(
    "Off · Now 72°F",
  );
  const resume = action(page, "Resume Alex schedule");
  await expect(holdDuration(page, "Alex")).toHaveText("Until 1 AM");
  await expect(resume).toBeEnabled();
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("1:00 AM");
  await expect(resume).toBeHidden();
  await expect(target).toHaveText("66°F");
  await expect(page.locator(".target[aria-pressed=false]")).toHaveCount(2);
  await expect(next).toHaveText("Starts at 10:30 PM");
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "set_temperature",
      data: { entity_id: "climate.demo_left", temperature: 70 },
    },
  ]);
  expect(await page.evaluate(() => card.value("system"))).toBe("SYSTEM_OFF");
  await action(page, "Next change").click();
  await expect(target).toHaveAttribute("aria-pressed", "true");
  await expect(target).toHaveText("68°F");
  await expect(zone(page, "right").locator(".target")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
});

test("only enables off-side changes with an integration that saves them", async ({
  page,
}) => {
  await page.clock.install();
  await page.locator("#scenario").selectOption("single");
  const lower = action(page, "Lower Sam temperature");
  await page.evaluate(() =>
    update("right", "off", { target_status: undefined }),
  );
  await expect(lower).toBeDisabled();
  await page.evaluate(() =>
    update("right", "off", { target_status: "reported" }),
  );
  await expect(lower).toBeEnabled();
  await lower.click();
  await page.evaluate(() => update("right", "heat_cool"));
  await page.clock.fastForward(450);
  expect(await published(page)).toEqual([]);
  await expect(zone(page, "right").locator(".target")).toHaveText("78°F");
});

test("saves a Celsius adjustment before a quick power tap", async ({
  page,
}) => {
  await page.clock.install();
  await page.locator("#scenario").selectOption("single");
  await page.locator("#unit").selectOption("°C");
  const target = zone(page, "right").locator(".target");
  await action(page, "Lower Sam temperature").click();
  await target.click();
  await page.clock.fastForward(500);
  await expect(target).toHaveText("25°C");
  await expect(target).toHaveAttribute("aria-pressed", "true");
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "set_temperature",
      data: { entity_id: "climate.demo_right", temperature: 25 },
    },
    {
      domain: "climate",
      service: "turn_on",
      data: { entity_id: "climate.demo_right" },
    },
  ]);
});

test("waits for a pending save and abandons a start on failure or intervening changes", async ({
  page,
}) => {
  await page.clock.install();
  await page.locator("#scenario").selectOption("single");
  const target = zone(page, "right").locator(".target");
  for (const reason of ["save failed", "offline", "changed", "success"]) {
    await page.evaluate(() => {
      reset();
      calls.length = 0;
      hass = {
        ...hass,
        callService: (domain, service, data) => {
          if (service !== "set_temperature")
            return simulate(domain, service, data);
          calls.push({ domain, service, data });
          return new Promise((resolve, reject) => {
            window.finishSave = (reason) => {
              if (reason === "save failed")
                return reject(new Error("Save failed"));
              if (reason === "offline") {
                card.hass = { ...hass, connected: false };
                card.hass = hass;
              }
              if (reason === "changed")
                update("right", "off", { temperature: 71 });
              else
                update("right", "off", {
                  temperature: data.temperature,
                  target_status: "saved",
                });
              resolve();
            };
          });
        },
      };
      card.hass = hass;
      card.buttons.right_plus.click();
    });
    await page.clock.fastForward(450);
    await expect(target).toHaveText("79°F");
    await target.click();
    await expect(target).toBeDisabled();
    expect((await published(page)).map((c) => c.service)).toEqual([
      "set_temperature",
    ]);
    await page.evaluate((reason) => window.finishSave(reason), reason);
    const started = reason === "success";
    expect(
      (await published(page)).map((c) => c.service),
      reason,
    ).toEqual(started ? ["set_temperature", "turn_on"] : ["set_temperature"]);
    await expect(target).toHaveAttribute("aria-pressed", String(started));
    await expect(target).toHaveAttribute("aria-busy", "false");
    if (reason === "save failed") {
      await expect(page.getByRole("alert")).toHaveText("Save failed");
      await expect(target).toHaveText("78°F");
    }
  }
});

test("reports external startup confirmation, failure and the live running target", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("empty");
  const target = zone(page).locator(".target");
  await page.evaluate(() =>
    update("left", "off", {
      target_status: "pending",
      pending_temperature_c: 20.56,
    }),
  );
  await expect(target).toHaveText("69°F");
  await expect(target).toHaveAttribute("aria-busy", "true");
  await expect(target).toBeDisabled();
  await expect(action(page, "Raise Alex temperature")).toBeDisabled();
  await expect(zone(page).locator(".measured > span")).toHaveText(
    "Starting · Now 72°F",
  );
  await page.evaluate(() => update("left", "off", { target_status: "failed" }));
  await expect(target).toHaveText("68°F");
  await expect(target).toHaveAttribute("aria-busy", "false");
  await expect(target).toBeEnabled();
  await expect(page.getByRole("status")).toContainText(
    "Alex · Change not confirmed",
  );
  await page.evaluate(() => {
    update("system", "SYSTEM_ON");
    update("left", "heat_cool", {
      temperature: 73,
      target_status: "pending",
      pending_temperature_c: 22,
    });
  });
  await expect(page.getByRole("status")).toBeHidden();
  await expect(target).toHaveText("73°F");
  await expect(target).toBeEnabled();
  await expect(action(page, "Raise Alex temperature")).toBeDisabled();
  await page.evaluate(() =>
    update("left", "heat_cool", { target_status: "failed" }),
  );
  await expect(target).toHaveText("73°F");
  await expect(page.getByRole("status")).toContainText("Change not confirmed");
  expect(await published(page)).toEqual([]);
});

test("power cancels an unsent adjustment and blocks duplicate taps until confirmed", async ({
  page,
}) => {
  await page.clock.install();
  await page.evaluate(() => {
    hass = {
      ...hass,
      callService: (domain, service, data) =>
        new Promise((resolve) => {
          calls.push({ domain, service, data });
          window.finishPower = () => {
            update("left", "off");
            resolve();
          };
        }),
    };
    card.hass = hass;
    card.buttons.left_plus.click();
    card.buttons.left_power.click();
    card.buttons.left_power.click();
  });
  const target = zone(page).locator(".target");
  await expect(target).toHaveText("68°F");
  await expect(target).toBeDisabled();
  await expect(target).toHaveAttribute("aria-busy", "true");
  await expect(target).toHaveAttribute("aria-pressed", "true");
  await expect(action(page, "Sam power, target 78°F")).toBeEnabled();
  await expect(action(page, "Raise Sam temperature")).toBeEnabled();
  await page.clock.fastForward(1000);
  await page.evaluate(() => window.finishPower());
  await expect(target).toBeEnabled();
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await expect(target).toHaveAttribute("aria-busy", "false");
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "turn_off",
      data: { entity_id: "climate.demo_left" },
    },
  ]);
  await page.evaluate(() => update("left", "off", { temperature: null }));
  await expect(target).toBeDisabled();
  await expect(target).toHaveText("—");
});

test("controls power independently, opens native details and toggles quiet mode", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("single");
  await expect(action(page, "Raise Sam temperature")).toBeEnabled();
  await action(page, "Sam power, target 78°F").click();
  await expect(action(page, "Raise Sam temperature")).toBeEnabled();
  await action(page, "Alex power, target 68°F").click();
  await expect(action(page, "Alex power, target 68°F")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await action(page, "Bed details").click();
  for (const [name, id] of [
    ["Alex heart rate, 64 bpm", "sensor.demo_right_heart"],
    ["Sam climate controls", "climate.demo_right"],
    ["Room humidity, 46%", "sensor.demo_humidity"],
  ]) {
    await action(page, name).click();
    await expect(page.getByRole("dialog")).toContainText(id);
    await page.getByText("Done", { exact: true }).click();
  }
  await action(page, "Bed settings").click();
  await expect(quietMode(page)).toBeChecked();
  await quietMode(page).click();
  await expect(quietMode(page)).not.toBeChecked();
  await expect(
    action(page, "Hub light, color and brightness"),
  ).toHaveAccessibleDescription("63%");
  await action(page, "Hub light, color and brightness").click();
  await expect(bedSettings(page)).toBeHidden();
  await expect(page.getByRole("dialog")).toContainText("Hub light");
  await page.locator("#dimmer").press("Home");
  await expect(page.locator(".lamp")).toHaveCSS("opacity", "0");
  await page.getByText("Done", { exact: true }).click();
  await action(page, "Bed settings").click();
  await expect(
    action(page, "Hub light, color and brightness"),
  ).toHaveAccessibleDescription("Off");
  await action(page, "Close bed settings").click();
  const sam = action(page, "Sam power, target 78°F");
  await expect(sam).toHaveAttribute("aria-pressed", "true");
  await sam.click();
  await expect(page.locator(".target[aria-pressed=false]")).toHaveCount(2);
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "turn_on",
      data: { entity_id: "climate.demo_right" },
    },
    {
      domain: "climate",
      service: "turn_off",
      data: { entity_id: "climate.demo_left" },
    },
    {
      domain: "switch",
      service: "turn_off",
      data: { entity_id: "switch.demo_quiet_mode" },
    },
    {
      domain: "climate",
      service: "turn_off",
      data: { entity_id: "climate.demo_right" },
    },
  ]);
});

test("one Follow occupancy switch describes independent sides and works offline", async ({
  page,
}) => {
  const follow = page.getByRole("switch", { name: "Follow occupancy" });
  await expect(follow).toBeHidden();
  await action(page, "Bed settings").click();
  await expect(follow).toBeChecked();
  await expect(follow).toHaveAccessibleDescription(
    /Each side turns on when occupied and turns off 30 seconds after you leave it/,
  );
  await page.evaluate(() => update("follow_occupancy", "off"));
  await expect(follow).not.toBeChecked();
  await page.evaluate(() =>
    update("follow_occupancy", "on", { auto_off_delay: 1 }),
  );
  await expect(follow).toBeChecked();
  expect(await published(page)).toEqual([]);
  await follow.click();
  await expect(follow).not.toBeChecked();
  await page.evaluate(() => {
    for (const key of ["left", "right", "system", "humidity"])
      update(key, "unavailable");
  });
  await expect(bedSettings(page).getByRole("status")).toHaveText("Bed offline");
  await expect(quietMode(page)).toBeDisabled();
  await expect(action(page, "Hub light, color and brightness")).toBeDisabled();
  await expect(action(page, "Turn off both sides")).toHaveCount(0);
  await expect(follow).toHaveAccessibleDescription(/1 second after/);
  await expect(follow).toBeEnabled();
  await expect(follow).not.toBeChecked();
  await follow.press("Space");
  await expect(follow).toBeChecked();
  await page.evaluate(() => {
    card.hass = { ...hass, connected: false };
  });
  await expect(follow).toBeDisabled();
  expect(await published(page)).toEqual(
    ["turn_off", "turn_on"].map((service) => ({
      domain: "switch",
      service,
      data: { entity_id: "switch.demo_follow_occupancy" },
    })),
  );
});

test("hides the occupancy switch if its entity is missing", async ({
  page,
}) => {
  await action(page, "Bed settings").click();
  await page.evaluate(() => {
    const entities = { ...hass.entities };
    delete entities[ids.follow_occupancy];
    card.hass = { ...hass, entities };
  });
  await expect(
    page.getByRole("switch", { name: "Follow occupancy" }),
  ).toBeHidden();
  await expect(quietMode(page)).toBeEnabled();
});

test("a legacy whole-bed button entity does not add a settings control", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("empty");
  await page.evaluate(() => {
    add("button", "turn_off_both", "unknown");
    hass = { ...hass, entities: { ...entities } };
    update("left", "off", { control_enabled: true });
  });
  await action(page, "Bed settings").click();
  await expect(action(page, "Turn off both sides")).toHaveCount(0);
  await expect(page.locator("[data-action=turn_off_both]")).toHaveCount(0);
  await action(page, "Close bed settings").click();
  await expect(page.locator(".target[aria-pressed=false]")).toHaveCount(2);
  expect(await published(page)).toEqual([]);
});

test("suppresses stale readings, reports faults and permits stopping", async ({
  page,
}) => {
  await action(page, "Bed details").click();
  await page.evaluate(() => {
    update("left_occupancy", "unavailable");
    update("check_water", "on");
    update("system", "PENDING_ON");
  });
  await expect(zone(page, "right").locator(".occupancy")).toBeHidden();
  await expect(bedVitals(page, "left")).toBeHidden();
  await expect(
    bedVitals(page, "right").locator("[data-action=heart]"),
  ).toBeEnabled();
  await expect(page.getByRole("status")).toHaveText("Check water · Starting");
  await page.locator("#scenario").selectOption("fault");
  await expect(page.getByRole("status")).toHaveText("Safety fault");
  await expect(action(page, "Raise Alex temperature")).toBeDisabled();
  await action(page, "Alex power, target 68°F").click();
  await expect(action(page, "Alex power, target 68°F")).toBeDisabled();
  const sam = action(page, "Sam power, target 78°F");
  await expect(sam).toBeEnabled();
  await sam.click();
  await expect(sam).toBeDisabled();
  await expect(page.locator(".target[aria-pressed=false]")).toHaveCount(2);
  await page.locator("#scenario").selectOption("offline");
  await expect(page.getByRole("status")).toHaveText("Bed offline");
  await expect(
    page.locator(
      "orion-sleep-card button:enabled:visible:not([data-action=details],[data-action=settings],[data-plan])",
    ),
  ).toHaveCount(0);
  await expect(zone(page)).not.toContainText("68");
  // Schedules live in HA. Opening the editor while the hub is offline is local.
  await openCurve(page, "Sam");
  await action(page, "Close schedule").click();
  expect(await published(page)).toEqual(
    ["left", "right"].map((side) => ({
      domain: "climate",
      service: "turn_off",
      data: { entity_id: "climate.demo_" + side },
    })),
  );
});

test("drops delayed taps across a status change, reconfiguration, disconnection or unmount", async ({
  page,
}) => {
  await page.clock.install();
  for (const reason of [
    "off",
    "target",
    "fault",
    "disconnect",
    "settings",
    "units",
    "unmount",
    "countermand",
  ]) {
    await page.evaluate((reason) => {
      reset();
      card.buttons.left_plus.click();
      switch (reason) {
        case "off":
          update("left", "off");
          break;
        case "target":
          update("left", "heat_cool", { temperature: 72 });
          break;
        case "fault":
          update("fault", "on");
          break;
        case "disconnect":
          card.hass = { ...hass, connected: false };
          break;
        case "settings":
          card.setConfig({ device_id: "demo" });
          break;
        case "units":
          unit.value = "°C";
          reset();
          break;
        case "unmount":
          card.remove();
          document.querySelector("main").prepend(card);
          break;
        case "countermand":
          card.buttons.left_minus.click();
          break;
      }
    }, reason);
    await page.clock.fastForward(500);
    expect(await published(page), reason).toEqual([]);
  }
});

test("turning off one side cancels only its own pending temperature change", async ({
  page,
}) => {
  await page.clock.install();
  await page.evaluate(() => {
    card.buttons.left_plus.click();
    card.buttons.right_plus.click();
    card.buttons.left_power.click();
  });
  await page.clock.fastForward(500);
  await expect(action(page, "Alex power, target 68°F")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await expect(action(page, "Sam power, target 79°F")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "turn_off",
      data: { entity_id: "climate.demo_left" },
    },
    {
      domain: "climate",
      service: "set_temperature",
      data: { entity_id: "climate.demo_right", temperature: 79 },
    },
  ]);
});

test("keeps pending targets distinct from confirmations and surfaces a failed command", async ({
  page,
}) => {
  await page.clock.install();
  await page.evaluate(() => {
    hass = {
      ...hass,
      callService: (domain, service, data) =>
        new Promise((resolve, reject) => {
          calls.push({ domain, service, data });
          window.fail = () => reject({ message: "No confirmation <b>yet</b>" });
        }),
    };
    card.hass = hass;
  });
  await action(page, "Raise Alex temperature").click();
  await page.clock.fastForward(450);
  await expect(action(page, "Alex power, target 69°F")).toHaveAttribute(
    "aria-busy",
    "true",
  );
  await expect(action(page, "Raise Alex temperature")).toBeDisabled();
  await page.evaluate(() => window.fail());
  await expect(page.getByRole("alert")).toHaveText(
    "No confirmation <b>yet</b>",
  );
  await expect(action(page, "Alex power, target 68°F")).toBeVisible();
  await action(page, "Dismiss").click();
  await expect(page.getByRole("alert")).toBeHidden();
  expect(await published(page)).toHaveLength(1);
});

test("keeps one temperature request pending across reconnect and a unit change", async ({
  page,
}) => {
  await page.clock.install();
  await page.evaluate(() => {
    hass = {
      ...hass,
      callService: (domain, service, data) =>
        new Promise((resolve) => {
          calls.push({ domain, service, data });
          window.confirmTemperature = () => {
            update("left", "heat_cool", { temperature: 20.5 });
            resolve();
          };
        }),
    };
    card.hass = hass;
  });
  const target = zone(page).locator(".target");
  const raise = action(page, "Raise Alex temperature");
  await raise.click();
  await page.clock.fastForward(450);
  await expect(target).toHaveText("69°F");
  await page.evaluate(() => {
    for (const key of ["left", "right", "system", "humidity"])
      update(key, "unavailable");
  });
  await expect(target).toHaveText("—");
  await expect(target).toHaveAttribute("aria-busy", "true");
  await page.locator("#unit").selectOption("°C");
  await page.clock.fastForward(30000);
  await page.evaluate(() => {
    update("system", "SYSTEM_ON");
    update("left", "heat_cool");
    update("right", "heat_cool");
    update("humidity", "46.3");
  });
  await expect(target).toHaveText("20°C");
  await expect(target).toHaveAttribute("aria-busy", "true");
  await expect(target).toBeDisabled();
  await expect(raise).toBeDisabled();
  await page.evaluate(() => window.confirmTemperature());
  await expect(target).toHaveText("21°C");
  await expect(target).toHaveAttribute("aria-busy", "false");
  await expect(raise).toBeEnabled();
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "set_temperature",
      data: { entity_id: "climate.demo_left", temperature: 69 },
    },
  ]);
});

test("keeps both sides legible in phone and desktop layouts", async ({
  page,
}) => {
  await page.evaluate(() =>
    card.setConfig({
      title: "Long room name ".repeat(4),
      left_name: "A very long name for the left",
      right_name: "Another long name for the right",
    }),
  );
  await action(page, "Bed details").click();
  for (const width of [265, 307, 320, 360, 366, 390, 420, 620]) {
    await page.setViewportSize({ width: width + 24, height: 820 });
    for (const unit of ["°F", "°C"]) {
      const errors = await page.evaluate(
        ({ width, scale }) => {
          document.querySelector("main").style.width = width + "px";
          unit.value = scale;
          reset();
          update("left", "heat_cool", {
            temperature: scale === "°C" ? 20 : 113,
          });
          const root = card.shadowRoot;
          const issues = [];
          const box = (el) => el.getBoundingClientRect();
          const controls = [
            ...root.querySelectorAll("button:not([hidden])"),
          ].filter((el) => el.offsetHeight);
          for (const el of controls) {
            const b = box(el);
            if (
              b.left < box(card).left ||
              b.right > box(card).right ||
              b.width < 37 ||
              b.height < 38
            )
              issues.push("bounds " + el.getAttribute("aria-label"));
            if (el.scrollWidth > el.clientWidth + 1)
              issues.push("clipped " + el.getAttribute("aria-label"));
          }
          const sizes = Array.from(
            root.querySelectorAll(".target"),
            (el) => getComputedStyle(el).fontSize,
          );
          if (sizes[0] !== sizes[1]) issues.push("mismatched type");
          for (const el of root.querySelectorAll("section")) {
            if (el.scrollWidth > el.clientWidth + 1)
              issues.push("overflow " + el.dataset.side);
          }
          return issues;
        },
        { width, scale: unit },
      );
      expect(errors, `${width}px ${unit}`).toEqual([]);
    }
  }
});

test("unmounting Home Assistant cancels unsent temperature changes", async ({
  page,
}) => {
  await page.clock.install();
  await page.evaluate(() => {
    card.buttons.left_plus.click();
    card.hass = undefined;
  });
  await page.clock.fastForward(500);
  await expect(zone(page)).toBeHidden();
  await page.evaluate(() => {
    card.hass = hass;
  });
  await expect(action(page, "Alex power, target 68°F")).toBeVisible();
  expect(await published(page)).toEqual([]);
});

const editor = (page) => page.getByRole("dialog", { name: "Schedule" });
const scheduleSwitch = (page) =>
  editor(page).getByRole("switch", { name: /^Schedule for / });
const degree = (page, name) =>
  editor(page).getByRole("spinbutton", {
    name: name + " temperature",
    exact: true,
  });
const timeInput = (page, name) =>
  editor(page).getByLabel(name + " time", { exact: true });
const pointName = (page, name) =>
  editor(page).getByRole("textbox", { name: name + " name", exact: true });
const renamePoint = async (page, old, name) => {
  await pointName(page, old).fill(name);
  await page.keyboard.press("Tab");
};
const openCurve = async (page, name = "Alex") => {
  await action(page, name + " schedule").click();
  await expect(editor(page)).toBeVisible();
};
const loadLegacyGradual = (page) =>
  page.evaluate(() => {
    const { curve } = hass.states[ids.left_curve_phase].attributes;
    demoCurves.command("left", "save_curve", { ...curve, mode: "gradual" });
  });

test("aligns HA pillows with the correct controls and curves from the foot", async ({
  page,
}) => {
  await expect(page.locator(".zones h3")).toHaveText(["Sam", "Alex"]);
  await page.evaluate(() => card.setConfig({ device_id: "demo" }));
  await expect(page.locator(".zones h3")).toHaveText(["Left", "Right"]);
  await page.locator("#scenario").selectOption({ label: "Left in bed" });
  await expectPillow(page, "left", "occupied");
  await expectPillow(page, "right", "empty");
  await action(page, "Bed details").click();
  await expect(zone(page, "right").locator(".occupancy")).toHaveText("In bed");
  await action(page, "Left heart rate, 58 bpm").click();
  await expect(page.getByRole("dialog")).toContainText(
    "sensor.demo_left_heart",
  );
  await page.getByText("Done", { exact: true }).click();
  await openCurve(page, "Left");
  await expect(degree(page, "Bedtime")).toHaveValue("78");
  await expect(action(page, "Left")).toHaveAttribute("aria-pressed", "true");
  for (const attribute of ["pillow", "pad", "side", "plan", "choose"]) {
    const positions = await page
      .locator(`[data-${attribute}]`)
      .evaluateAll(
        (els, name) =>
          els.map((el) => [el.dataset[name], el.getBoundingClientRect().x]),
        attribute,
      );
    expect(
      positions.map(([side]) => side),
      attribute,
    ).toEqual(attribute === "pillow" ? ["left", "right"] : ["right", "left"]);
    expect(positions[0][1], attribute).toBeLessThan(positions[1][1]);
  }
  await action(page, "Raise Early night temperature").click();
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  await action(page, "Left power, target 78°F").click();
  await action(page, "Right power, target 68°F").click();
  expect((await published(page)).map(({ data }) => data.entity_id)).toEqual([
    "switch.demo_right_follow_curve",
    "climate.demo_right",
    "climate.demo_left",
  ]);
});

test("keeps the right curve under the right control when the left curve is unavailable", async ({
  page,
}) => {
  await page.evaluate(() => update("right_curve_phase", "unavailable"));
  const remaining = action(page, "Alex schedule");
  await expect(remaining).toBeVisible();
  await expect(action(page, "Sam schedule")).toBeHidden();
  await expect(page.locator("[data-resume]:visible")).toHaveCount(0);
  const column = await zone(page).boundingBox();
  expect((await remaining.boundingBox()).x).toBeGreaterThanOrEqual(column.x);
  await remaining.click();
  await expect(action(page, "Sam")).toBeDisabled();
  await action(page, "Close schedule").click();
  await page.evaluate(() =>
    update("left_curve_phase", "bedtime", { status: "hold" }),
  );
  await expect(holdDuration(page, "Alex")).toHaveText("Until 1 AM");
  await remaining.click();
  await expect(scheduleSwitch(page)).toHaveAccessibleName("Schedule for Alex");
  await expect(action(page, "Sam")).toBeDisabled();
  await page.evaluate(() => update("left_curve_phase", "unavailable"));
  await expect(editor(page)).toBeHidden();
  await expect(page.locator(".plans button:visible")).toHaveCount(0);
});

test("updates the five-point chart, validates overnight order, and saves to one side", async ({
  page,
}) => {
  const left = action(page, "Alex schedule");
  await expect(left).toContainText("66° at 1 AM");
  await expect(action(page, "Sam schedule")).toContainText("74° at 1:30 AM");
  await openCurve(page);
  await expect(scheduleSwitch(page)).toBeChecked();
  const field = timeInput(page, "Early night");
  const path = editor(page).locator(".plot .line");
  await expect(path).toHaveAttribute("d", /H.*V/);
  await expect(editor(page).locator("[data-shape]")).toHaveCount(0);
  await expect(
    editor(page).getByRole("button", { name: /^(Steps|Gradual)$/ }),
  ).toHaveCount(0);
  await field.fill("06:00");
  await expect(action(page, "Save")).toBeDisabled();
  await expect(editor(page)).toContainText("Set times in order");
  await field.fill("00:30");
  await action(page, "Raise Early night temperature").click();
  await expect(degree(page, "Early night")).toHaveValue("67");
  expect(await published(page)).toEqual([]);
  await action(page, "Save").click();
  await expect(scheduleSwitch(page)).toBeChecked();
  await action(page, "Sam").click();
  await expect(timeInput(page, "Early night")).toHaveValue("01:30");
  await expect(degree(page, "Early night")).toHaveValue("74");
  await expect(path).toHaveAttribute("d", /H.*V/);
  await action(page, "Alex").click();
  await expect(field).toHaveValue("00:30");
  await expect(path).toHaveAttribute("d", /H.*V/);
  await expect(degree(page, "Early night")).toHaveValue("67");
  await action(page, "Close schedule").click();
  await expect(left).toContainText("67° at 12:30 AM");
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  expect(await published(page)).toEqual([
    {
      domain: "orion_sleep_local",
      service: "save_curve",
      data: {
        entity_id: "switch.demo_left_follow_curve",
        expected_revision: 1,
        mode: "steps",
        unit: "°F",
        points: [
          { time: "22:30", temperature: 68 },
          { time: "00:30", temperature: 67 },
          { time: "04:30", temperature: 69 },
          { time: "07:00", temperature: 74 },
          { time: "09:00", temperature: 72 },
        ],
      },
    },
  ]);
  await action(page, "Next change").click();
  await expect(zone(page).locator(".target")).toHaveText("67°F");
});

test("adds named points, sorts across midnight and tracks the active one", async ({
  page,
}) => {
  await openCurve(page);
  const dialog = editor(page);
  await action(page, "Add point").click();
  await expect(pointName(page, "Point 1")).toHaveValue("Point 1");
  await expect(timeInput(page, "Point 1")).toHaveValue("02:45");
  await expect(degree(page, "Point 1")).toHaveValue("66");
  await action(page, "Add point").click();
  await expect(pointName(page, "Point 2")).toHaveValue("Point 2");
  await renamePoint(page, "Point 2", "  ");
  await expect(pointName(page, "Point 2")).toHaveValue("Point 2");
  await renamePoint(page, "Point 1", "  Settle in  ");
  await expect(pointName(page, "Settle in")).toHaveValue("Settle in");
  await expect(dialog.getByRole("slider")).toHaveCount(7);
  await expect(dialog.getByRole("button", { name: /^Remove / })).toHaveCount(2);
  const time = timeInput(page, "Settle in");
  const otherTime = await timeInput(page, "Point 2").inputValue();
  for (const duplicate of ["01:00", "09:00", "22:30", otherTime]) {
    await time.fill(duplicate);
    await expect(action(page, "Save")).toBeDisabled();
    await expect(dialog).toContainText(
      "Choose a different time for each point.",
    );
  }
  // One minute before the next Bedtime is the end of this cycle.
  await time.fill("22:29");
  await expect(action(page, "Save")).toBeEnabled();
  await expect(
    dialog.locator(".point input[type=time]").last(),
  ).toHaveAccessibleName("Settle in time");
  await expect(dialog.getByRole("slider").last()).toHaveAccessibleName(
    "Settle in schedule point",
  );
  await time.fill("23:15");
  await time.blur();
  await action(page, "Raise Settle in temperature").click();
  await timeInput(page, "Point 2").fill("00:30");
  await timeInput(page, "Point 2").blur();
  await page.evaluate(() => update("humidity", "49"));
  await expect(degree(page, "Settle in")).toHaveValue("67");
  await expect(dialog.getByRole("slider").nth(1)).toHaveAccessibleName(
    "Settle in schedule point",
  );
  await expect(dialog.getByRole("slider").nth(2)).toHaveAccessibleName(
    "Point 2 schedule point",
  );
  expect(await published(page)).toEqual([]);
  await action(page, "Save").click();
  const [save] = await published(page);
  expect(save.data.points).toEqual([
    { time: "22:30", temperature: 68 },
    { time: "23:15", temperature: 67, name: "Settle in" },
    { time: "00:30", temperature: 68, name: "Point 2" },
    { time: "01:00", temperature: 66 },
    { time: "04:30", temperature: 69 },
    { time: "07:00", temperature: 74 },
    { time: "09:00", temperature: 72 },
  ]);
  await action(page, "Close schedule").click();
  await expect(action(page, "Alex schedule")).toHaveText("67° at 11:15 PM");
  await action(page, "Next change").click();
  await expect(zone(page).locator(".target")).toHaveText("67°F");
  await openCurve(page);
  await expect(
    dialog.locator(".point[aria-current=time] input[type=text]"),
  ).toHaveValue("Settle in");
  await expect(
    dialog.getByRole("slider", { name: "Settle in schedule point" }),
  ).toHaveAttribute("aria-current", "time");
  await action(page, "Close schedule").click();
  await action(page, "Lower Alex temperature").click();
  await expect(holdDuration(page, "Alex")).toHaveText("Until 12:30 AM");
  await expect(zone(page).locator(".target")).toHaveText("66°F");
  await openCurve(page);
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Until 12:30 AM",
  );
  await expect(action(page, "Resume")).toBeHidden();
  await action(page, "Close schedule").click();
  await action(page, "Next change").click();
  await expect(action(page, "Resume Alex schedule")).toBeHidden();
  await expect(action(page, "Alex schedule")).toHaveText("66° at 1 AM");
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  await openCurve(page);
  await expect(
    dialog.locator(".point[aria-current=time] input[type=text]"),
  ).toHaveValue("Point 2");
  await action(page, "Remove Settle in").click();
  await action(page, "Remove Point 2").click();
  await expect(dialog.getByRole("slider")).toHaveCount(5);
  await expect(dialog.getByRole("button", { name: /^Remove / })).toHaveCount(0);
  await action(page, "Save").click();
  expect((await published(page)).at(-1).data.points).toEqual(
    save.data.points.filter((p) => !("name" in p)),
  );
});

test("reorders custom points in the rows and chart without shifting fixed times", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("custom");
  await openCurve(page, "Sam");
  const wake = timeInput(page, "Wake-up");
  const save = action(page, "Save");
  const pointAt = async (index, name) => {
    await expect(
      editor(page).locator(".point input[type=time]").nth(index),
    ).toHaveAccessibleName(name + " time");
    await expect(
      editor(page).getByRole("slider").nth(index),
    ).toHaveAccessibleName(name + " schedule point");
  };

  await wake.focus();
  await wake.fill("08:30");
  await expect(wake).toBeFocused();
  await expect(save).toBeEnabled();
  await pointAt(4, "Snooze");
  await pointAt(5, "Wake-up");
  await expect(timeInput(page, "Snooze")).toHaveValue("08:15");
  await expect(timeInput(page, "Daytime")).toHaveValue("09:00");
  await wake.fill("07:45");
  await expect(save).toBeEnabled();
  await pointAt(4, "Wake-up");
  await pointAt(5, "Snooze");

  // Wake-up can cross Snooze, but it cannot precede Late night.
  await wake.fill("04:59");
  await expect(save).toBeDisabled();
  await expect(wake).toHaveValue("04:59");
  await expect(timeInput(page, "Late night")).toHaveValue("05:00");
  await expect(timeInput(page, "Snooze")).toHaveValue("08:15");
  await action(page, "Cancel").click();
  await expect(wake).toHaveValue("07:30");

  // Move Wind down from before midnight past three fixed points and Snooze.
  const windDown = timeInput(page, "Wind down");
  await windDown.focus();
  await windDown.fill("08:30");
  await page.evaluate(() => update("humidity", "51"));
  await expect(windDown).toBeFocused();
  await pointAt(4, "Snooze");
  await pointAt(5, "Wind down");
  await timeInput(page, "Daytime").fill("08:00");
  await pointAt(4, "Daytime");
  await pointAt(5, "Snooze");
  await pointAt(6, "Wind down");
  await expect(save).toBeEnabled();
  expect(await published(page)).toEqual([]);
  await save.click();
  const calls = await published(page);
  expect(calls).toHaveLength(1);
  expect(calls[0].service).toBe("save_curve");
  expect(calls[0].data.points).toEqual([
    { time: "22:45", temperature: 78 },
    { time: "01:30", temperature: 74 },
    { time: "05:00", temperature: 76 },
    { time: "07:30", temperature: 80 },
    { time: "08:00", temperature: 72 },
    { time: "08:15", temperature: 77, name: "Snooze" },
    { time: "08:30", temperature: 76, name: "Wind down" },
  ]);
  await action(page, "Close schedule").click();
  await openCurve(page, "Sam");
  await pointAt(4, "Daytime");
  await pointAt(6, "Wind down");
  await expect(windDown).toHaveValue("08:30");
  await expect(degree(page, "Wind down")).toHaveValue("76");
  await expect(timeInput(page, "Daytime")).toHaveValue("08:00");
  await expect(degree(page, "Daytime")).toHaveValue("72");
  const rows = editor(page).locator(".point");
  await expect(rows.first().locator(".power-key")).toHaveText("On");
  await expect(rows.nth(4).locator(".power-key")).toHaveText("Off");
  await expect(rows.locator(".power-key")).toHaveCount(2);
});

test("removing an incomplete time sorts the remaining points", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("custom");
  await openCurve(page, "Sam");
  await timeInput(page, "Snooze").fill("");
  await timeInput(page, "Wind down").fill("15:00");
  await expect(action(page, "Save")).toBeDisabled();
  await action(page, "Remove Snooze").click();
  await expect(editor(page).getByRole("slider").last()).toHaveAccessibleName(
    "Wind down schedule point",
  );
  await expect(action(page, "Save")).toBeEnabled();
});

test("copies custom points safely and preserves source degrees on a name and time edit", async ({
  page,
}) => {
  const label = 'Quiet <b> & "cool"';
  await openCurve(page);
  await action(page, "Add point").click();
  await renamePoint(page, "Point 1", label);
  await action(page, "Raise " + label + " temperature").click();
  await action(page, "Save").click();
  await expect(editor(page).locator(".point b, .knot b")).toHaveCount(0);
  const [save] = await published(page);
  expect(save.data.points[2]).toEqual({
    name: label,
    time: "02:45",
    temperature: 67,
  });
  await action(page, "Sam").click();
  await action(page, "Copy from Alex").click();
  await expect(pointName(page, label)).toHaveValue(label);
  await action(page, "Save").click();
  expect((await published(page))[1].data.points).toEqual(save.data.points);
  await action(page, "Close schedule").click();
  await page.locator("#unit").selectOption("°C");
  await openCurve(page, "Sam");
  // 66°F and 67°F both display as 19°C. Moving the point must preserve
  // its original target, not that of the fixed point it moved across.
  await expect(degree(page, label)).toHaveValue("19");
  await renamePoint(page, label, "Breeze");
  await timeInput(page, "Breeze").fill("23:55");
  await action(page, "Save").click();
  const changed = (await published(page))[2].data;
  expect(changed.unit).toBe("°F");
  expect(changed.points[1]).toEqual({
    name: "Breeze",
    time: "23:55",
    temperature: 67,
  });
  expect(changed.points[2]).toEqual({ time: "01:00", temperature: 66 });
  await action(page, "Alex").click();
  await expect(timeInput(page, label)).toHaveValue("02:45");
});

test("switches a saved gradual schedule to point times only after saving", async ({
  page,
}) => {
  await loadLegacyGradual(page);
  const original = await page.evaluate(
    () => hass.states[ids.left_curve_phase].attributes.curve,
  );
  await openCurve(page);
  const convert = action(page, "Use point times");
  const path = editor(page).locator(".plot .line");
  await expect(path).toHaveAttribute("d", /L.*L.*L/);
  await convert.click();
  await expect(convert).toBeHidden();
  await expect(path).toHaveAttribute("d", /H.*V/);
  await action(page, "Cancel").click();
  await expect(convert).toBeVisible();
  await expect(path).toHaveAttribute("d", /L.*L.*L/);
  expect(await published(page)).toEqual([]);

  await convert.click();
  await action(page, "Save").click();
  await expect(scheduleSwitch(page)).toBeChecked();
  expect(await published(page)).toMatchObject([
    {
      service: "save_curve",
      data: { mode: "steps", unit: original.unit, points: original.points },
    },
  ]);
  await action(page, "Close schedule").click();
  await expect(action(page, "Alex schedule")).toHaveText("66° at 1 AM");
  await openCurve(page);
  await expect(convert).toBeHidden();
  await expect(path).toHaveAttribute("d", /H.*V/);
});

test("preserves a saved gradual curve on edit and copies its points as steps", async ({
  page,
}) => {
  await loadLegacyGradual(page);
  await openCurve(page);
  const path = editor(page).locator(".plot .line");
  await expect(path).toHaveAttribute("d", /L.*L.*L/);
  await expect(editor(page).locator("[data-shape]")).toHaveCount(0);
  await action(page, "Add point").click();
  await expect(degree(page, "Point 1")).toHaveValue("68");
  await timeInput(page, "Point 1").fill("00:30");
  await degree(page, "Point 1").fill("70");
  await action(page, "Save").click();
  const [saved] = await published(page);
  expect(saved.data.mode).toBe("gradual");
  await action(page, "Remove Point 1").click();
  await action(page, "Cancel").click();
  await expect(degree(page, "Point 1")).toHaveValue("70");
  await expect(path).toHaveAttribute("d", /L.*L.*L/);
  await action(page, "Close schedule").click();
  const target = zone(page).locator(".target");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("11:30 PM");
  await expect(target).toHaveText("69°F");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("12:30 AM");
  await expect(target).toHaveText("70°F");
  await openCurve(page, "Sam");
  await action(page, "Copy from Alex").click();
  await expect(path).toHaveAttribute("d", /H.*V/);
  await action(page, "Save").click();
  const copy = (await published(page))[1].data;
  expect(copy.mode).toBe("steps");
  expect(copy.points).toEqual(saved.data.points);
  await action(page, "Alex").click();
  await expect(path).toHaveAttribute("d", /L.*L.*L/);
});

for (const trigger of ["Leave bed", "Next change"]) {
  test(
    "keeps Daytime armed across a custom morning point via " + trigger,
    async ({ page }) => {
      await page.locator("#scenario").selectOption("daytime");
      await openCurve(page, "Sam");
      await action(page, "Add point").click();
      await renamePoint(page, "Point 1", "Snooze");
      await timeInput(page, "Snooze").fill("08:15");
      await degree(page, "Snooze").fill("76");
      await timeInput(page, "Daytime").fill("08:45");
      await degree(page, "Daytime").fill("73");
      await action(page, "Save").click();
      await action(page, "Close schedule").click();
      const summary = action(page, "Sam schedule");
      await expect(summary).toHaveText("76° at 8:15 AM");
      const target = zone(page, "right").locator(".target");
      const resume = action(page, "Resume Sam schedule");
      await action(page, "Lower Sam temperature").click();
      await expect(holdDuration(page, "Sam")).toHaveText("Until 8:15 AM");
      await expect(target).toHaveText("79°F");
      await action(page, trigger).click();
      await expect(resume).toBeHidden();
      if (trigger === "Next change") {
        await expect(target).toHaveText("76°F");
        await expect(summary).toHaveText("Off by 8:45 AM");
        await openCurve(page, "Sam");
        await expect(
          editor(page).locator(".point[aria-current=time] input[type=text]"),
        ).toHaveValue("Snooze");
        await action(page, "Close schedule").click();
        await action(page, "Next change").click();
        await expect(zone(page).locator(".target")).toHaveAttribute(
          "aria-pressed",
          "true",
        );
      } else {
        await expect(zone(page).locator(".target")).toHaveAttribute(
          "aria-pressed",
          "false",
        );
      }
      await expect(target).toHaveAttribute("aria-pressed", "false");
      await expect(target).toHaveText("73°F");
      await expect(summary).toHaveText("Starts at 10:45 PM");
      await action(page, "Next change").click();
      await expect(page.locator("#demo-time")).toHaveText(
        trigger === "Next change" ? "9:00 AM" : "10:30 PM",
      );
      await expect(target).toHaveAttribute("aria-pressed", "false");
      await expect(target).toHaveText("73°F");
    },
  );
}

test("a point after Daytime changes the saved target without powering the bed", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("daytime");
  await openCurve(page, "Sam");
  await action(page, "Add point").click();
  await renamePoint(page, "Point 1", "Afternoon");
  await timeInput(page, "Afternoon").fill("15:00");
  await degree(page, "Afternoon").fill("75");
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  const target = zone(page, "right").locator(".target");
  const next = action(page, "Next change");
  await next.click();
  await expect(page.locator("#demo-time")).toHaveText("9:00 AM");
  await expect(action(page, "Sam schedule")).toHaveText("75° at 3 PM");
  await expect(target).toHaveText("72°F");
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await next.click();
  await expect(page.locator("#demo-time")).toHaveText("3:00 PM");
  await expect(target).toHaveText("75°F");
  await expect(page.locator(".target[aria-pressed=false]")).toHaveCount(2);
  await expect(zone(page).locator(".target")).toHaveText("72°F");
  expect(
    await page.evaluate(() => hass.states[ids.right].attributes.target_status),
  ).toBe("saved");
  await expect(action(page, "Sam schedule")).toHaveText("Starts at 10:45 PM");
  await openCurve(page, "Sam");
  await expect(
    editor(page).locator(".point[aria-current=time] input[type=text]"),
  ).toHaveValue("Afternoon");
  await action(page, "Close schedule").click();
  await next.click();
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await next.click();
  await expect(page.locator("#demo-time")).toHaveText("10:45 PM");
  await expect(target).toHaveAttribute("aria-pressed", "true");
  await expect(target).toHaveText("78°F");
  expect((await published(page)).map((c) => c.service)).toEqual(["save_curve"]);
});

for (const trigger of ["Leave bed", "Next change"]) {
  test(
    "a manual change after Wake-up still turns off at Daytime via " + trigger,
    async ({ page }) => {
      await page.locator("#scenario").selectOption("daytime");
      const target = zone(page).locator(".target");
      const resume = action(page, "Resume Alex schedule");
      await action(page, "Raise Alex temperature").click();
      await expect(holdDuration(page, "Alex")).toHaveText(
        "Until empty or 9 AM",
      );
      await expect(resume).toHaveAccessibleDescription(/9 AM/);
      await expect(target).toHaveText("75°F");
      await expect(action(page, "Sam schedule")).toHaveText("Off by 9 AM");
      await action(page, trigger).click();
      await expect(page.locator("#demo-time")).toHaveText(
        trigger === "Leave bed" ? "7:30 AM" : "9:00 AM",
      );
      await expect(resume).toBeHidden();
      await expect(page.locator(".target[aria-pressed=false]")).toHaveCount(2);
      await expect(target).toHaveText("72°F");
      await expect(action(page, "Alex schedule")).toHaveText(
        "Starts at 10:30 PM",
      );
      expect((await published(page)).map((call) => call.service)).toEqual([
        "set_temperature",
      ]);
    },
  );
}

for (const powered of [true, false]) {
  test(
    "resuming afternoon targets keeps the side " + (powered ? "on" : "off"),
    async ({ page }) => {
      await page.clock.install();
      await page.locator("#scenario").selectOption("afternoon");
      const next = action(page, "Next change");
      const target = zone(page, "right").locator(".target");
      const resume = action(page, "Resume Sam schedule");
      const check = async (temperature) => {
        await expect(target).toHaveText(temperature + "°F");
        await expect(target).toHaveAttribute("aria-pressed", String(powered));
        await expect(zone(page).locator(".target")).toHaveAttribute(
          "aria-pressed",
          "false",
        );
      };
      const adjust = async (until) => {
        await action(page, "Raise Sam temperature").click();
        await page.clock.fastForward(450);
        await expect(holdDuration(page, "Sam")).toHaveText("Until " + until);
        await expect(resume).toBeEnabled();
      };
      await next.click();
      await expect(page.locator("#demo-time")).toHaveText("9:00 AM");
      if (powered) await target.click();

      await adjust("3 PM");
      await check(73);
      await resume.click();
      await check(72);
      await expect(action(page, "Sam schedule")).toHaveText("70° at 3 PM");

      await adjust("3 PM");
      await next.click();
      await expect(page.locator("#demo-time")).toHaveText("3:00 PM");
      await expect(resume).toBeHidden();
      await check(70);
      await adjust("10:45 PM");
      await check(71);
      await resume.click();
      await check(70);
      await expect(resume).toBeHidden();
      expect((await published(page)).map((call) => call.service)).toEqual([
        ...(powered ? ["turn_on"] : []),
        "set_temperature",
        "resume_curve",
        "set_temperature",
        "set_temperature",
        "resume_curve",
      ]);
    },
  );
}

test("keeps Daytime required and editable on both sides", async ({ page }) => {
  await loadLegacyGradual(page);
  await openCurve(page);
  const dialog = editor(page);
  const time = timeInput(page, "Daytime");
  const temp = degree(page, "Daytime");
  for (const name of ["Sam", "Alex"]) {
    await action(page, name).click();
    await expect(dialog.getByRole("slider")).toHaveCount(5);
    await expect(dialog.getByText(/^(add|remove) daytime$/i)).toHaveCount(0);
    await expect(time).toHaveValue("09:00");
    await expect(temp).toHaveValue("72");
    await expect(scheduleSwitch(page)).toBeChecked();
  }
  expect(await published(page)).toEqual([]);
  await expect(time).toHaveAccessibleDescription(
    /whole bed is empty after Wake-up/,
  );
  await expect(
    dialog.locator("[data-phase=daytime] .point-name small"),
  ).toHaveText("When empty or by");
  await expect(dialog.getByText("Next start", { exact: true })).toHaveCount(0);
  await expect(temp).toHaveAccessibleDescription(/Saved for the next start/);
  const keys = dialog.locator(".point .power-key");
  await expect(keys).toHaveText(["On", "Off"]);
  const colors = await keys.evaluateAll((els) =>
    els.map((el) => getComputedStyle(el).color),
  );
  expect(colors[0]).not.toBe(colors[1]);
  for (const [i, phase] of ["bedtime", "daytime"].entries()) {
    await expect(
      dialog.locator(`.point[data-phase=${phase}] strong`),
    ).toHaveCSS("color", colors[i]);
    await expect(dialog.locator(`.knot[data-phase=${phase}]`)).toHaveCSS(
      "color",
      colors[i],
    );
  }
  for (const value of ["", "07:00", "06:59", "22:30", "23:45"]) {
    await time.fill(value);
    await expect(time).toHaveAttribute("aria-invalid", "true");
    await expect(action(page, "Save")).toBeDisabled();
  }
  await time.fill("09:45");
  for (const value of ["", "49", "71.5", "114"]) {
    await temp.fill(value);
    await expect(temp).toHaveAttribute("aria-invalid", "true");
    await expect(action(page, "Save")).toBeDisabled();
  }
  await temp.fill("68");
  const dot = dialog.getByRole("slider", { name: "Daytime schedule point" });
  await dot.press("ArrowUp");
  await action(page, "Raise Daytime temperature").click();
  await expect(degree(page, "Daytime")).toHaveValue("70");
  await expect(dialog.locator(".plot .line")).toHaveAttribute("d", /L.*L.*L/);
  await expect(dialog.locator(".daytime-line")).toHaveAttribute(
    "d",
    /^M\d+ \d+H\d+V\d+$/,
  );
  await action(page, "Save").click();
  await expect(scheduleSwitch(page)).toBeChecked();
  const saved = (await published(page))[0].data.points;
  expect(saved).toHaveLength(5);
  expect(saved[4]).toEqual({ time: "09:45", temperature: 70 });
  await action(page, "Close schedule").click();
  await openCurve(page);
  await expect(time).toHaveValue("09:45");
  await expect(temp).toHaveValue("70");
  await action(page, "Sam").click();
  await expect(time).toHaveValue("09:00");
  await expect(temp).toHaveValue("72");
  expect(await published(page)).toHaveLength(1);
});

test("opens the extra points preview and highlights the correct point when names repeat", async ({
  page,
}) => {
  await page.goto("about:blank");
  await page.goto(demo.href + "#custom");
  await openCurve(page, "Sam");
  await expect(timeInput(page, "Snooze")).toHaveValue("08:15");
  await renamePoint(page, "Wind down", "Snooze");
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  await action(page, "Next change").click();
  await openCurve(page, "Sam");
  const live = editor(page).locator(".point[aria-current=time]");
  await expect(live).toHaveCount(1);
  await expect(live.locator("input[type=time]")).toHaveValue("23:45");
  await expect(live.locator("input[type=text]")).toHaveValue("Snooze");
});

test("opens the Daytime preview with both curve buttons on first load", async ({
  page,
}) => {
  await page.goto("about:blank");
  await page.goto(demo.href + "#daytime");
  await expect(action(page, "Alex schedule")).toHaveText("Off by 9 AM");
  await expect(action(page, "Sam schedule")).toHaveText("Off by 9 AM");
  await expect(action(page, "Leave bed")).toBeVisible();
});

for (const trigger of ["Leave bed", "Next change"]) {
  test(
    "turns both scheduled sides off and saves their next targets via " +
      trigger,
    async ({ page }) => {
      const plan = action(page, "Sam schedule");
      const target = zone(page, "right").locator(".target");
      await expect(action(page, "Leave bed")).toBeHidden();
      if (trigger === "Leave bed") {
        await page.locator("#scenario").selectOption("daytime");
      } else {
        for (let i = 0; i < 6; i++) await action(page, "Next change").click();
      }
      await expect(target).toHaveText("80°F");
      await expect(zone(page).locator(".target")).toHaveText("74°F");
      await expect(plan).toHaveText("Off by 9 AM");
      await openCurve(page, "Sam");
      await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
        "Turns off when empty or by 9 AM",
      );
      const current = editor(page).locator(".point[aria-current=time] strong");
      await expect(current).toHaveText("Wake-up");
      await action(page, "Close schedule").click();
      await action(page, trigger).click();
      await expect(action(page, "Leave bed")).toBeHidden();
      await expect(target).toHaveText("72°F");
      await expect(zone(page).locator(".target")).toHaveText("72°F");
      await expect(page.locator(".target[aria-pressed=false]")).toHaveCount(2);
      expect(
        await page.evaluate(() =>
          ["left", "right"].map(
            (s) => hass.states[ids[s]].attributes.target_status,
          ),
        ),
      ).toEqual(["saved", "saved"]);
      await expect(plan).toHaveText("Starts at 10:45 PM");
      await openCurve(page, "Sam");
      await expect(current).toHaveText("Daytime");
      await action(page, "Close schedule").click();
      expect(await published(page)).toEqual([]);
      if (trigger === "Leave bed") {
        await target.click();
        await expect(target).toHaveAttribute("aria-pressed", "true");
        await expect(target).toHaveText("72°F");
        await expect(zone(page).locator(".target")).toHaveAttribute(
          "aria-pressed",
          "false",
        );
      } else {
        await action(page, "Next change").click();
        await expect(page.locator("#demo-time")).toHaveText("10:30 PM");
        await expect(zone(page).locator(".target")).toHaveText("68°F");
        await expect(zone(page).locator(".target")).toHaveAttribute(
          "aria-pressed",
          "true",
        );
        await expect(target).toHaveAttribute("aria-pressed", "false");
      }
    },
  );
}

test("keeps the schedule lines unfilled while editing", async ({ page }) => {
  await openCurve(page);
  const plot = editor(page).locator(".plot");
  const checkLines = async () => {
    expect(
      await plot.evaluate(
        (el) => getComputedStyle(el, "::before").backgroundImage,
      ),
    ).toBe("none");
    expect(
      await plot
        .locator("svg path")
        .evaluateAll((paths) =>
          paths.map((path) => getComputedStyle(path).fill),
        ),
    ).toEqual(["none", "none"]);
    await expect(nowLine(page)).toBeVisible();
  };
  await checkLines();
  await action(page, "Raise Early night temperature").click();
  await expect(degree(page, "Early night")).toHaveValue("67");
  await timeInput(page, "Bedtime").fill("19:30");
  await checkLines();
  await action(page, "Cancel").click();
  await checkLines();
  expect(await published(page)).toEqual([]);
});

const nowLine = (page) => editor(page).locator(".plot .now-line");
const knot = (page, name) =>
  editor(page).getByRole("slider", {
    name: name + " schedule point",
    exact: true,
  });
const centerX = async (element) => {
  const { x, width } = await element.boundingBox();
  return x + width / 2;
};
const expectNowBetween = async (page, from, to, fraction) => {
  const line = nowLine(page);
  await expect(line).toBeVisible();
  const [start, end, now] = await Promise.all([
    centerX(knot(page, from)),
    centerX(knot(page, to)),
    centerX(line),
  ]);
  expect(Math.abs(now - (start + (end - start) * fraction))).toBeLessThan(1);
};

test("the current-time line follows the demo clock and unsaved point spacing", async ({
  page,
}) => {
  await openCurve(page);
  const line = nowLine(page);
  // At 11 PM Alex is 30 minutes into the 10:30 PM to 1 AM interval.
  await expectNowBetween(page, "Bedtime", "Early night", 30 / 150);
  const box = await line.boundingBox();
  expect(box.height).toBeGreaterThan(box.width);
  await timeInput(page, "Early night").fill("23:01");
  await expectNowBetween(page, "Bedtime", "Early night", 30 / 31);
  await action(page, "Cancel").click();
  await expectNowBetween(page, "Bedtime", "Early night", 30 / 150);
  await action(page, "Close schedule").click();
  await action(page, "Next change").click();
  await openCurve(page);
  await expectNowBetween(page, "Early night", "Late night", 0);
  expect(await published(page)).toEqual([]);
});

test("the current-time line follows each side past Daytime", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("holds");
  await openCurve(page, "Sam");
  // At 1 PM only Sam has a later afternoon point.
  await expectNowBetween(page, "Daytime", "Afternoon", 4 / 6);
  await action(page, "Alex").click();
  const plot = await editor(page).locator(".plot").boundingBox();
  const now = await centerX(nowLine(page));
  expect(now).toBeGreaterThan(await centerX(knot(page, "Daytime")));
  expect(now).toBeLessThanOrEqual(plot.x + plot.width);
  expect(await published(page)).toEqual([]);
});

test("the current-time line and dialog tint follow Home Assistant time without fresh telemetry", async ({
  page,
}) => {
  // 11:59:30 PM in Tokyo. Opening partway through the minute must not delay the tick.
  await page.clock.install({ time: new Date("2026-01-02T14:59:30Z") });
  await useHassZone(page, "Asia/Tokyo");
  await openCurve(page);
  await timeInput(page, "Bedtime").fill("23:58");
  await timeInput(page, "Early night").fill("00:02");
  await expectNowBetween(page, "Bedtime", "Early night", 1 / 4);
  await page.clock.fastForward(31_000);
  await expectNowBetween(page, "Bedtime", "Early night", 1 / 2);
  const dialog = editor(page);
  const midnight = await dialog.evaluate(
    (el) => getComputedStyle(el).backgroundImage,
  );
  await page.clock.fastForward(7 * 60 * 60 * 1000);
  await expect(dialog).not.toHaveCSS("background-image", midnight);
  await useHassZone(page, "Europe/Helsinki");
  await expect(dialog).toHaveCSS("background-image", midnight);
  await expectNowBetween(page, "Bedtime", "Early night", 1 / 2);
  expect(await published(page)).toEqual([]);
});

test("tracks the current phase across reports and separates closely spaced handles", async ({
  page,
}) => {
  await openCurve(page);
  const dialog = editor(page);
  const current = dialog.locator('.point[aria-current="time"] strong');
  const first = dialog.getByRole("slider").first();
  await expect(current).toHaveText("Bedtime");
  await expect(first).toHaveAttribute("aria-current", "time");
  await page.evaluate(() => update("humidity", "54"));
  expect(await first.getAttribute("data-below")).toBeNull();
  await action(page, "Close schedule").click();
  await action(page, "Next change").click();
  await openCurve(page);
  await expect(current).toHaveText("Early night");
  await timeInput(page, "Early night").fill("22:31");
  await timeInput(page, "Late night").fill("22:32");
  await expect(current).toHaveCount(0);
  const boxes = await dialog
    .getByRole("slider")
    .evaluateAll((els) => els.map((el) => el.getBoundingClientRect()));
  for (let i = 1; i < boxes.length; i++)
    expect(boxes[i].left).toBeGreaterThanOrEqual(boxes[i - 1].right);
});

test("edits by dragging or keyboard, with a stable layout and cancel", async ({
  page,
}) => {
  await openCurve(page);
  const point = editor(page).getByRole("slider", {
    name: "Early night schedule point",
  });
  const box = await point.boundingBox();
  const otherPoint = editor(page).getByRole("slider", {
    name: "Late night schedule point",
  });
  const other = await otherPoint.boundingBox();
  const before = await action(
    page,
    "Raise Early night temperature",
  ).boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  // Line the low point up with Late night's 69 degrees. The rest of the
  // graph should stay still under the pointer until the gesture finishes.
  await page.mouse.move(box.x + box.width / 2, other.y + other.height / 2, {
    steps: 5,
  });
  expect(Math.abs((await point.boundingBox()).y - other.y)).toBeLessThan(2);
  expect((await otherPoint.boundingBox()).y).toBe(other.y);
  await page.mouse.up();
  await expect(point).toHaveAttribute("aria-valuenow", "69");
  await expect(degree(page, "Early night")).toHaveValue("69");
  const after = await action(
    page,
    "Raise Early night temperature",
  ).boundingBox();
  expect(Math.abs(before.y - after.y)).toBeLessThan(2);
  await point.press("ArrowDown");
  await expect(degree(page, "Early night")).toHaveValue("68");
  await point.press("Home");
  await expect(action(page, "Lower Early night temperature")).toBeDisabled();
  await expect(action(page, "Lower Late night temperature")).toBeEnabled();
  await expect(degree(page, "Late night")).toHaveValue("69");
  await action(page, "Cancel").click();
  await expect(degree(page, "Early night")).toHaveValue("66");
  expect(await published(page)).toEqual([]);
});

test("offers a changed current target separately from saving it", async ({
  page,
}) => {
  await openCurve(page);
  await action(page, "Raise Bedtime temperature").click();
  await action(page, "Save").click();
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  const use = action(page, "Use 69° now");
  await expect(use).toBeVisible();
  await use.click();
  await expect(zone(page).locator(".target")).toHaveText("69°F");
  await expect(use).toBeHidden();
  expect((await published(page)).map((c) => c.service)).toEqual([
    "save_curve",
    "resume_curve",
  ]);
});

test("slides the selector and switch without restarting on fresh reports", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.setViewportSize({ width: 412, height: 848 });
  await page.locator("#scenario").selectOption("custom");
  await openCurve(page, "Sam");
  const tabs = editor(page).locator(".sides");
  const top = (await tabs.boundingBox()).y;
  for (const [part, target] of [
    [".sides", "[data-choose=left]"],
    [".schedule-heading .follow", null],
  ]) {
    // Seek the real transition so the test does not depend on frame rate.
    const [start, middle, end, uninterrupted] = await editor(page)
      .locator(part)
      .evaluate((control, target) => {
        const position = () => {
          const { transform } = getComputedStyle(
            control,
            target ? "::before" : "::after",
          );
          return transform === "none" ? 0 : new DOMMatrix(transform).m41;
        };
        const slide = () =>
          control
            .getAnimations({ subtree: true })
            .find((a) => a.transitionProperty === "transform");
        const start = position();
        (target ? control.querySelector(target) : control).click();
        const motion = slide();
        motion.pause();
        motion.currentTime = motion.effect.getTiming().duration / 3;
        const middle = position();
        update("humidity", "47");
        const uninterrupted = slide() === motion;
        motion.finish();
        return [start, middle, position(), uninterrupted];
      }, target);
    expect(middle).toBeGreaterThan(Math.min(start, end));
    expect(middle).toBeLessThan(Math.max(start, end));
    expect(uninterrupted).toBe(true);
    // Sam has two more points than Alex. Changing sides keeps the tabs still.
    expect((await tabs.boundingBox()).y).toBe(top);
  }
  await expect(scheduleSwitch(page)).not.toBeChecked();
  await expect(scheduleSwitch(page)).toHaveAccessibleName("Schedule for Alex");
});

test("respects reduced motion on switches, selectors and manual overrides", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const animations = (part) =>
    part.evaluate((el) => el.getAnimations({ subtree: true }).length);
  await action(page, "Raise Sam temperature").click();
  const duration = holdDuration(page, "Sam");
  await expect(duration).toHaveText("Until 1:30 AM");
  await duration.click();
  await expect(duration).toHaveAttribute("aria-pressed", "true");
  expect(await animations(page.locator(".plans"))).toBe(0);
  await duration.click();
  await expect(duration).toHaveAttribute("aria-pressed", "false");
  expect(await animations(page.locator(".plans"))).toBe(0);
  await action(page, "Bed settings").click();
  await expect(quietMode(page)).toBeChecked();
  await quietMode(page).click();
  await expect(quietMode(page)).not.toBeChecked();
  expect(await animations(bedSettings(page))).toBe(0);
  await action(page, "Close bed settings").click();
  await openCurve(page, "Sam");
  await expect(bedSettings(page)).toBeHidden();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Until 1:30 AM",
  );
  await action(page, "Alex").click();
  await scheduleSwitch(page).click();
  await expect(scheduleSwitch(page)).not.toBeChecked();
  expect(await animations(editor(page))).toBe(0);
});

test("puts the selected side’s schedule switch above the graph and keeps edits separate", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 600 });
  await page.locator("#scenario").selectOption("custom");
  await openCurve(page, "Sam");
  const toggle = scheduleSwitch(page);
  await expect(toggle).toHaveCount(1);
  await expect(toggle).toBeInViewport();
  await expect(toggle).toHaveAccessibleName("Schedule for Sam");
  await expect(toggle).toBeChecked();
  await expect(toggle).toHaveAccessibleDescription("76° at 11:45 PM");
  const [tab, control, chart] = await Promise.all(
    [action(page, "Sam"), toggle, editor(page).locator(".chart")].map((el) =>
      el.boundingBox(),
    ),
  );
  expect(control.y).toBeGreaterThan(tab.y + tab.height);
  expect(control.y + control.height).toBeLessThanOrEqual(chart.y);
  await action(page, "Raise Wind down temperature").click();
  await toggle.click();
  await expect(toggle).not.toBeChecked();
  await expect(toggle).toBeDisabled();
  await expect(toggle).toHaveAccessibleDescription("Save before turning on");
  await expect(degree(page, "Wind down")).toHaveValue("77");
  await action(page, "Save").click();
  await expect(toggle).toBeInViewport();
  await expect(toggle).toBeEnabled();
  await expect(toggle).not.toBeChecked();
  await expect(toggle).toHaveAccessibleDescription("Off");
  await expect(page.locator("[data-resume=right]")).toBeHidden();
  await action(page, "Alex").click();
  await expect(toggle).toHaveAccessibleName("Schedule for Alex");
  await expect(toggle).toBeChecked();
  await action(page, "Sam").click();
  await expect(toggle).not.toBeChecked();
  await expect(degree(page, "Wind down")).toHaveValue("77");
  expect(
    (await published(page)).map(({ service, data }) => [
      service,
      data.entity_id,
    ]),
  ).toEqual([
    ["turn_off", "switch.demo_right_follow_curve"],
    ["save_curve", "switch.demo_right_follow_curve"],
  ]);
});

test("keeps a rejected schedule change next to its switch and lets the user retry", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 600 });
  await page.locator("#scenario").selectOption("custom");
  await openCurve(page, "Sam");
  const toggle = scheduleSwitch(page);
  await page.evaluate(() => {
    const original = hass.callService.bind(hass);
    let reject = true;
    hass = {
      ...hass,
      callService: async (...args) => {
        if (reject) {
          reject = false;
          throw new Error("Could not turn off the schedule.");
        }
        return original(...args);
      },
    };
    card.hass = hass;
  });
  await toggle.click();
  await expect(toggle).toBeChecked();
  await expect(toggle).toHaveAccessibleDescription(
    "Could not turn off the schedule.",
  );
  await expect(
    editor(page).getByText("Could not turn off the schedule."),
  ).toBeInViewport();
  await expect(toggle).toBeEnabled();
  await toggle.click();
  await expect(toggle).not.toBeChecked();
  await expect(toggle).toHaveAccessibleDescription("Off");
  await expect(editor(page)).not.toContainText("Could not turn off");
});

test("reflects external schedule toggles while the editor is open", async ({
  page,
}) => {
  await openCurve(page);
  const toggle = scheduleSwitch(page);
  await expect(toggle).toBeChecked();
  await page.evaluate(() => {
    update("left_follow_curve", "off");
    update("left_curve_phase", "none", {
      status: "off",
      active: false,
      next_at: null,
    });
  });
  await expect(toggle).not.toBeChecked();
  await expect(toggle).toHaveAccessibleDescription("Off");
  await expect(page.locator("[data-resume=left]")).toBeHidden();
  await page.evaluate(() => {
    update("left_follow_curve", "on");
    update("left_curve_phase", "bedtime", {
      status: "following",
      active: true,
      next_temperature: 18.89,
      next_at: "2026-01-02T01:00:00.000Z",
    });
  });
  await expect(toggle).toBeChecked();
  await expect(toggle).toHaveAccessibleDescription("66° at 1 AM");
  await expect(
    editor(page).getByRole("button", { name: /Hold|Skip tonight/ }),
  ).toHaveCount(0);
  await action(page, "Close schedule").click();
  await expect(action(page, "Resume Alex schedule")).toBeHidden();
  await page.evaluate(() =>
    update("left_curve_phase", "bedtime", {
      status: "hold",
      hold_until_cancelled: false,
      next_at: "2026-01-02T01:00:00.000Z",
    }),
  );
  await expect(action(page, "Alex schedule").locator(".mini")).toBeVisible();
  const duration = holdDuration(page, "Alex");
  await expect(duration).toHaveText("Until 1 AM");
  await expect(duration).toHaveAttribute("aria-pressed", "false");
  await page.evaluate(() =>
    update("left_curve_phase", "bedtime", {
      hold_until_cancelled: true,
      next_at: null,
    }),
  );
  await expect(duration).toHaveAttribute("aria-pressed", "true");
  await expect(duration).toHaveText("Until I cancel");
  await page.evaluate(() =>
    update("left_curve_phase", "bedtime", {
      status: "following",
      hold_until_cancelled: false,
      next_at: "2026-01-02T01:00:00.000Z",
    }),
  );
  await expect(duration).toBeHidden();
  await expect(action(page, "Alex schedule")).toHaveText("66° at 1 AM");
  await expect(action(page, "Resume Alex schedule")).toBeHidden();
  expect(await published(page)).toEqual([]);
});

test("saves a new schedule without activating it or changing power", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("new");
  await openCurve(page, "Sam");
  await expect(action(page, "Copy from Alex")).toBeHidden();
  await expect(timeInput(page, "Daytime")).toHaveValue("09:00");
  await expect(degree(page, "Daytime")).toHaveValue("78");
  await action(page, "Lower Daytime temperature").click();
  await expect(editor(page).locator(".plot .line")).toHaveAttribute(
    "stroke",
    "#b4c4ff",
  );
  await expect(scheduleSwitch(page)).toBeVisible();
  await expect(scheduleSwitch(page)).toBeDisabled();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Save before turning on",
  );
  const temp = degree(page, "Bedtime");
  await expect(temp).toHaveValue("78");
  await temp.fill("49");
  await expect(action(page, "Save")).toBeDisabled();
  await temp.fill("72.5");
  await expect(action(page, "Save")).toBeDisabled();
  await temp.fill("75");
  await action(page, "Save").click();
  await expect(scheduleSwitch(page)).not.toBeChecked();
  await expect(zone(page, "right").locator(".target")).toHaveText("78°F");
  await scheduleSwitch(page).click();
  await expect(scheduleSwitch(page)).toBeChecked();
  await expect(zone(page, "right").locator(".target")).toHaveText("75°F");
  await scheduleSwitch(page).click();
  await expect(zone(page, "right").locator(".target")).toHaveText("75°F");
  await action(page, "Close schedule").click();
  const empty = action(page, "Alex schedule");
  const disabled = action(page, "Sam schedule");
  await expect(empty).toHaveText("Schedule");
  await expect(empty).toHaveAccessibleDescription("Set up a schedule");
  await expect(disabled).toHaveText("Schedule");
  await expect(disabled).toHaveAccessibleDescription("Schedule off");
  expect((await published(page)).map((c) => c.service)).toEqual([
    "save_curve",
    "turn_on",
    "turn_off",
  ]);
});

test("copies a saved curve directly and edits one bedtime across midnight", async ({
  page,
}) => {
  await openCurve(page);
  await action(page, "Copy from Sam").click();
  await expect(degree(page, "Bedtime")).toHaveValue("78");
  await expect(timeInput(page, "Late night")).toHaveValue("05:00");
  await action(page, "Cancel").click();
  await expect(degree(page, "Bedtime")).toHaveValue("68");
  await expect(timeInput(page, "Late night")).toHaveValue("04:30");
  expect(await published(page)).toEqual([]);

  await action(page, "Copy from Sam").click();
  await timeInput(page, "Bedtime").fill("00:05");
  await action(page, "Lower Bedtime temperature").click();
  await action(page, "Save").click();
  const calls = await published(page);
  expect(calls).toHaveLength(1);
  expect(calls[0].data.points).toEqual([
    { time: "00:05", temperature: 77 },
    { time: "01:30", temperature: 74 },
    { time: "05:00", temperature: 76 },
    { time: "07:30", temperature: 80 },
    { time: "09:00", temperature: 72 },
  ]);
  await action(page, "Sam").click();
  await expect(timeInput(page, "Bedtime")).toHaveValue("22:45");
  await expect(degree(page, "Bedtime")).toHaveValue("78");
  await action(page, "Copy from Alex").click();
  await expect(timeInput(page, "Bedtime")).toHaveValue("00:05");
  await expect(degree(page, "Bedtime")).toHaveValue("77");
  expect(await published(page)).toHaveLength(1);
});

test("confirms before copying over an unsaved point", async ({ page }) => {
  await openCurve(page);
  await action(page, "Raise Early night temperature").click();
  await action(page, "Copy from Sam").click();
  await action(page, "Keep editing").click();
  await expect(degree(page, "Early night")).toHaveValue("67");
  await expect(timeInput(page, "Early night")).toHaveValue("01:00");
  await action(page, "Copy from Sam").click();
  await action(page, "Discard").click();
  await expect(degree(page, "Early night")).toHaveValue("74");
  await expect(timeInput(page, "Early night")).toHaveValue("01:30");
  await expect(action(page, "Save")).toBeEnabled();
  expect(await published(page)).toEqual([]);
});

test("does not lose drafts on telemetry, side changes or accidental dismissal", async ({
  page,
}) => {
  await openCurve(page);
  await degree(page, "Late night").fill("70");
  await page.evaluate(() => update("humidity", "52"));
  await expect(degree(page, "Late night")).toHaveValue("70");
  await action(page, "Sam").click();
  await expect(action(page, "Discard")).toBeVisible();
  await action(page, "Keep editing").click();
  await expect(degree(page, "Late night")).toHaveValue("70");
  await page.keyboard.press("Escape");
  await action(page, "Discard").click();
  await expect(editor(page)).toBeHidden();
  await openCurve(page);
  await expect(degree(page, "Late night")).toHaveValue("69");
  await action(page, "Raise Late night temperature").click();
  await page.evaluate(() =>
    update("left_curve_phase", "bedtime", { revision: 4 }),
  );
  await expect(editor(page)).toContainText("changed on another screen");
  await expect(action(page, "Save")).toBeDisabled();
  await action(page, "Load saved schedule").click();
  await expect(degree(page, "Late night")).toHaveValue("69");
  expect(await published(page)).toEqual([]);
});

test("keeps edit, duration and resume separate on narrow cards", async ({
  page,
}) => {
  await page.goto("about:blank");
  await page.goto(demo.href + "#holds");
  const sam = holdDuration(page, "Sam");
  const alex = holdDuration(page, "Alex");
  await expect(sam).toHaveText("Until 3 PM");
  await expect(alex).toHaveText("Until I cancel");
  await expect(page.locator("[data-duration] svg")).toHaveCount(0);
  for (const width of [265, 320, 360, 390, 420]) {
    await page.setViewportSize({ width, height: 740 });
    for (const name of ["Sam", "Alex"]) {
      const edit = action(page, name + " schedule");
      const duration = holdDuration(page, name);
      const close = action(page, "Resume " + name + " schedule");
      await expect(edit.locator(".mini")).toBeVisible();
      await expect(edit).toHaveText(width === 265 ? "Edit" : "", {
        useInnerText: true,
      });
      // Firefox rounds the corners independently in Playwright's boundingBox.
      // Use the browser's CSS box to measure 44px targets at fractional positions.
      const [editRect, durationRect, closeRect] = await Promise.all(
        [edit, duration, close].map((button) =>
          button.evaluate((el) => el.getBoundingClientRect().toJSON()),
        ),
      );
      for (const box of [editRect, durationRect, closeRect]) {
        expect(box.width).toBeGreaterThanOrEqual(44);
        expect(box.height).toBeGreaterThanOrEqual(44);
        expect(box.left).toBeGreaterThanOrEqual(0);
        expect(box.right).toBeLessThanOrEqual(width);
      }
      if (width === 265) {
        expect(editRect.bottom).toBeLessThanOrEqual(
          Math.min(durationRect.top, closeRect.top) + 1,
        );
      } else {
        expect(editRect.right).toBeLessThanOrEqual(durationRect.left + 1);
      }
      expect(durationRect.right).toBeLessThanOrEqual(closeRect.left + 1);
      const lineCount = await duration.locator(".until").evaluate((el) => {
        const style = getComputedStyle(el);
        return Math.round(
          el.getBoundingClientRect().height / parseFloat(style.lineHeight),
        );
      });
      expect(lineCount).toBeLessThanOrEqual(2);
    }
  }
  expect(await published(page)).toEqual([]);
});

test("splits the hold duration and resume actions on the adjusted side", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 760 });
  const duration = holdDuration(page, "Sam");
  const resume = action(page, "Resume Sam schedule");
  const schedule = action(page, "Sam schedule");
  const target = zone(page, "right").locator(".target");
  await expect(duration).toBeHidden();
  await expect(resume).toBeHidden();
  await action(page, "Raise Sam temperature").press("Space");
  await expect(duration).toHaveText("Until 1:30 AM");
  await expect(duration).toHaveAttribute("data-duration", "right");
  await expect(duration).toHaveAttribute("aria-pressed", "false");
  await expect(schedule).toHaveAttribute("data-plan", "right");
  await expect(schedule).toHaveAttribute("aria-controls", "schedule-editor");
  await expect(schedule.locator(".mini")).toBeVisible();
  await expect(resume).toHaveAttribute("data-resume", "right");
  await expect(resume).toHaveAccessibleDescription(/1:30 AM/);
  await expect(resume).toHaveText("");
  await expect(resume.locator("svg")).toBeVisible();
  const [label, close] = await Promise.all([
    duration.boundingBox(),
    resume.boundingBox(),
  ]);
  expect(label.x + label.width).toBeLessThanOrEqual(close.x + 1);
  expect(close.x + close.width).toBeLessThanOrEqual(320);
  await duration.press("Space");
  await expect(duration).toHaveAttribute("aria-pressed", "true");
  await expect(duration).toHaveText("Until I cancel");
  await expect(target).toHaveText("79°F");
  await expect(target).toHaveAttribute("aria-pressed", "true");
  await expect(action(page, "Alex schedule")).toHaveText("66° at 1 AM");
  await expect(editor(page)).toBeHidden();
  await duration.click();
  await expect(duration).toHaveAttribute("aria-pressed", "false");
  await expect(duration).toHaveText("Until 1:30 AM");
  await expect(target).toHaveText("79°F");
  await expect(target).toHaveAttribute("aria-pressed", "true");
  await resume.click();
  await expect(editor(page)).toBeHidden();
  await expect(schedule).toHaveText("74° at 1:30 AM");
  await expect(duration).toBeHidden();
  await expect(resume).toBeHidden();
  await expect(target).toHaveText("78°F");
  expect(await published(page)).toEqual([
    {
      domain: "climate",
      service: "set_temperature",
      data: { entity_id: "climate.demo_right", temperature: 79 },
    },
    ...[true, false].map((until_cancelled) => ({
      domain: "orion_sleep_local",
      service: "hold_curve",
      data: { entity_id: "switch.demo_right_follow_curve", until_cancelled },
    })),
    {
      domain: "orion_sleep_local",
      service: "resume_curve",
      data: { entity_id: "switch.demo_right_follow_curve" },
    },
  ]);
});

test("older installations can edit a held schedule and resume without a duration toggle", async ({
  page,
}) => {
  await action(page, "Raise Alex temperature").click();
  await expect(holdDuration(page, "Alex")).toHaveText("Until 1 AM");
  await page.evaluate(() => {
    const id = ids.left_curve_phase;
    const { hold_until_cancelled, ...attributes } = hass.states[id].attributes;
    hass = {
      ...hass,
      states: { ...hass.states, [id]: { ...hass.states[id], attributes } },
    };
    card.hass = hass;
  });
  const resume = action(page, "Resume Alex schedule");
  await expect(holdDuration(page, "Alex")).toBeHidden();
  await expect(resume).toHaveText("Until 1 AM");
  const edit = action(page, "Alex schedule");
  await expect(edit).toHaveAttribute("aria-controls", "schedule-editor");
  await expect(edit.locator(".mini")).toBeVisible();
  const [editRect, resumeRect] = await Promise.all([
    edit.boundingBox(),
    resume.boundingBox(),
  ]);
  expect(editRect.x + editRect.width).toBeLessThanOrEqual(resumeRect.x + 1);
  await openCurve(page);
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription("Until 1 AM");
  await page.keyboard.press("Escape");
  await expect(edit).toBeFocused();
  await expect(resume).toHaveText("Until 1 AM");
  await resume.click({ position: { x: 12, y: 20 } });
  await expect(action(page, "Alex schedule")).toHaveText("66° at 1 AM");
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  expect((await published(page)).map((call) => call.service)).toEqual([
    "set_temperature",
    "resume_curve",
  ]);
});

test("a held temperature survives Daytime, an afternoon point and Bedtime without holding power", async ({
  page,
}) => {
  await page.clock.install();
  await page.locator("#scenario").selectOption("afternoon");
  // Keep Alex on the same clock so the simulation visits every point.
  await openCurve(page);
  await action(page, "Copy from Sam").click();
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  const duration = holdDuration(page, "Sam");
  const target = zone(page, "right").locator(".target");
  const next = action(page, "Next change");
  const check = async (time, temperature, on) => {
    await expect(page.locator("#demo-time")).toHaveText(time);
    await expect(duration).toHaveAttribute("aria-pressed", "true");
    await expect(duration).toHaveText("Until I cancel");
    await expect(target).toHaveAttribute("aria-pressed", String(on));
    await expect(target).toHaveText(temperature + "°F");
  };
  await action(page, "Raise Sam temperature").click();
  await page.clock.fastForward(450);
  await expect(duration).toHaveText("Until empty or 9 AM");
  await duration.click();
  await check("7:30 AM", 81, true);
  await next.click();
  await check("9:00 AM", 81, false);
  await action(page, "Lower Sam temperature").click();
  await page.clock.fastForward(450);
  await check("9:00 AM", 80, false);
  await next.click();
  await check("3:00 PM", 80, false);
  await expect(zone(page).locator(".target")).toHaveText("70°F");
  await next.click();
  await check("10:45 PM", 80, true);
  await action(page, "Resume Sam schedule").click();
  await expect(target).toHaveText("78°F");
  await expect(target).toHaveAttribute("aria-pressed", "true");
  await expect(duration).toBeHidden();
  expect((await published(page)).map((call) => call.service)).toEqual([
    "save_curve",
    "set_temperature",
    "hold_curve",
    "set_temperature",
    "resume_curve",
  ]);
});

test("manual night shutoff keeps an indefinite hold editable while off", async ({
  page,
}) => {
  const duration = holdDuration(page, "Alex");
  const resume = action(page, "Resume Alex schedule");
  const target = zone(page).locator(".target");
  await action(page, "Raise Alex temperature").click();
  await duration.click();
  await expect(duration).toHaveAttribute("aria-pressed", "true");
  await target.click();
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await expect(target).toHaveText("69°F");
  await expect(duration).toHaveAttribute("aria-pressed", "true");
  await expect(duration).toBeEnabled();
  await expect(resume).toBeEnabled();
  await action(page, "Next change").click();
  await expect(target).toHaveText("69°F");
  await expect(target).toHaveAttribute("aria-pressed", "false");
  await resume.click();
  await expect(duration).toBeHidden();
  await expect(target).toHaveAttribute("aria-pressed", "false");
  expect((await published(page)).map(({ service }) => service)).toEqual([
    "set_temperature",
    "hold_curve",
    "turn_off",
    "resume_curve",
  ]);
});

test("the curve button opens the held side by keyboard and regains focus on Escape", async ({
  page,
}) => {
  const edit = action(page, "Alex schedule");
  await action(page, "Raise Alex temperature").click();
  await expect(holdDuration(page, "Alex")).toHaveText("Until 1 AM");
  await expect(edit).toHaveAttribute("data-plan", "left");
  await edit.press("Enter");
  await expect(scheduleSwitch(page)).toHaveAccessibleName("Schedule for Alex");
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription("Until 1 AM");
  await expect(action(page, "Sam")).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(editor(page)).toBeHidden();
  await expect(edit).toBeFocused();
  await expect(holdDuration(page, "Alex")).toHaveText("Until 1 AM");
  expect((await published(page)).map(({ service }) => service)).toEqual([
    "set_temperature",
  ]);
});

test("each curve button edits its own schedule while timed and indefinite holds stay in effect", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 700 });
  await page.locator("#scenario").selectOption("holds");
  const sam = holdDuration(page, "Sam");
  const alex = holdDuration(page, "Alex");
  const samTarget = zone(page, "right").locator(".target");
  const alexTarget = zone(page).locator(".target");
  await expect(sam).toHaveText("Until 3 PM");
  await expect(alex).toHaveText("Until I cancel");
  await openCurve(page, "Sam");
  await expect(scheduleSwitch(page)).toHaveAccessibleName("Schedule for Sam");
  await timeInput(page, "Afternoon").fill("16:00");
  await action(page, "Save").click();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription("Until 4 PM");
  await action(page, "Close schedule").click();
  await expect(action(page, "Sam schedule")).toBeFocused();
  await openCurve(page, "Alex");
  await expect(scheduleSwitch(page)).toHaveAccessibleName("Schedule for Alex");
  await action(page, "Raise Daytime temperature").click();
  await action(page, "Save").click();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Until I cancel",
  );
  await action(page, "Close schedule").click();
  await expect(action(page, "Alex schedule")).toBeFocused();
  await expect(sam).toHaveText("Until 4 PM");
  await expect(alex).toHaveText("Until I cancel");
  await expect(samTarget).toHaveText("78°F");
  await expect(alexTarget).toHaveText("68°F");
  expect((await published(page)).map(({ service }) => service)).toEqual([
    "save_curve",
    "save_curve",
  ]);
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("4:00 PM");
  await expect(samTarget).toHaveText("70°F");
  await expect(sam).toBeHidden();
  await expect(alex).toHaveText("Until I cancel");
  await expect(alexTarget).toHaveText("68°F");
  await action(page, "Resume Alex schedule").click();
  await expect(alexTarget).toHaveText("73°F");
});

test("keeps both schedules accessible while manual overrides expire independently", async ({
  page,
}) => {
  await action(page, "Raise Alex temperature").click();
  await action(page, "Lower Sam temperature").click();
  await expect(holdDuration(page, "Alex")).toHaveText("Until 1 AM");
  await expect(holdDuration(page, "Sam")).toHaveText("Until 1:30 AM");
  await expect(page.locator("[data-plan]:visible")).toHaveCount(2);
  await openCurve(page, "Sam");
  await expect(bedSettings(page)).toBeHidden();
  for (const [name, bedtime, until] of [
    ["Alex", "22:30", "1 AM"],
    ["Sam", "22:45", "1:30 AM"],
  ]) {
    await action(page, name).click();
    await expect(scheduleSwitch(page)).toHaveAccessibleName(
      "Schedule for " + name,
    );
    await expect(scheduleSwitch(page)).toBeChecked();
    await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
      "Until " + until,
    );
    await expect(timeInput(page, "Bedtime")).toHaveValue(bedtime);
  }
  await action(page, "Close schedule").click();
  await expect(action(page, "Resume Alex schedule")).toBeEnabled();
  await expect(action(page, "Resume Sam schedule")).toBeEnabled();
  await action(page, "Next change").click();
  await expect(action(page, "Alex schedule")).toHaveText("69° at 4:30 AM");
  await expect(zone(page).locator(".target")).toHaveText("66°F");
  await expect(zone(page, "right").locator(".target")).toHaveText("77°F");
  await expect(holdDuration(page, "Sam")).toHaveText("Until 1:30 AM");
  await action(page, "Next change").click();
  await expect(action(page, "Sam schedule")).toHaveText("76° at 5 AM");
  await expect(zone(page, "right").locator(".target")).toHaveText("74°F");
  await openCurve(page, "Sam");
  await expect(scheduleSwitch(page)).toBeChecked();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription("76° at 5 AM");
  expect((await published(page)).map((call) => call.service)).toEqual([
    "set_temperature",
    "set_temperature",
  ]);
});

for (const service of ["hold_curve", "resume_curve"]) {
  test(
    "keeps both controls in sync when " + service + " fails and is retried",
    async ({ page }) => {
      await action(page, "Raise Alex temperature").click();
      const resume = action(page, "Resume Alex schedule");
      const duration = holdDuration(page, "Alex");
      const control = service === "hold_curve" ? duration : resume;
      await expect(duration).toHaveText("Until 1 AM");
      await page.evaluate(() => {
        hass = {
          ...hass,
          callService: (domain, service, data) =>
            new Promise((resolve, reject) => {
              calls.push({ domain, service, data });
              window.rejectOverride = () => {
                hass = { ...hass, callService: simulate };
                card.hass = hass;
                reject(new Error("Could not update <schedule>"));
              };
            }),
        };
        card.hass = hass;
      });
      await control.click();
      await expect(resume).toBeDisabled();
      await expect(duration).toBeDisabled();
      await expect(duration).toHaveAttribute("aria-pressed", "false");
      await page.evaluate(() => update("humidity", "47"));
      await control.evaluate((button) => button.click());
      await page.evaluate(() => window.rejectOverride());
      await expect(page.getByRole("alert")).toHaveText(
        "Could not update <schedule>",
      );
      await expect(resume).toBeEnabled();
      await expect(duration).toBeEnabled();
      await expect(duration).toHaveAttribute("aria-pressed", "false");
      await expect(duration).toHaveText("Until 1 AM");
      const target = zone(page).locator(".target");
      await expect(target).toHaveText("69°F");
      expect(await published(page)).toHaveLength(2);
      await control.click();
      if (service === "hold_curve") {
        await expect(duration).toHaveAttribute("aria-pressed", "true");
        await expect(duration).toHaveText("Until I cancel");
        await expect(target).toHaveText("69°F");
        expect((await published(page))[2].data).toEqual({
          entity_id: "switch.demo_left_follow_curve",
          until_cancelled: true,
        });
      } else {
        await expect(action(page, "Alex schedule")).toHaveText("66° at 1 AM");
        await expect(target).toHaveText("68°F");
      }
      await expect(page.getByRole("alert")).toBeHidden();
      expect((await published(page)).map((call) => call.service)).toEqual([
        "set_temperature",
        service,
        service,
      ]);
    },
  );
}

test("resumes a running side immediately and re-arms an off side for bedtime", async ({
  page,
}) => {
  await action(page, "Raise Alex temperature").click();
  await expect(holdDuration(page, "Alex")).toHaveText("Until 1 AM");
  await expect(action(page, "Alex schedule")).toBeEnabled();
  await action(page, "Resume Alex schedule").click();
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  await action(page, "Lower Alex temperature").click();
  await expect(holdDuration(page, "Alex")).toHaveText("Until 1 AM");
  await zone(page).locator(".target").click();
  await expect(page.locator("[data-resume=left]")).toBeHidden();
  await expect(action(page, "Alex schedule")).toHaveText("Starts at 10:30 PM");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("1:30 AM");
  await expect(zone(page, "right").locator(".target")).toHaveText("74°F");
  await expect(zone(page).locator(".target")).toHaveText("67°F");
  await openCurve(page);
  await expect(action(page, "Resume")).toHaveAccessibleDescription(
    "Starts at next bedtime",
  );
  await action(page, "Resume").click();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Starts at 10:30 PM · 68°F",
  );
  await expect(zone(page).locator(".target")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  expect((await published(page)).map((c) => c.service)).toEqual([
    "set_temperature",
    "resume_curve",
    "set_temperature",
    "turn_off",
    "resume_curve",
  ]);
});

test("arms a powered-off side without starting it mid-night", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 760 });
  await page.locator("#scenario").selectOption("empty");
  const left = action(page, "Alex schedule");
  const power = zone(page).locator(".target");
  await expect(left).toHaveText("Starts at 10:30 PM");
  await expect(page.locator("[data-resume]:visible")).toHaveCount(0);
  await openCurve(page);
  await expect(scheduleSwitch(page)).toBeChecked();
  await scheduleSwitch(page).click();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription("Off");
  await action(page, "Raise Bedtime temperature").click();
  await action(page, "Save").click();
  await scheduleSwitch(page).click();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Starts at 10:30 PM · 69°F",
  );
  await expect(editor(page).locator(".point[aria-current=time]")).toHaveCount(
    0,
  );
  await action(page, "Close schedule").click();
  await expect(power).toHaveAttribute("aria-pressed", "false");
  await expect(power).toHaveText("68°F");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveAttribute(
    "datetime",
    "2026-01-02T22:30:00.000Z",
  );
  await expect(power).toHaveAttribute("aria-pressed", "true");
  await expect(power).toHaveText("69°F");
  await expect(zone(page, "right").locator(".target")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await expect(left).toHaveText("66° at 1 AM");
  expect((await published(page)).map((c) => c.service)).toEqual([
    "turn_off",
    "save_curve",
    "turn_on",
  ]);
});

test("starts each side at its own bedtime after an edit", async ({ page }) => {
  await page.locator("#scenario").selectOption("empty");
  await openCurve(page);
  await timeInput(page, "Bedtime").fill("22:55");
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  await expect(action(page, "Alex schedule")).toHaveText("Starts at 10:55 PM");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveAttribute(
    "datetime",
    "2026-01-02T22:45:00.000Z",
  );
  await expect(zone(page).locator(".target")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await expect(zone(page, "right").locator(".target")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveAttribute(
    "datetime",
    "2026-01-02T22:55:00.000Z",
  );
  await expect(zone(page).locator(".target")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("starts both due sides together and respects a manual night shutdown", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("empty");
  await openCurve(page, "Sam");
  await timeInput(page, "Bedtime").fill("22:30");
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  await action(page, "Next change").click();
  await expect(page.locator(".target[aria-pressed=true]")).toHaveCount(2);
  await action(page, "Alex power, target 68°F").click();
  await expect(action(page, "Alex schedule")).toHaveText("Starts at 10:30 PM");
  // Editing Bedtime past midnight still leaves this night off.
  await openCurve(page);
  await timeInput(page, "Bedtime").fill("00:05");
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  await expect(action(page, "Alex schedule")).toHaveText("Starts at 12:05 AM");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("1:30 AM");
  await expect(zone(page).locator(".target")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await expect(zone(page, "right").locator(".target")).toHaveText("74°F");
  await action(page, "Alex power, target 68°F").click();
  await expect(action(page, "Alex schedule")).toHaveText("Until bedtime");
  await expect(page.locator("[data-resume=left]")).toBeHidden();
  await openCurve(page);
  await expect(action(page, "Resume")).toBeEnabled();
});

test("shows a pending start until the hub confirms power", async ({ page }) => {
  await page.locator("#scenario").selectOption("single");
  await page.evaluate(() => {
    update("system", "PENDING_ON");
    update("right_curve_phase", "none", {
      status: "starting",
      next_at: null,
      next_temperature: null,
    });
  });
  await expect(action(page, "Sam schedule")).toHaveText("Starting…");
  await expect(page.locator("[data-resume=right]")).toBeHidden();
  await openCurve(page, "Sam");
  await expect(editor(page)).toContainText("Starting…");
  expect(await published(page)).toEqual([]);
});

test("keeps legacy off-side behavior when the hub cannot schedule starts", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("single");
  await page.evaluate(() =>
    update("right_curve_phase", "none", {
      starts_at_bedtime: undefined,
      status: "waiting",
      next_at: null,
      next_temperature: null,
    }),
  );
  await expect(action(page, "Sam schedule")).toHaveText("Schedule");
  await openCurve(page, "Sam");
  await expect(editor(page)).toContainText("Waiting for power");
  await page.evaluate(() =>
    update("right_curve_phase", "none", { status: "skipped" }),
  );
  await expect(action(page, "Resume")).toBeDisabled();
  expect(await published(page)).toEqual([]);
});

test("opens a paused schedule without starting it and reflects a resume", async ({
  page,
}) => {
  const schedule = action(page, "Alex schedule");
  await page.evaluate(() =>
    update("left_curve_phase", "none", {
      status: "paused",
      active: false,
      next_at: null,
      next_temperature: null,
    }),
  );
  await expect(schedule).toHaveText("Schedule");
  await expect(page.locator("[data-resume=left]")).toBeHidden();
  await expect(schedule).toHaveAccessibleDescription(
    "Resume to run this schedule",
  );
  await expect(schedule.locator(".mini")).toBeVisible();
  await openCurve(page);
  await expect(scheduleSwitch(page)).toBeChecked();
  await expect(editor(page).locator(".when")).toHaveText(
    "Resume to run this schedule",
  );
  await expect(action(page, "Resume")).toBeEnabled();
  expect(await published(page)).toEqual([]);
  await action(page, "Resume").click();
  await expect(action(page, "Resume")).toBeHidden();
  await action(page, "Close schedule").click();
  await expect(schedule).toHaveText("66° at 1 AM");
  expect((await published(page)).map((c) => c.service)).toEqual([
    "resume_curve",
  ]);
});

test("re-arms a paused side only after the hub is safe and keeps power off", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("single");
  await page.evaluate(() => {
    update("right_curve_phase", "none", { status: "paused", next_at: null });
    update("check_water", "on");
  });
  const schedule = action(page, "Sam schedule");
  await expect(schedule).toHaveText("Schedule");
  await expect(schedule).toHaveAccessibleDescription(
    "Check water before resuming",
  );
  await openCurve(page, "Sam");
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Check water before resuming",
  );
  await expect(action(page, "Resume")).toBeDisabled();
  await page.evaluate(() => update("check_water", "off"));
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Resume to run this schedule",
  );
  await expect(action(page, "Resume")).toBeEnabled();
  expect(await published(page)).toEqual([]);
  await action(page, "Resume").click();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Starts at 10:45 PM · 78°F",
  );
  await expect(zone(page, "right").locator(".target")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  expect((await published(page)).map((c) => c.service)).toEqual([
    "resume_curve",
  ]);
});

test("applies one edited point automatically without shifting other points", async ({
  page,
}) => {
  await openCurve(page);
  await expect(
    editor(page).locator("[data-shift], [data-temp], #curve-settings"),
  ).toHaveCount(0);
  await expect(action(page, "Copy from Sam")).toBeVisible();
  await timeInput(page, "Early night").fill("01:15");
  await action(page, "Raise Early night temperature").click();
  await expect(timeInput(page, "Daytime")).toHaveValue("09:00");
  await expect(degree(page, "Daytime")).toHaveValue("72");
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  const left = action(page, "Alex schedule");
  await expect(left).toContainText("67° at 1:15 AM");
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("1:15 AM");
  await expect(zone(page).locator(".target")).toHaveText("67°F");
  await expect(left).toContainText("69° at 4:30 AM");
  expect(await published(page)).toEqual([
    {
      domain: "orion_sleep_local",
      service: "save_curve",
      data: {
        entity_id: "switch.demo_left_follow_curve",
        expected_revision: 1,
        mode: "steps",
        unit: "°F",
        points: expect.any(Array),
      },
    },
  ]);
});

test("uses whole Celsius steps for new curves and honors existing gradual changes", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("new");
  await page.locator("#unit").selectOption("°C");
  await page.evaluate(() => update("left", "heat_cool", { temperature: 25.5 }));
  await openCurve(page);
  const early = degree(page, "Early night");
  await expect(early).toHaveValue("26");
  await expect(early).toHaveAttribute("step", "1");
  for (const value of ["25.5", "25.1"]) {
    await early.fill(value);
    await expect(early).toHaveAttribute("aria-invalid", "true");
    await expect(action(page, "Save")).toBeDisabled();
  }
  await early.fill("26");
  await action(page, "Lower Early night temperature").click();
  await expect(early).toHaveValue("25");
  await editor(page)
    .getByRole("slider", { name: "Early night schedule point" })
    .press("ArrowDown");
  await expect(early).toHaveValue("24");
  await action(page, "Raise Daytime temperature").click();
  await expect(early).toHaveValue("24");
  await expect(degree(page, "Daytime")).toHaveValue("27");
  await action(page, "Lower Daytime temperature").click();
  await action(page, "Save").click();
  const saved = (await published(page))[0].data;
  expect(saved.unit).toBe("°C");
  expect(saved.mode).toBe("steps");
  expect(saved.points.map((p) => p.temperature)).toEqual([26, 24, 26, 26, 26]);
  await scheduleSwitch(page).click();
  await action(page, "Close schedule").click();
  const target = zone(page).locator(".target");
  await expect(target).toHaveText("26°C");
  await expect(action(page, "Alex schedule")).toHaveText("24° at 1 AM");
  await loadLegacyGradual(page);
  await expect(action(page, "Alex schedule")).toHaveText("25° at 11:45 PM");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("11:45 PM");
  await expect(target).toHaveText("25°C");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("1:00 AM");
  await expect(target).toHaveText("24°C");
});

test("rounds existing Celsius half degrees up, including on a time-only save", async ({
  page,
}) => {
  await page.locator("#unit").selectOption("°C");
  await page.evaluate(() => {
    const { curve } = hass.states[ids.left_curve_phase].attributes;
    const targets = [20.5, 18.5, 21, 23, 22.5];
    update("left_curve_phase", "bedtime", {
      curve: {
        ...curve,
        unit: "°C",
        points: curve.points.map(({ time }, i) => ({
          time,
          temperature: targets[i],
        })),
      },
      planned_temperature: targets[0],
      next_temperature: targets[1],
    });
  });
  await expect(action(page, "Alex schedule")).toContainText("19° at 1 AM");
  await openCurve(page);
  await expect(degree(page, "Bedtime")).toHaveValue("21");
  await expect(degree(page, "Early night")).toHaveValue("19");
  await expect(degree(page, "Daytime")).toHaveValue("23");
  expect(await published(page)).toEqual([]);
  await timeInput(page, "Early night").fill("01:10");
  await action(page, "Save").click();
  const before = (await published(page))[0].data;
  expect(before.unit).toBe("°C");
  expect(before.points[1].time).toBe("01:10");
  expect(before.points.map((p) => p.temperature)).toEqual([21, 19, 21, 23, 23]);
  await action(page, "Raise Early night temperature").click();
  await expect(degree(page, "Early night")).toHaveValue("20");
  await action(page, "Save").click();
  const after = (await published(page))[1].data;
  expect(after.points.map((p) => p.temperature)).toEqual([21, 20, 21, 23, 23]);
});

test("editing the Daytime time in another unit preserves all five temperatures", async ({
  page,
}) => {
  await page.locator("#unit").selectOption("°C");
  await openCurve(page, "Sam");
  await expect(degree(page, "Daytime")).toHaveValue("22");
  await timeInput(page, "Daytime").fill("10:30");
  await action(page, "Save").click();
  const saved = (await published(page))[0].data;
  expect(saved.unit).toBe("°F");
  expect(saved.points.map((p) => p.temperature)).toEqual([78, 74, 76, 80, 72]);
  expect(saved.points[4].time).toBe("10:30");
});

test("time-only edits preserve source temperatures across display unit changes", async ({
  page,
}) => {
  await page.locator("#unit").selectOption("°C");
  await openCurve(page);
  await expect(degree(page, "Early night")).toHaveValue("19");
  await timeInput(page, "Early night").fill("01:10");
  await action(page, "Save").click();
  const before = (await published(page))[0].data;
  expect(before.unit).toBe("°F");
  expect(before.points[1]).toEqual({ time: "01:10", temperature: 66 });
  await action(page, "Raise Early night temperature").click();
  await expect(degree(page, "Early night")).toHaveValue("20");
  await action(page, "Save").click();
  const after = (await published(page))[1].data;
  expect(after.unit).toBe("°C");
  expect(after.points.map((p) => p.temperature)).toEqual([20, 20, 21, 23, 22]);
  expect(after.expected_revision).toBe(2);
});

test("surfaces rejected saves, keeps a retryable draft, and resists duplicate submissions", async ({
  page,
}) => {
  await openCurve(page);
  await action(page, "Raise Wake-up temperature").click();
  await page.evaluate(() => {
    hass = {
      ...hass,
      callService: (domain, service, data) =>
        new Promise((resolve, reject) => {
          calls.push({ domain, service, data });
          window.rejectCurve = () =>
            reject(new Error("Curve write failed <i>retry</i>"));
        }),
    };
    card.hass = hass;
  });
  await action(page, "Save").click();
  await expect(action(page, "Saving…")).toBeDisabled();
  await expect(action(page, "Close schedule")).toBeDisabled();
  await page.evaluate(() => window.rejectCurve());
  await expect(editor(page)).toContainText("Curve write failed <i>retry</i>");
  await expect(action(page, "Save")).toBeEnabled();
  await expect(degree(page, "Wake-up")).toHaveValue("75");
  expect(await published(page)).toHaveLength(1);
});

test("reports reconnecting until the backend catches up without issuing a command", async ({
  page,
}) => {
  const left = action(page, "Alex schedule");
  await page.evaluate(() =>
    update("left_curve_phase", "none", {
      status: "reconnecting",
      active: false,
    }),
  );
  await expect(left).toHaveText("Reconnecting…");
  await expect(page.locator("[data-resume=left]")).toBeHidden();
  await openCurve(page);
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Reconnecting…",
  );
  await expect(action(page, "Resume")).toBeHidden();
  await page.evaluate(() => {
    update("left", "heat_cool", { temperature: 66 });
    update("left_curve_phase", "early_night", {
      status: "following",
      active: true,
      planned_temperature: 18.89,
      next_temperature: 20.56,
      next_at: "2026-01-02T04:30:00.000Z",
    });
  });
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "69° at 4:30 AM",
  );
  await action(page, "Close schedule").click();
  await expect(action(page, "Alex schedule")).toBeEnabled();
  await expect(zone(page).locator(".target")).toHaveText("66°F");
  expect(await published(page)).toEqual([]);
});

test("shows manual overrides and allows disabling the schedule during an outage", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("offline");
  await openCurve(page);
  await expect(scheduleSwitch(page)).toBeChecked();
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Reconnecting…",
  );
  await expect(action(page, "Resume")).toBeHidden();
  await action(page, "Sam").click();
  await page.evaluate(() =>
    update("right_curve_phase", "bedtime", {
      status: "hold",
      next_at: "2026-01-02T01:30:00.000Z",
    }),
  );
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Until 1:30 AM",
  );
  await action(page, "Close schedule").click();
  await expect(action(page, "Sam schedule")).toBeEnabled();
  await expect(holdDuration(page, "Sam")).toHaveText("Until 1:30 AM");
  await expect(action(page, "Resume Sam schedule")).toBeDisabled();
  await expect(holdDuration(page, "Sam")).toBeDisabled();
  await expect(page.locator("[data-resume]:visible:enabled")).toHaveCount(0);
  await openCurve(page, "Sam");
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Until 1:30 AM",
  );
  await page.evaluate(() =>
    update("right_curve_phase", "none", {
      status: "reconnecting",
      next_at: null,
    }),
  );
  await expect(scheduleSwitch(page)).toHaveAccessibleDescription(
    "Reconnecting…",
  );
  await scheduleSwitch(page).click();
  await expect(scheduleSwitch(page)).not.toBeChecked();
  await expect(scheduleSwitch(page)).toBeDisabled();
  await action(page, "Close schedule").click();
  await expect(action(page, "Alex schedule")).toHaveText("Reconnecting…");
  await expect(action(page, "Sam schedule")).toHaveText("Schedule");
  await expect(action(page, "Next change")).toBeDisabled();
  expect((await published(page)).map(({ service }) => service)).toEqual([
    "turn_off",
  ]);
});

test("remains editable while bed is offline and handles a disabled side sensor", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("offline");
  await openCurve(page);
  await expect(editor(page)).toContainText("Reconnecting…");
  await expect(action(page, "Resume")).toBeHidden();
  await action(page, "Raise Early night temperature").click();
  await action(page, "Save").click();
  expect((await published(page)).map((c) => c.service)).toEqual(["save_curve"]);
  await page.evaluate(() => update("left_curve_phase", "unavailable"));
  await expect(editor(page)).toBeHidden();
  await expect(action(page, "Alex schedule")).toBeHidden();
  await openCurve(page, "Sam");
  await expect(action(page, "Alex")).toBeDisabled();
});

test("keeps 24 point controls usable on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await openCurve(page);
  const dialog = editor(page);
  const add = action(page, "Add point");
  for (let i = 0; i < 19; i++) await add.click();
  await expect(dialog.locator(".point")).toHaveCount(24);
  await expect(dialog.getByRole("textbox", { name: / name$/ })).toHaveCount(19);
  await expect(add).toBeDisabled();
  await pointName(page, "Point 19").fill("x".repeat(33));
  await expect(action(page, "Save")).toBeDisabled();
  const name = "A very long overnight point name";
  await renamePoint(page, "Point 19", name);
  expect(
    await dialog.evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(1);
  await action(page, "Save").click();
  await action(page, "Close schedule").click();
  await openCurve(page);
  await expect(dialog.getByRole("slider")).toHaveCount(24);
  await action(page, "Remove " + name).click();
  await expect(add).toBeEnabled();
  await expect(dialog.locator(".point")).toHaveCount(23);
});

test("keeps the Daytime hint on one line with a wide dashboard font", async ({
  page,
}) => {
  await page.locator("orion-sleep-card").evaluate((card) => {
    card.style.setProperty(
      "--ha-font-family-body",
      "Verdana, DejaVu Sans, monospace",
    );
  });
  await openCurve(page, "Sam");
  const row = editor(page).locator(".point[data-phase=daytime]");
  for (const width of [320, 355]) {
    await page.setViewportSize({ width, height: 600 });
    const layout = await row.evaluate((el) => {
      const box = (selector) =>
        el.querySelector(selector).getBoundingClientRect();
      const note = box("small");
      return {
        singleLine: note.height <= box("strong").height,
        clearOfTime: note.right <= box("[type=time]").left,
        usableTarget: box("[type=number]").width >= 30,
      };
    });
    expect(layout, String(width)).toEqual({
      singleLine: true,
      clearOfTime: true,
      usableTarget: true,
    });
  }
});

test("keeps the complete curve editor usable at narrow widths and breakpoints", async ({
  page,
}) => {
  await page.locator("#unit").selectOption("°C");
  for (const width of [320, 338, 355, 360, 375, 412, 700]) {
    await page.setViewportSize({ width, height: width === 320 ? 600 : 840 });
    await openCurve(page, "Sam");
    await expect(editor(page).getByRole("slider")).toHaveCount(5);
    const issues = await editor(page).evaluate((el) => {
      const result = [];
      if (el.scrollWidth > el.clientWidth + 1) result.push("width");
      for (const key of el.querySelectorAll(".power-key")) {
        const name = key.previousElementSibling.getBoundingClientRect();
        const badge = key.getBoundingClientRect();
        const row = key.closest(".point");
        const label = row.querySelector(".point-name").getBoundingClientRect();
        const time = row
          .querySelector("input[type=time]")
          .getBoundingClientRect();
        const target = row
          .querySelector("input[type=number]")
          .getBoundingClientRect();
        const note = row.querySelector("small")?.getBoundingClientRect();
        if (
          note &&
          (note.height > name.height ||
            note.top < name.bottom ||
            note.right > time.left ||
            Math.abs(note.left - name.left) > 1)
        )
          result.push("Daytime note placement");
        const center = (box) => box.top + box.height / 2;
        if (
          badge.left <= name.right ||
          badge.right >= time.left ||
          Math.abs(center(badge) - center(name)) > 1 ||
          Math.abs(center(label) - center(time)) > 1 ||
          Math.abs(center(target) - center(time)) > 1
        )
          result.push(key.textContent + " alignment");
      }
      for (const field of el.querySelectorAll("input,button,.knot")) {
        const b = field.getBoundingClientRect();
        if (!b.height) continue;
        if (b.left < 0 || b.right > innerWidth || b.height < 36 || b.width < 30)
          result.push(field.ariaLabel || field.outerHTML.slice(0, 36));
      }
      return result;
    });
    expect(issues, String(width)).toEqual([]);
    await expect(action(page, "Copy from Alex")).toBeVisible();
    await action(page, "Raise Early night temperature").click();
    await action(page, "Save").click();
    await action(page, "Close schedule").click();
  }
});
