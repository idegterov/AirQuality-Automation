// Room card: climate and air quality from a Qingping monitor, plus control of the purifier in the same room.
// Required: fan (switch), level (number). Optional: name, temperature, humidity, co2, pm25, pm10, filter, mode, automation, co2_automation.
const STYLE = `
  :host { display:block; min-width:0; container-type:inline-size; }
  [hidden] { display:none !important; }
  * { box-sizing:border-box; }
  ha-card { display:block; overflow:hidden; border-radius:19px; border:1px solid #314147; background:#171f23; color:#eaf1ef; font-family:var(--ha-card-header-font-family,inherit); }
  .head { padding:16px 17px 12px; display:flex; gap:10px; align-items:center; justify-content:space-between; }
  .name { font-size:1.11rem; font-weight:730; min-width:0; overflow-wrap:anywhere; letter-spacing:-.025em; }
  .quality { flex-shrink:0; border:1px solid #385548; border-radius:24px; background:#243c31; color:#b7e6b8; font-size:.74rem; font-weight:700; padding:6px 10px; }
  .overview { display:grid; grid-template-columns:minmax(0,1.1fr) minmax(0,.9fr); gap:9px; margin:0 12px 9px; }
  .hero { padding:15px; min-width:0; border:1px solid #355342; border-radius:15px; background:radial-gradient(ellipse at 100% 100%,color-mix(in srgb,var(--hero-color,#68c926) 20%,#152720),#1b3029 74%); }
  .eyebrow { font-size:.7rem; letter-spacing:.055em; font-weight:700; color:#adcbb5; }
  .heroRow { display:flex; gap:8px; justify-content:space-between; align-items:flex-end; margin-top:8px; flex-wrap:wrap; }
  .big { display:flex; align-items:baseline; gap:5px; min-width:0; }
  .bigValue { font-size:clamp(2.45rem,7cqw,3.25rem); line-height:1; font-weight:750; color:var(--hero-color,#c0eda9); letter-spacing:-.055em; }
  .bigUnit { font-size:.74rem; color:#b5cdbb; white-space:nowrap; }
  .heroAside { font-size:.72rem; line-height:1.35; color:#b3c8b9; }
  .heroAside b { color:#e8f3e7; font-weight:650; }
  .track { height:5px; margin:14px 2px 0; border-radius:9px; position:relative; background:linear-gradient(90deg,#64bf75 0%,#8ed56c 25%,#e4c55a 40%,#f19b4e 65%,#e26858 84%,#b44472 100%); }
  .marker { position:absolute; top:-4px; height:13px; width:4px; background:#fff; border-radius:4px; transform:translateX(-50%); box-shadow:0 0 0 2px #ffffff55; }
  .guide { margin-top:10px; color:#b3c9ba; font-size:.69rem; }
  .purifierPane { min-width:0; padding:15px; border:1px solid #314047; border-radius:15px; background:#1c282e; display:flex; flex-direction:column; justify-content:space-between; gap:12px; }
  .states { display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin-top:9px; }
  .pill { border:1px solid #3a4749; border-radius:20px; color:#b7c5c1; font-size:.69rem; padding:4px 8px; }
  .pill.on { background:#223b2e; border-color:#41634b; color:#a6e4b4; }
  .pill.paused { background:#493b22; border-color:#766037; color:#ffd28b; }
  .summaryRow { display:flex; align-items:baseline; justify-content:space-between; gap:8px; font-size:.74rem; color:#a6bcb9; }
  .summaryRow strong { font-size:.94rem; font-variant-numeric:tabular-nums; font-weight:650; color:#e6f0ec; white-space:nowrap; }
  .grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; padding:0 12px 12px; }
  .tile { min-width:0; padding:11px 9px; border:1px solid #293539; border-radius:12px; background:#222c30; text-align:center; }
  .tile .k { color:#9caeac; font-size:.72rem; }
  .tile .v { margin:6px 0 5px; font-weight:720; letter-spacing:-.025em; font-size:clamp(.92rem,2.75cqw,1.2rem); white-space:normal; overflow-wrap:anywhere; }
  .tile .s { color:#acbdb7; font-size:.67rem; }
  .bar { height:4px; border-radius:5px; background:#384548; overflow:hidden; margin-top:9px; }
  .bar i { display:block; height:100%; border-radius:5px; }
  .footer { border-top:1px solid #2c383b; padding:13px 14px 14px; }
  .ctl { display:flex; gap:10px; align-items:center; margin-bottom:13px; }
  .ctl button { background:#08a0b9; color:#fff; border:0; border-radius:11px; padding:10px 14px; font-size:.88rem; font-weight:650; font-family:inherit; min-height:42px; cursor:pointer; white-space:nowrap; }
  .ctl button:hover:not(:disabled) { background:#10b4cd; }
  .ctl button:disabled { opacity:.4; cursor:not-allowed; }
  .ctl input[type=range] { flex:1; min-width:50px; width:100%; accent-color:#26b2c3; cursor:pointer; }
  .ctl input[type=range]:disabled { opacity:.5; cursor:not-allowed; }
  .ctl .speed { color:#dce9e5; min-width:18px; text-align:right; font-variant-numeric:tabular-nums; }
  .controlsBox { border:1px solid #304048; border-radius:14px; background:#1c282e; padding:0 12px; margin-bottom:14px; }
  .toggleRow { min-width:0; display:flex; align-items:center; gap:10px; padding:11px 0; cursor:pointer; }
  .toggleRow + .toggleRow { border-top:1px solid #344148; }
  .controlIcon { flex:0 0 34px; height:34px; display:grid; place-items:center; border-radius:10px; background:#273940; font-size:1.1rem; color:#75cddd; font-weight:700; line-height:1; }
  .controlIcon.co2 { font-size:.66rem; border:1px solid #38505a; }
  .controlCopy { flex:1; min-width:0; display:flex; flex-direction:column; gap:3px; }
  .controlCopy strong { color:#eaf1ef; font-size:.83rem; font-weight:670; }
  .controlCopy small { color:#9caeac; font-size:.7rem; line-height:1.3; }
  .toggleRow input { appearance:none; -webkit-appearance:none; position:relative; flex:0 0 43px; width:43px; height:25px; margin:0; border:1px solid #607078; border-radius:16px; background:#4a555e; cursor:pointer; transition:background .18s; }
  .toggleRow input::after { content:""; position:absolute; top:2px; left:2px; height:19px; width:19px; border-radius:50%; background:#f8fbfb; box-shadow:0 1px 3px #0005; transition:transform .18s; }
  .toggleRow input:checked { border-color:#0faac0; background:#0baabe; }
  .toggleRow input:checked::after { transform:translateX(18px); }
  .toggleRow input:disabled { opacity:.45; cursor:not-allowed; }
  .ctl button:focus-visible, .ctl input:focus-visible, .toggleRow input:focus-visible { outline:2px solid #b8e6d5; outline-offset:3px; }
  .filterLine { display:flex; justify-content:space-between; gap:8px; color:#aabeb7; font-size:.74rem; }
  .filterLine strong { color:#dcebe4; }
  .note { color:#7f9890; font-size:.66rem; margin-top:10px; line-height:1.4; }
  @container (max-width:470px) {
    .overview { grid-template-columns:1fr; }
    .grid { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .heroRow { flex-wrap:nowrap; }
    .footer { padding:12px; }
  }
  @container (max-width:310px) {
    .head { padding:13px 12px 10px; }
    .hero { padding:12px; }
    .tile { padding:9px 6px; }
    .heroAside { text-align:right; }
    .controlCopy small { font-size:.66rem; }
  }
  @media(prefers-reduced-motion:reduce) { .toggleRow input,.toggleRow input::after { transition:none; } }
`;

