const DOMAIN = "home_live_activities";
const COMMAND = DOMAIN + "/dashboard/";
const INTEGRATION = "/config/integrations/integration/" + DOMAIN;
const triggerPattern = /^\{\{ is_state\(("[^"]*"), ("(?:[^"\\]|\\.)*")\) \}\}$/;
const entityPattern = /^[a-z0-9_]+\.[a-z0-9_]+$/;
const isTemplate = (value) => typeof value === "string" && (value.includes("{{") || value.includes("{%"));
// Colours for the preview only. The app draws its own system colours.
const swatches = {
  blue: "#74b4ff", teal: "#60e0d1", green: "#99e187", yellow: "#f5df7f", orange: "#ffbe7b",
  red: "#ffa3a0", pink: "#ffa8d2", purple: "#d0b2ff", indigo: "#adbaff", gray: "#bcc5d4",
  brown: "#d2ad8a", black: "#5b6475", white: "#f5f8ff", primary: "#f5f8ff", secondary: "#b8c4d9",
};
const blockNames = {
  header: "Header", text: "Text", progress: "Progress", timer: "Timer", rows: "Detail rows",
  tiles: "Tiles", buttons: "Buttons", columns: "Columns", divider: "Divider",
};
const blockHelp = {
  header: "Symbol, title, subtitle and a status on the right.",
  text: "A line or paragraph of text.",
  progress: "A bar or ring. The value is a percentage from 0 to 100.",
  timer: "Counts down to an end time, or up from a start time.",
  rows: "Label and value pairs.",
  tiles: "Up to four small cards side by side, such as one per bin.",
  buttons: "Up to three buttons. Each one runs the action you give it below.",
  columns: "Up to three blocks side by side.",
  divider: "A thin line.",
};
const itemFields = {
  rows: [["symbol", "SF Symbol"], ["label", "Label"], ["value", "Value"], ["color", "Colour"]],
  tiles: [["symbol", "SF Symbol"], ["title", "Title"], ["subtitle", "Subtitle"], ["image", "Image path"], ["color", "Colour"]],
  buttons: [["id", "Button ID"], ["label", "Label"], ["symbol", "SF Symbol"], ["color", "Colour"]],
};
const glanceKinds = [["", "Automatic"], ["symbol", "SF Symbol"], ["text", "Short text"], ["progress", "Progress (%)"], ["timer", "Timer"]];
const blockIcons = {
  header: "page-layout-header", text: "format-text", progress: "percent-circle-outline", timer: "timer-outline",
  rows: "format-list-bulleted", tiles: "view-grid-outline", buttons: "gesture-tap-button", columns: "view-column-outline",
  divider: "minus",
};
const presetIcons = {
  blank: "file-outline", entity_state: "toggle-switch-outline", waste_collection: "delete-variant",
  print_job: "printer-3d", watering: "sprinkler-variant",
};
const glanceSlots = {
  leading: ["Leading", "Left of the camera"],
  trailing: ["Trailing", "Right of the camera"],
  minimal: ["Minimal", "When another activity shares the island"],
};
const palette = ["blue", "teal", "green", "yellow", "orange", "red", "pink", "purple", "indigo", "gray"];
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const appBuilds = { development: "Xcode builds", production: "TestFlight builds" };
// What a phone's delivery state means to the person who has to fix it.
const deliveryLabels = {
  provider_not_configured: "Push provider not connected",
  environment_mismatch: "Installed from a different app build",
  live_activities_disabled: "Live Activities off on this phone",
  not_supported_by_app: "App update needed",
};

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function words(value) {
  const text = String(value ?? "").replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function icon(name) {
  return `<ha-icon icon="mdi:${name}" aria-hidden="true"></ha-icon>`;
}

// The preview draws SF Symbols with the nearest Material Design icon.
const sfIcons = {
  "trash": "trash-can-outline", "trash.fill": "trash-can", "leaf.fill": "leaf", "leaf": "leaf",
  "newspaper.fill": "newspaper-variant", "newspaper": "newspaper-variant-outline",
  "shippingbox.fill": "package-variant-closed", "shippingbox": "package-variant", "wineglass.fill": "glass-wine",
  "wineglass": "glass-wine", "calendar": "calendar", "checkmark": "check", "checkmark.circle.fill": "check-circle",
  "washer.fill": "washing-machine", "washer": "washing-machine", "dryer.fill": "tumble-dryer",
  "dishwasher.fill": "dishwasher", "tornado": "weather-tornado", "stop.fill": "stop", "pause.fill": "pause",
  "play.fill": "play", "plus": "plus", "minus": "minus", "xmark": "close",
  "cube.transparent": "cube-outline", "printer.fill": "printer", "thermometer.medium": "thermometer",
  "square.stack.3d.up": "layers-outline", "drop.fill": "water", "sprinkler.and.droplets.fill": "sprinkler-variant",
  "house.fill": "home", "house": "home-outline", "lock.fill": "lock", "lock.open.fill": "lock-open-variant",
  "door.garage.closed": "garage", "door.garage.open": "garage-open", "window.vertical.open": "window-open-variant",
  "shield.lefthalf.filled": "shield-half-full", "bolt.fill": "flash", "car.fill": "car", "bell.fill": "bell",
  "lightbulb.fill": "lightbulb", "fan.fill": "fan", "flame.fill": "fire", "timer": "timer-outline",
  "clock.fill": "clock", "battery.100": "battery", "powerplug.fill": "power-plug", "sun.max.fill": "white-balance-sunny",
};

function sfIcon(name) {
  return icon(sfIcons[name] || sfIcons[String(name).replace(/\.fill$/, "")] || "shape-outline");
}

// Illustrative data for the configured layout only. Never evaluates templates,
// changes HA states, or enters a save / dispatch request.
function demoPreview(definition, now = Date.now()) {
  const hint = `${definition.name} ${JSON.stringify(definition.blocks || [])}`.toLowerCase();
  const watering = /irrigat|water|sprinkler|drop.fill/.test(hint);
  const printing = /print|cube.transparent/.test(hint);
  const minutes = watering ? 12 : printing ? 84 : 32;
  const end = new Date(now + minutes * 60000).toISOString();
  const start = new Date(now - 18 * 60000).toISOString();
  const status = watering ? "Watering" : printing ? "Printing" : "Running";
  const sample = (value, key, context = {}) => {
    if (!isTemplate(value)) {
      if (key === "progress") return Math.max(0, Math.min(1, Number(value || 0) / 100));
      return structuredClone(value);
    }
    if (key === "color" || key === "accent") return watering ? "teal" : printing ? "purple" : "blue";
    if (key === "symbol") return watering ? "drop.fill" : printing ? "cube.transparent" : "bolt.fill";
    if (key === "image" || key === "url") return undefined;
    if (key === "end") return end;
    if (key === "start") return start;
    if (key === "progress" || (key === "value" && context.type === "progress")) return 0.68;
    if (key === "title") return definition.name || "Demo activity";
    if (key === "status") return status;
    if (key === "subtitle") return watering ? "Front lawn · Zone 2 of 4" : printing ? "Planter.gcode · Layer 142 of 210" : "Cycle in progress";
    if (key === "label") return "Time remaining";
    if (key === "value") {
      const label = String(context.label || "").toLowerCase();
      if (/temp/.test(label)) return printing ? "210 °C" : "22 °C";
      if (/power/.test(label)) return "420 W";
      if (/batter/.test(label)) return "86%";
      if (/area/.test(label)) return "48 m²";
      if (/water|flow/.test(label)) return "8.4 L/min";
      return "68%";
    }
    if (key === "text") return context.type === "progress" ? "68%" : `${minutes} min left`;
    return "Sample";
  };
  const object = (raw) => Object.fromEntries(Object.entries(raw || {})
    .filter(([key]) => key !== "visible")
    .map(([key, value]) => [key, value && typeof value === "object" && !Array.isArray(value)
      ? object(value) : sample(value, key, raw)]));
  const block = (raw) => {
    if (raw.visible === false) return null;
    const result = object(raw);
    if (raw.type === "progress" && !isTemplate(raw.value)) result.value = Math.max(0, Math.min(1, Number(raw.value || 0) / 100));
    if (raw.type === "columns") result.items = (Array.isArray(raw.items) ? raw.items : []).map(block).filter(Boolean);
    else if (["tiles", "rows", "buttons"].includes(raw.type)) {
      if (Array.isArray(raw.items)) result.items = raw.items.filter((item) => item.visible !== false).map(object);
      else if (raw.type === "tiles") result.items = (definition.calendars || []).slice(0, 4).map((calendar) => ({
        title: calendar.label || "Collection", subtitle: "Tomorrow · 06:00", symbol: calendar.symbol || "trash.fill",
        color: calendar.color || "orange", image: calendar.image,
      }));
      else if (raw.type === "buttons") result.items = Object.keys(definition.actions || {}).slice(0, 3)
        .map((id) => ({ id, label: words(id), symbol: "checkmark" }));
      else result.items = [{ label: "Progress", value: "68%" }, { label: "Time left", value: `${minutes} min` }];
    }
    return result;
  };
  return { content: { accent: sample(definition.accent || "blue", "accent"),
    url: sample(definition.url, "url"), blocks: (Array.isArray(definition.blocks) ? definition.blocks : [
      { type: "header", title: definition.name || "Demo activity", status },
      { type: "progress", value: 68, text: "68%" },
      { type: "timer", end, label: "Time left" },
    ]).map(block).filter(Boolean),
    compact: object(definition.compact) } };
}

// Fields that can name an entity: an entity ID, "@entity", a template or JSON that mentions some.
const entityFields = [
  "#editor input[data-path]:not([type=checkbox]):not([type=number]):not([data-path=name]):not([data-path=id])",
  "#editor textarea[data-path]", "#editor textarea[data-json]", "#trigger-entity", "#preset-form input[list]",
].join(", ");
const entityMention = /\b[a-z0-9_]+\.[a-z0-9_]+\b/g;

// The entity a field's whole value names, or "".
function wholeEntity(value) {
  const text = String(value ?? "").trim().replace(/^@/, "");
  return entityPattern.test(text) ? text : "";
}

function option(value, text, selected) {
  return `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(text)}</option>`;
}

function boundValue(value) {
  if (typeof value !== "string") return value ?? "";
  const match = /^\{\{ states\("([a-z0-9_]+\.[a-z0-9_]+)"\) \}\}$/.exec(value);
  return match ? "@" + match[1] : value;
}

function readBound(value) {
  if (value.startsWith("@") && entityPattern.test(value.slice(1))) {
    return "{{ states(" + JSON.stringify(value.slice(1)) + ") }}";
  }
  return value;
}

function getPath(object, path) {
  return path.split(".").reduce((node, key) => (node == null ? undefined : node[key]), object);
}

function setPath(object, path, value) {
  const keys = path.split(".");
  let node = object;
  keys.slice(0, -1).forEach((key, index) => {
    if (node[key] == null || typeof node[key] !== "object") node[key] = /^\d+$/.test(keys[index + 1]) ? [] : {};
    node = node[key];
  });
  const last = keys[keys.length - 1];
  if (value === undefined) {
    if (Array.isArray(node)) node.splice(Number(last), 1);
    else delete node[last];
  } else {
    node[last] = value;
  }
}

// A text field bound to a path in the draft. "@sensor.x" stands for that entity's state.
function field(path, label, value, attributes = "") {
  if (isTemplate(value) && !attributes.includes("class=")) attributes += ' class="mono"';
  return `<label>${label}<input data-path="${path}" data-bound value="${esc(boundValue(value))}" list="bindings" ${attributes}></label>`;
}

function area(path, label, value, attributes = "") {
  return `<label>${label}<textarea data-path="${path}" data-bound rows="2" ${attributes}>${esc(boundValue(value))}</textarea></label>`;
}

function choice(path, label, options, value) {
  const list = options.map((item) => (Array.isArray(item) ? item : [item, words(item)]));
  if (value != null && value !== "" && !list.some(([key]) => key === value)) list.push([value, value]);
  return `<label>${label}<select data-path="${path}">${list.map(([key, text]) => option(key, text, value ?? "")).join("")}</select></label>`;
}

// The preview colour of a colour value, or nothing for a template or an empty field.
function dotColor(value) {
  if (typeof value !== "string") return "";
  if (/^#[0-9a-f]{6}$/i.test(value)) return value;
  return swatches[value] || "";
}

function colorField(path, value, label = "Colour") {
  const shown = boundValue(value);
  return `<label>${label}<span class="with-dot"><span class="dot" style="--dot:${dotColor(shown) || "transparent"}"></span>
    <input data-path="${path}" data-bound data-color value="${esc(shown)}" list="colors" placeholder="Default" spellcheck="false"></span></label>`;
}

// Named colours as swatches, with a free field for anything else (#hex, a template).
function swatchPicker(path, value, label) {
  const current = typeof value === "string" ? value : "";
  const custom = current && !palette.includes(current) ? boundValue(current) : "";
  return `<div class="field swatch-field"><span class="field-label">${label}</span>
    <div class="swatches" role="group" aria-label="${label}">
      ${palette.map((color) => `<button type="button" class="swatch" data-action="swatch" data-path="${path}" data-value="${color}"
        style="--dot:${swatches[color]}" aria-label="${words(color)}" title="${words(color)}" aria-pressed="${color === current}"></button>`).join("")}
    </div>
    <input class="swatch-custom" data-path="${path}" data-bound data-color value="${esc(custom)}" list="colors"
      placeholder="Or another colour, #hex or template" spellcheck="false" aria-label="Custom ${label.toLowerCase()}"></div>`;
}

// A row of mutually exclusive choices, drawn as an iOS-style segmented control.
function segmented(name, options, value, label) {
  return `<div class="segmented" role="radiogroup" aria-label="${label}">${options.map(([key, text, symbol]) => `
    <label><input type="radio" name="${name}" value="${key}" ${key === value ? "checked" : ""}><span>${symbol ? icon(symbol) : ""}${text}</span></label>`).join("")}</div>`;
}

function symbolField(path, value) {
  return field(path, "SF Symbol", value, 'placeholder="house.fill" spellcheck="false" class="mono"');
}

function clean(value) {
  if (Array.isArray(value)) return value.map(clean);
  if (value && typeof value === "object") {
    const result = {};
    for (const [key, item] of Object.entries(value)) {
      if (item === "" || item === undefined || item === null) continue;
      result[key] = clean(item);
    }
    return result;
  }
  return value;
}

class HomeLiveActivities extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.entities = [];
  }

  set hass(value) {
    this._hass = value;
    if (this.isConnected && !this.started) this.initialize();
  }

  set narrow(value) {
    this.toggleAttribute("narrow", value);
  }

  connectedCallback() {
    if (this._hass && !this.started) this.initialize();
  }

  initialize() {
    this.started = true;
    this.shadowRoot.innerHTML = `
      <style>${styles}</style>
      <header class="toolbar">
        <button id="menu" class="icon-button" aria-label="Toggle sidebar">${icon("menu")}</button>
        <span>Live Activities</span>
      </header>
      <main>
        <header class="heading">
          <div><h1>Live Activities</h1><p>Design what appears on your iPhone, and when.</p></div>
          <div class="actions">
            <button id="refresh" class="icon-button" aria-label="Refresh dashboard" title="Refresh dashboard">${icon("refresh")}</button>
            <button id="new" class="primary" disabled>${icon("plus")} New activity</button>
          </div>
        </header>
        <div id="notice" role="status">Loading activities…</div>
        <section id="setup" class="setup" aria-labelledby="setup-title" hidden></section>
        <div id="summary" class="summary"></div>
        <div class="workspace">
          <aside id="library" aria-label="Activities"></aside>
          <section id="workspace" aria-label="Activity editor"></section>
        </div>
        <details id="phones" aria-label="Registered phones"></details>
        <datalist id="entities"></datalist>
        <datalist id="bindings"></datalist>
        <datalist id="colors"></datalist>
      </main>`;
    this.shadowRoot.addEventListener("click", (event) => this.onClick(event));
    this.shadowRoot.addEventListener("change", (event) => this.onChange(event));
    this.shadowRoot.addEventListener("input", (event) => this.onInput(event));
    this.shadowRoot.addEventListener("error", (event) => {
      if (event.target.matches?.("img.pv-image")) event.target.hidden = true;
    }, true);
    this.shadowRoot.addEventListener("submit", (event) => {
      event.preventDefault();
      if (event.target.id === "preset-form") this.buildPreset();
      else this.save();
    });
    this.refresh();
    this.loadEntities();
  }

  get form() {
    return this.shadowRoot.getElementById("editor");
  }

  find(id) {
    return this.shadowRoot.getElementById(id);
  }

  request(action, data = {}) {
    return this._hass.callWS({ type: COMMAND + action, ...data });
  }

  async loadEntities() {
    try {
      this.entities = await this.request("entities");
    } catch {
      this.entities = Object.keys(this._hass.states || {}).sort();
    }
    for (const id of ["entities", "bindings"]) {
      this.find(id).replaceChildren(...this.entities.map((entity) => {
        const item = document.createElement("option");
        item.value = id === "bindings" ? "@" + entity : entity;
        return item;
      }));
    }
    this.shadowRoot.querySelectorAll("datalist[data-domain]").forEach((list) => this.fillDomain(list));
    this.linkEntities();
    if (this.draft) this.shadowRoot.querySelectorAll("[data-summary]").forEach((node) => { node.innerHTML = this.summaryHtml(node.dataset.summary); });
  }

  // Entities -----------------------------------------------------------------

  knownEntity(entity) {
    return Boolean(entity && (this._hass?.states?.[entity] || this.entities.includes(entity)));
  }

  entityName(entity) {
    return this._hass?.states?.[entity]?.attributes?.friendly_name || entity;
  }

  entityLink(entity, className = "entity-chip") {
    const name = this.entityName(entity);
    return `<button type="button" class="${className}" data-entity="${esc(entity)}" title="Open ${esc(name)}"
      aria-label="Open ${esc(name)} (${esc(entity)})">${className === "entity-chip" ? icon("open-in-new") : ""}<span>${esc(entity)}</span></button>`;
  }

  // Opens Home Assistant's own entity dialog, as a card in a dashboard does.
  openEntity(entityId) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId } }));
  }

  // Gives every field that names an entity a button that opens it.
  linkEntities() {
    this.shadowRoot.querySelectorAll(entityFields).forEach((input) => {
      if (!input.parentElement.classList.contains("entity-field")) {
        const wrap = document.createElement("span");
        wrap.className = "entity-field";
        input.replaceWith(wrap);
        const button = document.createElement("button");
        button.type = "button";
        button.className = "entity-open";
        button.hidden = true;
        button.innerHTML = icon("open-in-new");
        const refs = document.createElement("span");
        refs.className = "entity-refs";
        refs.hidden = true;
        wrap.append(input, button);
        (wrap.parentElement.closest(".with-dot") || wrap).after(refs);
      }
      this.syncEntity(input);
    });
  }

  // A whole-value entity gets a button in the field; entities a template or JSON mentions are listed below it.
  syncEntity(input) {
    const wrap = input.closest(".entity-field");
    const button = wrap?.querySelector(":scope > .entity-open");
    const refs = (wrap?.closest(".with-dot") || wrap)?.nextElementSibling;
    if (!button || !refs?.classList.contains("entity-refs")) return;
    const whole = wholeEntity(input.value);
    const linked = this.knownEntity(whole) ? whole : "";
    button.hidden = !linked;
    wrap.classList.toggle("linked", Boolean(linked));
    if (linked) {
      const name = this.entityName(linked);
      button.dataset.entity = linked;
      button.title = `Open ${name}`;
      button.setAttribute("aria-label", `Open ${name} (${linked})`);
    }
    const mentioned = whole ? [] : [...new Set(input.value.match(entityMention) || [])].filter((entity) => this.knownEntity(entity)).slice(0, 8);
    refs.hidden = !mentioned.length;
    refs.innerHTML = mentioned.map((entity) => this.entityLink(entity)).join("");
  }

  fillDomain(list) {
    const domain = list.dataset.domain;
    list.replaceChildren(...this.entities.filter((entity) => entity.startsWith(domain + ".")).map((entity) => {
      const item = document.createElement("option");
      item.value = entity;
      return item;
    }));
  }

  notice(message = "", error = false) {
    this.find("notice").textContent = message;
    this.find("notice").classList.toggle("error", error);
  }

  async refresh() {
    const button = this.find("refresh");
    if (button.disabled || this.mutating) return;
    button.disabled = true;
    try {
      this.data = await this.request("read");
      // Start with useful content. Later refreshes preserve the user's selection or closed editor.
      if (!this.overviewLoaded) {
        this.selected = (this.data.activities.find((item) => item.status.state === "active")
          || this.data.activities[0])?.id || null;
        this.overviewLoaded = true;
      }
      this.find("colors").replaceChildren(...this.data.layout.colors.map((color) => {
        const item = document.createElement("option");
        item.value = color;
        return item;
      }));
      this.renderOverview();
      this.renderPhones();
      if (!this.form && !this.find("preset-form")) {
        this.renderEditor(this.data.activities.find((item) => item.id === this.selected));
      } else {
        const selected = this.data.activities.find((item) => item.id === this.selected);
        if (selected && this.find("delivery")) this.find("delivery").outerHTML = this.delivery(selected);
      }
      this.notice();
    } catch (error) {
      this.notice(error.message || "Could not load activities. Try refreshing.", true);
    } finally {
      button.disabled = false;
    }
  }

  renderOverview() {
    const { activities, devices, provider_environment, provider_addon, yaml_error } = this.data;
    const provider = this.providerSummary();
    const ready = devices.filter((device) =>
      device.activities_enabled && device.token_ready && device.supports_custom
      && device.environment === provider_environment);
    const notifyReady = devices.filter((device) => device.notifications === "ready").length;
    const dashboardCount = activities.filter((activity) => activity.source === "dashboard").length;
    const running = activities.filter((activity) => activity.status.state === "active").length;
    const newButton = this.find("new");
    newButton.disabled = dashboardCount >= this.data.max_activities;
    newButton.title = newButton.disabled ? "Dashboard activity limit reached" : "";
    this.find("summary").innerHTML = `
      <section class="summary-card">
        <div class="summary-icon">${icon("cellphone")}</div>
        <div><span>Phones</span><strong>${devices.length} registered</strong><small>${ready.length} activity ready · ${notifyReady} notification ready</small>
          <button class="summary-link" id="manage-phones">Manage phones ${icon("arrow-right")}</button></div>
      </section>
      <section class="summary-card">
        <div class="summary-icon">${icon("cloud-upload-outline")}</div>
        <div><span>Push provider</span><strong>${esc(provider.label)}</strong><small>${esc(provider.note)}</small>
          <div class="summary-links">
            <a class="summary-link" href="${INTEGRATION}">Integration ${icon("arrow-right")}</a>
            ${provider_addon ? `<a class="summary-link" href="/config/app/${encodeURIComponent(provider_addon)}/config">Add-on ${icon("arrow-right")}</a>` : ""}
          </div></div>
      </section>
      <section class="summary-card">
        <div class="summary-icon">${icon("play-circle-outline")}</div>
        <div><span>Activities</span><strong>${running} active</strong><small>${activities.length} configured</small></div>
      </section>`;
    this.renderSetup(ready.length);
    this.find("library").innerHTML = `
      <div class="library-heading"><h2>Activities</h2><span>${activities.length}</span></div>
      <label class="mobile-picker">Activity<select id="activity-picker">
        ${option("", "Select an activity", this.selected || "")}
        ${activities.map((item) => option(item.id, `${item.name} · ${item.enabled ? words(item.status.state) : "Disabled"}`, this.selected)).join("")}
      </select></label>
      ${yaml_error ? `<p class="error">${esc(yaml_error)}</p>` : ""}
      ${activities.length ? activities.map((item) => `
        <button class="activity" data-open="${esc(item.id)}" aria-pressed="${this.selected === item.id}">
          <span class="activity-icon ${item.enabled ? "state-" + esc(item.status.state) : "state-disabled"}">${icon(item.status.state === "active" ? "play-circle-outline" : "cellphone-screenshot")}</span>
          <span class="activity-label"><strong>${esc(item.name)}</strong>
            <small>${item.source === "yaml" ? "YAML · " : ""}${esc(item.enabled ? words(item.status.state) : "Disabled")}${item.warnings?.length ? " · " + item.warnings.length + " warning" + (item.warnings.length > 1 ? "s" : "") : ""}</small></span>
          ${icon("chevron-right")}
        </button>`).join("") : '<p class="muted empty-list">No activities yet.</p>'}`;
  }

  providerSummary() {
    const { state, environment } = this.data.provider || {};
    const builds = appBuilds[environment || this.data.provider_environment] || "";
    const summaries = {
      apple: ["Delivering to Apple", builds ? `For ${builds}` : ""],
      test: ["Test mode", "Pushes are recorded, not sent to Apple"],
      not_configured: ["Not connected", "Pushes are off"],
      unreachable: ["Not answering", "Check the add-on, then refresh"],
      unauthorized: ["Credential rejected", "Choose Restart provider under Configure"],
    };
    const [label, note] = summaries[state] || ["Unknown mode", "Update the push provider add-on"];
    return { state, label, note };
  }

  // A checklist from installation to an activity on a phone. It disappears once every step is done.
  renderSetup(readyPhones) {
    const { state } = this.data.provider || {};
    const connected = state === "apple" || state === "test";
    const configure = (text) => `<a class="setup-link" href="${INTEGRATION}">${text} ${icon("arrow-right")}</a>`;
    const steps = [
      { done: connected, title: "Connect the push provider",
        detail: state === "unreachable" ? "The provider is not answering. Check its add-on log, then refresh."
          : state === "unauthorized" ? "The provider rejected the credential. Choose Restart provider under Configure."
          : "Install it from the integration’s Configure menu, or connect an external one.",
        action: configure("Configure") },
      { done: state === "apple", title: "Add the Apple push key",
        detail: "Until then the provider runs in test mode and nothing reaches a phone. Choose Configure → Add or replace the APNs key.",
        action: connected && this.data.provider_addon ? configure("Add key") : "" },
      { done: readyPhones > 0, title: "Register an iPhone",
        detail: this.data.devices.length
          ? "A phone is registered but cannot show activities yet. Manage phones shows why."
          : "In the iPhone app, sign in to this server and select Register this iPhone.",
        action: this.data.devices.length ? `<button type="button" class="setup-link" data-manage-phones>Manage phones ${icon("arrow-right")}</button>` : "" },
      { done: this.data.activities.length > 0, title: "Create an activity",
        detail: "Start from a preset, then choose Show on my phone to try it.",
        action: `<button type="button" class="setup-link" data-new>New activity ${icon("arrow-right")}</button>` },
    ];
    const done = steps.filter((step) => step.done).length;
    const setup = this.find("setup");
    setup.hidden = done === steps.length;
    if (setup.hidden) return void setup.replaceChildren();
    setup.innerHTML = `
      <div class="setup-head"><h2 id="setup-title">Get Live Activities on your iPhone</h2><span>${done} of ${steps.length} done</span></div>
      <ol>${steps.map((step) => `
        <li class="${step.done ? "done" : "todo"}">
          <span class="setup-mark" aria-hidden="true">${icon(step.done ? "check-circle" : "circle-outline")}</span>
          <div><strong>${step.title}</strong><span class="visually-hidden">${step.done ? "Done" : "To do"}</span>
            ${step.done ? "" : `<small>${step.detail}</small>`}</div>
          ${step.done ? "" : step.action}
        </li>`).join("")}</ol>`;
  }

  renderPhones() {
    const devices = this.data.devices;
    this.find("phones").innerHTML = `
      <summary class="phones-heading"><span>${icon("cellphone")}<strong>Manage phones</strong><span class="count">${devices.length}</span></span><span class="phones-toggle">${icon("chevron-down")}</span></summary>
      <div class="phones-body"><p class="muted phones-help">Rename phones, or send a test notification or Live Activity. Leave a name empty to use the app’s name. Automations can use each phone’s notify action in place of the Companion app’s <code>notify.mobile_app_…</code>.</p>
      ${devices.length ? devices.map((device) => `
        <article class="phone-row">
          <div class="phone-meta">
            <strong>${esc(device.name)}</strong>
            <small>${esc(device.owner || "Unknown user")} · iOS ${esc(device.os_version)}${device.renamed ? " · App name: " + esc(device.app_name) : ""}</small>
            <small>${esc(this.phoneStatus(device))} · Notifications: ${esc(this.notificationStatus(device))}</small>
            ${device.last_notification ? `<small>Last notification: ${esc(words(device.last_notification.status))}</small>` : ""}
            ${device.notify_action ? `<small>Action: <code>${esc(device.notify_action)}</code></small>` : ""}
          </div>
          <label>Name<input data-rename="${esc(device.id)}" value="${esc(device.name)}" maxlength="64" spellcheck="false"></label>
          <div class="phone-actions">
            <button class="secondary" data-save-name="${esc(device.id)}">Save name</button>
            ${device.renamed ? `<button class="secondary" data-reset-name="${esc(device.id)}">Use app name</button>` : ""}
            <button class="secondary" data-test-notify="${esc(device.id)}" ${device.notifications === "ready" ? "" : "disabled"}>Send test</button>
            <button class="secondary" data-test-live="${esc(device.id)}" ${device.supports_custom && device.activities_enabled ? "" : "disabled"}>Test Live Activity</button>
          </div>
        </article>`).join("") : '<p class="muted empty-list">Connect the iPhone app to register a phone.</p>'}</div>`;
  }

  // Presets ------------------------------------------------------------------

  renderPresets() {
    this.find("workspace").innerHTML = `
      <div class="editor-heading">
        <div><h2 tabindex="-1" id="editor-title">New activity</h2><p>Pick a starting point. You can change everything afterwards.</p></div>
        <button type="button" class="icon-button" id="close" aria-label="Close">${icon("close")}</button>
      </div>
      <div class="presets">
        ${this.data.presets.map((preset) => `
          <button type="button" class="preset" data-preset="${esc(preset.id)}">
            <span class="preset-icon">${icon(presetIcons[preset.id] || "cellphone-screenshot")}</span>
            <span class="preset-text"><strong>${esc(preset.name)}</strong><small>${esc(preset.description)}</small></span>
            ${icon("chevron-right")}
          </button>`).join("")}
      </div>`;
  }

  renderPresetForm(preset) {
    if (!preset.inputs.length) {
      this.preset = preset;
      this.buildPreset();
      return;
    }
    this.preset = preset;
    this.find("workspace").innerHTML = `
      <div class="editor-heading">
        <div><h2 tabindex="-1" id="editor-title">${esc(preset.name)}</h2><p>${esc(preset.description)}</p></div>
        <button type="button" class="icon-button" id="close" aria-label="Close">${icon("close")}</button>
      </div>
      <form id="preset-form" class="section">
        <div class="grid">
          ${preset.inputs.map((input) => {
            const label = esc(input.label) + (input.required ? "" : ' <small class="inline">optional</small>');
            if (input.type === "select") {
              return `<label>${label}<select name="${esc(input.name)}">${input.options.map(([key, text]) =>
                option(key, text, input.default)).join("")}</select></label>`;
            }
            const list = input.type === "entity" ? (input.domain ? `domain-${input.domain}` : "entities") : "";
            const type = input.type === "time" ? 'type="time"' : "";
            return `<label>${label}<input name="${esc(input.name)}" value="${esc(input.default ?? "")}" ${type}
              ${list ? `list="${list}" spellcheck="false" placeholder="${esc((input.domain || "sensor") + ".…")}"` : ""}
              ${input.required ? "required" : ""}></label>`;
          }).join("")}
        </div>
        ${[...new Set(preset.inputs.filter((input) => input.domain).map((input) => input.domain))].map((domain) =>
          `<datalist id="domain-${esc(domain)}" data-domain="${esc(domain)}"></datalist>`).join("")}
        <div class="form-actions flush"><button type="submit" class="primary">Continue</button>
          <button type="button" class="secondary" data-back>Back</button></div>
      </form>`;
    this.shadowRoot.querySelectorAll("datalist[data-domain]").forEach((list) => this.fillDomain(list));
    this.linkEntities();
  }

  async buildPreset() {
    const inputs = {};
    const form = this.find("preset-form");
    if (form) {
      if (!form.reportValidity()) return;
      for (const [key, value] of new FormData(form)) if (String(value).trim()) inputs[key] = String(value).trim();
    }
    try {
      const definition = await this.request("preset", { preset: this.preset.id, inputs });
      const taken = new Set(this.data.activities.map((item) => item.id));
      let id = this.preset.id === "blank" ? "" : this.preset.id;
      for (let index = 2; id && taken.has(id); index += 1) id = `${this.preset.id}_${index}`.slice(0, 32);
      this.renderEditor(null, { ...definition, id });
    } catch (error) {
      this.notice(error.message || "Could not use that preset.", true);
    }
  }

  // Editor -------------------------------------------------------------------

  renderEditor(item, draft = null) {
    const workspace = this.find("workspace");
    clearTimeout(this.previewTimer);
    if (!item && !draft) {
      workspace.innerHTML = `<div class="empty">
        <div class="empty-icon">${icon("cellphone-screenshot")}</div>
        <h2>${this.data.activities.length ? "Select an activity" : "Create your first activity"}</h2>
        <p>${this.data.activities.length ? "Open an activity to edit its layout and see its delivery status." :
          "Turn Home Assistant states, calendars and timers into a Live Activity, with buttons that run your scripts."}</p>
        ${this.data.activities.length ? "" : `<button type="button" class="primary" data-new>${icon("plus")} New activity</button>`}
      </div>`;
      return;
    }
    this.testNote = null;
    this.previewMode = "live";
    this.draft = structuredClone(item?.definition ?? draft);
    this.readonly = item?.source === "yaml";
    this.original = item?.definition ?? null;
    this.isNew = !item;
    this.dirty = Boolean(draft);
    this.manualId = Boolean(draft?.id);
    this.jsonErrors = new Set();
    this.forceOpen = new Set();
    this.previewVersion = (this.previewVersion || 0) + 1;
    const state = item ? (item.enabled ? item.status.state : "disabled") : "draft";
    workspace.innerHTML = `
      <div class="editor-heading">
        <div class="editor-title">
          <h2 tabindex="-1" id="editor-title">${esc(item ? item.name : "New activity")}</h2>
          <div class="badges">
            <span class="pill state-${esc(state)}"><span class="state-dot"></span>${esc(words(state))}</span>
            ${this.readonly ? `<span class="pill">${icon("file-code-outline")} configuration.yaml</span>` : ""}
          </div>
          ${this.readonly ? "<p>Defined in configuration.yaml. Edit it there, then reload.</p>" : ""}
        </div>
        <button type="button" class="icon-button" id="close" aria-label="Close editor">${icon("close")}</button>
      </div>
      <div class="editor-body">
        <form id="editor" novalidate>
          <fieldset ${this.readonly ? "disabled" : ""} id="fields"></fieldset>
          ${this.isNew || this.readonly ? "" : `<div class="danger-zone">
            <div><strong>Delete activity</strong><small>Ends its current run on every phone and removes it.</small></div>
            <button type="button" id="delete" class="danger">${icon("delete-outline")} Delete</button>
          </div>`}
          <div class="savebar">
            <span class="save-state" id="save-state" role="status"></span>
            <button type="button" class="icon-button jump" id="jump-preview" aria-label="Show preview" title="Show preview">${icon("cellphone")}</button>
            ${this.readonly ? "" : `<button type="button" class="secondary" id="discard" hidden>Discard</button>
            <button type="submit" class="primary">${icon("check")} ${this.isNew ? "Create" : "Save"}</button>`}
          </div>
        </form>
        <aside class="preview-column" aria-label="Preview">
          <div class="preview-head">
            <div><h3>Phone preview</h3><p id="preview-message" class="preview-message" role="status">Renders with current entity values. Sends nothing.</p></div>
            <button type="button" class="icon-button" id="preview" aria-label="Render preview again" title="Render again">${icon("refresh")}</button>
          </div>
          <div class="preview-modes" role="group" aria-label="Preview data source">
            <button type="button" data-preview-mode="live" aria-pressed="true">Live data</button>
            <button type="button" data-preview-mode="demo" aria-pressed="false">Demo data</button>
          </div>
          <p class="preview-message preview-help" id="preview-help"></p>
          <div id="phone"></div>
          <ul id="warnings" class="warnings"></ul>
          ${item ? `<div class="test-run">
            <button type="button" class="secondary" id="test-run">${icon("cellphone-arrow-down")} Show on my phone</button>
            <p id="test-run-note" class="test-run-note" role="status"></p>
          </div>` : ""}
          <details id="rendered-fields" hidden>
            <summary>Rendered view</summary>
            <pre id="payload"></pre>
          </details>
          ${item ? this.delivery(item) : ""}
        </aside>
      </div>`;
    this.renderFields();
    this.renderPreview();
    this.updateSaveState();
    this.preview();
  }

  // A collapsible section. Its summary line describes the current settings, so a closed card still says what it holds.
  card(key, symbol, title, body, open) {
    return `<details class="card" data-key="${key}" ${open ? "open" : ""}>
      <summary><span class="card-icon">${icon(symbol)}</span>
        <span class="card-title"><strong>${title}</strong><small data-summary="${key}">${this.summaryHtml(key)}</small></span>
        <span class="chevron">${icon("chevron-down")}</span></summary>
      <div class="card-body">${body}</div></details>`;
  }

  // The summary line, with a known entity drawn as a link that opens it.
  summaryHtml(key) {
    const match = key === "trigger" && triggerPattern.exec(typeof this.draft.active === "string" ? this.draft.active : "");
    const entity = match && JSON.parse(match[1]);
    if (!entity || !this.knownEntity(entity)) return esc(this.summary(key));
    return `While ${this.entityLink(entity, "entity-inline")} is ${esc(JSON.parse(match[2]))}`;
  }

  summary(key) {
    const def = this.draft;
    switch (key) {
      case "trigger": {
        const match = triggerPattern.exec(typeof def.active === "string" ? def.active : "");
        if (match) return `While ${JSON.parse(match[1])} is ${JSON.parse(match[2])}`;
        return def.active ? "Custom template" : "Not set yet";
      }
      case "recipients": {
        if (def.devices === "all" || def.devices == null) return "All compatible phones";
        const ids = def.devices || [];
        if (ids.length === 1) return this.data.devices.find((device) => device.id === ids[0])?.name || "1 phone";
        return ids.length ? plural(ids.length, "phone") : "No phone selected";
      }
      case "layout": {
        const count = Array.isArray(def.blocks) ? plural(def.blocks.length, "block") : "Template";
        const accent = typeof def.accent === "string" && !isTemplate(def.accent) ? words(def.accent) : "";
        return [count, accent && accent + " accent"].filter(Boolean).join(" · ");
      }
      case "actions": return plural(Object.keys(def.actions || {}).length, "action");
      case "compact": {
        const set = Object.keys(glanceSlots).filter((slot) => def.compact?.[slot]);
        return set.length ? set.map((slot) => glanceSlots[slot][0]).join(", ") + " set" : "Automatic";
      }
      case "calendars": {
        const count = def.calendars?.length || 0;
        return count ? `${plural(count, "calendar")} · ${def.calendar_days ?? 7} days ahead` : "None";
      }
      case "timing":
        return `Every ${def.min_update_seconds ?? 30} s · up to ${def.max_hours ?? 8} h · ${
          (def.dismissal ?? "immediate") === "immediate" ? "removed when it ends" : "kept when it ends"}`;
      case "json": return "The whole definition";
      default: return "";
    }
  }

  renderFields() {
    const def = this.draft;
    const open = new Set(Array.from(this.shadowRoot.querySelectorAll("details[data-key][open]"), (node) => node.dataset.key));
    const fresh = !this.find("fields").childElementCount;
    this.isOpen = (key, fallback = false) => this.forceOpen.has(key) || (fresh ? fallback : open.has(key));
    const blocks = Array.isArray(def.blocks) ? def.blocks : null;
    const max = this.data.layout.max_blocks;
    const full = blocks && blocks.length >= max;
    const setup = this.isNew;
    this.find("fields").innerHTML = `
      <div class="identity">
        <div class="identity-main">
          <label>Name<input class="name-input" data-path="name" value="${esc(def.name)}" required maxlength="64" placeholder="Washing machine"></label>
          ${this.isNew ? `<label class="id-field">Activity ID<input class="mono" data-path="id" value="${esc(def.id)}" required pattern="[a-z][a-z0-9_]{0,31}" maxlength="32" spellcheck="false" placeholder="washing_machine">
            <small>Filled in from the name. Scripts and automations use it.</small></label>`
            : `<p class="id-line">${icon("identifier")}<code>${esc(def.id)}</code></p>`}
        </div>
        <label class="switch"><input type="checkbox" role="switch" data-path="enabled" ${def.enabled ? "checked" : ""}>
          <span class="track" aria-hidden="true"><span class="thumb"></span></span><span>Enabled</span></label>
      </div>
      ${this.card("trigger", "flash-outline", "When it runs", this.triggerFields(def.active), this.isOpen("trigger", setup))}
      ${this.card("recipients", "cellphone-message", "Who gets it", this.recipientFields(def), this.isOpen("recipients", setup))}
      ${this.card("layout", "cellphone-text", "Lock Screen", `
        ${swatchPicker("accent", def.accent, "Accent colour")}
        ${field("url", "Open when tapped", def.url, 'placeholder="/lovelace/laundry" spellcheck="false" class="mono"')}
        <p class="hint">${icon("lightbulb-on-outline")}<span>In any field, type text, pick an <code>@entity</code> to show its state, or write a template.
          Templates can read <code>run</code> (values your buttons set) and <code>events</code> (upcoming calendar events).</span></p>
        <div id="blocks" class="blocks">${blocks ? blocks.map((block, index) => this.blockCard(block, `blocks.${index}`, index, blocks.length)).join("")
          : area("blocks", "Blocks template (renders a JSON list of blocks)", def.blocks, 'rows="5" spellcheck="false"')}</div>
        ${blocks ? `<details class="add-block" data-key="add-block" ${full ? "" : this.isOpen("add-block", !blocks.length) ? "open" : ""}>
          <summary>${icon("plus")}<span>${full ? "Block limit reached" : "Add a block"}</span><small>${blocks.length} of ${max}</small></summary>
          <div class="palette">${Object.entries(blockNames).map(([key, name]) => `
            <button type="button" class="palette-item" data-action="add-block" data-type="${key}" ${full ? "disabled" : ""}>
              <span class="block-icon">${icon(blockIcons[key])}</span><span><strong>${name}</strong><small>${blockHelp[key]}</small></span>
            </button>`).join("")}</div>
        </details>` : ""}`, this.isOpen("layout", true))}
      ${this.actionFields(def)}
      ${this.card("compact", "dock-top", "Dynamic Island", `
        <p class="hint">${icon("information-outline")}<span>What shows around the camera. Automatic uses the first header symbol, progress or timer.</span></p>
        <div class="glances">${Object.keys(glanceSlots).map((slot) => this.glanceFields(slot, def.compact?.[slot])).join("")}</div>`,
        this.isOpen("compact"))}
      ${this.card("calendars", "calendar-month-outline", "Calendars", `
        <p class="hint">${icon("information-outline")}<span>Events from these calendars are available to templates as <code>events</code>, each with <code>label</code>,
          <code>date</code>, <code>days</code> (0 today, 1 tomorrow) and a ready-made <code>tile</code> and <code>row</code>.</span></p>
        <div class="items">${(def.calendars || []).map((calendar, index) => `
          <div class="item">
            <div class="item-head"><strong>${esc(calendar.entity_id || "Calendar " + (index + 1))}</strong>
              <button type="button" class="icon-button small" data-action="remove" data-path="calendars.${index}" aria-label="Remove calendar">${icon("close")}</button></div>
            <div class="grid">
              <label>Calendar<input class="mono" data-path="calendars.${index}.entity_id" value="${esc(calendar.entity_id)}" list="domain-calendar" spellcheck="false" placeholder="calendar.bins"></label>
              <label>Label<input data-path="calendars.${index}.label" value="${esc(calendar.label)}" maxlength="40" placeholder="Event title"></label>
              <label>Detail<input data-path="calendars.${index}.detail" value="${esc(calendar.detail)}" maxlength="40"></label>
              <label>SF Symbol<input class="mono" data-path="calendars.${index}.symbol" value="${esc(calendar.symbol)}" placeholder="calendar" spellcheck="false"></label>
              <label>Image path<input class="mono" data-path="calendars.${index}.image" value="${esc(calendar.image)}" maxlength="512" placeholder="/local/waste/bio.png" spellcheck="false"></label>
              ${colorField(`calendars.${index}.color`, calendar.color)}
            </div>
          </div>`).join("")}</div>
        <datalist id="domain-calendar" data-domain="calendar"></datalist>
        <div class="add-row">
          <button type="button" class="secondary" data-action="add-calendar">${icon("plus")} Add calendar</button>
          <label class="inline-field">Days ahead<input type="number" inputmode="numeric" data-path="calendar_days" data-number min="1" max="31" value="${esc(def.calendar_days ?? 7)}"></label>
        </div>`, this.isOpen("calendars"))}
      ${this.card("timing", "timer-sand", "Timing and dismissal", `
        <div class="grid">
          <label>Seconds between updates<input type="number" inputmode="numeric" data-path="min_update_seconds" data-number min="10" max="3600" value="${esc(def.min_update_seconds ?? 30)}"></label>
          <label>Maximum duration (hours)<input type="number" inputmode="decimal" data-path="max_hours" data-number min="0.25" max="8" step="any" value="${esc(def.max_hours ?? 8)}"></label>
        </div>
        ${choice("dismissal", "After the activity ends", [["immediate", "Remove immediately"], ["default", "Keep final state on Lock Screen"]], def.dismissal ?? "immediate")}`,
        this.isOpen("timing"))}
      <details class="card" data-key="json" id="json-section" ${this.isOpen("json") ? "open" : ""}>
        <summary><span class="card-icon">${icon("code-json")}</span>
          <span class="card-title"><strong>Advanced: edit as JSON</strong><small>The whole definition, for anything the form cannot show</small></span>
          <span class="chevron">${icon("chevron-down")}</span></summary>
        <div class="card-body">
          <textarea id="json" rows="14" spellcheck="false" aria-label="Activity definition as JSON">${esc(JSON.stringify(clean(def), null, 2))}</textarea>
          <div class="add-row"><button type="button" class="secondary" data-action="apply-json">${icon("check")} Apply JSON</button></div>
        </div>
      </details>`;
    this.forceOpen.clear();
    this.shadowRoot.querySelectorAll("datalist[data-domain]").forEach((list) => this.fillDomain(list));
    this.linkEntities();
  }

  // One line that says what a block shows, for its closed card.
  blockSummary(block) {
    const text = (value) => (value == null ? "" : String(boundValue(value)));
    switch (block.type) {
      case "header": return text(block.title) || text(block.subtitle) || text(block.symbol);
      case "text": return text(block.text);
      case "progress": return text(block.label) || text(block.value);
      case "timer": return text(block.label) || text(block.end) || text(block.start);
      case "columns": return Array.isArray(block.items) ? plural(block.items.length, "column") : "Template";
      case "rows": case "tiles": case "buttons":
        if (!Array.isArray(block.items)) return "From a template";
        return block.items.map((item) => text(item.label || item.title || item.id)).filter(Boolean).join(" · ")
          || plural(block.items.length, block.type === "rows" ? "row" : block.type.slice(0, -1));
      default: return "";
    }
  }

  blockCard(block, path, index, count, nested = false) {
    if (typeof block !== "object" || block === null) {
      return `<div class="block template">${area(path, "Block template", block)}</div>`;
    }
    const type = block.type;
    let body = "";
    if (type === "header") {
      body = `<div class="grid">${field(`${path}.title`, "Title", block.title)}${field(`${path}.subtitle`, "Subtitle", block.subtitle)}
        ${symbolField(`${path}.symbol`, block.symbol)}${field(`${path}.status`, "Status", block.status, 'placeholder="Running"')}
        ${colorField(`${path}.color`, block.color)}</div>`;
    } else if (type === "text") {
      body = `${area(`${path}.text`, "Text", block.text)}<div class="grid three">
        ${choice(`${path}.style`, "Style", [["", "Body"], ...this.data.layout.text_styles.filter((style) => style !== "body")], block.style)}
        ${choice(`${path}.align`, "Alignment", [["", "Leading"], "center", "trailing"], block.align)}
        ${colorField(`${path}.color`, block.color)}</div>`;
    } else if (type === "progress") {
      body = `<div class="grid">${field(`${path}.value`, "Progress (%)", block.value, 'placeholder="@sensor.washer_progress"')}
        ${field(`${path}.text`, "Value text", block.text, 'placeholder="42%"')}${field(`${path}.label`, "Label", block.label)}
        ${choice(`${path}.style`, "Style", [["", "Bar"], ["ring", "Ring"]], block.style)}${colorField(`${path}.color`, block.color)}</div>`;
    } else if (type === "timer") {
      body = `<div class="grid">${field(`${path}.end`, "End time", block.end, 'placeholder="@sensor.washer_end_time"')}
        ${field(`${path}.start`, "Start time", block.start)}${field(`${path}.label`, "Label", block.label, 'placeholder="Done in"')}
        ${choice(`${path}.up`, "Direction", [["", "Count down to end"], ["true", "Count up from start"]], block.up === true ? "true" : block.up)}
        ${colorField(`${path}.color`, block.color)}</div>`;
    } else if (type in itemFields || type === "columns") {
      body = this.itemsEditor(block, path);
    }
    const visible = type === "divider" ? "" : `<details class="visible" data-key="visible:${path}" ${block.visible || this.isOpen(`visible:${path}`) ? "open" : ""}>
      <summary>${icon("eye-outline")} Show only when…</summary>
      ${field(`${path}.visible`, "Condition", block.visible, `placeholder="{{ is_state('sensor.washer', 'running') }}" class="mono"`)}</details>`;
    if (nested) {
      return `<div class="block nested">
        <div class="block-head"><select data-action="retype" data-path="${path}" aria-label="Column ${index + 1} block type">${
          this.data.layout.column_types.map((key) => option(key, blockNames[key], type)).join("")}</select>
          <span class="grow"></span>
          <button type="button" class="icon-button small" data-action="remove" data-path="${path}" aria-label="Remove column">${icon("close")}</button></div>
        ${body}${visible}</div>`;
    }
    const name = blockNames[type] || type;
    return `<details class="block" data-key="block:${path}" ${this.isOpen(`block:${path}`) ? "open" : ""}>
      <summary>
        <span class="block-icon">${icon(blockIcons[type] || "shape-outline")}</span>
        <span class="block-title"><strong>${esc(name)}${block.visible ? `<span class="tag" title="Shown only when its condition is true">${icon("eye-outline")}</span>` : ""}</strong>
          <small>${esc(this.blockSummary(block)) || "&nbsp;"}</small></span>
        <span class="block-controls">
          <button type="button" class="icon-button small" data-action="move" data-path="${path}" data-dir="-1" ${index === 0 ? "disabled" : ""} aria-label="Move ${esc(name)} up">${icon("chevron-up")}</button>
          <button type="button" class="icon-button small" data-action="move" data-path="${path}" data-dir="1" ${index === count - 1 ? "disabled" : ""} aria-label="Move ${esc(name)} down">${icon("chevron-down")}</button>
          <button type="button" class="icon-button small" data-action="remove" data-path="${path}" aria-label="Remove ${esc(name)}">${icon("delete-outline")}</button>
        </span>
      </summary>
      <div class="block-body">${blockHelp[type] ? `<p class="block-help">${esc(blockHelp[type])}</p>` : ""}${body}${visible}</div>
    </details>`;
  }

  itemsEditor(block, path) {
    const type = block.type;
    const max = this.data.layout.max_items[type];
    const noun = type === "columns" ? "column" : type === "buttons" ? "button" : type === "tiles" ? "tile" : "row";
    if (!Array.isArray(block.items)) {
      return `${area(`${path}.items`, "Items template (renders a list)", block.items, `rows="3" spellcheck="false" placeholder="{{ events | selectattr('days', 'eq', 1) | map(attribute='tile') | list }}"`)}
        <div class="add-row"><button type="button" class="secondary" data-action="items-mode" data-path="${path}">Write items one by one</button></div>`;
    }
    let items;
    if (type === "columns") {
      items = block.items.map((item, index) => this.blockCard(item, `${path}.items.${index}`, index, block.items.length, true)).join("");
    } else {
      items = block.items.map((item, index) => `<div class="item">
        <div class="item-head"><strong>${esc(boundValue(item.label || item.title || item.id) || words(noun) + " " + (index + 1))}</strong>
          <button type="button" class="icon-button small" data-action="remove" data-path="${path}.items.${index}" aria-label="Remove ${noun} ${index + 1}">${icon("close")}</button></div>
        <div class="grid">
        ${itemFields[type].map(([name, label]) => name === "color" ? colorField(`${path}.items.${index}.color`, item.color)
          : name === "id" ? `<label>${label}<input class="mono" data-path="${path}.items.${index}.id" value="${esc(item.id)}" pattern="[a-z][a-z0-9_]{0,31}" spellcheck="false" placeholder="stop"></label>`
            : name === "symbol" ? symbolField(`${path}.items.${index}.symbol`, item.symbol)
              : field(`${path}.items.${index}.${name}`, label, item[name])).join("")}
        ${type === "buttons" ? choice(`${path}.items.${index}.style`, "Style", [["", "Normal"], "prominent", "destructive"], item.style) : ""}
        ${field(`${path}.items.${index}.visible`, "Show when", item.visible, 'placeholder="Always" class="mono"')}
        </div>
      </div>`).join("");
    }
    return `<div class="items ${type === "columns" ? "columns" : ""}">${items}</div>
      <div class="add-row">
        <button type="button" class="secondary" data-action="add-item" data-path="${path}" ${block.items.length >= max ? "disabled" : ""}>${icon("plus")} Add ${noun}</button>
        ${type === "columns" ? "" : `<button type="button" class="link" data-action="items-mode" data-path="${path}">Use a template instead</button>`}
      </div>`;
  }

  buttonIds(blocks = this.draft.blocks) {
    const ids = [];
    if (!Array.isArray(blocks)) return ids;
    for (const block of blocks) {
      if (block?.type === "buttons" && Array.isArray(block.items)) {
        for (const item of block.items) if (item?.id && !ids.includes(item.id)) ids.push(item.id);
      }
    }
    return ids;
  }

  actionFields(def) {
    const ids = [...new Set([...this.buttonIds(), ...Object.keys(def.actions || {})])];
    if (!ids.length) return "";
    return this.card("actions", "gesture-tap-button", "Button actions", `
      <p class="hint">${icon("information-outline")}<span>What each button does when tapped on the iPhone. Run a Home Assistant action,
        set values that templates read as <code>run.&lt;name&gt;</code>, end the activity, or any of these.</span></p>
      <div class="items">${ids.map((id) => {
        const action = def.actions?.[id] || {};
        const unused = !this.buttonIds().includes(id);
        return `<div class="item">
          <div class="item-head"><code>${esc(id)}</code>${unused ? `<small class="error">${icon("alert-circle-outline")} No button uses this</small>` : ""}
            <button type="button" class="icon-button small" data-action="remove" data-path="actions.${esc(id)}" aria-label="Remove action ${esc(id)}">${icon("delete-outline")}</button></div>
          <div class="grid">
            <label>Action<input class="mono" data-path="actions.${esc(id)}.action" value="${esc(action.action)}" placeholder="script.turn_on" spellcheck="false"></label>
            <label>Data (JSON)<textarea data-json="actions.${esc(id)}.data" rows="2" spellcheck="false" placeholder='{"entity_id": "script.pause_print"}'>${esc(action.data ? JSON.stringify(action.data) : "")}</textarea></label>
            <label>Set values (JSON)<textarea data-json="actions.${esc(id)}.set" rows="2" spellcheck="false" placeholder='{"done": true}'>${esc(action.set ? JSON.stringify(action.set) : "")}</textarea></label>
            <label class="switch"><input type="checkbox" role="switch" data-path="actions.${esc(id)}.end" ${action.end ? "checked" : ""}>
              <span class="track" aria-hidden="true"><span class="thumb"></span></span><span>End the activity</span></label>
          </div></div>`;
      }).join("")}</div>`, this.isOpen("actions"));
  }

  glanceFields(slot, glance = {}) {
    const kind = ["symbol", "text", "progress", "timer"].find((name) => glance?.[name] != null) || "";
    const path = `compact.${slot}`;
    let value = "";
    if (kind === "timer") value = field(`${path}.timer.end`, "Timer end", glance.timer?.end);
    else if (kind) value = field(`${path}.${kind}`, glanceKinds.find(([key]) => key === kind)[1], glance[kind], kind === "symbol" ? 'class="mono"' : "");
    const [name, help] = glanceSlots[slot];
    return `<div class="glance">
      <div class="glance-slot"><span class="slot-mark slot-${slot}" aria-hidden="true"></span><span><strong>${name}</strong><small>${help}</small></span></div>
      <div class="grid three">
        <label>Shows<select data-action="glance" data-path="${path}">${glanceKinds.map(([key, text]) => option(key, text, kind)).join("")}</select></label>
        ${value}${kind ? colorField(`${path}.color`, glance.color) : ""}
      </div>
    </div>`;
  }

  triggerFields(active) {
    const text = typeof active === "string" ? active : active === true ? "{{ true }}" : "";
    const simple = triggerPattern.exec(text);
    const automatic = Boolean(simple) || text === "";
    return `
      ${segmented("trigger-mode", [["entity", "Entity state", "toggle-switch-outline"], ["template", "Template", "code-braces"]],
        automatic ? "entity" : "template", "Start condition")}
      <div class="grid sentence" data-mode="entity" ${automatic ? "" : "hidden"}>
        <label>Runs while<input class="mono" id="trigger-entity" value="${esc(simple ? JSON.parse(simple[1]) : "")}" list="entities" placeholder="sensor.washer_state" spellcheck="false"></label>
        <label>is<input id="trigger-state" value="${esc(simple ? JSON.parse(simple[2]) : "")}" placeholder="running"></label>
      </div>
      <label data-mode="template" ${automatic ? "hidden" : ""}>Runs while this is true
        <textarea data-path="active" rows="3" spellcheck="false" placeholder="{{ is_state('sensor.washer_state', 'running') }}">${esc(automatic ? "" : text)}</textarea>
      </label>
      <p class="hint">${icon("information-outline")}<span>The activity starts when the condition turns true and ends when it turns false.</span></p>`;
  }

  recipientFields(def) {
    const ids = Array.isArray(def.devices) ? def.devices : [];
    const all = def.devices === "all" || def.devices == null;
    const missing = ids.filter((id) => !this.data.devices.some((device) => device.id === id));
    return `
      ${segmented("recipient-mode", [["all", "All phones", "cellphone-check"], ["selected", "Choose phones", "account-multiple-check-outline"]],
        all ? "all" : "selected", "Send to")}
      <div id="recipients" class="chips" ${all ? "hidden" : ""}>
        ${this.data.devices.map((device) => `
          <label class="chip"><input type="checkbox" name="recipient" value="${esc(device.id)}" ${ids.includes(device.id) ? "checked" : ""}>
            <span class="chip-check" aria-hidden="true">${icon("check")}</span>
            <span><strong>${esc(device.name)}</strong><small>${esc(this.phoneStatus(device))}</small></span></label>`).join("")}
        ${missing.map((id) => `<label class="chip"><input type="checkbox" name="recipient" value="${esc(id)}" checked>
          <span class="chip-check" aria-hidden="true">${icon("check")}</span>
          <span><strong>Unregistered phone</strong><small>Untick to stop targeting it</small></span></label>`).join("")}
        ${this.data.devices.length ? "" : '<p class="muted">Connect the iPhone app to register a phone.</p>'}
      </div>`;
  }

  phoneStatus(device) {
    if (!device.supports_custom) return "App update needed";
    if (!device.activities_enabled) return "Live Activities off";
    if (!device.token_ready) return "Waiting for push token";
    if (this.data.provider_environment && device.environment !== this.data.provider_environment) {
      return "Different push environment";
    }
    return words(device.environment);
  }

  notificationStatus(device) {
    const labels = {
      ready: "Ready",
      app_update_needed: "App update needed",
      notifications_off: "Off on this phone",
      awaiting_notification_token: "Waiting for token",
      provider_not_configured: "Provider not configured",
      environment_mismatch: "Different push environment",
    };
    return labels[device.notifications] || words(device.notifications);
  }

  delivery(item) {
    const states = item.status.devices || {};
    return `<section class="delivery" id="delivery">
      <h3>Delivery status</h3><p class="status-text">${esc(item.enabled ? words(item.status.state) : "Disabled")}</p>
      ${Object.entries(states).map(([id, state]) => `<div><span>${esc(this.data.devices.find((device) =>
        device.id === id)?.name || "Unregistered phone")}</span><small>${esc(words(state))}</small></div>`).join("")}
    </section>`;
  }

  // Preview ------------------------------------------------------------------

  tint(color, fallback) {
    if (typeof color === "string" && /^#[0-9a-f]{6}$/i.test(color)) return color;
    return swatches[color] || fallback;
  }

  timerText(timer) {
    const now = Date.now();
    const end = new Date(timer.end).getTime();
    const seconds = Math.max(0, Math.floor((timer.up ? now - new Date(timer.start || timer.end).getTime() : end - now) / 1000));
    const hours = Math.floor(seconds / 3600);
    const rest = `${String(Math.floor(seconds / 60) % 60).padStart(hours ? 2 : 1, "0")}:${String(seconds % 60).padStart(2, "0")}`;
    return hours ? `${hours}:${rest}` : rest;
  }

  symbol(name, color) {
    return name ? `<span class="sf" style="color:${color}" title="${esc(name)}">${sfIcon(name)}</span>` : "";
  }

  previewBlock(block, accent) {
    const color = this.tint(block.color, accent);
    switch (block.type) {
      case "header":
        return `<div class="pv-header">${block.symbol ? `<span class="pv-badge" style="background:${color}33;color:${color}" title="${esc(block.symbol)}">${sfIcon(block.symbol)}</span>` : ""}
          <div class="pv-grow">${block.title ? `<strong class="pv-title">${esc(block.title)}</strong>` : ""}
          ${block.subtitle ? `<div class="pv-muted">${esc(block.subtitle)}</div>` : ""}</div>
          ${block.status ? `<strong class="pv-status" style="color:${color}">${esc(block.status)}</strong>` : ""}</div>`;
      case "text":
        return `<div class="pv-text pv-${esc(block.style || "body")}" style="text-align:${{ center: "center", trailing: "right" }[block.align] || "left"};${block.color ? `color:${color}` : ""}">${esc(block.text)}</div>`;
      case "progress": {
        const percent = Math.round(block.value * 100);
        const caption = (block.label || block.text) ? `<div class="pv-row"><span>${esc(block.label || "")}</span><strong>${esc(block.text || "")}</strong></div>` : "";
        if (block.style === "ring") {
          return `<div class="pv-ringwrap"><span class="pv-ring" style="background:conic-gradient(${color} ${percent}%, #ffffff22 0)"><span>${percent}%</span></span>${caption}</div>`;
        }
        return `${caption}<div class="pv-bar"><span style="width:${percent}%;background:${color}"></span></div>`;
      }
      case "timer":
        return `<div class="pv-row">${block.label ? `<span>${esc(block.label)}</span>` : "<span></span>"}<strong class="pv-timer" style="color:${color}">${esc(this.timerText(block))}</strong></div>`;
      case "rows":
        return block.items.map((row) => `<div class="pv-row"><span>${row.symbol ? sfIcon(row.symbol) : ""}${esc(row.label)}</span><strong ${row.color ? `style="color:${this.tint(row.color)}"` : ""}>${esc(row.value)}</strong></div>`).join("");
      case "tiles":
        return `<div class="pv-tiles">${block.items.map((tile) => {
          const tone = this.tint(tile.color, accent);
          let image = "";
          if (typeof tile.image === "string") {
            try {
              const url = new URL(tile.image, window.location.origin);
              if (url.origin === window.location.origin && url.pathname.startsWith("/local/")
                  && !url.search && !url.hash && !url.username && !url.password) image = url.href;
            } catch { /* The phone also keeps its symbol fallback for invalid image paths. */ }
          }
          return `<div class="pv-tile" style="border-color:${tone}66;background:${tone}22">${image ? `<img class="pv-image" src="${esc(image)}" alt="" loading="lazy">` : ""}<span class="pv-dot" style="color:${tone}">${sfIcon(tile.symbol)}</span>
            <strong>${esc(tile.title)}</strong>${tile.subtitle ? `<small>${esc(tile.subtitle)}</small>` : ""}</div>`;
        }).join("")}</div>`;
      case "buttons":
        return `<div class="pv-buttons">${block.items.map((button) => {
          const tone = button.style === "destructive" ? swatches.red : this.tint(button.color, accent);
          const solid = button.style === "prominent";
          return `<span class="pv-button" style="${solid ? `background:${tone};color:#0b1120` : `background:${tone}2e;color:${tone}`}">${button.symbol ? sfIcon(button.symbol) : ""}${esc(button.label)}</span>`;
        }).join("")}</div>`;
      case "columns":
        return `<div class="pv-columns">${block.items.map((item) => `<div>${this.previewBlock(item, accent)}</div>`).join("")}</div>`;
      case "divider":
        return '<hr class="pv-divider">';
      default:
        return "";
    }
  }

  glance(glance, accent) {
    if (!glance) return "";
    const color = this.tint(glance.color, accent);
    if (glance.text) return `<strong style="color:${color}">${esc(glance.text)}</strong>`;
    if (glance.progress != null) return `<span class="pv-ring small" style="background:conic-gradient(${color} ${Math.round(glance.progress * 100)}%, #ffffff22 0)"></span>`;
    if (glance.timer) return `<strong style="color:${color}">${esc(this.timerText(glance.timer))}</strong>`;
    if (glance.symbol) return this.symbol(glance.symbol, color);
    return "";
  }

  renderPreview(result) {
    const content = result?.content;
    const accent = this.tint(content?.accent, swatches.blue);
    const blocks = content?.blocks || [];
    const compact = content?.compact || {};
    const header = blocks.find((block) => block.type === "header");
    const leading = compact.leading || (header?.symbol ? { symbol: header.symbol } : null);
    const firstProgress = blocks.find((block) => block.type === "progress");
    const firstTimer = blocks.find((block) => block.type === "timer");
    const trailing = compact.trailing || (firstTimer ? { timer: firstTimer } : firstProgress ? { progress: firstProgress.value } : null);
    this.find("phone").innerHTML = `
      <div class="phone" style="--preview-accent: ${accent}">
        <div class="island">${this.glance(leading, accent)}<span class="island-gap"></span>${this.glance(trailing, accent)}</div>
        <div class="lock-clock" aria-hidden="true">
          <span>${esc(new Date().toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }))}</span>
          <strong>${esc(new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }).replace(/\s?[AP]M$/i, ""))}</strong>
        </div>
        <div class="phone-screen">
          <div class="live-card">${blocks.length ? blocks.map((block) => this.previewBlock(block, accent)).join("")
            : '<p class="pv-muted">Render the preview to see your activity.</p>'}</div>
          ${content?.url ? `<div class="pv-muted pv-url">${icon("gesture-tap")} Opens ${esc(content.url)}</div>` : ""}
        </div>
      </div>`;
    this.find("rendered-fields").hidden = !content;
    this.find("payload").textContent = content ? JSON.stringify(content, null, 2) : "";
  }

  async preview() {
    clearTimeout(this.previewTimer);
    const version = ++this.previewVersion;
    const message = this.find("preview-message");
    const warnings = this.find("warnings");
    message.classList.remove("error");
    warnings.replaceChildren();
    if (this.jsonErrors.size) {
      message.textContent = "Fix the JSON fields first.";
      message.classList.add("error");
      return;
    }
    try {
      const draft = clean(this.draft);
      if (!draft.id) draft.id = "preview";
      if (!draft.name) draft.name = "Preview";
      if (draft.active === undefined) draft.active = false;
      const demo = this.previewMode === "demo";
      this.find("preview-help").textContent = demo
        ? "Illustrative sample values in your layout, including conditional sections. Sends nothing."
        : "Current entity and calendar values. Sends nothing.";
      message.textContent = "Updating preview…";
      const result = demo ? demoPreview(draft) : await this.request("preview", { definition: draft });
      if (version !== this.previewVersion) return;
      this.renderPreview(result);
      if (demo) {
        message.textContent = "Demo data · Sample active activity";
        return;
      }
      const state = result.active == null ? "Condition unavailable" : result.active ? "Condition matches" : "Condition is false";
      const events = this.draft.calendars?.length ? `${result.variables.events.length} calendar events` : "";
      message.textContent = [state, events, this.draft.enabled ? "" : "Activity disabled"].filter(Boolean).join(" · ");
      warnings.replaceChildren(...result.warnings.map((text) => {
        const item = document.createElement("li");
        item.textContent = text;
        return item;
      }));
    } catch (error) {
      if (version !== this.previewVersion) return;
      message.textContent = error.message || "Could not render preview.";
      message.classList.add("error");
    }
  }

  // Saving -------------------------------------------------------------------

  validate() {
    const def = this.draft;
    if (this.jsonErrors.size) throw new Error("Fix the JSON fields marked in red.");
    if (!def.name) throw new Error("Enter a name.");
    if (!/^[a-z][a-z0-9_]{0,31}$/.test(def.id || "")) throw new Error("The activity ID must be lowercase letters, digits and underscores.");
    if (def.active === undefined || def.active === "") throw new Error("Choose a start condition.");
    if (def.devices !== "all" && !(def.devices || []).length) throw new Error("Select at least one phone.");
    return clean(def);
  }

  async save(remove = false) {
    if (this.mutating || this.find("refresh").disabled || !this.form || this.readonly) return;
    if (remove && (!this.original || !window.confirm("Delete this activity? Its current run will end."))) return;
    try {
      const definition = remove ? null : this.validate();
      const id = this.original?.id || definition.id;
      const buttons = Array.from(this.form.querySelectorAll('button[type="submit"], #delete'));
      this.mutating = true;
      buttons.forEach((button) => { button.disabled = true; });
      try {
        this.data = await this.request("edit", { activity_id: id, expected: this.original, definition });
        this.selected = remove ? null : id;
        this.renderOverview();
        this.renderEditor(this.data.activities.find((item) => item.id === this.selected));
        this.notice(remove ? "Activity deleted." : "Activity saved.");
        this.find("notice").scrollIntoView({ block: "nearest" });
      } finally {
        this.mutating = false;
        buttons.forEach((button) => { button.disabled = false; });
      }
    } catch (error) {
      this.notice(error.message || "Could not save the activity.", true);
      this.find("notice").scrollIntoView({ block: "nearest" });
    }
  }

  async renamePhone(id, reset = false) {
    if (this.mutating) return;
    const input = this.shadowRoot.querySelector(`[data-rename="${CSS.escape(id)}"]`);
    const name = reset ? null : (input?.value ?? "").trim() || null;
    this.mutating = true;
    try {
      this.data = await this.request("rename_device", { device_id: id, name });
      this.renderOverview();
      this.renderPhones();
      if (this.form) this.renderEditor(this.data.activities.find((item) => item.id === this.selected));
      this.notice(name ? "Phone renamed." : "Phone name reset.");
    } catch (error) {
      this.notice(error.message || "Could not rename the phone.", true);
    } finally {
      this.mutating = false;
    }
  }

  async testNotification(id) {
    if (this.mutating) return;
    this.mutating = true;
    try {
      const answer = await this.request("test_notification", { device_id: id });
      this.data = answer;
      this.renderOverview();
      this.renderPhones();
      const status = answer.result?.status;
      const accepted = status === "accepted_by_provider";
      this.notice(!accepted ? deliveryLabels[status] || words(status || "delivery failed")
        : this.data.provider?.state === "test"
          ? "The push provider is in test mode, so it recorded the notification and nothing reaches the phone. Add the Apple push key to deliver."
          : "Sent to Apple. It should appear on the phone within a few seconds.", !accepted);
    } catch (error) {
      this.notice(error.message || "Could not send the test notification.", true);
    } finally {
      this.mutating = false;
    }
  }

  async testLiveActivity(id) {
    if (this.mutating) return;
    this.mutating = true;
    try {
      const answer = await this.request("test_live_activity", { device_id: id });
      this.data = answer;
      this.renderOverview();
      this.renderPhones();
      const status = answer.result?.status;
      const accepted = ["accepted_by_provider", "start_unconfirmed", "awaiting_update_token"].includes(status);
      this.notice(!accepted ? deliveryLabels[status] || words(status || "delivery failed")
        : this.data.provider?.state === "test"
          ? "The push provider is in test mode, so it recorded the Live Activity and nothing reaches the phone. Add the Apple push key to deliver."
          : "Sent to Apple. The Live Activity should appear on the Lock Screen and end on its own in two minutes.", !accepted);
    } catch (error) {
      this.notice(error.message || "Could not send the test Live Activity.", true);
    } finally {
      this.mutating = false;
    }
  }

  async testRun() {
    const note = this.find("test-run-note");
    const button = this.find("test-run");
    if (this.mutating || !button || this.dirty) return;
    this.mutating = true;
    button.disabled = true;
    this.testNote = null;
    note.classList.remove("error");
    note.textContent = "Starting…";
    try {
      const answer = await this.request("test_activity", { activity_id: this.selected });
      this.data = answer;
      this.renderOverview();
      this.renderPhones();
      const phones = answer.result.devices;
      const name = (id) => this.data.devices.find((device) => device.id === id)?.name || "A phone";
      const blocked = phones.filter((phone) => deliveryLabels[phone.status]);
      const sent = phones.length - blocked.length;
      const lines = [];
      if (sent && this.data.provider?.state === "test") {
        lines.push("Recorded in test mode, so nothing reaches a phone. Add the Apple push key to deliver.");
      } else if (sent) {
        lines.push(`Showing on ${plural(sent, "phone")} for 2 minutes. Its buttons don’t run during a test.`);
      }
      blocked.forEach((phone) => lines.push(`${name(phone.device_id)}: ${deliveryLabels[phone.status]}.`));
      this.testNote = { text: lines.join(" "), error: !sent };
    } catch (error) {
      this.testNote = { text: error.message || "Could not start the test.", error: true };
    } finally {
      this.mutating = false;
      this.updateSaveState();
    }
  }

  // Events -------------------------------------------------------------------

  structural(change) {
    change();
    this.renderFields();
    this.markDirty();
  }

  onAction(button) {
    const { action, path } = button.dataset;
    const def = this.draft;
    if (action === "add-block") {
      const type = button.dataset.type;
      const block = { type };
      if (type === "header") Object.assign(block, { symbol: "house.fill", title: def.name || "" });
      if (type === "text") block.text = "";
      if (type === "progress") block.value = "";
      if (type === "timer") block.end = "";
      if (type in itemFields) block.items = [type === "buttons" ? { id: "", label: "" } : {}];
      if (type === "columns") block.items = [{ type: "text", text: "" }, { type: "text", text: "" }];
      this.forceOpen.add(`block:blocks.${def.blocks.length}`);
      const adder = this.find("fields").querySelector(".add-block");
      if (adder) adder.open = false;
      this.structural(() => def.blocks.push(block));
      const added = this.find("fields").querySelector(`[data-key="block:blocks.${def.blocks.length - 1}"]`);
      added?.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      added?.querySelector(".block-body input, .block-body textarea")?.focus({ preventScroll: true });
    } else if (action === "swatch") {
      const value = button.getAttribute("aria-pressed") === "true" ? undefined : button.dataset.value;
      setPath(def, path, value);
      const group = button.closest(".swatch-field");
      group.querySelectorAll(".swatch").forEach((node) => node.setAttribute("aria-pressed", String(node === button && Boolean(value))));
      group.querySelector(".swatch-custom").value = "";
      this.markDirty();
    } else if (action === "move") {
      const keys = path.split(".");
      const index = Number(keys.pop());
      const list = getPath(def, keys.join("."));
      const target = index + Number(button.dataset.dir);
      // Keep a moved block open if it was open.
      const wasOpen = this.find("fields").querySelector(`[data-key="block:${path}"]`)?.open;
      if (wasOpen) this.forceOpen.add(`block:${keys.join(".")}.${target}`);
      const neighbour = this.find("fields").querySelector(`[data-key="block:${keys.join(".")}.${target}"]`);
      if (neighbour?.open) neighbour.open = false;
      if (wasOpen) this.find("fields").querySelector(`[data-key="block:${path}"]`).open = false;
      this.structural(() => list.splice(target, 0, list.splice(index, 1)[0]));
    } else if (action === "remove") {
      this.structural(() => setPath(def, path, undefined));
    } else if (action === "add-item") {
      const block = getPath(def, path);
      const item = block.type === "columns" ? { type: "text", text: "" } : block.type === "buttons" ? { id: "", label: "" } : {};
      this.structural(() => block.items.push(item));
    } else if (action === "items-mode") {
      const block = getPath(def, path);
      this.structural(() => {
        block.items = Array.isArray(block.items) ? "{{ [] }}" : [block.type === "buttons" ? { id: "", label: "" } : {}];
      });
    } else if (action === "add-calendar") {
      this.structural(() => { def.calendars = [...(def.calendars || []), { entity_id: "" }]; });
    } else if (action === "apply-json") {
      try {
        const parsed = JSON.parse(this.find("json").value);
        if (typeof parsed !== "object" || Array.isArray(parsed) || !parsed) throw new Error("not an object");
        if (!this.isNew) parsed.id = this.draft.id;
        this.draft = parsed;
        this.jsonErrors.clear();
        this.renderFields();
        this.markDirty();
        this.preview();
      } catch (error) {
        this.notice("The JSON could not be read: " + error.message, true);
      }
    }
  }

  onClick(event) {
    const button = event.target.closest("button");
    if (!button) return;
    // Buttons on a closed block card act without opening or closing it.
    if (button.closest("summary") && (button.dataset.action || button.dataset.entity)) event.preventDefault?.();
    const { id, dataset } = button;
    if (dataset.entity) return void this.openEntity(dataset.entity);
    if (id === "menu") {
      this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
      return;
    }
    if (this.mutating) return;
    if (id === "refresh") return void this.refresh();
    if (id === "manage-phones" || "managePhones" in dataset) {
      const phones = this.find("phones");
      phones.open = true;
      phones.querySelector("summary").focus();
      phones.scrollIntoView({ block: "start" });
      return;
    }
    if (dataset.saveName) return void this.renamePhone(dataset.saveName);
    if (dataset.resetName) return void this.renamePhone(dataset.resetName, true);
    if (dataset.testNotify) return void this.testNotification(dataset.testNotify);
    if (dataset.testLive) return void this.testLiveActivity(dataset.testLive);
    if (id === "test-run") return void this.testRun();
    if (dataset.previewMode) {
      this.previewMode = dataset.previewMode;
      const test = this.find("test-run");
      if (test) test.innerHTML = `${icon("cellphone-arrow-down")} ${this.previewMode === "demo" ? "Show live data on my phone" : "Show on my phone"}`;
      this.shadowRoot.querySelectorAll("[data-preview-mode]").forEach((node) =>
        node.setAttribute("aria-pressed", String(node.dataset.previewMode === this.previewMode)));
      return void this.preview();
    }
    if (id === "preview") return void this.preview();
    if (id === "jump-preview") {
      this.find("phone").scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      return;
    }
    if (id === "discard") {
      if (!window.confirm("Discard your unsaved changes?")) return;
      this.dirty = false;
      if (this.isNew) this.selected = null;
      this.notice();
      this.renderOverview();
      this.renderEditor(this.data.activities.find((item) => item.id === this.selected));
      return;
    }
    if (id === "delete") return void this.save(true);
    if (dataset.action && this.draft && !this.readonly) return void this.onAction(button);
    if (dataset.preset) return void this.renderPresetForm(this.data.presets.find((preset) => preset.id === dataset.preset));
    if ("back" in dataset) return void this.renderPresets();
    const draft = id === "new" || "new" in dataset;
    if (!draft && !dataset.open && id !== "close") return;
    if (this.form && this.dirty && !window.confirm("Discard your unsaved changes?")) return;
    this.selected = dataset.open || null;
    this.dirty = false;
    this.draft = null;
    this.previewVersion = (this.previewVersion || 0) + 1;
    this.notice();
    this.renderOverview();
    if (draft) this.renderPresets();
    else this.renderEditor(this.data.activities.find((item) => item.id === this.selected));
    this.find("editor-title")?.focus();
  }

  onChange(event) {
    const target = event.target;
    if (target.id === "activity-picker") {
      const button = Array.from(this.find("library").querySelectorAll("[data-open]"))
        .find((node) => node.dataset.open === target.value);
      if (button) this.onClick({ target: button });
      // Restore the selection if the user keeps an unsaved draft.
      this.find("activity-picker").value = this.selected || "";
      return;
    }
    if (!this.form?.contains(target) || this.readonly) return;
    if (target.name === "trigger-mode") {
      for (const node of this.form.querySelectorAll("[data-mode]")) node.hidden = node.dataset.mode !== target.value;
      this.readTrigger();
      return;
    }
    if (target.name === "recipient-mode" || target.name === "recipient") {
      const all = this.form.querySelector('input[name="recipient-mode"]:checked').value === "all";
      this.find("recipients").hidden = all;
      this.draft.devices = all ? "all"
        : Array.from(this.form.querySelectorAll('input[name="recipient"]:checked'), (input) => input.value);
      this.markDirty();
      return;
    }
    if (target.dataset.action === "glance") {
      const kind = target.value;
      const path = target.dataset.path;
      const old = getPath(this.draft, path) || {};
      this.structural(() => setPath(this.draft, path, kind ? {
        [kind]: kind === "timer" ? { end: old.timer?.end || "" } : "", ...(old.color ? { color: old.color } : {}),
      } : undefined));
      return;
    }
    if (target.dataset.action === "retype") {
      const block = getPath(this.draft, target.dataset.path);
      this.structural(() => {
        for (const key of Object.keys(block)) delete block[key];
        block.type = target.value;
        if (target.value in itemFields) block.items = [{}];
        else if (target.value !== "header") block[{ text: "text", progress: "value", timer: "end" }[target.value]] = "";
      });
      return;
    }
    if (target.tagName === "SELECT" || target.type === "checkbox") this.onInput(event);
  }

  readTrigger() {
    if (this.form.querySelector('input[name="trigger-mode"]:checked').value === "entity") {
      const entity = this.find("trigger-entity").value.trim();
      const state = this.find("trigger-state").value.trim();
      this.draft.active = entityPattern.test(entity) && state
        ? "{{ is_state(" + JSON.stringify(entity) + ", " + JSON.stringify(state) + ") }}" : "";
    } else {
      this.draft.active = this.form.querySelector('[data-path="active"]').value.trim();
    }
    this.markDirty();
  }

  onInput(event) {
    const target = event.target;
    if (target.closest?.(".entity-field")) this.syncEntity(target);
    if (!this.form?.contains(target) || this.readonly || target.id === "json") return;
    if (target.id === "trigger-entity" || target.id === "trigger-state") return void this.readTrigger();
    if (target.dataset.json) {
      const text = target.value.trim();
      try {
        const value = text ? JSON.parse(text) : undefined;
        if (value !== undefined && (typeof value !== "object" || Array.isArray(value))) throw new Error();
        setPath(this.draft, target.dataset.json, value);
        this.jsonErrors.delete(target.dataset.json);
        target.classList.remove("invalid");
      } catch {
        this.jsonErrors.add(target.dataset.json);
        target.classList.add("invalid");
      }
      this.markDirty();
      return;
    }
    const path = target.dataset.path;
    if (!path) return;
    let value;
    if (target.type === "checkbox") value = target.checked || undefined;
    else if ("number" in target.dataset) value = target.value === "" ? undefined : Number(target.value);
    else {
      value = target.value.trim();
      if ("bound" in target.dataset) value = readBound(value);
      if (value === "") value = undefined;
      if (/\.up$/.test(path) && value === "true") value = true;
    }
    if (path === "enabled") value = target.checked;
    if (path === "active") value = value ?? "";
    setPath(this.draft, path, value);
    if ("color" in target.dataset) this.syncColor(target, value);
    if (path === "name" && this.isNew && !this.manualId) {
      this.draft.id = target.value.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+|_+$/g, "").slice(0, 32);
      this.form.querySelector('[data-path="id"]').value = this.draft.id;
    }
    if (path === "id") this.manualId = true;
    // A new button ID needs an action editor.
    if (/^blocks\.\d+\.items\.\d+\.id$/.test(path) && event.type === "change") this.renderFields();
    this.markDirty();
  }

  // Show a typed colour on its dot, or on the matching swatch.
  syncColor(input, value) {
    const dot = input.closest(".with-dot")?.querySelector(".dot");
    if (dot) dot.style.setProperty("--dot", dotColor(boundValue(value)) || "transparent");
    input.closest(".swatch-field")?.querySelectorAll(".swatch").forEach((node) =>
      node.setAttribute("aria-pressed", String(node.dataset.value === value)));
  }

  updateSaveState() {
    const state = this.find("save-state");
    if (!state) return;
    const text = this.readonly ? "Read only" : this.dirty ? (this.isNew ? "New draft" : "Unsaved") : "Saved";
    state.innerHTML = `<span class="state-dot"></span>${text}`;
    state.classList.toggle("dirty", this.dirty && !this.readonly);
    const discard = this.find("discard");
    if (discard) discard.hidden = !this.dirty;
    const test = this.find("test-run");
    if (test) {
      test.disabled = this.dirty || this.mutating;
      const note = this.find("test-run-note");
      const result = !this.dirty && this.testNote;
      note.textContent = this.dirty ? "Save your changes to show them on a phone."
        : result ? result.text : "Shows it on this activity’s phones for 2 minutes, whatever its condition says.";
      note.classList.toggle("error", Boolean(result?.error));
    }
  }

  markDirty() {
    this.dirty = true;
    this.previewVersion++;
    this.updateSaveState();
    this.shadowRoot.querySelectorAll("[data-summary]").forEach((node) => { node.innerHTML = this.summaryHtml(node.dataset.summary); });
    const message = this.find("preview-message");
    if (message) {
      message.textContent = "Updating preview…";
      message.classList.remove("error");
    }
    // The preview follows the draft; wait for a pause in typing.
    clearTimeout(this.previewTimer);
    this.previewTimer = setTimeout(() => { if (this.form && this.draft) this.preview(); }, 650);
    const json = this.find("json");
    if (json && !this.find("json-section").open) json.value = JSON.stringify(clean(this.draft), null, 2);
  }
}

