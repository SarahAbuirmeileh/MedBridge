export const $ = (id) => document.getElementById(id);

/** Create an element. Text is always set via textContent, never innerHTML. */
export function el(tag, { className, text, attrs, on } = {}, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  if (attrs) for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (on) for (const [evt, fn] of Object.entries(on)) node.addEventListener(evt, fn);
  node.append(...children);
  return node;
}

export const td = (text, className) => el("td", { text: text ?? "", className });

export function emptyState(text) {
  return el("p", { className: "empty", text });
}

/** kind: "ok" | "warn" | "bad" | "" (neutral) */
export function setMessage(node, text, kind = "") {
  node.className = kind ? `msg msg--${kind}` : "msg";
  node.textContent = text;
}

export async function withBusy(button, fn) {
  button.disabled = true;
  try { return await fn(); } finally { button.disabled = false; }
}



const STATUS_LABEL = { ACCEPTED: "Accepted", QUEUED: "Queued", REJECTED: "Rejected" };
const STATUS_KIND = { ACCEPTED: "ok", QUEUED: "warn", REJECTED: "bad" };
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");

/* Workflow progress (after the RIS accepted the order) */

const STAGES = ["ORDERED", "SCANNED", "AI_RUNNING", "READY"];
const STAGE_LABEL = {
  ORDERED: "Waiting for scan",
  SCANNED: "Scan received",
  AI_RUNNING: "AI segmentation running",
  READY: "Results ready",
  FAILED: "Processing failed",
};

let ohifUrl = "";
let selected = null;

/* Selected patient */

export function setPatient(p) {
  selected = p;
  $("patient-summary").replaceChildren(
    ...[["Patient", p.name, "name"], ["Gender", cap(p.gender || "unknown")],
        ["Born", p.birthDate || "unknown"], ["FHIR id", p.id]]
      .flatMap(([k, v, cls]) => [el("dt", { text: k }), el("dd", { text: v, className: cls })]));
  $("order-section").hidden = false;
  setMessage($("order-msg"), "");
  $("exam").focus();
}

function clearPatient() {
  selected = null;
  $("order-section").hidden = true;
  $("q").focus();
}

/* Requests table */

function statusCell(o) {
  const cell = el("td", {}, el("span", {
    className: `badge badge--${o.status.toLowerCase()}`,
    text: STATUS_LABEL[o.status] ?? o.status,
  }));
  if (o.last_error) cell.append(el("span", { className: "status-detail", text: o.last_error }));
  return cell;
}

function priorityCell(priority) {
  return el("td", {}, el("span", {
    className: priority === "urgent" ? "badge badge--urgent" : "",
    text: cap(priority),
  }));
}

/** Four-step tracker: ORDERED > SCANNED > AI_RUNNING > READY (FAILED marks the step that broke). */
function progressCell(o) {
  if (o.status !== "ACCEPTED") return el("td");   // not at the RIS yet, nothing to track
  const stage = o.stage || "ORDERED";
  const failed = stage === "FAILED";
  const idx = failed ? STAGES.indexOf(o.failed_at || "AI_RUNNING") : STAGES.indexOf(stage);

  const steps = el("ol", {
    className: "stepper",
    attrs: { "aria-label": `Progress: ${STAGE_LABEL[stage] ?? stage}` },
  }, ...STAGES.map((s, i) => el("li", {
    className: [
      i < idx || (i === idx && stage === "READY") ? "done" : "",
      i === idx && !failed && stage !== "READY" ? "current" : "",
      i === idx && failed ? "failed" : "",
    ].join(" ").trim(),
    attrs: { title: STAGE_LABEL[s] },
  })));

  const cell = el("td", {}, steps, el("span", {
    className: `status-detail${failed ? " status-detail--bad" : ""}`,
    text: STAGE_LABEL[stage] ?? stage,
  }));
  if (o.result_volume_ml != null)
    cell.append(el("span", { className: "status-detail", text: `Tumor volume ${o.result_volume_ml.toFixed(2)} mL` }));
  return cell;
}

/** Direct link into OHIF for this study. Shows up as soon as the scan is in Orthanc. */
function imagesCell(o) {
  const cell = el("td");
  if (o.status !== "ACCEPTED" || !o.study_uid || !ohifUrl) return cell;
  const ready = o.stage === "READY";
  cell.append(el("a", {
    className: "btn btn--text",
    text: ready ? "Open images + segmentation" : "View images",
    attrs: {
      href: `${ohifUrl}?StudyInstanceUIDs=${encodeURIComponent(o.study_uid)}`,
      target: "_blank", rel: "noopener noreferrer",
      "aria-label": `${ready ? "Open images and segmentation" : "View images"} for ${o.accession}`,
    },
  }));
  return cell;
}

async function resend(o) {
  try { await api.resendOrder(o.id); }
  catch (err) { setMessage($("orders-msg"), `Could not resend ${o.accession}: ${err.message}`, "bad"); return; }
  setMessage($("orders-msg"), "");
  loadOrders();
}

function renderOrders(list) {
  const box = $("orders");
  box.replaceChildren();
  if (!list.length) {
    box.append(emptyState("No requests yet. Choose a patient and send an imaging request."));
    return;
  }
  const rows = list.map((o) => {
    const action = el("td");
    if (o.status === "QUEUED" || o.status === "REJECTED") {
      action.append(el("button", {
        className: "btn btn--text", text: "Send again",
        attrs: { type: "button", "aria-label": `Send ${o.accession} again` },
        on: { click: () => resend(o) },
      }));
    }
    return el("tr", {},
      td(o.accession, "num"), td(o.patient_name), td(o.exam_text),
      priorityCell(o.priority), statusCell(o), progressCell(o), imagesCell(o), action);
  });
  const heads = ["Accession", "Patient", "Exam", "Priority", "Status", "Progress", "Images", ""];
  box.append(el("table", {},
    el("thead", {}, el("tr", {}, ...heads.map((h) =>
      el("th", { text: h, attrs: h ? { scope: "col" } : { "aria-label": "Actions" } })))),
    el("tbody", {}, ...rows)));
}

