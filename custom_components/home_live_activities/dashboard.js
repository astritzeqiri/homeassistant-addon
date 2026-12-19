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
const glanceKinds = [["", "Nothing"], ["symbol", "SF Symbol"], ["text", "Short text"], ["progress", "Progress (%)"], ["timer", "Timer"]];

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

function colorField(path, value) {
  return field(path, "Colour", value, 'list="colors" placeholder="Default"');
}

function symbolField(path, value) {
  return field(path, "SF Symbol", value, 'placeholder="house.fill" spellcheck="false"');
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
    const { activities, devices, provider_environment, yaml_error } = this.data;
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
        <div><span>Push provider</span><strong>${provider_environment ? esc(words(provider_environment)) : "Not configured"}</strong>
          <a href="${INTEGRATION}">Integration settings</a></div>
      </section>
      <section class="summary-card">
        <div class="summary-icon">${icon("play-circle-outline")}</div>
        <div><span>Activities</span><strong>${running} active</strong><small>${activities.length} configured</small></div>
      </section>`;
    this.find("library").innerHTML = `
      <div class="library-heading"><h2>Activities</h2><span>${activities.length}</span></div>
      <label class="mobile-picker">Activity<select id="activity-picker">
        ${option("", "Select an activity", this.selected || "")}
        ${activities.map((item) => option(item.id, `${item.name} · ${item.enabled ? words(item.status.state) : "Disabled"}`, this.selected)).join("")}
      </select></label>
      ${yaml_error ? `<p class="error">${esc(yaml_error)}</p>` : ""}
      ${activities.length ? activities.map((item) => `
        <button class="activity" data-open="${esc(item.id)}" aria-pressed="${this.selected === item.id}">
          <span class="activity-icon">${icon(item.status.state === "active" ? "play-circle-outline" : "cellphone-screenshot")}</span>
          <span class="activity-label"><strong>${esc(item.name)}</strong>
            <small>${item.source === "yaml" ? "YAML · " : ""}${esc(item.enabled ? words(item.status.state) : "Disabled")}${item.warnings?.length ? " · " + item.warnings.length + " warning" + (item.warnings.length > 1 ? "s" : "") : ""}</small></span>
          ${icon("chevron-right")}
        </button>`).join("") : '<p class="muted empty-list">No activities yet.</p>'}`;
  }

  renderPhones() {
    const devices = this.data.devices;
    this.find("phones").innerHTML = `
      <summary class="phones-heading"><span>${icon("cellphone")}<strong>Manage phones</strong><span class="count">${devices.length}</span></span><span class="phones-toggle">${icon("chevron-down")}</span></summary>
      <div class="phones-body"><p class="muted phones-help">Rename phones or send a test notification. Leave a name empty to use the app’s name.</p>
      ${devices.length ? devices.map((device) => `
        <article class="phone-row">
          <div class="phone-meta">
            <strong>${esc(device.name)}</strong>
            <small>${esc(device.owner || "Unknown user")} · iOS ${esc(device.os_version)}${device.renamed ? " · App name: " + esc(device.app_name) : ""}</small>
            <small>${esc(this.phoneStatus(device))} · Notifications: ${esc(this.notificationStatus(device))}</small>
            ${device.last_notification ? `<small>Last notification: ${esc(words(device.last_notification.status))}</small>` : ""}
          </div>
          <label>Name<input data-rename="${esc(device.id)}" value="${esc(device.name)}" maxlength="64" spellcheck="false"></label>
          <div class="phone-actions">
            <button class="secondary" data-save-name="${esc(device.id)}">Save name</button>
            ${device.renamed ? `<button class="secondary" data-reset-name="${esc(device.id)}">Use app name</button>` : ""}
            <button class="secondary" data-test-notify="${esc(device.id)}" ${device.notifications === "ready" ? "" : "disabled"}>Send test</button>
          </div>
        </article>`).join("") : '<p class="muted empty-list">Connect the iPhone app to register a phone.</p>'}</div>`;
  }

  // Presets ------------------------------------------------------------------

  renderPresets() {
    this.find("workspace").innerHTML = `
      <div class="editor-heading">
        <div><h2 tabindex="-1" id="editor-title">New activity</h2><p>Start from a preset, then change anything.</p></div>
        <button type="button" class="icon-button" id="close" aria-label="Close">${icon("close")}</button>
      </div>
      <div class="presets">
        ${this.data.presets.map((preset) => `
          <button type="button" class="preset" data-preset="${esc(preset.id)}">
            <strong>${esc(preset.name)}</strong><small>${esc(preset.description)}</small>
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
    if (!item && !draft) {
      workspace.innerHTML = `<div class="empty">
        <div class="empty-icon">${icon("cellphone-screenshot")}</div>
        <h2>${this.data.activities.length ? "Select an activity" : "Create your first activity"}</h2>
        <p>${this.data.activities.length ? "Open an activity to edit its layout and see its delivery status." :
          "Turn Home Assistant states, calendars and timers into a Live Activity, with buttons that run your scripts."}</p>
        ${this.data.activities.length ? "" : '<button type="button" class="primary" data-new>New activity</button>'}
      </div>`;
      return;
    }
    this.draft = structuredClone(item?.definition ?? draft);
    this.readonly = item?.source === "yaml";
    this.original = item?.definition ?? null;
    this.isNew = !item;
    this.dirty = Boolean(draft);
    this.manualId = Boolean(draft?.id);
    this.jsonErrors = new Set();
    this.previewVersion = (this.previewVersion || 0) + 1;
    workspace.innerHTML = `
      <div class="editor-heading">
        <div><h2 tabindex="-1" id="editor-title">${esc(item ? item.name : "New activity")}</h2>
          ${this.readonly ? "<p>Defined in configuration.yaml. Edit it there, then reload.</p>" : ""}
        </div>
        <button type="button" class="icon-button" id="close" aria-label="Close editor">${icon("close")}</button>
      </div>
      <div class="editor-body">
        <form id="editor" novalidate>
          <fieldset ${this.readonly ? "disabled" : ""} id="fields"></fieldset>
          <div class="form-actions">
            ${this.readonly ? "" : '<button type="submit" class="primary">Save activity</button>'}
            ${this.isNew || this.readonly ? "" : '<button type="button" id="delete" class="danger">Delete activity</button>'}
          </div>
        </form>
        <aside class="preview-column">
          <div class="preview-head"><h3>iPhone preview</h3><button type="button" class="secondary" id="preview">Render preview</button></div>
          <div id="phone"></div>
          <p id="preview-message" class="muted" role="status">Renders with current entity values. Preview sends nothing.</p>
          <ul id="warnings" class="warnings"></ul>
          <details id="rendered-fields" hidden>
            <summary>Rendered view</summary>
            <pre id="payload"></pre>
          </details>
          ${item ? this.delivery(item) : ""}
        </aside>
      </div>`;
    this.renderFields();
    this.renderPreview();
    this.preview();
  }

  renderFields() {
    const def = this.draft;
    const open = new Set(Array.from(this.shadowRoot.querySelectorAll("details[data-key][open]"), (node) => node.dataset.key));
    const fresh = !this.find("fields").childElementCount;
    const isOpen = (key, fallback = false) => (fresh ? fallback : open.has(key)) ? "open" : "";
    const blocks = Array.isArray(def.blocks) ? def.blocks : null;
    this.find("fields").innerHTML = `
      <div class="section">
        <h3>Setup</h3>
        <div class="grid">
          <label>Name<input data-path="name" value="${esc(def.name)}" required maxlength="64" placeholder="Washing machine"></label>
          <label>Activity ID<input data-path="id" value="${esc(def.id)}" required pattern="[a-z][a-z0-9_]{0,31}" maxlength="32" spellcheck="false" ${this.isNew ? "" : "readonly"}></label>
        </div>
        <label class="check"><input type="checkbox" data-path="enabled" ${def.enabled ? "checked" : ""}> Enable activity</label>
        ${this.triggerFields(def.active)}
        <small>The activity starts while the condition is true and ends when it becomes false.</small>
        ${this.recipientFields(def)}
      </div>
      <div class="section">
        <div class="section-head"><h3>Layout</h3><span class="muted">${blocks ? blocks.length : "Template"} / ${this.data.layout.max_blocks} blocks</span></div>
        <p>Build the Lock Screen view from blocks, top to bottom. In any field, type text, pick an @entity for its state, or write a template. Templates can read <code>run</code> (values your buttons set) and <code>events</code> (upcoming calendar events).</p>
        <div class="grid">
          ${colorField("accent", def.accent).replace("Colour", "Accent colour")}
          ${field("url", "Open when tapped", def.url, 'placeholder="/lovelace/laundry" spellcheck="false"')}
        </div>
        <div id="blocks">${blocks ? blocks.map((block, index) => this.blockCard(block, `blocks.${index}`, index, blocks.length)).join("")
          : area("blocks", "Blocks template (renders a JSON list of blocks)", def.blocks, 'rows="5" spellcheck="false"')}</div>
        ${blocks ? `<div class="add-row">
          <select id="new-block-type" aria-label="Block type">${Object.entries(blockNames).map(([key, name]) => option(key, name, "header")).join("")}</select>
          <button type="button" class="secondary" data-action="add-block" ${blocks.length >= this.data.layout.max_blocks ? "disabled" : ""}>${icon("plus")} Add block</button>
        </div>` : ""}
      </div>
      ${this.actionFields(def)}
      <details class="section" data-key="compact" ${isOpen("compact", true)}>
        <summary>Dynamic Island</summary>
        <p>What shows around the camera. Leave a side empty to use the first header symbol, progress or timer.</p>
        ${["leading", "trailing", "minimal"].map((slot) => this.glanceFields(slot, def.compact?.[slot])).join("")}
      </details>
      <details class="section" data-key="calendars" ${isOpen("calendars", Boolean(def.calendars?.length))}>
        <summary>Calendars ${def.calendars?.length ? `<span class="count">${def.calendars.length}</span>` : ""}</summary>
        <p>Events from these calendars are available to templates as <code>events</code>, each with <code>label</code>, <code>date</code>, <code>days</code> (0 today, 1 tomorrow) and a ready-made <code>tile</code> and <code>row</code>.</p>
        <div class="items">${(def.calendars || []).map((calendar, index) => `
          <div class="item">
            <label>Calendar<input data-path="calendars.${index}.entity_id" value="${esc(calendar.entity_id)}" list="domain-calendar" spellcheck="false" placeholder="calendar.bins"></label>
            <label>Label<input data-path="calendars.${index}.label" value="${esc(calendar.label)}" maxlength="40" placeholder="Event title"></label>
            <label>Detail<input data-path="calendars.${index}.detail" value="${esc(calendar.detail)}" maxlength="40"></label>
            <label>SF Symbol<input data-path="calendars.${index}.symbol" value="${esc(calendar.symbol)}" placeholder="calendar" spellcheck="false"></label>
            <label>Image path<input data-path="calendars.${index}.image" value="${esc(calendar.image)}" maxlength="512" placeholder="/local/waste/bio.png" spellcheck="false"></label>
            <label>Colour<input data-path="calendars.${index}.color" value="${esc(calendar.color)}" list="colors"></label>
            <button type="button" class="icon-button" data-action="remove" data-path="calendars.${index}" aria-label="Remove calendar">${icon("close")}</button>
          </div>`).join("")}</div>
        <datalist id="domain-calendar" data-domain="calendar"></datalist>
        <div class="add-row">
          <button type="button" class="secondary" data-action="add-calendar">${icon("plus")} Add calendar</button>
          <label class="inline-field">Days ahead<input type="number" data-path="calendar_days" data-number min="1" max="31" value="${esc(def.calendar_days ?? 7)}"></label>
        </div>
      </details>
      <details class="section" data-key="timing" ${isOpen("timing")}>
        <summary>Timing and dismissal</summary>
        <div class="grid">
          <label>Seconds between updates<input type="number" data-path="min_update_seconds" data-number min="10" max="3600" value="${esc(def.min_update_seconds ?? 30)}"></label>
          <label>Maximum duration (hours)<input type="number" data-path="max_hours" data-number min="0.25" max="8" step="any" value="${esc(def.max_hours ?? 8)}"></label>
          ${choice("dismissal", "After the activity ends", [["immediate", "Remove immediately"], ["default", "Keep final state on Lock Screen"]], def.dismissal ?? "immediate")}
        </div>
      </details>
      <details class="section" data-key="json" ${isOpen("json")} id="json-section">
        <summary>Advanced: edit as JSON</summary>
        <p>The whole definition. Anything the form cannot show, such as a template for a whole list, can be written here.</p>
        <textarea id="json" rows="14" spellcheck="false">${esc(JSON.stringify(clean(def), null, 2))}</textarea>
        <div class="add-row"><button type="button" class="secondary" data-action="apply-json">Apply JSON</button></div>
      </details>`;
    this.shadowRoot.querySelectorAll("datalist[data-domain]").forEach((list) => this.fillDomain(list));
  }

  blockCard(block, path, index, count, nested = false) {
    if (typeof block !== "object" || block === null) {
      return `<div class="block">${area(path, "Block template", block)}</div>`;
    }
    const type = block.type;
    const controls = `
      <div class="block-controls">
        <button type="button" class="icon-button small" data-action="move" data-path="${path}" data-dir="-1" ${index === 0 ? "disabled" : ""} aria-label="Move up">${icon("arrow-up")}</button>
        <button type="button" class="icon-button small" data-action="move" data-path="${path}" data-dir="1" ${index === count - 1 ? "disabled" : ""} aria-label="Move down">${icon("arrow-down")}</button>
        <button type="button" class="icon-button small" data-action="remove" data-path="${path}" aria-label="Remove block">${icon("delete-outline")}</button>
      </div>`;
    let body = "";
    if (type === "header") {
      body = `<div class="grid">${symbolField(`${path}.symbol`, block.symbol)}${field(`${path}.title`, "Title", block.title)}
        ${field(`${path}.subtitle`, "Subtitle", block.subtitle)}${field(`${path}.status`, "Status", block.status, 'placeholder="Running"')}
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
    const visible = type === "divider" ? "" : `<details class="visible" ${block.visible ? "open" : ""}><summary>Show only when…</summary>
      ${field(`${path}.visible`, "Condition", block.visible, `placeholder="{{ is_state('sensor.washer', 'running') }}"`)}</details>`;
    const typeSelect = nested ? `<select data-action="retype" data-path="${path}" aria-label="Block type">${
      this.data.layout.column_types.map((key) => option(key, blockNames[key], type)).join("")}</select>` : `<strong>${esc(blockNames[type] || type)}</strong>`;
    return `<div class="block ${nested ? "nested" : ""}">
      <div class="block-head">${typeSelect}<small>${esc(blockHelp[type] || "")}</small>${controls}</div>
      ${body}${visible}</div>`;
  }

  itemsEditor(block, path) {
    const type = block.type;
    const max = this.data.layout.max_items[type];
    if (!Array.isArray(block.items)) {
      return `${area(`${path}.items`, "Items template (renders a list)", block.items, `rows="3" spellcheck="false" placeholder="{{ events | selectattr('days', 'eq', 1) | map(attribute='tile') | list }}"`)}
        <div class="add-row"><button type="button" class="secondary" data-action="items-mode" data-path="${path}">Write items one by one</button></div>`;
    }
    let items;
    if (type === "columns") {
      items = block.items.map((item, index) => this.blockCard(item, `${path}.items.${index}`, index, block.items.length, true)).join("");
    } else {
      items = block.items.map((item, index) => `<div class="item">
        ${itemFields[type].map(([name, label]) => name === "color" ? colorField(`${path}.items.${index}.color`, item.color)
          : name === "id" ? `<label>${label}<input data-path="${path}.items.${index}.id" value="${esc(item.id)}" pattern="[a-z][a-z0-9_]{0,31}" spellcheck="false" placeholder="stop"></label>`
            : field(`${path}.items.${index}.${name}`, label, item[name])).join("")}
        ${type === "buttons" ? choice(`${path}.items.${index}.style`, "Style", [["", "Normal"], "prominent", "destructive"], item.style) : ""}
        ${field(`${path}.items.${index}.visible`, "Show when", item.visible, 'placeholder="Always"')}
        <button type="button" class="icon-button" data-action="remove" data-path="${path}.items.${index}" aria-label="Remove">${icon("close")}</button>
      </div>`).join("");
    }
    return `<div class="items">${items}</div>
      <div class="add-row">
        <button type="button" class="secondary" data-action="add-item" data-path="${path}" ${block.items.length >= max ? "disabled" : ""}>${icon("plus")} Add ${type === "columns" ? "column" : type === "buttons" ? "button" : type === "tiles" ? "tile" : "row"}</button>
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
    return `<div class="section">
      <h3>Buttons</h3>
      <p>What each button does when tapped on the iPhone. Run a Home Assistant action, set values that templates read as <code>run.&lt;name&gt;</code>, end the activity, or any of these.</p>
      ${ids.map((id) => {
        const action = def.actions?.[id] || {};
        const unused = !this.buttonIds().includes(id);
        return `<div class="block">
          <div class="block-head"><strong>${esc(id)}</strong>${unused ? '<small class="error">No button uses this</small>' : ""}
            <div class="block-controls"><button type="button" class="icon-button small" data-action="remove" data-path="actions.${esc(id)}" aria-label="Remove action">${icon("delete-outline")}</button></div></div>
          <div class="grid">
            <label>Action<input data-path="actions.${esc(id)}.action" value="${esc(action.action)}" placeholder="script.turn_on" spellcheck="false"></label>
            <label>Data (JSON)<textarea data-json="actions.${esc(id)}.data" rows="2" spellcheck="false" placeholder='{"entity_id": "script.pause_print"}'>${esc(action.data ? JSON.stringify(action.data) : "")}</textarea></label>
            <label>Set values (JSON)<textarea data-json="actions.${esc(id)}.set" rows="2" spellcheck="false" placeholder='{"done": true}'>${esc(action.set ? JSON.stringify(action.set) : "")}</textarea></label>
            <label class="check"><input type="checkbox" data-path="actions.${esc(id)}.end" ${action.end ? "checked" : ""}> End the activity</label>
          </div></div>`;
      }).join("")}
    </div>`;
  }

  glanceFields(slot, glance = {}) {
    const kind = ["symbol", "text", "progress", "timer"].find((name) => glance?.[name] != null) || "";
    const path = `compact.${slot}`;
    let value = "";
    if (kind === "timer") value = field(`${path}.timer.end`, "Timer end", glance.timer?.end);
    else if (kind) value = field(`${path}.${kind}`, glanceKinds.find(([key]) => key === kind)[1], glance[kind]);
    return `<div class="glance">
      <label>${words(slot)}<select data-action="glance" data-path="${path}">${glanceKinds.map(([key, text]) => option(key, text, kind)).join("")}</select></label>
      ${value}${kind ? colorField(`${path}.color`, glance.color) : ""}
    </div>`;
  }

  triggerFields(active) {
    const text = typeof active === "string" ? active : active === true ? "{{ true }}" : "";
    const simple = triggerPattern.exec(text);
    const automatic = Boolean(simple) || text === "";
    return `
      <label>Start condition<select id="trigger-mode">${option("entity", "Entity matches a state", automatic ? "entity" : "template")}${option("template", "Template", automatic ? "entity" : "template")}</select></label>
      <div class="grid" data-mode="entity" ${automatic ? "" : "hidden"}>
        <label>Entity<input id="trigger-entity" value="${esc(simple ? JSON.parse(simple[1]) : "")}" list="entities" placeholder="sensor.washer_state" spellcheck="false"></label>
        <label>State<input id="trigger-state" value="${esc(simple ? JSON.parse(simple[2]) : "")}" placeholder="running"></label>
      </div>
      <label data-mode="template" ${automatic ? "hidden" : ""}>Active condition
        <textarea data-path="active" rows="2" spellcheck="false" placeholder="{{ is_state('sensor.washer_state', 'running') }}">${esc(automatic ? "" : text)}</textarea>
      </label>`;
  }

  recipientFields(def) {
    const ids = Array.isArray(def.devices) ? def.devices : [];
    const all = def.devices === "all" || def.devices == null;
    const missing = ids.filter((id) => !this.data.devices.some((device) => device.id === id));
    return `
      <div class="recipients">
        <label>Send to<select id="recipient-mode">${option("all", "All compatible phones", all ? "all" : "selected")}${option("selected", "Selected phones", all ? "all" : "selected")}</select></label>
        <div id="recipients" ${all ? "hidden" : ""}>
          ${this.data.devices.map((device) => `
            <label class="check"><input type="checkbox" name="recipient" value="${esc(device.id)}" ${ids.includes(device.id) ? "checked" : ""}>
              ${esc(device.name)} <small>${esc(this.phoneStatus(device))}</small></label>`).join("")}
          ${missing.map((id) => `<label class="check"><input type="checkbox" name="recipient" value="${esc(id)}" checked> Unregistered phone <small>Remove to stop targeting it</small></label>`).join("")}
          ${this.data.devices.length ? "" : '<p class="muted">Connect the iPhone app to register a phone.</p>'}
        </div>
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
    return name ? `<span class="sf" style="color:${color}" title="${esc(name)}">${icon("circle-medium")}<span>${esc(name)}</span></span>` : "";
  }

  previewBlock(block, accent) {
    const color = this.tint(block.color, accent);
    switch (block.type) {
      case "header":
        return `<div class="pv-header">${block.symbol ? `<span class="pv-badge" style="background:${color}33;color:${color}">${icon("shape-outline")}</span>` : ""}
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
        return block.items.map((row) => `<div class="pv-row"><span>${esc(row.label)}</span><strong ${row.color ? `style="color:${this.tint(row.color)}"` : ""}>${esc(row.value)}</strong></div>`).join("");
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
          return `<div class="pv-tile" style="border-color:${tone}66;background:${tone}22">${image ? `<img class="pv-image" src="${esc(image)}" alt="" loading="lazy">` : ""}<span class="pv-dot" style="background:${tone}"></span>
            <strong>${esc(tile.title)}</strong>${tile.subtitle ? `<small>${esc(tile.subtitle)}</small>` : ""}</div>`;
        }).join("")}</div>`;
      case "buttons":
        return `<div class="pv-buttons">${block.items.map((button) => {
          const tone = button.style === "destructive" ? swatches.red : this.tint(button.color, accent);
          const solid = button.style === "prominent";
          return `<span class="pv-button" style="${solid ? `background:${tone};color:#0b1120` : `background:${tone}2e;color:${tone}`}">${esc(button.label)}</span>`;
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
      message.textContent = "Rendering preview…";
      const result = await this.request("preview", { definition: draft });
      if (version !== this.previewVersion) return;
      this.renderPreview(result);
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
      this.notice(status === "accepted_by_provider"
        ? "Test notification accepted by the provider. Check the phone."
        : words(status || "delivery failed"), status !== "accepted_by_provider");
    } catch (error) {
      this.notice(error.message || "Could not send the test notification.", true);
    } finally {
      this.mutating = false;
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
      const type = this.find("new-block-type").value;
      const block = { type };
      if (type === "header") Object.assign(block, { symbol: "house.fill", title: def.name || "" });
      if (type === "text") block.text = "";
      if (type === "progress") block.value = "";
      if (type === "timer") block.end = "";
      if (type in itemFields) block.items = [type === "buttons" ? { id: "", label: "" } : {}];
      if (type === "columns") block.items = [{ type: "text", text: "" }, { type: "text", text: "" }];
      this.structural(() => def.blocks.push(block));
    } else if (action === "move") {
      const keys = path.split(".");
      const index = Number(keys.pop());
      const list = getPath(def, keys.join("."));
      const target = index + Number(button.dataset.dir);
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
    const { id, dataset } = button;
    if (id === "menu") {
      this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
      return;
    }
    if (this.mutating) return;
    if (id === "refresh") return void this.refresh();
    if (id === "manage-phones") {
      const phones = this.find("phones");
      phones.open = true;
      phones.querySelector("summary").focus();
      phones.scrollIntoView({ block: "start" });
      return;
    }
    if (dataset.saveName) return void this.renamePhone(dataset.saveName);
    if (dataset.resetName) return void this.renamePhone(dataset.resetName, true);
    if (dataset.testNotify) return void this.testNotification(dataset.testNotify);
    if (id === "preview") return void this.preview();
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
    if (target.id === "trigger-mode") {
      for (const node of this.form.querySelectorAll("[data-mode]")) node.hidden = node.dataset.mode !== target.value;
      this.readTrigger();
      return;
    }
    if (target.id === "recipient-mode" || target.name === "recipient") {
      this.find("recipients").hidden = this.find("recipient-mode").value === "all";
      this.draft.devices = this.find("recipient-mode").value === "all" ? "all"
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
    if (this.find("trigger-mode").value === "entity") {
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
    if (path === "name" && this.isNew && !this.manualId) {
      this.draft.id = target.value.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+|_+$/g, "").slice(0, 32);
      this.form.querySelector('[data-path="id"]').value = this.draft.id;
    }
    if (path === "id") this.manualId = true;
    // A new button ID needs an action editor.
    if (/^blocks\.\d+\.items\.\d+\.id$/.test(path) && event.type === "change") this.renderFields();
    this.markDirty();
  }

  markDirty() {
    this.dirty = true;
    this.previewVersion++;
    const message = this.find("preview-message");
    if (message) {
      message.textContent = "Render again to see the current draft.";
      message.classList.remove("error");
    }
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
    --tint: color-mix(in srgb, var(--accent) 10%, var(--surface));
    --field: var(--primary-background-color, #f3f6fa);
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
  h2 { font-size: 21px; line-height: 1.25; letter-spacing: -.025em; }
  h3 { font-size: 15px; }
  p, small, .muted { color: var(--muted); }
  p { line-height: 1.5; }
  code { font-size: 12px; padding: 1px 4px; border-radius: 4px; background: var(--tint); }
  .heading, .editor-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
  .heading p, .editor-heading p { margin-top: 8px; }
  .actions, .form-actions, .add-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  .add-row { margin-top: 10px; }
  button, a, input, select, textarea, summary { font: inherit; }
  button { cursor: pointer; border: 0; color: inherit; }
  a { color: inherit; text-decoration-color: var(--accent); text-underline-offset: 3px; }
  button:disabled { opacity: .48; cursor: default; }
  button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible,
  summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .primary, .secondary, .danger, .icon-button {
    min-height: 44px; display: inline-flex; align-items: center; justify-content: center;
    gap: 7px; padding: 8px 13px; white-space: nowrap; border-radius: 9px; font-weight: 600;
  }
  .primary { color: white; background: #086688; }
  .primary:hover:not(:disabled) { background: #075874; }
  .secondary, .icon-button, .danger { background: var(--surface); border: 1px solid var(--line); }
  .secondary:hover:not(:disabled), .icon-button:hover:not(:disabled), .danger:hover:not(:disabled) { background: var(--tint); }
  .danger { color: var(--error); }
  .icon-button { min-width: 44px; padding: 5px; }
  .icon-button.small { min-width: 32px; min-height: 32px; border-radius: 7px; }
  .link { background: none; color: var(--accent); font-weight: 600; padding: 8px 4px; }
  ha-icon { --mdc-icon-size: 19px; flex: none; }
  .summary { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin: 20px 0; }
  #phones { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; margin-top: 20px; scroll-margin-top: 16px; }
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
  .summary-card, #library, #workspace { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; min-width: 0; }
  .summary-card { display: flex; align-items: flex-start; gap: 12px; padding: 16px; }
  .summary-card > div:last-child { min-width: 0; overflow-wrap: anywhere; }
  .summary-link { display: inline-flex; align-items: center; gap: 4px; padding: 0; min-height: 44px; margin-bottom: -8px; background: none; color: inherit; text-decoration: underline; text-decoration-color: var(--accent); text-underline-offset: 3px; font-size: 12px; }
  .summary-link ha-icon { --mdc-icon-size: 16px; }
  .summary-icon, .activity-icon, .empty-icon {
    display: grid; place-items: center; flex: none; width: 38px; height: 38px; border-radius: 10px;
    background: var(--tint); color: var(--accent);
  }
  .summary-card span, .summary-card a, .summary-card small { display: block; font-size: 12px; }
  .summary-card span { font-weight: 600; color: var(--muted); }
  .summary-card strong { display: block; font-size: 17px; margin: 4px 0; overflow-wrap: anywhere; }
  .workspace { display: grid; grid-template-columns: minmax(200px, 240px) minmax(0, 1fr); gap: 16px; align-items: start; }
  #workspace { container: editor / inline-size; }
  #library { padding: 12px; }
  .mobile-picker { display: none; }
  .library-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin: 4px 4px 12px; }
  .library-heading h2 { font-size: 16px; }
  .library-heading span { color: var(--muted); }
  .activity {
    display: flex; text-align: left; width: 100%; align-items: center; gap: 10px; padding: 9px 5px;
    border-radius: 9px; background: transparent; margin: 4px 0; min-height: 64px; border: 1px solid transparent;
  }
  .activity:hover { background: var(--tint); }
  .activity[aria-pressed=true] { background: var(--tint); border-color: var(--accent); }
  .activity[aria-pressed=true] > ha-icon { color: var(--accent); }
  button:active:not(:disabled) { filter: brightness(.9); }
  .activity-icon { width: 30px; height: 32px; }
  .activity-label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .activity-label small { display: block; margin-top: 3px; }
  .empty-list { padding: 4px; }
  .empty { display: grid; min-height: 315px; align-content: center; justify-items: center; text-align: center; gap: 12px; padding: 30px; }
  .empty p { max-width: 38ch; }
  .empty-icon { width: 50px; height: 50px; --mdc-icon-size: 26px; }
  .presets { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; padding: 20px; }
  .preset {
    display: flex; flex-direction: column; gap: 6px; text-align: left; padding: 14px; border-radius: 12px;
    background: var(--surface); border: 1px solid var(--line);
  }
  .preset:hover { background: var(--tint); border-color: color-mix(in srgb, var(--accent) 40%, var(--line)); }
  .preset small { line-height: 1.4; }
  small.inline { display: inline; font-weight: 400; }
  .editor-heading { border-bottom: 1px solid var(--line); padding: 16px 20px; }
  .editor-body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(240px, .62fr); }
  fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
  .section, .form-actions { padding: 17px 20px; border-bottom: 1px solid var(--line); }
  .section > h3, .section > p, .section-head, details.section[open] > summary { margin-bottom: 12px; }
  .section-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
  .section-head h3 { margin: 0; }
  .section-head span { font-size: 12px; }
  .section p { font-size: 13px; }
  .section small { display: block; margin-top: 8px; }
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .grid.three { grid-template-columns: repeat(3, minmax(0, 1fr)); margin-top: 10px; }
  label { display: flex; flex-direction: column; gap: 5px; font-weight: 600; font-size: 13px; min-width: 0; }
  input:not([type=checkbox]), select, textarea {
    min-height: 40px; min-width: 0; width: 100%; padding: 8px; border: 1px solid var(--line);
    border-radius: 7px; color: inherit; background: var(--field); font-size: 16px; font-weight: 400;
  }
  textarea { resize: vertical; font-family: var(--code-font-family, ui-monospace, monospace); font-size: 13px; }
  #json { min-height: 220px; }
  .invalid { border-color: var(--error) !important; }
  .check { flex-direction: row; align-items: center; min-height: 36px; gap: 7px; }
  .check input { accent-color: var(--accent); }
  .check small { margin: 0; font-weight: 400; }
  .inline-field { flex-direction: row; align-items: center; gap: 8px; }
  .inline-field input { width: 80px; }
  .recipients, [data-mode] { margin-top: 10px; }
  #recipients { margin-top: 4px; }
  details summary { cursor: pointer; font-weight: 600; }
  .count { display: inline-grid; place-items: center; min-width: 20px; height: 20px; margin-left: 6px; border-radius: 10px; font-size: 11px; background: var(--tint); color: var(--accent); }
  .block {
    border: 1px solid var(--line); border-radius: 12px; padding: 12px; margin-top: 10px;
    background: color-mix(in srgb, var(--surface) 92%, var(--field));
  }
  .block.nested { background: var(--surface); }
  .block-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
  .block-head > select { width: auto; min-height: 34px; font-weight: 600; }
  .block-head small { flex: 1; margin: 0 !important; min-width: 140px; }
  .block-controls { display: flex; gap: 4px; margin-left: auto; }
  .block > label { margin-top: 0; }
  .visible { margin-top: 10px; font-size: 13px; }
  .visible summary { font-weight: 500; color: var(--muted); }
  .visible label { margin-top: 8px; }
  .items { display: grid; gap: 8px; }
  .item {
    position: relative; display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); align-items: end;
    gap: 7px; padding: 10px 44px 0 0; border-top: 1px dashed var(--line);
  }
  .item:first-child { border-top: 0; padding-top: 0; }
  .item > .icon-button { position: absolute; top: 10px; right: 0; min-width: 36px; min-height: 36px; }
  .item:first-child > .icon-button { top: 0; }
  .items > .block.nested:first-child { margin-top: 0; }
  .glance { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-top: 10px; }
  .form-actions { border: 0; }
  .form-actions.flush { padding: 16px 0 0; }
  .form-actions:empty, #notice:empty { display: none; }
  .preview-column { border-left: 1px solid var(--line); padding: 16px; min-width: 0; }
  .preview-column > * { position: relative; }
  .preview-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
  #preview-message { margin-top: 8px; font-size: 12px; }
  .warnings { margin: 6px 0 0; padding-left: 18px; font-size: 12px; color: var(--muted); }
  .warnings:empty { display: none; }
  #rendered-fields { margin-top: 12px; font-size: 12px; }
  #payload { white-space: pre-wrap; overflow-wrap: anywhere; color: var(--muted); }
  .phone {
    border: 1px solid #485b7b; background: radial-gradient(ellipse at 75% 4%, #577ab5, transparent 56%),
      linear-gradient(145deg, #1d2b45, #121b2c 75%);
    border-radius: 26px; min-height: 240px; padding: 10px; color: #f5f8ff;
  }
  .island {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 62%; min-width: 170px;
    min-height: 30px; margin: 0 auto; padding: 4px 12px; border-radius: 20px; background: #05080f; font-size: 12px;
  }
  .island-gap { flex: 1; }
  .phone-screen { padding-top: 18px; }
  .live-card {
    display: grid; gap: 8px; border: 1px solid #8494ad55; border-radius: 18px; background: #13223bee; padding: 12px;
    font-size: 12px; color: #d3ddf0;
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
  .pv-bar span { display: block; height: 100%; border-radius: 3px; }
  .pv-ringwrap { display: flex; align-items: center; gap: 10px; }
  .pv-ringwrap .pv-row { flex: 1; }
  .pv-ring { display: grid; place-items: center; width: 42px; height: 42px; border-radius: 50%; flex: none; }
  .pv-ring > span { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: #13223b; font-size: 10px; }
  .pv-ring.small { width: 16px; height: 16px; }
  .pv-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(0, 1fr)); gap: 6px; }
  .pv-tile { display: grid; gap: 2px; padding: 7px; border: 1px solid; border-radius: 10px; min-width: 0; overflow-wrap: anywhere; }
  .pv-tile strong { color: #f5f8ff; font-size: 11px; }
  .pv-tile small { color: #aab7cc; font-size: 10px; }
  .pv-dot { width: 10px; height: 10px; border-radius: 50%; }
  .pv-image { width: 100%; height: 44px; object-fit: contain; }
  .pv-image:not([hidden]) + .pv-dot { display: none; }
  .pv-buttons { display: flex; gap: 6px; }
  .pv-button { flex: 1; text-align: center; padding: 7px 6px; border-radius: 16px; font-weight: 600; overflow-wrap: anywhere; }
  .pv-columns { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: 10px; }
  .pv-columns > div { display: grid; gap: 6px; align-content: start; }
  .pv-divider { border: 0; border-top: 1px solid #ffffff22; margin: 0; width: 100%; }
  .pv-url { display: flex; align-items: center; gap: 4px; margin-top: 8px; }
  .sf { display: inline-flex; align-items: center; gap: 2px; font-size: 10px; }
  .delivery { padding-top: 14px; margin-top: 16px; border-top: 1px solid var(--line); }
  .delivery div { display: flex; justify-content: space-between; gap: 8px; }
  .delivery div, .status-text { font-size: 13px; margin-top: 5px; }
  #notice { margin-top: 12px; color: var(--muted); }
  .error, #notice.error { color: var(--error); overflow-wrap: anywhere; }
  @container editor (max-width: 760px) {
    .editor-body { grid-template-columns: minmax(0, 1fr); }
    .preview-column { border-left: 0; border-top: 1px solid var(--line); }
    .phone { max-width: 380px; }
  }
  @container (max-width: 720px) {
    main { display: flex; flex-direction: column; }
    .heading { order: 0; }
    #notice { order: 1; }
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
    .icon-button.small, .item > .icon-button { min-width: 44px; min-height: 44px; }
    .item { padding-right: 52px; }
    .check { min-height: 44px; }
  }
  @container (max-width: 460px) {
    .grid, .grid.three, .glance { grid-template-columns: 1fr; }
  }
`;

if (!customElements.get("home-live-activities")) {
  customElements.define("home-live-activities", HomeLiveActivities);
}
