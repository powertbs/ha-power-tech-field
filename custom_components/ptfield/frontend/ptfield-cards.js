/*
 * Power Tech Field dashboard cards for Home Assistant.
 * Loaded automatically by the integration - nothing to add under Resources.
 *
 *   type: custom:ptfield-time-clock-card   PIN keypad time clock (pop-up, or inline on a tablet)
 *   type: custom:ptfield-whos-in-card      who's on the clock right now
 */
const CARDS_VERSION = "0.2.0";
const SHIELD = "/ptfield_static/shield.png";
// White shield for dark backgrounds (the round button icon)
const SHIELD_WHITE = "/ptfield_static/shield-white.png";
const KIND_COLOR = { travel: "#E5A800", ticket: "#1F8A4C", office: "#111111", shop: "#111111", break: "#E8742A" };

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const fmtTime = (iso) =>
  iso ? new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";

const haptic = (type = "light") =>
  window.dispatchEvent(new CustomEvent("haptic", { detail: type, bubbles: true, composed: true }));

/** Finds our entity even if the user renamed it (falls back to the default id). */
const findEntity = (hass, wanted, test) => {
  if (!hass) return wanted;
  if (hass.states[wanted]) return wanted;
  const hit = Object.keys(hass.states).find((id) => id.startsWith("sensor.") && test(hass.states[id]));
  return hit || wanted;
};
const isKiosk = (s) => s.attributes && "display" in s.attributes && "employee_name" in s.attributes;
const isClockedIn = (s) => s.attributes && Array.isArray(s.attributes.employees) && "names" in s.attributes;

/* ---------------------------------------------------------------- avatars */

function avatarSvg(gender) {
  const stroke = gender === "female" ? "#8C3B5E" : gender === "male" ? "#26547C" : "#4B5B6B";
  const fill = gender === "female" ? "#F6C1D2" : gender === "male" ? "#8FD0EF" : "#C9D3DD";
  const head =
    gender === "female"
      ? `<path d="M20.5 37 V25 a11.5 11.5 0 0 1 23 0 V37 q-3.5 2.5-7 0 H27.5 q-3.5 2.5-7 0z"
               fill="${fill}" stroke="${stroke}" stroke-width="2.4" stroke-linejoin="round"/>
         <circle cx="32" cy="25" r="8" fill="#fff" stroke="${stroke}" stroke-width="2.6"/>`
      : `<circle cx="34.5" cy="26.5" r="8.5" fill="${fill}"/>
         <circle cx="32" cy="24.5" r="8.5" fill="none" stroke="${stroke}" stroke-width="2.6"/>`;
  return `<svg viewBox="0 0 64 64" width="100%" height="100%" style="display:block">
    <circle cx="32" cy="32" r="31" fill="#fff"/>
    <path d="M45.5 8.6 A27 27 0 1 0 56.5 20.6" fill="none" stroke="${stroke}" stroke-width="2.6" stroke-linecap="round"/>
    <path d="M20 53.5 q2.5-12.5 15-12.5 t15 12.5 a27 27 0 0 1-30 0z" fill="${fill}"/>
    ${head}
    <path d="M16.5 50.5 q2.5-13 15.5-13 t15.5 13" fill="none" stroke="${stroke}" stroke-width="2.6" stroke-linecap="round"/>
  </svg>`;
}

/* ======================================================= Who's In card */