const HTML = `<style>${STYLE}</style>
  <ha-card>
    <div class="head"><span id="name" class="name"></span><span id="quality" class="quality">Unavailable</span></div>
    <div class="overview">
      <div class="hero" id="heroArea">
        <div class="eyebrow">PM2.5</div>
        <div class="heroRow">
          <div class="big"><span class="bigValue" id="pm25">–</span><span class="bigUnit" id="pm25unit">µg/m³</span></div>
          <div class="heroAside"><b id="pmstate">No data</b></div>
        </div>
        <div class="track" aria-hidden="true"><i class="marker" id="pm25marker" hidden></i></div>
        <div class="guide" id="pm25who">No data</div>
        <div class="guide" id="comparison">Outdoor unavailable</div>
      </div>
      <div class="purifierPane">
        <div>
          <div class="eyebrow">PURIFIER</div>
          <div class="states"><span class="pill" id="autostate"></span><span class="pill" id="state"></span></div>
        </div>
        <div class="summaryRow"><span>Fan speed</span><strong id="speedSummary">–</strong></div>
      </div>
    </div>
    <div class="grid">
      <div class="tile"><div class="k">CO₂</div><div class="v" id="co2"></div><div class="s" id="co2status"></div><div class="bar"><i id="co2bar"></i></div></div>
      <div class="tile"><div class="k">Temp</div><div class="v" id="temp"></div><div class="s" id="tempstatus"></div><div class="bar"><i id="tempbar"></i></div></div>
      <div class="tile"><div class="k">Humidity</div><div class="v" id="hum"></div><div class="s" id="humstatus"></div><div class="bar"><i id="humbar"></i></div></div>
      <div class="tile"><div class="k">PM10</div><div class="v" id="pm10"></div><div class="s" id="pm10who"></div><div class="bar"><i id="pm10bar"></i></div></div>
    </div>
    <div class="footer">
      <div class="ctl"><button id="power" type="button"></button><input id="level" type="range" aria-label="Purifier fan level"><span id="levelv" class="speed"></span></div>
      <div class="controlsBox">
        <label class="toggleRow" id="autoRow"><span class="controlIcon" aria-hidden="true">≋</span><span class="controlCopy"><strong>Air automation</strong><small>Automatic purifier control</small></span><input id="auto" type="checkbox" role="switch" aria-label="Air automation"></label>
        <label class="toggleRow" id="co2Row"><span class="controlIcon co2" aria-hidden="true">CO₂</span><span class="controlCopy"><strong>CO₂ alerts</strong><small id="co2Hint">Notification · Above 1,000 ppm</small></span><input id="co2toggle" type="checkbox" role="switch" aria-label="CO2 ventilation alerts"></label>
      </div>
      <div class="filterLine"><span>Filter remaining</span><strong id="filter"></strong></div>
      <div class="bar"><i id="filterbar"></i></div>
      <div class="note">WHO PM guidelines are 24h averages; readings are live snapshots.</div>
    </div>
  </ha-card>
`;

