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
const zone = (page, side = "left") => page.locator(`[data-side="${side}"]`);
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
      pillowSetting: form.schema
        .filter((field) => field.name === "match_sleep_entities")
        .map((field) => [form.computeLabel(field), field.default]),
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
    stub: { device_id: "demo" },
    selector: { device: { filter: { integration: "orion_sleep_local" } } },
    toggle: "Show heart and breathing rates",
    pillowSetting: [["Match pillows to Home Assistant sides", false]],
    names: [
      ["right_name", "Left side"],
      ["left_name", "Right side"],
    ],
    suggested: {
      config: { type: "custom:orion-sleep-card", device_id: "demo" },
    },
    ignored: null,
    size: { columns: 12, rows: "auto" },
  });
  await expect(zone(page)).toHaveAttribute("data-tone", "cool");
  await expect(zone(page, "right")).toHaveAttribute("data-tone", "warm");
  await action(page, "Bed details").click();
  await expect(action(page, "Alex heart rate, 58 bpm")).toBeVisible();
  await expect(
    action(page, "Sam breathing rate, 16 breaths per minute"),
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
  await expect(zone(page).locator(".vitals")).toBeHidden();
  await expect(zone(page).locator("h3")).toHaveText("Right");
  await action(page, "Right power, target 68°F").click();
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
  await details.press("Enter");
  await expect(details).toHaveAttribute("aria-expanded", "true");
  await expect(extras).toHaveCount(7);
  await page.evaluate(() => update("humidity", "51"));
  await expect(action(page, "Room humidity, 51%")).toBeVisible();
  await expect(quietMode(page)).toBeHidden();
  const gear = action(page, "Bed settings");
  await expect(gear).toHaveAttribute("aria-haspopup", "dialog");
  await gear.press("Enter");
  await expect(bedSettings(page)).toBeVisible();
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
  await expect(action(page, "Turn off both sides")).toBeEnabled();
  await page.mouse.click(4, 4);
  await expect(bedSettings(page)).toBeHidden();
  await expect(gear).toBeFocused();
  await expect(extras).toHaveCount(0);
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
    await action(page, "Turn off both sides").scrollIntoViewIfNeeded();
    await expect(action(page, "Turn off both sides")).toBeInViewport();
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
  const label = side === "left" ? "Right" : "Left";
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
    [{ label: "Left in bed" }, "empty", "occupied"],
    [{ label: "Right in bed" }, "occupied", "empty"],
    ["empty", "empty", "empty"],
    ["single", "occupied", "occupied"],
    ["sensor", "unknown", "occupied"],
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

test("can match HA sleep entities to screen sides without moving climate controls or curves", async ({
  page,
}) => {
  await page.evaluate(() => {
    update("right_occupancy", "off");
    card.setConfig({ device_id: "demo", match_sleep_entities: true });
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
  await expect(action(page, "Right heart rate, 64 bpm")).toBeVisible();
  await expect(action(page, "Left heart rate, unavailable")).toBeDisabled();
  await expect(action(page, "Left power, target 78°F")).toBeVisible();
  await openCurve(page, "Left");
  await expect(degree(page, "Bedtime")).toHaveValue("78");
  await action(page, "Close curve editor").click();
  expect(await published(page)).toEqual([]);
  await action(page, "Left power, target 78°F").click();
  expect((await published(page))[0].data.entity_id).toBe("climate.demo_right");
});

test("keeps sleep alignment local to a card through overlap and registry updates", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("echo");
  await page.evaluate(() => {
    card.setConfig({ ...card.config, match_sleep_entities: true });
    card.hass = hass = { ...hass, entities: { ...entities } };
  });
  await expectPillow(page, "right", "occupied");
  await expect(pillow(page, "left")).toHaveAccessibleName(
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
  await expectPillow(page, "right", "unknown");
  await expect(action(page, "Sam heart rate, unavailable")).toBeDisabled();
  await page.evaluate(() => {
    card.hass = hass = { ...hass, entities };
    card.setConfig({ ...card.config, match_sleep_entities: false });
  });
  await expectPillow(page, "left", "occupied");
  await expect(pillow(page, "right")).toHaveAccessibleName(
    "Left side possible signal overlap",
  );
  await expect(action(page, "Alex heart rate, 58 bpm")).toBeVisible();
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
    update("left", "off");
    update("left_heart", "unavailable");
    update("left_breathing", "unknown");
    update("right_occupancy", "off");
  });
  await expectPillow(page, "left", "occupied");
  await expect(pad(page, "right")).toHaveAttribute("data-tone", "warm");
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
  const suspect = zone(page, "right");
  await expectPillow(page, "left", "occupied");
  await expect(pillow(page, "right")).toHaveAccessibleName(
    "Left side possible signal overlap",
  );
  await expect(pillow(page, "right").locator(".person")).toBeHidden();
  await expect(pillow(page, "right").locator(".no-reading")).toBeVisible();
  await expect(suspect.locator(".occupancy")).toBeHidden();
  await action(page, "Bed details").click();
  await expect(suspect.locator(".occupancy")).toHaveText("Signal overlap");
  await expect(zone(page).locator(".occupancy")).toHaveText("In bed");
  await page.evaluate(() => update("right_heart", "64"));
  await expect(suspect.locator("[data-action=heart]")).toBeDisabled();
  await expect(suspect.locator("[data-action=heart]")).toHaveText("—");
  await page.evaluate(() => update("right_occupancy", "unavailable"));
  await expectPillow(page, "right", "unknown");
  await expect(suspect.locator(".occupancy")).toBeHidden();
  await page.evaluate(() => update("right_occupancy", "on"));
  await expectPillow(page, "right", "occupied");
  await expect(suspect.locator("[data-action=heart]")).toHaveText("64");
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
  await action(page, "Bed settings").click();
  await action(page, "Turn off both sides").click();
  expect(await movement(page)).toEqual([[], []]);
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
  ).resolves.toEqual({});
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
  await expect(action(page, "Raise Alex temperature")).toBeDisabled();
  await expect(action(page, "Lower Alex temperature")).toBeDisabled();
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

test("switches sides explicitly, opens native details, toggles quiet and turns both off", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("single");
  await expect(action(page, "Raise Sam temperature")).toBeDisabled();
  await action(page, "Sam power, target 78°F").click();
  await expect(action(page, "Raise Sam temperature")).toBeEnabled();
  await action(page, "Alex power, target 68°F").click();
  await expect(action(page, "Alex power, target 68°F")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await action(page, "Bed details").click();
  for (const [name, id] of [
    ["Alex heart rate, 58 bpm", "sensor.demo_left_heart"],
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
  await action(page, "Turn off both sides").click();
  await expect(action(page, "Turn off both sides")).toBeDisabled();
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
      domain: "button",
      service: "press",
      data: { entity_id: "button.demo_turn_off_both" },
    },
  ]);
});

test("one Follow occupancy switch controls the whole bed even when the hub is offline", async ({
  page,
}) => {
  const follow = page.getByRole("switch", { name: "Follow occupancy" });
  await expect(follow).toBeHidden();
  await action(page, "Bed settings").click();
  await expect(follow).not.toBeChecked();
  await expect(follow).toHaveAccessibleDescription(/30 seconds/);
  await follow.click();
  await expect(follow).toBeChecked();
  await page.evaluate(() => {
    update("follow_occupancy", "on", { auto_off_delay: 1 });
    for (const key of ["left", "right", "system", "humidity"])
      update(key, "unavailable");
  });
  await expect(bedSettings(page).getByRole("status")).toHaveText("Bed offline");
  await expect(quietMode(page)).toBeDisabled();
  await expect(action(page, "Hub light, color and brightness")).toBeDisabled();
  await expect(action(page, "Turn off both sides")).toBeDisabled();
  await expect(follow).toHaveAccessibleDescription(/1 second after/);
  await follow.press("Space");
  await expect(follow).not.toBeChecked();
  await page.evaluate(() => {
    card.hass = { ...hass, connected: false };
  });
  await expect(follow).toBeDisabled();
  expect(await published(page)).toEqual(
    ["turn_on", "turn_off"].map((service) => ({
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

test("can clear an enabled side while the shared hub is off", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("empty");
  await action(page, "Bed settings").click();
  const clear = action(page, "Turn off both sides");
  await expect(clear).toBeDisabled();
  await page.evaluate(() => update("left", "off", { control_enabled: true }));
  await expect(clear).toBeEnabled();
  await clear.click();
  await expect(clear).toBeDisabled();
  expect(await published(page)).toEqual([
    {
      domain: "button",
      service: "press",
      data: { entity_id: "button.demo_turn_off_both" },
    },
  ]);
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
  await expect(zone(page).locator(".occupancy")).toBeHidden();
  await expect(zone(page).locator("[data-action=heart]")).toBeDisabled();
  await expect(
    zone(page, "right").locator("[data-action=heart]"),
  ).toBeEnabled();
  await expect(page.getByRole("status")).toHaveText("Check water · Starting");
  await page.locator("#scenario").selectOption("fault");
  await expect(page.getByRole("status")).toHaveText("Safety fault");
  await expect(action(page, "Raise Alex temperature")).toBeDisabled();
  await action(page, "Alex power, target 68°F").click();
  await expect(action(page, "Alex power, target 68°F")).toBeDisabled();
  await action(page, "Bed settings").click();
  await expect(action(page, "Turn off both sides")).toBeEnabled();
  await action(page, "Close bed settings").click();
  await page.locator("#scenario").selectOption("offline");
  await expect(page.getByRole("status")).toHaveText("Bed offline");
  await expect(
    page.locator(
      "orion-sleep-card button:enabled:visible:not([data-action=details],[data-action=settings],[data-plan])",
    ),
  ).toHaveCount(0);
  await expect(zone(page)).not.toContainText("68");
  expect(await published(page)).toHaveLength(1);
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
  await page.evaluate(() => {
    card.buttons.left_plus.click();
    card.buttons.right_plus.click();
    card.buttons.settings.click();
    card.buttons.turn_off_both.click();
  });
  await page.clock.fastForward(500);
  expect(await published(page)).toEqual([
    {
      domain: "button",
      service: "press",
      data: { entity_id: "button.demo_turn_off_both" },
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

const editor = (page) =>
  page.getByRole("dialog", { name: "Temperature curve" });
const follow = (page) =>
  editor(page).getByRole("switch", { name: "Follow curve" });
const degree = (page, name) =>
  editor(page).getByRole("spinbutton", {
    name: name + " temperature",
    exact: true,
  });
const timeInput = (page, name) =>
  editor(page).getByLabel(name + " time", { exact: true });
const openCurve = async (page, name = "Alex") => {
  await action(page, name + " temperature curve").click();
  await expect(editor(page)).toBeVisible();
};

test("aligns the bed, controls and curves from the foot without remapping entities", async ({
  page,
}) => {
  await expect(page.locator(".zones h3")).toHaveText(["Sam", "Alex"]);
  await page.evaluate(() => card.setConfig({ device_id: "demo" }));
  await expect(page.locator(".zones h3")).toHaveText(["Left", "Right"]);
  await page.locator("#scenario").selectOption({ label: "Left in bed" });
  await expectPillow(page, "right", "occupied");
  await expectPillow(page, "left", "empty");
  await action(page, "Bed details").click();
  await expect(zone(page, "right").locator(".occupancy")).toHaveText("In bed");
  await action(page, "Left heart rate, 64 bpm").click();
  await expect(page.getByRole("dialog")).toContainText(
    "sensor.demo_right_heart",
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
    ).toEqual(["right", "left"]);
    expect(positions[0][1], attribute).toBeLessThan(positions[1][1]);
  }
  await action(page, "Raise Early night temperature").click();
  await action(page, "Save curve").click();
  await action(page, "Close curve editor").click();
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
  const remaining = action(page, "Alex temperature curve");
  await expect(remaining).toBeVisible();
  await expect(action(page, "Sam temperature curve")).toBeHidden();
  const column = await zone(page).boundingBox();
  expect((await remaining.boundingBox()).x).toBeGreaterThanOrEqual(column.x);
  await remaining.click();
  await expect(action(page, "Sam")).toBeDisabled();
});

test("updates the five-point chart, validates overnight order, and saves to one side", async ({
  page,
}) => {
  const left = action(page, "Alex temperature curve");
  await expect(left).toContainText("66° at 1 AM");
  await expect(action(page, "Sam temperature curve")).toContainText(
    "74° at 1:30 AM",
  );
  await openCurve(page);
  await expect(follow(page)).toBeChecked();
  const field = timeInput(page, "Early night");
  const path = editor(page).locator(".plot .line");
  await expect(path).toHaveAttribute("d", /H.*V/);
  await action(page, "Gradual").click();
  await expect(path).toHaveAttribute("d", /L/);
  await field.fill("06:00");
  await expect(action(page, "Save curve")).toBeDisabled();
  await expect(editor(page)).toContainText("Set times in order");
  await field.fill("00:30");
  await action(page, "Raise Early night temperature").click();
  await expect(degree(page, "Early night")).toHaveValue("67");
  expect(await published(page)).toEqual([]);
  await action(page, "Save curve").click();
  await expect(follow(page)).toBeChecked();
  await action(page, "Sam").click();
  await expect(timeInput(page, "Early night")).toHaveValue("01:30");
  await expect(degree(page, "Early night")).toHaveValue("74");
  await expect(action(page, "Steps")).toHaveAttribute("aria-pressed", "true");
  await action(page, "Alex").click();
  await expect(field).toHaveValue("00:30");
  await expect(action(page, "Gradual")).toHaveAttribute("aria-pressed", "true");
  await expect(degree(page, "Early night")).toHaveValue("67");
  await action(page, "Close curve editor").click();
  await expect(left).toContainText("67° at 12:30 AM");
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  expect(await published(page)).toEqual([
    {
      domain: "orion_sleep_local",
      service: "save_curve",
      data: {
        entity_id: "switch.demo_left_follow_curve",
        expected_revision: 1,
        mode: "gradual",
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

test("requires an editable Daytime on both sides with no add or remove controls", async ({
  page,
}) => {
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
    await expect(follow(page)).toBeChecked();
  }
  expect(await published(page)).toEqual([]);
  await expect(time).toHaveAccessibleDescription(
    /whole bed is empty after Wake-up/,
  );
  await expect(dialog.locator(".point small")).toHaveText("When empty or by");
  for (const value of ["", "07:00", "06:59", "22:30", "23:45"]) {
    await time.fill(value);
    await expect(time).toHaveAttribute("aria-invalid", "true");
    await expect(action(page, "Save curve")).toBeDisabled();
  }
  await time.fill("09:45");
  for (const value of ["", "49", "71.5", "114"]) {
    await temp.fill(value);
    await expect(temp).toHaveAttribute("aria-invalid", "true");
    await expect(action(page, "Save curve")).toBeDisabled();
  }
  await temp.fill("68");
  const dot = dialog.getByRole("slider", { name: "Daytime curve point" });
  await dot.press("ArrowUp");
  await action(page, "Raise Daytime temperature").click();
  await expect(degree(page, "Daytime")).toHaveValue("70");
  await action(page, "Gradual").click();
  await expect(dialog.locator(".plot .line")).toHaveAttribute("d", /L.*L.*L/);
  await expect(dialog.locator(".daytime-line")).toHaveAttribute(
    "d",
    /^M\d+ \d+H\d+V\d+$/,
  );
  await action(page, "Save curve").click();
  await expect(follow(page)).toBeChecked();
  const saved = (await published(page))[0].data.points;
  expect(saved).toHaveLength(5);
  expect(saved[4]).toEqual({ time: "09:45", temperature: 70 });
  await action(page, "Close curve editor").click();
  await openCurve(page);
  await expect(time).toHaveValue("09:45");
  await expect(temp).toHaveValue("70");
  await action(page, "Sam").click();
  await expect(time).toHaveValue("09:00");
  await expect(temp).toHaveValue("72");
  expect(await published(page)).toHaveLength(1);
});

test("opens the Daytime preview with both curve buttons on first load", async ({
  page,
}) => {
  await page.goto("about:blank");
  await page.goto(demo.href + "#daytime");
  await expect(action(page, "Alex temperature curve")).toHaveText(
    "72° by 9 AM",
  );
  await expect(action(page, "Sam temperature curve")).toHaveText("72° by 9 AM");
  await expect(action(page, "Leave bed")).toBeVisible();
});

for (const trigger of ["Leave bed", "Next change"]) {
  test(
    "applies Daytime once after wake-up via " + trigger,
    async ({ page }) => {
      const plan = action(page, "Sam temperature curve");
      const target = zone(page, "right").locator(".target");
      await expect(action(page, "Leave bed")).toBeHidden();
      if (trigger === "Leave bed") {
        await page.locator("#scenario").selectOption("daytime");
      } else {
        for (let i = 0; i < 6; i++) await action(page, "Next change").click();
      }
      await expect(target).toHaveText("80°F");
      await expect(zone(page).locator(".target")).toHaveText("74°F");
      await expect(plan).toHaveText("72° by 9 AM");
      await openCurve(page, "Sam");
      await expect(follow(page)).toHaveAccessibleDescription(
        "72°F when empty or by 9 AM",
      );
      const current = editor(page).locator(".point[aria-current=time] strong");
      await expect(current).toHaveText("Wake-up");
      await action(page, "Close curve editor").click();
      await action(page, trigger).click();
      await expect(action(page, "Leave bed")).toBeHidden();
      await expect(target).toHaveText("72°F");
      await expect(zone(page).locator(".target")).toHaveText("72°F");
      await expect(plan).toHaveText("78° at 10:45 PM");
      await openCurve(page, "Sam");
      await expect(current).toHaveText("Daytime");
      expect(await published(page)).toEqual([]);
    },
  );
}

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
  await action(page, "Close curve editor").click();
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
    name: "Early night curve point",
  });
  const box = await point.boundingBox();
  const otherPoint = editor(page).getByRole("slider", {
    name: "Late night curve point",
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
  await action(page, "Curve options").click();
  await expect(action(page, "Cooler all night")).toBeDisabled();
  await action(page, "Cancel").click();
  await expect(degree(page, "Early night")).toHaveValue("66");
  expect(await published(page)).toEqual([]);
});

test("offers a changed current target separately from saving it", async ({
  page,
}) => {
  await openCurve(page);
  await action(page, "Raise Bedtime temperature").click();
  await action(page, "Save curve").click();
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

test("creates a curve explicitly, saves without following, and preserves other settings", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("new");
  await openCurve(page, "Sam");
  await expect(timeInput(page, "Daytime")).toHaveValue("09:00");
  await expect(degree(page, "Daytime")).toHaveValue("78");
  await action(page, "Lower Daytime temperature").click();
  await expect(editor(page).locator(".plot .line")).toHaveAttribute(
    "stroke",
    "#b4c4ff",
  );
  await expect(follow(page)).toBeHidden();
  const temp = degree(page, "Bedtime");
  await expect(temp).toHaveValue("78");
  await temp.fill("49");
  await expect(action(page, "Save curve")).toBeDisabled();
  await temp.fill("72.5");
  await expect(action(page, "Save curve")).toBeDisabled();
  await temp.fill("75");
  await action(page, "Save curve").click();
  await expect(follow(page)).not.toBeChecked();
  await expect(zone(page, "right").locator(".target")).toHaveText("78°F");
  await follow(page).click();
  await expect(follow(page)).toBeChecked();
  await expect(zone(page, "right").locator(".target")).toHaveText("75°F");
  await follow(page).click();
  await expect(zone(page, "right").locator(".target")).toHaveText("75°F");
  await action(page, "Close curve editor").click();
  const empty = action(page, "Alex temperature curve");
  const disabled = action(page, "Sam temperature curve");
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

test("copies either side, shifts through midnight, and edits the whole night", async ({
  page,
}) => {
  await openCurve(page);
  await action(page, "Curve options").click();
  await action(page, "Copy from Sam").click();
  await expect(degree(page, "Bedtime")).toHaveValue("78");
  await expect(timeInput(page, "Late night")).toHaveValue("05:00");
  await timeInput(page, "Bedtime").fill("23:50");
  await action(page, "Curve options").click();
  await action(page, "15 minutes later").click();
  await expect(timeInput(page, "Bedtime")).toHaveValue("00:05");
  await expect(timeInput(page, "Wake-up")).toHaveValue("07:45");
  await expect(timeInput(page, "Daytime")).toHaveValue("09:15");
  await action(page, "Cooler all night").click();
  await expect(degree(page, "Bedtime")).toHaveValue("77");
  await expect(degree(page, "Wake-up")).toHaveValue("79");
  await expect(degree(page, "Daytime")).toHaveValue("71");
  await action(page, "Save curve").click();
  await action(page, "Sam").click();
  await expect(timeInput(page, "Bedtime")).toHaveValue("22:45");
  await expect(degree(page, "Wake-up")).toHaveValue("80");
  expect(await published(page)).toHaveLength(1);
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
  await expect(action(page, "Save curve")).toBeDisabled();
  await action(page, "Load saved curve").click();
  await expect(degree(page, "Late night")).toHaveValue("69");
  expect(await published(page)).toEqual([]);
});

test("resumes a running side immediately and re-arms an off side for bedtime", async ({
  page,
}) => {
  await action(page, "Raise Alex temperature").click();
  await expect(action(page, "Alex temperature curve")).toContainText(
    "Hold until 1 AM",
  );
  await openCurve(page);
  await action(page, "Resume").click();
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  await action(page, "Hold").click();
  await expect(editor(page)).toContainText("Hold until 1 AM");
  await action(page, "Skip tonight").click();
  await expect(editor(page)).toContainText("Skipped tonight");
  await action(page, "Close curve editor").click();
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("1:30 AM");
  await expect(zone(page, "right").locator(".target")).toHaveText("74°F");
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  await zone(page).locator(".target").click();
  await openCurve(page);
  await expect(action(page, "Resume")).toHaveAccessibleDescription(
    "Starts at next bedtime",
  );
  await action(page, "Resume").click();
  await expect(follow(page)).toHaveAccessibleDescription(
    "Starts at 10:30 PM · 68°F",
  );
  await expect(zone(page).locator(".target")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  expect((await published(page)).map((c) => c.service)).toEqual([
    "set_temperature",
    "resume_curve",
    "hold_curve",
    "skip_tonight",
    "turn_off",
    "resume_curve",
  ]);
});

test("arms a powered-off side without starting it mid-night", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 760 });
  await page.locator("#scenario").selectOption("empty");
  const left = action(page, "Alex temperature curve");
  const power = zone(page).locator(".target");
  await expect(left).toHaveText("Starts at 10:30 PM");
  await openCurve(page);
  await expect(follow(page)).toBeChecked();
  await expect(action(page, "Hold")).toBeHidden();
  await follow(page).click();
  await expect(follow(page)).toHaveAccessibleDescription(
    "Turns this side on at bedtime",
  );
  await action(page, "Raise Bedtime temperature").click();
  await action(page, "Save curve").click();
  await follow(page).click();
  await expect(follow(page)).toHaveAccessibleDescription(
    "Starts at 10:30 PM · 69°F",
  );
  await expect(editor(page).locator(".point[aria-current=time]")).toHaveCount(
    0,
  );
  await action(page, "Close curve editor").click();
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

test("skips an upcoming start without powering either side", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("empty");
  await openCurve(page);
  await timeInput(page, "Bedtime").fill("23:10");
  await action(page, "Save curve").click();
  await action(page, "Skip tonight").click();
  await expect(editor(page)).toContainText("Skipped tonight");
  await action(page, "Close curve editor").click();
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
    "2026-01-02T23:10:00.000Z",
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
  await action(page, "Save curve").click();
  await action(page, "Close curve editor").click();
  await action(page, "Next change").click();
  await expect(page.locator(".target[aria-pressed=true]")).toHaveCount(2);
  await action(page, "Alex power, target 68°F").click();
  await expect(action(page, "Alex temperature curve")).toHaveText(
    "Skipped tonight",
  );
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("1:30 AM");
  await expect(zone(page).locator(".target")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await expect(zone(page, "right").locator(".target")).toHaveText("74°F");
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
  await expect(action(page, "Sam temperature curve")).toHaveText("Starting…");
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
  await expect(action(page, "Sam temperature curve")).toHaveText("Schedule");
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
  const schedule = action(page, "Alex temperature curve");
  await page.evaluate(() =>
    update("left_curve_phase", "none", {
      status: "paused",
      active: false,
      next_at: null,
      next_temperature: null,
    }),
  );
  await expect(schedule).toHaveText("Schedule");
  await expect(schedule).toHaveAccessibleDescription(
    "Resume to run this schedule",
  );
  await expect(schedule.locator(".mini")).toBeVisible();
  await openCurve(page);
  await expect(follow(page)).toBeChecked();
  await expect(editor(page).locator(".when")).toHaveText(
    "Resume to run this schedule",
  );
  await expect(action(page, "Resume")).toBeEnabled();
  expect(await published(page)).toEqual([]);
  await action(page, "Resume").click();
  await expect(action(page, "Resume")).toBeHidden();
  await action(page, "Close curve editor").click();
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
  const schedule = action(page, "Sam temperature curve");
  await expect(schedule).toHaveText("Schedule");
  await expect(schedule).toHaveAccessibleDescription(
    "Check water before resuming",
  );
  await openCurve(page, "Sam");
  await expect(follow(page)).toHaveAccessibleDescription(
    "Check water before resuming",
  );
  await expect(action(page, "Resume")).toBeDisabled();
  await page.evaluate(() => update("check_water", "off"));
  await expect(follow(page)).toHaveAccessibleDescription(
    "Resume to run this schedule",
  );
  await expect(action(page, "Resume")).toBeEnabled();
  expect(await published(page)).toEqual([]);
  await action(page, "Resume").click();
  await expect(follow(page)).toHaveAccessibleDescription(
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

test("curve options adjust the whole night and the next change applies automatically", async ({
  page,
}) => {
  await openCurve(page);
  await action(page, "Curve options").click();
  const options = editor(page).locator("#curve-settings");
  await expect(options.getByRole("button")).toHaveCount(5);
  for (const name of [
    "15 minutes earlier",
    "15 minutes later",
    "Cooler all night",
    "Warmer all night",
    "Copy from Sam",
  ]) {
    await expect(action(options, name)).toBeVisible();
  }
  await action(options, "15 minutes later").click();
  await action(options, "Warmer all night").click();
  await expect(timeInput(page, "Daytime")).toHaveValue("09:15");
  await expect(degree(page, "Daytime")).toHaveValue("73");
  await action(page, "Save curve").click();
  await action(page, "Close curve editor").click();
  const left = action(page, "Alex temperature curve");
  await expect(left).toContainText("67° at 1:15 AM");
  await expect(zone(page).locator(".target")).toHaveText("68°F");
  await action(page, "Next change").click();
  await expect(page.locator("#demo-time")).toHaveText("1:15 AM");
  await expect(zone(page).locator(".target")).toHaveText("67°F");
  await expect(left).toContainText("70° at 4:45 AM");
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

test("uses whole Celsius degrees for new curves, controls and gradual changes", async ({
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
    await expect(action(page, "Save curve")).toBeDisabled();
  }
  await early.fill("26");
  await action(page, "Lower Early night temperature").click();
  await expect(early).toHaveValue("25");
  await editor(page)
    .getByRole("slider", { name: "Early night curve point" })
    .press("ArrowDown");
  await expect(early).toHaveValue("24");
  await action(page, "Gradual").click();
  await action(page, "Curve options").click();
  const warmer = action(page, "Warmer all night");
  const cooler = action(page, "Cooler all night");
  await expect(warmer).toHaveText("+1°");
  await expect(cooler).toHaveText("−1°");
  await warmer.click();
  await expect(early).toHaveValue("25");
  await expect(degree(page, "Daytime")).toHaveValue("27");
  await cooler.click();
  await action(page, "Save curve").click();
  const saved = (await published(page))[0].data;
  expect(saved.unit).toBe("°C");
  expect(saved.points.map((p) => p.temperature)).toEqual([26, 24, 26, 26, 26]);
  await follow(page).click();
  await action(page, "Close curve editor").click();
  const target = zone(page).locator(".target");
  await expect(target).toHaveText("26°C");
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
  await expect(action(page, "Alex temperature curve")).toContainText(
    "19° at 1 AM",
  );
  await openCurve(page);
  await expect(degree(page, "Bedtime")).toHaveValue("21");
  await expect(degree(page, "Early night")).toHaveValue("19");
  await expect(degree(page, "Daytime")).toHaveValue("23");
  expect(await published(page)).toEqual([]);
  await timeInput(page, "Early night").fill("01:10");
  await action(page, "Save curve").click();
  const before = (await published(page))[0].data;
  expect(before.unit).toBe("°C");
  expect(before.points[1].time).toBe("01:10");
  expect(before.points.map((p) => p.temperature)).toEqual([21, 19, 21, 23, 23]);
  await action(page, "Raise Early night temperature").click();
  await expect(degree(page, "Early night")).toHaveValue("20");
  await action(page, "Curve options").click();
  await action(page, "Cooler all night").click();
  await action(page, "Save curve").click();
  const after = (await published(page))[1].data;
  expect(after.points.map((p) => p.temperature)).toEqual([20, 19, 20, 22, 22]);
});

test("editing the Daytime time in another unit preserves all five temperatures", async ({
  page,
}) => {
  await page.locator("#unit").selectOption("°C");
  await openCurve(page, "Sam");
  await expect(degree(page, "Daytime")).toHaveValue("22");
  await timeInput(page, "Daytime").fill("10:30");
  await action(page, "Save curve").click();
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
  await action(page, "Save curve").click();
  const before = (await published(page))[0].data;
  expect(before.unit).toBe("°F");
  expect(before.points[1]).toEqual({ time: "01:10", temperature: 66 });
  await action(page, "Raise Early night temperature").click();
  await expect(degree(page, "Early night")).toHaveValue("20");
  await action(page, "Save curve").click();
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
  await action(page, "Save curve").click();
  await expect(action(page, "Saving…")).toBeDisabled();
  await expect(action(page, "Close curve editor")).toBeDisabled();
  await page.evaluate(() => window.rejectCurve());
  await expect(editor(page)).toContainText("Curve write failed <i>retry</i>");
  await expect(action(page, "Save curve")).toBeEnabled();
  await expect(degree(page, "Wake-up")).toHaveValue("75");
  expect(await published(page)).toHaveLength(1);
});

test("reports reconnecting until the backend catches up without issuing a command", async ({
  page,
}) => {
  const left = action(page, "Alex temperature curve");
  await page.evaluate(() =>
    update("left_curve_phase", "none", {
      status: "reconnecting",
      active: false,
    }),
  );
  await expect(left).toHaveText("Reconnecting…");
  await openCurve(page);
  await expect(follow(page)).toHaveAccessibleDescription("Reconnecting…");
  await expect(action(page, "Resume")).toBeHidden();
  await expect(action(page, "Hold")).toBeHidden();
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
  await expect(follow(page)).toHaveAccessibleDescription("69° at 4:30 AM");
  await expect(action(page, "Hold")).toBeEnabled();
  await expect(zone(page).locator(".target")).toHaveText("66°F");
  expect(await published(page)).toEqual([]);
});

test("keeps overrides visible and allows skipping or disabling Follow during an outage", async ({
  page,
}) => {
  await page.locator("#scenario").selectOption("offline");
  await openCurve(page);
  await expect(follow(page)).toBeChecked();
  await expect(follow(page)).toHaveAccessibleDescription("Reconnecting…");
  await expect(action(page, "Resume")).toBeHidden();
  await action(page, "Skip tonight").click();
  await expect(follow(page)).toHaveAccessibleDescription("Skipped tonight");
  await expect(action(page, "Resume")).toBeDisabled();
  await action(page, "Sam").click();
  await page.evaluate(() =>
    update("right_curve_phase", "bedtime", {
      status: "hold",
      next_at: "2026-01-02T01:30:00.000Z",
    }),
  );
  await expect(follow(page)).toHaveAccessibleDescription("Hold until 1:30 AM");
  await page.evaluate(() =>
    update("right_curve_phase", "none", {
      status: "reconnecting",
      next_at: null,
    }),
  );
  await expect(follow(page)).toHaveAccessibleDescription("Reconnecting…");
  await follow(page).click();
  await expect(follow(page)).not.toBeChecked();
  await expect(follow(page)).toBeDisabled();
  await action(page, "Close curve editor").click();
  await expect(action(page, "Alex temperature curve")).toHaveText(
    "Skipped tonight",
  );
  await expect(action(page, "Sam temperature curve")).toHaveText("Schedule");
  await expect(action(page, "Next change")).toBeDisabled();
  expect((await published(page)).map(({ service }) => service)).toEqual([
    "skip_tonight",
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
  await action(page, "Save curve").click();
  expect((await published(page)).map((c) => c.service)).toEqual(["save_curve"]);
  await page.evaluate(() => update("left_curve_phase", "unavailable"));
  await expect(editor(page)).toBeHidden();
  await expect(action(page, "Alex temperature curve")).toBeHidden();
  await openCurve(page, "Sam");
  await expect(action(page, "Alex")).toBeDisabled();
});

test("keeps the complete curve editor usable at narrow widths and breakpoints", async ({
  page,
}) => {
  await page.locator("#unit").selectOption("°C");
  for (const width of [320, 360, 375, 412, 700]) {
    await page.setViewportSize({ width, height: width === 320 ? 600 : 840 });
    await openCurve(page, "Sam");
    await expect(editor(page).getByRole("slider")).toHaveCount(5);
    const issues = await editor(page).evaluate((el) => {
      const result = [];
      if (el.scrollWidth > el.clientWidth + 1) result.push("width");
      for (const field of el.querySelectorAll("input,button,.knot")) {
        const b = field.getBoundingClientRect();
        if (!b.height) continue;
        if (b.left < 0 || b.right > innerWidth || b.height < 36 || b.width < 30)
          result.push(field.ariaLabel || field.outerHTML.slice(0, 36));
      }
      return result;
    });
    expect(issues, String(width)).toEqual([]);
    await action(page, "Curve options").click();
    await action(page, "Warmer all night").click();
    await action(page, "Save curve").click();
    await action(page, "Close curve editor").click();
  }
});