class FieldWhosInCard extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        {
          name: "theme",
          selector: {
            select: {
              mode: "dropdown",
              options: [
                { value: "auto", label: "Follow my dashboard theme" },
                { value: "light", label: "Light" },
                { value: "dark", label: "Dark glass" },
              ],
            },
          },
        },
        { name: "hide_when_empty", selector: { boolean: {} } },
        { name: "show_job", selector: { boolean: {} } },
        { name: "show_time", selector: { boolean: {} } },
        { name: "entity", selector: { entity: { domain: "sensor" } } },
      ],
      computeLabel: (s) =>
        ({
          title: "Title (optional)",
          theme: "Style",
          hide_when_empty: "Hide the card when nobody is on the clock",
          show_job: "Show job / customer",
          show_time: "Show first clock-in time today",
          entity: "Clocked-in sensor (leave empty for automatic)",
        })[s.name],
    };
  }

  setConfig(config) {
    this._config = {
      theme: "auto",
      hide_when_empty: true,
      show_job: true,
      show_time: true,
      ...config,
    };
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._last = undefined;
    if (this._hass) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 3;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  _setHidden(hidden) {
    if (this.hidden === hidden) return;
    this.hidden = hidden;
    this.style.display = hidden ? "none" : "";
    this.dispatchEvent(new CustomEvent("card-visibility-changed", { detail: { value: !hidden }, bubbles: true, composed: true }));
  }

  _render() {
    if (!this._config || !this._hass) return;
    const id = findEntity(this._hass, this._config.entity || "sensor.power_tech_field_clocked_in", isClockedIn);
    const st = this._hass.states[id];
    if (st === this._last && this._rendered) return;
    this._last = st;
    this._rendered = true;

    const c = this._config;
    const list = ((st && st.attributes.employees) || [])
      .slice()
      .sort((a, b) => String(a.first_in || a.since).localeCompare(String(b.first_in || b.since)));

    const editing = this.editMode || this.preview || this.closest?.("hui-card-preview");
    this._setHidden(!list.length && c.hide_when_empty && !editing && !!st);

    const person = (e) => {
      const parts = String(e.name || "").trim().split(/\s+/);
      const first = parts.shift() || "";
      const last = parts.join(" ");
      const pic = e.picture ? `<img src="${esc(e.picture)}" alt="">` : avatarSvg(e.gender);
      const where = e.job || e.customer;
      const color = KIND_COLOR[e.kind] || "#1F8A4C";
      return `
        <div class="p" title="${esc(e.name)}${where ? " · " + esc(where) : ""}">
          <div class="nm">${esc(first)}</div>
          <div class="nm">${last ? esc(last) : "&nbsp;"}</div>
          <div class="av" style="box-shadow:0 0 0 2px ${color}">${pic}<span class="dot" style="background:${color}"></span></div>
          ${c.show_job ? (() => {
            // "#2462 Q-rock Builders": the ticket number on its own line, the name under it
            const m = String(where || "").match(/^(#\S+)\s+(.*)$/);
            const style = e.kind === "ticket" ? "" : `color:${color === "#111111" ? "var(--wi-sub)" : color}`;
            return m
              ? `<div class="job num" style="${style}">${esc(m[1])}</div><div class="job" style="${style}">${esc(m[2])}</div>`
              : `<div class="job ${where ? "" : "none"}" style="${style}">${esc(where || "On the clock")}</div>`;
          })() : ""}
          ${c.show_time ? `<div class="in">In ${esc(fmtTime(e.first_in || e.since))}</div>` : ""}
        </div>`;
    };

    let body;
    if (!st) body = `<div class="empty">Entity ${esc(id)} not found - is the Power Tech Field integration set up?</div>`;
    else if (!list.length) body = `<div class="empty">No one is clocked in yet</div>`;
    else body = `<div class="row">${list.map(person).join("")}</div>`;

    this.shadowRoot.innerHTML = `
      <style>${WHOS_IN_CSS}</style>
      <ha-card class="t-${esc(c.theme)}">
        ${c.title ? `<div class="title"><img class="logo" src="${SHIELD}" alt="">${esc(c.title)}<span class="count">${list.length}</span></div>` : ""}
        ${body}
      </ha-card>`;
  }
}

