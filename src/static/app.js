"use strict";

/*
 * The Tribunal UI.
 *
 * Security contract: every node is built by el() with textContent. Model and user text is
 * never parsed as markup and never becomes a URL.
 * Editorial contract: the three rulings are shown separately and never merged or counted.
 */

// Kept in step with the Python constants by tests/test_frontend_ui.py.
const ADVOCATE_ROLE_IDS = ["jon_snow", "tyrion_lannister", "daenerys_targaryen", "grey_worm"];
const JUDGE_ROLE_IDS = ["judge_a_kant", "judge_b_mill", "judge_c_arendt"];
const TERMINAL_RUN_STATUSES = [
  "COMPLETED",
  "FAILED_STAGE_1",
  "PARTIAL_FAILURE",
  "BUDGET_EXCEEDED"
];
const JUDGEABLE_RUN_STATUSES = ["COMPLETED", "PARTIAL_FAILURE", "BUDGET_EXCEEDED"];
const JUDGE_SECTION_ORDER = [
  "question_analysis",
  "verdict",
  "main_principle",
  "reasons",
  "strongest_objection",
  "response_to_objection",
  "doubt"
];

const RUN_STREAM_EVENTS = ["run_status", "agent_status", "gate_b_result", "run_terminal"];
const GATE_B_LEDGER_SUFFIX = ":gate_b";
const FREE_PRESET = "free";
// The asset pack's two versions. validate_assets enforces these model counts in config.
const PRESET_VERSIONS = {
  economy: { name: "Version 1", llms: 1 },
  diverse_panel: { name: "Version 2", llms: 7 }
};

const ACTIVE_AGENT_STATUSES = ["RUNNING", "VALIDATING", "RETRYING"];
const MAX_GATE_A_RETRIES = 2;
const MAX_CLOSING_WORDS = 120;
const MAX_BODY_BYTES = 64 * 1024;
const ARCHIVE_PAGE_SIZE = 50;
const RECONNECT_DELAYS_MS = [1000, 2000, 4000, 8000, 15000];
const RUN_ID_PATTERN = /^[A-Za-z0-9-]{1,64}$/;

const ROLE_LABELS = {
  jon_snow: "Jon Snow",
  tyrion_lannister: "Tyrion Lannister",
  daenerys_targaryen: "Daenerys Targaryen",
  grey_worm: "Grey Worm",
  judge_a_kant: "Judge A (Kant)",
  judge_b_mill: "Judge B (Mill)",
  judge_c_arendt: "Judge C (Arendt)"
};

const GATE_B_CHECK_LABELS = {
  fact_citation_fidelity: "Claims match the cited facts",
  must_admit_present: "Covers what the role must address",
  must_not_respected: "Stays within the role's limits",
  fair_opposition: "States the opposing case fairly",
  no_hindsight: "No hindsight",
  guesses_labeled: "Guesses are labelled"
};

const RUN_STATUS_LABELS = {
  QUEUED: "Queued",
  RUNNING_STAGE_1: "Stage 1 running",
  RUNNING_STAGE_2: "Stage 2 running",
  RUNNING_GATE_B: "Gate B audits running",
  COMPLETED: "Completed",
  FAILED_STAGE_1: "Failed in Stage 1",
  PARTIAL_FAILURE: "Partial failure",
  BUDGET_EXCEEDED: "Budget exceeded"
};

const state = {
  canonicalCase: null,
  activeCase: null, // Parsed Charge Sheet, or null while the editor holds invalid input.
  models: null,
  spend: null,
  submitting: false,
  gateBTouched: false, // True once the user sets the Gate B checkbox by hand.
  freshRunId: null,
  session: null, // Everything about the open run. Replaced whenever another run opens.
  openDisclosures: new Set()
};

/* ---------- DOM helpers ---------- */

function byId(id) {
  return document.getElementById(id);
}

function el(tag, options = {}, ...children) {
  const node = document.createElement(tag);
  if (options.className) {
    node.className = options.className;
  }
  if (options.text !== undefined && options.text !== null) {
    node.textContent = String(options.text);
  }
  for (const [name, value] of Object.entries(options.attrs || {})) {
    if (/^(on|style$|srcdoc$|src$|href$)/i.test(name)) {
      throw new Error(`Refusing to set attribute: ${name}`);
    }
    if (value === true) {
      node.setAttribute(name, "");
    } else if (value !== false && value !== null && value !== undefined) {
      node.setAttribute(name, String(value));
    }
  }
  for (const [eventName, handler] of Object.entries(options.on || {})) {
    node.addEventListener(eventName, handler);
  }
  append(node, children);
  return node;
}

function append(node, children) {
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false) {
      node.append(child);
    }
  }
}

function fill(node, ...children) {
  node.replaceChildren();
  append(node, children);
}

/** A <details> whose open state survives re-rendering. */
function disclosure(key, summary, ...children) {
  const node = el(
    "details",
    { className: "disclosure", attrs: { open: state.openDisclosures.has(key) } },
    el("summary", { text: summary }),
    ...children
  );
  node.addEventListener("toggle", () => {
    if (node.open) {
      state.openDisclosures.add(key);
    } else {
      state.openDisclosures.delete(key);
    }
  });
  return node;
}

function definitionList(entries) {
  const list = el("dl", { className: "facts-list" });
  for (const [term, value] of entries) {
    list.append(el("dt", { text: term }), el("dd", { text: value }));
  }
  return list;
}

function errorList(lines) {
  return el("ul", { className: "error-list" }, lines.map((line) => el("li", { text: line })));
}

function announce(message) {
  byId("live-region").textContent = message;
}

/* ---------- Formatting ---------- */

function formatUsd(value, digits = 4) {
  return `$${Number(value).toFixed(digits)}`;
}

function formatMs(value) {
  if (value === null || value === undefined) {
    return "—";
  }
  return `${Math.round(value).toLocaleString("en-US")} ms`;
}

function formatCount(value) {
  return Number(value).toLocaleString("en-US");
}

function formatTime(iso) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? String(iso)
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function formatWait(seconds) {
  if (seconds < 90) {
    return `${seconds} seconds`;
  }
  return `${Math.ceil(seconds / 60)} minutes`;
}

function countWords(text) {
  return text.split(/\s+/).filter(Boolean).length;
}

function roleLabel(roleId) {
  if (roleId.endsWith(GATE_B_LEDGER_SUFFIX)) {
    return `${roleLabel(roleId.slice(0, -GATE_B_LEDGER_SUFFIX.length))} (Gate B)`;
  }
  return ROLE_LABELS[roleId] || roleId;
}

function isTerminal(status) {
  return TERMINAL_RUN_STATUSES.includes(status);
}

function isActiveAgent(status) {
  return ACTIVE_AGENT_STATUSES.includes(status);
}

/* ---------- HTTP ---------- */

class ApiError extends Error {
  constructor(status, lines, extra = {}) {
    super(lines.join(" "));
    this.status = status;
    this.lines = lines;
    this.retryAfter = extra.retryAfter || null;
    this.detail = extra.detail || null;
  }
}

/** Turn a FastAPI error location into a readable path such as agreed_facts[0].text. */
function formatErrorLocation(loc) {
  return loc
    .filter((part) => part !== "body" && part !== "charge_sheet")
    .reduce(
      (path, part) =>
        typeof part === "number" ? `${path}[${part}]` : path ? `${path}.${part}` : String(part),
      ""
    );
}

function errorLines(detail, status) {
  if (typeof detail === "string") {
    return [detail];
  }
  if (Array.isArray(detail)) {
    return detail.map((item) => {
      const path = formatErrorLocation(Array.isArray(item.loc) ? item.loc : []);
      return path ? `${path}: ${item.msg}` : String(item.msg);
    });
  }
  if (detail && typeof detail.message === "string") {
    return [detail.message];
  }
  return [`The server returned HTTP ${status}.`];
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      method: options.method || "GET",
      headers: options.body ? { "Content-Type": "application/json" } : {},
      body: options.body,
      cache: "no-store"
    });
  } catch {
    throw new ApiError(0, ["Could not reach the server. Check that it is running, then retry."]);
  }
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail = payload ? payload.detail : null;
    const lines = errorLines(detail, response.status);
    const retryAfter = Number.parseInt(response.headers.get("Retry-After") || "", 10);
    if (response.status === 429 && retryAfter > 0) {
      lines.splice(0, lines.length, `Rate limit reached. Try again in ${formatWait(retryAfter)}.`);
    }
    throw new ApiError(response.status, lines, { retryAfter, detail });
  }
  if (payload === null) {
    throw new ApiError(response.status, ["The server sent a response that is not valid JSON."]);
  }
  return payload;
}

