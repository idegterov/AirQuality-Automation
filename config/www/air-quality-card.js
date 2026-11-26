// Airly air quality card. Reads sensor.airly_outdoor_pm_pct attributes (current, forecast)
// and sensor.open_meteo_wind attributes (current, hourly). Header and forecast use Airly AQI (WHO).
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const pick = (list, key) => Object.fromEntries((list || []).map((x) => [x[key], x]));
const fmt = (v, digits = 1) => (v === undefined || v === null ? "–" : Number(v).toFixed(digits));
// Continuous visual scale for Airly AQI based on WHO percentages; never cycles to green.
const WHO_COLOR_STOPS = [
  [0, [104, 201, 38]],
  [60, [113, 203, 36]],
  [100, [185, 213, 26]],
  [130, [243, 210, 19]],
  [170, [249, 188, 16]],
  [200, [239, 130, 25]],
  [230, [226, 71, 40]],
  [280, [210, 48, 66]],
  [350, [146, 43, 109]],
];
const smoothPmColor = (pct) => {
  if (pct === undefined || pct === null || !Number.isFinite(Number(pct))) return "#888";
  const value = Math.max(0, Number(pct));
  for (let i = 1; i < WHO_COLOR_STOPS.length; i++) {
    if (value > WHO_COLOR_STOPS[i][0]) continue;
    const [fromPct, from] = WHO_COLOR_STOPS[i - 1];
    const [toPct, to] = WHO_COLOR_STOPS[i];
    const part = (value - fromPct) / (toPct - fromPct);
    const rgb = from.map((channel, n) => Math.round(channel + (to[n] - channel) * part));
    return "rgb(" + rgb.join(",") + ")";
  }
  return "rgb(" + WHO_COLOR_STOPS[WHO_COLOR_STOPS.length - 1][1].join(",") + ")";
};
const smoothPmBar = (pct) =>
  "linear-gradient(90deg, " + smoothPmColor(0) + ", " + smoothPmColor(pct) + ")";

const STYLE = `
  :host { display:block; min-width:0; }
  * { box-sizing:border-box; }
  ha-card { overflow:hidden; background:#171f23; color:#eaf1ef; border:1px solid #2d3a3d; border-radius:19px; }
  .head { display:flex; justify-content:space-between; flex-wrap:wrap; align-items:center; gap:16px; background:linear-gradient(110deg,#152c26,color-mix(in srgb,var(--c,#62bb78) 15%,#1b2c2b)); border-bottom:1px solid #375346; padding:20px; }
  .title { font-size:.72rem; color:#a8c6af; font-weight:680; letter-spacing:.08em; text-transform:uppercase; }
  .location { font-size:1.05rem; font-weight:700; margin:4px 0 0; }
  .aqi { display:flex; align-items:baseline; gap:9px; margin:14px 0 8px; }
  .aqi strong { font-size:clamp(2.4rem,5vw,3.8rem); line-height:1; letter-spacing:-.05em; color:var(--c,#b8e9a8); }
  .aqi span { color:#bad3be; font-size:.83rem; }
  .desc { display:inline-block; color:#e1eee5; background:color-mix(in srgb,var(--c,#68b968) 13%,#25362e); border:1px solid color-mix(in srgb,var(--c,#68b968) 32%,#3f5649); border-radius:22px; padding:5px 10px; font-size:.75rem; font-weight:650; }
  .outMetric { min-width:140px; padding:12px 16px; border:1px solid #42624c; border-radius:14px; background:#21302e; }
  .outMetric .k { display:block; color:#adcbb4; font-size:.74rem; }
  .outMetric strong { display:block; color:var(--pm-color,#e6f6e9); font-size:2rem; line-height:1.3; }
  .outMetric small { color:#b7cbbf; font-size:.72rem; font-weight:500; }
  .source { display:block; color:#a6c2b4; font-size:.7rem; margin-top:8px; }
  .body { padding:12px 18px 17px; }
  .sectionTitle { margin:5px 0 10px; color:#9cb1aa; font-size:.73rem; font-weight:700; text-transform:uppercase; letter-spacing:.08em; }
  .row { display:grid; grid-template-columns:minmax(58px,.7fr) minmax(110px,1fr) minmax(58px,.5fr); align-items:center; gap:8px; padding:10px 0; border-bottom:1px solid #2a3939; }
  .row .name { font-weight:690; font-size:.85rem; }
  .row .val { text-align:right; white-space:nowrap; font-weight:690; }
  .row .who { text-align:right; color:#b4c9bb; font-size:.8rem; }
  .bar { grid-column:1/-1; height:4px; border-radius:6px; background:#374647; overflow:hidden; }
  .bar i { display:block; height:100%; border-radius:6px; }
  .chips { display:flex; gap:8px; flex-wrap:wrap; padding:14px 0 6px; }
  .chips span { background:#242f32; color:#c1d3cb; border-radius:20px; padding:6px 11px; font-size:.78rem; }
  .forecast { display:flex; gap:7px; overflow-x:auto; padding:9px 0 5px; scrollbar-width:thin; }
  .cell { flex:1 0 52px; display:flex; flex-direction:column; align-items:center; gap:5px; background:#222e31; border-radius:10px; padding:8px 5px; font-size:.75rem; color:#c7d8cf; }
  .cell b { color:#132017; border-radius:6px; padding:5px 0; width:100%; text-align:center; font-weight:750; }
  .muted { opacity:.7; font-size:.75rem; }
  .note { color:#91a89c; font-size:.69rem; line-height:1.4; margin-top:12px; }
  .empty { display:flex; flex-direction:column; gap:9px; padding:25px 20px; background:#1b2929; }
  .empty b { font-size:1rem; }
  .empty span { color:#a8bdb4; font-size:.82rem; }
  @media(max-width:360px) { .head { padding:15px; } .body { padding:11px; } .outMetric { width:100%; } }
`;

class AirQualityCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card></ha-card>`;
  }

  setConfig(config) {
    if (!config.entity) throw new Error("air-quality-card: entity (Airly sensor) is required");
    this._config = { wind: "sensor.open_meteo_wind", ...config };
  }

  set hass(hass) {
    if (!this._config) return;
    const air = hass.states[this._config.entity];
    const wind = hass.states[this._config.wind];
    const card = this.shadowRoot.querySelector("ha-card");
    if (!air || air.state === "unknown" || air.state === "unavailable" || !air.attributes.current) {
      card.innerHTML = `<div class="empty"><b>Outside · ${esc(this._config.location ?? "Outdoor station")}</b><span>Airly data unavailable. Display will update when the next valid reading arrives.</span></div>`;
      return;
    }

    const cur = air.attributes.current;
    const caqi = cur.indexes?.find((i) => i.name === "AIRLY_CAQI");
    const reportedAqi = cur.indexes?.find((i) => i.name === "AIRLY_AQI");
    // Airly AQI (WHO) is the highest WHO guideline percentage among measured pollutants.
    const whoPercentages = (cur.standards ?? [])
      .filter((s) => (s.name === "WHO" || !s.name) && s.percent != null)
      .map((s) => Number(s.percent))
      .filter((v) => Number.isFinite(v) && v >= 0);
    const derivedAqi = whoPercentages.length ? Math.max(...whoPercentages) : null;
    const reportedValue = reportedAqi?.value != null && Number.isFinite(Number(reportedAqi.value))
      ? Number(reportedAqi.value) : null;
    const aqi = reportedValue ?? derivedAqi;
    const hasAqi = aqi !== null;
    const index = hasAqi ? { value: aqi } : (caqi ?? {});
    const indexLabel = hasAqi ? "Airly AQI (WHO)" : (caqi ? "Airly CAQI" : "Index unavailable");
    const indexDescription = hasAqi
      ? (reportedAqi?.description ?? (aqi >= 100 ? "PM at or above WHO 24h reference" : "PM below WHO 24h reference"))
      : (index.description ?? "Latest outdoor reading");
    const color = hasAqi ? smoothPmColor(aqi) : (index.color ?? "#888");
    const caqiNote = hasAqi && caqi?.value != null
      ? `<span class="source">Airly CAQI ${fmt(caqi.value, 0)} · different scale</span>` : "";
    const values = pick(cur.values, "name");
    const who = pick(cur.standards, "pollutant");
    const pollutant = (key, label, valueKey, whoKey) => {
      const pct = who[whoKey]?.percent;
      return `
        <div class="row">
          <span class="name">${label}</span>
          <span class="val">${fmt(values[valueKey]?.value)} <span class="muted">µg/m³</span></span>
          <span class="who">${pct === undefined ? "–" : Math.round(pct) + "%"}</span>
          <div class="bar"><i style="width:${Math.min(Math.max(pct ?? 0, 0), 100)}%; background:${smoothPmBar(pct)}"></i></div>
        </div>`;
    };

    const hourly = wind?.attributes.hourly;
    const hourIndex = new Map((hourly?.time ?? []).map((t, i) => [Date.parse(t + "Z"), i]));
    const hours = (air.attributes.forecast ?? []).slice(0, 12).map((f) => {
      const t = Date.parse(f.fromDateTime);
      const i = hourIndex.get(t);
      const forecastWho = (f.standards ?? [])
        .filter((s) => (s.name === "WHO" || !s.name) && s.percent != null)
        .map((s) => Number(s.percent))
        .filter((v) => Number.isFinite(v) && v >= 0);
      const reportedForecast = f.indexes?.find((entry) => entry.name === "AIRLY_AQI");
      const pmAqi = reportedForecast?.value != null && Number.isFinite(Number(reportedForecast.value))
        ? Number(reportedForecast.value)
        : (forecastWho.length ? Math.max(...forecastWho) : null);
      const time = new Date(t).toLocaleTimeString("en-GB", {
        hour: "2-digit", minute: "2-digit", timeZone: this._config.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone,
      });
      return `
        <div class="cell">
          <span>${time}</span>
          <b style="background:${smoothPmColor(pmAqi)}">${pmAqi === null ? "–" : Math.round(pmAqi)}</b>
          <span>${fmt(hourly?.wind_speed_10m?.[i])} m/s</span>
          <span>${fmt(hourly?.temperature_2m?.[i], 0)}°</span>
        </div>`;
    }).join("");

    card.innerHTML = `
      <div class="head">
        <div>
          <div class="title">Outdoor air · Airly</div>
          <div class="location">${esc(this._config.location ?? "Outdoor station")}</div>
          <div class="aqi"><strong>${fmt(index.value, 0)}</strong><span>${indexLabel}</span></div>
          <span class="desc">${esc(indexDescription)}</span>
          <span class="source">Source: Airly · latest available observation</span>
          ${caqiNote}
        </div>
        <div class="outMetric"><span class="k">Outdoor PM2.5</span><strong>${fmt(values.PM25?.value, 0)} <small>µg/m³</small></strong></div>
      </div>
      <div class="body">
        <div class="sectionTitle">Particulate matter · live readings</div>
        ${pollutant("PM1", "PM1", "PM1", "PM1")}
        ${pollutant("PM2.5", "PM2.5", "PM25", "PM25")}
        ${pollutant("PM10", "PM10", "PM10", "PM10")}
        <div class="chips">
          <span>🌡 ${fmt(wind?.attributes?.current?.temperature_2m)} °C</span>
          <span>💨 ${wind && wind.state !== "unavailable" ? fmt(wind.state) : "–"} m/s</span>
        </div>
        <div class="sectionTitle" style="margin-top:12px">Next 12 hours · Airly AQI forecast</div><div class="muted">WHO 24h guide · local time · Open-Meteo weather</div>
        <div class="forecast">${hours}</div>
        <div class="note">Airly AQI compares current or forecast PM concentrations with WHO 24-hour guidelines; values are not measured 24-hour averages.</div>
      </div>`;
    card.style.setProperty("--c", hasAqi ? color : (/^#[0-9a-fA-F]{6}$/.test(color) ? color : "#97a9a1"));
    card.style.setProperty("--pm-color", smoothPmColor(who.PM25?.percent));
  }

  getCardSize() {
    return 9;
  }
}

customElements.define("air-quality-card", AirQualityCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "air-quality-card", name: "Air quality (Airly)", description: "Airly AQI (WHO) header and forecast, with CAQI comparison and Open-Meteo weather" });