const WHOS_IN_CSS = `
  ha-card { display: block; padding: 12px 15px; box-sizing: border-box; overflow: hidden;
    --wi-name: var(--primary-text-color); --wi-job: #1F8A4C;
    --wi-sub: var(--secondary-text-color); --wi-ring: rgba(76,175,120,0.85); --wi-dotborder: var(--card-background-color, #fff); }
  ha-card.t-light { background: #fff; color: #253746; border: 1px solid rgba(0,0,0,0.08);
    --wi-name: #253746; --wi-job: #2e7d4f; --wi-sub: #6b7a86; --wi-dotborder: #fff; }
  ha-card.t-dark { background: rgba(18,37,32,0.72); border: 1px solid rgba(255,255,255,0.25); box-shadow: none;
    --wi-name: #fff; --wi-job: #a6e8cb; --wi-sub: rgba(255,255,255,0.7); --wi-ring: rgba(111,211,160,0.9); --wi-dotborder: #16302a; }
  .title { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; font-size: 15px; font-weight: 700; color: var(--wi-name); }
  .count { padding: 1px 9px; border-radius: 999px; background: #BC1E24; color: #fff; font-size: 12px; }
  .logo { width: 20px; height: 20px; object-fit: contain; }
  .row { display: flex; gap: 4px; overflow-x: auto; padding: 2px; scrollbar-width: none; }
  .row::-webkit-scrollbar { display: none; }
  .p { flex: 1 0 60px; max-width: 92px; min-width: 0; display: flex; flex-direction: column; align-items: center; text-align: center; }
  .nm { max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    font-size: 11.5px; font-weight: 700; line-height: 1.15; color: var(--wi-name); }
  .av { position: relative; width: 44px; height: 44px; margin: 5px 0 4px; border-radius: 50%; padding: 2px;
    background: #fff; box-shadow: 0 0 0 2px var(--wi-ring); }
  .av img { display: block; width: 100%; height: 100%; border-radius: 50%; object-fit: cover; }
  .dot { position: absolute; right: -2px; bottom: 0; width: 10px; height: 10px; border-radius: 50%;
    background: #3ddc84; border: 2px solid var(--wi-dotborder); }
  .job, .in { max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 10px; line-height: 1.3; }
  .job { color: var(--wi-job); }
  .job.num { font-weight: 700; }
  .job.none, .in { color: var(--wi-sub); }
  .empty { padding: 18px 0; text-align: center; font-size: 14px; color: var(--wi-sub); }
`;

/* ===================================================== Time Clock card */