function linesFromError(error) {
  if (error instanceof ApiError) {
    return error.lines;
  }
  console.error(error);
  return [`Unexpected error in the page: ${error.message}`];
}

/** Adopt the fresh spend figures that a 402 response carries. */
function noteBudgetError(error) {
  if (error instanceof ApiError && error.status === 402 && error.detail) {
    if (error.detail.spend_summary) {
      setSpend(error.detail.spend_summary);
    }
  }
}

/* ---------- Spend ---------- */

function systemCapReached() {
  const exceeded = state.spend ? state.spend.exceeded_caps : [];
  return exceeded.includes("daily") || exceeded.includes("lifetime");
}

function setSpend(spend) {
  state.spend = spend;
  const row = (capName, label, spent, cap) => {
    const exceeded = spend.exceeded_caps.includes(capName);
    const warning = !exceeded && spend.alert_caps.includes(capName);
    const suffix = exceeded ? " · cap reached" : warning ? ` · over ${spend.alert_pct}%` : "";
    return el(
      "span",
      {
        className: `spend-row${exceeded ? " is-exceeded" : warning ? " is-warning" : ""}`
      },
      el("span", { className: "spend-label", text: label }),
      el("strong", { text: `${formatUsd(spent)} / ${formatUsd(cap, 2)}${suffix}` })
    );
  };
  fill(
    byId("spend-pill"),
    row("daily", "Today (UTC)", spend.daily_spend_usd, spend.daily_system_cap_usd),
    row("lifetime", "Lifetime", spend.lifetime_spend_usd, spend.lifetime_system_cap_usd)
  );

  const banner = byId("budget-banner");
  banner.hidden = !systemCapReached();
  if (systemCapReached()) {
    fill(
      banner,
      el("strong", { text: "BUDGET CAP REACHED — new runs and retries are paused." }),
      " This applies to every preset, including free. Past runs stay readable."
    );
  } else {
    fill(banner);
  }
  updateConvene();
  if (state.session && state.session.detail) {
    renderCards(state.session);
  }
}

async function loadModels() {
  const models = await api("/api/models");
  const firstLoad = state.models === null;
  state.models = models;
  if (firstLoad) {
    const select = byId("preset-select");
    fill(
      select,
      Object.entries(models.presets).map(([name, preset]) =>
        el("option", { text: `${preset.label} (${name})`, attrs: { value: name } })
      )
    );
    select.value = models.default_preset;
    handlePresetChange();
  }
  setSpend(models.spend_summary);
}

async function refreshSpend() {
  try {
    await loadModels();
  } catch (error) {
    fill(
      byId("spend-pill"),
      el("span", { className: "spend-row is-exceeded", text: "Spend unavailable" })
    );
    if (state.models === null) {
      fill(byId("convene-status"), errorList(linesFromError(error)));
    }
  }
}

function renderPresetDescription() {
  const name = byId("preset-select").value;
  const preset = state.models ? state.models.presets[name] : null;
  const cue = versionCue(name);
  byId("preset-version").textContent = cue;
  byId("preset-version").hidden = cue === "";
  byId("preset-description").textContent = preset ? preset.description : "";
}

/**
 * Name the version a preset implements, or "" for presets that are neither. Once all 7
 * participants have answered, the count comes from the models that actually answered.
 */
function versionCue(presetName, detail = null) {
  const version = Object.hasOwn(PRESET_VERSIONS, presetName) ? PRESET_VERSIONS[presetName] : null;
  if (version === null) {
    return "";
  }
  let llms = version.llms;
  if (detail && allCards(detail).every((card) => card.status === "PASSED" && card.model_id)) {
    llms = new Set(allCards(detail).map((card) => card.model_id)).size;
  }
  return `${version.name} · ${llms} ${llms === 1 ? "LLM" : "LLMs"}`;
}

// Audits double the calls of a run, so they start off where requests are rationed.
function handlePresetChange() {
  renderPresetDescription();
  if (!state.gateBTouched) {
    byId("gate-b-toggle").checked = byId("preset-select").value !== FREE_PRESET;
  }
}

/* ---------- Case editor ---------- */

/** Mirror the server's ChargeSheet limits. The server stays authoritative. */
function validateChargeSheet(sheet) {
  const errors = [];
  if (sheet === null || typeof sheet !== "object" || Array.isArray(sheet)) {
    return ["The Charge Sheet must be a JSON object."];
  }

  const checkText = (value, path, max, { optional = false, allowEmpty = false } = {}) => {
    if (optional && (value === undefined || value === null)) {
      return false;
    }
    if (typeof value !== "string") {
      errors.push(value === undefined ? `${path}: is required.` : `${path}: must be text.`);
      return false;
    }
    const length = Array.from(value.trim()).length;
    if (length === 0 && !allowEmpty) {
      errors.push(`${path}: must not be empty.`);
      return false;
    }
    if (length > max) {
      errors.push(`${path}: is ${length} characters; the limit is ${max}.`);
      return false;
    }
    return true;
  };
  const checkList = (value, path, min, max) => {
    if (!Array.isArray(value)) {
      errors.push(value === undefined ? `${path}: is required.` : `${path}: must be a list.`);
      return [];
    }
    if (value.length < min || value.length > max) {
      errors.push(`${path}: needs ${min} to ${max} items; it has ${value.length}.`);
    }
    return value;
  };
  const checkKeys = (value, path, allowed) => {
    if (value === null || typeof value !== "object" || Array.isArray(value)) {
      errors.push(`${path}: must be an object.`);
      return false;
    }
    for (const key of Object.keys(value)) {
      if (!allowed.includes(key)) {
        errors.push(`${path ? `${path}.` : ""}${key}: is not a known field.`);
      }
    }
    return true;
  };

  const requiredText = {
    case_id: 128,
    title: 200,
    source_scope: 500,
    defendant: 200,
    deceased_or_subject: 200,
    act: 500,
    question: 1000
  };
  checkKeys(sheet, "", [
    ...Object.keys(requiredText),
    "allowed_verdicts",
    "type_of_judgment",
    "agreed_facts",
    "open_questions",
    "note_to_judges",
    "evidence_rules",
    "disallowed_sources"
  ]);
  for (const [name, max] of Object.entries(requiredText)) {
    checkText(sheet[name], name, max);
  }
  checkText(sheet.type_of_judgment, "type_of_judgment", 1000, { optional: true, allowEmpty: true });
  checkText(sheet.note_to_judges, "note_to_judges", 2000, { optional: true, allowEmpty: true });

  if (sheet.allowed_verdicts !== undefined) {
    const seen = new Set();
    checkList(sheet.allowed_verdicts, "allowed_verdicts", 2, 10).forEach((label, index) => {
      const path = `allowed_verdicts[${index}]`;
      if (!checkText(label, path, 64)) {
        return;
      }
      const cleaned = label.trim();
      if (!/^[A-Za-z0-9 _\-/]+$/.test(cleaned)) {
        errors.push(`${path}: use only letters, digits, spaces, "_", "-" and "/".`);
      }
      if (seen.has(cleaned)) {
        errors.push(`${path}: repeats "${cleaned}".`);
      }
      seen.add(cleaned);
    });
  }

  const factIds = new Set();
  checkList(sheet.agreed_facts, "agreed_facts", 2, 25).forEach((fact, index) => {
    const path = `agreed_facts[${index}]`;
    if (!checkKeys(fact, path, ["id", "text"])) {
      return;
    }
    if (checkText(fact.id, `${path}.id`, 8)) {
      const id = fact.id.trim();
      if (!/^F\d+$/.test(id)) {
        errors.push(`${path}.id: must look like F1.`);
      }
      if (factIds.has(id)) {
        errors.push(`${path}.id: repeats ${id}.`);
      }
      factIds.add(id);
    }
    checkText(fact.text, `${path}.text`, 1000);
  });

  if (sheet.open_questions !== undefined) {
    checkList(sheet.open_questions, "open_questions", 0, 25).forEach((item, index) => {
      const path = `open_questions[${index}]`;
      if (checkKeys(item, path, ["topic", "question"])) {
        checkText(item.topic, `${path}.topic`, 200);
        checkText(item.question, `${path}.question`, 1000);
      }
    });
  }
  for (const name of ["evidence_rules", "disallowed_sources"]) {
    if (sheet[name] !== undefined) {
      checkList(sheet[name], name, 0, 25).forEach((rule, index) => {
        checkText(rule, `${name}[${index}]`, 1000, { allowEmpty: true });
      });
    }
  }
  return errors;
}

