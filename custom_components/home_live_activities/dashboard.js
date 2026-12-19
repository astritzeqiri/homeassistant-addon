const DOMAIN = "home_live_activities";
const COMMAND = DOMAIN + "/dashboard/";
const INTEGRATION = "/config/integrations/integration/" + DOMAIN;
const triggerPattern = /^\{\{ is_state\(("[^"]*"), ("(?:[^"\\]|\\.)*")\) \}\}$/;
const entityPattern = /^[a-z0-9_]+\.[a-z0-9_]+$/;
const accents = {
  blue: "#74b4ff", teal: "#60e0d1", green: "#99e187", yellow: "#f5df7f", orange: "#ffbe7b",
  red: "#ffa3a0", pink: "#ffa8d2", purple: "#d0b2ff", indigo: "#adbaff", gray: "#bcc5d4",
};
const blank = {
  id: "", name: "", enabled: false, devices: "all", active: "",
  style: "standard", title: "", accent: "blue", rows: [], counts_down: true,
  min_update_seconds: 30, max_hours: 8, dismissal: "immediate",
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

function option(value, text, selected) {
  return `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(text)}</option>`;
}

function select(name, label, options, value) {
  return `<label>${label}<select name="${name}">${options.map(([key, text]) => option(key, text, value)).join("")}</select></label>`;
}

function input(name, label, value, attributes = "") {
  return `<label>${label}<input name="${name}" value="${esc(value)}" ${attributes}></label>`;
}

function boundValue(value) {
  const match = /^\{\{ states\("([a-z0-9_]+\.[a-z0-9_]+)"\) \}\}$/.exec(value);
  return match ? "@" + match[1] : value;
}

function readBound(value) {
  if (value.startsWith("@") && entityPattern.test(value.slice(1))) {
    return "{{ states(" + JSON.stringify(value.slice(1)) + ") }}";
  }
  return value;
}

function contentField(name, label, value, attributes = "") {
  return input(name, label, boundValue(value), `list="bindings" ${attributes}`);
}

function triggerFields(active) {
  const simple = triggerPattern.exec(active);
  const automatic = Boolean(simple) || active === "";
  return `
    ${select("trigger_mode", "Start condition", [["entity", "Entity matches a state"], ["template", "Template or fixed value"]], automatic ? "entity" : "template")}
    <div class="grid" data-mode="entity" ${automatic ? "" : "hidden"}>
      ${input("trigger_entity", "Entity", simple ? JSON.parse(simple[1]) : "", 'list="entities" placeholder="sensor.washer_state"')}
      ${input("trigger_state", "State", simple ? JSON.parse(simple[2]) : "", 'placeholder="running"')}
    </div>
    <label data-mode="template" ${automatic ? "hidden" : ""}>Active condition
      <textarea name="active" rows="2" placeholder="{{ is_state('sensor.washer_state', 'running') }}">${esc(automatic ? "" : active)}</textarea>
    </label>`;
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
          <div><h1>Live Activities</h1><p>Choose when activities appear and what your iPhone shows.</p></div>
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
        <datalist id="entities"></datalist>
        <datalist id="bindings"></datalist>
      </main>`;
    this.shadowRoot.addEventListener("click", (event) => this.onClick(event));
    this.shadowRoot.addEventListener("change", (event) => this.onChange(event));
    this.shadowRoot.addEventListener("input", (event) => this.onInput(event));
    this.shadowRoot.addEventListener("submit", (event) => {
      event.preventDefault();
      this.save();
    });
    this.refresh();
    this.loadEntities();
  }

  get form() {
    return this.shadowRoot.querySelector("form");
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
      this.renderOverview();
      if (!this.form) {
        this.renderEditor();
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
    const { activities, devices, provider_environment, waste_enabled, yaml_error } = this.data;
    const ready = devices.filter((device) =>
      device.activities_enabled && device.token_ready && device.supports_custom
      && device.environment === provider_environment);
    const dashboardCount = activities.filter((activity) => activity.source === "dashboard").length;
    const newButton = this.find("new");
    newButton.disabled = dashboardCount >= this.data.max_activities;
    newButton.title = newButton.disabled ? "Dashboard activity limit reached" : "";
    this.find("summary").innerHTML = `
      <section class="summary-card">
        <div class="summary-icon">${icon("cellphone")}</div>
        <div><span>Registered phones</span><strong>${devices.length}</strong><small>${ready.length} ready for custom activities</small></div>
      </section>
      <section class="summary-card">
        <div class="summary-icon">${icon("cloud-upload-outline")}</div>
        <div><span>Push provider</span><strong>${provider_environment ? esc(words(provider_environment)) : "Not configured"}</strong>
          <a href="${INTEGRATION}">Integration settings</a></div>
      </section>
      <section class="summary-card">
        <div class="summary-icon">${icon("trash-can-outline")}</div>
        <div><span>Waste reminders</span><strong>${waste_enabled ? "Enabled" : "Off"}</strong><small>Managed in the iPhone app</small></div>
      </section>`;
    this.find("library").innerHTML = `
      <div class="library-heading"><h2>Activities</h2><span>${activities.length}</span></div>
      ${yaml_error ? `<p class="error">${esc(yaml_error)}</p>` : ""}
      ${activities.length ? activities.map((item) => `
        <button class="activity" data-open="${esc(item.id)}" aria-pressed="${this.selected === item.id}">
          <span class="activity-icon">${icon("cellphone-screenshot")}</span>
          <span class="activity-label"><strong>${esc(item.name)}</strong>
            <small>${item.source === "yaml" ? "YAML · " : ""}${esc(item.enabled ? words(item.status.state) : "Disabled")}</small></span>
          ${icon("chevron-right")}
        </button>`).join("") : '<p class="muted empty-list">No activities yet.</p>'}`;
  }

  renderEditor(item, draft = false) {
    const workspace = this.find("workspace");
    if (!item && !draft) {
      workspace.innerHTML = `<div class="empty">
        <div class="empty-icon">${icon("cellphone-screenshot")}</div>
        <h2>${this.data.activities.length ? "Select an activity" : "Create your first activity"}</h2>
        <p>${this.data.activities.length ? "Open an activity to see its content and delivery status." :
          "Turn a Home Assistant state, like a running washer or an active timer, into a glanceable update."}</p>
        ${this.data.activities.length ? "" : '<button type="button" class="primary" data-new>New activity</button>'}
      </div>`;
      return;
    }
    const def = item?.definition ?? blank;
    const readonly = item?.source === "yaml";
    this.original = item?.definition ?? null;
    this.dirty = false;
    this.manualId = false;
    this.previewVersion = (this.previewVersion || 0) + 1;
    const title = draft ? "New activity" : item.name;
    workspace.innerHTML = `
      <div class="editor-heading">
        <div><h2 tabindex="-1" id="editor-title">${esc(title)}</h2>
          ${readonly ? '<p>Defined in configuration.yaml</p>' : ''}
        </div>
        <button type="button" class="icon-button" id="close" aria-label="Close editor">${icon("close")}</button>
      </div>
      <div class="editor-body">
        <form>
          <fieldset ${readonly ? "disabled" : ""}>
            <div class="section">
              <h3>Setup</h3>
              <div class="grid">
                ${input("name", "Name", def.name, 'required maxlength="64" placeholder="Washing machine"')}
                ${input("id", "Activity ID", def.id, `required pattern="[a-z][a-z0-9_]{0,31}" maxlength="32" ${draft ? "" : "readonly"}`)}
              </div>
              <label class="check"><input type="checkbox" name="enabled" ${def.enabled ? "checked" : ""}> Enable activity</label>
              ${triggerFields(def.active)}
              <small>The activity starts while the condition is true and ends when it becomes false.</small>
              ${this.recipientFields(def)}
            </div>
            <div class="section">
              <h3>Content</h3>
              <p>Enter text, select an @entity for its current state, or use a Home Assistant template.</p>
              <div class="grid">
                ${contentField("title", "Title", def.title, 'required placeholder="Washing machine"')}
                ${contentField("status", "Status", def.status, 'placeholder="Washing"')}
                ${contentField("subtitle", "Subtitle", def.subtitle, 'placeholder="Cotton cycle"')}
                ${contentField("compact", "Dynamic Island text", def.compact, 'placeholder="Wash"')}
                ${select("style", "Layout", this.choices(this.data.styles, def.style), def.style)}
                ${select("accent", "Accent color", this.choices(this.data.accents, def.accent), def.accent)}
                ${contentField("symbol", "SF Symbol", def.symbol, 'placeholder="washer.fill"')}
                ${contentField("progress", "Progress (%)", def.progress, 'placeholder="@sensor.washer_progress"')}
                ${contentField("timer_end", "Timer end", def.timer_end, 'placeholder="@sensor.washer_end_time"')}
              </div>
              <div id="rows">${def.rows.map((row) => this.row(row)).join("")}</div>
              <button type="button" id="add-row" class="secondary" ${def.rows.length >= this.data.max_rows ? "disabled" : ""}>${icon("plus")} Add detail row</button>
            </div>
            <details class="section">
              <summary>Timing and dismissal</summary>
              <div class="grid">
                ${contentField("timer_start", "Timer start", def.timer_start)}
                ${this.countdownField(def.counts_down)}
                ${input("min_update_seconds", "Seconds between updates", def.min_update_seconds, 'type="number" min="10" max="3600" required')}
                ${input("max_hours", "Maximum duration (hours)", def.max_hours, 'type="number" min="0.25" max="8" step="any" required')}
                ${select("dismissal", "After the activity ends", [["immediate", "Remove immediately"], ["default", "Keep final state on Lock Screen"]], def.dismissal)}
              </div>
            </details>
          </fieldset>
          <div class="form-actions">
            ${readonly ? "" : '<button type="submit" class="primary">Save activity</button>'}
            ${draft || readonly ? "" : '<button type="button" id="delete" class="danger">Delete activity</button>'}
          </div>
        </form>
        <aside class="preview-column">
          <div class="preview-head"><h3>iPhone preview</h3><button type="button" class="secondary" id="preview">Render preview</button></div>
          <div id="phone"></div>
          <p id="preview-message" class="muted" role="status">Render with current entity values. Preview sends nothing.</p>
          <details id="rendered-fields" hidden>
            <summary>Rendered fields</summary>
            <pre id="payload"></pre>
          </details>
          ${item ? this.delivery(item) : ""}
        </aside>
      </div>`;
    this.renderPreview();
    if (item) this.preview(item.definition);
  }

  choices(available, selected) {
    const choices = available.map((value) => [value, words(value)]);
    if (!available.includes(selected)) choices.push([selected, selected || "Default"]);
    return choices;
  }

  countdownField(value) {
    if (typeof value === "boolean") {
      return select("counts_down", "Timer direction", [["true", "Count down"], ["false", "Count up"]], String(value));
    }
    return contentField("counts_down", "Timer direction template", value);
  }

  recipientFields(def) {
    const ids = Array.isArray(def.devices) ? def.devices : [];
    const missing = ids.filter((id) => !this.data.devices.some((device) => device.id === id));
    return `
      <div class="recipients">
        ${select("recipient_mode", "Send to", [["all", "All compatible phones"], ["selected", "Selected phones"]], def.devices === "all" ? "all" : "selected")}
        <div id="recipients" ${def.devices === "all" ? "hidden" : ""}>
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

  row(row = {}) {
    return `<div class="detail-row">
      ${contentField("row_label", "Label", row.label)}
      ${contentField("row_value", "Value", row.value)}
      ${contentField("row_symbol", "SF Symbol", row.symbol)}
      <button type="button" class="icon-button" data-remove-row aria-label="Remove detail row">${icon("close")}</button>
    </div>`;
  }

  delivery(item) {
    const states = item.status.devices || {};
    return `<section class="delivery" id="delivery">
      <h3>Delivery status</h3><p class="status-text">${esc(item.enabled ? words(item.status.state) : "Disabled")}</p>
      ${Object.entries(states).map(([id, state]) => `<div><span>${esc(this.data.devices.find((device) =>
        device.id === id)?.name || "Unregistered phone")}</span><small>${esc(words(state))}</small></div>`).join("")}
    </section>`;
  }

  renderPreview(result) {
    const content = result?.content;
    const accent = accents[content?.accent] || accents.blue;
    const progress = content?.progress;
    const percent = progress == null ? null : Math.round(progress * 100);
    const timer = content?.timer;
    let timerText = "";
    let timerLabel = "";
    if (timer) {
      const end = new Date(timer.end);
      const origin = timer.counts_down ? end : new Date(timer.start || timer.end);
      const now = Date.now();
      const seconds = Math.floor(Math.abs(origin.getTime() - now) / 1000);
      timerText = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
      timerLabel = timer.counts_down ?
        "Ends " + end.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "Running";
    }
    const compact = content?.compact || (percent == null ? timerText || content?.symbol : percent + "%");
    const rows = content?.rows || [];
    const rowSummary = rows.slice(0, 2).map((row) => row.label + " " + row.value).join(" · ");
    const timerLine = timer ? `<div class="live-row"><span>${esc(timerLabel)}</span><strong>${esc(timerText)}</strong></div>` : "";
    let details = content?.subtitle ? `<div class="live-subtitle">${esc(content.subtitle)}</div>` : "";
    if (content?.style === "progress" && percent != null) {
      details += `<div class="progress-label">Progress <strong>${percent}%</strong></div>
        <progress aria-label="Activity progress" max="100" value="${percent}"></progress>`;
    }
    if (content?.style === "list") {
      details += rows.map((row) => `<div class="live-row"><span>${esc(row.label)}</span><strong>${esc(row.value)}</strong></div>`).join("");
    } else {
      details += timerLine;
      if (rowSummary) details += `<div class="live-subtitle">${esc(rowSummary)}</div>`;
    }
    this.find("phone").innerHTML = `
      <div class="phone" style="--preview-accent: ${accent}">
        <div class="phone-cutout"></div>
        <div class="phone-screen">
          <div class="live-card">
            <div class="live-top"><span>${icon("cellphone-screenshot")}${esc(content?.symbol || "Live Activity")}</span>
              <strong>${esc(content?.status)}</strong></div>
            <strong class="live-title">${esc(content?.title || "Your activity")}</strong>
            ${details}
          </div>
          ${compact ? `<div class="island-preview"><span>Dynamic Island</span><strong>${esc(compact)}</strong></div>` : ""}
        </div>
      </div>`;
    this.find("rendered-fields").hidden = !content;
    this.find("payload").textContent = content ? JSON.stringify(content, null, 2) : "";
  }

  readDefinition() {
    if (this.form.querySelector("fieldset").disabled) return this.original;
    const form = this.form;
    const values = new FormData(form);
    const get = (name) => String(values.get(name) ?? "").trim();
    let active = get("active");
    if (get("trigger_mode") === "entity") {
      const entity = get("trigger_entity");
      const state = get("trigger_state");
      if (!entityPattern.test(entity) || !state) throw new Error("Choose an entity and enter a state.");
      active = "{{ is_state(" + JSON.stringify(entity) + ", " + JSON.stringify(state) + ") }}";
    }
    if (!active) throw new Error("Enter an active condition.");
    const devices = get("recipient_mode") === "all" ? "all" : values.getAll("recipient");
    if (devices !== "all" && !devices.length) throw new Error("Select at least one recipient.");
    const definition = {
      id: get("id"), name: get("name"), enabled: values.has("enabled"), devices, active,
      max_hours: Number(get("max_hours")), min_update_seconds: Number(get("min_update_seconds")),
      dismissal: get("dismissal"),
    };
    for (const name of ["title", "subtitle", "symbol", "status", "compact", "progress", "timer_start", "timer_end"]) {
      definition[name] = readBound(get(name)) || null;
    }
    for (const name of ["style", "accent"]) {
      const field = form.elements.namedItem(name);
      definition[name] = field.selectedIndex >= 0 && field.value ? field.value : null;
    }
    const direction = get("counts_down");
    definition.counts_down = direction === "true" || (direction !== "false" && readBound(direction));
    definition.rows = Array.from(form.querySelectorAll(".detail-row"), (element) => {
      const row = {};
      for (const name of ["label", "value", "symbol"]) {
        const value = readBound(element.querySelector(`[name="row_${name}"]`).value.trim());
        if (value) row[name] = value;
      }
      if (!row.label || !row.value) throw new Error("Each detail row needs a label and a value.");
      return row;
    });
    return definition;
  }

  async preview(definition) {
    const version = ++this.previewVersion;
    const message = this.find("preview-message");
    message.classList.remove("error");
    try {
      if (!definition && !this.form.reportValidity()) return;
      const draft = definition || this.readDefinition();
      message.textContent = "Rendering preview…";
      const result = await this.request("preview", { definition: draft });
      if (version !== this.previewVersion) return;
      this.renderPreview(result);
      const state = result.active == null ? "Condition unavailable" : result.active ? "Condition matches" : "Condition is false";
      const warnings = result.warnings.map(words);
      message.textContent = [state, draft.enabled ? "" : "Activity disabled", ...warnings].filter(Boolean).join(" · ");
    } catch (error) {
      if (version !== this.previewVersion) return;
      message.textContent = error.message || "Could not render preview.";
      message.classList.add("error");
    }
  }

  async save(remove = false) {
    if (this.mutating || this.find("refresh").disabled || !this.form || this.form.querySelector("fieldset").disabled) return;
    if (remove && (!this.original || !window.confirm("Delete this activity? Its current run will end."))) return;
    if (!remove && !this.form.reportValidity()) return;
    try {
      const definition = remove ? null : this.readDefinition();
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

  onClick(event) {
    const button = event.target.closest("button");
    if (!button) return;
    const { id, dataset } = button;
    if (id === "menu") {
      this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
      return;
    }
    if (this.mutating) return;
    if (id === "refresh") {
      this.refresh();
      return;
    }
    if (id === "preview") {
      this.preview();
      return;
    }
    if (id === "delete") {
      this.save(true);
      return;
    }
    if (id === "add-row" || "removeRow" in dataset) {
      if (id === "add-row") this.find("rows").insertAdjacentHTML("beforeend", this.row());
      else button.closest(".detail-row").remove();
      this.find("add-row").disabled = this.find("rows").children.length >= this.data.max_rows;
      this.markDirty();
      return;
    }
    const draft = id === "new" || "new" in dataset;
    if (!draft && !dataset.open && id !== "close") return;
    if (this.dirty && !window.confirm("Discard your unsaved changes?")) return;
    this.selected = dataset.open || null;
    this.dirty = false;
    this.previewVersion = (this.previewVersion || 0) + 1;
    this.notice();
    this.renderOverview();
    this.renderEditor(this.data.activities.find((item) => item.id === this.selected), draft);
    this.find("editor-title")?.focus();
  }

  onChange(event) {
    if (!this.form?.contains(event.target)) return;
    const { name, value } = event.target;
    if (name === "trigger_mode") {
      for (const field of this.form.querySelectorAll("[data-mode]")) field.hidden = field.dataset.mode !== value;
    }
    if (name === "recipient_mode") this.find("recipients").hidden = value === "all";
  }

  onInput(event) {
    if (!this.form?.contains(event.target)) return;
    const field = this.form.elements.namedItem("id");
    if (event.target.name === "id") this.manualId = true;
    if (event.target.name === "name" && !this.original && !this.manualId) {
      field.value = event.target.value.toLowerCase().replace(/[^a-z0-9]+/g, "_")
        .replace(/^[^a-z]+|_+$/g, "").slice(0, 32);
    }
    this.markDirty();
  }

  markDirty() {
    this.dirty = true;
    this.previewVersion++;
    const message = this.find("preview-message");
    message.textContent = "Render again to see the current draft.";
    message.classList.remove("error");
  }
}

const styles = `
  :host {
    display: block; container-type: inline-size; min-height: 100%; color: var(--primary-text-color, #222b38);
    background: var(--primary-background-color, #f3f6fa);
    --surface: var(--card-background-color, #fff);
    --muted: var(--secondary-text-color, #526175);
    --line: var(--divider-color, #dce4ed);
    --accent: var(--primary-color, #0879aa);
    --error: var(--error-color, #b42318);
    --tint: color-mix(in srgb, var(--accent) 10%, var(--surface));
  }
  *, *::before, *::after { box-sizing: border-box; }
  [hidden] { display: none !important; }
  .toolbar {
    min-height: 56px; padding: 8px 24px; display: none; align-items: center; gap: 12px;
    background: var(--app-header-background-color, var(--surface));
    color: var(--app-header-text-color, inherit); border-bottom: 1px solid var(--line); font-weight: 600;
  }
  :host([narrow]) .toolbar { display: flex; }
  main { max-width: 1360px; margin: auto; padding: clamp(16px, 3vw, 40px); }
  h1, h2, h3, p { margin: 0; overflow-wrap: anywhere; }
  h1 { font-size: clamp(30px, 4vw, 42px); line-height: 1.05; letter-spacing: -.042em; }
  h2 { font-size: 21px; line-height: 1.25; letter-spacing: -.025em; }
  h3 { font-size: 15px; }
  p, small, .muted { color: var(--muted); }
  p { line-height: 1.5; }
  .heading, .editor-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
  .heading p, .editor-heading p { margin-top: 8px; }
  .actions, .form-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  button, a, input, select, textarea, summary { font: inherit; }
  button { cursor: pointer; border: 0; color: inherit; }
  a { color: inherit; text-decoration-color: var(--accent); text-underline-offset: 3px; }
  button:disabled { opacity: .48; cursor: default; }
  button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible,
  summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .primary, .secondary, .danger, .icon-button {
    min-height: 42px; display: inline-flex; align-items: center; justify-content: center;
    gap: 7px; padding: 8px 13px; white-space: nowrap; border-radius: 9px; font-weight: 600;
  }
  .primary { color: white; background: #086688; }
  .primary:hover:not(:disabled) { background: #075874; }
  .secondary, .icon-button, .danger { background: var(--surface); border: 1px solid var(--line); }
  .secondary:hover:not(:disabled), .icon-button:hover:not(:disabled), .danger:hover:not(:disabled) { background: var(--tint); }
  .danger { color: var(--error); }
  .icon-button { min-width: 42px; padding: 5px; }
  ha-icon { --mdc-icon-size: 19px; flex: none; }
  .summary { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin: 24px 0 20px; }
  .summary-card, #library, #workspace { background: var(--surface); border: 1px solid var(--line); border-radius: 15px; min-width: 0; }
  .summary-card { display: flex; align-items: flex-start; gap: 12px; padding: 16px; }
  .summary-icon, .activity-icon, .empty-icon {
    display: grid; place-items: center; flex: none; width: 38px; height: 38px; border-radius: 10px;
    background: var(--tint); color: var(--accent);
  }
  .summary-card span, .summary-card a, .summary-card small { display: block; font-size: 12px; }
  .summary-card span { font-weight: 600; color: var(--muted); }
  .summary-card strong { display: block; font-size: 17px; margin: 4px 0; overflow-wrap: anywhere; }
  .workspace { display: grid; grid-template-columns: minmax(176px, 248px) minmax(0, 1fr); gap: 16px; align-items: start; }
  #library { padding: 14px; }
  .library-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin: 4px 4px 12px; }
  .library-heading h2 { font-size: 16px; }
  .library-heading span { color: var(--muted); }
  .activity {
    display: flex; text-align: left; width: 100%; align-items: center; gap: 10px; padding: 9px 5px;
    border-radius: 9px; background: transparent; margin: 3px 0;
  }
  .activity:hover, .activity[aria-pressed=true] { background: var(--tint); }
  .activity-icon { width: 30px; height: 32px; }
  .activity-label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .activity-label small { display: block; margin-top: 3px; }
  .empty-list { padding: 4px; }
  .empty { display: grid; min-height: 315px; align-content: center; justify-items: center; text-align: center; gap: 12px; padding: 30px; }
  .empty p { max-width: 34ch; }
  .empty-icon { width: 50px; height: 50px; --mdc-icon-size: 26px; }
  .editor-heading { border-bottom: 1px solid var(--line); padding: 16px 20px; }
  .editor-body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(200px, .7fr); }
  fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
  .section, .form-actions { padding: 17px 20px; border-bottom: 1px solid var(--line); }
  .section h3, .section p, details[open] summary { margin-bottom: 12px; }
  .section p { font-size: 13px; }
  .section small { display: block; margin-top: 8px; }
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  label { display: flex; flex-direction: column; gap: 5px; font-weight: 600; font-size: 13px; min-width: 0; }
  input:not([type=checkbox]), select, textarea {
    min-height: 40px; min-width: 0; width: 100%; padding: 8px; border: 1px solid var(--line);
    border-radius: 7px; color: inherit; background: var(--primary-background-color, #f3f6fa);
    font-size: 14px; font-weight: 400;
  }
  textarea { resize: vertical; }
  .check { flex-direction: row; align-items: center; min-height: 36px; gap: 7px; }
  .check input { accent-color: var(--accent); }
  .check small { margin: 0; font-weight: 400; }
  .recipients, [data-mode], #add-row { margin-top: 10px; }
  #recipients { margin-top: 4px; }
  details summary { cursor: pointer; font-weight: 600; }
  .detail-row {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)) auto; align-items: end;
    gap: 7px; margin-top: 10px;
  }
  .form-actions { border: 0; }
  .form-actions:empty, #notice:empty { display: none; }
  .preview-column { border-left: 1px solid var(--line); padding: 16px; min-width: 0; }
  .preview-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
  #preview-message { margin-top: 8px; font-size: 12px; }
  #rendered-fields { margin-top: 12px; font-size: 12px; }
  #payload { white-space: pre-wrap; overflow-wrap: anywhere; color: var(--muted); }
  .phone {
    border: 1px solid #485b7b; background: radial-gradient(ellipse at 75% 4%, #577ab5, transparent 56%),
      linear-gradient(145deg, #1d2b45, #121b2c 75%);
    border-radius: 24px; min-height: 228px; padding: 11px 10px; color: #f5f8ff;
  }
  .phone-cutout { width: 34%; max-width: 85px; height: 17px; border-radius: 25px; margin: 0 auto; background: #0e1420; }
  .phone-screen { padding-top: 23px; }
  .live-card { border: 1px solid #8494ad66; border-radius: 16px; background: #13223be8; padding: 11px; }
  .live-top, .live-row, .progress-label, .island-preview, .delivery div {
    display: flex; justify-content: space-between; align-items: start; gap: 8px; overflow-wrap: anywhere;
  }
  .live-top { margin-bottom: 7px; }
  .live-top span { display: inline-flex; align-items: center; gap: 5px; min-width: 0; }
  .live-top, .live-subtitle, .live-row, .progress-label, .island-preview { color: #d3ddf0; font-size: 11px; }
  .live-top strong, .live-top ha-icon, .progress-label strong, .island-preview strong { color: var(--preview-accent); }
  .live-title { font-size: 15px; overflow-wrap: anywhere; }
  .live-subtitle { margin-top: 4px; overflow-wrap: anywhere; }
  .progress-label, .live-row { margin-top: 8px; }
  progress { width: 100%; height: 6px; accent-color: var(--preview-accent); }
  .island-preview { margin-top: 10px; }
  .island-preview strong { background: #0b1120; padding: 3px 8px; border-radius: 20px; }
  .delivery { padding-top: 14px; margin-top: 16px; border-top: 1px solid var(--line); }
  .delivery div, .status-text { font-size: 13px; margin-top: 5px; }
  #notice { margin-top: 12px; color: var(--muted); }
  .error, #notice.error { color: var(--error); overflow-wrap: anywhere; }
  @container (max-width: 940px) {
    .editor-body { grid-template-columns: minmax(0, 1fr); }
    .preview-column { border-left: 0; border-top: 1px solid var(--line); }
    .phone { max-width: 350px; }
  }
  @container (max-width: 720px) {
    .workspace { grid-template-columns: 1fr; }
    .summary { gap: 6px; }
    .summary-card { display: block; padding: 10px; }
    .summary-icon { margin-bottom: 8px; width: 30px; height: 30px; }
    .summary-card strong { font-size: 14px; }
    .heading { align-items: flex-start; flex-direction: column; }
    .toolbar { padding-inline: 12px; }
  }
  @container (max-width: 420px) {
    .grid { grid-template-columns: 1fr; }
    .detail-row { grid-template-columns: minmax(0, 1fr) auto; border-top: 1px solid var(--line); padding-top: 8px; }
    .detail-row label { grid-column: 1; }
    .detail-row button { grid-column: 2; grid-row: 3; }
  }
`;

if (!customElements.get("home-live-activities")) {
  customElements.define("home-live-activities", HomeLiveActivities);
}