const KIOSK_CSS = `
  .k { text-align: center; color: #111; font-family: var(--paper-font-body1_-_font-family, inherit); }
  .brand { display: flex; align-items: center; justify-content: center; gap: 8px; margin-bottom: 6px;
    font-size: 12px; font-weight: 800; letter-spacing: .14em; color: #555; }
  .brand img { width: 26px; height: 26px; object-fit: contain; }
  .time { font-size: 56px; font-weight: 800; line-height: 1; color: #111; }
  .date { font-size: 16px; color: #666; margin-top: 6px; }
  .dots { margin-top: 22px; }
  .dots span { display: inline-block; width: 20px; height: 20px; margin: 0 9px; border-radius: 50%;
    border: 2px solid #111; transition: background .15s; }
  .dots span.f { background: #BC1E24; border-color: #BC1E24; }
  .msg { font-size: 17px; margin-top: 14px; min-height: 24px; color: #666; }
  .msg.err { color: #BC1E24; font-weight: 600; }
  .msg.busy { color: #333; }
  .screen { border-radius: 20px; padding: 16px 8px 18px; transition: background .3s; background: #f5f5f5; }
  .screen.in { background: #e4f4ea; border: 1px solid rgba(31,138,76,.3); }
  .screen.break { background: #fdeee2; border: 1px solid rgba(232,116,42,.35); }
  .screen.out { background: #fbeaea; border: 1px solid rgba(188,30,36,.25); }
  .screen.res { border-width: 2px; }
  .photo { display: block; margin: 0 auto; width: 132px; height: 132px; border-radius: 50%; object-fit: cover;
    border: 5px solid #fff; box-shadow: 0 6px 18px rgba(0,0,0,.18); box-sizing: border-box; background: #fff; }
  .initials { width: 132px; height: 132px; margin: 0 auto; border-radius: 50%; background: #111; color: #fff;
    font-size: 50px; font-weight: 800; display: flex; align-items: center; justify-content: center; box-shadow: 0 6px 18px rgba(0,0,0,.12); }
  .ename { font-size: 26px; font-weight: 800; margin: 12px 0 8px; }
  .status { display: inline-block; margin-top: 14px; padding: 8px 18px; border-radius: 18px; max-width: 88%;
    line-height: 1.35; background: rgba(255,255,255,.8); font-size: 16px; font-weight: 600; }
  .pad { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
  .acts { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 16px; }
  .acts .wide { grid-column: 1 / -1; }
  button { font: inherit; cursor: pointer; border-radius: 16px; height: 62px; border: 1px solid rgba(0,0,0,.1);
    background: #f2f2f2; color: #111; font-size: 26px; font-weight: 700; -webkit-tap-highlight-color: transparent;
    display: flex; align-items: center; justify-content: center; gap: 10px; transition: transform .08s, filter .15s; }
  button:active { transform: scale(.96); }
  button.clr { background: #fbeaea; border-color: rgba(188,30,36,.2); color: #BC1E24; }
  button.bk { background: #e9e9e9; color: #333; }
  button.cin, button.cout, button.lunch { height: 56px; border: none; color: #fff; font-size: 17px; font-weight: 800; }
  button.cin { background: #111; }
  button.cout { background: #BC1E24; }
  button.lunch { background: #E8742A; }
  button.cancel { grid-column: 1 / -1; height: 48px; font-size: 16px; background: #f2f2f2; color: #555; }
  button[disabled] { opacity: .3; pointer-events: none; }
  ha-icon { --mdc-icon-size: 24px; }
  .avatar { overflow: hidden; padding: 0; }
  .avatar svg { width: 100%; height: 100%; display: block; }
  button.jobs { height: 52px; background: #fff; border: 2px solid #111; color: #111; font-size: 16px; font-weight: 800; }
  .jhead { font-size: 18px; margin: 4px 0 10px; }
  .search { display: flex; gap: 8px; margin-bottom: 10px; }
  .search input { flex: 1; font: inherit; font-size: 16px; padding: 10px 12px; border-radius: 12px; border: 1px solid #ccc; }
  .search button { height: 46px; width: 54px; font-size: 16px; }
  .jlist { max-height: 46vh; overflow: auto; display: grid; gap: 8px; text-align: left; }
  button.job { display: block; height: auto; text-align: left; padding: 10px 14px; font-size: 14px; font-weight: 400; background: #fff; border: 1px solid #ddd; }
  .jn { font-size: 22px; font-weight: 800; }
  .sched { margin: 14px auto 0; max-width: 92%; text-align: left; background: rgba(255,255,255,0.7); border-radius: 14px; padding: 10px 14px; }
  .sched .sh { font-size: 11px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: #6b6b6b; margin-bottom: 4px; }
  .sched .si { font-size: 15px; color: #222; padding: 4px 0; }
  .sched .si + .si { border-top: 1px solid rgba(0,0,0,0.07); }
  .sched .sc { font-size: 13px; color: #6b6b6b; }
  .jn .tag { font-size: 11px; background: #1F8A4C; color: #fff; border-radius: 8px; padding: 2px 7px; margin-left: 8px; vertical-align: middle; }
  .jn .stage { font-size: 11px; background: #eee; color: #555; border-radius: 8px; padding: 2px 7px; margin-left: 6px; vertical-align: middle; font-weight: 600; }
  .jt { font-weight: 700; margin-top: 2px; }
  .jc, .ja { color: #666; font-size: 13px; margin-top: 2px; }
  .ticket { text-align: left; background: #f7f7f7; border-radius: 16px; padding: 14px 16px; max-height: 50vh; overflow: auto; }
  .ticket .tn { font-size: 30px; font-weight: 800; }
  .ticket .tt { font-size: 17px; font-weight: 700; margin-bottom: 6px; }
  .ticket .sec { margin-top: 10px; font-size: 14px; }
  .ticket .lbl { font-size: 11px; letter-spacing: .1em; color: #888; font-weight: 800; }
  .ticket .desc { white-space: pre-wrap; color: #444; }
  .ticket ul { margin: 4px 0 0; padding-left: 4px; list-style: none; }
  .ticket li.done { color: #1F8A4C; }
`;

const DIALOG_CSS = `
  :host { all: initial; }
  .bg { position: fixed; inset: 0; z-index: 9999; background: rgba(0,0,0,.45); display: flex;
    align-items: center; justify-content: center; padding: 16px; box-sizing: border-box; animation: f .15s ease-out;
    font-family: var(--paper-font-body1_-_font-family, Roboto, "Noto Sans", sans-serif); }
  .dlg { width: 100%; max-width: 440px; max-height: calc(100vh - 32px); overflow: auto; box-sizing: border-box;
    background: #fff; border-radius: 28px; padding: 14px 20px 22px; box-shadow: 0 20px 60px rgba(0,0,0,.3); animation: u .18s ease-out; }
  .hd { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; font-size: 20px; font-weight: 700; color: #111; }
  .x { width: 40px; height: 40px; border: none; background: none; cursor: pointer; border-radius: 50%; display: flex;
    align-items: center; justify-content: center; color: #111; }
  .x:hover { background: rgba(0,0,0,.06); }
  @keyframes f { from { opacity: 0; } }
  @keyframes u { from { transform: translateY(14px) scale(.98); opacity: 0; } }
`;