function readEditor() {
  let sheet;
  try {
    sheet = JSON.parse(byId("case-editor").value);
  } catch (error) {
    return { sheet: null, errors: [`Not valid JSON: ${error.message}`] };
  }
  const errors = validateChargeSheet(sheet);
  return { sheet: errors.length ? null : sheet, errors };
}

function handleEditorChange() {
  const { sheet, errors } = readEditor();
  state.activeCase = sheet;
  const status = byId("editor-status");
  byId("case-editor").setAttribute("aria-invalid", String(errors.length > 0));
  if (errors.length) {
    fill(
      status,
      el("p", {
        className: "error-text",
        text: "Fix these before convening. The case shown above is the last valid version."
      }),
      errorList(errors)
    );
  } else {
    fill(status, el("p", { className: "muted", text: "Valid Charge Sheet." }));
    renderCaseSummary(sheet);
  }
  updateConvene();
}

function renderCaseSummary(sheet) {
  fill(
    byId("case-summary"),
    el("p", { className: "eyebrow", text: `Case ${sheet.case_id}` }),
    el("h3", { text: sheet.title, attrs: { id: "case-title" } }),
    el("p", { className: "case-question", text: sheet.question }),
    definitionList([
      ["Defendant", sheet.defendant],
      ["Act", sheet.act],
      ["Source", sheet.source_scope]
    ]),
    el("h4", { text: "Case Facts" }),
    el(
      "ol",
      { className: "fact-list" },
      sheet.agreed_facts.map((fact) =>
        el(
          "li",
          {},
          el("span", { className: "fact-id", text: fact.id }),
          el("span", { text: fact.text })
        )
      )
    )
  );
}

function resetEditor() {
  if (state.canonicalCase) {
    byId("case-editor").value = JSON.stringify(state.canonicalCase, null, 2);
    handleEditorChange();
  }
}

async function loadCanonicalCase() {
  try {
    state.canonicalCase = await api("/api/cases/canonical");
    resetEditor();
  } catch (error) {
    fill(
      byId("case-summary"),
      el("p", { className: "error-text", text: "Could not load the canonical case." }),
      errorList(linesFromError(error))
    );
  }
}

/* ---------- Convene ---------- */

function updateConvene() {
  const button = byId("convene-button");
  button.disabled =
    state.submitting || !state.activeCase || !state.models || systemCapReached();
  button.textContent = state.submitting ? "Convening…" : "Convene Tribunal";
}

async function convene(event) {
  event.preventDefault();
  if (byId("convene-button").disabled) {
    return;
  }
  const status = byId("convene-status");
  fill(status);
  const body = JSON.stringify({
    charge_sheet: state.activeCase,
    preset_name: byId("preset-select").value,
    gate_b_enabled: byId("gate-b-toggle").checked,
    simulate_failure_role: byId("simulate-select").value || null
  });
  if (new TextEncoder().encode(body).length > MAX_BODY_BYTES) {
    fill(status, errorList(["The Charge Sheet is over the 64 KB request limit."]));
    return;
  }

  state.submitting = true;
  updateConvene();
  try {
    const created = await api("/api/runs", { method: "POST", body });
    state.freshRunId = created.run_id;
    window.location.hash = `run=${created.run_id}`;
  } catch (error) {
    noteBudgetError(error);
    fill(
      status,
      el("p", { className: "error-text", text: "The run did not start." }),
      errorList(linesFromError(error))
    );
  } finally {
    state.submitting = false;
    updateConvene();
  }
}

/* ---------- Run session: loading and live updates ---------- */

function newSession(runId, fresh) {
  return {
    runId,
    fresh, // Convened from this page, so every agent start is observed.
    detail: null,
    source: null,
    reconnectTimer: null,
    reconnectAttempts: 0,
    fetching: false,
    refetchQueued: false,
    eventsDuringFetch: [],
    lastStatus: new Map(),
    startedAt: new Map(),
    cardSignatures: new Map(),
    judgmentSignature: null,
    judgmentDraft: null,
    judgmentError: null,
    budgetSignature: null,
    retryPending: null,
    retryErrors: new Map(),
    view: "protocol"
  };
}

function isCurrent(session) {
  return state.session === session;
}

function closeStream(session) {
  if (session.source) {
    session.source.close();
    session.source = null;
  }
  if (session.reconnectTimer !== null) {
    window.clearTimeout(session.reconnectTimer);
    session.reconnectTimer = null;
  }
}

function runIdFromHash() {
  const match = /^#run=(.+)$/.exec(window.location.hash);
  return match && RUN_ID_PATTERN.test(match[1]) ? match[1] : null;
}

async function openRunFromHash() {
  const runId = runIdFromHash();
  if (state.session && state.session.runId === runId) {
    return;
  }
  if (state.session) {
    closeStream(state.session);
    state.session = null;
  }
  showRunNotice(null);
  byId("run-view").hidden = true;
  if (runId === null) {
    byId("setup-panel").open = true;
    return;
  }

  const session = newSession(runId, state.freshRunId === runId);
  state.freshRunId = null;
  state.session = session;
  state.openDisclosures.clear();
  for (const id of ["judges-grid", "advocates-grid", "judgment-panel", "budget-view"]) {
    fill(byId(id));
  }
  await loadRun(session, { scroll: true });
}

async function loadRun(session, { scroll = false } = {}) {
  try {
    await refreshDetail(session);
  } catch (error) {
    if (isCurrent(session)) {
      showRunNotice(["This run could not be loaded.", ...linesFromError(error)], () =>
        loadRun(session, { scroll })
      );
    }
    return;
  }
  if (!isCurrent(session)) {
    return;
  }
  showRunNotice(null);
  byId("setup-panel").open = false;
  byId("run-view").hidden = false;
  showView(session.view);
  if (scroll) {
    byId("run-title").focus({ preventScroll: true });
    byId("run-view").scrollIntoView({ block: "start" });
  }
  if (!isTerminal(session.detail.status)) {
    openStream(session);
  }
}

function showRunNotice(lines, onRetry) {
  const notice = byId("run-notice");
  notice.hidden = lines === null;
  if (lines === null) {
    fill(notice);
    return;
  }
  fill(
    notice,
    el("strong", { text: lines[0] }),
    lines.length > 1 ? errorList(lines.slice(1)) : null,
    onRetry
      ? el("button", {
          className: "button",
          text: "Check again",
          attrs: { type: "button" },
          on: { click: onRetry }
        })
      : null
  );
}

/**
 * Fetch full run state. Events that arrive while the request is in flight are replayed over
 * the response, so an older response cannot roll a card back.
 */
async function refreshDetail(session) {
  if (session.fetching) {
    session.refetchQueued = true;
    return;
  }
  session.fetching = true;
  try {
    do {
      session.refetchQueued = false;
      session.eventsDuringFetch = [];
      const detail = await api(`/api/runs/${encodeURIComponent(session.runId)}`);
      if (!isCurrent(session)) {
        return;
      }
      for (const [type, data] of session.eventsDuringFetch) {
        applyEvent(detail, type, data);
      }
      setDetail(session, detail);
    } while (session.refetchQueued);
  } finally {
    session.fetching = false;
  }
}

function refreshInBackground(session) {
  refreshDetail(session).catch((error) => {
    if (isCurrent(session)) {
      showRunNotice(["The latest run state could not be loaded.", ...linesFromError(error)], () => {
        showRunNotice(null);
        refreshInBackground(session);
      });
    }
  });
}

function allCards(detail) {
  return [...detail.protocol.advocates, ...detail.protocol.judges];
}

/** Apply one status event. Events carry no briefs or rulings, so stale output is cleared. */
function applyEvent(detail, type, data) {
  if (type === "gate_b_result") {
    const audited = allCards(detail).find((item) => item.role_id === data.role_id);
    if (audited && audited.status === "PASSED") {
      audited.gate_b_result = data.gate_b_result;
    }
    return;
  }
  if (type !== "agent_status") {
    detail.status = data.status;
    detail.error_message = data.error_message;
    return;
  }
  const card = allCards(detail).find((item) => item.role_id === data.role_id);
  if (!card) {
    return;
  }
  for (const key of [
    "status",
    "model_id",
    "attempt_count",
    "error_code",
    "error_message",
    "latency_ms"
  ]) {
    card[key] = data[key];
  }
  if (data.status === "QUEUED" || isActiveAgent(data.status)) {
    card.gate_a_result = null;
    card.gate_b_result = null;
    card.raw_response_text = null;
    if ("brief" in card) {
      card.brief = null;
    } else {
      card.ruling = null;
    }
  }
}