const GREEN = "#43a047", ORANGE = "#fb8c00", RED = "#e53935";
// Fallback for existing UI-stored cards still containing the legacy shared 'override' field.
const ROOM_AUTOMATION = {
  "switch.xiaomi_sg_example_b_cpa4_on_p_2_1": "input_boolean.air_automation_room_b_enabled",
  "switch.xiaomi_sg_example_a_cpa4_on_p_2_1": "input_boolean.air_automation_room_a_enabled",
};
const ROOM_CO2_IDS = {
  "switch.xiaomi_sg_example_b_cpa4_on_p_2_1": "air_co2_ventilation_room_b",
  "switch.xiaomi_sg_example_a_cpa4_on_p_2_1": "air_co2_ventilation_room_a",
};
const ready = (st) => Boolean(st) && st.state !== "unknown" && st.state !== "unavailable";
const band = (v, warn, bad) => (v < warn ? GREEN : v < bad ? ORANGE : RED);

// Shared visual thresholds for every room; these never affect purifier automation.
const CO2_COLORS = [
  [0, [67, 160, 71]], [600, [67, 160, 71]], [800, [143, 192, 54]],
  [1000, [245, 205, 30]], [1400, [255, 152, 0]], [1700, [250, 100, 32]],
  [2000, [229, 57, 53]],
];
const TEMP_COLORS = [
  [0, [65, 115, 195]], [17, [77, 168, 221]], [19, [67, 160, 71]],
  [24, [67, 160, 71]], [26, [245, 205, 30]], [27, [251, 140, 0]],
  [28, [229, 57, 53]],
];
const HUM_COLORS = [
  [0, [229, 57, 53]], [25, [229, 57, 53]], [35, [251, 140, 0]],
  [40, [67, 160, 71]], [60, [67, 160, 71]], [70, [245, 205, 30]],
  [75, [251, 140, 0]], [80, [229, 57, 53]], [100, [229, 57, 53]],
];
// Match the outdoor card's WHO percentage palette for indoor particulate matter.
const WHO_COLORS = [
  [0, [104, 201, 38]], [60, [113, 203, 36]], [100, [185, 213, 26]],
  [130, [243, 210, 19]], [170, [249, 188, 16]], [200, [239, 130, 25]],
  [230, [226, 71, 40]], [280, [210, 48, 66]], [350, [146, 43, 109]],
];
const scaleColor = (stops, value) => {
  if (!Number.isFinite(value)) return "#888";
  for (let i = 1; i < stops.length; i++) {
    if (value > stops[i][0]) continue;
    const [low, from] = stops[i - 1], [high, to] = stops[i];
    const t = Math.max(0, (value - low) / (high - low));
    return "rgb(" + from.map((channel, k) => Math.round(channel + (to[k] - channel) * t)).join(",") + ")";
  }
  return "rgb(" + stops[stops.length - 1][1].join(",") + ")";
};
const co2Status = (v) => v < 800 ? "Good" : v < 1000 ? "Rising" : v < 1400 ? "Elevated" : v < 2000 ? "High" : "Very high";
const tempStatus = (v) => v < 17 ? "Cold" : v < 19 ? "Cool" : v <= 24 ? "Comfortable" : v < 26 ? "Warm" : v < 28 ? "Hot" : "Very hot";
const humStatus = (v) => v < 25 ? "Very dry" : v < 35 ? "Dry" : v < 40 ? "Slightly dry" : v <= 60 ? "Comfortable" : v < 70 ? "Humid" : v < 80 ? "Very humid" : "Too humid";

class RoomAirCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = HTML;
    const $ = (id) => this.shadowRoot.getElementById(id);
    this.$ = $;
    $("power").onclick = () =>
      this._hass.callService("switch", this._fanOn() ? "turn_off" : "turn_on", { entity_id: this._config.fan });
    $("level").onchange = (e) => {
      const { mode, level } = this._config;
      if (mode && this._hass.states[mode]?.state !== "Manual")
        this._hass.callService("select", "select_option", { entity_id: mode, option: "Manual" });
      this._hass.callService("number", "set_value", { entity_id: level, value: Number(e.target.value) });
    };
    $("auto").onchange = (e) => {
      const entity = this._config.automation;
      if (!entity || !["on", "off"].includes(this._hass?.states[entity]?.state)) return;
      this._hass.callService("input_boolean", e.target.checked ? "turn_on" : "turn_off", { entity_id: entity });
    };
    $("co2toggle").onchange = (e) => {
      const entity = this._resolveCO2Entity(this._hass);
      if (!entity || !["on", "off"].includes(this._hass?.states[entity]?.state)) return;
      this._hass.callService("automation", e.target.checked ? "turn_on" : "turn_off", { entity_id: entity });
    };
  }

  setConfig(config) {
    if (!config.fan || !config.level) throw new Error("room-air-card: fan and level entities are required");
    this._config = { ...config, automation: config.automation ?? ROOM_AUTOMATION[config.fan], co2_id: ROOM_CO2_IDS[config.fan] };
    this.$("name").textContent = config.name ?? "";
  }

  _resolveCO2Entity(hass) {
    if (!hass) return null;
    if (this._config.co2_automation) {
      return this._config.co2_automation.startsWith("automation.") ? this._config.co2_automation : null;
    }
    const id = this._config.co2_id;
    if (!id) return null;
    const match = Object.entries(hass.states).find(([key, st]) =>
      key.startsWith("automation.") && String(st?.attributes?.id ?? "") === id);
    return match?.[0] ?? null;
  }

  _fanOn() {
    return this._hass.states[this._config.fan]?.state === "on";
  }

  set hass(hass) {
    if (!this._config) return;
    this._hass = hass;
    const c = this._config;
    const $ = this.$;
    const set = (id, text) => ($(id).textContent = text);
    const bar = (id, pct, color) => {
      $(id).style.width = `${Math.min(Math.max(pct ?? 0, 0), 100)}%`;
      $(id).style.background = color;
    };
    const read = (entity, digits = 0) => {
      const st = hass.states[entity];
      if (!ready(st) || !String(st.state).trim()) return { n: undefined, text: "–" };
      const n = Number(st.state);
      if (!Number.isFinite(n)) return { n: undefined, text: "–" };
      return { n, text: `${n.toFixed(digits)} ${st.attributes.unit_of_measurement ?? ""}`.trim() };
    };
    const metric = (id, value, stops, status, width) => {
      set(id, value.text);
      const valid = value.n !== undefined;
      const color = valid ? scaleColor(stops, value.n) : "#888";
      // Blend the accent into the theme text so yellow remains legible in light mode.
      $(id).style.color = valid ? `color-mix(in srgb, ${color} 55%, var(--primary-text-color, #fff))` : "";
      set(`${id}status`, valid ? status(value.n) : "No data");
      bar(`${id}bar`, valid ? width(value.n) : 0, color);
    };
    metric("temp", read(c.temperature, 1), TEMP_COLORS, tempStatus, (v) => (v - 10) * 5);
    metric("hum", read(c.humidity), HUM_COLORS, humStatus, (v) => v);
    metric("co2", read(c.co2), CO2_COLORS, co2Status, (v) => (v / 2000) * 100);

    const pm = (entity, id, limit) => {
      const r = read(entity);
      const pct = r.n === undefined ? undefined : (r.n / limit) * 100;
      const color = pct === undefined ? "#8b9b97" : scaleColor(WHO_COLORS, pct);
      if (id === "pm25") {
        set("pm25", r.n === undefined ? "–" : String(Math.round(r.n)));
        $("pm25unit").hidden = r.n === undefined;
        set("pm25who", pct === undefined ? "No PM2.5 data" : Math.round(pct) + "% of WHO 24h reference");
        const label = pct === undefined ? "PM2.5 unavailable" :
          pct < 100 ? "Good" : pct < 200 ? "Moderate" : pct < 300 ? "Elevated" : "High";
        set("quality", label);
        set("pmstate", pct === undefined ? "No data" : pct < 100 ? "Low" : pct < 200 ? "Watch" : "Attention");
        $("quality").style.color = color;
        $("heroArea").style.setProperty("--hero-color", color);
        $("quality").style.borderColor = color;
        $("quality").style.background = "color-mix(in srgb, " + color + " 12%, #1c3029)";
        $("pm25marker").hidden = pct === undefined;
        $("pm25marker").style.left = Math.min(Math.max((pct ?? 0) / 3.5, 0), 100) + "%";
        const air = hass.states[c.outdoor ?? "sensor.airly_outdoor_pm_pct"];
        const rawOutdoor = ready(air) ? air.attributes?.current?.values?.find((v) => v.name === "PM25")?.value : undefined;
        const outdoor = rawOutdoor == null ? NaN : Number(rawOutdoor);
        if (!Number.isFinite(outdoor) || outdoor < 0) {
          set("comparison", "Outdoor unavailable");
        } else if (r.n === undefined || r.n < 0) {
          set("comparison", "Outside " + Math.round(outdoor) + " µg/m³");
        } else if (r.n > 0 && outdoor > r.n) {
          const factor = (outdoor / r.n).toFixed(1).replace(/\.0$/, "");
          set("comparison", factor + "× lower than outside");
        } else {
          set("comparison", "Outside " + Math.round(outdoor) + " µg/m³");
        }
      } else {
        set(id, r.text);
        set(id + "who", pct === undefined ? "No data" : Math.round(pct) + "% WHO 24h reference");
        $(id).style.color = pct === undefined ? "#eaf1ef" : color;
        bar(id + "bar", pct, color);
      }
    };
    pm(c.pm25, "pm25", 15);
    pm(c.pm10, "pm10", 45);

    const f = read(c.filter);
    set("filter", f.text);
    bar("filterbar", f.n, f.n > 30 ? GREEN : f.n > 10 ? ORANGE : RED);

    const mode = hass.states[c.mode]?.state;
    const fan = hass.states[c.fan];
    const running = this._fanOn();
    set("state", (running ? "On" : ready(fan) ? "Off" : "Unavailable") +
      (ready(hass.states[c.mode]) ? " · " + mode : ""));
    $("state").classList.toggle("on", running);
    set("power", running ? "Turn off" : "Turn on");
    $("power").disabled = !ready(fan);
    $("power").setAttribute("aria-label", running ? "Turn purifier off" : "Turn purifier on");

    const lv = hass.states[c.level];
    const range = $("level");
    if (ready(lv)) {
      range.min = lv.attributes.min;
      range.max = lv.attributes.max;
      range.step = lv.attributes.step ?? 1;
      if (this.shadowRoot.activeElement !== range) range.value = lv.state;
    }
    set("levelv", ready(lv) ? lv.state : "–");
    const maxSpeed = Number(lv?.attributes?.max);
    set("speedSummary", ready(lv) ? lv.state + (Number.isFinite(maxSpeed) ? "/" + maxSpeed : "") : "–");

    $("autoRow").hidden = !c.automation;
    const toggle = c.automation ? hass.states[c.automation] : undefined;
    const autoAvailable = toggle?.state === "on" || toggle?.state === "off";
    const autoEnabled = autoAvailable && toggle.state === "on";
    const globallyPaused = hass.states["input_boolean.air_manual_override"]?.state === "on";
    $("auto").disabled = !autoAvailable;
    $("auto").checked = autoEnabled;
    set("autostate", !c.automation ? "Manual" : !autoAvailable ? "Auto unavailable" : !autoEnabled ? "Auto off" : globallyPaused ? "Auto paused" : "Auto on");
    $("autostate").classList.toggle("on", autoEnabled && !globallyPaused);
    $("autostate").classList.toggle("paused", autoEnabled && globallyPaused);
    $("autostate").title = globallyPaused ? "Global manual override pauses all automatic commands" : "";
    $("co2Row").hidden = !c.co2_automation && !c.co2_id;
    const co2Entity = this._resolveCO2Entity(hass);
    const co2Toggle = co2Entity ? hass.states[co2Entity] : undefined;
    const co2Available = co2Toggle?.state === "on" || co2Toggle?.state === "off";
    $("co2toggle").disabled = !co2Available;
    $("co2toggle").checked = co2Available && co2Toggle.state === "on";
    set("co2Hint", co2Available ? "Notification · Above 1,000 ppm" : "Automation unavailable");
    $("co2Row").title = co2Available ? "" : "Check Home Assistant automation entity ID";

    $("level").disabled = !ready(lv);

  }

  getCardSize() {
    return 6;
  }
}

customElements.define("room-air-card", RoomAirCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "room-air-card", name: "Room air and purifier", description: "Room climate and air quality with purifier on/off and level" });
