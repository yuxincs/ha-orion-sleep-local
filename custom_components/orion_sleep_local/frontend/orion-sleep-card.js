// Orion Sleep Local. Self-contained Home Assistant dashboard card.
(async () => {
  // Home Assistant can replace both customElements and HTMLElement at startup.
  // Wait for its host before defining the class. The offline preview has no host.
  if (document.querySelector("home-assistant"))
    await customElements.whenDefined("home-assistant");

  const TAG = "orion-sleep-card";
  const PLATFORM = "orion_sleep_local";
  // The artwork faces the pillows from the foot. Keep the hub's keys for
  // entities, saved names and curves, but render in the viewer's order.
  const SIDE_LABELS = { right: "Left", left: "Right" };
  const SIDES = Object.keys(SIDE_LABELS);
  if (customElements.get(TAG)) return;

  // Match Home Assistant's registry metadata, even after users rename entities.
  function beds(entities) {
    const devices = new Map();
    for (const entry of Object.values(entities ?? {})) {
      const { platform, device_id, translation_key, entity_id } = entry;
      if (platform !== PLATFORM || !device_id || !translation_key) continue;
      if (!devices.has(device_id)) devices.set(device_id, Object.create(null));
      devices.get(device_id)[translation_key] = entity_id;
    }
    return devices;
  }

  const icons = {
    night:
      '<path d="M19.7 15.3A8.6 8.6 0 0 1 8.8 4.2a8.9 8.9 0 1 0 10.9 11.1Z"/><path fill="currentColor" stroke="none" d="m15 2 .9 3.1L19 6l-3.1.9L15 10l-.9-3.1L11 6l3.1-.9ZM20 8l.65 2.35L23 11l-2.35.65L20 14l-.65-2.35L17 11l2.35-.65Z"/>',
    details: '<path d="M5 12h.01M12 12h.01M19 12h.01" stroke-width="3.5"/>',
    gear: '<path d="M10.4 2h3.2l.9 2.4 2.4 1.4 2.5-.4 1.6 2.8-1.6 2v3.6l1.6 2-1.6 2.8-2.5-.4-2.4 1.4-.9 2.4h-3.2l-.9-2.4-2.4-1.4-2.5.4L3 15.8l1.6-2v-3.6L3 8.2l1.6-2.8 2.5.4 2.4-1.4Z"/><circle cx="12" cy="12" r="3.4"/>',
    up: '<path d="m5.5 15 6.5-6.5 6.5 6.5"/>',
    stairs: '<path d="M3 18h6v-5h6V7h6"/>',
    slope: '<path d="M3 18 9 11l5 3 7-9"/>',
    sliders:
      '<path d="M3 7h8m4 0h6M3 17h3m4 0h11"/><circle cx="13" cy="7" r="2.5"/><circle cx="8" cy="17" r="2.5"/>',
    humidity:
      '<path d="M12 2.8C10 6 5.3 10.8 5.3 15a6.7 6.7 0 0 0 13.4 0c0-4.2-4.7-9-6.7-12.2Z"/><path d="M9 15.5a3.3 3.3 0 0 0 2.7 2.7"/>',
    power: '<path d="M12 2.7v9M6.2 6.6a8.3 8.3 0 1 0 11.6 0"/>',
    minus: '<path d="M5 12h14"/>',
    plus: '<path d="M5 12h14m-7-7v14"/>',
    heart:
      '<path d="M12 20.2C10 18.6 2.6 14 2.6 8.9a5.2 5.2 0 0 1 9.4-3.2 5.2 5.2 0 0 1 9.4 3.2c0 5.1-7.4 9.7-9.4 11.3Z"/>',
    breathing:
      '<path d="M2 8.5h9a3 3 0 1 0-3-3M3 12.5h15a3 3 0 1 0-3-3M5 16.5h8a2.5 2.5 0 1 1-2.5 2.5"/>',
    quiet: '<path d="M3 10v4m4.5-7v10M12 4v16m4.5-13v10m4.5-7v4"/>',
    occupancy:
      '<path d="M2.5 5v14m19-4v4M2.5 15h19v-3a4 4 0 0 0-4-4h-6v7"/><circle cx="7" cy="10" r="2"/>',
    light:
      '<path d="M9 17h6c0-3 3.5-3.8 3.5-8a6.5 6.5 0 0 0-13 0C5.5 13.2 9 14 9 17Zm.7 3h4.6M11 22h2"/>',
    next: '<path d="m9 6 6 6-6 6"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
  };
  const icon = (name) =>
    `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;

  // All artwork is local. Use a fixed star field so updates don't cause flicker.
  function stars() {
    let seed = 127;
    const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    return Array.from({ length: 74 }, () => {
      const x = (random() * 400).toFixed(1);
      const y = (random() * 127).toFixed(1);
      const r = (0.18 + 0.8 * random() ** 4).toFixed(2);
      const opacity = (random() * 0.65 + 0.13).toFixed(2);
      return `<circle cx="${x}" cy="${y}" r="${r}" opacity="${opacity}"/>`;
    }).join("");
  }

  // The rows grow toward the foot of the pad with the same perspective as the seam.
  function perforations() {
    let path = "";
    for (let row = 0; row < 29; row++) {
      const progress = (row / 28) ** 1.33;
      const y = 24 + progress * 99;
      const width = 91 + progress * 40;
      for (let col = 0; col < 19; col++) {
        const x = 207 - (width * (col + 1)) / 20;
        path += `M${x.toFixed(1)} ${y.toFixed(1)}h.35`;
      }
      path += " ";
    }
    return path;
  }

  const artwork = `
    <svg class="sky" viewBox="0 0 400 135" aria-hidden="true" preserveAspectRatio="xMidYMin slice" fill="#e9eaff">
      ${stars()}
    </svg>
    <svg class="bed" viewBox="0 0 400 184" role="group" aria-label="Bed occupancy">
      <defs>
        <linearGradient id="base" x2="0" y2="1">
          <stop stop-color="#080b14"/><stop offset=".45" stop-color="#1c202d"/><stop offset="1" stop-color="#141824"/>
        </linearGradient>
        <linearGradient id="side" x2="0" y2="1">
          <stop stop-color="#535a69"/><stop offset=".12" stop-color="#414956"/>
          <stop offset=".5" stop-color="#313747"/><stop offset=".86" stop-color="#252a36"/><stop offset="1" stop-color="#10131e"/>
        </linearGradient>
        <linearGradient id="edge">
          <stop stop-color="#090c18"/><stop offset=".04" stop-color="#101421" stop-opacity=".25"/>
          <stop offset=".18" stop-color="#9298a7" stop-opacity=".05"/><stop offset=".78" stop-color="#b5bee2" stop-opacity=".04"/>
          <stop offset=".95" stop-color="#101421" stop-opacity=".26"/><stop offset="1" stop-color="#090c18"/>
        </linearGradient>
        <linearGradient id="surface" x2="0" y2="1">
          <stop stop-color="#282d3c"/><stop offset=".37" stop-color="#414655"/><stop offset="1" stop-color="#303542"/>
        </linearGradient>
        <radialGradient id="wash" cx=".5" cy=".62" r=".7">
          <stop stop-color="white" stop-opacity=".98"/><stop offset=".63" stop-color="white" stop-opacity=".6"/>
          <stop offset="1" stop-color="white" stop-opacity=".1"/>
        </radialGradient>
        <mask id="glow"><rect x="74" y="17" width="133" height="111" fill="url(#wash)"/></mask>
        <linearGradient id="pillow" x2=".05" y2="1">
          <stop stop-color="#b8bbca"/><stop offset=".12" stop-color="#f1f0f4"/><stop offset=".38" stop-color="#e2e3ed"/>
          <stop offset=".73" stop-color="#c2c5d3"/><stop offset=".92" stop-color="#858b9c"/><stop offset="1" stop-color="#60687b"/>
        </linearGradient>
        <radialGradient id="puff" cx=".55" cy=".39" r=".65">
          <stop stop-color="#ffffff" stop-opacity=".45"/><stop offset=".62" stop-color="#fff" stop-opacity=".06"/>
          <stop offset="1" stop-color="#3b4256" stop-opacity=".36"/>
        </radialGradient>
        <linearGradient id="tower">
          <stop stop-color="#161a27"/><stop offset=".13" stop-color="#373d4d"/><stop offset=".31" stop-color="#474e5d"/>
          <stop offset=".68" stop-color="#2b303e"/><stop offset=".92" stop-color="#191d29"/><stop offset="1" stop-color="#10121b"/>
        </linearGradient>
        <linearGradient id="oak" x2=".36" y2="1">
          <stop stop-color="#846556"/><stop offset=".5" stop-color="#b28d72"/><stop offset=".91" stop-color="#936f5d"/><stop offset="1" stop-color="#735649"/>
        </linearGradient>
        <pattern id="mesh" width="2" height="2" patternUnits="userSpaceOnUse">
          <circle cx="1" cy="1" r=".56" fill="#090e19" opacity=".4"/>
        </pattern>
        <pattern id="weave" width="3" height="3" patternUnits="userSpaceOnUse">
          <path d="M0 0 3 3M0 3 3 0" stroke="#e4e9ff" stroke-opacity=".05" stroke-width=".45"/>
        </pattern>
        <filter id="soft" x="-60%" y="-110%" width="220%" height="320%"><feGaussianBlur stdDeviation="5"/></filter>
        <filter id="blur" x="-40%" y="-80%" width="180%" height="260%"><feGaussianBlur stdDeviation="1.55"/></filter>
        <path id="stand" d="M80 139h254v15q0 7-10 7H90q-10 0-10-7Z"/>
        <path id="casing" d="M73 121H341V139Q341 147 330 147H84Q73 147 73 139Z"/>
        <path id="pad" d="M124 18H290Q298 18 300 24L340 119Q344 129 331 129H83Q70 129 74 119L114 24Q116 18 124 18Z"/>
        <clipPath id="mattress"><use href="#pad"/></clipPath>
        <path id="dots" d="${perforations()}" stroke-width="1.65" stroke-linecap="round" fill="none"/>
        <clipPath id="half"><rect x="71" y="18" width="136" height="111"/></clipPath>
        <radialGradient id="cool-wave">
          <stop stop-color="#61d9ff" stop-opacity=".68"/><stop offset=".45" stop-color="#3baaff" stop-opacity=".44"/>
          <stop offset="1" stop-color="#2e92ff" stop-opacity="0"/>
        </radialGradient>
        <radialGradient id="warm-wave">
          <stop stop-color="#ffbd77" stop-opacity=".7"/><stop offset=".45" stop-color="#ff8055" stop-opacity=".46"/>
          <stop offset="1" stop-color="#ff714b" stop-opacity="0"/>
        </radialGradient>
        <radialGradient id="light">
          <stop stop-color="#fff"/><stop offset=".45" stop-color="#fff" stop-opacity=".88"/>
          <stop offset="1" stop-color="#fff" stop-opacity="0"/>
        </radialGradient>
        <mask id="highlights" maskUnits="userSpaceOnUse" x="71" y="18" width="136" height="111">
          <use href="#dots" stroke="#fff"/>
        </mask>
        <!-- One repeat beyond each edge keeps the light continuous at the loop boundary. -->
        <g id="ripples">
          <ellipse cx="148" cy="-80" rx="90" ry="30"/>
          <ellipse cx="148" cy="0" rx="90" ry="30"/>
          <ellipse cx="148" cy="80" rx="90" ry="30"/>
        </g>
        <path id="cushion" d="M114 46Q118 31 126 22Q130 15 141 15Q157 14 170 15Q197 13 199 22Q203 32 201 46Q202 53 188 53Q159 52 132 54Q121 54 114 51Q111 51 114 46Z"/>
        <g id="pillowCase">
          <use href="#cushion" transform="translate(0 4)" fill="#0b0f1d" opacity=".79" filter="url(#blur)"/>
          <use href="#cushion" fill="url(#pillow)"/><use href="#cushion" fill="url(#puff)"/>
          <path d="M114 49 Q118 52 132 52 C146 51 171 50 187 51 Q200 51 201 47" stroke="#ced0dc" stroke-width=".7" opacity=".78" fill="none"/>
          <path d="M117 47 Q120 41 128 39 Q121 42 117 47 M124 49 Q126 45 137 44 Q129 46 124 49 M127 24 Q128 20 140 19 Q129 22 127 24 M194 47 Q191 44 183 43 Q192 43 194 47 M198 28 Q197 24 190 22 Q196 22 198 28" fill="#707582" opacity=".22"/>
          <path d="M119 43 Q121 35 129 25 Q136 16 153 18 Q140 18 130 26Z" fill="white" opacity=".3"/>
        </g>
        <g id="person">
          <circle cy="-6.1" r="5.7"/>
          <path d="M-10 8.2C-10 3-5.7 0 0 0S10 3 10 8.2Q10 10 8 10H-8Q-10 10-10 8.2Z"/>
        </g>
        <path id="cylinder" d="M52 42H86V112C86 125 52 125 52 112Z"/>
      </defs>
      <ellipse cx="207" cy="161" rx="136" ry="8" fill="#03050c" opacity=".88" filter="url(#soft)"/>
      <path d="M77 105Q101 105 113 98" fill="none" stroke="#111622" stroke-width="6"/>
      <ellipse cx="66" cy="123" rx="25" ry="5" fill="#090b16" filter="url(#soft)"/>
      <use href="#cylinder" fill="url(#tower)"/><use href="#cylinder" fill="url(#mesh)"/>
      <ellipse cx="69" cy="43" rx="17" ry="6" fill="#33262a"/>
      <rect x="67" y="45" width="4" height="12" rx="1" fill="#b18b78" opacity=".68"/>
      <ellipse cx="69" cy="41.5" rx="17" ry="5.9" fill="url(#oak)" stroke="#c2a28a" stroke-width=".5"/>
      <g class="lamp">
        <ellipse cx="69" cy="120" rx="21" ry="5" filter="url(#soft)" fill="currentColor" opacity=".58"/>
        <ellipse cx="69" cy="114" rx="12" ry="4" filter="url(#soft)" fill="currentColor"/>
        <path d="M62 116Q69 118 76 116" stroke="currentColor" stroke-width="2.6" fill="none" filter="url(#blur)"/>
        <path d="M64 116Q69 117 74 116" stroke="#fff" stroke-linecap="round" opacity=".8"/>
      </g>
      <use href="#stand" fill="url(#base)"/><use href="#stand" fill="url(#edge)" opacity=".45"/>
      <use href="#casing" fill="url(#side)"/><use href="#casing" fill="url(#edge)"/><use href="#casing" fill="url(#weave)"/>
      <use href="#pad" fill="url(#surface)"/>
      <g clip-path="url(#mattress)">
        ${SIDES.map(
          (
            side,
            i,
          ) => `<g data-pad="${side}" transform="${i ? "translate(414 0) scale(-1 1)" : ""}">
          <rect x="71" y="17" width="136" height="113" fill="var(--wash)" opacity=".12"/>
          <rect x="74" y="17" width="133" height="111" fill="var(--wash)" opacity=".56" mask="url(#glow)"/>
          <use href="#dots" stroke="var(--accent)" opacity=".26" filter="url(#blur)"/>
          <use href="#dots" stroke="var(--spark)" opacity=".42"/>
          <g class="flow" clip-path="url(#half)">
            <g class="wave" fill="var(--ripple)"><use href="#ripples"/></g>
            <g mask="url(#highlights)">
              <g class="wave" fill="url(#light)"><use href="#ripples"/></g>
            </g>
          </g>
        </g>`,
        ).join("")}
        <path d="M207 18V129" stroke="#151829" stroke-opacity=".48" stroke-width="2"/>
        <path d="M207 18V129" stroke="#f0f3ff" opacity=".3" stroke-width=".65" stroke-dasharray="2 3"/>
        <use href="#pad" fill="url(#weave)"/>
        <use href="#pad" fill="none" stroke="#141927" stroke-opacity=".48" stroke-width="4"/>
      </g>
      <use href="#pad" fill="none" stroke="#c7ccdf" stroke-opacity=".32" stroke-width=".8"/>
      <path d="M199 129h16v6h-16Z" fill="#1f2430"/>
      <path d="M205 131.5l2 1 2-1m-2 1v1" stroke="#afb4c5" stroke-width=".65" fill="none"/>
      ${SIDES.map(
        (side, i) => `
        <g data-pillow="${side}" data-occupancy="unknown" role="img" aria-labelledby="${side}-presence"
          transform="${i ? "translate(414 .5) scale(-1 1)" : ""}">
          <title id="${side}-presence"></title>
          <use href="#pillowCase"/>
          <g transform="translate(159 33)">
            <g class="person">
              <use href="#person" y="1" fill="white" opacity=".6"/>
              <use href="#person" fill="#384260"/>
            </g>
            <rect class="no-reading" x="-6.25" y="-1.25" width="12.5" height="2.5" rx="1.25" fill="#606981"/>
          </g>
        </g>`,
      ).join("")}
    </svg>`;

  function zone(side) {
    return `<section data-side="${side}">
      <h3></h3>
      <div class="occupancy" id="${side}-occupancy"></div>
      <div class="adjust">
        <button class="round" data-action="minus">${icon("minus")}</button>
        <button class="target" data-action="power"><span></span><sup></sup></button>
        <button class="round" data-action="plus">${icon("plus")}</button>
      </div>
      <div class="measured">
        <span></span>
        <button data-action="climate" id="${side}-climate"><span></span>${icon("next")}</button>
      </div>
      <div class="vitals" id="${side}-vitals">
        <button data-action="heart">${icon("heart")}<span></span></button>
        <button data-action="breathing">${icon("breathing")}<span></span></button>
      </div>
    </section>`;
  }

  const markup = `
    <ha-card dir="ltr">
      <div class="empty" hidden></div>
      <div class="panel">
        <header>
          ${icon("night")}<h2></h2>
          <button id="humidity" data-action="humidity">${icon("humidity")}<span></span></button>
          <div class="header-actions">
            <button data-action="details" aria-label="Bed details" title="Bed details" aria-expanded="false"
              aria-controls="humidity right-occupancy left-occupancy right-vitals left-vitals right-climate left-climate">${icon("details")}${icon("up")}</button>
            <button data-action="settings" aria-label="Bed settings" title="Bed settings"
              aria-haspopup="dialog" aria-controls="bed-settings">${icon("gear")}</button>
          </div>
        </header>
        ${artwork}
        <div class="notice" role="status" hidden></div>
        <div class="zones">${SIDES.map(zone).join("")}</div>
        <dialog id="bed-settings" class="bed-settings" aria-labelledby="settings-title">
          <div class="settings-top">
            <h2 id="settings-title" tabindex="-1" autofocus>Bed settings</h2>
            <button data-action="close_settings" aria-label="Close bed settings">${icon("close")}</button>
          </div>
          <div class="notice" role="status" hidden></div>
          <div class="settings-list">
            <button data-action="follow_occupancy" role="switch" aria-checked="false" hidden>
              ${icon("occupancy")}<span>Follow occupancy</span><span class="follow" aria-hidden="true"></span>
            </button>
            <button data-action="quiet_mode" role="switch" aria-checked="false">
              ${icon("quiet")}<span>Quiet mode</span><span class="follow" aria-hidden="true"></span>
            </button>
            <button data-action="hub_light" aria-haspopup="dialog">
              ${icon("light")}<span>Hub light</span><span class="brightness"></span>${icon("next")}
            </button>
          </div>
          <button data-action="turn_off_both">${icon("power")}<span>Turn off both sides</span></button>
        </dialog>
        <div class="error" role="alert" hidden><span></span><button data-action="dismiss" aria-label="Dismiss">${icon("close")}</button></div>
      </div>
    </ha-card>`;

  const style = `
    :host { display:block; min-width:0; container-type:inline-size; }
    * { box-sizing:border-box; }
    [hidden] { display:none !important; }
    ha-card {
      --muted:#a6adc1; --dim:#787f96; --rule:#ffffff1a;
      --gap:clamp(12px, 5cqi, 28px);
      --accent:#b6c1ff; --wash:#666aaf; --spark:#d8d6ff;
      background: #0f111b;
      color:#f6f7fd; border-radius:var(--ha-card-border-radius, 24px);
      border:1px solid #ffffff11; display:block; overflow:hidden;
      font:400 14px/1.3 var(--ha-font-family-body, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
      font-variant-numeric:tabular-nums; -webkit-font-smoothing:antialiased;
    }
    .panel {
      position:relative; isolation:isolate;
      background: radial-gradient(ellipse 85% clamp(72px,24cqi,125px) at 50% clamp(80px,27cqi,142px), #73557060, transparent),
        linear-gradient(180deg, #141b32, #292339 clamp(80px,26cqi,135px), #121420 clamp(140px,46cqi,231px), #0e1019);
    }
    [data-tone="cool"] { --accent:#95cdff; --wash:#2762af; --spark:#afdfff; --ripple:url(#cool-wave); }
    [data-tone="warm"] { --accent:#ffac96; --wash:#c04f47; --spark:#ffb797; --ripple:url(#warm-wave); }
    [data-tone="inactive"] { --accent:#a0a6ba; --wash:#272b38; --spark:#555c6c; }
    .sky { position:absolute; inset:0 0 auto; width:100%; height:clamp(100px,36cqi,176px); pointer-events:none; z-index:-1; }
    .bed { width:100%; max-width:490px; display:block; margin:0 auto; pointer-events:none; }
    [data-pillow] {pointer-events:visiblePainted;}
    [data-pillow]:not([data-occupancy=occupied]) .person,
    [data-pillow]:not([data-occupancy=unknown]) .no-reading {display:none;}
    .flow { display:none; }
    @media (prefers-reduced-motion:no-preference) {
      :is([data-tone="cool"],[data-tone="warm"]) .flow { display:inline; }
      :is([data-tone="cool"],[data-tone="warm"]) .wave { animation:flow 4s linear infinite; }
      [data-tone="warm"] .wave { animation-direction:reverse; animation-delay:-1s; }
      .bed[data-paused] .wave { animation-play-state:paused; }
      @keyframes flow { from { transform:translateY(32px); } to { transform:translateY(112px); } }
    }
    .lamp { color:#ffdda5; }
    .icon { width:19px; height:19px; flex:none; }
    button {
      padding:0; margin:0; border:0; background:none; color:inherit; font:inherit;
      letter-spacing:inherit; font-variant-numeric:tabular-nums;
      display:inline-flex; align-items:center; justify-content:center; gap:6px;
      cursor:pointer; -webkit-tap-highlight-color:transparent; touch-action:manipulation;
      border-radius:12px; min-height:44px; transition:background-color .18s, color .18s, opacity .18s;
    }
    button:focus-visible { outline:2px solid #d5e5ff; outline-offset:-2px; }
    button:disabled { cursor:default; }
    button[aria-busy="true"] { animation:wait 1.25s ease-in-out infinite alternate; }
    @keyframes wait { to { opacity:.48; } }
    header { display:flex; align-items:center; gap:9px; padding:10px var(--gap) 0; min-height:54px; }
    header > .icon { height:24px; width:24px; color:#d3d9ff; }
    header button { flex:none; min-width:44px; color:#d9ddf1; gap:4px; }
    #humidity { min-width:48px; }
    #humidity .icon { color:#a9c9f9; width:17px; height:17px; }
    .header-actions { display:flex; margin-right:-10px; }
    .header-actions button { border-radius:50%; }
    [data-action=settings] .icon { width:21px; height:21px; }
    [data-action=details] .icon { width:23px; height:23px; }
    [data-action=details][aria-expanded=false] .icon:last-child,
    [data-action=details][aria-expanded=true] .icon:first-child,
    .panel:has([data-action=details][aria-expanded=false]) :is(#humidity,.occupancy,.vitals,.measured button),
    .panel:has([data-action=details][aria-expanded=true]) .measured > span { display:none; }
    h2,h3 { margin:0; font-weight:500; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; line-height:1.3; color:inherit; }
    h2 { margin-right:auto; font-size:clamp(18px,5.25cqi,23px); letter-spacing:-.022em; font-weight:460; }
    .zones { padding-bottom:12px; display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); max-width:610px; margin:0 auto; position:relative; }
    .zones:before { content:""; position:absolute; inset:0 50% 18px auto; width:1px; background:linear-gradient(transparent,#ffffff1f 25%,#ffffff1f 75%,transparent); }
    section { text-align:center; padding:0 clamp(5px,2.65cqi,16px) 8px; }
    section h3 { padding-top:8px; font-size:16px; letter-spacing:-.016em; }
    .occupancy { font-size:12px; margin-top:1px; color:var(--muted); white-space:nowrap; }
    .round { min-width:44px; width:44px; border-radius:50%; color:#d6dbee; }
    .adjust .icon { width:22px; height:22px; }
    .round:disabled { opacity:.32; }
    .adjust { display:grid; grid-template-columns:44px minmax(0,1fr) 44px; max-width:226px; margin:4px auto 0; align-items:center; }
    .target { gap:1px; color:var(--accent); min-height:56px; font-weight:330; font-size:clamp(34px,10.8cqi,49px); letter-spacing:-.04em; line-height:1; }
    .target sup { align-self:center; transform:translateY(-.41em); font-size:.45em; line-height:1; font-weight:400; letter-spacing:-.03em; }
    .zones:has(.target[data-digits="3"]) .target { font-size:clamp(22px,8.9cqi,42px); }
    .zones:has(.target[data-digits="4"]) .target { font-size:clamp(19px,7.9cqi,38px); }
    .measured { font-size:13px; color:var(--muted); }
    .measured button { max-width:100%; padding:0 6px; gap:2px; }
    .measured .icon { width:14px; height:14px; }
    .vitals { display:flex; justify-content:center; margin:0 auto; gap:clamp(3px,2.8cqi,16px); }
    .vitals button { min-width:48px; font-size:14px; color:#d9ddeb; }
    .vitals button:disabled { color:var(--dim); }
    .vitals .icon { width:17px; height:17px; color:#abaec4; }
    .vitals button:not(:disabled)[data-action=heart] .icon { color:#f39eb2; }
    .vitals button:not(:disabled)[data-action=breathing] .icon { color:#96bddb; }
    .empty { padding:var(--gap); }
    .notice,.error { display:flex; align-items:center; justify-content:center; font-size:13px; font-weight:500; color:#ffdaae; background:#ffb76c12; border-radius:12px; margin:0 var(--gap) 14px; padding:9px 12px; text-align:center; }
    .error { padding:0 0 0 12px; text-align:left; margin-top:0; color:#ffbba8; justify-content:space-between; }
    .error button { min-width:44px; }
    @media (hover:hover) { button:enabled:hover { background-color:#ffffff0f; } }
    button:enabled:active { background-color:#ffffff1f; }
    @media (prefers-reduced-motion:reduce) { button { transition:none; } button[aria-busy=true] { animation:none; opacity:.65; } }
    @container (max-width:365px) {
      section { padding-inline:3px; }
      .target {font-size:10cqi;}
      .zones:has(.target[data-digits="3"]) .target {font-size:7.75cqi;}
      .zones:has(.target[data-digits="4"]) .target {font-size:7cqi;}
      header { gap:5px; }
      .vitals { gap:4px; }
    }
    @container (max-width:306px) {
      .adjust { grid-template-columns:1fr 1fr; justify-items:center; }
      .target { grid-row:1; grid-column:1/-1; width:100%; min-height:44px; }
      .zones:has(.target[data-digits]) .target {font-size:28px;}
      .measured { margin-top:2px; }
      .vitals button { min-width:40px; font-size:12px; gap:3px; }
      section { padding-inline:1px; }
    }

    .plans { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; padding:0 var(--gap) 14px; margin:-6px auto 0; max-width:610px; }
    .plans button { gap:6px; padding-inline:4px; color:#d9dff4; background:#a9b4ff0b; font-size:13px; min-width:0; }
    .plans button:last-child { grid-column:2; }
    .plans span, .night .sides span { overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
    .plans .icon { width:13px; height:13px; color:var(--muted); margin-left:-6px; }
    .plans .mini { color:var(--accent); width:38px; height:20px; flex:none; }
    .plans button[data-status=unconfigured] .mini, .plans button[data-status=off] .mini {color:var(--muted);}
    .plans button[data-status=hold],.plans button[data-status=paused] { background:#c7b9ff14; }
    .plans button:is([data-status=hold],[data-status=paused],[data-status=skipped],[data-status=scheduled],[data-status=reconnecting]) .mini { display:none; }
    @container (max-width:424px) {
      .plans { padding-inline:12px; }
      .plans .mini {width:31px;}
      .plans .icon {display:none;}
    }
    @container (max-width:365px) {
      .plans {padding-inline:9px;gap:4px;}
      .plans button {gap:5px;font-size:12px;}
      .plans .mini {width:23px;}
    }
    @container (max-width:332px) { .plans .mini {display:none;} }
    .night,.bed-settings {
      --muted:#afb6cb; --soft:#bbc6ff12; --ink:#f4f5ff;
      color-scheme:dark; color:var(--ink);
      font:inherit; font-size:15px; font-variant-numeric:tabular-nums;
      border-radius:26px; border:1px solid #a0b5ff2e; max-width:none;
      background:linear-gradient(165deg,#222941,#131723 46%,#111420);
      box-shadow:0 24px 68px #0008; overflow:auto; overscroll-behavior:contain;
      scrollbar-width:thin; container-type:inline-size;
    }
    .night::backdrop,.bed-settings::backdrop { background:#040712b8; backdrop-filter:blur(6px); }
    .night .night-top, .settings-top, .follow-line, .curve-options {display:flex;align-items:center;justify-content:space-between;gap:12px;}
    dialog h2 {font-size:20px;outline:none;letter-spacing:-.025em;margin:0;font-weight:530;}
    .bed-settings { width:min(348px,100vw - 24px); max-height:calc(100dvh - 24px); margin:auto; padding:12px 16px 16px; }
    .settings-top { margin:0 0 8px 6px; }
    [data-action=close_settings] { width:44px; margin-right:-6px; border-radius:50%; color:var(--muted); }
    .settings-list { background:var(--soft); border-radius:17px; }
    .settings-list button { position:relative; width:100%; min-height:56px; justify-content:flex-start; gap:12px; padding:4px 13px; text-align:left; }
    .settings-list button:not([hidden]) + button::before { content:""; position:absolute; top:0; left:45px; right:14px; height:1px; background:var(--rule); }
    .settings-list .icon:first-child { color:#c2caff; }
    .settings-list .follow { display:flex; flex:none; align-items:center; height:42px; margin-left:auto; }
    .settings-list .brightness { margin-left:auto; color:var(--muted); font-size:14px; }
    @container (max-width:270px) {
      .settings-list button { padding-inline:9px; gap:8px; font-size:14px; }
      .settings-list button:not([hidden]) + button::before { left:36px; }
    }
    [data-action=hub_light][data-lit=true] .icon:first-child { color:#ffdb99; fill:#ffcf7229; }
    [data-action=hub_light] .icon:last-child { width:16px; height:16px; color:var(--muted); margin-left:-6px; }
    [data-action=turn_off_both] { width:100%; margin-top:10px; min-height:48px; gap:9px; background:#ff927510; color:#ffbca9; border-radius:15px; }
    .bed-settings button:disabled { opacity:.48; }
    .bed-settings :is(.notice,.error) { margin:0 0 10px; }
    .bed-settings .error { margin:10px 0 0; }
    .night {
      --top:max(9px,50dvh - 360px);
      width:min(426px,100vw - 16px); max-height:calc(100dvh - var(--top) - 9px);
      margin:var(--top) auto auto; padding:15px 20px 18px;
    }
    .night h2 .scale {font-size:14px;color:var(--muted);font-weight:400;letter-spacing:0;margin-left:4px;}
    .night button {flex-shrink:0;min-height:42px;}
    .night button:disabled {cursor:default;opacity:.44;}
    .close-night,.settings {width:44px;border-radius:50%;margin-right:-6px;color:#c2c9df;}
    .night .segment {display:flex; align-items:center; padding:3px; background:#070b1877; border-radius:16px; min-width:0; }
    .night .segment button {flex:1 1 0;min-width:0;min-height:38px; font-weight:480; color:#b5bcd1; }
    .night .segment button[aria-pressed=true] {background:#373f5b;color:#fff;box-shadow:0 2px 5px #08091840;}
    .night .sides { margin:11px 0 6px; }
    .night .sides button { padding-inline:12px; }
    .night .plot { position:relative; margin:10px 0 6px; height:clamp(103px,16dvh,139px); user-select:none; -webkit-user-select:none; }
    .plot svg { display:block; width:100%; height:100%; overflow:visible; }
    .knot { position:absolute; transform:translate(-50%,-50%); width:44px; height:44px; display:grid; place-items:center; color:var(--dot); touch-action:none; cursor:ns-resize; border-radius:50%; }
    .knot::after { content:""; width:10px; height:10px; border-radius:50%; background:#182034; border:2px solid currentColor; box-shadow:0 0 0 5px #ffffff08; }
    .knot[aria-current=time]::after { background:currentColor; box-shadow:0 0 0 6px color-mix(in srgb,currentColor 16%,transparent); }
    .point[aria-current=time] strong,.point[data-highlight] strong,.point:focus-within strong {color:var(--dot);font-weight:550;}
    .knot[data-highlight]::after { box-shadow:0 0 0 7px color-mix(in srgb,currentColor 24%,transparent); }
    .knot:is(:focus-visible,:hover,[data-dragging]) { outline:none; z-index:3; }
    .knot:is(:focus-visible,:hover,[data-dragging])::after { background:currentColor;box-shadow:0 0 0 6px #ffffff19; }
    .knot span {position:absolute; font-size:14px; font-weight:550; bottom:calc(50% + 11px); line-height:1.1; text-shadow:0 1px 6px #161824; pointer-events:none;}
    .knot[data-below] span {top:calc(50% + 11px); bottom:auto;}
    .point {display:grid; grid-template-columns:minmax(0,1fr) minmax(92px,1fr) minmax(130px,1.35fr); gap:6px; min-height:53px; align-items:center; border-top:1px solid var(--rule);}
    .point strong {font-weight:450; font-size:14px;}
    .point small {display:block; color:var(--muted); font-size:11px; letter-spacing:-.02em; line-height:1.2; margin-top:2px;}
    .night .add-daytime {display:flex; width:100%; color:#c0cbff; font-size:14px; border-top:1px solid var(--rule); border-radius:0;}
    .night .add-daytime .icon {width:16px; height:16px;}
    .night input {font:inherit; font-variant-numeric:inherit; color:inherit; box-sizing:border-box; background:none; border:0; border-radius:9px; letter-spacing:-.015em; }
    .night input:focus-visible {outline:2px solid #a8bcff; outline-offset:-2px;}
    .point input[type=time] {font-size:14px; min-width:0; max-width:100%; width:100%; text-align:center; min-height:42px; padding:0 2px; background:var(--soft); color:#dce0f2; cursor:pointer; }
    .point input[type=time]::-webkit-calendar-picker-indicator {display:none;}
    .point input[type=time]::-webkit-date-and-time-value {text-align:center;}
    .point input[aria-invalid=true] {box-shadow:inset 0 0 0 1px #ffab95;}
    .degrees { display:grid; align-items:center; grid-template-columns:40px minmax(0,1fr) 40px; justify-content:space-between; }
    .degrees button {color:#dbdef1;}
    .degrees .icon {width:17px;height:17px;}
    .degrees label { display:flex; align-items:center; justify-content:center;position:relative;color:var(--dot);font-weight:510;font-size:16px; }
    .degrees input {min-width:0; width:100%; padding:0 7px 0 0; height:42px; text-align:center; appearance:textfield; -moz-appearance:textfield; }
    .degrees input::-webkit-inner-spin-button,.degrees input::-webkit-outer-spin-button { appearance:none; margin:0;}
    .degrees label span { position:absolute; left:calc(50% + var(--width) - 3px); pointer-events:none; }
    .curve-options {margin:9px 0 13px;gap:10px;}
    .curve-options .segment {flex:1;font-size:14px;}
    .curve-options .segment .icon {width:17px; height:17px;}
    .night .settings { margin-right:0; background:var(--soft); border-radius:14px;}
    .night .settings[aria-expanded=true] {background:#373f5b; color:white;}
    .night .settings .icon {width:20px;height:20px;}
    .night:has(.settings[aria-expanded=true]) {--top:max(9px,50dvh - 401px); padding-block:10px;}
    .night:has(.settings[aria-expanded=true]) .plot {height:clamp(90px,13dvh,111px);}
    .night:has(.settings[aria-expanded=true]) .point {min-height:46px;}
    .night:has(.settings[aria-expanded=true]) .curve-run {padding-top:7px;}
    #curve-settings { font-size:14px; padding:2px 0 4px; }
    .adjust-all { display:flex; align-items:center; justify-content:space-between; margin-bottom:7px; }
    .adjust-all div {display:flex;gap:6px;}
    .adjust-all button {width:76px; font-size:13px; background:var(--soft);}
    @container (max-width:320px) { .adjust-all button {width:64px;} .adjust-all {font-size:13px;} }
    .night .when {margin:4px 0 0;font-size:13px;line-height:1.4; color:var(--muted);}
    #curve-settings .copy, #curve-settings .remove-daytime {max-width:100%; color:#c0cbff; padding-inline:6px; overflow-wrap:anywhere;}
    .curve-tools {display:flex; flex-wrap:wrap; justify-content:space-between;}
    .curve-save,.curve-run,.discard {border-top:1px solid var(--rule);padding-top:14px;}
    .curve-run b {font-size:15px; font-weight:500;}
    .follow {width:54px;position:relative;border-radius:22px;}
    .follow::before {content:"";position:absolute;inset:6px 1px;border-radius:inherit;background:#40475e;}
    .follow::after {content:"";position:absolute;width:22px;height:22px;border-radius:50%;background:#f4f5ff;left:5px;}
    [aria-checked=true] .follow::before,.follow[aria-checked=true]::before {background:#b5c4ff;}
    [aria-checked=true] .follow::after,.follow[aria-checked=true]::after {left:27px;background:#202640;}
    .curve-actions,.curve-save,.discard {display:flex;gap:8px;}
    .curve-actions:has(button:not([hidden])) {margin-top:10px;}
    .curve-actions button,.curve-save button,.discard button,.conflict button { flex:1; font-size:14px; background:var(--soft);color:#d8ddfa; }
    .night .save { flex:1.4; font-weight:560; background:#c5cfff;color:#13192d;}
    .night .save:enabled:hover {background:#dae1ff;}
    .night .discard-yes,.curve-message {color:#ffc1ab;}
    .curve-message {font-size:13px; margin:8px 0 12px;}
    .night .discard {flex-wrap:wrap;}
    .night .discard p {margin:0 0 4px;width:100%;}
    .conflict button {width:100%; margin-bottom:12px;}
    @container (max-width:352px) {
      .night .point { grid-template-columns:minmax(0,1fr) 90px 126px; gap:3px; }
      .night .degrees { grid-template-columns:36px minmax(0,1fr) 36px; }
      .point strong {font-size:13px;}
      .point input[type=time] {font-size:13px;}
    }
    @container (max-width:295px) {
      .night .point { grid-template-columns:minmax(0,1fr) 80px 119px; gap:2px; }
      .point strong {font-size:12px;}
      .point input[type=time] {font-size:12px;}
      .night .degrees {grid-template-columns:33px minmax(0,1fr) 33px;}
      .night .segment button {font-size:13px;}
    }
    @media (max-width:365px) { .night {padding-inline:12px;} }
    @media (max-height:690px) { .night {padding-top:6px; padding-bottom:10px;} .night .sides {margin-top:3px;} .night .plot {margin-top:4px;} .night .point {min-height:46px;} }
    @media (max-height:645px) {
      .night .plot {height:88px; margin:4px 0;}
      .night .sides {margin:0;}
      .night .curve-options {margin:4px 0 6px;}
      .night .curve-run {padding-top:6px;}
      .night .curve-actions:has(button:not([hidden])) {margin-top:4px;}
    }
  `;

  const number = (value) =>
    (typeof value === "number" ||
      (typeof value === "string" && value.trim())) &&
    Number.isFinite(Number(value))
      ? Number(value)
      : null;
  const isLive = (state) =>
    !!state && !["unknown", "unavailable"].includes(state.state);
  const label = (element, text) => {
    element.title = text;
    element.setAttribute("aria-label", text);
  };

  const PHASES = ["Bedtime", "Early night", "Late night", "Wake-up", "Daytime"];
  const PHASE_IDS = [
    "bedtime",
    "early_night",
    "late_night",
    "wake_up",
    "daytime",
  ];
  const DAYTIME = 4;
  const TIME = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
  const minutes = (time) =>
    Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
  const clockTime = (t) =>
    String(Math.floor(t / 60)).padStart(2, "0") +
    ":" +
    String(t % 60).padStart(2, "0");
  const limitsFor = (unit) => (unit === "°F" ? [50, 113, 1] : [10, 45, 0.5]);
  const converted = (value, original, unit) =>
    original === unit
      ? value
      : unit === "°F"
        ? Math.round(value * 1.8 + 32)
        : Math.round(((value - 32) * 10) / 9) / 2;
  // HA reports setpoints in tenths of a degree Celsius or whole degrees Fahrenheit.
  const setpoint = (celsius, unit) =>
    unit === "°C"
      ? Math.round(celsius * 10) / 10
      : Math.round(celsius * 1.8 + 32);

  function validCurve(curve) {
    if (
      !curve ||
      !["steps", "gradual"].includes(curve.mode) ||
      !["°C", "°F"].includes(curve.unit) ||
      !Array.isArray(curve.points) ||
      ![4, 5].includes(curve.points.length)
    )
      return false;
    const [min, max, step] = limitsFor(curve.unit);
    let last = -1;
    for (const point of curve.points) {
      if (
        !point ||
        typeof point.time !== "string" ||
        !TIME.test(point.time) ||
        !Number.isFinite(point.temperature) ||
        point.temperature < min ||
        point.temperature > max ||
        !Number.isInteger(point.temperature / step)
      )
        return false;
      const offset =
        (minutes(point.time) - minutes(curve.points[0].time) + 1440) % 1440;
      if (offset <= last) return false;
      last = offset;
    }
    return true;
  }

  function profileFor(curve, unit) {
    return {
      mode: curve.mode,
      unit,
      points: curve.points.map(({ time, temperature }) => ({
        time,
        temperature: converted(temperature, curve.unit, unit),
      })),
    };
  }

  function clockLabel(hass, date) {
    const format = hass.locale?.time_format;
    const hour12 =
      format === "12" || format === "am_pm"
        ? true
        : format === "24"
          ? false
          : undefined;
    return new Intl.DateTimeFormat(hass.locale?.language || "en-US", {
      hour: "numeric",
      minute: "2-digit",
      hour12,
      timeZone: hass.config?.time_zone || "UTC",
    })
      .format(date)
      .replace(/\s+/g, " ")
      .replace(/:00 (?=[AP]M)/, " ");
  }

  // X uses elapsed wall time across midnight. Reuse the same path for the miniature.
  function geometry(curve, scale) {
    const points = curve.points;
    const offsets = points.map(
      (p) => (minutes(p.time) - minutes(points[0].time) + 1440) % 1440,
    );
    const temps = points.map((p) => p.temperature);
    const peak = Math.max(...temps),
      low = Math.min(...temps);
    const range =
      scale?.range ?? Math.max(peak - low, curve.unit === "°F" ? 6 : 3);
    const center = scale?.center ?? (peak + low) / 2;
    const positions = points.map((p, i) => ({
      x: Math.round(26 + (offsets[i] * 300) / offsets.at(-1)),
      y: Math.max(
        13,
        Math.min(101, Math.round(57 - (54 * (p.temperature - center)) / range)),
      ),
    }));
    // Keep nearly simultaneous points individually draggable on a phone.
    const gap = 56;
    for (let i = 1; i < positions.length - 1; i++) {
      positions[i].x = Math.max(
        positions[i - 1].x + gap,
        Math.min(
          positions[i].x,
          positions.at(-1).x - (positions.length - 1 - i) * gap,
        ),
      );
    }
    const night = positions
      .slice(0, DAYTIME)
      .map(({ x, y }, i) =>
        i === 0
          ? `M${x} ${y}`
          : curve.mode === "gradual"
            ? `L${x} ${y}`
            : `H${x}V${y}`,
      )
      .join(" ");
    // Daytime can move earlier when the bed empties. It is always a step.
    const wake = positions[DAYTIME - 1],
      daytime = positions[DAYTIME];
    const step = daytime ? `H${daytime.x}V${daytime.y}` : "";
    const conditional = daytime ? `M${wake.x} ${wake.y}${step}` : "";
    return { positions, path: night + step, night, conditional, range, center };
  }

  const nightMarkup = `
    <div class="plans" hidden>
      ${SIDES.map(
        (side) => `<button data-plan="${side}" aria-haspopup="dialog">
        <svg class="mini" viewBox="0 13 352 90" aria-hidden="true" preserveAspectRatio="none"><path fill="none" stroke="currentColor" stroke-width="1.8" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/></svg>
        <span></span>${icon("next")}</button>`,
      ).join("")}
    </div>
    <dialog class="night" aria-labelledby="curve-title">
      <div class="night-top">
        <h2 id="curve-title" tabindex="-1" autofocus>Temperature curve <span class="scale" aria-hidden="true"></span></h2>
        <button class="close-night" aria-label="Close curve editor">${icon("close")}</button>
      </div>
      <div class="sides segment" role="group" aria-label="Side">
        ${SIDES.map((side) => `<button data-choose="${side}"><span></span></button>`).join("")}
      </div>
      <div class="plot">
        <svg viewBox="0 0 352 114" preserveAspectRatio="none" aria-hidden="true">
          <defs>
            <linearGradient id="line" x1="0" x2="0" y1="0" y2="1">
              <stop stop-color="#ffb698"/><stop offset=".47" stop-color="#c4c4ff"/><stop offset="1" stop-color="#83caff"/>
            </linearGradient>
            <linearGradient id="shade" x1="0" x2="0" y1="0" y2="1">
              <stop stop-color="#cfb8ff" stop-opacity=".22"/><stop offset="1" stop-color="#84bdff" stop-opacity=".02"/>
            </linearGradient>
          </defs>
          <path class="under" fill="url(#shade)"/>
          <path class="line" stroke="url(#line)" fill="none" stroke-linejoin="round" vector-effect="non-scaling-stroke" stroke-width="2.3"/>
          <path class="daytime-line" stroke="#bcc7ff" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="3 5" vector-effect="non-scaling-stroke"/>
        </svg>
        ${PHASES.map((name) => `<div class="knot" role="slider" aria-orientation="vertical" tabindex="0" aria-label="${name} curve point"><span></span></div>`).join("")}
      </div>
      <div class="points">
        ${PHASES.map(
          (name, i) => `<div class="point">
          <div><strong>${name}</strong>${i === DAYTIME ? "<small>When empty or&nbsp;by</small>" : ""}</div>
          <input type="time" aria-label="${name} time" ${i === DAYTIME ? 'aria-description="When the whole bed is empty after Wake-up, or by this time, whichever comes first."' : ""} required>
          <div class="degrees">
            <button aria-label="Lower ${name} temperature">${icon("minus")}</button>
            <label><input type="number" inputmode="decimal" required aria-label="${name} temperature"><span>°</span></label>
            <button aria-label="Raise ${name} temperature">${icon("plus")}</button>
          </div>
        </div>`,
        ).join("")}
      </div>
      <button class="add-daytime" hidden>${icon("plus")}Add daytime</button>
      <div class="curve-options">
        <div class="segment" role="group" aria-label="Curve shape">
          <button data-shape="steps">${icon("stairs")}Steps</button>
          <button data-shape="gradual">${icon("slope")}Gradual</button>
        </div>
        <button class="settings" aria-expanded="false" aria-controls="curve-settings" aria-label="Curve options">${icon("sliders")}</button>
      </div>
      <div id="curve-settings" hidden>
        <div class="adjust-all">All times<div><button data-shift="-15" aria-label="15 minutes earlier">−15 min</button><button data-shift="15" aria-label="15 minutes later">+15 min</button></div></div>
        <div class="adjust-all">All temperatures<div><button data-temp="-1" aria-label="Cooler all night"></button><button data-temp="1" aria-label="Warmer all night"></button></div></div>
        <div class="curve-tools">
          <button class="copy" hidden></button>
          <button class="remove-daytime" hidden>Remove daytime</button>
        </div>
      </div>
      <div class="curve-message" aria-live="polite" hidden></div>
      <div class="conflict" hidden><button>Load saved curve</button></div>
      <div class="curve-save" hidden>
        <button class="cancel">Cancel</button><button class="save">Save curve</button>
      </div>
      <div class="curve-run" hidden>
        <div class="follow-line">
          <div><b>Follow curve</b><div class="when" id="curve-timing"></div></div>
          <button role="switch" aria-label="Follow curve" aria-describedby="curve-timing" aria-checked="false" class="follow"></button>
        </div>
        <div class="curve-actions">
          <button class="apply-now" hidden></button>
          <button data-run="hold_curve">Hold</button>
          <button data-run="resume_curve">Resume</button>
          <button data-run="skip_tonight">Skip tonight</button>
        </div>
      </div>
      <div class="discard" hidden><p>Discard unsaved changes?</p><button class="keep">Keep editing</button><button class="discard-yes">Discard</button></div>
    </dialog>`;

  class CurvePanel {
    constructor(card) {
      this.card = card;
      card.$(".zones").insertAdjacentHTML("afterend", nightMarkup);
      this.bar = card.$(".plans");
      this.dialog = card.$(".night");
      this.$ = (s) => this.dialog.querySelector(s);
      this.rows = [...this.dialog.querySelectorAll(".point")];
      this.knots = [...this.dialog.querySelectorAll(".knot")];
      this.session = 0;
      for (const side of SIDES) {
        this.bar.querySelector("[data-plan=" + side + "]").onclick = () =>
          this.open(side);
        this.$("[data-choose=" + side + "]").onclick = () => {
          if (side !== this.side) this.leave(() => this.open(side));
        };
      }
      this.dialog.addEventListener("keydown", (e) => e.stopPropagation());
      this.dialog.oncancel = (e) => {
        e.preventDefault();
        this.requestClose();
      };
      this.$(".close-night").onclick = () => this.requestClose();
      this.$(".keep").onclick = () => {
        this.discard = null;
        this.draw();
        this.$(".save").focus();
      };
      this.$(".discard-yes").onclick = () => this.discard?.();
      this.$(".save").onclick = () => this.save();
      this.$(".cancel").onclick = () => {
        if (this.saved) this.open(this.side);
        else this.close();
      };
      this.$(".conflict button").onclick = () => this.open(this.side);
      this.$(".settings").onclick = () =>
        this.settings(this.$("#curve-settings").hidden);
      this.$(".add-daytime").onclick = () => {
        const points = this.draft.points;
        const wake = minutes(points.at(-1).time);
        const untilBed = (minutes(points[0].time) - wake + 1440) % 1440;
        points.push({
          time: clockTime((wake + Math.min(120, untilBed - 1)) % 1440),
          temperature: this.base,
        });
        this.populate();
        this.edit();
        this.rows[DAYTIME].querySelector("[type=time]").focus();
      };
      this.$(".remove-daytime").onclick = () => {
        this.draft.points.pop();
        this.populate();
        this.settings(false);
        this.edit();
        this.$(".add-daytime").focus();
      };
      for (const btn of this.dialog.querySelectorAll(
        "[data-shift],[data-temp]",
      )) {
        btn.onclick = () => {
          for (const p of this.draft.points) {
            if (btn.dataset.shift) {
              const t =
                (minutes(p.time) + Number(btn.dataset.shift) + 1440) % 1440;
              p.time = clockTime(t);
            } else p.temperature += Number(btn.dataset.temp) * this.step;
          }
          this.populate();
          this.edit();
        };
      }
      this.$(".copy").onclick = () => {
        const profile = this.data(this.other).curve;
        if (!validCurve(profile)) return;
        this.draft = profileFor(profile, this.draft.unit);
        this.populate();
        this.settings(false);
        this.edit();
      };
      this.$(".follow").onclick = () =>
        this.run(this.enabled ? "turn_off" : "turn_on");
      this.$(".apply-now").onclick = () => this.run("resume_curve");
      for (const btn of this.dialog.querySelectorAll("[data-run]")) {
        btn.onclick = () => this.run(btn.dataset.run);
      }
      for (const btn of this.dialog.querySelectorAll("[data-shape]")) {
        btn.onclick = () => {
          this.draft.mode = btn.dataset.shape;
          this.edit();
        };
      }
      this.rows.forEach((row, i) => this.bindRow(row, this.knots[i], i));
    }

    bindRow(row, knot, i) {
      const time = row.querySelector("[type=time]");
      const field = row.querySelector("[type=number]");
      row.onfocusin = () => knot.toggleAttribute("data-highlight", true);
      row.onfocusout = () => knot.removeAttribute("data-highlight");
      knot.onfocus = () => row.toggleAttribute("data-highlight", true);
      knot.onblur = () => row.removeAttribute("data-highlight");
      time.oninput = () => {
        this.draft.points[i].time = time.value;
        this.edit();
      };
      field.oninput = () => {
        this.draft.points[i].temperature = field.valueAsNumber;
        this.edit();
      };
      field.onfocus = () => field.select();
      const adjust = (steps) => {
        const value = field.valueAsNumber;
        const current = Number.isFinite(value)
          ? value
          : (this.initial.points[i]?.temperature ?? this.base);
        this.change(i, current + steps * this.step);
      };
      row
        .querySelectorAll("button")
        .forEach((button, j) => (button.onclick = () => adjust(j ? 1 : -1)));
      knot.onkeydown = (event) => {
        const step = {
          ArrowLeft: -1,
          ArrowDown: -1,
          ArrowRight: 1,
          ArrowUp: 1,
          PageUp: 5,
          PageDown: -5,
        }[event.key];
        if (step) {
          event.preventDefault();
          adjust(step);
        } else if (event.key === "Home" || event.key === "End") {
          event.preventDefault();
          this.change(i, event.key === "Home" ? this.min : this.max);
        }
      };
      // Keep pointer capture on the original handle as the chart redraws.
      knot.onpointerdown = (event) => {
        if (
          !event.isPrimary ||
          event.button !== 0 ||
          this.busy ||
          !validCurve(this.draft)
        )
          return;
        knot.setPointerCapture(event.pointerId);
        knot.toggleAttribute("data-dragging", true);
        // Re-fitting to a changing maximum or minimum would move all the
        // other handles instead of the point under the user's finger.
        const { range, center } = geometry(this.draft);
        const height = this.$(".plot").getBoundingClientRect().height;
        this.drag = {
          id: event.pointerId,
          range,
          center,
          pixels: Math.max(4, (54 * height * this.step) / (114 * range)),
          y: event.clientY,
          value: this.draft.points[i].temperature,
        };
      };
      knot.onpointermove = (event) => {
        if (
          this.drag?.id !== event.pointerId ||
          !knot.hasPointerCapture(event.pointerId)
        )
          return;
        const steps = Math.round(
          (this.drag.y - event.clientY) / this.drag.pixels,
        );
        const target = this.drag.value + steps * this.step;
        if (target !== this.draft.points[i].temperature) this.change(i, target);
      };
      knot.onlostpointercapture = () => {
        knot.removeAttribute("data-dragging");
        this.drag = null;
        if (this.dialog.open) this.draw();
      };
    }

    change(i, value) {
      const temp = Math.max(
        this.min,
        Math.min(this.max, Math.round(value / this.step) * this.step),
      );
      this.draft.points[i].temperature = temp;
      this.rows[i].querySelector("[type=number]").value = temp;
      this.edit();
    }

    settings(open) {
      this.$(".settings").ariaExpanded = String(open);
      this.$("#curve-settings").hidden = !open;
      // Keep the quick edits and Save reachable on short screens.
      this.dialog.scrollTop = open ? this.dialog.scrollHeight : 0;
    }
    get other() {
      return this.side === "left" ? "right" : "left";
    }
    get enabled() {
      return this.card.value(this.side + "_follow_curve") === "on";
    }
    data(side) {
      return this.card.state(side + "_curve_phase")?.attributes ?? {};
    }
    name(side) {
      return this.card.$("[data-side=" + side + "] h3").textContent;
    }
    available(side) {
      return (
        isLive(this.card.state(side + "_follow_curve")) &&
        isLive(this.card.state(side + "_curve_phase"))
      );
    }
    summary(side, detail = false) {
      const data = this.data(side);
      const date = new Date(data.next_at);
      const next =
        data.next_at && Number.isFinite(+date)
          ? clockLabel(this.card._hass, date)
          : "";
      const nextTemp = number(data.next_temperature);
      if (!validCurve(data.curve)) return "Set curve";
      if (data.status === "off") return "Curve off";
      if (data.status === "hold")
        return next ? "Hold until " + next : "On hold";
      if (data.status === "skipped") return "Skipped tonight";
      if (data.status === "paused") return "Paused";
      if (data.status === "reconnecting") return "Reconnecting…";
      if (data.status === "starting") return "Starting…";
      if (data.status === "scheduled") {
        const start = next ? "Starts at " + next : "Starts at bedtime";
        return detail && nextTemp !== null
          ? start + " · " + setpoint(nextTemp, this.card.unit) + this.card.unit
          : start;
      }
      if (data.status === "waiting" && !next) return "Waiting for power";
      if (data.daytime_pending && next && nextTemp !== null) {
        const temp = setpoint(nextTemp, this.card.unit);
        return detail
          ? temp + this.card.unit + " when empty or by " + next
          : temp + "° by " + next;
      }
      if (next && nextTemp !== null)
        return setpoint(nextTemp, this.card.unit) + "° at " + next;
      return "View curve";
    }

    render() {
      // Older integrations and beds with disabled curve entities keep their controls.
      this.bar.hidden = !SIDES.some((side) => this.available(side));
      for (const side of SIDES) {
        const button = this.bar.querySelector("[data-plan=" + side + "]");
        button.hidden = !this.available(side);
        const name = this.name(side);
        const tab = this.$("[data-choose=" + side + "] span");
        if (tab.textContent !== name) tab.textContent = name;
        this.$("[data-choose=" + side + "]").disabled =
          button.hidden || !!this.busy;
        if (button.hidden) continue;
        const info = this.data(side);
        const summary = this.summary(side);
        const tone = this.card.$("[data-side=" + side + "]").dataset.tone;
        const valid = validCurve(info.curve);
        const path = valid
          ? geometry(info.curve).path
          : "M18 35H120V75H215V50H295V20H334";
        button.dataset.status = info.status;
        button.dataset.tone = tone;
        button.querySelector("path").setAttribute("d", path);
        const text = button.querySelector("span");
        if (text.textContent !== summary) text.textContent = summary;
        label(button, name + " temperature curve");
        button.setAttribute(
          "aria-description",
          info.daytime_pending ? this.summary(side, true) : summary,
        );
      }
      if (!this.dialog.open) return;
      if (!this.available(this.side)) {
        this.close();
        return;
      }
      if (
        !this.busy &&
        !this.dirty &&
        this.revision !== this.data(this.side).revision
      ) {
        this.open(this.side);
      } else this.draw();
    }

    open(side) {
      if (this.card.preview || !this.available(side)) return;
      const data = this.data(side);
      this.side = side;
      this.session++;
      this.discard = null;
      this.drag = null;
      this.busy = false;
      this.error = "";
      this.dirty = false;
      this.saved = validCurve(data.curve);
      this.revision = data.revision;
      const unit = this.card.unit;
      [this.min, this.max, this.step] = limitsFor(unit);
      const current = this.card.limits(side).target;
      this.base =
        current === null
          ? unit === "°F"
            ? 72
            : 22
          : Math.max(
              this.min,
              Math.min(this.max, Math.round(current / this.step) * this.step),
            );
      this.initial = this.saved
        ? profileFor(data.curve, unit)
        : {
            mode: "steps",
            unit,
            points: ["22:30", "01:00", "04:30", "07:00", "09:00"].map(
              (time) => ({
                time,
                temperature: this.base,
              }),
            ),
          };
      this.draft = structuredClone(this.initial);
      this.settings(false);
      this.populate();
      this.draw();
      if (!this.dialog.open) this.dialog.showModal();
      this.dialog.scrollTop = 0;
      this.$("#curve-title").focus({ preventScroll: true });
    }

    populate() {
      const hasDaytime = !!this.draft.points[DAYTIME];
      this.$(".add-daytime").hidden = hasDaytime;
      this.$(".remove-daytime").hidden = !hasDaytime;
      this.rows.forEach((row, i) => {
        const item = this.draft.points[i];
        row.hidden = this.knots[i].hidden = !item;
        if (!item) return;
        row.querySelector("[type=time]").value = item.time;
        Object.assign(row.querySelector("[type=number]"), {
          min: this.min,
          max: this.max,
          step: this.step,
          value: item.temperature,
        });
        const knot = this.knots[i];
        knot.setAttribute("aria-valuemin", this.min);
        knot.setAttribute("aria-valuemax", this.max);
      });
      this.$(".scale").textContent = this.draft.unit;
    }

    edit() {
      this.dirty = JSON.stringify(this.initial) !== JSON.stringify(this.draft);
      this.discard = null;
      this.error = "";
      this.draw();
    }

    requestClose() {
      if (this.discard) {
        this.discard = null;
        this.draw();
        return;
      }
      this.leave(() => this.close());
    }
    leave(done) {
      if (this.busy) return;
      if (!this.dirty) {
        done();
        return;
      }
      this.discard = done;
      this.draw();
      this.$(".keep").focus();
    }
    close() {
      this.session++;
      this.drag = null;
      this.discard = null;
      this.busy = false;
      if (this.dialog.open) this.dialog.close();
    }

    graph(phase) {
      const { positions, path, night, conditional } = geometry(
        this.draft,
        this.drag,
      );
      const temps = this.draft.points.map((p) => p.temperature);
      // A flat SVG path has no bounding box for a gradient, even if the
      // separately drawn daytime step rises or falls.
      const flat = temps.slice(0, DAYTIME).every((t) => t === temps[0]);
      const line = this.$(".line");
      line.setAttribute("d", night);
      this.$(".daytime-line").setAttribute("d", conditional);
      line.setAttribute("stroke", flat ? "#b4c4ff" : "url(#line)");
      this.$(".under").setAttribute("d", path + " V113 H26Z");
      this.knots.forEach((knot, i) => {
        if (!positions[i]) return;
        const { x, y } = positions[i];
        const temp = temps[i];
        const color = y < 46 ? "#ffb79d" : y > 70 ? "#94d3ff" : "#c0c9ff";
        this.rows[i].style.setProperty("--dot", color);
        knot.style.setProperty("--dot", color);
        knot.style.left = (x / 352) * 100 + "%";
        knot.style.top = (y / 114) * 100 + "%";
        const previous = positions[i - 1];
        const descending =
          i > 0 &&
          (this.draft.mode === "steps" || i === DAYTIME) &&
          y > previous.y;
        knot.toggleAttribute("data-below", y < 27 || (descending && y < 88));
        const current = phase === PHASE_IDS[i] ? "time" : "false";
        knot.setAttribute("aria-current", current);
        this.rows[i].setAttribute("aria-current", current);
        knot.querySelector("span").textContent = temp + "°";
        knot.setAttribute("aria-valuenow", temp);
        knot.setAttribute("aria-valuetext", temp + this.draft.unit);
      });
    }

    draw() {
      const side = this.side,
        data = this.data(side);
      const conflict = !this.busy && this.revision !== data.revision;
      const valid = validCurve(this.draft);
      const edit = !this.saved || this.dirty;
      const disconnected = this.card._hass?.connected === false;
      const locked = !!this.busy || !!this.discard || disconnected;
      const { on, ready } = this.card.limits(side);
      const running = on && ready;
      const canSchedule =
        data.starts_at_bedtime === true &&
        ready &&
        !on &&
        ["SYSTEM_ON", "SYSTEM_OFF"].includes(this.card.value("system"));
      const unsafe =
        this.card.offline ||
        this.card.fault ||
        this.card.value("check_water") === "on";
      const stopped = ["hold", "paused", "skipped"].includes(data.status);
      const other = this.data(this.other);
      this.$(".copy").hidden = !validCurve(other.curve);
      this.$(".copy").textContent = "Copy from " + this.name(this.other);
      for (const choice of this.dialog.querySelectorAll("[data-choose]")) {
        choice.setAttribute("aria-pressed", choice.dataset.choose === side);
        choice.disabled = !!this.busy || !this.available(choice.dataset.choose);
      }
      for (const shape of this.dialog.querySelectorAll("[data-shape]")) {
        shape.setAttribute(
          "aria-pressed",
          shape.dataset.shape === this.draft.mode,
        );
      }
      this.dialog
        .querySelectorAll(
          ".point input,.curve-options button,#curve-settings button",
        )
        .forEach((input) => (input.disabled = locked));
      this.$(".add-daytime").disabled = locked || !valid;
      for (const btn of this.dialog.querySelectorAll(
        "[data-shift],[data-temp]",
      )) {
        const d = Number(btn.dataset.temp ?? 0) * this.step;
        btn.disabled =
          locked ||
          !valid ||
          this.draft.points.some(
            (p) => p.temperature + d < this.min || p.temperature + d > this.max,
          );
        if (d) btn.textContent = (d < 0 ? "−" : "+") + this.step + "°";
      }
      this.$(".plot").inert = locked;
      this.$(".close-night").disabled = !!this.busy;
      let temperatureError = false;
      this.rows.forEach((row, i) => {
        if (!this.draft.points[i]) return;
        const { temperature: temp, time } = this.draft.points[i];
        const wrong =
          !Number.isFinite(temp) ||
          temp < this.min ||
          temp > this.max ||
          !Number.isInteger(temp / this.step);
        row.querySelector("[type=number]").setAttribute("aria-invalid", wrong);
        row
          .querySelector("label")
          .style.setProperty("--width", String(temp).length * 0.5 + "ch");
        const [less, more] = row.querySelectorAll("button");
        less.disabled = locked || temp <= this.min;
        more.disabled = locked || temp >= this.max;
        temperatureError ||= wrong;
        const offset = (t) =>
          (minutes(t) - minutes(this.draft.points[0].time) + 1440) % 1440;
        row
          .querySelector("[type=time]")
          .setAttribute(
            "aria-invalid",
            !time ||
              (i > 0 && offset(time) <= offset(this.draft.points[i - 1].time)),
          );
      });
      if (valid) {
        const live =
          !edit &&
          (["following", "hold"].includes(data.status) ||
            data.daytime_pending ||
            this.card.value(side + "_curve_phase") === "daytime");
        this.graph(live ? this.card.value(side + "_curve_phase") : null);
      }
      this.$(".curve-save").hidden = !edit || !!this.discard;
      this.$(".curve-run").hidden = edit || !!this.discard;
      this.$(".discard").hidden = !this.discard;
      this.$(".cancel").disabled = !!this.busy;
      this.$(".save").disabled = locked || !valid || conflict;
      this.$(".save").textContent =
        this.busy === "save_curve" ? "Saving…" : "Save curve";
      this.$(".conflict").hidden = !conflict || !!this.discard;
      const message = this.$(".curve-message");
      message.textContent = conflict
        ? "This curve changed on another screen."
        : disconnected
          ? "Home Assistant disconnected."
          : !valid
            ? temperatureError
              ? `Use ${this.min}–${this.max}${this.draft.unit} in ${this.step}° steps.`
              : this.draft.points[DAYTIME]
                ? "Set times in order, with Daytime after Wake-up and before the next bedtime."
                : "Set four times in order, within 24 hours of bedtime."
            : this.error;
      message.hidden = !message.textContent || !!this.discard;
      const follow = this.$(".follow");
      follow.setAttribute("aria-checked", this.enabled);
      follow.disabled = locked || (!this.enabled && unsafe);
      this.$(".when").textContent = this.enabled
        ? this.summary(side, true)
        : data.starts_at_bedtime === true
          ? "Turns this side on at bedtime"
          : "Off";
      // Saving an edit never changes the bed. Offer the new target separately
      // when the running side still has a different temperature set.
      const apply = this.$(".apply-now");
      const planned = number(data.planned_temperature);
      const wanted =
        planned === null ? null : setpoint(planned, this.card.unit);
      apply.hidden =
        !this.enabled ||
        data.status !== "following" ||
        !running ||
        wanted === null ||
        wanted === this.card.limits(side).target;
      apply.disabled = locked || unsafe;
      if (!apply.hidden) apply.textContent = "Use " + wanted + "° now";
      for (const btn of this.dialog.querySelectorAll("[data-run]")) {
        const op = btn.dataset.run;
        btn.hidden =
          !this.enabled ||
          (op === "resume_curve"
            ? !stopped
            : op === "hold_curve"
              ? data.status !== "following"
              : data.status === "skipped" || data.status === "paused");
        const rearm = op === "resume_curve" && canSchedule;
        btn.disabled =
          locked || (op !== "skip_tonight" && (unsafe || (!running && !rearm)));
        if (rearm)
          btn.setAttribute("aria-description", "Starts at next bedtime");
        else btn.removeAttribute("aria-description");
      }
    }

    save() {
      if (!validCurve(this.draft) || this.$(".save").disabled) return;
      const curve = structuredClone(this.draft);
      // A time-only edit must not round stored targets after a unit change.
      if (
        this.saved &&
        curve.points.every(
          (p, i) => p.temperature === this.initial.points[i]?.temperature,
        )
      ) {
        const original = this.data(this.side).curve;
        if (validCurve(original)) {
          curve.unit = original.unit;
          curve.points.forEach(
            (p, i) => (p.temperature = original.points[i].temperature),
          );
        }
      }
      this.run("save_curve", {
        ...curve,
        expected_revision: this.revision,
      });
    }

    async run(action, data = {}) {
      if (
        this.busy ||
        this.card.preview ||
        !this.dialog.open ||
        this.card._hass?.connected === false
      )
        return;
      const entity_id = this.card.ids[this.side + "_follow_curve"];
      if (!entity_id) return;
      const session = this.session;
      this.busy = action;
      this.error = "";
      this.draw();
      const domain = action.startsWith("turn_") ? "switch" : PLATFORM;
      try {
        await this.card._hass.callService(domain, action, {
          entity_id,
          ...data,
        });
        if (session !== this.session) return;
        if (action === "save_curve") {
          this.saved = true;
          this.dirty = false;
          this.initial = structuredClone(this.draft);
          this.revision++;
          this.settings(false);
        }
      } catch (error) {
        if (session === this.session)
          this.error =
            error?.message || "Could not update the curve. Try again.";
      } finally {
        if (session === this.session) {
          this.busy = false;
          this.draw();
        }
      }
    }
  }

  class OrionSleepCard extends HTMLElement {
    static getStubConfig(hass) {
      const devices = beds(hass?.entities);
      return devices.size === 1
        ? { device_id: devices.keys().next().value }
        : {};
    }

    static getConfigForm() {
      const labels = {
        device_id: "Orion bed",
        title: "Title",
        left_name: SIDE_LABELS.left + " side",
        right_name: SIDE_LABELS.right + " side",
        match_sleep_entities: "Match pillows to Home Assistant sides",
        show_vitals: "Show heart and breathing rates",
      };
      return {
        schema: [
          {
            name: "device_id",
            selector: { device: { filter: { integration: PLATFORM } } },
          },
          { name: "title", selector: { text: {} } },
          {
            name: "",
            type: "grid",
            schema: SIDES.map((side) => ({
              name: side + "_name",
              selector: { text: {} },
            })),
          },
          {
            name: "match_sleep_entities",
            default: false,
            selector: { boolean: {} },
          },
          { name: "show_vitals", default: true, selector: { boolean: {} } },
        ],
        computeLabel: ({ name }) => labels[name],
      };
    }

    getCardSize() {
      return this.offsetHeight ? Math.ceil(this.offsetHeight / 50) : 8;
    }
    getGridOptions() {
      return { columns: 12, rows: "auto", min_columns: 8 };
    }

    constructor() {
      super();
      const root = this.attachShadow({ mode: "open" });
      // Only static markup goes into innerHTML. Names and readings use textContent.
      root.innerHTML = `<style>${style}</style>${markup}`;
      this.$ = (selector) => root.querySelector(selector);
      this.buttons = {};
      for (const button of root.querySelectorAll("button")) {
        const side = button.closest("section")?.dataset.side;
        const action = button.dataset.action;
        this.buttons[side ? side + "_" + action : action] = button;
        button.addEventListener("click", () => this.action(action, side));
      }
      const settings = (this.settingsDialog = this.$("#bed-settings"));
      settings.addEventListener("keydown", (event) => event.stopPropagation());
      settings.addEventListener("click", (event) => {
        if (event.target !== settings) return;
        const { left, right, top, bottom } = settings.getBoundingClientRect();
        if (
          event.clientX < left ||
          event.clientX > right ||
          event.clientY < top ||
          event.clientY > bottom
        )
          settings.close();
      });
      settings.addEventListener("close", () => {
        if (!settings.open) this.$(".panel").append(this.$(".error"));
      });
      root.addEventListener("keydown", (event) => {
        if (
          event.key === "Escape" &&
          this.buttons.details.ariaExpanded === "true"
        ) {
          event.stopPropagation();
          this.buttons.details.ariaExpanded = "false";
          this.buttons.details.focus();
        }
      });
      this.pending = new Map();
      this.drafts = new Map();
      this.ids = {};
      this.curvePanel = new CurvePanel(this);
    }

    connectedCallback() {
      this.visibility = new IntersectionObserver(([entry]) => {
        this.$(".bed").toggleAttribute("data-paused", !entry.isIntersecting);
      });
      this.visibility.observe(this);
      this.render();
    }
    disconnectedCallback() {
      this.settingsDialog.close();
      this.curvePanel.close();
      this.visibility.disconnect();
      this.cancelDrafts();
    }

    setConfig(config) {
      for (const key of ["device_id", "title", "left_name", "right_name"]) {
        if (config[key] != null && typeof config[key] !== "string")
          throw new Error(`${key} must be text`);
      }
      for (const key of ["show_vitals", "match_sleep_entities"]) {
        if (config[key] != null && typeof config[key] !== "boolean")
          throw new Error(`${key} must be true or false`);
      }
      this.cancelDrafts();
      this.config = config;
      this.selectDevice();
      this.render();
    }

    set hass(next) {
      const old = this._hass;
      this._hass = next;
      if (!next) {
        this.settingsDialog.close();
        this.curvePanel.close();
        this.cancelDrafts();
        this.$(".panel").hidden = true;
        return;
      }
      if (!this.config) return;
      if (!old || next.entities !== old.entities) this.selectDevice();
      else if (
        old.connected === next.connected &&
        old.config === next.config &&
        old.devices === next.devices &&
        old.areas === next.areas &&
        Object.values(this.ids).every(
          (id) => old.states?.[id] === next.states?.[id],
        )
      )
        return;
      this.render();
    }

    selectDevice() {
      if (!this._hass) return;
      const devices = beds(this._hass.entities);
      const id =
        this.config.device_id?.trim() ||
        (devices.size === 1 ? devices.keys().next().value : undefined);
      const ids = devices.get(id);
      // The left column controls Orion Right. Optionally give it HA Left's
      // sleep readings. This fresh, card-local map also drives history links.
      if (ids && this.config.match_sleep_entities) {
        for (const metric of ["occupancy", "heart", "breathing"]) {
          const left = "left_" + metric;
          const right = "right_" + metric;
          [ids[left], ids[right]] = [ids[right], ids[left]];
        }
      }
      if (
        this.device !== id ||
        SIDES.some((side) => this.ids[side] !== ids?.[side])
      ) {
        this.cancelDrafts();
        this.settingsDialog.close();
        this.curvePanel.close();
        this.pending = new Map();
        this.buttons.details.ariaExpanded = "false";
        this.error = "";
      }
      this.device = id;
      this.ids = ids ?? {};
      this.$(".panel").hidden = !ids;
      this.$(".empty").hidden = !!ids;
      if (!ids)
        this.$(".empty").textContent = id
          ? "The selected Orion bed is unavailable. Check the card settings."
          : devices.size
            ? "Choose an Orion bed in the card settings."
            : "Add an Orion Sleep Local device to display the bed.";
    }

    state(key) {
      return this._hass?.states?.[this.ids[key]];
    }
    value(key) {
      const s = this.state(key);
      return isLive(s) ? s.state : undefined;
    }
    get unit() {
      return this._hass.config?.unit_system?.temperature === "°F" ? "°F" : "°C";
    }
    get fault() {
      return (
        this.value("safety_problem") === "on" || this.value("fault") === "on"
      );
    }
    get offline() {
      return (
        this._hass?.connected === false ||
        ![...SIDES, "system", "humidity"].some((key) => isLive(this.state(key)))
      );
    }

    render() {
      const hass = this._hass;
      if (!this.config || !hass || !this.device || this.$(".panel").hidden)
        return;
      const device = hass.devices?.[this.device];
      this.$("header h2").textContent =
        this.config.title?.trim() ||
        device?.name_by_user ||
        hass.areas?.[device?.area_id]?.name ||
        "Orion Sleep";
      const humidity = number(this.value("humidity"));
      const drop = this.buttons.humidity;
      drop.hidden = humidity === null || this.offline;
      drop.querySelector("span").textContent = `${Math.round(humidity)}%`;
      label(drop, `Room humidity, ${Math.round(humidity)}%`);

      const warning = this.offline
        ? "Bed offline"
        : [
            this.value("safety_problem") === "on"
              ? "Safety fault"
              : this.fault
                ? "Hub fault"
                : "",
            this.value("check_water") === "on" ? "Check water" : "",
            this.value("system") === "PENDING_ON" ? "Starting" : "",
          ]
            .filter(Boolean)
            .join(" · ");
      for (const notice of this.shadowRoot.querySelectorAll(".notice")) {
        notice.hidden = !warning;
        notice.textContent = warning;
      }
      this.$(".error").hidden = !this.error;
      this.$(".error span").textContent = this.error || "";

      for (const side of SIDES) this.renderSide(side);
      this.curvePanel.render();
      const {
        follow_occupancy: follow,
        quiet_mode: quiet,
        hub_light: light,
        turn_off_both: off,
      } = this.buttons;
      const mode = this.state("follow_occupancy");
      const busy = this.pending.has("follow_occupancy");
      follow.hidden = !mode;
      follow.disabled = hass.connected === false || !isLive(mode) || busy;
      follow.setAttribute("aria-checked", mode?.state === "on");
      follow.setAttribute("aria-busy", busy);
      const delay = number(mode?.attributes?.auto_off_delay);
      follow.title = delay
        ? `Both sides turn on when someone gets in and turn off ${delay} ${delay === 1 ? "second" : "seconds"} after everyone leaves. Temperature curves take priority.`
        : "Start both sides on arrival and turn them off when the bed stays empty.";
      follow.setAttribute("aria-description", follow.title);
      const isQuiet = !this.offline && this.value("quiet_mode") === "on";
      quiet.disabled =
        this.offline ||
        !isLive(this.state("quiet_mode")) ||
        this.pending.has("quiet_mode");
      quiet.setAttribute("aria-checked", isQuiet);
      quiet.setAttribute("aria-busy", this.pending.has("quiet_mode"));
      label(quiet, "Quiet mode");
      const lit = this.value("hub_light") === "on";
      light.disabled = this.offline || !isLive(this.state("hub_light"));
      light.dataset.lit = lit && !light.disabled;
      label(light, "Hub light, color and brightness");
      const lamp = this.$(".lamp");
      const attrs = this.state("hub_light")?.attributes;
      const brightness = number(attrs?.brightness);
      const level = light.disabled
        ? "Unavailable"
        : !lit
          ? "Off"
          : brightness === null
            ? "On"
            : Math.round((brightness / 255) * 100) + "%";
      light.querySelector(".brightness").textContent = level;
      light.setAttribute("aria-description", level);
      const rgb = attrs?.rgb_color;
      lamp.style.color =
        Array.isArray(rgb) &&
        rgb.length === 3 &&
        rgb.every((v) => Number.isInteger(v) && v >= 0 && v <= 255)
          ? `rgb(${rgb.join(",")})`
          : "";
      lamp.style.opacity =
        lit && !light.disabled
          ? Math.min(1, 0.3 + (brightness ?? 255) / 255)
          : 0;

      // Button entities can be "unknown" until the first press.
      off.disabled =
        this.offline ||
        !this.state("turn_off_both") ||
        this.state("turn_off_both").state === "unavailable" ||
        this.pending.has("turn_off_both") ||
        SIDES.every(
          (s) =>
            this.value(s) === "off" &&
            this.state(s)?.attributes?.control_enabled !== true,
        );
      off.setAttribute("aria-busy", this.pending.has("turn_off_both"));
      label(off, "Turn off both sides");
    }

    limits(side) {
      const state = this.state(side);
      const attrs = state?.attributes;
      const min = number(attrs?.min_temp);
      const max = number(attrs?.max_temp);
      const on = this.value(side) === "heat_cool";
      const ready = !this.offline && (on || this.value(side) === "off");
      const target = ready ? number(attrs?.temperature) : null;
      const current = ready ? number(attrs?.current_temperature) : null;
      const valid =
        target !== null &&
        min !== null &&
        max !== null &&
        target >= min &&
        target <= max;
      const blocked =
        this.pending.has(side) || this.pending.has("turn_off_both");
      // HA reports whole degrees for this climate entity in Fahrenheit.
      const step =
        this.unit === "°F" ? 1 : number(attrs?.target_temp_step) || 0.5;
      return {
        on,
        ready,
        target,
        current,
        min,
        max,
        step,
        valid,
        canSet: valid && on && !this.fault && !blocked,
        canPower: ready && !blocked && (on || (valid && !this.fault)),
      };
    }

    // Orion hasn't documented actuator direction. Only infer demand from
    // confirmed telemetry. A draft or an in-flight command is not a reading.
    tone(side, { on, ready, valid, target, current }) {
      if (!ready || !on) return "inactive";
      if (this.fault || this.value("system") !== "SYSTEM_ON") return "neutral";
      const action = this.state(side)?.attributes?.hvac_action;
      if (action !== undefined) {
        if (action === "heating") return "warm";
        if (action === "cooling") return "cool";
        return "neutral";
      }
      if (!valid || current === null) return "neutral";
      const delta = target - current;
      if (Math.abs(delta) < (this.unit === "°F" ? 0.9 : 0.5)) return "neutral";
      return delta < 0 ? "cool" : "warm";
    }

    renderSide(side) {
      const limits = this.limits(side);
      const { on, ready, target, current, min, max, canSet, canPower } = limits;
      const draft = this.drafts.get(side);
      if (
        draft &&
        (!canSet || draft.base !== target || draft.unit !== this.unit)
      )
        this.cancelDraft(side);
      const submitting = this.pending.get(side);
      const shown = canSet
        ? (this.drafts.get(side)?.temperature ?? target)
        : on && ready && !this.fault && submitting?.unit === this.unit
          ? (submitting.temperature ?? target)
          : target;
      const zone = this.$(`[data-side="${side}"]`);
      const name = this.config[side + "_name"]?.trim() || SIDE_LABELS[side];
      const button = (action) => this.buttons[side + "_" + action];
      const tone = this.tone(side, limits);
      zone.dataset.tone = tone;
      this.$(`[data-pad="${side}"]`).dataset.tone = tone;
      zone.querySelector("h3").textContent = name;
      const sensor = this.offline ? undefined : this.state(side + "_occupancy");
      const occupancy = sensor?.state;
      const overlap =
        occupancy === "unknown" && sensor.attributes?.possible_echo === true;
      // Occupancy describes the sensor location, independently of who owns
      // the side or whether its temperature control is running.
      const pillow = this.$(`[data-pillow="${side}"]`);
      const presence =
        occupancy === "on"
          ? "occupied"
          : occupancy === "off"
            ? "empty"
            : "unknown";
      const title = pillow.querySelector("title");
      const description = overlap
        ? "possible signal overlap"
        : presence === "unknown"
          ? "occupancy unavailable"
          : presence;
      const caption = SIDE_LABELS[side] + " side " + description;
      if (pillow.dataset.occupancy !== presence)
        pillow.dataset.occupancy = presence;
      if (title.textContent !== caption) title.textContent = caption;
      const status = zone.querySelector(".occupancy");
      status.textContent = overlap
        ? "Signal overlap"
        : occupancy === "on"
          ? "In bed"
          : occupancy === "off"
            ? "Empty"
            : "";
      status.hidden = !status.textContent;
      const temp = button("power");
      temp.disabled = !canPower;
      temp.setAttribute("aria-pressed", on && ready);
      temp.querySelector("span").textContent = shown ?? "—";
      temp.querySelector("sup").textContent = shown === null ? "" : this.unit;
      temp.dataset.digits = String(shown ?? "").length;
      temp.setAttribute(
        "aria-busy",
        this.drafts.has(side) ||
          this.pending.has(side) ||
          this.pending.has("turn_off_both"),
      );
      const activity =
        tone === "warm" ? "Heating" : tone === "cool" ? "Cooling" : "";
      if (activity) {
        const reported = this.state(side).attributes.hvac_action;
        temp.setAttribute(
          "aria-description",
          reported ? activity : activity + " demand",
        );
      } else temp.removeAttribute("aria-description");
      temp.setAttribute(
        "aria-label",
        `${name} power${shown === null ? "" : ", target " + shown + this.unit}`,
      );
      temp.title = canPower
        ? on
          ? "Turn off this side"
          : "Turn on this side"
        : "";
      button("minus").disabled = !canSet || shown <= min;
      button("plus").disabled = !canSet || shown >= max;
      label(button("minus"), `Lower ${name} temperature`);
      label(button("plus"), `Raise ${name} temperature`);
      const measured = current === null ? "—" : current + this.unit;
      const reading = !ready
        ? "Unavailable"
        : `${on ? "" : "Off · "}Now ${measured}`;
      const climate = button("climate");
      zone.querySelector(".measured > span").textContent = reading;
      climate.querySelector("span").textContent = reading;
      climate.disabled = !ready;
      label(climate, `${name} climate controls`);
      climate.setAttribute("aria-description", reading);
      zone.querySelector(".vitals").hidden = this.config.show_vitals === false;
      for (const key of ["heart", "breathing"]) {
        const value =
          this.config.show_vitals !== false && occupancy === "on"
            ? number(this.value(side + "_" + key))
            : null;
        const control = button(key);
        control.querySelector("span").textContent = value ?? "—";
        control.disabled = value === null;
        const description = key === "heart" ? "heart rate" : "breathing rate";
        const unit = key === "heart" ? "bpm" : "breaths per minute";
        label(
          control,
          `${name} ${description}, ${value === null ? "unavailable" : value + " " + unit}`,
        );
      }
    }

    action(action, side) {
      if (!this.isConnected || !this.device || this.$(".panel").hidden) return;
      if (action === "details") {
        const details = this.buttons.details;
        details.ariaExpanded =
          details.ariaExpanded === "true" ? "false" : "true";
        return;
      }
      if (this.preview) return;
      if (action === "settings") {
        this.buttons.settings.focus({ preventScroll: true });
        this.settingsDialog.append(this.$(".error"));
        this.settingsDialog.showModal();
        this.settingsDialog.scrollTop = 0;
        return;
      }
      if (action === "close_settings") {
        this.settingsDialog.close();
        return;
      }
      if (action === "dismiss") {
        this.error = "";
        this.render();
        return;
      }
      if (
        (this.offline && action !== "follow_occupancy") ||
        this.buttons[side ? side + "_" + action : action].disabled
      )
        return;
      switch (action) {
        case "power":
          if (!this.limits(side).canPower) return;
          this.cancelDraft(side);
          this.send(side, this.limits(side).on ? "turn_off" : "turn_on");
          break;
        case "minus":
        case "plus":
          this.adjust(side, action === "plus" ? 1 : -1);
          break;
        case "follow_occupancy":
        case "quiet_mode":
          this.send(
            action,
            this.value(action) === "on" ? "turn_off" : "turn_on",
          );
          break;
        case "turn_off_both":
          this.cancelDrafts();
          this.send(action, "press");
          break;
        default: {
          // Give the native Home Assistant light panel the top layer and focus.
          if (action === "hub_light") this.settingsDialog.close();
          const key =
            action === "climate" ? side : side ? side + "_" + action : action;
          const entityId = this.ids[key];
          if (entityId)
            this.dispatchEvent(
              new CustomEvent("hass-more-info", {
                detail: { entityId },
                bubbles: true,
                composed: true,
              }),
            );
        }
      }
    }

    cancelDraft(side) {
      clearTimeout(this.drafts.get(side)?.timer);
      this.drafts.delete(side);
    }
    cancelDrafts() {
      for (const side of SIDES) this.cancelDraft(side);
    }

    // Combine repeated taps, but never let a delayed adjustment wake a stopped bed.
    adjust(side, direction) {
      const { canSet, target, step, min, max } = this.limits(side);
      if (!canSet) return;
      const start = this.drafts.get(side)?.temperature ?? target;
      this.cancelDraft(side);
      const temperature = Math.max(
        min,
        Math.min(max, Number((start + direction * step).toFixed(2))),
      );
      if (temperature !== target) {
        const unit = this.unit;
        const timer = setTimeout(() => {
          this.drafts.delete(side);
          const latest = this.limits(side);
          if (
            this.isConnected &&
            !this.preview &&
            latest.canSet &&
            latest.target === target &&
            unit === this.unit &&
            temperature >= latest.min &&
            temperature <= latest.max
          ) {
            this.send(side, "set_temperature", { temperature });
          } else this.render();
        }, 400);
        this.drafts.set(side, { timer, temperature, base: target, unit });
      }
      this.render();
    }

    async send(key, service, data = {}) {
      const entity_id = this.ids[key];
      const pending = this.pending;
      if (pending.has(key) || !entity_id) return;
      pending.set(key, { ...data, unit: this.unit });
      this.error = "";
      this.render();
      try {
        await this._hass.callService(entity_id.split(".")[0], service, {
          entity_id,
          ...data,
        });
      } catch (error) {
        if (this.pending === pending)
          this.error =
            error?.message ||
            "Could not confirm the change. Check the bed before trying again.";
      } finally {
        pending.delete(key);
        if (this.pending === pending) this.render();
      }
    }
  }

  customElements.define(TAG, OrionSleepCard);
  window.customCards ??= [];
  window.customCards.push({
    type: TAG,
    name: "Orion Sleep",
    preview: true,
    description:
      "View both sides of your bed and adjust each temperature independently.",
    getEntitySuggestion(hass, entityId) {
      const entry = hass.entities?.[entityId];
      if (
        entry?.platform !== PLATFORM ||
        !entry.device_id ||
        !entityId.startsWith("climate.")
      )
        return null;
      return { config: { type: "custom:" + TAG, device_id: entry.device_id } };
    },
  });
})();