function handleEvent(session, type, data) {
  if (!isCurrent(session) || !session.detail) {
    return;
  }
  session.reconnectAttempts = 0;
  if (session.fetching) {
    session.eventsDuringFetch.push([type, data]);
  }
  applyEvent(session.detail, type, data);
  setDetail(session, session.detail);

  if (type === "run_terminal") {
    closeStream(session);
    announce(`Run finished: ${RUN_STATUS_LABELS[data.status] || data.status}.`);
    refreshInBackground(session);
    refreshSpend();
  } else if (type === "run_status") {
    announce(RUN_STATUS_LABELS[data.status] || data.status);
  } else if (data.status === "PASSED" || data.status === "FAILED") {
    // Fetch the new brief, ruling or diagnostics while the other agents keep working.
    announce(`${roleLabel(data.role_id)}: ${data.status.toLowerCase()}.`);
    refreshInBackground(session);
  }
}

function openStream(session) {
  closeStream(session);
  const source = new EventSource(`/api/runs/${encodeURIComponent(session.runId)}/stream`);
  session.source = source;

  source.addEventListener("snapshot", (event) => {
    if (!isCurrent(session) || session.source !== source) {
      return;
    }
    if (session.fetching) {
      session.refetchQueued = true;
    }
    setDetail(session, JSON.parse(event.data));
    if (isTerminal(session.detail.status)) {
      closeStream(session);
      refreshSpend();
    }
  });
  for (const type of RUN_STREAM_EVENTS) {
    source.addEventListener(type, (event) => {
      if (session.source === source) {
        handleEvent(session, type, JSON.parse(event.data));
      }
    });
  }
  source.addEventListener("error", () => {
    // The browser would reconnect forever, even to a finished run, so take over here.
    if (session.source === source) {
      closeStream(session);
      recoverStream(session);
    }
  });
}

async function recoverStream(session) {
  if (!isCurrent(session)) {
    return;
  }
  let reachable = true;
  try {
    await refreshDetail(session);
  } catch {
    reachable = false;
  }
  if (!isCurrent(session)) {
    return;
  }
  if (reachable) {
    showRunNotice(null);
  }
  if (reachable && isTerminal(session.detail.status)) {
    refreshSpend();
    return;
  }
  if (session.reconnectAttempts >= RECONNECT_DELAYS_MS.length) {
    showRunNotice(
      [
        reachable
          ? "Live updates stopped: this run is unfinished but reports no progress."
          : "Live updates stopped: the server cannot be reached."
      ],
      () => {
        showRunNotice(null);
        session.reconnectAttempts = 0;
        recoverStream(session);
      }
    );
    return;
  }
  if (!reachable) {
    showRunNotice([
      "Connection to the server lost. Reconnecting; the statuses below may be out of date."
    ]);
  }
  const delay = RECONNECT_DELAYS_MS[session.reconnectAttempts];
  session.reconnectAttempts += 1;
  session.reconnectTimer = window.setTimeout(() => {
    session.reconnectTimer = null;
    if (!isCurrent(session)) {
      return;
    }
    if (reachable) {
      openStream(session);
    } else {
      recoverStream(session);
    }
  }, delay);
}

/** Record when agents start. The API has no start time, so unseen starts show no timer. */
function trackStarts(session, detail) {
  for (const card of allCards(detail)) {
    const previous = session.lastStatus.get(card.role_id);
    if (!isActiveAgent(card.status) || isTerminal(detail.status)) {
      session.startedAt.delete(card.role_id);
    } else if (!session.startedAt.has(card.role_id)) {
      const sawStart = previous !== undefined && !isActiveAgent(previous);
      if (sawStart || (previous === undefined && session.fresh)) {
        session.startedAt.set(card.role_id, performance.now());
      }
    }
    session.lastStatus.set(card.role_id, card.status);
  }
}

function setDetail(session, detail) {
  session.detail = detail;
  trackStarts(session, detail);
  renderRunHeader(detail);
  renderPipeline(session);
  renderCards(session);
  renderJudgmentPanel(session);
  renderBudget(session);
}

/* ---------- Retry ---------- */

/** Mirror the server's retry rules so a button never leads to a certain refusal. */
function retryState(detail, card) {
  const unfinished = card.status === "QUEUED" || isActiveAgent(card.status);
  if (card.model_id === "" || !(card.status === "FAILED" || unfinished)) {
    return { offered: false, reason: null };
  }
  if (!isTerminal(detail.status)) {
    return {
      offered: false,
      reason: card.status === "FAILED" ? "Retry opens once the current stage finishes." : null
    };
  }
  if (card.stage === "judge" && !allAdvocatesPassed(detail)) {
    return { offered: false, reason: "BLOCKED: Waiting for all 4 advocates." };
  }
  if (systemCapReached()) {
    return { offered: false, reason: "Retry is paused: a system budget cap is reached." };
  }
  return { offered: true, reason: null };
}

/** Mirror the audit retry rules. Only an audit that failed to execute can be repeated. */
function auditRetryState(detail, card) {
  if (gateBState(detail, card) !== "failed") {
    return { offered: false, reason: null };
  }
  if (!isTerminal(detail.status)) {
    return { offered: false, reason: "Retry opens once the run finishes." };
  }
  if (systemCapReached() || detail.budget.spend_summary.exceeded_caps.includes("run")) {
    return { offered: false, reason: "Retry is paused: a budget cap is reached." };
  }
  return { offered: true, reason: null };
}

function allAdvocatesPassed(detail) {
  return detail.protocol.advocates.every((card) => card.status === "PASSED");
}

async function requestRetry(session, roleId, { audit }) {
  if (session.retryPending) {
    return;
  }
  session.retryPending = roleId;
  session.retryErrors.delete(roleId);
  renderCards(session);
  const base = `/api/runs/${encodeURIComponent(session.runId)}`;
  let accepted = false;
  try {
    const action = audit ? "retry-audit" : "retry";
    await api(`${base}/${action}/${encodeURIComponent(roleId)}`, { method: "POST" });
    accepted = true;
  } catch (error) {
    noteBudgetError(error);
    session.retryErrors.set(roleId, linesFromError(error));
  }
  session.retryPending = null;
  if (!isCurrent(session)) {
    return;
  }
  if (accepted) {
    announce(`Retrying ${audit ? "the Gate B audit of " : ""}${roleLabel(roleId)}.`);
    session.reconnectAttempts = 0;
    openStream(session);
  } else {
    renderCards(session);
    refreshInBackground(session);
  }
}

/* ---------- Rendering: run header and pipeline ---------- */

/**
 * Describe the audits as separate counts. This is never a score: it says how many outputs were
 * audited and how, and nothing about any verdict.
 */
function gateBSummary(detail) {
  if (!detail.gate_b_enabled) {
    return { kind: "off", text: "Gate B: OFF" };
  }
  const passed = allCards(detail).filter((card) => card.status === "PASSED");
  const states = passed.map((card) => gateBState(detail, card));
  const count = (...names) => states.filter((name) => names.includes(name)).length;
  const audited = count("passed", "flagged", "failed");
  if (detail.status === "RUNNING_GATE_B") {
    return { kind: "active", text: `Gate B: auditing ${audited}/${passed.length}` };
  }
  if (!isTerminal(detail.status)) {
    return { kind: "off", text: "Gate B: waiting" };
  }
  if (audited === 0) {
    return { kind: "off", text: "Gate B: not run" };
  }
  const flagged = count("flagged");
  const unaudited = passed.length - count("passed", "flagged");
  const parts = [`${count("passed")}/${passed.length} clean`];
  if (flagged) {
    parts.push(`${flagged} flagged`);
  }
  if (unaudited) {
    parts.push(`${unaudited} unaudited`);
  }
  return {
    kind: unaudited ? "failed" : flagged ? "flagged" : "passed",
    text: `Gate B: ${parts.join(" · ")}`
  };
}

function renderRunHeader(detail) {
  const failed = ["FAILED_STAGE_1", "PARTIAL_FAILURE", "BUDGET_EXCEEDED"].includes(detail.status);
  const meta = [
    `Case ${detail.case_id}`,
    `Preset ${detail.preset_name}`,
    `Started ${formatTime(detail.created_at)}`
  ];
  const gateB = gateBSummary(detail);
  const version = versionCue(detail.preset_name, detail);
  if (detail.simulate_failure_role) {
    meta.push(`Failure test: ${roleLabel(detail.simulate_failure_role)}`);
  }
  const title = byId("run-title");
  const heading = title || el("h2", { attrs: { id: "run-title", tabindex: "-1" } });
  heading.textContent = detail.protocol.charge_sheet.title;
  const content = [
    el(
      "p",
      { className: "run-status-line" },
      el("span", {
        className: `status-badge ${failed ? "is-failed" : ""}`,
        text: RUN_STATUS_LABELS[detail.status] || detail.status
      }),
      version ? el("span", { className: "gate-badge gate-pill", text: version }) : null,
      el("span", { className: `gate-badge gate-pill is-${gateB.kind}`, text: gateB.text }),
      el("code", { text: detail.run_id })
    ),
    el("p", { className: "muted", text: meta.join(" · ") }),
    detail.error_message ? el("p", { className: "error-text", text: detail.error_message }) : null
  ].filter(Boolean);

  const header = byId("run-header");
  if (title) {
    // Keep the heading node itself so keyboard focus survives live updates.
    while (heading.nextSibling) {
      heading.nextSibling.remove();
    }
    append(header, content);
  } else {
    fill(header, heading, content);
  }
}