const styles = `
  :host {
    display: block; container-type: inline-size; min-height: 100%; color: var(--primary-text-color, #222b38);
    font-family: var(--paper-font-body1_-_font-family, system-ui, sans-serif); font-size: 14px; line-height: 1.5;
    background: var(--primary-background-color, #f3f6fa);
    --surface: var(--card-background-color, #fff);
    --muted: var(--secondary-text-color, #526175);
    --line: var(--divider-color, #dce4ed);
    --accent: var(--primary-color, #0879aa);
    --error: var(--error-color, #b42318);
    --success: var(--success-color, #2e9d57);
    --warning: var(--warning-color, #c27c0e);
    --tint: color-mix(in srgb, var(--accent) 12%, var(--surface));
    --raised: color-mix(in srgb, var(--primary-text-color, #222b38) 3.5%, var(--surface));
    --field: var(--primary-background-color, #f3f6fa);
    --soft-line: color-mix(in srgb, var(--line) 70%, transparent);
    --ease: cubic-bezier(.2, .8, .2, 1);
  }
  *, *::before, *::after { box-sizing: border-box; }
  [hidden] { display: none !important; }
  .toolbar {
    min-height: 56px; padding: 8px 24px; display: none; align-items: center; gap: 12px;
    background: var(--app-header-background-color, var(--surface));
    color: var(--app-header-text-color, inherit); border-bottom: 1px solid var(--line); font-weight: 600;
  }
  :host([narrow]) .toolbar { display: flex; }
  main { max-width: 1480px; margin: auto; padding: clamp(16px, 2.5vw, 32px); }
  h1, h2, h3, p { margin: 0; overflow-wrap: anywhere; }
  h1 { font-size: 28px; line-height: 1.25; letter-spacing: -.025em; }
  h2 { font-size: 21px; line-height: 1.25; letter-spacing: -.02em; }
  h3 { font-size: 15px; }
  p, small, .muted { color: var(--muted); }
  code {
    font-family: var(--code-font-family, ui-monospace, SFMono-Regular, Menlo, monospace); font-size: 12px;
    padding: 1px 5px; border-radius: 5px; background: var(--tint); color: var(--accent);
  }
  .heading, .editor-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
  .heading p { margin-top: 8px; }
  .actions, .add-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  .add-row { margin-top: 12px; }
  button, a, input, select, textarea, summary { font: inherit; }
  button { cursor: pointer; border: 0; color: inherit; -webkit-tap-highlight-color: transparent; }
  a { color: inherit; text-decoration-color: var(--accent); text-underline-offset: 3px; }
  button:disabled { opacity: .45; cursor: default; }
  button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible,
  summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .primary, .secondary, .danger, .icon-button {
    min-height: 44px; display: inline-flex; align-items: center; justify-content: center;
    gap: 7px; padding: 8px 16px; white-space: nowrap; border-radius: 12px; font-weight: 600;
    transition: background-color .15s, border-color .15s, transform .1s var(--ease), box-shadow .15s;
  }
  .primary { color: var(--text-primary-color, #fff); background: var(--accent); box-shadow: 0 1px 2px #0000001f, 0 4px 14px color-mix(in srgb, var(--accent) 30%, transparent); }
  .primary:hover:not(:disabled) { background: color-mix(in srgb, var(--accent) 88%, #000); }
  .secondary, .icon-button, .danger { background: var(--raised); border: 1px solid var(--soft-line); }
  .secondary:hover:not(:disabled), .icon-button:hover:not(:disabled) { background: var(--tint); border-color: color-mix(in srgb, var(--accent) 30%, var(--line)); }
  .danger { color: var(--error); }
  .danger:hover:not(:disabled) { background: color-mix(in srgb, var(--error) 12%, var(--surface)); border-color: color-mix(in srgb, var(--error) 40%, var(--line)); }
  button:active:not(:disabled) { transform: scale(.97); }
  .icon-button { min-width: 44px; padding: 5px; }
  .icon-button.small { min-width: 36px; min-height: 36px; border-radius: 10px; background: transparent; border-color: transparent; color: var(--muted); }
  .icon-button.small:hover:not(:disabled) { color: var(--primary-text-color); }
  .link { background: none; color: var(--accent); font-weight: 600; padding: 8px 4px; min-height: 44px; }
  ha-icon { --mdc-icon-size: 19px; flex: none; }

  /* Overview */
  .summary { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin: 20px 0; }
  #phones { background: var(--surface); border: 1px solid var(--line); border-radius: 16px; margin-top: 20px; scroll-margin-top: 16px; }
  .phones-heading, .phones-heading > span { display: flex; align-items: center; gap: 8px; }
  .phones-heading { justify-content: space-between; min-height: 56px; padding: 12px 16px; list-style: none; }
  .phones-heading::-webkit-details-marker { display: none; }
  #phones[open] .phones-toggle { transform: rotate(180deg); }
  .phones-body { padding: 0 16px 8px; border-top: 1px solid var(--line); }
  .phones-help { margin: 12px 4px; font-size: 13px; }
  .phone-row { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(140px, .8fr) auto; gap: 12px; align-items: end; padding: 12px 4px; border-top: 1px solid var(--line); }
  .phone-row:first-of-type { border-top: 0; }
  .phone-meta { min-width: 0; }
  .phone-meta strong, .phone-meta small { display: block; overflow-wrap: anywhere; }
  .phone-meta small { margin-top: 3px; }
  .phone-actions { display: flex; flex-wrap: wrap; gap: 8px; }
  .summary-card, #library, #workspace { background: var(--surface); border: 1px solid var(--line); border-radius: 16px; min-width: 0; }
  .summary-card { display: flex; align-items: flex-start; gap: 12px; padding: 16px; }
  .summary-card > div:last-child { min-width: 0; overflow-wrap: anywhere; }
  .summary-link { display: inline-flex; align-items: center; gap: 4px; padding: 0; min-height: 44px; margin-bottom: -8px; background: none; color: inherit; text-decoration: underline; text-decoration-color: var(--accent); text-underline-offset: 3px; font-size: 12px; }
  .summary-link ha-icon { --mdc-icon-size: 16px; }
  .visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  .setup { margin: 20px 0 0; padding: 16px 20px 8px; background: var(--surface); border: 1px solid var(--line); border-radius: 16px; }
  .setup-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .setup-head h2 { margin: 0; font-size: 17px; }
  .setup-head span { font-size: 13px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .setup ol { list-style: none; margin: 8px 0 0; padding: 0; }
  .setup li { display: grid; grid-template-columns: 24px minmax(0, 1fr) auto; align-items: start; gap: 12px; padding: 12px 0; border-top: 1px solid var(--soft-line); }
  .setup li:first-child { border-top: 0; }
  .setup li > div { display: grid; gap: 2px; min-width: 0; }
  .setup li strong { font-size: 14px; }
  .setup li small { font-size: 13px; color: var(--muted); max-width: 70ch; }
  .setup li.done strong { font-weight: 500; color: var(--muted); }
  .setup-mark { color: var(--muted); padding-top: 1px; }
  .setup li.done .setup-mark { color: var(--success); }
  .setup-mark ha-icon { --mdc-icon-size: 22px; }
  .setup-link { display: inline-flex; align-items: center; gap: 4px; min-height: 44px; margin: -12px 0; padding: 0 4px; background: none; border: 0; color: inherit; font: inherit; font-size: 13px; font-weight: 600; white-space: nowrap; text-decoration: underline; text-decoration-color: var(--accent); text-underline-offset: 3px; cursor: pointer; }
  .setup-link ha-icon { --mdc-icon-size: 16px; }
  .test-run { display: grid; gap: 6px; margin-top: 12px; }
  .test-run .secondary { justify-self: start; }
  .test-run-note { margin: 0; font-size: 12px; color: var(--muted); }
  .test-run-note.error { color: var(--error); }
  .summary-icon, .activity-icon, .empty-icon, .card-icon, .preset-icon, .block-icon {
    display: grid; place-items: center; flex: none; width: 38px; height: 38px; border-radius: 11px;
    background: var(--tint); color: var(--accent);
  }
  .summary-card span, .summary-card a, .summary-card small { display: block; font-size: 12px; }
  .summary-card span { font-weight: 600; color: var(--muted); }
  .summary-links { display: flex; flex-wrap: wrap; column-gap: 16px; }
  .summary-card .summary-links a { display: inline-flex; }
  .summary-card strong { display: block; font-size: 17px; margin: 4px 0; overflow-wrap: anywhere; }
  .workspace { display: grid; grid-template-columns: minmax(200px, 250px) minmax(0, 1fr); gap: 16px; align-items: start; }
  #workspace { container: editor / inline-size; }
  #library { padding: 12px; }
  .mobile-picker { display: none; }
  .library-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin: 4px 4px 12px; }
  .library-heading h2 { font-size: 16px; }
  .library-heading span { color: var(--muted); }
  .activity {
    display: flex; text-align: left; width: 100%; align-items: center; gap: 10px; padding: 9px 8px;
    border-radius: 12px; background: transparent; margin: 4px 0; min-height: 60px; border: 1px solid transparent;
    transition: background-color .15s;
  }
  .activity:active:not(:disabled) { transform: none; }
  .activity:hover { background: var(--tint); }
  .activity[aria-pressed=true] { background: var(--tint); border-color: color-mix(in srgb, var(--accent) 55%, transparent); }
  .activity[aria-pressed=true] > ha-icon { color: var(--accent); }
  .activity-icon { width: 34px; height: 34px; position: relative; }
  .activity-icon.state-active::after {
    content: ""; position: absolute; right: -2px; top: -2px; width: 10px; height: 10px; border-radius: 50%;
    background: var(--success); box-shadow: 0 0 0 2px var(--surface);
  }
  .activity-icon.state-disabled { background: var(--raised); color: var(--muted); }
  .activity-label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .activity-label small { display: block; margin-top: 2px; }
  .empty-list { padding: 4px; }
  .empty { display: grid; min-height: 340px; align-content: center; justify-items: center; text-align: center; gap: 12px; padding: 30px; }
  .empty p { max-width: 38ch; }
  .empty-icon { width: 56px; height: 56px; border-radius: 16px; --mdc-icon-size: 28px; }

  /* Presets */
  .presets { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; padding: 20px; }
  .preset {
    display: flex; align-items: center; gap: 14px; text-align: left; padding: 14px; border-radius: 16px;
    background: var(--raised); border: 1px solid var(--soft-line); min-height: 84px;
    transition: border-color .15s, background-color .15s, transform .1s var(--ease);
  }
  .preset:hover { background: var(--tint); border-color: color-mix(in srgb, var(--accent) 45%, var(--line)); }
  .preset-icon { width: 46px; height: 46px; border-radius: 14px; --mdc-icon-size: 24px; }
  .preset-text { flex: 1; min-width: 0; display: grid; gap: 3px; }
  .preset small { line-height: 1.4; }
  .preset > ha-icon { color: var(--muted); }
  small.inline { display: inline; font-weight: 400; }
  .section { padding: 20px; }
  .form-actions { display: flex; gap: 8px; flex-wrap: wrap; }
  .form-actions.flush { padding: 16px 0 0; }

  /* Editor frame */
  .editor-heading { border-bottom: 1px solid var(--line); padding: 16px 20px; align-items: flex-start; }
  .editor-title { display: grid; gap: 8px; min-width: 0; }
  .badges { display: flex; flex-wrap: wrap; gap: 6px; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: var(--raised); border: 1px solid var(--soft-line); color: var(--muted);
  }
  .pill ha-icon { --mdc-icon-size: 14px; }
  .state-dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; flex: none; }
  .pill.state-active { color: var(--success); background: color-mix(in srgb, var(--success) 12%, var(--surface)); border-color: transparent; }
  .pill.state-active .state-dot { animation: pulse 2s infinite; }
  .pill.state-draft { color: var(--accent); background: var(--tint); border-color: transparent; }
  .editor-body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(280px, 360px); align-items: start; }
  fieldset { border: 0; margin: 0; padding: 0; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
  #editor { padding: 16px; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }

  /* Identity */
  .identity {
    display: flex; align-items: flex-start; gap: 16px; padding: 16px; border-radius: 16px;
    background: var(--raised); border: 1px solid var(--soft-line);
  }
  .identity-main { flex: 1; min-width: 0; display: grid; gap: 10px; }
  .name-input { font-size: 18px !important; font-weight: 600 !important; }
  .id-line { display: flex; align-items: center; gap: 6px; font-size: 12px; }
  .id-line ha-icon { --mdc-icon-size: 16px; }
  .id-field small { font-weight: 400; font-size: 12px; }

  /* Switch */
  .switch { flex-direction: row; align-items: center; gap: 10px; min-height: 44px; cursor: pointer; font-size: 14px; white-space: nowrap; }
  .switch input { position: absolute; opacity: 0; width: 1px; height: 1px; }
  .track {
    position: relative; width: 48px; height: 28px; border-radius: 999px; flex: none;
    background: color-mix(in srgb, var(--primary-text-color, #222) 22%, var(--surface)); transition: background-color .2s var(--ease);
  }
  .thumb {
    position: absolute; top: 3px; left: 3px; width: 22px; height: 22px; border-radius: 50%; background: #fff;
    box-shadow: 0 1px 3px #0000004d; transition: transform .22s var(--ease);
  }
  .switch input:checked + .track { background: var(--success); }
  .switch input:checked + .track .thumb { transform: translateX(20px); }
  .switch input:focus-visible + .track { outline: 2px solid var(--accent); outline-offset: 2px; }
  fieldset:disabled .switch { cursor: default; opacity: .6; }

  /* Section cards */
  .card { border-radius: 16px; background: var(--raised); border: 1px solid var(--soft-line); min-width: 0; }
  .card > summary, .block > summary, .add-block > summary, .visible > summary { list-style: none; cursor: pointer; }
  .card > summary::-webkit-details-marker, .block > summary::-webkit-details-marker,
  .add-block > summary::-webkit-details-marker, .visible > summary::-webkit-details-marker { display: none; }
  .card > summary { display: flex; align-items: center; gap: 12px; padding: 12px 14px; min-height: 64px; border-radius: 16px; }
  .card-title { flex: 1; min-width: 0; display: grid; }
  .card-title strong { font-size: 15px; }
  .card-title small { font-size: 12.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .chevron { display: grid; place-items: center; color: var(--muted); transition: transform .2s var(--ease); }
  details[open] > summary .chevron { transform: rotate(180deg); }
  .card-body { padding: 4px 16px 16px; display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; min-width: 0; }
  .card[open] > .card-body, .block[open] > .block-body, .add-block[open] > .palette { animation: reveal .2s var(--ease); }

  /* Fields */
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  .grid.three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  label, .field { display: flex; flex-direction: column; gap: 6px; font-weight: 600; font-size: 13px; min-width: 0; }
  .field-label { font-weight: 600; }
  input:not([type=checkbox]):not([type=radio]), select, textarea {
    min-height: 44px; min-width: 0; width: 100%; padding: 10px 12px; border: 1px solid var(--soft-line);
    border-radius: 11px; color: inherit; background: var(--field); font-size: 16px; font-weight: 400;
    transition: border-color .15s, box-shadow .15s;
  }
  input:not([type=checkbox]):not([type=radio]):focus, select:focus, textarea:focus {
    outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 22%, transparent);
  }
  input::placeholder, textarea::placeholder { color: color-mix(in srgb, var(--muted) 70%, transparent); }
  input[readonly] { opacity: .7; }
  select {
    appearance: none; padding-right: 36px; cursor: pointer;
    background-image: linear-gradient(45deg, transparent 50%, var(--muted) 50%), linear-gradient(135deg, var(--muted) 50%, transparent 50%);
    background-position: calc(100% - 19px) 50%, calc(100% - 14px) 50%; background-size: 5px 5px; background-repeat: no-repeat;
  }
  textarea, .mono { font-family: var(--code-font-family, ui-monospace, SFMono-Regular, Menlo, monospace) !important; font-size: 14px !important; }
  textarea { resize: vertical; line-height: 1.45; }
  #json { min-height: 240px; font-size: 13px !important; }
  .invalid { border-color: var(--error) !important; }
  .hint { display: flex; gap: 8px; align-items: flex-start; font-size: 13px; line-height: 1.45; }
  .hint ha-icon { --mdc-icon-size: 17px; margin-top: 1px; color: var(--accent); }
  .check { flex-direction: row; align-items: center; min-height: 44px; gap: 8px; }
  .check input { accent-color: var(--accent); width: 18px; height: 18px; }
  .inline-field { flex-direction: row; align-items: center; gap: 10px; }
  .inline-field input { width: 90px !important; }
  .entity-field { position: relative; display: block; min-width: 0; }
  .entity-field.linked > input { padding-right: 48px !important; }
  .entity-field.linked > textarea { padding-right: 48px !important; }
  .entity-open {
    position: absolute; right: 4px; top: 50%; width: 36px; height: 36px; margin-top: -18px; display: grid; place-items: center;
    border-radius: 9px; background: transparent; color: var(--accent);
  }
  .entity-field > textarea + .entity-open { top: 4px; margin-top: 0; }
  .entity-open:hover { background: var(--tint); }
  .entity-open ha-icon, .entity-chip ha-icon { --mdc-icon-size: 17px; }
  .entity-refs { display: flex; flex-wrap: wrap; gap: 6px; font-weight: 400; }
  .entity-refs[hidden] { display: none; }
  .entity-chip {
    display: inline-flex; align-items: center; gap: 5px; min-height: 32px; max-width: 100%; padding: 4px 10px; border-radius: 999px;
    background: var(--tint); color: var(--accent); font-size: 12.5px;
    font-family: var(--code-font-family, ui-monospace, SFMono-Regular, Menlo, monospace);
  }
  .entity-chip span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .entity-chip:hover { background: color-mix(in srgb, var(--accent) 18%, var(--surface)); }
  .entity-inline {
    background: none; padding: 0; color: var(--accent); font-size: inherit; text-decoration: underline;
    text-decoration-color: color-mix(in srgb, var(--accent) 45%, transparent); text-underline-offset: 2px;
  }
  .entity-inline:hover { text-decoration-color: var(--accent); }
  .with-dot { position: relative; display: block; }
  .with-dot input { padding-left: 38px !important; }
  .dot {
    position: absolute; left: 12px; top: 50%; width: 16px; height: 16px; margin-top: -8px; border-radius: 50%;
    background: var(--dot); box-shadow: inset 0 0 0 1px #0000002e; pointer-events: none;
  }
  .dot[style*="transparent"] { box-shadow: inset 0 0 0 1.5px var(--line); }

  /* Segmented control */
  .segmented { display: flex; padding: 3px; border-radius: 12px; background: var(--field); border: 1px solid var(--soft-line); gap: 3px; }
  .segmented label { flex: 1; cursor: pointer; }
  .segmented input { position: absolute; opacity: 0; width: 1px; height: 1px; }
  .segmented span {
    display: flex; align-items: center; justify-content: center; gap: 6px; min-height: 40px; padding: 6px 10px;
    border-radius: 9px; color: var(--muted); font-weight: 600; text-align: center; transition: background-color .18s, color .18s, box-shadow .18s;
  }
  .segmented ha-icon { --mdc-icon-size: 17px; }
  .segmented input:checked + span { background: var(--surface); color: var(--primary-text-color); box-shadow: 0 1px 3px #00000026, 0 0 0 1px var(--soft-line); }
  .segmented input:checked + span ha-icon { color: var(--accent); }
  .segmented input:focus-visible + span { outline: 2px solid var(--accent); outline-offset: -2px; }

  /* Phone chips */
  .chips { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; }
  .chip {
    flex-direction: row; align-items: center; gap: 10px; padding: 10px 12px; min-height: 56px; cursor: pointer;
    border-radius: 12px; border: 1px solid var(--soft-line); background: var(--field); transition: border-color .15s, background-color .15s;
  }
  .chip input { position: absolute; opacity: 0; width: 1px; height: 1px; }
  .chip > span:last-child { display: grid; min-width: 0; }
  .chip small { font-weight: 400; font-size: 12px; }
  .chip-check {
    display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; flex: none;
    border: 1.5px solid var(--line); color: transparent; transition: background-color .15s;
  }
  .chip-check ha-icon { --mdc-icon-size: 15px; }
  .chip:has(input:checked) { border-color: color-mix(in srgb, var(--accent) 60%, transparent); background: var(--tint); }
  .chip:has(input:checked) .chip-check { background: var(--accent); border-color: var(--accent); color: var(--text-primary-color, #fff); }
  .chip:has(input:focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; }

  /* Swatches */
  .swatches { display: flex; flex-wrap: wrap; gap: 4px; }
  .swatch { width: 40px; height: 40px; border-radius: 50%; background: transparent; display: grid; place-items: center; padding: 0; }
  .swatch::before {
    content: ""; width: 28px; height: 28px; border-radius: 50%; background: var(--dot);
    box-shadow: inset 0 0 0 1px #0000002e; transition: transform .15s var(--ease), box-shadow .15s;
  }
  .swatch:hover::before { transform: scale(1.08); }
  .swatch[aria-pressed=true]::before { box-shadow: 0 0 0 2px var(--raised), 0 0 0 4px var(--dot); transform: scale(.86); }
  .swatch-custom { margin-top: 2px; }

  /* Blocks */
  .blocks, .items, .glances { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
  .block { border: 1px solid var(--soft-line); border-radius: 14px; background: var(--surface); min-width: 0; transition: border-color .15s, box-shadow .15s; }
  .block[open] { border-color: color-mix(in srgb, var(--accent) 35%, var(--line)); box-shadow: 0 2px 10px #00000014; }
  .block > summary { display: flex; align-items: center; gap: 10px; padding: 8px 6px 8px 10px; min-height: 60px; border-radius: 14px; }
  .block-icon { width: 34px; height: 34px; border-radius: 10px; }
  .block-title { flex: 1; min-width: 0; display: grid; }
  .block-title strong { display: flex; align-items: center; gap: 6px; }
  .block-title small { font-size: 12.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tag { display: inline-grid; place-items: center; color: var(--accent); }
  .tag ha-icon { --mdc-icon-size: 15px; }
  .block-controls { display: flex; gap: 0; }
  .block > summary .chevron { padding-right: 4px; }
  .block-body { padding: 4px 14px 14px; display: grid; gap: 12px; border-top: 1px solid var(--soft-line); padding-top: 14px; }
  .block-help { font-size: 12.5px; }
  .block.template { padding: 12px; }
  .block.nested { background: var(--raised); padding: 12px; display: grid; gap: 12px; }
  .block-head { display: flex; align-items: center; gap: 8px; }
  .block-head > select { width: auto; font-weight: 600; }
  .grow { flex: 1; }
  .visible > summary { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; color: var(--muted); font-weight: 600; font-size: 13px; }
  .visible > summary ha-icon { --mdc-icon-size: 16px; }
  .visible[open] > summary { color: var(--accent); margin-bottom: 6px; }
  .items { display: grid; gap: 8px; }
  .item { padding: 12px; border-radius: 12px; border: 1px solid var(--soft-line); background: var(--raised); display: grid; gap: 10px; min-width: 0; }
  .item-head { display: flex; align-items: center; gap: 8px; min-height: 36px; margin: -4px -6px -2px 0; }
  .item-head > strong, .item-head > code { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .item-head > code { flex: none; }
  .item-head small { display: inline-flex; align-items: center; gap: 4px; flex: 1; }
  .item-head small ha-icon { --mdc-icon-size: 15px; }
  .item-head > strong { font-size: 13px; }

  /* Add block palette */
  .add-block > summary {
    display: flex; align-items: center; gap: 8px; min-height: 52px; padding: 10px 14px; border-radius: 14px;
    border: 1.5px dashed color-mix(in srgb, var(--accent) 45%, var(--line)); color: var(--accent); font-weight: 600;
    transition: background-color .15s;
  }
  .add-block > summary:hover { background: var(--tint); }
  .add-block > summary span { flex: 1; }
  .add-block > summary small { font-weight: 400; }
  .add-block[open] > summary { border-style: solid; background: var(--tint); }
  .palette { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; margin-top: 8px; }
  .palette-item {
    display: flex; align-items: flex-start; gap: 10px; text-align: left; padding: 10px; border-radius: 12px;
    background: var(--surface); border: 1px solid var(--soft-line); transition: border-color .15s, background-color .15s;
  }
  .palette-item:hover:not(:disabled) { border-color: color-mix(in srgb, var(--accent) 50%, var(--line)); background: var(--tint); }
  .palette-item > span:last-child { display: grid; gap: 2px; min-width: 0; }
  .palette-item small { font-size: 12px; line-height: 1.35; }

  /* Dynamic Island slots */
  .glances { display: grid; gap: 8px; }
  .glance { display: grid; gap: 10px; padding: 12px; border-radius: 12px; background: var(--surface); border: 1px solid var(--soft-line); }
  .glance-slot { display: flex; align-items: center; gap: 10px; }
  .glance-slot > span:last-child { display: grid; }
  .glance-slot small { font-size: 12px; }
  .slot-mark { position: relative; width: 44px; height: 16px; border-radius: 999px; background: #05080f; flex: none; }
  .slot-mark::after { content: ""; position: absolute; top: 4px; width: 8px; height: 8px; border-radius: 50%; background: var(--accent); }
  .slot-leading::after { left: 5px; }
  .slot-trailing::after { right: 5px; }
  .slot-minimal { width: 16px; }
  .slot-minimal::after { left: 4px; }

  /* Danger zone and save bar */
  .danger-zone {
    display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 16px; border-radius: 16px;
    border: 1px solid color-mix(in srgb, var(--error) 30%, var(--line));
  }
  .danger-zone > div { display: grid; }
  .danger-zone small { font-size: 12px; }
  .savebar {
    position: sticky; bottom: 0; z-index: 3; display: flex; align-items: center; gap: 8px;
    margin: 4px -16px -16px; padding: 12px 16px calc(12px + env(safe-area-inset-bottom));
    border-top: 1px solid var(--line); border-radius: 0 0 0 16px;
    background: color-mix(in srgb, var(--surface) 86%, transparent); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
  }
  .save-state { flex: 1; display: inline-flex; align-items: center; gap: 8px; font-size: 13px; color: var(--muted); min-width: 0; white-space: nowrap; overflow: hidden; }
  .save-state .state-dot { color: var(--success); }
  .save-state.dirty { color: var(--primary-text-color); font-weight: 600; }
  .save-state.dirty .state-dot { color: var(--warning); }
  .savebar .jump { display: none; }

  /* Preview */
  .preview-column {
    border-left: 1px solid var(--line); padding: 16px; min-width: 0; position: sticky; top: 0;
    max-height: 100vh; overflow-y: auto; scrollbar-width: thin;
  }
  .preview-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; margin-bottom: 12px; }
  .preview-modes { display: flex; gap: 4px; padding: 4px; border: 1px solid var(--line); border-radius: 12px; }
  .preview-modes button { flex: 1; min-height: 40px; background: transparent; border: 0; }
  .preview-modes button[aria-pressed="true"] { background: var(--tint); color: var(--accent); }
  .preview-help { margin: 8px 0 12px; }
  .preview-message { margin-top: 2px; font-size: 12px; }
  .warnings { margin: 10px 0 0; padding: 10px 12px 10px 30px; font-size: 12px; color: var(--warning); border-radius: 12px; background: color-mix(in srgb, var(--warning) 10%, var(--surface)); }
  .warnings:empty { display: none; }
  #rendered-fields { margin-top: 12px; font-size: 12px; }
  #rendered-fields summary { cursor: pointer; font-weight: 600; min-height: 36px; display: flex; align-items: center; }
  #payload { white-space: pre-wrap; overflow-wrap: anywhere; color: var(--muted); }
  .phone {
    position: relative; border: 6px solid #0a0d14; outline: 1px solid #3a465c; color: #f5f8ff; overflow: hidden;
    background: radial-gradient(120% 70% at 80% 0%, color-mix(in srgb, var(--preview-accent) 55%, #1b2a4a), transparent 60%),
      radial-gradient(90% 60% at 0% 100%, #2d1f4f, transparent 60%), linear-gradient(160deg, #18233a, #0c1220 80%);
    border-radius: 38px; min-height: 380px; padding: 10px 12px 18px; box-shadow: 0 18px 40px #00000040;
    transition: background .4s;
  }
  .island {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 58%; min-width: 160px;
    min-height: 30px; margin: 0 auto; padding: 4px 12px; border-radius: 20px; background: #000; font-size: 12px;
  }
  .island-gap { flex: 1; }
  .lock-clock { display: grid; justify-items: center; margin: 18px 0 14px; text-shadow: 0 1px 8px #0005; }
  .lock-clock span { font-size: 13px; font-weight: 600; color: #e7ecf7cc; }
  .lock-clock strong { font-size: 60px; line-height: 1; font-weight: 700; letter-spacing: -.02em; color: #f5f8ffe6; }
  .phone-screen { padding-top: 4px; }
  .live-card {
    display: grid; gap: 8px; border-radius: 22px; padding: 14px; font-size: 12px; color: #d3ddf0;
    background: #0d1423b8; backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px); border: 1px solid #ffffff14;
  }
  .pv-header { display: flex; align-items: center; gap: 8px; }
  .pv-badge { display: grid; place-items: center; width: 30px; height: 30px; border-radius: 9px; flex: none; }
  .pv-grow { flex: 1; min-width: 0; }
  .pv-title { display: block; font-size: 15px; color: #f5f8ff; overflow-wrap: anywhere; }
  .pv-status { font-size: 12px; white-space: nowrap; }
  .pv-muted { color: #aab7cc; font-size: 11px; overflow-wrap: anywhere; }
  .pv-text { overflow-wrap: anywhere; }
  .pv-title.pv-text, .pv-text.pv-title { font-size: 16px; font-weight: 700; color: #f5f8ff; }
  .pv-headline { font-weight: 700; color: #f5f8ff; }
  .pv-caption { font-size: 11px; color: #aab7cc; }
  .pv-row { display: flex; justify-content: space-between; gap: 8px; overflow-wrap: anywhere; }
  .pv-row strong { color: #f5f8ff; }
  .pv-timer { font-variant-numeric: tabular-nums; font-size: 15px; }
  .pv-bar { height: 6px; border-radius: 3px; background: #ffffff22; overflow: hidden; }
  .pv-bar span { display: block; height: 100%; border-radius: 3px; transition: width .4s var(--ease); }
  .pv-ringwrap { display: flex; align-items: center; gap: 10px; }
  .pv-ringwrap .pv-row { flex: 1; }
  .pv-ring { display: grid; place-items: center; width: 42px; height: 42px; border-radius: 50%; flex: none; }
  .pv-ring > span { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: #13223b; font-size: 10px; }
  .pv-ring.small { width: 16px; height: 16px; }
  .pv-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(0, 1fr)); gap: 6px; }
  .pv-tile { display: grid; gap: 2px; padding: 7px; border: 1px solid; border-radius: 10px; min-width: 0; overflow-wrap: anywhere; }
  .pv-tile strong { color: #f5f8ff; font-size: 11px; }
  .pv-tile small { color: #aab7cc; font-size: 10px; }
  .pv-dot { display: flex; height: 22px; align-items: center; }
  .pv-dot ha-icon { --mdc-icon-size: 20px; }
  .pv-image { width: 100%; height: 44px; object-fit: contain; }
  .pv-image:not([hidden]) + .pv-dot { display: none; }
  .pv-buttons { display: flex; gap: 6px; }
  .pv-button { flex: 1; display: flex; align-items: center; justify-content: center; gap: 4px; padding: 7px 6px; border-radius: 16px; font-weight: 600; overflow-wrap: anywhere; }
  .pv-button ha-icon, .pv-row ha-icon { --mdc-icon-size: 14px; }
  .pv-row > span:first-child { display: inline-flex; align-items: center; gap: 4px; }
  .pv-badge ha-icon { --mdc-icon-size: 18px; }
  .pv-columns { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: 10px; }
  .pv-columns > div { display: grid; gap: 6px; align-content: start; }
  .pv-divider { border: 0; border-top: 1px solid #ffffff22; margin: 0; width: 100%; }
  .pv-url { display: flex; align-items: center; justify-content: center; gap: 4px; margin-top: 10px; }
  .sf { display: inline-flex; align-items: center; gap: 2px; font-size: 10px; }
  .sf ha-icon { --mdc-icon-size: 16px; }
  .delivery { padding-top: 14px; margin-top: 16px; border-top: 1px solid var(--line); }
  .delivery div { display: flex; justify-content: space-between; gap: 8px; }
  .delivery div, .status-text { font-size: 13px; margin-top: 5px; }
  #notice { margin-top: 12px; color: var(--muted); }
  #notice:empty { display: none; }
  .error, #notice.error { color: var(--error); overflow-wrap: anywhere; }
  .count { display: inline-grid; place-items: center; min-width: 20px; height: 20px; margin-left: 6px; border-radius: 10px; font-size: 11px; background: var(--tint); color: var(--accent); }

  @keyframes reveal { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
  @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .35; } }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation: none !important; transition: none !important; }
  }

  @container editor (max-width: 820px) {
    .editor-body { grid-template-columns: minmax(0, 1fr); }
    .preview-column { order: -1; position: static; max-height: none; border-left: 0; border-bottom: 1px solid var(--line); }
    .phone { max-width: 360px; margin: 0 auto; min-height: 0; }
    .lock-clock { margin: 10px 0 10px; }
    .lock-clock strong { font-size: 44px; }
    .savebar { border-radius: 0 0 16px 16px; }
    .savebar .jump { display: inline-flex; }
  }
  @container (max-width: 720px) {
    main { display: flex; flex-direction: column; }
    .heading { order: 0; }
    #notice { order: 1; }
    #setup { order: 1; }
    .setup { padding: 12px 16px 4px; }
    .setup li { grid-template-columns: 24px minmax(0, 1fr); }
    .setup li > .setup-link { grid-column: 2; justify-self: start; margin: -8px 0 -4px; }
    .workspace { order: 2; margin-top: 20px; }
    .summary { order: 3; margin-bottom: 0; }
    #phones { order: 4; }
    .workspace { grid-template-columns: 1fr; }
    .mobile-picker { display: flex; }
    #library .activity { display: none; }
    .phone-row { grid-template-columns: 1fr; align-items: stretch; }
    .summary { grid-template-columns: 1fr; gap: 8px; }
    .summary-card { padding: 12px; align-items: center; }
    .summary-card > div:last-child { flex: 1; }
    .summary-card strong { margin: 0; font-size: 16px; }
    .summary-icon { width: 32px; height: 32px; }
    .summary-link { margin: 0; }
    .heading { align-items: flex-start; flex-direction: column; }
    .toolbar { padding-inline: 12px; }
    .icon-button.small { min-width: 44px; min-height: 44px; }
  }
  @container editor (max-width: 520px) {
    #editor { padding: 12px; }
    .savebar { margin: 4px -12px -12px; padding-inline: 12px; }
    .editor-heading { padding: 14px 16px; }
    .identity { flex-direction: column; gap: 6px; }
    .identity-main { width: 100%; }
    .lock-clock { display: none; }
    .phone { border-radius: 30px; padding-bottom: 12px; }
    .island { margin-bottom: 12px; }
    .savebar .secondary { padding-inline: 12px; }
    .grid, .grid.three { grid-template-columns: 1fr; }
    .grid.sentence { grid-template-columns: 1fr; }
    .card-body { padding: 4px 12px 14px; }
    .block-body { padding-inline: 12px; }
    .block-controls .icon-button.small { min-width: 40px; }
    .danger-zone { flex-direction: column; align-items: stretch; }
    .presets { padding: 12px; grid-template-columns: 1fr; }
  }
`;

if (!customElements.get("home-live-activities")) {
  customElements.define("home-live-activities", HomeLiveActivities);
}