export async function loadOrders() {
  try {
    renderOrders(await api.listOrders());
    setMessage($("orders-msg"), "");
  } catch (err) {
    setMessage($("orders-msg"), `Could not load requests: ${err.message}`, "bad");
  }
}

async function loadExams() {
  try {
    const exams = await api.listExams();
    $("exam").replaceChildren(...exams.map((x) => el("option", { text: x.text, attrs: { value: x.code } })));
  } catch (err) {
    $("exam").replaceChildren();
    setMessage($("orders-msg"), `Could not load exam list: ${err.message}`, "bad");
  }
}

/** The OHIF base URL comes from the backend. Load it before the first table render so links appear immediately. */
async function loadConfig() {
  try {
    const c = await (await fetch("/config")).json();
    ohifUrl = c.ohif_viewer_url || "";
  } catch { /* no config: the table still works, just without viewer links */ }
}

/* Init */

export function initOrders() {
  $("btn-clear").addEventListener("click", clearPatient);
  $("btn-refresh").addEventListener("click", loadOrders);

  $("order-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!selected) return;
    const msg = $("order-msg");
    setMessage(msg, "Sending…");
    try {
      const o = await withBusy($("btn-send"), () => api.createOrder({
        patient_id: selected.id,
        exam_code: $("exam").value,
        priority: $("priority").value,
        reason: $("reason").value.trim() || null,
      }));
      const label = STATUS_LABEL[o.status] ?? o.status;
      setMessage(msg, `Request ${o.accession}: ${label}${o.last_error ? `. ${o.last_error}` : ""}`,
                 STATUS_KIND[o.status] ?? "");
      $("reason").value = "";
      loadOrders();
    } catch (err) {
      setMessage(msg, err.message, "bad");
    }
  });

  // Poll so the doctor sees the stage move without refreshing.
  setInterval(() => { if (!document.hidden) loadOrders(); }, 5000);

  return Promise.all([loadExams(), loadConfig().then(loadOrders)]);
}


const tabs = [$("tab-existing"), $("tab-new")];
const panels = { "tab-existing": $("panel-existing"), "tab-new": $("panel-new") };

function activateTab(tab, { focus = false } = {}) {
  for (const t of tabs) {
    const on = t === tab;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
    panels[t.id].hidden = !on;
  }
  if (focus) tab.focus();
}

function initTabs() {
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => activateTab(tab));
    tab.addEventListener("keydown", (e) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (step) {
        e.preventDefault();
        activateTab(tabs[(i + step + tabs.length) % tabs.length], { focus: true });
      }
    });
  });
}

function renderResults(list, query, onSelect) {
  const box = $("results");
  box.replaceChildren();
  if (!list.length) {
    box.append(emptyState(`No patient found for “${query}”. Check the spelling or add them under New patient.`));
    return;
  }
  const rows = list.map((p) =>
    el("tr", {},
      el("td", {}, el("button", {
        className: "btn btn--text", text: p.name,
        attrs: { type: "button", "aria-label": `Select ${p.name}` },
        on: { click: () => onSelect(p) },
      })),
      td(p.gender), td(p.birthDate, "num"),
    ));
  box.append(
    el("div", { className: "table-wrap" },
      el("table", {},
        el("thead", {}, el("tr", {}, ...["Name", "Gender", "Born"].map((h) => el("th", { text: h, attrs: { scope: "col" } })))),
        el("tbody", {}, ...rows))));
}

export function initPatients({ onSelect }) {
  initTabs();
  $("dob").max = new Date().toISOString().slice(0, 10);

  $("search-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("q").value.trim();
    const box = $("results");
    if (!q) { box.replaceChildren(); return; }
    const btn = e.currentTarget.querySelector("button[type=submit]");
    try {
      const list = await withBusy(btn, () => api.searchPatients(q));
      renderResults(list, q, onSelect);
    } catch (err) {
      box.replaceChildren(el("p", { className: "msg msg--bad", text: err.message }));
    }
  });

  $("panel-new").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    const msg = $("new-msg");
    setMessage(msg, "Saving…");
    try {
      const p = await withBusy(form.querySelector("button[type=submit]"), () =>
        api.createPatient({
          given: $("given").value.trim(),
          family: $("family").value.trim(),
          gender: $("gender").value,
          birth_date: $("dob").value,
        }));
      setMessage(msg, `Saved ${p.name} (FHIR id ${p.id}).`, "ok");
      form.reset();
      onSelect(p);
    } catch (err) {
      setMessage(msg, err.message, "bad");
    }
  });
}

/** Thin wrapper over fetch. Throws Error with a readable message on non-2xx. */
async function request(path, opts) {
  let res;
  try {
    res = await fetch(path, opts);
  } catch {
    throw new Error("Cannot reach the server. Check that the backend is running.");
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = body.detail;
    throw new Error(typeof d === "string" ? d : JSON.stringify(d ?? body));
  }
  return body;
}

const postJSON = (path, data) =>
  request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });

export const api = {
  searchPatients: (q) => request(`/patients?name=${encodeURIComponent(q)}`),
  createPatient: (p) => postJSON("/patients", p),
  listExams: () => request("/exams"),
  listOrders: () => request("/orders"),
  createOrder: (o) => postJSON("/orders", o),
  resendOrder: (id) => request(`/orders/${id}/resend`, { method: "POST" }),
};


initPatients({ onSelect: setPatient });
initOrders();