function describeStatus(detail, card) {
  const ended = isTerminal(detail.status);
  switch (card.status) {
    case "PASSED":
      return { label: "PASSED", kind: "passed" };
    case "FAILED":
      return { label: "FAILED", kind: "failed" };
    case "QUEUED":
      if (!ended) {
        return { label: "QUEUED", kind: "idle" };
      }
      return { label: card.model_id === "" ? "NOT RUN" : "NOT STARTED", kind: "idle" };
    case "RUNNING":
    case "VALIDATING":
    case "RETRYING": {
      if (ended) {
        return { label: "INTERRUPTED", kind: "failed" };
      }
      // RETRYING carries the number of the attempt that just failed.
      const retry = card.status === "RETRYING" ? card.attempt_count : card.attempt_count - 1;
      const suffix = `RETRY ${retry}/${MAX_GATE_A_RETRIES}`;
      if (card.status === "RETRYING") {
        return { label: suffix, kind: "active" };
      }
      return { label: retry > 0 ? `${card.status} · ${suffix}` : card.status, kind: "active" };
    }
    default:
      return { label: card.status, kind: "idle" };
  }
}

function elapsedText(session, roleId) {
  const startedAt = session.startedAt.get(roleId);
  return startedAt === undefined
    ? ""
    : `${((performance.now() - startedAt) / 1000).toFixed(0)}s`;
}

function renderPipeline(session) {
  const { detail } = session;
  const chip = (card) => {
    const status = describeStatus(detail, card);
    return el(
      "li",
      { className: `chip is-${status.kind}` },
      el("span", { className: "chip-name", text: roleLabel(card.role_id) }),
      el(
        "span",
        { className: "chip-status" },
        status.label,
        el("span", {
          className: "chip-elapsed",
          text: elapsedText(session, card.role_id),
          attrs: { "data-elapsed-role": card.role_id }
        })
      )
    );
  };
  fill(byId("stage-1-chips"), detail.protocol.advocates.map(chip));
  fill(byId("stage-2-chips"), detail.protocol.judges.map(chip));

  const advocates = detail.protocol.advocates;
  const failed = advocates.filter((card) => card.status === "FAILED");
  let kind = "waiting";
  let label = "Waiting";
  let note = "Opens when all 4 briefs pass Gate A.";
  if (allAdvocatesPassed(detail)) {
    kind = "cleared";
    label = "Cleared";
    note = "All 4 briefs passed Gate A.";
  } else if (failed.length) {
    kind = "blocked";
    label = "Blocked";
    note = `Stage 2 stays locked. Failed: ${failed.map((c) => roleLabel(c.role_id)).join(", ")}.`;
  } else if (isTerminal(detail.status)) {
    label = "Not reached";
    note = "This run ended without 4 passed briefs.";
  }
  const barrier = byId("gate-a-barrier");
  barrier.className = `barrier is-${kind}`;
  fill(
    barrier,
    el("h3", { text: "Gate A Barrier" }),
    el("strong", { text: label }),
    el("p", { text: note })
  );
}

function tickElapsed() {
  const { session } = state;
  if (!session || session.startedAt.size === 0) {
    return;
  }
  for (const node of document.querySelectorAll("[data-elapsed-role]")) {
    node.textContent = elapsedText(session, node.getAttribute("data-elapsed-role"));
  }
}

/* ---------- Rendering: agent cards ---------- */

/** Rebuild only cards whose data changed, so reading position and open drawers survive. */
function renderCards(session) {
  const { detail } = session;
  const grids = [
    [byId("judges-grid"), detail.protocol.judges, judgeCard],
    [byId("advocates-grid"), detail.protocol.advocates, advocateCard]
  ];
  for (const [grid, cards, build] of grids) {
    cards.forEach((card, index) => {
      const retry = retryState(detail, card);
      const auditRetry = auditRetryState(detail, card);
      const signature = JSON.stringify([
        card,
        describeStatus(detail, card),
        gateBState(detail, card),
        retry,
        auditRetry,
        retry.offered || auditRetry.offered ? session.retryPending : null,
        session.retryErrors.get(card.role_id) || null
      ]);
      const existing = grid.children[index];
      if (existing && session.cardSignatures.get(card.role_id) === signature) {
        return;
      }
      session.cardSignatures.set(card.role_id, signature);
      const node = build(session, card);
      if (existing) {
        existing.replaceWith(node);
      } else {
        grid.append(node);
      }
    });
  }
}

function section(title, ...children) {
  return el("section", { className: "card-section" }, el("h4", { text: title }), ...children);
}

function paragraph(text) {
  return el("p", { text });
}

function factChips(factIds, facts) {
  const notes = el("div", { className: "fact-notes" });
  const buttons = factIds.map((factId) => {
    const fact = facts.find((item) => item.id === factId);
    const note = el(
      "p",
      { className: "fact-note", attrs: { hidden: true } },
      el("strong", { text: `${factId}: ` }),
      fact ? fact.text : "This fact is not in the Charge Sheet."
    );
    notes.append(note);
    const button = el("button", {
      className: "fact-chip",
      text: factId,
      attrs: {
        type: "button",
        "aria-expanded": "false",
        "aria-label": `Show fact ${factId}`,
        title: fact ? fact.text : ""
      }
    });
    button.addEventListener("click", () => {
      note.hidden = !note.hidden;
      button.setAttribute("aria-expanded", String(!note.hidden));
    });
    return button;
  });
  return el("div", { className: "fact-citations" }, buttons, notes);
}

function groundedPoints(points, facts) {
  return el(
    "ol",
    { className: "point-list" },
    points.map((point) =>
      el(
        "li",
        {},
        el("p", { text: point.claim }),
        point.contains_prediction
          ? el("p", { className: "prediction", text: `Prediction: ${point.guess_label}` })
          : null,
        factChips(point.fact_ids, facts)
      )
    )
  );
}

function gateASection(card) {
  const gate = card.gate_a_result;
  if (!gate) {
    return el("p", { className: "gate muted", text: "Gate A: not reached" });
  }
  if (gate.passed) {
    return el(
      "p",
      { className: "gate" },
      el("span", { className: "gate-badge is-passed", text: "Gate A passed" }),
      el("span", { className: "muted", text: ` ${gate.checks_run.length} checks` })
    );
  }
  return el(
    "div",
    { className: "gate" },
    el("span", { className: "gate-badge is-failed", text: "Gate A failed" }),
    errorList(violationLines(gate))
  );
}

/** Name the audit state, so a missing audit always says why it is missing. */
function gateBState(detail, card) {
  if (!detail.gate_b_enabled) {
    return "off";
  }
  if (card.status !== "PASSED") {
    return "skipped";
  }
  const audit = card.gate_b_result;
  if (audit) {
    if (audit.error_code) {
      return "failed";
    }
    return audit.passed ? "passed" : "flagged";
  }
  if (detail.status === "RUNNING_GATE_B") {
    return "running";
  }
  const judgesPending = detail.protocol.judges.some(
    (judge) => judge.status === "QUEUED" || isActiveAgent(judge.status)
  );
  return !isTerminal(detail.status) || judgesPending ? "waiting" : "missing";
}

