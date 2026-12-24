const DOMAIN = "home_live_activities";
const COMMAND = DOMAIN + "/dashboard/";
const INTEGRATION = "/config/integrations/integration/" + DOMAIN;
const triggerPattern = /^\{\{ is_state\(("[^"]*"), ("(?:[^"\\]|\\.)*")\) \}\}$/;
const entityPattern = /^[a-z0-9_]+\.[a-z0-9_]+$/;
const isTemplate = (value) => typeof value === "string" && (value.includes("{{") || value.includes("{%"));

// Visual conditions compile to the existing Jinja contract. Never evaluate templates in the browser.
const conditionKinds = [["state", "Entity state"], ["number", "Numeric state"], ["template", "Template"], ["group", "Condition group"]];
const newCondition = (type = "state") => type === "group" ? { type, match: "all", rules: [newCondition()] }
  : type === "template" ? { type, expression: "" } : { type, entity: "", operator: type === "number" ? ">" : "is", value: "" };

// Split only at the top level, respecting quoted strings, calls, lists and dictionaries.
function conditionParts(text, separator) {
  let depth = 0, quote = "", escaped = false, start = 0;
  const parts = [];
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (quote) {
      if (escaped) escaped = false;
      else if (char === "\\") escaped = true;
      else if (char === quote) quote = "";
    } else if (char === '"' || char === "'") quote = char;
    else if ("([{".includes(char)) depth++;
    else if (")]}".includes(char)) depth--;
    else if (!depth && text.startsWith(separator, i)) {
      parts.push(text.slice(start, i).trim());
      start = i + separator.length;
      i = start - 1;
    }
    if (depth < 0) return null;
  }
  return quote || depth ? null : [...parts, text.slice(start).trim()];
}