class FieldTimeClockCard extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "name", selector: { text: {} } },
        { name: "subtitle", selector: { text: {} } },
        { name: "icon", selector: { icon: {} } },
        { name: "inline", selector: { boolean: {} } },
        { name: "auto_close", selector: { number: { min: 0, max: 120, mode: "box", unit_of_measurement: "s" } } },
        { name: "entity", selector: { entity: { domain: "sensor" } } },
      ],
      computeLabel: (s) =>
        ({
          name: "Name",
          subtitle: "Subtitle",
          icon: "Icon (leave empty for the Power Tech shield)",
          inline: "Show the keypad right on the dashboard (tablet / kiosk) instead of a button",
          auto_close: "Close the pop-up when untouched for (seconds, 0 = never)",
          entity: "Kiosk sensor (leave empty for automatic)",
        })[s.name],
    };
  }

  setConfig(config) {
    this._config = {
      name: "Time Clock",
      subtitle: "Clock in / out",
      icon: "",
      inline: false,
      auto_close: 8,
      ...config,
    };
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._built = false;
    if (this._hass) this._update();
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  getCardSize() {
    return this._config && this._config.inline ? 9 : 1;
  }

  getGridOptions() {
    return this._config && this._config.inline
      ? { columns: 12, min_columns: 6, rows: "auto" }
      : { columns: 12, min_columns: 3, rows: "auto" };
  }

  connectedCallback() {
    // Only the clock text changes - never rebuild the buttons under someone's finger.
    this._tick = setInterval(() => {
      const r = this._kioskRoot;
      if (!r) return;
      const now = new Date();
      const t = r.querySelector(".time");
      const d = r.querySelector(".date");
      if (t) t.textContent = now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
      if (d) d.textContent = now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
    }, 10000);
  }

  disconnectedCallback() {
    clearInterval(this._tick);
    if (!this._config || !this._config.inline) this._close(false);
  }

  get _entityId() {
    return findEntity(this._hass, this._config.entity || "sensor.power_tech_field_kiosk", isKiosk);
  }

  get _state() {
    return this._hass && this._hass.states[this._entityId];
  }

  _key(key, extra) {
    if (!this._hass) return;
    this._hass.callService("ptfield", "keypad", { key, ...(extra || {}) }).catch((e) => console.error("ptfield keypad", e));
  }

  /* ---------- tile / inline shell ---------- */

  _update() {
    if (!this._config || !this._hass) return;
    const c = this._config;
    if (!this._built) {
      this._built = true;
      if (c.inline) {
        this.shadowRoot.innerHTML = `<style>${KIOSK_CSS} ha-card { display: block; padding: 16px; }</style>
          <ha-card><div class="k" id="kiosk"></div></ha-card>`;
        this._kioskRoot = this.shadowRoot.getElementById("kiosk");
        this._bindKiosk(this._kioskRoot);
      } else {
        this.shadowRoot.innerHTML = `
          <style>
            ha-card { height: 64px; display: flex; align-items: center; gap: 14px; padding: 0 16px; cursor: pointer;
              box-sizing: border-box; background: var(--ptfield-tile-bg, #fff); border: 1px solid rgba(0,0,0,.12);
              -webkit-tap-highlight-color: transparent; transition: transform .08s; }
            ha-card:active { transform: scale(.985); }
            .b { width: 40px; height: 40px; flex: none; border-radius: 50%; background: var(--ptfield-accent, #111);
              color: #fff; display: flex; align-items: center; justify-content: center; }
            .b ha-icon { --mdc-icon-size: 22px; }
            .b img { width: 26px; height: 26px; object-fit: contain; }
            .n { font-size: 16px; font-weight: 700; color: var(--primary-text-color, #111); line-height: 1.2; }
            .s { font-size: 11px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: #BC1E24; }
            .off .s { color: #888; }
          </style>
          <ha-card id="tile" role="button" tabindex="0">
            <div class="b">${c.icon ? `<ha-icon icon="${esc(c.icon)}"></ha-icon>` : `<img src="${SHIELD_WHITE}" alt="">`}</div>
            <div><div class="n">${esc(c.name)}</div><div class="s" id="sub"></div></div>
          </ha-card>`;
        const tile = this.shadowRoot.getElementById("tile");
        tile.addEventListener("click", () => this._open());
        tile.addEventListener("keydown", (e) => (e.key === "Enter" || e.key === " ") && this._open());
      }
    }
    if (!c.inline) {
      const sub = this.shadowRoot.getElementById("sub");
      const ok = !!this._state && this._state.state !== "unavailable";
      sub.textContent = ok ? c.subtitle : "Offline";
      this.shadowRoot.getElementById("tile").classList.toggle("off", !ok);
    }
    this._paintKiosk();
  }

  /* ---------- pop-up ---------- */

  _open() {
    if (this._dlg) return;
    haptic();
    this._key("wake");
    const host = document.createElement("div");
    host.attachShadow({ mode: "open" }).innerHTML = `
      <style>${DIALOG_CSS}${KIOSK_CSS}</style>
      <div class="bg" id="bg">
        <div class="dlg" role="dialog" aria-modal="true" aria-label="${esc(this._config.name)}">
          <div class="hd"><button class="x" id="x" aria-label="Close"><ha-icon icon="mdi:close"></ha-icon></button>${esc(this._config.name)}</div>
          <div class="k" id="kiosk"></div>
        </div>
      </div>`;
    document.body.appendChild(host);
    this._dlg = host;
    const sr = host.shadowRoot;
    sr.getElementById("x").addEventListener("click", () => this._close(true));
    sr.getElementById("bg").addEventListener("click", (e) => e.target.id === "bg" && this._close(true));
    this._onKeydown = (e) => {
      if (e.composedPath().some((n) => n.tagName === "INPUT")) return;
      if (/^[0-9]$/.test(e.key)) this._press(e.key);
      else if (e.key === "Backspace") this._press("back");
      else if (e.key === "Escape") this._close(true);
    };
    window.addEventListener("keydown", this._onKeydown);
    this._kioskRoot = sr.getElementById("kiosk");
    this._bindKiosk(this._kioskRoot);
    this._lastMode = undefined;
    this._paintKiosk(true);
    this._armIdle();
  }

  _close(userAction) {
    if (!this._dlg) return;
    const mode = this._state && this._state.state;
    if (userAction && ["employee", "jobs", "job", "typing", "error"].includes(mode)) this._key("cancel");
    clearTimeout(this._idleTimer);
    clearTimeout(this._resultTimer);
    window.removeEventListener("keydown", this._onKeydown);
    this._dlg.remove();
    this._dlg = null;
    this._kioskRoot = null;
  }

  _armIdle() {
    clearTimeout(this._idleTimer);
    const secs = Number(this._config.auto_close) || 0;
    if (this._config.inline || !secs) return;
    this._idleTimer = setTimeout(() => {
      const mode = this._state && this._state.state;
      if (["employee", "jobs", "job", "working", "checking", "result"].includes(mode)) this._armIdle();
      else this._close(false);
    }, secs * 1000);
  }

  /* ---------- kiosk screen ---------- */

  _bindKiosk(root) {
    root.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-key]");
      if (b) this._press(b.dataset.key, b.dataset.ticket ? { ticket_id: b.dataset.ticket } : undefined);
    });
  }

  _press(key, extra) {
    haptic(["clock_in", "clock_out", "lunch_start", "lunch_end", "job_clock"].includes(key) ? "medium" : "light");
    this._armIdle();
    this._key(key, extra);
  }

  _paintKiosk(force) {
    const root = this._kioskRoot;
    if (!root || !this._hass) return;
    const st = this._state;
    if (!force && st === this._lastState) return;
    const typing = root.querySelector && root.querySelector("#jq");
    if (!force && typing && root.getRootNode().activeElement === typing && st && st.state === "jobs" && this._lastState && this._lastState.state === "jobs"
      && JSON.stringify(st.attributes.jobs) === JSON.stringify(this._lastState.attributes.jobs)) { this._lastState = st; return; }
    this._lastState = st;
    const mode = st ? st.state : "unavailable";
    const k = st ? st.attributes : {};

    // After a punch, show the confirmation briefly, then close the pop-up.
    if (this._dlg && mode !== this._lastMode) {
      if (mode === "result") {
        clearTimeout(this._resultTimer);
        this._resultTimer = setTimeout(() => this._close(false), 2200);
      }
      this._lastMode = mode;
    }

    const now = new Date();
    const clock = `<div class="time">${now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</div>
      <div class="date">${now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}</div>`;

    if (["employee", "working", "result"].includes(mode)) {
      const name = k.employee_name || "";
      const initials = name.split(" ").map((p) => p[0] || "").join("").slice(0, 2).toUpperCase();
      const photo = k.picture
        ? `<img class="photo" src="${esc(k.picture)}" alt="">`
        : k.gender
          ? `<div class="photo avatar">${avatarSvg(k.gender)}</div>`
          : `<div class="initials">${esc(initials)}</div>`;
      const status = k.status || "out";
      const fg = mode === "working" ? "#333" : status === "in" ? "#1F8A4C" : status === "break" ? "#C75B12" : "#BC1E24";
      const text = mode === "working" ? "Working…" : esc(k.status_text || "").split(" · ").join("<br>");
      const busy = mode !== "employee";
      const dis = busy ? "disabled" : "";
      let acts;
      if (status === "out") {
        acts = `<button class="cin wide" data-key="clock_in" ${dis}><ha-icon icon="mdi:login"></ha-icon>Clock In</button>`;
      } else if (status === "break") {
        acts = `<button class="lunch" data-key="lunch_end" ${dis}><ha-icon icon="mdi:food-off"></ha-icon>End lunch</button>
          <button class="cout" data-key="clock_out" ${dis}><ha-icon icon="mdi:logout"></ha-icon>Clock Out</button>`;
      } else {
        acts = `<button class="lunch" data-key="lunch_start" ${dis}><ha-icon icon="mdi:food"></ha-icon>Lunch</button>
          <button class="cout" data-key="clock_out" ${dis}><ha-icon icon="mdi:logout"></ha-icon>Clock Out</button>`;
      }
      const schedList = Array.isArray(k.schedule) ? k.schedule : [];
      const sched = mode === "result" ? "" : `<div class="sched"><div class="sh">Today's schedule</div>${schedList.length
        ? schedList.map((j) => `<div class="si"><b>#${esc(j.number)}</b> ${esc(j.title || "")}<div class="sc">${esc(j.customer || "")}${j.site && j.site !== j.customer ? " · " + esc(j.site) : ""}</div></div>`).join("")
        : `<div class="sc">${Array.isArray(k.schedule) ? "Nothing scheduled today" : "…"}</div>`}</div>`;
      root.innerHTML = `
        <div class="screen ${status} ${mode === "result" ? "res" : ""}">
          ${photo}
          <div class="ename">${esc(name)}</div>
          ${clock}
          <div class="status" style="color:${fg}">${text}</div>
          ${sched}
        </div>
        ${mode === "result" ? "" : `
        <div class="acts">
          ${acts}
          ${k.keypad_jobs ? `<button class="jobs wide" data-key="jobs" ${dis}><ha-icon icon="mdi:clipboard-text-outline"></ha-icon>${status === "out" ? "Clock in to a job…" : "Switch to a job…"}</button>` : ""}
          <button class="cancel" data-key="cancel" ${dis}>Cancel</button>
        </div>`}`;
      return;
    }

    if (mode === "jobs") {
      const jobs = Array.isArray(k.jobs) ? k.jobs : null;
      const row = (j) => `
        <button class="job" data-key="job_open" data-ticket="${esc(j.id)}">
          <div class="jn">#${esc(j.number)}${j.scheduled ? '<span class="tag">Today</span>' : ""}${j.stage ? `<span class="stage">${esc(j.stage)}</span>` : ""}</div>
          <div class="jt">${esc(j.title || "")}</div>
          <div class="jc">${esc(j.customer || "")}${j.site && j.site !== j.customer ? " · " + esc(j.site) : ""}</div>
          ${j.address ? `<div class="ja">📍 ${esc(j.address)}</div>` : ""}
        </button>`;
      const list = !jobs
        ? `<div class="msg busy">Loading jobs…</div>`
        : jobs.length
          ? jobs.map(row).join("")
          : `<div class="msg">${k.jobs_query ? "No tickets match." : "No jobs for you today."}</div>`;
      root.innerHTML = `
        <div class="jhead"><b>${esc(k.first_name || "")}</b>, pick a job</div>
        ${k.jobs_allowed === false ? "" : `<form class="search" id="jsearch"><input id="jq" placeholder="Ticket #, customer or address" value="${esc(k.jobs_query || "")}" autocomplete="off"><button type="submit" aria-label="Search"><ha-icon icon="mdi:magnify"></ha-icon></button></form>`}
        <div class="jlist">${list}</div>
        <div class="acts"><button class="cancel" data-key="job_back">Back</button></div>`;
      const f = root.querySelector("#jsearch");
      if (f) f.addEventListener("submit", (e) => { e.preventDefault(); this._key("job_search", { query: root.querySelector("#jq").value }); });
      return;
    }

    if (mode === "job") {
      const t = k.ticket;
      if (!t) { root.innerHTML = `<div class="msg busy">Loading…</div>`; return; }
      const here = k.ticket_id && k.ticket_id === t.id;
      const c = t.contact || {};
      const tasks = (t.tasks || []).map((x) => `<li class="${x.done ? "done" : ""}">${x.done ? "✔" : "○"} ${esc(x.name)}</li>`).join("");
      root.innerHTML = `
        <div class="ticket">
          <div class="tn">#${esc(t.number)}</div>
          <div class="tt">${esc(t.title || "")}</div>
          <div class="sec"><div class="lbl">LOCATION</div><b>${esc(t.site || t.customer || "")}</b>${t.address ? `<div>${esc(t.address)}</div>` : ""}</div>
          ${c.name || c.phone ? `<div class="sec"><div class="lbl">CONTACT</div><b>${esc(c.name || "")}</b>${c.phone ? `<div>${esc(c.phone)}</div>` : ""}</div>` : ""}
          ${t.description ? `<div class="sec desc">${esc(t.description).slice(0, 600)}</div>` : ""}
          ${tasks ? `<div class="sec"><div class="lbl">TASKS</div><ul>${tasks}</ul></div>` : ""}
        </div>
        <div class="acts">
          ${here ? `<div class="wide msg">You're on this job now.</div>` : `<button class="cin wide" data-key="job_clock"><ha-icon icon="mdi:login"></ha-icon>${k.status === "out" ? "Clock in to" : "Switch to"} #${esc(t.number)}</button>`}
          <button class="cancel" data-key="job_back">Back to the list</button>
        </div>`;
      return;
    }

    const typed = ((k.display || "").match(/●/g) || []).length;
    const filled = mode === "checking" ? 4 : typed;
    const dots = [0, 1, 2, 3].map((i) => `<span class="${i < filled ? "f" : ""}"></span>`).join("");
    let msg = `<div class="msg">Enter your PIN</div>`;
    if (mode === "typing") msg = `<div class="msg">&nbsp;</div>`;
    if (mode === "checking") msg = `<div class="msg busy">Checking…</div>`;
    if (mode === "error") msg = `<div class="msg err">${esc(k.display || "")}</div>`;
    if (mode === "unavailable" || !st) msg = `<div class="msg err">Time clock is offline</div>`;
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9"]
      .map((n) => `<button data-key="${n}">${n}</button>`)
      .join("");
    root.innerHTML = `
      <div class="screen"><div class="brand"><img src="${SHIELD}" alt="">TIME CLOCK</div>${clock}<div class="dots">${dots}</div>${msg}</div>
      <div class="pad">
        ${keys}
        <button class="clr" data-key="clear" aria-label="Clear"><ha-icon icon="mdi:close"></ha-icon></button>
        <button data-key="0">0</button>
        <button class="bk" data-key="back" aria-label="Back"><ha-icon icon="mdi:backspace-outline"></ha-icon></button>
      </div>`;
  }
}

if (!customElements.get("ptfield-whos-in-card")) customElements.define("ptfield-whos-in-card", FieldWhosInCard);
if (!customElements.get("ptfield-time-clock-card")) customElements.define("ptfield-time-clock-card", FieldTimeClockCard);

window.customCards = window.customCards || [];
for (const c of [
  {
    type: "ptfield-time-clock-card",
    name: "Power Tech Field Time Clock",
    description: "PIN keypad for employees to clock in, go to lunch and clock out.",
  },
  {
    type: "ptfield-whos-in-card",
    name: "Power Tech Field Who's In",
    description: "Photos, jobs and clock-in times of everyone on the clock.",
  },
]) {
  if (!window.customCards.some((x) => x.type === c.type))
    window.customCards.push({ ...c, preview: true, documentationURL: "https://github.com/powertbs/ha-power-tech-field" });
}

console.info(`%c PTFIELD-CARDS %c ${CARDS_VERSION} `, "background:#111;color:#fff;border-radius:3px 0 0 3px", "background:#BC1E24;color:#fff;border-radius:0 3px 3px 0");