function gateBSection(session, card) {
  const notes = {
    off: "Gate B: off for this run",
    skipped: "Gate B: skipped, because it needs a Gate A pass",
    running: "Gate B: audit running",
    waiting: "Gate B: runs after the judges finish",
    missing: "Gate B: no audit was recorded for this output"
  };
  const status = gateBState(session.detail, card);
  if (notes[status]) {
    return el("p", { className: "gate muted", text: notes[status] });
  }
  const audit = card.gate_b_result;
  if (status === "failed") {
    return el(
      "div",
      { className: "gate" },
      el("span", { className: "gate-badge is-failed", text: "Gate B audit failed" }),
      el("p", {}, el("code", { text: audit.error_code })),
      el("p", { text: audit.error_message }),
      el("p", { text: "This output is unaudited. Its Gate A pass still stands." }),
      retryControls(session, card, auditRetryState(session.detail, card), { audit: true })
    );
  }
  const flagged = audit.checks.filter((check) => !check.passed).length;
  return el(
    "div",
    { className: "gate" },
    el("span", {
      className: `gate-badge is-${status}`,
      text: status === "passed" ? "Gate B passed" : "Gate B flagged"
    }),
    el("span", {
      className: "muted",
      text:
        status === "passed"
          ? ` ${audit.checks.length} checks`
          : ` ${flagged} of ${audit.checks.length} checks. Warning only.`
    }),
    disclosure(
      `${session.runId}:${card.role_id}:gate-b`,
      "Gate B audit details",
      el("p", { text: audit.summary }),
      el(
        "ul",
        { className: "check-list" },
        audit.checks.map((check) =>
          el(
            "li",
            {},
            el("span", {
              className: `gate-badge is-${check.passed ? "passed" : "flagged"}`,
              text: check.passed ? "OK" : "Flag"
            }),
            el("span", {
              className: "check-name",
              text: GATE_B_CHECK_LABELS[check.check_id] || check.check_id
            }),
            el("p", { text: check.detail })
          )
        )
      ),
      el("p", { className: "provenance", text: `Audited by ${audit.auditor_model_id}` })
    )
  );
}

function isolationSection(session, card) {
  const proof = card.isolation_proof;
  const key = `${session.runId}:${card.role_id}:isolation`;
  if (!proof) {
    return disclosure(
      key,
      "Isolation Proof",
      el("p", { className: "muted", text: "None recorded. No input was built for this agent." })
    );
  }
  const list = (items) => (items.length ? `[${items.join(", ")}]` : "[]");
  const peerRulings = proof.included_brief_ids.filter((id) => JUDGE_ROLE_IDS.includes(id));
  const note =
    card.stage === "judge"
      ? `${proof.included_brief_ids.length} briefs in, ${peerRulings.length} peer judges in.`
      : `${proof.included_brief_ids.length} peer briefs in.`;
  return disclosure(
    key,
    "Isolation Proof",
    el("p", { text: note }),
    definitionList([
      ["top_level_input_keys", list(proof.top_level_input_keys)],
      ["included_brief_ids", list(proof.included_brief_ids)],
      ["excluded_peer_roles", list(proof.excluded_peer_roles)],
      ["blind_spots_injected", String(proof.blind_spots_injected)],
      ["role_version", proof.role_version],
      ["role_sha256", proof.role_sha256],
      ["case_sha256", proof.case_sha256]
    ])
  );
}

function provenance(card) {
  const parts = [];
  if (card.model_id && card.attempt_count > 0) {
    parts.push(card.model_id);
  }
  if (card.latency_ms) {
    parts.push(formatMs(card.latency_ms));
  }
  parts.push(`${card.attempt_count} ${card.attempt_count === 1 ? "attempt" : "attempts"}`);
  return el("p", { className: "provenance", text: parts.join(" · ") });
}

/** The retry button, or the reason it is missing. The API rejects a completed audit too. */
function retryControls(session, card, retry, { audit }) {
  const label = audit ? "Retry Audit" : "Retry Agent";
  const errors = session.retryErrors.get(card.role_id);
  const pending = session.retryPending === card.role_id;
  return [
    retry.offered
      ? el("button", {
          className: "button button-danger",
          text: pending ? "Retrying…" : label,
          attrs: {
            type: "button",
            disabled: session.retryPending !== null,
            "aria-label": `${label}: ${roleLabel(card.role_id)}`
          },
          on: { click: () => requestRetry(session, card.role_id, { audit }) }
        })
      : null,
    retry.reason ? el("p", { className: "muted", text: retry.reason }) : null,
    errors ? errorList(errors) : null
  ];
}

function retrySection(session, card) {
  return retryControls(session, card, retryState(session.detail, card), { audit: false });
}

function violationLines(gate) {
  return gate.violations.map((item) => `[${item.code}] ${item.field}: ${item.message}`);
}

/** Gate A failures repeat every violation in error_message; the list below shows them once. */
function failureMessage(card) {
  const gate = card.gate_a_result;
  if (gate && gate.violations.length && violationLines(gate).join("; ") === card.error_message) {
    return "The last output broke the Gate A rules listed below.";
  }
  return card.error_message || "The server recorded no error message.";
}

function failedBody(session, card) {
  const headline =
    card.stage === "judge" ? "FAILED — NO VERDICT PRODUCED" : "FAILED — NO BRIEF PRODUCED";
  return el(
    "div",
    { className: "failure" },
    el("p", { className: "failure-headline", text: headline }),
    el("p", {}, el("code", { text: card.error_code || "UNKNOWN_ERROR" })),
    el("p", { text: failureMessage(card) }),
    el("p", { text: `Attempts: ${card.attempt_count}` }),
    retrySection(session, card),
    gateASection(card),
    gateBSection(session, card),
    card.raw_response_text
      ? disclosure(
          `${session.runId}:${card.role_id}:raw`,
          "Raw model output",
          el("pre", { text: card.raw_response_text })
        )
      : null,
    isolationSection(session, card)
  );
}

function pendingBody(session, card) {
  const { detail } = session;
  let message = "Working. This card fills in when the agent finishes.";
  if (card.status === "QUEUED") {
    if (card.model_id === "") {
      message = "This run has no record for this agent.";
    } else if (card.stage === "judge" && !allAdvocatesPassed(detail)) {
      message = "BLOCKED: Waiting for all 4 advocates.";
    } else {
      message = isTerminal(detail.status) ? "This agent never started." : "Waiting to start.";
    }
  } else if (isTerminal(detail.status)) {
    message = "This agent was cut off before it finished.";
  }
  const retry = retryState(detail, card);
  return el(
    "div",
    { className: "pending" },
    el("p", { text: message }),
    retry.reason === message ? null : retrySection(session, card),
    card.isolation_proof ? isolationSection(session, card) : null
  );
}

function cardHeader(detail, card, subtitle, badge) {
  const status = describeStatus(detail, card);
  return el(
    "header",
    { className: "card-header" },
    el(
      "div",
      { className: "card-badges" },
      badge,
      el("span", { className: `status-badge is-${status.kind}`, text: status.label })
    ),
    el("h3", { text: card.display_name }),
    el("p", { className: "muted", text: subtitle })
  );
}

function judgeCard(session, card) {
  const { detail } = session;
  const header = cardHeader(detail, card, `Framework: ${card.framework_thinker}`, null);
  const { ruling } = card;
  if (card.status === "FAILED") {
    return el(
      "article",
      { className: "card judge-card is-failed" },
      header,
      failedBody(session, card)
    );
  }
  if (card.status !== "PASSED" || !ruling) {
    return el("article", { className: "card judge-card" }, header, pendingBody(session, card));
  }

  const facts = detail.protocol.charge_sheet.agreed_facts;
  const builders = {
    question_analysis: () =>
      section(
        "Question-by-Question Analysis",
        el(
          "ol",
          { className: "analysis-list" },
          ruling.question_analysis.map((item) =>
            el(
              "li",
              {},
              el("p", { className: "analysis-question", text: item.question }),
              el("p", { text: item.analysis })
            )
          )
        )
      ),
    verdict: () =>
      section("Verdict", el("p", { className: "verdict-badge", text: ruling.verdict })),
    main_principle: () => section("Main principle", paragraph(ruling.main_principle)),
    reasons: () => section("Key reasons", groundedPoints(ruling.reasons, facts)),
    strongest_objection: () =>
      section("Strongest objection", paragraph(ruling.strongest_objection)),
    response_to_objection: () => section("Response", paragraph(ruling.response_to_objection)),
    doubt: () => section("What could flip this verdict", paragraph(ruling.doubt))
  };
  return el(
    "article",
    { className: "card judge-card has-ruling" },
    header,
    JUDGE_SECTION_ORDER.map((name) => builders[name]()),
    el(
      "footer",
      { className: "card-section" },
      gateASection(card),
      gateBSection(session, card),
      provenance(card),
      isolationSection(session, card)
    )
  );
}