function conditionString(text) {
  if (text.startsWith('"')) return JSON.parse(text);
  if (!/^'(?:[^'\\]|\\[\\'"nrt])*'$/.test(text)) throw new Error("Unsupported string");
  return text.slice(1, -1).replace(/\\([\\'"nrt])/g, (_, char) => ({ n: "\n", r: "\r", t: "\t" }[char] ?? char));
}

function parseCondition(value, depth = 0) {
  if (depth > 12 || typeof value !== "string") return null;
  let text = value.trim();
  if (!text.startsWith("{{") || !text.endsWith("}}") || text.startsWith("{{-") || text.endsWith("-}}") || /\{[%#]/.test(text)) return null;
  text = text.slice(2, -2).trim();
  // Remove only parentheses enclosing the entire expression.
  while (text.startsWith("(") && text.endsWith(")") && conditionParts(text.slice(1, -1), " or ")) text = text.slice(1, -1).trim();
  if (!text || text.includes("{{") || text.includes("}}")) return null;
  const literal = `("(?:[^"\\\\]|\\\\.)*"|'(?:[^'\\\\]|\\\\.)*')`;
  try {
    // Numeric checks include a guard so unavailable/unknown never becomes a false zero.
    const numeric = new RegExp(`^is_number\\(states\\(${literal}\\)\\) and \\(states\\(${literal}\\) \\| float\\(0\\)\\) (>|<|>=|<=) (-?\\d+(?:\\.\\d+)?(?:e[+-]?\\d+)?)$`, "i").exec(text);
    if (numeric && conditionString(numeric[1]) === conditionString(numeric[2])) return {
      type: "number", entity: conditionString(numeric[1]), operator: numeric[3], value: numeric[4],
    };
    for (const [separator, match] of [[" or ", "any"], [" and ", "all"]]) {
      const parts = conditionParts(text, separator);
      if (!parts) return null;
      if (parts.length > 1) {
        const rules = parts.map((part) => parseCondition(`{{ ${part} }}`, depth + 1));
        return rules.every(Boolean) ? { type: "group", match, rules } : null;
      }
    }
    const state = new RegExp(`^(not )?is_state\\(${literal},\\s*${literal}\\)$`).exec(text);
    if (state) return { type: "state", entity: conditionString(state[2]), operator: state[1] ? "is_not" : "is", value: conditionString(state[3]) };
    const member = new RegExp(`^states\\(${literal}\\) in \\[(.*)\\]$`).exec(text);
    if (member) {
      const values = conditionParts(member[2], ",");
      if (values?.length && values.every(Boolean)) return { type: "group", match: "any", rules: values.map((item) => ({
        type: "state", entity: conditionString(member[1]), operator: "is", value: conditionString(item),
      })) };
    }
    // An expression we cannot simplify remains an editable template condition, verbatim.
    return { type: "template", expression: text };
  } catch { return null; }
}

function conditionExpression(rule) {
  if (rule.type === "group") {
    const parts = rule.rules.map(conditionExpression);
    if (!parts.length || parts.some((part) => !part)) return "";
    return `(${parts.map((part) => `(${part})`).join(rule.match === "any" ? " or " : " and ")})`;
  }
  if (rule.type === "template") {
    const expression = rule.expression.trim();
    return expression && !/\{[{%]|[%}]\}/.test(expression) && conditionParts(expression, " or ") ? expression : "";
  }
  if (!entityPattern.test(rule.entity) || rule.value === "") return "";
  const entity = JSON.stringify(rule.entity);
  if (rule.type === "number") {
    if (!/^(>|<|>=|<=)$/.test(rule.operator) || !Number.isFinite(Number(rule.value))) return "";
    return `is_number(states(${entity})) and (states(${entity}) | float(0)) ${rule.operator} ${Number(rule.value)}`;
  }
  return `${rule.operator === "is_not" ? "not " : ""}is_state(${entity}, ${JSON.stringify(rule.value)})`;
}

function conditionTemplate(rule) {
  const expression = conditionExpression(rule);
  return expression ? `{{ ${expression} }}` : "";
}

function conditionSummary(rule) {
  if (rule.type === "group") return `${rule.match === "any" ? "Any" : "All"} of ${plural(rule.rules.length, "condition")}`;
  if (rule.type === "template") return "Template condition";
  return `${rule.entity || "Choose an entity"} ${rule.type === "number" ? rule.operator : rule.operator === "is_not" ? "is not" : "is"} ${rule.value || "…"}`;
}
// Colours for the preview only. The app draws its own system colours.
const swatches = {
  blue: "#74b4ff", teal: "#60e0d1", green: "#99e187", yellow: "#f5df7f", orange: "#ffbe7b",
  red: "#ffa3a0", pink: "#ffa8d2", purple: "#d0b2ff", indigo: "#adbaff", gray: "#bcc5d4",
  brown: "#d2ad8a", black: "#5b6475", white: "#f5f8ff", primary: "#f5f8ff", secondary: "#b8c4d9",
};
// Fallback for older integrations and demo data. Kept in sync with core.view.PRESENTATION.
const presentationPolicy = Object.freeze({ max_height: 160, lock_padding: 14, expanded_insets: 35, max_blocks: 8, densities: 3, small_width: 152, small_height: 70 });
// Layouts tried in order, as ActivityCard.layouts on the phone: tight text tries 28 pt tile pictures before 14 pt ones.
const previewLayouts = Object.freeze([[0, false], [1, false], [2, true], [2, false]]);
const layoutNames = ["Comfortable", "Compact", "Tight", "Tightest"];
const blockNames = {
  header: "Header", text: "Text", progress: "Progress", timer: "Timer", rows: "Detail rows",
  tiles: "Tiles", buttons: "Buttons", columns: "Columns", divider: "Divider",
};
const editFieldNames = {
  name: "Name", devices: "Who gets it", active: "When it runs", accent: "Accent colour", url: "Open when tapped",
  actions: "Button actions", min_update_seconds: "Update interval", max_hours: "Maximum duration", dismissal: "Dismissal",
  alerts: "Alerts", stale_minutes: "Out-of-date marker", restart_at_limit: "Restart at the time limit",
  fallback_notification: "Fallback notification",
};

// What the Apple Watch and CarPlay card shows. ActivityView.small in ActivityPresentation.swift uses the same rules.
function smallSummary(content) {
  const blocks = (content?.blocks || []).flatMap((block) => (block.type === "columns" ? block.items : [block]));
  const first = (type) => blocks.find((block) => block.type === type);
  const header = first("header"), text = first("text"), progress = first("progress"), timer = first("timer");
  const row = first("rows")?.items[0], tile = first("tiles")?.items[0];
  const title = header?.title ?? text?.text ?? "Home Assistant";
  const detail = header?.subtitle ?? (header?.title != null ? text?.text : undefined)
    ?? (row && `${row.label} ${row.value}`) ?? (tile && [tile.title, tile.subtitle].filter(Boolean).join(" · "));
  return { symbol: header?.symbol, title, status: header?.status, progress, timer,
    detail: progress || timer ? undefined : detail, color: header?.color };
}

function changedPaths(before, after, path = [], out = []) {
  if (out.length >= 6 || JSON.stringify(before) === JSON.stringify(after)) return out;
  if (before && after && typeof before === "object" && typeof after === "object" && Array.isArray(before) === Array.isArray(after)) {
    for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) changedPaths(before[key], after[key], [...path, key], out);
  } else out.push(path);
  return out;
}

function blockTitle(block, index) {
  return `${blockNames[block?.type] || words(block?.type || "block")} (block ${index + 1})`;
}

// One line for the edit-history list: what an edit changed, and the new value when it is short.
function describeDraftEdit(before, after) {
  if (!before) return { title: "Opened the activity", detail: "" };
  if (after.jsonBufferDirty && after.jsonBuffer !== before.jsonBuffer) return { title: "Edited JSON", detail: "Not applied yet" };
  const a = before.draft || {}, b = after.draft || {};
  const draftChanged = JSON.stringify(a) !== JSON.stringify(b);
  if (before.jsonBufferDirty && !after.jsonBufferDirty) return { title: draftChanged ? "Applied JSON" : "Discarded JSON edits", detail: "" };
  const from = a.blocks || [], to = b.blocks || [];
  const differs = (index) => JSON.stringify(from[index]) !== JSON.stringify(to[index]);
  if (to.length !== from.length) {
    let index = 0;
    while (index < Math.min(from.length, to.length) && !differs(index)) index += 1;
    const added = to.length > from.length;
    const block = added ? to[index] : from[index];
    return { title: `${added ? "Added" : "Removed"} ${blockNames[block?.type] || "a"} block`, detail: `Position ${index + 1}` };
  }
  const sorted = (blocks) => blocks.map((block) => JSON.stringify(block)).sort().join("\n");
  if (from.length && sorted(from) === sorted(to) && from.some((_, index) => differs(index))) return { title: "Reordered blocks", detail: "" };
  const paths = changedPaths(a, b);
  if (!paths.length) return { title: "Edited a visibility condition", detail: "" };
  const [first] = paths;
  if (first[0] === "enabled" && paths.length === 1) return { title: b.enabled === false ? "Disabled the activity" : "Enabled the activity", detail: "" };
  let label = editFieldNames[first[0]] || words(first[0]);
  if (first[0] === "blocks" && first.length > 1) {
    const field = first.slice(2).filter((key) => !/^\d+$/.test(key)).pop();
    label = blockTitle(to[Number(first[1])], Number(first[1])) + (field ? ` · ${words(field)}` : "");
  }
  const areas = new Set(paths.map((path) => path.slice(0, path[0] === "blocks" ? 2 : 1).join("."))).size;
  let value = first.reduce((node, key) => node?.[key], b);
  value = value === undefined ? "Removed" : typeof value === "object" ? "" : String(value);
  return { title: `Changed ${label}${areas > 1 ? ` and ${areas - 1} more` : ""}`, detail: value.length > 60 ? `${value.slice(0, 57)}…` : value };
}

function historyTime(at, now = Date.now()) {
  const seconds = Math.max(0, Math.round((now - at) / 1000));
  if (seconds < 45) return "Just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  return new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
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
  // A dashboard test the phone has not shown yet; another start would only spend its push-to-start budget.
  start_pending: "Its previous test hasn’t appeared yet, so it wasn’t sent again",
};
const deliveryGuidance = {
  scheduled: ["Requested by Home Assistant", "Waiting for a provider attempt. Refresh to check progress."],
  accepted_by_provider: ["Accepted by push provider", "Acceptance does not confirm display. In test mode requests are only recorded; Apple delivery is best effort."],
  awaiting_update_token: ["Waiting for the iPhone’s update token", "The phone has not supplied an update token. Check recent events for the provider result. Open the app to sync; avoid repeated tests. iOS may delay or decline remote starts."],
  awaiting_push_to_start_token: ["Waiting for the iPhone’s start token", "Open the iPhone app, check Live Activities permission, and register or sync this phone."],
  start_unconfirmed: ["Start outcome uncertain", "The start may have reached Apple. Open the app to sync and wait; another start could create a duplicate or use the iOS remote-start budget."],
  observed_on_device: ["Observed by the iPhone app", "The app reported this activity. This is separate from checking what is visible on the Lock Screen."],
  provider_not_configured: ["Push provider not connected", "Open Integration → Configure to connect the provider."],
  environment_mismatch: ["App and provider environments differ", "Use production for TestFlight or development for an Xcode Debug build. Check the provider configuration."],
  live_activities_disabled: ["Live Activities are off", "Enable Live Activities in this app’s iPhone Settings, then open the app to sync."],
  not_supported_by_app: ["App update needed", "Install an app build that supports this layout, then register the phone again."],
  push_to_start_token_rejected: ["Start token rejected", "Open the iPhone app to sync a current token before trying again."],
  update_token_rejected: ["Update token rejected", "Open the iPhone app to reconcile this activity. An ended activity may no longer accept updates."],
  retry_scheduled: ["Retry scheduled", "Home Assistant will retry within the delivery window. Check provider health; avoid starting another test."],
  apns_rejected: ["Apple rejected the request", "Check provider diagnostics and the app’s push environment. This request does not confirm phone delivery."],
  delivery_failed: ["Delivery request failed", "Check provider health and redacted diagnostics before trying again."],
  ending: ["End requested", "Home Assistant is trying to end the activity. The phone has not necessarily applied the end yet."],
  ended: ["Lifecycle ended", "No further updates will be sent for this lifecycle."],
  ended_on_device: ["End reported by the iPhone", "The app reported that this activity ended."],
  dismissed_on_device: ["Dismissal reported by the iPhone", "If the activity is still eligible, use Show again in the iPhone app."],
  start_window_closed: ["Start window expired", "The start was not completed before its deadline. Check phone readiness before the next run."],
  expired_without_update_token: ["Expired without an update token", "The phone never supplied an update token before expiry. Open the app and check its permissions and connectivity."],
  device_removed: ["Phone registration removed", "Register the phone again if it should receive future activities."],
  update_held: ["Update waiting for its interval", "Home Assistant is limiting update frequency. The latest content will be sent when eligible."],
  start_pending: ["Previous test still unconfirmed", "No new start was sent. Open the app to sync and allow the previous test to finish; repeated starts can exhaust the iOS budget."],
};

function deliveryInfo(state) {
  return deliveryGuidance[state] || [words(state || "unknown"), "Refresh for current evidence. Check provider health and the phone’s app status if this persists."];
}

function displayTime(value) {
  const date = new Date(value);
  return value && Number.isFinite(date.getTime()) ? date.toLocaleString() : "Not recorded";
}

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
// changes HA states, or enters a save request. Sending the selected preview is explicit.
// Reject shapes that cannot be safely edited; the server remains the full schema validator.
function checkDesignShape(value) {
  const object = (item) => item && typeof item === "object" && !Array.isArray(item);
  if (!object(value)) throw new Error("The JSON must contain an activity definition object.");
  const block = (item, depth = 0) => {
    if (isTemplate(item)) return;
    if (depth > 4 || !object(item) || !Object.hasOwn(blockNames, item.type)) throw new Error("Each block needs a supported type.");
    if (["rows", "tiles", "buttons", "columns"].includes(item.type)) {
      if (!Array.isArray(item.items) && !isTemplate(item.items)) throw new Error("Block items must be a list or template.");
      if (Array.isArray(item.items)) for (const child of item.items) {
        if (item.type === "columns") block(child, depth + 1);
        else if (!object(child)) throw new Error("Block items must be objects.");
      }
    }
  };
  if (!Array.isArray(value.blocks) && !isTemplate(value.blocks)) throw new Error("Blocks must be a list or template.");
  if (Array.isArray(value.blocks)) value.blocks.forEach((item) => block(item));
  if (value.actions != null && (!object(value.actions) || Object.values(value.actions).some((item) => !object(item)))) throw new Error("Actions must map button IDs to objects.");
  if (value.compact != null && !object(value.compact)) throw new Error("Dynamic Island settings must be an object.");
  if (value.calendars != null && (!Array.isArray(value.calendars) || value.calendars.some((item) => !object(item)))) throw new Error("Calendars must be a list of objects.");
  return value;
}

// The same Saubermacher artwork bundled by the iOS app; paths remain valid on the wire.
const binArtwork = [
  { name: "Bio waste", source: "/local/waste/bio.png", asset: "/api/home_live_activities/assets/bin-images/bio.png", pattern: /bio|organic|brown.?bin|rjav/ },
  { name: "Other waste", source: "/local/waste/other-waste.png", asset: "/api/home_live_activities/assets/bin-images/other-waste.png", pattern: /residual|other.?waste|restmull|ostanek|mesani.?komunalni|black.?bin|crn/ },
  { name: "Paper", source: "/local/waste/paper.png", asset: "/api/home_live_activities/assets/bin-images/paper.png", pattern: /paper|papir|green.?bin|zelen/ },
  { name: "Mixed packaging", source: "/local/waste/packaging.png", asset: "/api/home_live_activities/assets/bin-images/packaging.png", pattern: /packag|embalaz|plastic|yellow.?bin|rumen/ },
];
function demoBinImage(item) {
  const text = `${item.label || item.title || ""} ${item.entity_id || ""}`.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  return binArtwork.find((art) => art.pattern.test(text))?.source;
}
function binArtworkField(path, value) {
  return `<div class="bin-art-options" role="group" aria-label="Bin artwork">${binArtwork.map((art) => `<button type="button" class="bin-art-choice" data-action="bin-art" data-path="${path}" data-value="${art.source}" aria-label="Use ${art.name} image" title="${art.name}" aria-pressed="${value === art.source}"><img src="${art.asset}" alt=""><span>${art.name}</span></button>`).join("")}</div>`;
}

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
    if (typeof raw === "string") return { type: "text", text: "Template-generated block", style: "caption" };
    if (raw.visible === false) return null;
    const result = object(raw);
    if (raw.type === "progress" && !isTemplate(raw.value)) result.value = Math.max(0, Math.min(1, Number(raw.value || 0) / 100));
    if (raw.type === "columns") result.items = (Array.isArray(raw.items) ? raw.items : []).map(block).filter(Boolean);
    else if (["tiles", "rows", "buttons"].includes(raw.type)) {
      if (Array.isArray(raw.items)) result.items = raw.items.filter((item) => item.visible !== false).map((item) => {
        const rendered = object(item);
        if (raw.type === "tiles" && !rendered.image) rendered.image = demoBinImage(item);
        return rendered;
      });
      else if (raw.type === "tiles") result.items = (definition.calendars || []).slice(0, 4).map((calendar) => ({
        title: calendar.label || "Collection", subtitle: "Tomorrow · 06:00", symbol: calendar.symbol || "trash.fill",
        color: calendar.color || "orange", image: isTemplate(calendar.image) ? demoBinImage(calendar) : calendar.image || demoBinImage(calendar),
      }));
      else if (raw.type === "buttons") result.items = Object.keys(definition.actions || {}).slice(0, 3)
        .map((id) => ({ id, label: words(id), symbol: "checkmark" }));
      else result.items = [{ label: "Progress", value: "68%" }, { label: "Time left", value: `${minutes} min` }];
    }
    return result;
  };
  const sources = Array.isArray(definition.blocks) ? definition.blocks : [
    { type: "header", title: definition.name || "Demo activity", status },
    { type: "progress", value: 68, text: "68%" }, { type: "timer", end, label: "Time left" },
  ];
  const rendered = sources.map((raw, index) => ({ block: block(raw), path: Array.isArray(definition.blocks) ? `blocks.${index}` : null })).filter((item) => item.block);
  return { block_paths: rendered.map((item) => item.path), content: { accent: sample(definition.accent || "blue", "accent"),
    url: sample(definition.url, "url"), blocks: rendered.map((item) => item.block),
    compact: object(definition.compact) } };
}

// Fields that can name an entity: an entity ID, "@entity", a template or JSON that mentions some.
const entityFields = [
  "#editor input[data-path]:not([type=checkbox]):not([type=number]):not([data-path=name]):not([data-path=id])",
  "#editor textarea[data-path]", "#editor textarea[data-json]", "#editor input[data-condition-field=entity]",
  "#editor textarea[data-condition-template]", "#editor input[data-action-target]", "#preset-form input[list]",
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
  return swatchPicker(path, value, label);
}
function colourName(value) {
  return !value ? "Default" : isTemplate(value) || String(value).startsWith("@") ? "Template" : String(value).startsWith("#") ? value.toUpperCase() : words(value);
}
// Swatches and a native custom picker, while retaining named colours, entity bindings and Jinja.
function swatchPicker(path, value, label) {
  const current = typeof value === "string" ? value : "";
  const colours = [...palette, "brown", "black", "white"];
  const custom = current && !colours.includes(current) ? boundValue(current) : "";
  return `<div class="field swatch-field"><div class="colour-heading"><span class="field-label">${label}</span><span class="colour-value">${esc(colourName(current))}</span></div>
    <div class="swatches" role="group" aria-label="${label}">
      <button type="button" class="swatch swatch-default" data-action="swatch" data-path="${path}" data-value="" aria-label="Default ${label.toLowerCase()}" title="Default" aria-pressed="${!current}"><span aria-hidden="true">∅</span></button>
      ${colours.map((color) => `<button type="button" class="swatch" data-action="swatch" data-path="${path}" data-value="${color}" style="--dot:${swatches[color]}" aria-label="${words(color)}" title="${words(color)}" aria-pressed="${color === current}"></button>`).join("")}
      <label class="native-colour" title="Choose a custom colour"><input type="color" data-native-color="${path}" value="${dotColor(current) || swatches.blue}" aria-label="Choose custom ${label.toLowerCase()}"><span aria-hidden="true">${icon("eyedropper")}</span></label>
    </div>
    <details class="colour-custom" ${custom ? "open" : ""}><summary>Custom value or template</summary>
      <input class="swatch-custom" data-path="${path}" data-bound data-color value="${esc(custom)}" list="colors" placeholder="#RRGGBB, named colour or template" spellcheck="false" aria-label="Custom ${label.toLowerCase()}"></details></div>`;
}

// A row of mutually exclusive choices, drawn as an iOS-style segmented control.
function segmented(name, options, value, label) {
  return `<div class="segmented" role="radiogroup" aria-label="${label}">${options.map(([key, text, symbol]) => `
    <label><input type="radio" name="${name}" value="${key}" ${key === value ? "checked" : ""}><span>${symbol ? icon(symbol) : ""}${text}</span></label>`).join("")}</div>`;
}

function symbolField(path, value) {
  return field(path, "SF Symbol", value, 'placeholder="house.fill" spellcheck="false" class="mono"');
}

function clean(value, path = "") {
  if (Array.isArray(value)) return value.map((item, index) => clean(item, `${path}.${index}`));
  if (value && typeof value === "object") {
    const result = {};
    const actionValues = /^actions\.[^.]+\.(data|set)(\.|$)/.test(path);
    for (const [key, item] of Object.entries(value)) {
      if (item === undefined || (!actionValues && (item === "" || item === null))) continue;
      Object.defineProperty(result, key, { value: clean(item, path ? `${path}.${key}` : key), enumerable: true, writable: true, configurable: true });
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

  disconnectedCallback() {
    this.previewObserver?.disconnect();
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
        <dialog id="phones" aria-labelledby="phones-title" aria-describedby="phones-help">
          <header class="phones-heading"><h2 id="phones-title">Manage phones</h2>
            <button type="button" class="icon-button" id="close-phones" aria-label="Close phone management" autofocus>${icon("close")}</button>
          </header>
          <div id="phones-notice" role="status"></div>
          <div id="phones-content"></div>
        </dialog>
        <datalist id="entities"></datalist>
        <datalist id="bindings"></datalist>
        <datalist id="colors"></datalist>
      </main>`;
    this.shadowRoot.addEventListener("click", (event) => this.onClick(event));
    this.shadowRoot.addEventListener("change", (event) => this.historyInput(event, () => this.onChange(event)));
    this.shadowRoot.addEventListener("input", (event) => this.historyInput(event, () => this.onInput(event)));
    this.shadowRoot.addEventListener("keydown", (event) => this.historyShortcut(event));
    this.shadowRoot.addEventListener("error", (event) => {
      if (event.target.matches?.("img.pv-image")) this.previewImageError(event.target);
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
    const designerNotice = this.find("designer-notice");
    if (designerNotice) { designerNotice.textContent = message; designerNotice.classList.toggle("error", error); }

    for (const id of ["notice", "phones-notice"]) {
      this.find(id).textContent = message;
      this.find(id).classList.toggle("error", error);
    }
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
        <div><span>Phones</span><strong>${devices.length} registered</strong><small>${ready.length} pass phone checks · ${notifyReady} notification ready</small></div>
        <button class="summary-link" id="manage-phones" aria-haspopup="dialog">Manage phones ${icon("arrow-right")}</button>
      </section>
      <section class="summary-card">
        <div class="summary-icon">${icon("cloud-upload-outline")}</div>
        <div><span>Push provider</span><strong>${esc(provider.label)}</strong><small>${esc(provider.note)}</small></div>
          <div class="summary-links">
            <a class="summary-link" href="${INTEGRATION}">Integration ${icon("arrow-right")}</a>
            ${provider_addon ? `<a class="summary-link" href="/config/app/${encodeURIComponent(provider_addon)}/config">Add-on ${icon("arrow-right")}</a>` : ""}
          </div>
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

  phoneReadiness(device) {
    return [
      { title: "Layout support", done: Boolean(device.supports_custom), detail: "Update the iPhone app, then register it again." },
      { title: "Live Activities permission", done: Boolean(device.activities_enabled), detail: "Enable Live Activities in this app’s iPhone Settings, then open the app to sync." },
      { title: "Start token", done: Boolean(device.token_ready), detail: "Open the iPhone app and register or sync this phone." },
      { title: "Push environment", done: Boolean(this.data.provider_environment) && device.environment === this.data.provider_environment,
        detail: "Match the provider to the app: production for TestFlight, development for an Xcode Debug build. Open Integration → Configure." },
    ];
  }

  // Keep readiness available after setup; these checks do not prove delivery.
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
      { done: this.data.devices.length > 0, title: "Register an iPhone",
        detail: "In the iPhone app, sign in to this server and select Register this iPhone.",
        action: this.data.devices.length ? `<button type="button" class="setup-link" data-manage-phones>Manage phones ${icon("arrow-right")}</button>` : "" },
      ...[0, 1, 2, 3].map((index) => ({
        done: this.data.devices.length > 0 && this.data.devices.every((device) => this.phoneReadiness(device)[index].done),
        title: ["Every phone supports the layout", "Live Activities allowed on every phone", "Every phone has a start token", "App and provider environments match"][index],
        detail: this.data.devices.length ? `${readyPhones} of ${this.data.devices.length} phones ready to request delivery. Manage phones explains each failed check.` : "Register a phone to check this.",
        action: this.data.devices.length ? `<button type="button" class="setup-link" data-manage-phones>Manage phones ${icon("arrow-right")}</button>` : "",
      })),
      { done: this.data.activities.length > 0, title: "Create an activity",
        detail: "Start from a preset, then send the preview to your phone to try it.",
        action: `<button type="button" class="setup-link" data-new>New activity ${icon("arrow-right")}</button>` },
    ];
    const done = steps.filter((step) => step.done).length;
    const setup = this.find("setup");
    const expanded = setup.querySelector?.("details")?.open ?? done !== steps.length;
    setup.hidden = false;
    setup.innerHTML = `
      <details ${expanded ? "open" : ""}><summary class="setup-head"><h2 id="setup-title">Delivery readiness</h2><span>${done} of ${steps.length} checks passed ${icon("chevron-down")}</span></summary>
      <p class="muted">Readiness allows a delivery request; it does not confirm an activity appeared. Phone checks reflect the app’s last sync.</p>
      <ol>${steps.map((step) => `
        <li class="${step.done ? "done" : "todo"}">
          <span class="setup-mark" aria-hidden="true">${icon(step.done ? "check-circle" : "circle-outline")}</span>
          <div><strong>${step.title}</strong><span class="visually-hidden">${step.done ? "Done" : "To do"}</span>
            ${step.done ? "" : `<small>${step.detail}</small>`}</div>
          ${step.done ? "" : step.action}
        </li>`).join("")}</ol></details>`;
  }

  renderPhones() {
    const devices = this.data.devices;
    this.find("phones-content").innerHTML = `
      <div class="phones-body"><p id="phones-help" class="muted phones-help">Rename phones, or send a test notification or Live Activity. Leave a name empty to use the app’s name. Automations can use each phone’s notify action in place of the Companion app’s <code>notify.mobile_app_…</code>.</p>
      ${devices.length ? devices.map((device) => `
        <article class="phone-row">
          <div class="phone-meta">
            <strong>${esc(device.name)}</strong>
            <small>${esc(device.owner || "Unknown user")} · iOS ${esc(device.os_version)}${device.renamed ? " · App name: " + esc(device.app_name) : ""}</small>
            <small>${esc(this.phoneStatus(device))} · Notifications: ${esc(this.notificationStatus(device))}</small>
            <details class="phone-readiness"><summary>Delivery checks</summary>
              <p class="muted">Last app sync: ${esc(displayTime(device.updated_at))}. Open the iPhone app to refresh permissions and tokens.</p>
              <ul>${this.phoneReadiness(device).map((check) => `<li><strong>${check.done ? "Passed" : "Needs attention"}: ${esc(check.title)}</strong>${check.done ? "" : `<p>${esc(check.detail)}</p>`}</li>`).join("")}</ul>
              <a href="${INTEGRATION}">Open integration settings</a>
            </details>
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
    this.closeDesigner(false);
    this.jsonBuffer = null;
    this.jsonBufferDirty = false;
    const workspace = this.find("workspace");
    clearTimeout(this.previewTimer);
    this.previewObserver?.disconnect();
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
    this.conditionEditors = new Map();
    this.readonly = item?.source === "yaml";
    this.original = item?.definition ?? null;
    this.isNew = !item;
    this.dirty = Boolean(draft);
    this.manualId = Boolean(draft?.id);
    this.jsonErrors = new Set();
    this.invalidFields = new Map();
    this.forceOpen = new Set();
    this.editHistory = null;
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
      ${this.historyControls()}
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
          <div class="preview-options">
            <label>Surface<select id="preview-surface"><option value="lock">Lock Screen</option><option value="expanded">Expanded Island</option><option value="small">Apple Watch and CarPlay</option></select></label>
            <label>Card width<select id="preview-width"><option value="320">320 pt</option><option value="371" selected>371 pt</option><option value="408">408 pt</option></select></label>
            <label>Text<select id="preview-text"><option value="normal">Default</option><option value="large">Large · XXXL</option></select></label>
          </div>
          <div id="phone"></div>
          <p id="preview-fit" class="preview-message" role="status"></p>
          <div id="preview-guidance" class="preview-guidance" hidden></div>
          <p class="preview-message preview-help">Same server-rendered layout as the phone. iOS fonts, symbols and system sizing can differ. Requires the app’s adaptive layout update.</p>
          <ul id="warnings" class="warnings"></ul>
          ${item ? `<div class="test-run">
            <button type="button" class="secondary" id="test-run">${icon("cellphone-arrow-down")} Send live preview to my phone</button>
            <p id="test-run-note" class="test-run-note" role="status"></p>
          </div>` : ""}
          <details class="designer-launch"><summary>${icon("pencil-ruler")} Advanced customization</summary>
            <div class="designer-entry"><div><strong>Visual layout designer</strong><small>Arrange blocks on the canvas. JSON, conditions and actions stay editable.</small></div><button type="button" class="secondary" id="open-designer">Open designer</button></div></details>
          <details id="rendered-fields" hidden>
            <summary>Rendered view</summary>
            <pre id="payload"></pre>
          </details>
          ${item ? this.delivery(item) : ""}
        </aside>
      </div>`;
    this.renderFields();
    this.resetHistory();
    this.renderPreview();
    this.updateSaveState();
    this.preview();
  }

  newBlockItem(type) {
    if (type === "buttons") {
      const taken = new Set([...this.buttonIds(), ...Object.keys(this.draft.actions || {})]);
      let id = "button";
      for (let index = 2; taken.has(id); index++) id = `button_${index}`;
      return { id, label: "New button" };
    }
    if (type === "tiles") return { title: "New tile", symbol: "square.fill" };
    if (type === "columns") return { type: "text", text: "New text" };
    return { label: "Detail", value: "Value" };
  }

  newBlock(type) {
    const block = { type };
    if (type === "header") Object.assign(block, { title: this.draft.name || "Activity", symbol: "house.fill" });
    if (type === "text") block.text = "New text";
    if (type === "progress") block.value = 50;
    if (type === "timer") block.end = new Date(Date.now() + 300000).toISOString();
    if (type in itemFields) block.items = [this.newBlockItem(type)];
    if (type === "columns") block.items = [this.newBlockItem(type), this.newBlockItem(type)];
    return block;
  }

  previewImageError(image) {
    const fallback = image.dataset.builtinSrc;
    if (fallback && image.getAttribute("src") !== fallback) {
      image.hidden = false;
      image.src = fallback;
    } else image.hidden = true;
    this.fitPreview();
  }

  historyControls() {
    return `<div class="draft-history" role="group" aria-label="Draft edit history"><button type="button" class="secondary" data-edit-history="undo" disabled title="Undo draft edit (⌘/Ctrl Z)">${icon("undo")} Undo</button><button type="button" class="secondary" data-edit-history="redo" disabled title="Redo draft edit (⌘/Ctrl Shift Z)">${icon("redo")} Redo</button><button type="button" class="secondary" data-edit-history="list" disabled title="Show the edit history">${icon("history")} History</button><small>Unsaved draft only</small></div>`;
  }

  historyInput(event, action) {
    const target = event.target;
    this.historyGroup = target.dataset.path || target.dataset.nativeColor || target.dataset.conditionTemplate
      || (target.dataset.conditionField ? `${target.dataset.conditionPath}:${target.dataset.rule}:${target.dataset.conditionField}` : null)
      || target.dataset.json || (target.dataset.entry ? `${target.dataset.map}:${target.dataset.entryKey}:${target.dataset.entry}` : null)
      || (target.id === "json" ? "raw-json" : null);
    try { action(); } finally { this.historyGroup = null; }
  }

  historySnapshot() {
    const conditions = [...(this.conditionEditors || [])].filter(([, state]) => state.mode === "visual"
      && state.root.rules.length && !conditionTemplate(state.root)).map(([path, state]) => [path, { source: state.source, mode: state.mode, root: state.root }]);
    return structuredClone({ draft: this.draft, jsonBuffer: this.jsonBufferDirty ? this.jsonBuffer : null,
      jsonBufferDirty: Boolean(this.jsonBufferDirty), jsonErrors: [...(this.jsonErrors || [])],
      invalidFields: [...(this.invalidFields || [])], conditions,
      designerIndex: this.designerIndex || 0, designerTab: this.designerTab || "block", manualId: this.manualId });
  }

  historyFingerprint(snapshot) {
    const { designerIndex, designerTab, manualId, meta, ...data } = snapshot;
    return JSON.stringify(data);
  }

  resetHistory() {
    const first = this.historySnapshot();
    first.meta = { ...describeDraftEdit(null, first), at: Date.now() };
    this.editHistory = [first];
    this.historyIndex = 0;
    this.historyBaseline = JSON.stringify(this.draft);
    this.lastHistoryGroup = null;
    this.updateHistoryControls();
  }

  recordHistory() {
    if (!this.editHistory || this.restoringHistory || this.readonly) return;
    const snapshot = this.historySnapshot();
    if (this.historyFingerprint(snapshot) === this.historyFingerprint(this.editHistory[this.historyIndex])) return;
    const now = Date.now();
    const coalesce = this.historyGroup && this.historyGroup === this.lastHistoryGroup && now - this.lastHistoryAt < 700
      && this.historyIndex > 0 && this.historyIndex === this.editHistory.length - 1;
    this.editHistory.length = this.historyIndex + 1;
    snapshot.meta = { ...describeDraftEdit(this.editHistory[coalesce ? this.historyIndex - 1 : this.historyIndex], snapshot), at: now };
    if (coalesce) this.editHistory[this.historyIndex] = snapshot;
    else {
      this.editHistory.push(snapshot);
      if (this.editHistory.length > 80) this.editHistory.shift();
      this.historyIndex = this.editHistory.length - 1;
    }
    this.lastHistoryGroup = this.historyGroup;
    this.lastHistoryAt = now;
    this.updateHistoryControls();
  }

  updateHistoryControls() {
    this.shadowRoot?.querySelectorAll("[data-edit-history]").forEach((button) => {
      const kind = button.dataset.editHistory;
      button.disabled = this.readonly || this.mutating || !this.editHistory
        || (kind === "undo" ? this.historyIndex <= 0 : kind === "redo" ? this.historyIndex >= this.editHistory.length - 1 : this.editHistory.length < 2);
    });
  }

  restoreHistory(direction) {
    if (![-1, 1].includes(direction)) return;
    this.restoreHistoryTo(this.historyIndex + direction, direction < 0 ? "Undid draft edit." : "Redid draft edit.");
  }

  restoreHistoryTo(index, message) {
    if (this.readonly || this.mutating || !this.editHistory || !Number.isInteger(index) || index === this.historyIndex) return;
    if (index < 0 || index >= this.editHistory.length) return;
    const snapshot = structuredClone(this.editHistory[index]);
    const focused = this.shadowRoot.activeElement;
    const focusPath = focused?.dataset.path;
    const editingField = focused?.matches?.("input, textarea, select");
    const currentIndex = this.designerIndex || 0;
    const currentTab = this.designerTab || "block";
    const focusJSON = focused?.id === "json";
    const selection = focused && typeof focused.selectionStart === "number" ? [focused.selectionStart, focused.selectionEnd] : null;
    this.historyIndex = index;
    this.lastHistoryGroup = null;
    this.restoringHistory = true;
    try {
      this.draft = snapshot.draft;
      this.jsonBuffer = snapshot.jsonBuffer;
      this.jsonBufferDirty = snapshot.jsonBufferDirty;
      this.jsonErrors = new Set(snapshot.jsonErrors);
      this.invalidFields = new Map(snapshot.invalidFields);
      this.conditionEditors = new Map(snapshot.conditions.map(([path, state]) => [path, { ...state,
        owner: path === "active" ? this.draft : getPath(this.draft, path.split(".").slice(0, -1).join(".")) }]));
      this.designerIndex = editingField ? Math.min(currentIndex, Math.max(0, (this.draft.blocks?.length || 1) - 1)) : snapshot.designerIndex;
      this.designerTab = editingField ? currentTab : snapshot.designerTab;
      this.manualId = snapshot.manualId;
      if (this.jsonBufferDirty) this.forceOpen.add("json");
      this.renderFields();
      this.markDirty();
      this.dirty = this.isNew || JSON.stringify(this.draft) !== this.historyBaseline || this.jsonErrors.size > 0 || snapshot.conditions.length > 0;
      this.updateSaveState();
      this.notice(message);
      const target = focused?.isConnected ? focused : focusPath ? this.find("fields").querySelector(`[data-path="${CSS.escape(focusPath)}"]`)
        : focusJSON ? this.find("json") : null;
      const fallback = this.find("designer-inspector") || this.shadowRoot.querySelector("[data-edit-history]:not(:disabled)");
      (target || fallback)?.focus({ preventScroll: true });
      if (target && selection) { try { target.setSelectionRange(...selection); } catch { /* Colour/number controls have no text selection. */ } }
    } finally { this.restoringHistory = false; }
  }

  // The list of draft edits, newest first. Choosing one asks for confirmation before the draft changes.
  openHistory() {
    if (this.readonly || this.mutating || !this.editHistory || this.editHistory.length < 2) return;
    this.closeHistory();
    const dialog = document.createElement("dialog");
    dialog.id = "edit-history";
    dialog.setAttribute("aria-labelledby", "edit-history-title");
    const now = Date.now();
    const entries = this.editHistory.map((snapshot, index) => ({ index, meta: snapshot.meta || { title: "Draft edit", detail: "" } })).reverse();
    dialog.innerHTML = `<header class="phones-heading"><h2 id="edit-history-title">Edit history</h2>
        <button type="button" class="icon-button" data-history="close" aria-label="Close edit history">${icon("close")}</button></header>
      <p class="history-help">Unsaved edits to this draft, newest first. Choose one to bring the draft back to how it was right after it. Saves and phone tests are not undone.</p>
      <ol class="history-list">${entries.map(({ index, meta }) => {
        const state = index === this.historyIndex ? "Current" : index > this.historyIndex ? "Undone" : "";
        const detail = [meta.detail, meta.at ? historyTime(meta.at, now) : ""].filter(Boolean).join(" · ");
        return `<li><button type="button" class="history-entry${index > this.historyIndex ? " undone" : ""}" data-history-index="${index}"${state === "Current" ? ' aria-current="step" disabled' : ""}>
          <span><strong>${esc(meta.title)}</strong>${detail ? `<small>${esc(detail)}</small>` : ""}</span>${state ? `<span class="history-badge">${state}</span>` : ""}</button></li>`;
      }).join("")}</ol>
      <div class="history-confirm" id="history-confirm" role="group" aria-labelledby="history-confirm-text" hidden>
        <p id="history-confirm-text"></p>
        <div><button type="button" class="secondary" data-history="cancel">Cancel</button><button type="button" class="primary" data-history="confirm"></button></div>
      </div>`;
    dialog.addEventListener("close", () => dialog.remove());
    (this.shadowRoot.querySelector("main") || this.shadowRoot).append(dialog);
    dialog.showModal();
    (dialog.querySelector(".history-entry:not(:disabled)") || dialog.querySelector("[data-history='close']"))?.focus();
  }

  chooseHistory(index) {
    const dialog = this.shadowRoot.querySelector("#edit-history");
    const snapshot = this.editHistory?.[index];
    if (!dialog || !snapshot || index === this.historyIndex) return;
    this.pendingHistoryIndex = index;
    const steps = Math.abs(index - this.historyIndex);
    const back = index < this.historyIndex;
    const title = snapshot.meta?.title || "this edit";
    dialog.querySelectorAll("[data-history-index]").forEach((entry) => entry.setAttribute("aria-pressed", String(Number(entry.dataset.historyIndex) === index)));
    dialog.querySelector("#history-confirm-text").textContent = back
      ? `Go back to “${title}”? This undoes ${steps} later edit${steps === 1 ? "" : "s"}. You can redo ${steps === 1 ? "it" : "them"} until you make a new edit.`
      : `Redo ${steps} edit${steps === 1 ? "" : "s"}, up to “${title}”?`;
    dialog.querySelector("[data-history='confirm']").textContent = back ? "Go back" : "Redo";
    const confirm = dialog.querySelector("#history-confirm");
    confirm.hidden = false;
    confirm.querySelector("[data-history='confirm']").focus();
  }

  confirmHistory() {
    const index = this.pendingHistoryIndex;
    const title = this.editHistory?.[index]?.meta?.title;
    this.closeHistory();
    if (index === undefined) return;
    this.restoreHistoryTo(index, `Draft restored to “${title || "earlier edit"}”.`);
  }

  closeHistory() {
    this.pendingHistoryIndex = undefined;
    const dialog = this.shadowRoot?.querySelector("#edit-history");
    if (!dialog) return;
    dialog.close();
    dialog.remove();
    this.shadowRoot.querySelector("[data-edit-history='list']:not(:disabled)")?.focus({ preventScroll: true });
  }

  historyShortcut(event) {
    if (!(event.metaKey || event.ctrlKey) || event.altKey || event.isComposing || this.readonly || !this.form) return;
    if (!this.form.contains(event.target) && !event.target.closest?.(".draft-history")) return;
    const key = event.key.toLowerCase();
    if (key !== "z" && key !== "y") return;
    event.preventDefault();
    this.restoreHistory(key === "y" || event.shiftKey ? 1 : -1);
  }

  // The designer reuses the real form, preview and save controls. No second draft or schema.
  openDesigner() {
    if (this.designerOpen || !this.form || this.mutating) return;
    if (this.jsonErrors.size) return void this.notice("Fix invalid fields before opening the designer.", true);
    this.designerOpen = true;
    this.designerIndex = 0;
    this.designerTab = "block";
    const dialog = document.createElement("dialog");
    dialog.id = "designer";
    dialog.setAttribute("aria-labelledby", "designer-title");
    dialog.innerHTML = `<header class="designer-heading"><div><span class="designer-eyebrow">Advanced customization</span><h2 id="designer-title">${esc(this.draft.name || "New activity")}</h2><p>Visual designer · edits the same activity JSON${this.readonly ? " · Read only" : ""}</p></div>
      <div class="designer-heading-actions">${this.historyControls()}<button type="button" class="link" data-action="export-design">${icon("download")} Download JSON</button><button type="button" class="secondary" id="close-designer">${icon("arrow-left")} Back to editor</button></div></header>
      <p id="designer-notice" role="status"></p>
      <div class="designer-layout"><aside class="designer-library" aria-label="Designer blocks"><div id="designer-layers"></div></aside>
        <section id="designer-canvas" aria-label="Design preview"></section>
        <section id="designer-inspector" tabindex="-1" aria-label="Block settings"><nav class="designer-tabs" aria-label="Designer inspector">
          ${[["block", "Selected block"], ["settings", "Activity"], ["json", "JSON"]].map(([tab, title]) => `<button type="button" data-action="designer-tab" data-tab="${tab}" aria-pressed="${tab === "block"}">${title}</button>`).join("")}</nav></section></div>
      <footer id="designer-footer"></footer>`;
    this.form.append(dialog);
    const moves = [[this.find("fields"), this.find("designer-inspector")],
      [this.find("workspace").querySelector(".preview-column"), this.find("designer-canvas")],
      [this.form.querySelector(".savebar"), this.find("designer-footer")]];
    this.designerMoves = moves.map(([node, destination]) => {
      const marker = document.createComment("designer return point");
      node.before(marker);
      destination.append(node);
      return { node, marker };
    });
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); this.closeDesigner(); });
    dialog.addEventListener("click", (event) => {
      const source = event.target.closest("[data-design-index]");
      if (source && this.previewResult?.content) this.selectDesignerBlock(Number(source.dataset.designIndex));
    });
    dialog.addEventListener("keydown", (event) => {
      const source = event.target.closest("[data-design-index]");
      if (source && this.previewResult?.content && ["Enter", " "].includes(event.key)) {
        event.preventDefault(); this.selectDesignerBlock(Number(source.dataset.designIndex));
      }
    });
    dialog.addEventListener("dragstart", (event) => {
      const source = event.target.closest("[data-design-drag]");
      if (!source || this.readonly || this.jsonErrors.size) return event.preventDefault();
      this.designerDrag = source.dataset.designDrag === "new" ? { type: source.dataset.type } : { index: Number(source.dataset.index) };
      event.dataTransfer.effectAllowed = source.dataset.designDrag === "new" ? "copy" : "move";
      event.dataTransfer.setData("text/plain", "Live Activity block");
    });
    dialog.addEventListener("dragend", () => { this.designerDrag = null; });
    dialog.addEventListener("dragover", (event) => {
      if (this.designerDrag && event.target.closest("[data-design-drop]")) event.preventDefault();
    });
    dialog.addEventListener("drop", (event) => {
      const target = event.target.closest("[data-design-drop]");
      const drag = this.designerDrag;
      if (!target || !drag || this.readonly) return;
      event.preventDefault();
      this.designerDrag = null;
      const index = Number(target.dataset.designDrop);
      if (drag.type) {
        this.addDesignerBlock(drag.type, index);
      } else this.moveDesignerBlock(drag.index, index);
    });
    const meter = document.createElement("meter");
    meter.id = "designer-budget";
    meter.setAttribute("aria-label", "Live Activity height budget");
    this.find("preview-fit").after(meter);
    this.renderFields();
    dialog.showModal();
    this.refreshDesignerPreview();
    this.updateHistoryControls();
    dialog.querySelector("#close-designer").focus();
  }

  closeDesigner(render = true) {
    if (!this.designerOpen) return;
    if (render && this.jsonErrors.size) return void this.notice("Fix invalid fields before leaving the designer, or discard the draft.", true);
    this.designerOpen = false;
    this.find("designer-budget")?.remove();
    const dialog = this.find("designer");
    for (const { node, marker } of this.designerMoves || []) marker.replaceWith(node);
    this.designerMoves = [];
    dialog?.close();
    dialog?.remove();
    if (render && this.draft && this.find("fields")) {
      this.renderFields();
      this.refreshDesignerPreview();
      this.find("open-designer")?.focus({ preventScroll: true });
    }
  }

  refreshDesignerPreview() {
    // Never revive an invalidated sendable snapshot while an edited preview is pending.
    const snapshot = this.previewResult;
    if (snapshot) this.renderPreview(snapshot);
    else if (this.designerOpen) this.preview();
    this.fitPreview();
  }

  designerInspector() {
    const blocks = this.draft.blocks;
    if (!Array.isArray(blocks)) return `<div class="designer-empty"><h3>Template-generated layout</h3><p>This layout generates its blocks with a template. Edit it in JSON or Activity settings; opening the designer does not convert it.</p><button type="button" class="secondary" data-action="designer-tab" data-tab="json">Edit JSON</button></div>`;
    this.designerIndex = Math.min(this.designerIndex || 0, Math.max(0, blocks.length - 1));
    const block = blocks[this.designerIndex];
    if (!block) return `<div class="designer-empty"><h3>Choose a block</h3><p>Add a block from the library to start your layout.</p></div>`;
    const path = `blocks.${this.designerIndex}`;
    this.forceOpen.add(`block:${path}`);
    return `<div class="designer-selection-heading"><h3>${esc(blockNames[block.type] || "Template block")}</h3><p>Selected block · Text, @entity bindings and templates are supported.</p></div>
      ${this.blockCard(block, path, this.designerIndex, blocks.length)}
      ${block.type === "buttons" ? this.actionFields(this.draft) : ""}
      <p class="hint">${icon("information-outline")}The phone uses the supported block layout and the 160 pt budget shown on the canvas.</p>`;
  }

  renderDesignerLayers() {
    const container = this.find("designer-layers");
    if (!container) return;
    const blocks = Array.isArray(this.draft.blocks) ? this.draft.blocks : null;
    const disabled = this.readonly || !blocks || blocks.length >= this.data.layout.max_blocks;
    container.innerHTML = `<h3>Blocks</h3><p>Click to add, or drag into your layout.</p>
      <div class="designer-palette">${Object.entries(blockNames).map(([type, name]) => `<button type="button" class="designer-palette-block" data-action="designer-add" data-type="${type}" data-design-drag="new" draggable="${!disabled}" ${disabled ? "disabled" : ""}>${icon(blockIcons[type])}<span>${name}</span></button>`).join("")}</div>
      <div class="designer-layer-heading"><h3>Your layout</h3><span>${blocks ? `${blocks.length} / ${this.data.layout.max_blocks}` : "Template"}</span></div>
      <div class="designer-layer-list" aria-label="Layout blocks">${blocks ? blocks.map((block, index) => {
        const conditional = typeof block === "string" || (block.visible != null && typeof block.visible !== "boolean");
        return `<div class="designer-layer ${index === this.designerIndex ? "selected" : ""}" data-design-drop="${index}" data-design-drag="move" data-index="${index}" draggable="${!this.readonly}">
          <button type="button" class="designer-layer-select" data-action="designer-select" data-index="${index}" aria-pressed="${index === this.designerIndex}">${icon("drag-vertical")}<span><strong>${esc(blockNames[block.type] || "Template block")}</strong><small>${esc(this.blockSummary(block) || "Configure this block")}</small></span></button>
          <div class="designer-layer-controls"><button type="button" class="icon-button small" data-action="designer-toggle" data-index="${index}" aria-label="${conditional ? "Conditional visibility" : block.visible === false ? "Show block" : "Hide block"}" title="${conditional ? "Edit conditional visibility in block settings" : block.visible === false ? "Show block" : "Hide block"}" ${this.readonly || conditional ? "disabled" : ""}>${icon(conditional ? "filter-outline" : block.visible === false ? "eye-off-outline" : "eye-outline")}</button>
          <button type="button" class="icon-button small" data-action="designer-move" data-index="${index}" data-dir="-1" aria-label="Move block ${index + 1} up" ${this.readonly || !index ? "disabled" : ""}>${icon("chevron-up")}</button>
          <button type="button" class="icon-button small" data-action="designer-move" data-index="${index}" data-dir="1" aria-label="Move block ${index + 1} down" ${this.readonly || index === blocks.length - 1 ? "disabled" : ""}>${icon("chevron-down")}</button></div></div>`;
      }).join("") : '<p class="hint">Generated from a template. Use JSON to edit.</p>'}
      <div class="designer-drop-end" data-design-drop="${blocks?.length || 0}">Drop a block here to append</div></div>
      <button type="button" class="link" data-action="designer-tab" data-tab="json">${icon("code-json")} Import or download JSON</button>`;
    this.find("designer").querySelectorAll("[data-action='designer-tab']").forEach((node) => {
      node.setAttribute("aria-pressed", String(node.dataset.tab === this.designerTab));
    });
    this.find("phone")?.querySelectorAll("[data-design-index]").forEach((node) => {
      node.classList.toggle("design-selected", Number(node.dataset.designIndex) === this.designerIndex);
      node.setAttribute("aria-pressed", String(Number(node.dataset.designIndex) === this.designerIndex));
    });
  }

  selectDesignerBlock(index) {
    if (!this.designerOpen || !Array.isArray(this.draft.blocks) || !Number.isInteger(index) || !this.draft.blocks[index]) return;
    if (this.jsonErrors.size) return void this.notice("Fix invalid fields before switching blocks.", true);
    this.designerIndex = index;
    this.designerTab = "block";
    this.renderFields();
    this.find("designer-inspector").focus({ preventScroll: true });
  }

  moveDesignerBlock(from, to) {
    const blocks = this.draft.blocks;
    if (this.readonly || this.mutating || !Array.isArray(blocks) || !Number.isInteger(from) || !Number.isInteger(to)
        || from < 0 || from >= blocks.length || to < 0 || to > blocks.length || this.jsonErrors.size) return;
    to = Math.min(to, blocks.length - 1);
    if (from === to) return;
    this.structural(() => blocks.splice(to, 0, blocks.splice(from, 1)[0]));
    this.find("designer-layers")?.querySelector(`[data-action="designer-select"][data-index="${this.designerIndex}"]`)?.focus({ preventScroll: true });
  }

  addDesignerBlock(type, index = this.draft.blocks?.length) {
    const blocks = this.draft.blocks;
    if (this.readonly || this.mutating || !Array.isArray(blocks) || !Object.hasOwn(blockNames, type)
        || blocks.length >= this.data.layout.max_blocks || this.jsonErrors.size) return;
    // Reuse the standard editor's defaults and field editors.
    this.designerTab = "block";
    this.onAction({ dataset: { action: "add-block", type } });
    if (Number.isInteger(index) && index < blocks.length - 1) this.moveDesignerBlock(blocks.length - 1, index);
  }

  decorateDesignerBlock(html, index) {
    if (!this.designerOpen) return html;
    const path = this.previewResult?.block_paths?.[index];
    const match = /^blocks\.(\d+)$/.exec(path || "");
    if (!match || !Array.isArray(this.draft.blocks) || !this.draft.blocks[Number(match[1])]) return html;
    const source = Number(match[1]);
    return html.replace(/^<([a-z][a-z0-9-]*)/, `<$1 data-design-index="${source}" tabindex="0" role="button" aria-label="Select ${esc(blockNames[this.draft.blocks[source].type] || "block")}" aria-pressed="${source === this.designerIndex}"`);
  }

  async importDesign(input) {
    const file = input.files?.[0];
    if (!file || this.readonly) return;
    const draft = this.draft;
    try {
      if (file.size > 131072) throw new Error("Choose a JSON file smaller than 128 KB.");
      const text = await file.text();
      const parsed = JSON.parse(text);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("The file must contain an activity definition object.");
      if (this.draft !== draft || !this.find("json")) return;
      this.jsonBuffer = text;
      this.jsonBufferDirty = true;
      this.find("json").value = text;
      this.find("json-message").textContent = "File loaded. Review it and select Apply JSON.";
      this.recordHistory();
      this.updateSaveState();
    } catch (error) { this.notice(error.message || "Could not import JSON.", true); }
    input.value = "";
  }

  exportDesign() {
    if (this.jsonBufferDirty) return void this.notice("Apply your JSON edits before downloading the design.", true);
    const blob = new Blob([JSON.stringify(clean(this.draft), null, 2) + "\n"], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${/^[a-z][a-z0-9_]{0,31}$/.test(this.draft.id || "") ? this.draft.id : "live-activity"}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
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
        const condition = parseCondition(def.active);
        if (condition) return conditionSummary(condition);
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
      case "alerts": return def.alerts?.length ? plural(def.alerts.length, "alert") : "None";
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
    if (this.designerOpen && this.designerTab !== "settings") {
      this.find("fields").innerHTML = this.designerTab === "json" ? this.jsonEditor() : this.designerInspector();
      this.forceOpen.clear();
      this.renderDesignerLayers();
      this.restoreInvalidFields();
      this.linkEntities();
      return;
    }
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
              ${binArtworkField(`calendars.${index}.image`, calendar.image)}
              ${colorField(`calendars.${index}.color`, calendar.color)}
            </div>
          </div>`).join("")}</div>
        <datalist id="domain-calendar" data-domain="calendar"></datalist>
        <div class="add-row">
          <button type="button" class="secondary" data-action="add-calendar">${icon("plus")} Add calendar</button>
          <label class="inline-field">Days ahead<input type="number" inputmode="numeric" data-path="calendar_days" data-number min="1" max="31" value="${esc(def.calendar_days ?? 7)}"></label>
        </div>`, this.isOpen("calendars"))}
      ${this.card("alerts", "bell-ring-outline", "Alerts", this.alertFields(def), this.isOpen("alerts"))}
      ${this.card("timing", "timer-sand", "Timing and dismissal", `
        <div class="grid">
          <label>Seconds between updates<input type="number" inputmode="numeric" data-path="min_update_seconds" data-number min="10" max="3600" value="${esc(def.min_update_seconds ?? 30)}"></label>
          <label>Maximum duration (hours)<input type="number" inputmode="decimal" data-path="max_hours" data-number min="0.25" max="8" step="any" value="${esc(def.max_hours ?? 8)}"></label>
          <label>Mark as out of date after (minutes)<input type="number" inputmode="numeric" data-path="stale_minutes" data-number min="15" max="480" value="${esc(def.stale_minutes ?? 60)}"></label>
        </div>
        <p class="hint">${icon("information-outline")}<span>While nothing changes, Home Assistant confirms the content in time. The marker appears when the phone stops hearing from it.</span></p>
        ${this.toggle("restart_at_limit", "Start again at the time limit", "iOS ends an activity after 8 hours. A new one takes its place while the conditions are still true, and the phone alerts for it.", def.restart_at_limit)}
        ${this.toggle("fallback_notification", "Send a notification when the activity cannot start", "For phones that did not show the activity within a few minutes.", def.fallback_notification)}
        ${choice("dismissal", "After the activity ends", [["immediate", "Remove immediately"], ["default", "Keep final state on Lock Screen"]], def.dismissal ?? "immediate")}`,
        this.isOpen("timing"))}
      ${this.jsonEditor()}`;
    this.forceOpen.clear();
    this.shadowRoot.querySelectorAll("datalist[data-domain]").forEach((list) => this.fillDomain(list));
    this.restoreInvalidFields();
    this.linkEntities();
    if (this.designerOpen) this.renderDesignerLayers();
  }

  restoreInvalidFields() {
    this.find("fields").querySelectorAll("[data-json], [data-entry]").forEach((input) => {
      const key = input.dataset.json || `${input.dataset.map}:${input.dataset.entryKey}:${input.dataset.entry}`;
      const invalid = this.invalidFields?.get(key);
      if (!invalid || !this.jsonErrors.has(key)) return;
      input.value = invalid.value;
      input.classList.add("invalid");
      input.setCustomValidity(invalid.message);
    });
  }

  jsonEditor() {
    return `      <details class="card" data-key="json" id="json-section" ${this.designerOpen || this.isOpen("json") ? "open" : ""}>
        <summary><span class="card-icon">${icon("code-json")}</span>
          <span class="card-title"><strong>Advanced: edit as JSON</strong><small>The whole definition, for anything the form cannot show</small></span>
          <span class="chevron">${icon("chevron-down")}</span></summary>
        <div class="card-body">
          <textarea id="json" rows="14" spellcheck="false" aria-label="Activity definition as JSON">${esc(this.jsonBufferDirty ? this.jsonBuffer : JSON.stringify(clean(this.draft), null, 2))}</textarea>
          <div class="add-row"><button type="button" class="secondary" data-action="apply-json">${icon("check")} Apply JSON</button>
            <button type="button" class="link" data-action="import-design">${icon("file-import-outline")} Import file</button>
            <button type="button" class="link" data-action="export-design">${icon("download")} Download JSON</button>
            <input id="design-import" type="file" accept=".json,application/json" hidden>
          </div>
          <p id="json-message" class="hint" role="status">${this.jsonBufferDirty ? "JSON edits are not applied yet." : "Designer and form settings use this same definition."}</p>
        </div>
      </details>`;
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
      ${this.conditionEditor(`${path}.visible`, block.visible, true)}</details>`;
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
        <span class="block-title"><small class="block-kind">${index + 1} · ${esc(name)}</small>
          <strong>${esc(this.blockSummary(block) || blockHelp[type] || name)}</strong>
          <small>${block.visible ? `${icon("eye-outline")} Conditional` : "Always shown"}</small></span>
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
              : field(`${path}.items.${index}.${name}`, label, item[name]) + (type === "tiles" && name === "image" ? binArtworkField(`${path}.items.${index}.image`, item.image) : "")).join("")}
        ${type === "buttons" ? choice(`${path}.items.${index}.style`, "Style", [["", "Normal"], "prominent", "destructive"], item.style) : ""}
        </div>
        <details class="visible" data-key="visible:${path}.items.${index}" ${item.visible || this.isOpen(`visible:${path}.items.${index}`) ? "open" : ""}>
          <summary>${icon("eye-outline")} Show only when…</summary>${this.conditionEditor(`${path}.items.${index}.visible`, item.visible, true)}</details>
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
      <datalist id="ha-actions">${Object.entries(this._hass?.services || {}).flatMap(([domain, services]) => Object.entries(services).map(([service, info]) => `<option value="${esc(domain + "." + service)}">${esc(info.name || words(service))}</option>`)).join("")}</datalist>
      <div class="items">${ids.map((id) => {
        const action = def.actions?.[id] || {};
        const unused = !this.buttonIds().includes(id);
        const button = Array.isArray(def.blocks) ? def.blocks.flatMap((block) => block.type === "buttons" && Array.isArray(block.items) ? block.items : []).find((item) => item.id === id) : null;
        const path = `actions.${id}`;
        const target = action.data?.entity_id;
        return `<details class="action-card item" data-key="action:${esc(id)}" ${this.isOpen(`action:${id}`, true) ? "open" : ""}>
          <summary class="action-summary"><span class="block-icon">${icon("gesture-tap-button")}</span>
            <span class="block-title"><strong>${esc(button?.label || words(id))}</strong><small>${esc(action.action || (action.end ? "End the activity" : "Configure what happens"))}</small></span>
            <span class="chevron">${icon("chevron-down")}</span></summary>
          <div class="action-body">
            ${unused ? `<p class="error">${icon("alert-circle-outline")} No button uses this action</p>` : ""}
            <label>Perform action<input data-path="${path}.action" value="${esc(action.action)}" list="ha-actions" placeholder="Choose an action, e.g. vacuum.pause" spellcheck="false"></label>
            <label>Target entity<input data-action-target="${path}" value="${esc(Array.isArray(target) ? target.join(", ") : typeof target === "string" ? target : "")}" list="entities" placeholder="Choose an entity" spellcheck="false" ${target != null && typeof target !== "string" && !Array.isArray(target) ? "disabled" : ""}></label>
            <small>For multiple entities, separate their IDs with commas. Templates are supported.</small>
            ${this.actionMapEditor(`${path}.data`, action.data, "Action data", true)}
            ${this.actionMapEditor(`${path}.set`, action.set, "Remember values", false)}
            <label class="switch"><input type="checkbox" role="switch" data-path="${path}.end" ${action.end ? "checked" : ""}>
              <span class="track" aria-hidden="true"><span class="thumb"></span></span><span>End the activity after this button</span></label>
            <details class="action-advanced" data-key="action-json:${id}" ${this.isOpen(`action-json:${id}`) ? "open" : ""}><summary>Advanced: edit data as JSON</summary>
              <label>Action data (JSON)<textarea data-json="${path}.data" rows="3" spellcheck="false">${esc(action.data ? JSON.stringify(action.data, null, 2) : "")}</textarea></label>
              <label>Remember values (JSON)<textarea data-json="${path}.set" rows="3" spellcheck="false">${esc(action.set ? JSON.stringify(action.set, null, 2) : "")}</textarea></label>
            </details>
            <div class="action-footer"><code>${esc(id)}</code><button type="button" class="link" data-action="remove" data-path="${path}">${icon("delete-outline")} Clear action</button></div>
          </div></details>`;
      }).join("")}</div>`, this.isOpen("actions"));
  }

  actionMapEditor(path, data, title, actionData) {
    const entries = Object.entries(data || {}).filter(([key]) => !actionData || key !== "entity_id");
    const fields = actionData ? this.actionServiceFields(path) : {};
    const list = `action-fields-${path.replaceAll(".", "-")}`;
    const typeOf = (value) => typeof value === "boolean" ? "boolean" : typeof value === "number" ? "number" : value !== null && typeof value === "string" ? "text" : "json";
    return `<section class="action-map"><div><strong>${title}</strong><small>${actionData ? "Extra fields passed to the Home Assistant action." : "Available in templates as run.&lt;name&gt;. For example, remember that bins are out."}</small></div>
      <datalist id="${list}">${Object.entries(fields).filter(([key]) => key !== "entity_id").map(([key, info]) => `<option value="${esc(key)}">${esc(info.name || words(key))}</option>`).join("")}</datalist>
      ${entries.map(([key, value]) => {
        const kind = typeOf(value);
        const attr = `data-map="${path}" data-entry-key="${esc(key)}"`;
        return `<div class="action-entry">
          <label>Field<input ${attr} data-entry="key" value="${esc(key)}" list="${list}" spellcheck="false" title="${esc(fields[key]?.description || "")}"></label>
          <label>Type<select ${attr} data-entry="type">${[["text", "Text / template"], ["number", "Number"], ["boolean", "True / false"], ...(actionData ? [["json", "Object / list / null"]] : [])].map(([type, name]) => option(type, name, kind)).join("")}</select></label>
          <label>Value${kind === "boolean" ? `<select ${attr} data-entry="value" data-kind="boolean">${option("true", "True", String(value))}${option("false", "False", String(value))}</select>` : `<input ${attr} data-entry="value" data-kind="${kind}" value="${esc(kind === "json" ? JSON.stringify(value) : value)}" ${kind === "number" ? 'type="number" step="any"' : 'spellcheck="false"'}>`}</label>
          <button type="button" class="icon-button" data-action="entry-remove" data-path="${path}" data-entry-key="${esc(key)}" aria-label="Remove field ${esc(key)}">${icon("delete-outline")}</button>
        </div>`;
      }).join("")}
      <button type="button" class="condition-add" data-action="entry-add" data-path="${path}">${icon("plus")} Add ${actionData ? "field" : "remembered value"}</button>
    </section>`;
  }

  actionServiceFields(path) {
    const action = getPath(this.draft, path.split(".").slice(0, -1).join("."))?.action || "";
    const [domain, service] = action.split(".");
    return this._hass?.services?.[domain]?.[service]?.fields || {};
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

  toggle(path, label, help, on, attributes = "") {
    return `<label class="switch switch-row"><input type="checkbox" role="switch" data-path="${path}" ${attributes} ${on ? "checked" : ""}>
      <span class="track" aria-hidden="true"><span class="thumb"></span></span><span>${label}${help ? `<small>${help}</small>` : ""}</span></label>`;
  }

  alertFields(def) {
    const alerts = Array.isArray(def.alerts) ? def.alerts : [];
    const max = this.data.limits?.max_alerts ?? 4;
    return `<p class="hint">${icon("information-outline")}<span>The phone lights up and shows the message when a condition becomes true during a run. Each alert waits five minutes before it can repeat.</span></p>
      <div class="items">${alerts.map((alert, index) => `
        <div class="item">
          <div class="item-head"><strong>${esc(boundValue(alert.message) || "Alert " + (index + 1))}</strong>
            <button type="button" class="icon-button small" data-action="remove" data-path="alerts.${index}" aria-label="Remove alert">${icon("close")}</button></div>
          ${this.conditionEditor(`alerts.${index}.when`, alert.when)}
          <div class="grid">
            ${field(`alerts.${index}.message`, "Message", alert.message, 'required placeholder="The print is paused"')}
            ${field(`alerts.${index}.title`, "Title", alert.title, 'placeholder="The activity’s name"')}
          </div>
          ${this.toggle(`alerts.${index}.sound`, "Play a sound", "", alert.sound !== false, "data-default-on")}
        </div>`).join("")}</div>
      <div class="add-row"><button type="button" class="secondary" data-action="add-alert" ${alerts.length >= max ? "disabled" : ""}>${icon("plus")} Add alert</button></div>`;
  }

  triggerFields(active) {
    return `${this.conditionEditor("active", active)}
      <p class="hint">${icon("information-outline")}<span>The activity starts when these conditions become true and ends when they become false.</span></p>`;
  }

  conditionState(path, value) {
    this.conditionEditors ??= new Map();
    const owner = path === "active" ? this.draft : getPath(this.draft, path.split(".").slice(0, -1).join("."));
    let state = this.conditionEditors.get(path);
    if (!state || state.owner !== owner) state = [...this.conditionEditors.values()].find((item) => item.owner === owner && item.source === value);
    if (!state || state.source !== value) {
      const parsed = parseCondition(value);
      const root = parsed?.type === "group" ? parsed : { type: "group", match: "all", rules: parsed ? [parsed] : [] };
      state = { owner, source: value, mode: parsed || value == null || value === "" ? "visual" : "template", root };
    }
    this.conditionEditors.set(path, state);
    return state;
  }

  conditionEditor(path, value, optional = false) {
    const state = this.conditionState(path, value);
    return `<div class="condition-editor" data-condition="${path}" data-optional="${optional}">
      <div class="condition-toolbar"><strong>${optional ? "Show when" : path === "active" ? "Conditions" : "Alert when"}</strong>
        <div class="condition-modes" role="group" aria-label="Condition editor">
          <button type="button" class="link" data-action="condition-mode" data-path="${path}" data-mode="visual" aria-pressed="${state.mode === "visual"}">${icon("form-select")} Visual</button>
          <button type="button" class="link" data-action="condition-mode" data-path="${path}" data-mode="template" aria-pressed="${state.mode === "template"}">${icon("code-braces")} Template</button>
        </div></div>
      ${state.mode === "visual" ? this.conditionRule(state.root, path, "", true) : `
        <label>Jinja template<textarea data-condition-template="${path}" rows="3" spellcheck="false">${esc(value ?? "")}</textarea></label>
        <small>Existing Jinja is preserved. Switch to Visual to build conditions from an expression.</small>`}
      <p class="condition-error error" role="status">${state.mode === "visual" && state.root.rules.length && !conditionTemplate(state.root) ? "Complete each condition before saving." : ""}</p>
      ${state.mode === "visual" ? `<details class="condition-source"><summary>Generated template</summary><pre>${esc(value || (optional ? "Always shown" : "Add a condition to begin"))}</pre></details>` : ""}
    </div>`;
  }

  conditionRule(rule, path, location, root = false) {
    const attr = `data-condition-path="${path}" data-rule="${location}"`;
    const select = (name, label, options, value) => `<label>${label}<select ${attr} data-condition-field="${name}">${options.map(([key, text]) => option(key, text, value)).join("")}</select></label>`;
    const input = (name, label, value, extra = "") => `<label>${label}<input ${attr} data-condition-field="${name}" value="${esc(value)}" ${extra}></label>`;
    const remove = root ? "" : `<button type="button" class="icon-button" data-action="condition-remove" data-path="${path}" data-rule="${location}" aria-label="Remove condition">${icon("delete-outline")}</button>`;
    if (rule.type === "group") return `<div class="condition-group">
      <div class="condition-toolbar">${select("match", "Match", [["all", "All conditions (AND)"], ["any", "Any condition (OR)"]], rule.match)}${remove}</div>
      <div class="condition-rules">${rule.rules.length ? rule.rules.map((child, index) => this.conditionRule(child, path, location ? `${location}.rules.${index}` : `rules.${index}`)).join("") : `<p class="hint">${path === "active" ? "Add a condition to decide when this activity runs." : path.startsWith("alerts.") ? "Add a condition to decide when the phone alerts." : "Always shown. Add a condition to show it only at certain times."}</p>`}</div>
      <button type="button" class="condition-add" data-action="condition-add" data-path="${path}" data-rule="${location}">${icon("plus")} Add condition</button>
    </div>`;
    const key = `condition-rule:${path}:${location}`;
    return `<details class="condition-rule" data-key="${key}" ${this.isOpen(key, !conditionExpression(rule)) ? "open" : ""}>
      <summary class="condition-rule-summary"><span class="block-icon">${icon(rule.type === "template" ? "code-braces" : rule.type === "number" ? "numeric" : "toggle-switch-outline")}</span>
        <span class="condition-rule-title">${esc(conditionSummary(rule))}</span>${remove}<span class="chevron">${icon("chevron-down")}</span></summary>
      <div class="condition-rule-body"><div class="condition-toolbar">${select("type", "Condition type", conditionKinds, rule.type)}</div>
      ${rule.type === "template" ? `<label>Template expression<textarea ${attr} data-condition-field="expression" rows="2" spellcheck="false" placeholder="is_state('sensor.washer', 'running')">${esc(rule.expression)}</textarea></label><small>Write the expression without {{ and }}. Use Template mode for multi-line Jinja with statements.</small>` : `<div class="condition-fields">
        ${input("entity", "Entity", rule.entity, 'list="entities" placeholder="sensor.washer_state" spellcheck="false"')}
        ${select("operator", "Comparison", rule.type === "number" ? [[">", "Above"], ["<", "Below"], [">=", "At least"], ["<=", "At most"]] : [["is", "Is"], ["is_not", "Is not"]], rule.operator)}
        ${input("value", rule.type === "number" ? "Number" : "State", rule.value, rule.type === "number" ? 'type="number" step="any"' : 'placeholder="running"')}
      </div>`}</div>
    </details>`;
  }

  writeCondition(path) {
    const state = this.conditionEditors.get(path);
    const optional = path !== "active" && !path.startsWith("alerts.");
    const value = state.root.rules.length ? conditionTemplate(state.root) : optional ? undefined : "";
    setPath(this.draft, path, value);
    state.source = value;
    const editor = this.form.querySelector(`[data-condition="${path}"]`);
    if (editor) {
      const error = state.root.rules.length && !value ? "Complete each condition before saving." : "";
      editor.querySelector(".condition-error").textContent = error;
      const source = editor.querySelector(".condition-source pre");
      if (source) source.textContent = value || (optional ? "Always shown" : "Add a condition to begin");
      editor.querySelectorAll(".condition-rule[data-key]").forEach((node) => {
        const location = node.querySelector("[data-condition-field]")?.dataset.rule;
        const rule = location && getPath(state.root, location);
        if (rule) node.querySelector(".condition-rule-title").textContent = conditionSummary(rule);
      });
    }
    this.markDirty();
  }

  conditionAction(button) {
    const { action, path, rule: location = "" } = button.dataset;
    const state = this.conditionState(path, getPath(this.draft, path));
    if (action === "condition-mode") {
      if (button.dataset.mode === state.mode) return;
      if (button.dataset.mode === "visual") {
        const value = getPath(this.draft, path);
        const parsed = parseCondition(value);
        if (value != null && value !== "" && !parsed) {
          button.closest(".condition-editor").querySelector(".condition-error").textContent = "This template uses Jinja statements. Keep editing it in Template mode; its contents have been preserved.";
          return;
        }
        state.root = parsed?.type === "group" ? parsed : { type: "group", match: "all", rules: parsed ? [parsed] : [] };
      } else if (state.root.rules.length && !conditionTemplate(state.root)) {
        button.closest(".condition-editor").querySelector(".condition-error").textContent = "Complete or remove unfinished conditions before switching to Template.";
        return;
      }
      state.mode = button.dataset.mode;
    } else {
      const rule = location ? getPath(state.root, location) : state.root;
      if (action === "condition-add") rule.rules.push(newCondition());
      if (action === "condition-remove") setPath(state.root, location, undefined);
      this.writeCondition(path);
    }
    this.renderFields();
    const editor = this.form.querySelector(`[data-condition="${path}"]`);
    (action === "condition-add" ? [...editor.querySelectorAll("[data-condition-field=type]")].at(-1) : editor.querySelector("button"))?.focus();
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
    const groups = item.delivery || {};
    const phoneName = (id) => this.data.devices.find((device) => device.id === id)?.name || "Unregistered phone";
    const records = (group) => Object.entries(groups[group] || {}).map(([id, record]) => {
      const [label, help] = deliveryInfo(record.state);
      const observed = record.observed_at
        ? `Last app observation: ${displayTime(record.observed_at)} · ${words(record.device_state || "unknown")}.`
        : "No observation reported by the iPhone app for this lifecycle.";
      return `<article class="delivery-phone"><h4>${esc(phoneName(id))}</h4>
        <p><strong>${esc(label)}</strong></p><p>${esc(help)}</p>
        <p class="muted">${esc(observed)} Update token: ${record.update_token_ready ? "registered" : "missing"}.</p>
        ${record.fallback === "sent" ? "<p>The activity did not appear in time, so an ordinary notification was sent instead.</p>" : ""}
        ${record.ended_at ? `<p>Server lifecycle closed: ${esc(displayTime(record.ended_at))}. This does not confirm removal from the Lock Screen.</p>` : ""}
        <details><summary>Recent delivery events</summary>
          <p>Request: ${esc(displayTime(record.requested_at))} · Deadline: ${esc(displayTime(record.deadline))}</p>
          <ol class="delivery-events">${(record.events || []).map((event) => `<li><time>${esc(displayTime(event.at))}</time> <span>${esc(deliveryInfo(event.state)[0])}</span></li>`).join("")}</ol>
          <p class="muted">Times use your browser’s time zone. Recent events are retained for a limited time. Provider acceptance confirms a request only; test mode records requests without contacting Apple.</p>
        </details></article>`;
    }).join("");
    const activity = records("activity");
    const test = records("test");
    return `<section class="delivery" id="delivery">
      <h3>Delivery status</h3><p class="status-text">${esc(item.enabled ? words(item.status.state) : "Disabled")}</p>
      <p class="muted">Home Assistant’s run state, provider acceptance and the app’s observation are separate evidence. Refresh to check for new observations.</p>
      ${activity ? `<h4>Current automatic run</h4>${activity}` : Object.entries(states).map(([id, state]) => `<article class="delivery-phone"><h4>${esc(phoneName(id))}</h4><p>${esc(deliveryInfo(state)[0])}</p><p>${esc(deliveryInfo(state)[1])}</p></article>`).join("") || '<p>No automatic delivery request recorded for this run.</p>'}
      ${test ? `<h4>Latest preview test per phone</h4>${test}` : ""}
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

  previewBlock(block, accent, density = 0) {
    const color = this.tint(block.color, accent);
    switch (block.type) {
      case "header":
        return `<div class="pv-header">${block.symbol ? `<span class="pv-badge" style="background:${color}33;color:${color}" title="${esc(block.symbol)}">${sfIcon(block.symbol)}</span>` : ""}
          <div class="pv-grow">${block.title ? `<strong class="pv-title">${esc(block.title)}</strong>` : ""}
          ${block.subtitle ? `<div class="pv-muted pv-subtitle">${esc(block.subtitle)}</div>` : ""}</div>
          ${block.status ? `<strong class="pv-status" style="color:${color}">${esc(block.status)}</strong>` : ""}</div>`;
      case "text":
        return `<div class="pv-text pv-${esc(block.style || "body")}" style="text-align:${{ center: "center", trailing: "right" }[block.align] || "left"};${block.color ? `color:${color}` : ""}">${esc(block.text)}</div>`;
      case "progress": {
        const percent = Math.round(Math.min(1, Math.max(0, block.value)) * 100);
        const text = block.text ?? `${percent}%`;
        const bar = `<div class="pv-bar"><span style="width:${percent}%;background:${color}"></span></div>`;
        if (density > 0) return `<div class="pv-progress-inline">${block.label ? `<span class="pv-muted">${esc(block.label)}</span>` : ""}${bar}<strong>${esc(text)}</strong></div>`;
        if (block.style === "ring") return `<div class="pv-ringwrap"><span class="pv-ring" style="background:conic-gradient(${color} ${percent}%, #ffffff22 0)"><span>${esc(text)}</span></span>${block.label ? `<span class="pv-muted">${esc(block.label)}</span>` : ""}</div>`;
        const caption = (block.label != null || block.text != null) ? `<div class="pv-row"><span>${esc(block.label || "")}</span><strong>${esc(text)}</strong></div>` : "";
        return `<div class="pv-progress">${caption}${bar}</div>`;
      }
      case "timer":
        return `<div class="pv-row">${block.label ? `<span>${esc(block.label)}</span>` : "<span></span>"}<strong class="pv-timer" style="color:${color}">${esc(this.timerText(block))}</strong></div>`;
      case "rows":
        return `<div class="pv-rows">${block.items.map((row) => `<div class="pv-row"><span>${row.symbol ? sfIcon(row.symbol) : ""}${esc(row.label)}</span><strong ${row.color ? `style="color:${this.tint(row.color)}"` : ""}>${esc(row.value)}</strong></div>`).join("")}</div>`;
      case "tiles":
        return `<div class="pv-tiles ${density > 0 && block.items.length <= 2 ? "pv-wide" : ""}">${block.items.map((tile) => {
          const tone = this.tint(tile.color, accent);
          let image = "";
          if (typeof tile.image === "string") {
            try {
              const url = new URL(tile.image, window.location.origin);
              if (url.origin === window.location.origin && url.pathname.startsWith("/local/")
                  && !url.search && !url.hash && !url.username && !url.password) image = url.href;
            } catch { /* The phone also keeps its symbol fallback for invalid image paths. */ }
          }
          const builtin = image ? binArtwork.find((art) => new URL(image, window.location.origin).pathname === art.source)?.asset : "";
          return `<div class="pv-tile" style="border-color:${tone}66;background:${tone}22">${image ? `<img class="pv-image" src="${esc(image)}" ${builtin ? `data-builtin-src="${builtin}"` : ""} alt="" loading="lazy">` : ""}<span class="pv-dot" style="color:${tone}">${sfIcon(tile.symbol)}</span>
            <div class="pv-tile-copy"><strong>${esc(tile.title)}</strong>${tile.subtitle ? `<small>${esc(tile.subtitle)}</small>` : '<small aria-hidden="true">&nbsp;</small>'}</div></div>`;
        }).join("")}</div>`;
      case "buttons":
        return `<div class="pv-buttons">${block.items.map((button) => {
          const tone = button.style === "destructive" ? swatches.red : this.tint(button.color, accent);
          const solid = button.style === "prominent";
          return `<span class="pv-button" style="${solid ? `background:${tone};color:#0b1120` : `background:${tone}2e;color:${tone}`}">${button.symbol ? sfIcon(button.symbol) : ""}${esc(button.label)}</span>`;
        }).join("")}</div>`;
      case "columns":
        return `<div class="pv-columns">${block.items.map((item) => `<div>${this.previewBlock(item, accent, density)}</div>`).join("")}</div>`;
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

  previewBlocks(blocks, accent, density) {
    const draw = (block, index) => this.decorateDesignerBlock(this.previewBlock(block, accent, density)
      .replace(/^<([a-z][a-z0-9-]*)/, `<$1 data-preview-block="${index}"`), index);
    return blocks.map((block, index) => {
      if (density > 0 && block.type === "progress" && blocks[index + 1]?.type === "timer") {
        return `<div class="pv-work">${draw(block, index)}<div>${draw(blocks[index + 1], index + 1)}</div></div>`;
      }
      if (density > 0 && block.type === "timer" && blocks[index - 1]?.type === "progress") return "";
      return draw(block, index);
    }).join("");
  }

  smallCard(content, accent) {
    const summary = smallSummary(content);
    const color = this.tint(summary.color, accent);
    const timer = summary.timer ? `<strong class="pv-small-timer" style="color:${this.tint(summary.timer.color, accent)}">${esc(this.timerText(summary.timer))}</strong>` : "";
    const percent = summary.progress ? Math.round(Math.min(1, Math.max(0, summary.progress.value)) * 100) : 0;
    return `<div class="pv-small-line">${summary.symbol ? this.symbol(summary.symbol, color) : ""}<strong class="pv-small-title">${esc(summary.title)}</strong></div>
      ${summary.status || (summary.progress && timer) ? `<div class="pv-small-line pv-small-status"><strong style="color:${color}">${esc(summary.status || "")}</strong>${summary.progress ? timer : ""}</div>` : ""}
      ${summary.progress ? `<div class="pv-small-line"><div class="pv-bar"><span style="width:${percent}%;background:${this.tint(summary.progress.color, accent)}"></span></div><strong>${esc(summary.progress.text ?? `${percent}%`)}</strong></div>`
        : timer || (summary.detail ? `<div class="pv-muted pv-small-detail">${esc(summary.detail)}</div>` : "")}`;
  }

  fitSmallPreview(phone) {
    const { small_width: width, small_height: height } = { ...presentationPolicy, ...this.previewPolicy };
    const card = phone.querySelector(".small-card");
    phone.style.width = "";
    phone.style.zoom = 1;
    card.style.width = `${width}px`;
    card.style.maxHeight = `${height}px`;
    const needed = card.scrollHeight;
    const overflow = needed > height + 0.5;
    const status = this.find("preview-fit");
    status.classList.toggle("error", overflow);
    status.textContent = overflow
      ? `Too much content: about ${Math.ceil(needed)} / ${height} pt on the smallest watch.`
      : `About ${Math.ceil(needed)} / ${height} pt · Shows the title, status and progress, timer or first detail. Buttons stay on the iPhone. Needs iOS 18.`;
    const guidance = this.find("preview-guidance");
    if (guidance) { guidance.hidden = true; guidance.innerHTML = ""; }
    return { small: true, height: needed, overflow };
  }

  fitPreview() {
    const host = this.find("phone");
    const phone = host?.querySelector(".phone");
    if (!phone) return;
    const small = this.find("preview-surface")?.value === "small";
    phone.classList.toggle("pv-small-surface", small);
    for (const id of ["preview-width", "preview-text"]) if (this.find(id)) this.find(id).disabled = small;
    if (small) return this.fitSmallPreview(phone);
    const width = Number(this.find("preview-width")?.value || 371);
    const expanded = this.find("preview-surface")?.value === "expanded";
    const large = this.find("preview-text")?.value === "large";
    const policy = this.previewPolicy;
    const scale = Math.min(1, host.clientWidth / (width + 36));
    // Scale the whole phone, keeping card measurements in points regardless of sidebar width.
    phone.style.width = `${width + 36}px`;
    phone.style.zoom = scale || 1;
    phone.classList.toggle("pv-expanded", expanded);
    phone.classList.toggle("pv-large-text", large);
    const card = phone.querySelector(".live-card");
    const padding = expanded ? policy.expanded_insets : 2 * policy.lock_padding;
    card.style.padding = expanded ? "21px 19px 14px" : `${policy.lock_padding}px`;
    card.style.maxHeight = `${policy.max_height}px`;
    const budget = policy.max_height - padding;
    const variants = [...card.querySelectorAll(":scope > .pv-content")];
    let chosen = variants.length - 1;
    let height = 0;
    for (let index = 0; index < variants.length; index++) {
      variants.forEach((node, at) => { node.hidden = at !== index; });
      height = variants[index].getBoundingClientRect().height / (scale || 1);
      chosen = index;
      if (height <= budget + 0.5) break;
    }
    variants.forEach((node, at) => { node.hidden = at !== chosen; });
    const overflow = height > budget + 0.5;
    const status = this.find("preview-fit");
    status.classList.toggle("error", overflow);
    status.textContent = overflow
      ? `Too much content: about ${Math.ceil(height + padding)} / ${policy.max_height} pt, even at the tightest layout. Shorten text or remove rows/blocks; the phone may clip this content.`
      : `${layoutNames[chosen]} layout · about ${Math.min(policy.max_height, Math.ceil(height + padding))} / ${policy.max_height} pt${chosen ? " · Secondary subtitles hidden" : ""}`;
    const guidance = this.find("preview-guidance");
    if (guidance) {
      guidance.hidden = !overflow;
      const blocks = this.previewResult?.content?.blocks || [];
      const largest = [...variants[chosen].querySelectorAll("[data-preview-block]")].map((node) => ({
        index: Number(node.dataset.previewBlock), height: node.getBoundingClientRect().height / (scale || 1),
      })).sort((a, b) => b.height - a.height).slice(0, 3);
      guidance.innerHTML = overflow ? `<p>Reduce about ${Math.ceil(height - budget)} pt. Largest visible blocks (approximate; shared rows and spacing also affect fit):</p><ul>${largest.map(({ index, height }) => {
        const block = blocks[index] || {};
        const path = this.previewResult?.block_paths?.[index];
        const source = /^blocks\.(\d+)$/.exec(path || "");
        const position = source ? `Block ${Number(source[1]) + 1}` : `Preview block ${index + 1}`;
        const suggestion = { header: "Shorten the title or status.", text: "Shorten this text or use Caption style.",
          rows: "Remove a detail row or shorten its labels and values.", tiles: "Shorten tile titles or show fewer tiles.",
          buttons: "Shorten button labels or show fewer buttons.", columns: "Shorten text or remove an item in these columns.",
          progress: "Shorten or remove the progress label.", timer: "Shorten or remove the timer label." }[block.type] || "Consider removing this block.";
        return `<li><strong>${esc(position)} · ${esc(blockNames[block.type] || block.type)} · about ${Math.ceil(height)} pt</strong> ${esc(suggestion)}</li>`;
      }).join("")}</ul><p>Changes stay in your draft. Compare the updated preview before saving; fonts and icons can differ on iPhone.</p>` : "";
    }
    const meter = this.find("designer-budget");
    if (meter) { meter.max = policy.max_height; meter.value = Math.min(height + padding, policy.max_height); meter.classList.toggle("over-budget", overflow); }
    card.dataset.density = chosen;
    card.dataset.overflow = String(overflow);
    return { density: chosen, height: height + padding, overflow };
  }

  renderPreview(result) {
    const content = result?.content;
    const accent = this.tint(content?.accent, swatches.blue);
    this.previewResult = result;
    this.previewPolicy = result?.presentation || this.data?.layout?.presentation || presentationPolicy;
    const blocks = (content?.blocks || []).slice(0, this.previewPolicy.max_blocks);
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
          <div class="live-card">${previewLayouts.filter(([density]) => density < this.previewPolicy.densities).map(([density, roomy], index) =>
            `<div class="pv-content${roomy ? " pv-roomy-art" : ""}" data-density="${density}" ${index ? "hidden" : ""}>${blocks.length ? this.previewBlocks(blocks, accent, density)
              : '<p class="pv-muted">Render the preview to see your activity.</p>'}</div>`).join("")}</div>
          <div class="small-card">${this.smallCard(content, accent)}</div>
          ${content?.url ? `<div class="pv-muted pv-url">${icon("gesture-tap")} Opens ${esc(content.url)}</div>` : ""}
        </div>
      </div>`;
    this.previewObserver?.disconnect();
    this.previewObserver = new ResizeObserver(() => this.fitPreview());
    this.previewObserver.observe(this.find("phone"));
    for (const image of this.find("phone").querySelectorAll("img")) {
      image.addEventListener("load", () => this.fitPreview(), { once: true });
      image.addEventListener("error", () => this.fitPreview());
    }
    this.fitPreview();
    document.fonts?.ready.then(() => { if (this.isConnected) this.fitPreview(); });
    this.find("rendered-fields").hidden = !content;
    this.find("payload").textContent = content ? JSON.stringify(content, null, 2) : "";
    if (this.designerOpen) this.renderDesignerLayers();
  }

  async preview() {
    clearTimeout(this.previewTimer);
    const version = ++this.previewVersion;
    this.previewResult = null;
    this.updateSaveState();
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
      this.updateSaveState();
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
    if (this.jsonBufferDirty) throw new Error("Apply your JSON edits before saving.");
    const def = this.draft;
    for (const [path, state] of this.conditionEditors || []) {
      const owner = path === "active" ? def : getPath(def, path.split(".").slice(0, -1).join("."));
      if (state.owner === owner && state.source === getPath(def, path) && state.mode === "visual" && state.root.rules.length && !conditionTemplate(state.root)) {
        throw new Error("Complete the conditions marked in red before saving.");
      }
    }
    if (this.jsonErrors.size) throw new Error("Fix the fields marked in red.");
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
          : "The provider accepted the notification request. Delivery to the phone is not confirmed.", !accepted);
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
      const accepted = ["accepted_by_provider", "awaiting_update_token"].includes(status);
      this.notice(!accepted ? `${deliveryInfo(status)[0]}. ${deliveryInfo(status)[1]}`
        : this.data.provider?.state === "test"
          ? "The push provider is in test mode, so it recorded the Live Activity and nothing reaches the phone. Add the Apple push key to deliver."
          : "The provider accepted the start request. Appearance on the Lock Screen is not confirmed. The test ends after two minutes; avoid repeated starts while waiting.", !accepted);
    } catch (error) {
      this.notice(error.message || "Could not send the test Live Activity.", true);
    } finally {
      this.mutating = false;
    }
  }

  async testRun() {
    const note = this.find("test-run-note");
    const button = this.find("test-run");
    if (this.mutating || !button || this.dirty || this.jsonBufferDirty || !this.previewResult?.content) return;
    this.mutating = true;
    button.disabled = true;
    this.testNote = null;
    note.classList.remove("error");
    note.textContent = "Starting…";
    try {
      const answer = await this.request("test_activity", { activity_id: this.selected,
        content: { ...structuredClone(this.previewResult.content), template: this.selected } });
      this.data = answer;
      this.renderOverview();
      this.renderPhones();
      const selected = this.data.activities?.find((item) => item.id === this.selected);
      if (selected && this.find("delivery")) this.find("delivery").outerHTML = this.delivery(selected);
      const phones = answer.result.devices;
      const name = (id) => this.data.devices.find((device) => device.id === id)?.name || "A phone";
      const accepted = phones.filter((phone) => ["accepted_by_provider", "awaiting_update_token", "observed_on_device"].includes(phone.status));
      const pending = phones.filter((phone) => ["scheduled", "awaiting_push_to_start_token", "retry_scheduled", "start_unconfirmed"].includes(phone.status));
      const blocked = phones.filter((phone) => !accepted.includes(phone) && !pending.includes(phone));
      const lines = [];
      if (accepted.length && this.data.provider?.state === "test") {
        lines.push("Recorded in test mode, so nothing reaches a phone. Add the Apple push key to deliver.");
      } else if (accepted.length) {
        lines.push(`Start request accepted for ${plural(accepted.length, "phone")}. Appearance is not confirmed. The test ends after 2 minutes; its buttons don’t run.`);
      }
      pending.forEach((phone) => lines.push(`${name(phone.device_id)}: ${deliveryInfo(phone.status).join(". ")}`));
      // Unknown/failure states must never count as a successful start.
      blocked.forEach((phone) => lines.push(`${name(phone.device_id)}: ${deliveryLabels[phone.status]
        ? deliveryLabels[phone.status] + "." : deliveryInfo(phone.status).join(". ")}`));
      this.testNote = { text: lines.join(" ") || "No phone delivery results returned.", error: !accepted.length };
    } catch (error) {
      this.testNote = { text: error.message || "Could not start the test.", error: true };
    } finally {
      this.mutating = false;
      this.updateSaveState();
    }
  }

  // Events -------------------------------------------------------------------

  structural(change) {
    const selected = this.designerOpen && Array.isArray(this.draft.blocks) ? this.draft.blocks[this.designerIndex] : null;
    change();
    if (this.designerOpen && Array.isArray(this.draft.blocks)) {
      const next = this.draft.blocks.indexOf(this.designerPendingSelection || selected);
      this.designerIndex = next >= 0 ? next : Math.min(this.designerIndex || 0, Math.max(0, this.draft.blocks.length - 1));
      this.designerPendingSelection = null;
    }
    if (this.conditionEditors?.size) {
      const paths = new WeakMap();
      const visit = (node, path) => {
        if (!node || typeof node !== "object") return;
        paths.set(node, path);
        Object.entries(node).forEach(([key, child]) => visit(child, path ? `${path}.${key}` : key));
      };
      visit(this.draft, "");
      const states = new Map();
      for (const [path, state] of this.conditionEditors) {
        const ownerPath = paths.get(state.owner);
        if (ownerPath !== undefined) states.set([ownerPath, path.split(".").at(-1)].filter(Boolean).join("."), state);
      }
      this.conditionEditors = states;
    }
    this.renderFields();
    this.markDirty();
  }

  onAction(button) {
    const { action, path } = button.dataset;
    const def = this.draft;
    if (action === "designer-add") return void this.addDesignerBlock(button.dataset.type);
    if (action === "designer-select") return void this.selectDesignerBlock(Number(button.dataset.index));
    if (action === "designer-tab") {
      if (this.jsonErrors.size) return void this.notice("Fix invalid fields before switching settings.", true);
      this.designerTab = button.dataset.tab;
      this.renderFields();
      this.find("designer-inspector")?.focus({ preventScroll: true });
      return;
    }
    if (action === "export-design") return void this.exportDesign();
    if (action === "import-design") return void this.find("design-import")?.click();
    if (action === "designer-move") return void this.moveDesignerBlock(Number(button.dataset.index), Number(button.dataset.index) + Number(button.dataset.dir));
    if (action === "designer-toggle") {
      if (this.readonly || this.mutating || this.jsonErrors.size) return;
      const block = def.blocks[Number(button.dataset.index)];
      if (block.visible != null && typeof block.visible !== "boolean") return;
      this.structural(() => { if (block.visible === false) delete block.visible; else block.visible = false; });
      return;
    }
    if (action === "bin-art") {
      if (!binArtwork.some((art) => art.source === button.dataset.value)) return;
      this.structural(() => setPath(def, path, button.dataset.value));
      return;
    }
    if (action === "entry-add" || action === "entry-remove") {
      const map = getPath(def, path) || {};
      if (action === "entry-add") {
        const fields = path.endsWith(".data") ? this.actionServiceFields(path) : {};
        let key = Object.keys(fields).find((name) => name !== "entity_id" && !Object.hasOwn(map, name)) || "value";
        for (let n = 2; Object.hasOwn(map, key); n++) key = `value_${n}`;
        const selector = fields[key]?.selector;
        const value = selector?.boolean != null ? false : selector?.number != null ? (selector.number.min ?? 0) : "";
        Object.defineProperty(map, key, { value, writable: true, enumerable: true, configurable: true });
      } else delete map[button.dataset.entryKey];
      if (action === "entry-remove") this.jsonErrors.forEach((key) => {
        if (key.startsWith(`${path}:${button.dataset.entryKey}:`)) this.jsonErrors.delete(key);
      });
      this.structural(() => setPath(def, path, map));
      return;
    }
    if (action.startsWith("condition-")) return void this.conditionAction(button);
    if (action === "add-block") {
      const type = button.dataset.type;
      if (!Array.isArray(def.blocks) || !Object.hasOwn(blockNames, type) || def.blocks.length >= this.data.layout.max_blocks) return;
      const block = this.newBlock(type);
      this.forceOpen.add(`block:blocks.${def.blocks.length}`);
      const adder = this.find("fields").querySelector(".add-block");
      if (adder) adder.open = false;
      if (this.designerOpen) this.designerPendingSelection = block;
      this.structural(() => def.blocks.push(block));
      const added = this.find("fields").querySelector(`[data-key="block:blocks.${def.blocks.length - 1}"]`);
      added?.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      added?.querySelector(".block-body input, .block-body textarea")?.focus({ preventScroll: true });
    } else if (action === "swatch") {
      const value = button.getAttribute("aria-pressed") === "true" ? undefined : button.dataset.value || undefined;
      setPath(def, path, value);
      const group = button.closest(".swatch-field");
      group.querySelectorAll(".swatch").forEach((node) => node.setAttribute("aria-pressed", String(node === button && Boolean(value))));
      const custom = group.querySelector(".swatch-custom");
      custom.value = "";
      this.syncColor(custom, value);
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
      this.jsonErrors.forEach((key) => { if (key === path || key.startsWith(path + ".") || key.startsWith(path + ":")) this.jsonErrors.delete(key); });
      this.structural(() => setPath(def, path, undefined));
    } else if (action === "add-item") {
      const block = getPath(def, path);
      if (!Array.isArray(block?.items) || block.items.length >= this.data.layout.max_items[block.type]) return;
      const item = this.newBlockItem(block.type);
      this.structural(() => block.items.push(item));
    } else if (action === "items-mode") {
      const block = getPath(def, path);
      this.structural(() => {
        block.items = Array.isArray(block.items) ? "{{ [] }}" : [this.newBlockItem(block.type)];
      });
    } else if (action === "add-alert") {
      this.structural(() => { def.alerts = [...(def.alerts || []), { when: "", message: "" }]; });
    } else if (action === "add-calendar") {
      this.structural(() => { def.calendars = [...(def.calendars || []), { entity_id: "" }]; });
    } else if (action === "apply-json") {
      try {
        const parsed = checkDesignShape(JSON.parse(this.find("json").value));
        if (typeof parsed !== "object" || Array.isArray(parsed) || !parsed) throw new Error("not an object");
        if (!this.isNew) parsed.id = this.draft.id;
        this.draft = parsed;
        this.jsonBufferDirty = false;
        this.jsonBuffer = null;
        this.conditionEditors.clear();
        this.designerIndex = Math.min(this.designerIndex || 0, Math.max(0, (parsed.blocks?.length || 1) - 1));
        this.jsonErrors.clear();
        this.invalidFields?.clear();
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
    if (dataset.editHistory === "list") return void this.openHistory();
    if (dataset.editHistory) return void this.restoreHistory(dataset.editHistory === "undo" ? -1 : 1);
    if (dataset.historyIndex) return void this.chooseHistory(Number(dataset.historyIndex));
    if (dataset.history === "confirm") return void this.confirmHistory();
    if (dataset.history === "close") return void this.closeHistory();
    if (dataset.history === "cancel") {
      const dialog = this.shadowRoot.querySelector("#edit-history");
      this.pendingHistoryIndex = undefined;
      dialog?.querySelector("#history-confirm")?.setAttribute("hidden", "");
      dialog?.querySelectorAll("[aria-pressed]").forEach((entry) => entry.removeAttribute("aria-pressed"));
      return void dialog?.querySelector(".history-entry:not(:disabled)")?.focus();
    }
    if (dataset.entity) return void this.openEntity(dataset.entity);
    if (id === "menu") {
      this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
      return;
    }
    if (id === "close-phones") return void this.find("phones").close();
    if (id === "open-designer") return void this.openDesigner();
    if (id === "close-designer") return void this.closeDesigner();
    const designerControl = event.target.closest("[data-action^='designer-'], [data-action='export-design']");
    if (designerControl) return void this.onAction(designerControl);
    if (this.mutating) return;
    if (id === "refresh") return void this.refresh();
    if (id === "manage-phones" || "managePhones" in dataset) {
      const phones = this.find("phones");
      this.find("phones-notice").textContent = "";
      phones.showModal();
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
      if (test) test.innerHTML = `${icon("cellphone-arrow-down")} ${this.previewMode === "demo" ? "Send demo to my phone" : "Send live preview to my phone"}`;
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
    if (this.form && (this.dirty || this.jsonBufferDirty) && !window.confirm("Discard your unsaved changes?")) return;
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
    if (target.id === "design-import") return void this.importDesign(target);

    if (["preview-surface", "preview-width", "preview-text"].includes(target.id)) {
      this.fitPreview();
      return;
    }
    if (target.id === "activity-picker") {
      const button = Array.from(this.find("library").querySelectorAll("[data-open]"))
        .find((node) => node.dataset.open === target.value);
      if (button) this.onClick({ target: button });
      // Restore the selection if the user keeps an unsaved draft.
      this.find("activity-picker").value = this.selected || "";
      return;
    }
    if (!this.form?.contains(target) || this.readonly) return;
    if (target.dataset.actionTarget || /^actions\.[^.]+\.action$/.test(target.dataset.path || "")) {
      this.renderFields();
      return;
    }
    if (target.dataset.json && /^actions\./.test(target.dataset.json) && !this.jsonErrors.has(target.dataset.json)) {
      this.renderFields();
      return;
    }
    if (target.dataset.entry) {
      if (target.tagName === "SELECT") this.onInput(event);
      if (!this.jsonErrors.has(`${target.dataset.map}:${target.dataset.entryKey}:${target.dataset.entry}`)) this.renderFields();
      return;
    }
    if (target.dataset.conditionField) {
      if (target.tagName === "SELECT") this.onInput(event);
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
        Object.assign(block, this.newBlock(target.value));
      });
      return;
    }
    if (target.tagName === "SELECT" || target.type === "checkbox") this.onInput(event);
  }

  onInput(event) {
    const target = event.target;
    if (target.closest?.(".entity-field")) this.syncEntity(target);
    if (!this.form?.contains(target) || this.readonly) return;
    if (target.dataset.nativeColor) {
      setPath(this.draft, target.dataset.nativeColor, target.value);
      const custom = target.closest(".swatch-field").querySelector(".swatch-custom");
      custom.value = target.value;
      this.syncColor(custom, target.value);
      this.markDirty();
      return;
    }
    if (target.dataset.actionTarget) {
      const path = target.dataset.actionTarget + ".data";
      const map = getPath(this.draft, path) || {};
      const text = target.value.trim();
      if (!text) delete map.entity_id;
      else map.entity_id = !isTemplate(text) && text.includes(",") ? text.split(",").map((id) => id.trim()).filter(Boolean) : text;
      setPath(this.draft, path, map);
      this.markDirty();
      return;
    }
    if (target.dataset.entry) {
      const { map: path, entryKey: key, entry, kind } = target.dataset;
      const map = getPath(this.draft, path);
      const errorKey = `${path}:${key}:${entry}`;
      try {
        if (entry === "key") {
          const renamed = target.value.trim();
          if (!renamed || ["__proto__", "constructor", "prototype"].includes(renamed) || (renamed !== key && Object.hasOwn(map, renamed))) throw new Error();
          if (path.endsWith(".set") && !/^[a-z][a-z0-9_]{0,31}$/.test(renamed)) throw new Error();
          if (renamed !== key) {
            Object.defineProperty(map, renamed, { value: map[key], writable: true, enumerable: true, configurable: true });
            delete map[key];
            target.closest(".action-entry").querySelectorAll("[data-entry-key]").forEach((node) => { node.dataset.entryKey = renamed; });
          }
        } else if (entry === "type") {
          map[key] = { text: "", number: 0, boolean: true, json: null }[target.value];
          this.jsonErrors.delete(`${path}:${key}:value`);
          this.invalidFields?.delete(`${path}:${key}:value`);
        } else {
          let value = target.value;
          if (kind === "boolean") value = value === "true";
          if (kind === "number") {
            if (!value.trim() || !Number.isFinite(Number(value))) throw new Error();
            value = Number(value);
          }
          if (kind === "json") value = JSON.parse(value);
          map[key] = value;
        }
        target.setCustomValidity("");
        target.classList.remove("invalid");
        this.jsonErrors.delete(errorKey);
        this.invalidFields?.delete(errorKey);
      } catch {
        const message = "Enter a unique field name or a valid value for this type.";
        target.setCustomValidity(message);
        target.classList.add("invalid");
        this.jsonErrors.add(errorKey);
        this.invalidFields?.set(errorKey, { value: target.value, message });
      }
      this.markDirty();
      return;
    }
    if (target.dataset.conditionTemplate) {
      const path = target.dataset.conditionTemplate;
      const value = target.value;
      setPath(this.draft, path, value || (path === "active" || path.startsWith("alerts.") ? "" : undefined));
      const state = this.conditionEditors.get(path);
      state.source = getPath(this.draft, path);
      this.markDirty();
      return;
    }
    if (target.dataset.conditionField) {
      const path = target.dataset.conditionPath;
      const state = this.conditionEditors.get(path);
      const rule = target.dataset.rule ? getPath(state.root, target.dataset.rule) : state.root;
      const key = target.dataset.conditionField;
      if (key === "type") setPath(state.root, target.dataset.rule, newCondition(target.value));
      else rule[key] = target.value;
      this.writeCondition(path);
      if (key === "type") {
        const location = target.dataset.rule;
        this.renderFields();
        this.form.querySelector(`[data-condition-path="${path}"][data-rule="${location}"]`)?.focus();
      }
      return;
    }
    if (target.id === "json") {
      this.jsonBuffer = target.value;
      this.jsonBufferDirty = target.value !== JSON.stringify(clean(this.draft), null, 2);
      this.find("json-message").textContent = this.jsonBufferDirty ? "JSON edits are not applied yet." : "Designer and form settings use this same definition.";
      this.recordHistory();
      this.updateSaveState();
      return;
    }
    if (target.dataset.json) {
      const text = target.value.trim();
      try {
        const value = text ? JSON.parse(text) : undefined;
        if (value !== undefined && (typeof value !== "object" || Array.isArray(value))) throw new Error();
        setPath(this.draft, target.dataset.json, value);
        this.jsonErrors.delete(target.dataset.json);
        this.invalidFields?.delete(target.dataset.json);
        target.classList.remove("invalid");
        target.setCustomValidity("");
      } catch {
        this.jsonErrors.add(target.dataset.json);
        this.invalidFields?.set(target.dataset.json, { value: target.value, message: "Enter a JSON object." });
        target.classList.add("invalid");
      }
      this.markDirty();
      return;
    }
    const path = target.dataset.path;
    if (!path) return;
    let value;
    if ("defaultOn" in target.dataset) value = target.checked ? undefined : false;
    else if (target.type === "checkbox") value = target.checked || undefined;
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
    const group = input.closest(".swatch-field");
    group?.querySelectorAll(".swatch").forEach((node) => node.setAttribute("aria-pressed", String(node.dataset.value === (value || ""))));
    if (group) {
      group.querySelector(".colour-value").textContent = colourName(value);
      const picker = group.querySelector("[data-native-color]");
      if (dotColor(value)) picker.value = dotColor(value);
    }
  }

  updateSaveState() {
    this.updateHistoryControls();
    const state = this.find("save-state");
    if (!state) return;
    const text = this.readonly ? "Read only" : this.jsonBufferDirty ? "JSON not applied" : this.dirty ? (this.isNew ? "New draft" : "Unsaved") : "Saved";
    state.innerHTML = `<span class="state-dot"></span>${text}`;
    state.classList.toggle("dirty", (this.dirty || this.jsonBufferDirty) && !this.readonly);
    const discard = this.find("discard");
    if (discard) discard.hidden = !this.dirty && !this.jsonBufferDirty;
    const test = this.find("test-run");
    if (test) {
      test.disabled = this.dirty || this.jsonBufferDirty || this.mutating || !this.previewResult?.content;
      const note = this.find("test-run-note");
      const result = !this.dirty && this.testNote;
      note.textContent = this.jsonBufferDirty ? "Apply your JSON edits before testing on a phone." : this.dirty ? "Save your changes to show them on a phone."
        : result ? result.text : "Sends the selected preview to this activity’s phones for 2 minutes. Test buttons do not run actions.";
      note.classList.toggle("error", Boolean(result?.error));
    }
  }

  markDirty() {
    this.dirty = true;
    this.previewVersion++;
    this.previewResult = null;
    for (const node of this.find("phone")?.querySelectorAll("[data-design-index]") || []) {
      for (const attribute of ["data-design-index", "role", "tabindex", "aria-label", "aria-pressed"]) node.removeAttribute(attribute);
    }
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
    if (this.designerOpen) this.renderDesignerLayers();
    const json = this.find("json");
    if (json && !this.jsonBufferDirty) json.value = JSON.stringify(clean(this.draft), null, 2);
    this.recordHistory();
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
  #phones { background: var(--surface); color: inherit; border: 1px solid var(--line); border-radius: 16px;
    width: min(900px, calc(100% - 32px)); max-width: none; max-height: calc(100dvh - 32px); padding: 0; box-sizing: border-box;
    box-shadow: 0 24px 80px #0006; }
  #phones::backdrop { background: #0008; }
  .phones-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 20px;
    position: sticky; top: 0; background: var(--surface); border-bottom: 1px solid var(--line); z-index: 1; }
  .phones-body { padding: 0 20px 12px; }
  #phones-notice:not(:empty) { padding: 12px 20px; }
  #phones-notice.error { color: var(--error); }
  .phones-help { margin: 12px 4px; font-size: 13px; }
  .phone-row { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(140px, .8fr); gap: 12px; align-items: end; padding: 12px 4px; border-top: 1px solid var(--line); }
  .phone-row:first-of-type { border-top: 0; }
  .phone-meta { min-width: 0; }
  .phone-meta strong, .phone-meta small { display: block; overflow-wrap: anywhere; }
  .phone-meta small { margin-top: 3px; }
  .phone-actions { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 8px; }
  .summary-card, #library, #workspace { background: var(--surface); border: 1px solid var(--line); border-radius: 16px; min-width: 0; }
  .summary-card { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px; padding: 10px 12px; }
  .summary-card > div:nth-child(2) { flex: 1; min-width: 120px; overflow-wrap: anywhere; }
  .summary-card .summary-icon { width: 30px; height: 30px; border-radius: 9px; }
  .summary-card > .summary-link, .summary-card > .summary-links { margin-left: auto; }
  .summary-link { display: inline-flex; align-items: center; gap: 4px; padding: 0; min-height: 44px; margin: 0; background: none; color: inherit; text-decoration: underline; text-decoration-color: var(--accent); text-underline-offset: 3px; font-size: 12px; }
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
  .summary-card strong { display: block; font-size: 15px; margin: 1px 0; overflow-wrap: anywhere; }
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

  /* Optional advanced designer; the standard editor remains the default. */
  .designer-launch { margin: 16px 0 0; border: 1px solid var(--soft-line); border-radius: 12px; }
  .designer-launch > summary { display: flex; align-items: center; gap: 8px; padding: 10px 12px; cursor: pointer; color: var(--muted); font-size: 13px; }
  .designer-launch > summary ha-icon { --mdc-icon-size: 18px; }
  .designer-entry { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 12px 12px; }
  .designer-entry small { display: block; }
  #designer { position: fixed; inset: 0; width: min(1640px, calc(100vw - 32px)); max-width: none; height: min(1040px, calc(100dvh - 32px)); max-height: none;
    margin: auto; padding: 0; border: 1px solid var(--line); border-radius: 18px; background: var(--surface); color: var(--primary-text-color); overflow: hidden; box-shadow: 0 24px 100px #0007; }
  #designer[open] { display: flex; flex-direction: column; }
  #designer::backdrop { background: #000a; backdrop-filter: blur(4px); }
  .designer-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 18px 22px; border-bottom: 1px solid var(--line); flex: none; }
  .designer-heading-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; }
  .designer-heading h2 { font-size: 23px; margin: 2px 0; }
  .designer-heading p, .designer-library > div > p, .designer-selection-heading p { color: var(--muted); font-size: 12px; margin: 0; }
  .designer-eyebrow { font-size: 11px; color: var(--accent); font-weight: 700; text-transform: uppercase; letter-spacing: .08em; }
  #designer-notice:empty { display: none; }
  #designer-notice { margin: 0; padding: 10px 22px; background: var(--tint); flex: none; }
  .designer-layout { display: grid; grid-template-columns: 230px minmax(280px, 1fr) 370px; min-height: 0; flex: 1; }
  .designer-library { padding: 20px 14px; border-right: 1px solid var(--line); overflow: auto; min-width: 0; }
  .designer-library h3, .designer-selection-heading h3 { margin: 0 0 4px; font-size: 15px; }
  .designer-palette { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 16px 0 22px; }
  .designer-palette-block { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; min-height: 68px; min-width: 0;
    padding: 10px 4px; border: 1px solid var(--soft-line); border-radius: 10px; background: var(--raised); font-size: 12px; }
  .designer-palette-block:hover:not(:disabled) { background: var(--tint); border-color: var(--accent); }
  .designer-palette-block ha-icon { --mdc-icon-size: 21px; color: var(--muted); }
  .designer-layer-heading { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 10px; }
  .designer-layer-heading > span { font-size: 11px; color: var(--muted); }
  .designer-layer-list { display: grid; gap: 8px; margin-bottom: 12px; }
  .designer-layer { border: 1px solid var(--soft-line); border-radius: 10px; overflow: hidden; background: var(--raised); min-width: 0; }
  .designer-layer.selected { border-color: var(--accent); background: var(--tint); }
  .designer-layer-select { display: flex; align-items: center; gap: 6px; text-align: left; width: 100%; padding: 9px 8px 4px; background: transparent; min-width: 0; }
  .designer-layer-select > span { display: grid; min-width: 0; }
  .designer-layer-select strong { font-size: 12px; }
  .designer-layer-select small { font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .designer-layer-select > ha-icon { --mdc-icon-size: 16px; color: var(--muted); }
  .designer-layer-controls { display: flex; justify-content: flex-end; padding: 0 5px 4px; }
  .designer-layer-controls .small { width: 30px; min-height: 30px; height: 30px; }
  .designer-drop-end { padding: 14px 8px; border: 1px dashed var(--line); border-radius: 9px; color: var(--muted); font-size: 11px; text-align: center; }
  #designer-canvas { overflow: auto; padding: 20px; min-width: 0; background-color: var(--field);
    background-image: radial-gradient(var(--line) .6px, transparent .6px); background-size: 16px 16px; }
  #designer-canvas .preview-column { position: static; max-height: none; border: 0; padding: 0; background: transparent; width: min(100%, 444px); margin: 0 auto; overflow: visible; }
  #designer-canvas .phone { min-height: 460px; }
  #designer-canvas .preview-head h3 { font-size: 14px; }
  #designer-canvas [data-design-index] { cursor: pointer; border-radius: 3px; }
  #designer-canvas [data-design-index]:hover { outline: 1px dashed #74b4ff; outline-offset: 2px; }
  #designer-canvas [data-design-index][aria-pressed="true"], #designer-canvas [data-design-index]:focus-visible { outline: 2px solid #74b4ff; outline-offset: 2px; }
  #designer-inspector { padding: 16px; border-left: 1px solid var(--line); overflow: auto; min-width: 0; }
  #designer-inspector:focus { outline: none; }
  .designer-tabs { display: flex; gap: 4px; margin: 0 0 20px; border-bottom: 1px solid var(--line); padding-bottom: 8px; }
  .designer-tabs button { background: transparent; flex: 1; border-radius: 8px; font-size: 12px; padding: 8px 5px; }
  .designer-tabs button[aria-pressed="true"] { background: var(--tint); color: var(--accent); }
  .designer-selection-heading { margin-bottom: 4px; }
  #designer-inspector .grid, #designer-inspector .grid.three { grid-template-columns: minmax(0, 1fr); }
  #designer-inspector .block > summary { padding: 8px; }
  #designer-inspector .block-body { padding: 8px 10px 14px; }
  #designer-inspector .block-title strong { font-size: 12px; }
  #designer-inspector .block-controls { flex-wrap: wrap; }
  #designer-inspector .condition-toolbar, #designer-inspector .condition-fields, #designer-inspector .action-entry { display: flex; flex-direction: column; align-items: stretch; }
  #designer-canvas .designer-launch, #designer-inspector .designer-launch { display: none; }
  .designer-empty { padding: 12px; color: var(--muted); }
  .designer-empty h3 { color: var(--primary-text-color); }
  #designer-budget { display: block; width: 100%; height: 10px; margin: -4px 0 12px; accent-color: var(--accent); }
  #designer-budget.over-budget { accent-color: var(--error); }
  #designer-footer { border-top: 1px solid var(--line); flex: none; }
  #designer-footer .savebar { position: static; margin: 0; border: 0; }
  #designer-footer .jump { display: none; }
  @media (max-width: 1080px) {
    .designer-layout { grid-template-columns: 190px minmax(230px, 1fr) 300px; }
    #designer-canvas { padding: 14px; }
  }
  @media (max-width: 800px) {
    #designer { width: calc(100vw - 12px); height: calc(100dvh - 12px); border-radius: 12px; }
    .designer-heading { padding: 12px; align-items: flex-start; flex-wrap: wrap; }
    .designer-heading-actions { width: 100%; justify-content: space-between; }
    .designer-heading h2 { font-size: 18px; }
    .designer-heading > button { font-size: 12px; padding: 8px; }
    .designer-layout { display: flex; flex-direction: column; overflow: auto; }
    .designer-library, #designer-canvas, #designer-inspector { overflow: visible; flex: none; border: 0; }
    .designer-library { order: 2; border-bottom: 1px solid var(--line); }
    #designer-canvas { order: 1; }
    #designer-inspector { order: 3; }
    .designer-palette { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .designer-layer-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .designer-drop-end { grid-column: 1 / -1; }
    .designer-entry { align-items: flex-start; flex-direction: column; }
  }

  .draft-history { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 0 16px 12px; }
  .draft-history > button { padding: 6px 10px; min-height: 36px; font-size: 12px; gap: 5px; }
  .draft-history > button ha-icon { --mdc-icon-size: 17px; }
  .draft-history small { font-size: 11px; color: var(--muted); margin-left: 4px; }
  .designer-heading-actions .draft-history { margin: 0; }
  #edit-history { background: var(--surface); color: inherit; border: 1px solid var(--line); border-radius: 16px; padding: 0;
    width: min(520px, calc(100% - 32px)); max-height: calc(100dvh - 32px); box-sizing: border-box; box-shadow: 0 24px 80px #0006; }
  #edit-history::backdrop { background: #0008; }
  #edit-history h2 { margin: 0; font-size: 18px; }
  .history-help { margin: 12px 20px 8px; font-size: 13px; color: var(--muted); }
  .history-list { list-style: none; margin: 0; padding: 4px 12px 12px; display: grid; gap: 4px; }
  .history-entry { width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 12px; text-align: left;
    padding: 10px 12px; border-radius: 10px; border: 1px solid transparent; background: transparent; color: inherit; cursor: pointer; font: inherit; }
  .history-entry:hover:not(:disabled), .history-entry[aria-pressed="true"] { border-color: var(--soft-line); background: var(--soft, #ffffff0d); }
  .history-entry[aria-pressed="true"] { border-color: var(--primary-color); }
  .history-entry:disabled { cursor: default; opacity: 1; }
  .history-entry strong { display: block; font-size: 14px; font-weight: 500; }
  .history-entry small { display: block; margin-top: 2px; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
  .history-entry.undone strong { color: var(--muted); }
  .history-badge { flex: none; font-size: 11px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--soft-line); color: var(--muted); }
  .history-entry[aria-current] .history-badge { color: var(--primary-color); border-color: var(--primary-color); }
  .history-confirm { position: sticky; bottom: 0; margin: 0; padding: 14px 20px; border-top: 1px solid var(--line); background: var(--surface); }
  .history-confirm p { margin: 0 0 10px; font-size: 14px; }
  .history-confirm div { display: flex; justify-content: flex-end; gap: 8px; }
  .designer-heading-actions .draft-history small { display: none; }
  .colour-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .colour-value { font-size: 11px; font-weight: 500; color: var(--muted); padding: 3px 8px; border-radius: 6px; background: var(--raised); max-width: 55%; overflow: hidden; text-overflow: ellipsis; }
  .swatch-field .swatches { gap: 2px; padding: 6px; border: 1px solid var(--soft-line); border-radius: 12px; background: var(--field); }
  .swatch-field .swatch { position: relative; width: 34px; min-width: 34px; height: 34px; min-height: 34px; border-radius: 8px; }
  .swatch-field .swatch::before { width: 24px; height: 24px; border-radius: 7px; }
  .swatch-field .swatch[aria-pressed=true] { outline: 2px solid var(--accent); outline-offset: -2px; }
  .swatch-field .swatch[aria-pressed=true]::before { transform: scale(.8); box-shadow: none; }
  .swatch-default::before { display: none; }
  .swatch-default > span { color: var(--muted); font-size: 20px; font-weight: 400; }
  .native-colour { position: relative; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 8px; background: var(--raised); cursor: pointer; overflow: hidden; }
  .native-colour input[type=color] { position: absolute; inset: 0; opacity: 0; width: 100%; height: 100%; min-height: 0; cursor: pointer; padding: 0; }
  .native-colour > span { pointer-events: none; display: flex; color: var(--accent); }
  .native-colour ha-icon { --mdc-icon-size: 18px; }
  .native-colour:focus-within { outline: 2px solid var(--accent); }
  .colour-custom > summary { font-size: 11px; color: var(--muted); cursor: pointer; padding: 4px 0; }
  .colour-custom input { margin-top: 6px; }
  .bin-art-options { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 5px; grid-column: 1 / -1; }
  .bin-art-choice { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; min-width: 0; padding: 8px 4px; border: 1px solid var(--soft-line); border-radius: 10px; background: var(--raised); }
  .bin-art-choice img { height: 40px; width: 100%; object-fit: contain; }
  .bin-art-choice span { font-size: 10px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
  .bin-art-choice[aria-pressed=true] { border-color: var(--accent); background: var(--tint); }

  /* Phone chips */
  .condition-editor { display: grid; gap: 12px; min-width: 0; }
  .condition-toolbar { display: flex; align-items: end; justify-content: space-between; gap: 12px; }
  .condition-toolbar > label { flex: 1; }
  .condition-toolbar > strong { align-self: center; }
  .condition-modes { display: flex; gap: 8px; flex-wrap: wrap; }
  .condition-modes button { padding: 8px; font-size: 13px; }
  .condition-modes button[aria-pressed=true] { background: var(--tint); border-radius: 10px; }
  .condition-modes button[aria-pressed=false] { color: var(--muted); }
  .condition-group { display: grid; gap: 12px; min-width: 0; }
  .condition-rules { display: grid; gap: 12px; border-left: 2px solid var(--line); padding-left: 14px; }
  .condition-rule, .condition-rules > .condition-group {
    display: grid; gap: 12px; padding: 14px; border: 1px solid var(--soft-line); border-radius: 12px;
    background: var(--surface); min-width: 0;
  }
  details.condition-rule { display: block; padding: 0; }
  .condition-rule-summary { display: flex; align-items: center; gap: 8px; padding: 10px 12px; cursor: pointer; list-style: none; }
  .condition-rule-summary::-webkit-details-marker { display: none; }
  .condition-rule-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; font-weight: 600; }
  .condition-rule-summary .block-icon { width: 30px; height: 30px; border-radius: 9px; }
  .condition-rule-body { display: grid; gap: 12px; padding: 0 14px 14px; }
  .condition-fields { display: grid; grid-template-columns: minmax(0, 1fr) minmax(100px, .6fr); gap: 12px; }
  .condition-fields > label:first-child { grid-column: 1 / -1; }
  .condition-add { justify-self: start; background: transparent; color: var(--accent); border: 1px dashed var(--line); padding: 10px 14px; }
  .condition-error:empty { display: none; }
  .condition-source { color: var(--muted); font-size: 12px; min-width: 0; }
  .condition-source summary { cursor: pointer; min-height: 32px; }
  .condition-source pre { white-space: pre-wrap; overflow-wrap: anywhere; margin: 0; }
  .action-summary { display: flex; align-items: center; gap: 12px; cursor: pointer; list-style: none; padding: 4px 0; }
  .action-summary::-webkit-details-marker { display: none; }
  .action-body { display: grid; gap: 16px; padding-top: 16px; min-width: 0; }
  .action-body > small, .action-map small { display: block; font-size: 12px; color: var(--muted); font-weight: 400; }
  .action-map { display: grid; gap: 12px; min-width: 0; padding-top: 14px; border-top: 1px solid var(--soft-line); }
  .action-entry { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 44px; gap: 8px; align-items: end; }
  .action-entry > label:nth-child(3) { grid-column: 1 / 3; }
  .action-entry > button { grid-column: 3; grid-row: 2; }
  .action-advanced { font-size: 13px; }
  .action-advanced summary { cursor: pointer; padding: 10px 0; color: var(--muted); }
  .action-advanced label { margin-top: 10px; }
  .action-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; border-top: 1px solid var(--soft-line); padding-top: 8px; }
  .condition-rule small { font-size: 12px; color: var(--muted); }
  .visible > .condition-editor { margin-top: 12px; }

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
  .block-title strong { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .block-title .block-kind { color: var(--accent); font-size: 12px; font-weight: 600; }
  .block-title small ha-icon { --mdc-icon-size: 13px; vertical-align: middle; }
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
  .preview-options { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
  .preview-options label { flex: 1; min-width: 90px; font-size: 11px; color: var(--muted); }
  .preview-options select { display: block; width: 100%; margin-top: 4px; font-size: 12px; padding: 6px; min-height: 36px; }
  #phone { width: 100%; overflow: hidden; }
  #phone .phone { max-width: none; margin: 0 auto; }
  .live-card { display: block; border: 0; overflow: hidden; background: #141c21; color: #f5f8ff;
    font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif; font-size: 15px; line-height: 1.2; }
  .pv-content { display: flex; flex-direction: column; gap: 9px; --pv-scale: 1; }
  .pv-content[hidden] { display: none; }
  .pv-content > * { flex-shrink: 0; }
  .pv-content .pv-title { font-size: calc(17px * var(--pv-scale)); line-height: 1.2; }
  .pv-content .pv-title, .pv-status, .pv-subtitle, .pv-row, .pv-button { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pv-content .pv-subtitle, .pv-content .pv-status, .pv-content .pv-muted { font-size: calc(12px * var(--pv-scale)); }
  .pv-content .pv-text { font-size: calc(15px * var(--pv-scale)); display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; }
  .pv-content .pv-text.pv-title { font-size: calc(20px * var(--pv-scale)); }
  .pv-content .pv-text.pv-headline { font-size: calc(17px * var(--pv-scale)); }
  .pv-content .pv-text.pv-caption { font-size: calc(12px * var(--pv-scale)); }
  .pv-content .pv-row { font-size: calc(12px * var(--pv-scale)); min-width: 0; }
  .pv-row > * { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .pv-row > strong { flex-shrink: 0; max-width: 65%; }
  .pv-content .pv-timer { font-size: calc(20px * var(--pv-scale)); }
  .pv-progress, .pv-rows { display: flex; flex-direction: column; gap: 4px; }
  .pv-bar { height: 4px; flex: 1; min-width: 12px; }
  .pv-progress > .pv-bar { flex: none; }
  .pv-progress-inline { display: flex; align-items: center; gap: 6px; min-width: 0; font-size: calc(11px * var(--pv-scale)); }
  .pv-progress-inline > strong { white-space: nowrap; }
  .pv-work { display: grid; grid-template-columns: minmax(0, 1fr) 90px; gap: 10px; align-items: center; }
  .pv-content .pv-button { padding: 8px 0; line-height: 1.2; font-size: calc(12px * var(--pv-scale)); min-width: 0; }
  .pv-content .pv-tile { display: flex; flex-direction: column; align-items: center; padding: 8px; border: 0; gap: 3px; }
  .pv-tile-copy { min-width: 0; width: 100%; text-align: center; }
  .pv-tile-copy strong { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; min-height: calc(28.8px * var(--pv-scale)); font-size: calc(12px * var(--pv-scale)); }
  .pv-tile-copy small { display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: calc(11px * var(--pv-scale)); }
  .pv-content .pv-image { height: 44px; flex: none; }
  .pv-content .pv-dot { height: 20px; flex: none; }
  .pv-content[data-density="1"] { gap: 6px; }
  .pv-content[data-density="2"] { gap: 2px; }
  .pv-content[data-density="1"] .pv-subtitle, .pv-content[data-density="2"] .pv-subtitle { display: none; }
  .pv-content[data-density="1"] .pv-badge { width: 26px; height: 26px; }
  .pv-content[data-density="2"] .pv-badge { width: 20px; height: 20px; }
  .pv-content[data-density="2"] .pv-badge ha-icon { --mdc-icon-size: 13px; }
  .pv-content[data-density="2"] .pv-title { font-size: calc(12px * var(--pv-scale)); }
  .pv-content[data-density="2"] .pv-text { font-size: calc(11px * var(--pv-scale)); -webkit-line-clamp: 1; }
  .pv-content[data-density="2"] .pv-text.pv-title { font-size: calc(20px * var(--pv-scale)); }
  .pv-content[data-density="2"] .pv-text.pv-headline { font-size: calc(17px * var(--pv-scale)); }
  .pv-content[data-density="2"] .pv-row { font-size: calc(11px * var(--pv-scale)); }
  .pv-content[data-density="1"] .pv-timer, .pv-content[data-density="2"] .pv-timer { font-size: calc(11px * var(--pv-scale)); }
  .pv-content[data-density="1"] .pv-button { padding-block: 6px; }
  .pv-content[data-density="2"] .pv-button { padding-block: 4px; font-size: calc(11px * var(--pv-scale)); }
  .pv-content[data-density="1"] .pv-image { height: 34px; }
  .pv-content[data-density="2"] .pv-image { height: 14px; }
  .pv-content[data-density="2"].pv-roomy-art .pv-image { height: 28px; }
  .pv-content[data-density="1"] .pv-tile { padding: 5px 6px; gap: 2px; }
  .pv-content[data-density="2"] .pv-tile { padding: 2px 3px; gap: 2px; }
  .pv-content[data-density="1"] .pv-tile-copy strong, .pv-content[data-density="2"] .pv-tile-copy strong { -webkit-line-clamp: 1; min-height: 0; }
  .pv-content[data-density="1"] .pv-tiles:not(.pv-wide) small, .pv-content[data-density="2"] .pv-tiles small { display: none; }
  .pv-content[data-density="1"] .pv-wide .pv-tile, .pv-content[data-density="2"] .pv-wide .pv-tile { flex-direction: row; gap: 8px; }
  .pv-wide .pv-tile-copy { text-align: left; }
  .pv-content[data-density="1"] .pv-wide .pv-image { width: 41px; }
  .pv-content[data-density="2"] .pv-wide .pv-image { width: 17px; }
  .pv-large-text .pv-content { --pv-scale: 1.35; }
  .pv-large-text .pv-content[data-density="2"] { --pv-scale: 1.24; }
  .small-card { display: none; }
  .pv-small-surface .lock-clock, .pv-small-surface .island, .pv-small-surface .live-card, .pv-small-surface .pv-url { display: none; }
  .pv-small-surface .phone-screen { padding: 24px 0; }
  .pv-small-surface .small-card { display: flex; flex-direction: column; justify-content: center; gap: 2px; box-sizing: border-box; margin: 0 auto;
    padding: 6px 10px; border-radius: 16px; overflow: hidden; background: #141c21; color: #f5f8ff; font-size: 12px; line-height: 1.2; }
  .pv-small-line { display: flex; align-items: center; gap: 5px; min-width: 0; }
  .pv-small-line .sf ha-icon { --mdc-icon-size: 14px; }
  .pv-small-line .pv-bar { flex: 1; }
  .pv-small-title, .pv-small-status strong:first-child, .pv-small-detail { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pv-small-title { font-size: 14px; }
  .pv-small-status { justify-content: space-between; }
  .pv-small-timer { font-variant-numeric: tabular-nums; }
  .switch-row { white-space: normal; align-items: flex-start; padding-block: 6px; }
  .switch-row .track { flex: none; }
  .switch-row small { display: block; font-weight: 400; margin-top: 2px; }
  .pv-expanded .lock-clock, .pv-expanded .island { display: none; }
  .pv-expanded .phone-screen { padding-top: 18px; }
  .pv-expanded .live-card { background: #000; }
  .pv-expanded .pv-content[data-density="0"] { gap: 6px; }
  .pv-expanded .pv-content[data-density="1"] .pv-image { height: 30px; }
  .sf { display: inline-flex; align-items: center; gap: 2px; font-size: 10px; }
  .sf ha-icon { --mdc-icon-size: 16px; }
  .delivery { padding-top: 14px; margin-top: 16px; border-top: 1px solid var(--line); }
  .delivery, .status-text { font-size: 13px; }
  .delivery > p, .delivery-phone p { margin: 6px 0; }
  .delivery h4 { margin: 14px 0 6px; }
  .delivery-phone { padding: 0 0 12px; border-bottom: 1px solid var(--soft-line); }
  .delivery summary, .phone-readiness summary, .setup summary { cursor: pointer; min-height: 32px; }
  .delivery-events { padding-left: 22px; }
  .delivery-events li { margin: 8px 0; }
  .delivery-events time { color: var(--muted); margin-right: 6px; }
  .phone-readiness { font-size: 13px; margin: 8px 0; }
  .phone-readiness ul { padding-left: 20px; }
  .phone-readiness li { margin: 8px 0; }
  .phone-readiness p { margin: 4px 0; }
  .phone-readiness li strong { font-size: 13px; }
  .preview-guidance { font-size: 13px; padding: 12px; border: 1px solid var(--line); border-radius: 10px; }
  .preview-guidance ul { padding-left: 20px; }
  .preview-guidance li { margin: 8px 0; }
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
    .workspace { grid-template-columns: 1fr; }
    .mobile-picker { display: flex; }
    #library .activity { display: none; }
    .phone-row { grid-template-columns: 1fr; align-items: stretch; }
    .summary { grid-template-columns: 1fr; gap: 8px; }
    .summary-card { padding: 12px; align-items: center; }
    .summary-card strong { margin: 0; font-size: 16px; }
    .summary-icon { width: 32px; height: 32px; }
    .summary-link { margin: 0; }
    .heading { align-items: flex-start; flex-direction: column; }
    .toolbar { padding-inline: 12px; }
    .icon-button.small { min-width: 44px; min-height: 44px; }
  }
  @container editor (max-width: 520px) {
    .condition-toolbar { flex-wrap: wrap; }
    .condition-modes { gap: 2px; }
    .condition-rules { padding-left: 8px; }
    .condition-rule, .condition-rules > .condition-group { padding: 10px; }
    .condition-fields { grid-template-columns: minmax(0, 1fr); }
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