function advocateCard(session, card) {
  const { detail } = session;
  const side = el("span", {
    className: `side-badge is-${card.side}`,
    text: card.side.toUpperCase()
  });
  const header = cardHeader(detail, card, card.subtitle, side);
  const { brief } = card;
  if (card.status === "FAILED") {
    return el("article", { className: "card is-failed" }, header, failedBody(session, card));
  }
  if (card.status !== "PASSED" || !brief) {
    return el("article", { className: "card" }, header, pendingBody(session, card));
  }
  const facts = detail.protocol.charge_sheet.agreed_facts;
  return el(
    "article",
    { className: "card" },
    header,
    section("Position", el("p", { className: "position", text: brief.position })),
    section("Arguments", groundedPoints(brief.arguments, facts)),
    section(
      "Closing",
      paragraph(brief.closing),
      el("p", {
        className: "muted",
        text: `${countWords(brief.closing)} / ${MAX_CLOSING_WORDS} words`
      })
    ),
    disclosure(
      `${session.runId}:${card.role_id}:more`,
      "Strongest point against, rebuttal and doubt",
      section("Strongest point against", paragraph(brief.strongest_point_against)),
      section("Rebuttal", paragraph(brief.rebuttal_to_strongest_point)),
      section("Doubt", paragraph(brief.doubt))
    ),
    el(
      "footer",
      { className: "card-section" },
      gateASection(card),
      gateBSection(session, card),
      provenance(card),
      isolationSection(session, card)
    )
  );
}

/* ---------- Rendering: human judgment ---------- */

function judgmentLockReason(detail) {
  if (JUDGEABLE_RUN_STATUSES.includes(detail.status)) {
    return null;
  }
  if (detail.status === "FAILED_STAGE_1") {
    return (
      "Locked: Stage 1 failed, so no judge has ruled. " +
      "Retry the failed advocate to open Stage 2."
    );
  }
  if (detail.status === "RUNNING_GATE_B") {
    return "Locked until the Gate B audits finish. The rulings above are final.";
  }
  return "Locked while the Tribunal is deliberating. It opens when all judges have finished.";
}

function renderJudgmentPanel(session) {
  const { detail } = session;
  const saved = detail.protocol.human_judgment;
  const lockReason = judgmentLockReason(detail);
  const missing = detail.protocol.judges.filter((card) => !card.ruling);
  const signature = JSON.stringify([
    saved,
    lockReason,
    missing.map((card) => card.role_id),
    session.judgmentError
  ]);
  if (session.judgmentSignature === signature) {
    return;
  }
  session.judgmentSignature = signature;

  const panel = byId("judgment-panel");
  const intro = [
    el("h2", { text: "Your Final Judgment", attrs: { id: "judgment-title" } }),
    el("p", {
      className: "section-note",
      text: "The Tribunal never decides for you. Record your own verdict after reading the rulings."
    })
  ];
  const savedBlock = saved ? savedJudgment(detail, saved) : null;
  if (lockReason) {
    fill(panel, intro, savedBlock, el("p", { className: "lock-note", text: lockReason }));
    return;
  }
  const missingNote = missing.length
    ? el("p", {
        className: "lock-note",
        text: `No ruling was produced by: ${missing.map((c) => c.display_name).join("; ")}.`
      })
    : null;
  const form = judgmentForm(session, saved);
  fill(
    panel,
    intro,
    savedBlock,
    missingNote,
    saved
      ? disclosure(`${session.runId}:revise-judgment`, "Revise your judgment", form)
      : form
  );
}

function savedJudgment(detail, saved) {
  const judge = detail.protocol.judges.find(
    (card) => card.role_id === saved.most_influential_judge
  );
  return el(
    "div",
    { className: "saved-judgment" },
    el("p", { className: "eyebrow", text: `Saved ${formatTime(saved.updated_at)}` }),
    el("p", { className: "verdict-badge", text: saved.verdict }),
    definitionList([
      ["Most influential judge", judge ? judge.display_name : "Not specified"],
      ["Rationale", saved.rationale || "None given"]
    ])
  );
}

function judgmentForm(session, saved) {
  const { detail } = session;
  const draft = session.judgmentDraft || {
    verdict: saved ? saved.verdict : "",
    judge: (saved && saved.most_influential_judge) || "",
    rationale: (saved && saved.rationale) || ""
  };
  const remember = () => {
    session.judgmentDraft = draft;
  };
  const submit = el("button", {
    className: "button button-primary",
    text: saved ? "Update my judgment" : "Save my judgment",
    attrs: { type: "submit", disabled: !draft.verdict }
  });

  const verdicts = el(
    "fieldset",
    { className: "field" },
    el("legend", { className: "field-label", text: "Your verdict" }),
    detail.protocol.charge_sheet.allowed_verdicts.map((label) => {
      const input = el("input", {
        attrs: { type: "radio", name: "human-verdict", value: label },
        on: {
          change: () => {
            draft.verdict = label;
            submit.disabled = false;
            remember();
          }
        }
      });
      input.checked = draft.verdict === label;
      return el("label", { className: "check-label" }, input, el("span", { text: label }));
    })
  );

  const judgeSelect = el(
    "select",
    { attrs: { id: "judgment-judge" } },
    el("option", { text: "Not specified", attrs: { value: "" } }),
    detail.protocol.judges.map((card) =>
      el("option", { text: card.display_name, attrs: { value: card.role_id } })
    )
  );
  judgeSelect.value = draft.judge;
  judgeSelect.addEventListener("change", () => {
    draft.judge = judgeSelect.value;
    remember();
  });

  const rationale = el("textarea", { attrs: { id: "judgment-rationale", rows: "5" } });
  rationale.value = draft.rationale;
  rationale.addEventListener("input", () => {
    draft.rationale = rationale.value;
    remember();
  });

  const form = el(
    "form",
    { className: "judgment-form" },
    verdicts,
    el(
      "div",
      { className: "field" },
      el("label", {
        className: "field-label",
        text: "Most influential judge (optional)",
        attrs: { for: "judgment-judge" }
      }),
      judgeSelect
    ),
    el(
      "div",
      { className: "field" },
      el("label", {
        className: "field-label",
        text: "Rationale (optional)",
        attrs: { for: "judgment-rationale" }
      }),
      rationale
    ),
    submit,
    session.judgmentError
      ? el("div", { attrs: { role: "alert" } }, errorList(session.judgmentError))
      : null
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    submit.disabled = true;
    saveJudgment(session, draft);
  });
  return form;
}

async function saveJudgment(session, draft) {
  session.judgmentError = null;
  try {
    const saved = await api(`/api/runs/${encodeURIComponent(session.runId)}/human-judgment`, {
      method: "POST",
      body: JSON.stringify({
        verdict: draft.verdict,
        rationale: draft.rationale.trim() || null,
        most_influential_judge: draft.judge || null
      })
    });
    session.judgmentDraft = null;
    session.detail.protocol.human_judgment = saved;
    state.openDisclosures.delete(`${session.runId}:revise-judgment`);
    if (isCurrent(session)) {
      announce("Your judgment was saved.");
    }
  } catch (error) {
    session.judgmentError = linesFromError(error);
  }
  if (isCurrent(session)) {
    session.judgmentSignature = null;
    renderJudgmentPanel(session);
  }
}

/* ---------- Rendering: budget and latency ---------- */

function table(caption, columns, rows) {
  return el(
    "div",
    { className: "table-scroll", attrs: { tabindex: "0", role: "region", "aria-label": caption } },
    el(
      "table",
      {},
      el("caption", { text: caption }),
      el(
        "thead",
        {},
        el(
          "tr",
          {},
          columns.map((column) =>
            el("th", {
              text: column.label,
              className: column.numeric ? "numeric" : "",
              attrs: { scope: "col" }
            })
          )
        )
      ),
      el(
        "tbody",
        {},
        rows.map((row) =>
          el(
            "tr",
            {},
            row.map((value, index) =>
              el("td", { text: value, className: columns[index].numeric ? "numeric" : "" })
            )
          )
        )
      )
    )
  );
}

/** Calls that reached the network. BUDGET_BLOCKED rows never left the server. */
function dispatchedCalls(budget) {
  return budget.ledger_entries.filter((entry) => entry.status !== "BUDGET_BLOCKED");
}

function modelServed(budget, agent) {
  const calls = dispatchedCalls(budget).filter((entry) => entry.role_id === agent.role_id);
  if (!calls.length) {
    return "No call made";
  }
  const answered = calls.filter((entry) => entry.tokens_out > 0);
  return answered.length
    ? answered[answered.length - 1].model_id
    : `No answer (tried ${calls[calls.length - 1].model_id})`;
}

function latencyChart(budget) {
  const calls = dispatchedCalls(budget);
  const maxMs = budget.latency_distribution.max_ms || 0;
  const rows = [];
  const calledRoles = calls.map((entry) => entry.role_id);
  const roleIds = new Set([...ADVOCATE_ROLE_IDS, ...JUDGE_ROLE_IDS, ...calledRoles]);
  for (const roleId of roleIds) {
    calls
      .filter((entry) => entry.role_id === roleId)
      .forEach((entry, index) => {
        const bar = el("span", { className: "bar" });
        bar.style.setProperty("width", `${maxMs ? (entry.latency_ms / maxMs) * 100 : 0}%`);
        const outcome = entry.error_code ? `${entry.status}, ${entry.error_code}` : entry.status;
        rows.push(
          el(
            "li",
            { attrs: { title: `${entry.model_id} · ${outcome}` } },
            el(
              "span",
              { className: "bar-label" },
              `${roleLabel(roleId)}, call ${index + 1}`,
              entry.status === "SUCCEEDED"
                ? null
                : el("span", { className: "bar-outcome", text: outcome })
            ),
            el("span", { className: "bar-track" }, bar),
            el("span", { className: "bar-value", text: formatMs(entry.latency_ms) })
          )
        );
      });
  }
  return el("ul", { className: "latency-chart" }, rows);
}

function renderBudget(session) {
  const { budget } = session.detail;
  const signature = JSON.stringify(budget);
  if (session.budgetSignature === signature) {
    return;
  }
  session.budgetSignature = signature;

  const spend = budget.spend_summary;
  const latency = budget.latency_distribution;
  const stat = (label, value) =>
    el(
      "div",
      { className: "stat" },
      el("dt", { text: label }),
      el("dd", { text: value })
    );
  const numeric = (label) => ({ label, numeric: true });

  fill(
    byId("budget-view"),
    el(
      "section",
      { className: "panel" },
      el("h2", { text: "Budget" }),
      el(
        "dl",
        { className: "stat-row" },
        stat(
          "Run cost",
          `${formatUsd(budget.total_cost_usd)} / ${formatUsd(spend.max_run_cost_usd, 2)}`
        ),
        stat("Tokens in", formatCount(budget.total_tokens_in)),
        stat("Tokens out", formatCount(budget.total_tokens_out)),
        stat("Ledger rows", formatCount(budget.ledger_entries.length))
      ),
      table(
        "Per-agent usage",
        [
          { label: "Role" },
          { label: "Stage" },
          { label: "Actual Model Served" },
          numeric("Tokens In"),
          numeric("Tokens Out"),
          numeric("Cost (USD)"),
          numeric("Latency (ms)"),
          numeric("Attempts"),
          { label: "Outcome" }
        ],
        budget.per_agent.map((agent) => [
          roleLabel(agent.role_id),
          agent.stage,
          modelServed(budget, agent),
          formatCount(agent.tokens_in),
          formatCount(agent.tokens_out),
          formatUsd(agent.cost_usd, 6),
          formatCount(agent.latency_ms),
          agent.attempt_count,
          agent.outcome
        ])
      ),
      el("p", {
        className: "muted",
        text:
          "Latency adds up every call an agent made. Attempts counts Gate A attempts, or " +
          "calls for a Gate B audit. Audits are listed apart from the agent they check."
      })
    ),
    el(
      "section",
      { className: "panel" },
      el("h2", { text: "Latency distribution" }),
      el(
        "dl",
        { className: "stat-row" },
        stat("Min", formatMs(latency.min_ms)),
        stat("Median", formatMs(latency.median_ms)),
        stat("P95", formatMs(latency.p95_ms)),
        stat("Max", formatMs(latency.max_ms))
      ),
      latency.latencies_ms.length
        ? [
            latencyChart(budget),
            el("p", {
              className: "muted",
              text:
                "One bar per model call, scaled to the slowest. " +
                "Waits between rate-limited calls are not included."
            })
          ]
        : el("p", { className: "muted", text: "No model calls recorded yet." })
    ),
    el(
      "section",
      { className: "panel" },
      disclosure(
        `${session.runId}:ledger`,
        `Raw append-only ledger (${budget.ledger_entries.length} rows)`,
        table(
          "Ledger entries",
          [
            numeric("ID"),
            { label: "Time" },
            { label: "Role" },
            { label: "Version" },
            { label: "Model" },
            numeric("Tokens In"),
            numeric("Tokens Out"),
            numeric("Cost (USD)"),
            numeric("Latency (ms)"),
            { label: "Status" },
            { label: "Error" }
          ],
          budget.ledger_entries.map((entry) => [
            entry.id,
            entry.created_at,
            entry.role_id,
            entry.role_version,
            entry.model_id,
            formatCount(entry.tokens_in),
            formatCount(entry.tokens_out),
            formatUsd(entry.cost_usd, 6),
            formatCount(entry.latency_ms),
            entry.status,
            entry.error_code || "—"
          ])
        )
      )
    )
  );
}

function showView(view) {
  const { session } = state;
  if (session) {
    session.view = view;
  }
  const protocol = view === "protocol";
  byId("protocol-view").hidden = !protocol;
  byId("budget-view").hidden = protocol;
  byId("show-protocol").setAttribute("aria-pressed", String(protocol));
  byId("show-budget").setAttribute("aria-pressed", String(!protocol));
}

/* ---------- Downloads ---------- */

function downloadArtifact(name) {
  const { session } = state;
  if (!session || !session.detail) {
    return;
  }
  const { protocol, budget, ...run } = session.detail;
  const artifact = { artifact: name, ...run, [name]: name === "protocol" ? protocol : budget };
  const blob = new Blob([JSON.stringify(artifact, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `tribunal-${name}-${session.runId}.json`;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/* ---------- Archive ---------- */

async function openArchive() {
  const dialog = byId("archive-dialog");
  if (!dialog.open) {
    dialog.showModal();
  }
  const list = byId("archive-list");
  fill(list, el("p", { className: "muted", text: "Loading past runs…" }));
  let runs;
  try {
    runs = await api("/api/runs");
  } catch (error) {
    fill(
      list,
      el("p", { className: "error-text", text: "Past runs could not be loaded." }),
      errorList(linesFromError(error))
    );
    return;
  }
  if (!runs.length) {
    fill(
      list,
      el("p", {
        text:
          "No Tribunal runs recorded yet. Convene Case TRB-JS-001 above to generate your " +
          "first auditable protocol."
      })
    );
    return;
  }
  const currentId = state.session ? state.session.runId : null;
  fill(
    list,
    el(
      "ul",
      { className: "archive-items" },
      runs.map((run) =>
        el(
          "li",
          {},
          el(
            "button",
            {
              className: "archive-item",
              attrs: { type: "button", "aria-current": run.run_id === currentId ? "true" : null },
              on: {
                click: () => {
                  dialog.close();
                  window.location.hash = `run=${run.run_id}`;
                }
              }
            },
            el("strong", { text: run.case_id }),
            el(
              "span",
              { className: "archive-badges" },
              run.gate_b_enabled ? el("span", { className: "gate-badge", text: "Gate B" }) : null,
              el("span", {
                className: `status-badge ${
                  isTerminal(run.status) && run.status !== "COMPLETED" ? "is-failed" : ""
                }`,
                text: RUN_STATUS_LABELS[run.status] || run.status
              })
            ),
            el("span", { className: "archive-title", text: run.case_title }),
            el("span", {
              className: "muted",
              text: [
                versionCue(run.preset_name),
                run.preset_name,
                formatUsd(run.total_cost_usd),
                formatTime(run.created_at)
              ].filter(Boolean).join(" · ")
            })
          )
        )
      )
    ),
    runs.length >= ARCHIVE_PAGE_SIZE
      ? el("p", { className: "muted", text: `Showing the newest ${ARCHIVE_PAGE_SIZE} runs.` })
      : null
  );
}

/* ---------- Start ---------- */

function start() {
  fill(
    byId("simulate-select"),
    el("option", { text: "None", attrs: { value: "" } }),
    [...ADVOCATE_ROLE_IDS, ...JUDGE_ROLE_IDS].map((roleId) =>
      el("option", { text: `Simulate failure: ${roleLabel(roleId)}`, attrs: { value: roleId } })
    )
  );
  byId("run-form").addEventListener("submit", convene);
  byId("preset-select").addEventListener("change", handlePresetChange);
  byId("gate-b-toggle").addEventListener("change", () => {
    state.gateBTouched = true;
  });
  byId("case-editor").addEventListener("input", handleEditorChange);
  byId("case-reset").addEventListener("click", resetEditor);
  byId("show-protocol").addEventListener("click", () => showView("protocol"));
  byId("show-budget").addEventListener("click", () => showView("budget"));
  byId("download-protocol").addEventListener("click", () => downloadArtifact("protocol"));
  byId("download-budget").addEventListener("click", () => downloadArtifact("budget"));
  byId("archive-open").addEventListener("click", openArchive);
  byId("archive-close").addEventListener("click", () => byId("archive-dialog").close());
  window.addEventListener("hashchange", openRunFromHash);
  window.setInterval(tickElapsed, 1000);

  loadCanonicalCase();
  refreshSpend();
  openRunFromHash();
}

start();
