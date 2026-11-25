(() => {
  "use strict";

  /* ---- Config ----------------------------------------------------------- */
  const POLL_MS = 2000;

  const COLUMNS = ["Accession", "Patient", "Exam", "Priority", "Status", "MedBridge notified"];

  const STATUS_LABEL = {
    RECEIVED: "Received",
    ACQUIRING: "Acquiring",
    COMPLETED: "Completed",
    FAILED: "Failed",
  };

  /* ---- State ------------------------------------------------------------ */
  const state = {
    exams: [],
    activeId: null,      // string, compared with String(exam.id)
    casesFor: null,      // modality the case list was last loaded for
    caseTicket: 0,       // discards case lists that arrive out of date
    notice: null,        // { text, status } shown instead of the status message
    pending: false,      // a perform or notify request is in flight
    listKey: null,       // last rendered worklist, used to skip redundant redraws
  };

  /* ---- DOM references --------------------------------------------------- */
  const $ = (id) => document.getElementById(id);
  const ui = {
    conn: $("conn"),
    worklist: $("worklist"),
    count: $("worklist-count"),
    section: $("scan-section"),
    detail: $("detail"),
    form: $("scan-form"),
    select: $("case"),
    field: $("case").closest(".field"),
    note: $("case-note"),
    perform: $("btn-perform"),
    notify: $("btn-notify"),
    msg: $("scan-msg"),
  };

  /* ---- Helpers ---------------------------------------------------------- */

  /** Build an element. Text children are inserted as text, never as HTML. */
  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value == null) continue;
      if (key === "class") node.className = value;
      else node.setAttribute(key, value);
    }
    node.append(...children);
    return node;
  }

  async function api(path, options) {
    const res = await fetch(path, options);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = body.detail;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail || body));
    }
    return body;
  }

  const fullName = (e) => `${e.given ?? ""} ${e.family ?? ""}`.trim();
  const capitalise = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");
  const activeExam = () => state.exams.find((e) => String(e.id) === state.activeId);
  const isScannable = (e) => e.status === "RECEIVED" || e.status === "FAILED";

  function notifyText(e) {
    if (e.status !== "COMPLETED") return "";
    if (e.notify === "SENT") return "Yes";
    return e.notify ? "Failed" : "Not sent";
  }

  /* ---- Worklist --------------------------------------------------------- */

  function cell(content, cls) {
    const td = el("td", { class: cls });
    if (content instanceof Node) td.append(content);
    else td.textContent = content || "–";
    if (!content) td.classList.add("muted");
    return td;
  }

  function rowFor(e) {
    const tr = el("tr", { class: "pick", tabindex: "0", "data-id": e.id });
    if (String(e.id) === state.activeId) tr.setAttribute("aria-current", "true");

    const priority = el("span", { class: "priority", "data-level": (e.priority || "").toLowerCase() },
      capitalise(e.priority));
    const status = el("span", { class: "badge", "data-status": e.status },
      STATUS_LABEL[e.status] || e.status);

    tr.append(
      cell(e.accession, "num"),
      cell(fullName(e)),
      cell(`${e.exam_text} (${e.modality})`),
      cell(priority),
      cell(status),
      cell(notifyText(e)),
    );
    return tr;
  }

  function renderWorklist() {
    const key = JSON.stringify([state.exams, state.activeId]);
    if (key === state.listKey) return;
    state.listKey = key;

    const { exams } = state;
    ui.count.textContent = exams.length ? `${exams.length} ${exams.length === 1 ? "order" : "orders"}` : "";

    if (!exams.length) {
      ui.worklist.replaceChildren(
        el("p", { class: "empty" }, "No orders received yet. Orders arrive from MedBridge on the MLLP port."),
      );
      return;
    }

    // Rebuilding the table drops keyboard focus, so put it back afterwards.
    const focused = document.activeElement?.closest?.("tr.pick");
    const focusedId = focused ? focused.dataset.id : null;

    const head = el("thead", {}, el("tr", {}, ...COLUMNS.map((c) => el("th", { scope: "col" }, c))));
    const body = el("tbody", {}, ...exams.map(rowFor));
    ui.worklist.replaceChildren(el("table", {}, head, body));

    if (focusedId != null) {
      ui.worklist.querySelector(`tr.pick[data-id="${CSS.escape(focusedId)}"]`)?.focus();
    }
  }

  /* ---- Scan panel ------------------------------------------------------- */

  function statusMessage(e) {
    switch (e.status) {
      case "ACQUIRING": return { text: "Acquiring and sending images to Orthanc…", status: "ACQUIRING" };
      case "COMPLETED": return { text: "Scan complete. Images are in Orthanc.", status: "COMPLETED" };
      case "FAILED":    return { text: e.error || "Scan failed.", status: "FAILED" };
      default:          return { text: "", status: "" };
    }
  }

  function renderMessage(e) {
    const { text, status } = state.notice || statusMessage(e);
    if (ui.msg.textContent !== text) ui.msg.textContent = text;  // avoid re-announcing identical text
    ui.msg.dataset.status = status;
  }

  function syncControls(e) {
    const scannable = isScannable(e);
    ui.field.hidden = !scannable;
    ui.note.hidden = !scannable;
    ui.perform.hidden = !scannable;
    ui.perform.textContent = e.status === "FAILED" ? "Perform scan again" : "Perform scan";
    ui.perform.disabled = state.pending || ui.select.options.length === 0;
    ui.notify.hidden = !(e.status === "COMPLETED" && e.notify !== "SENT");
    ui.notify.disabled = state.pending;
  }

  function renderDetail() {
    const e = activeExam();
    ui.section.hidden = !e;
    if (!e) return;

    const rows = [
      ["Patient", `${fullName(e)} (${e.sex || "?"}, born ${e.dob})`],
      ["Patient ID", e.patient_id],
      ["Exam", `${e.exam_text} (${e.modality})`],
      ["Priority", capitalise(e.priority)],
      ["Reason", e.reason || "–"],
      ["Order / accession", `${e.placer} / ${e.accession}`],
      ["Status", STATUS_LABEL[e.status] || e.status],
    ];
    if (e.scan_case) rows.push(["Case used", e.scan_case]);
    if (e.error) rows.push(["Error", e.error, "is-error"]);
    if (e.notify === "FAILED") rows.push(["Notify error", e.notify_error, "is-error"]);

    ui.detail.replaceChildren(
      ...rows.flatMap(([label, value, cls]) => [el("dt", {}, label), el("dd", { class: cls }, value ?? "")]),
    );

    syncControls(e);
    renderMessage(e);
  }

  async function loadCases(e) {
    if (!isScannable(e) || state.casesFor === e.modality) return;

    const ticket = ++state.caseTicket;
    state.casesFor = e.modality;

    try {
      const list = await api(`/library?modality=${encodeURIComponent(e.modality)}`);
      if (ticket !== state.caseTicket) return;
      ui.select.replaceChildren(
        ...list.map((c) => el("option", { value: c.case },
  `${c.case} · ${c.series} series (${(c.series_names || []).join(", ")}) · ${c.images} images`)),
      );
      ui.note.textContent = list.length
        ? `Only ${e.modality} cases are listed, because the exam is ${e.modality}.`
        : `No ${e.modality} case in scan_library/. Add a folder of .dcm files.`;
    } catch (err) {
      if (ticket !== state.caseTicket) return;
      state.casesFor = null;                       // retry on the next poll
      ui.select.replaceChildren();
      ui.note.textContent = `Could not load stored cases: ${err.message}`;
    }

    const current = activeExam();
    if (current) syncControls(current);
  }

  /* ---- Rendering entry point -------------------------------------------- */

  function render() {
    renderWorklist();
    renderDetail();
    const e = activeExam();
    if (e) loadCases(e);
  }

  /* ---- Actions ---------------------------------------------------------- */

  function openExam(id) {
    state.activeId = String(id);
    state.casesFor = null;       // reload the library each time an order is opened
    state.caseTicket++;
    state.notice = null;
    render();
  }

  async function performScan(ev) {
    ev.preventDefault();
    const e = activeExam();
    if (!e || !isScannable(e) || !ui.select.value || state.pending) return;

    state.pending = true;
    state.notice = null;
    syncControls(e);

    try {
      await api(`/exams/${encodeURIComponent(e.id)}/perform`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ case: ui.select.value }),
      });
    } catch (err) {
      state.notice = { text: err.message, status: "FAILED" };
    } finally {
      state.pending = false;
    }
    await refresh();
  }

  async function notifyAgain() {
    const e = activeExam();
    if (!e || state.pending) return;

    state.pending = true;
    state.notice = null;
    syncControls(e);

    try {
      await api(`/exams/${encodeURIComponent(e.id)}/notify`, { method: "POST" });
    } catch (err) {
      state.notice = { text: `Notification failed: ${err.message}`, status: "FAILED" };
    } finally {
      state.pending = false;
    }
    await refresh();
  }

  /* ---- Polling ---------------------------------------------------------- */

  function setConnection(ok) {
    ui.conn.dataset.state = ok ? "live" : "offline";
    ui.conn.textContent = ok ? "Live" : "Offline";
    ui.conn.title = ok ? `Refreshing every ${POLL_MS / 1000} s` : "Cannot reach the simulator backend";
  }

  async function refresh() {
    try {
      state.exams = await api("/exams");
      setConnection(true);
    } catch (_) {
      setConnection(false);
      return;                    // keep showing the last known data
    }
    render();
  }

  // Sequential timer rather than setInterval: a slow response never overlaps the next poll.
  function schedulePoll() {
    setTimeout(async () => {
      if (!document.hidden) await refresh();
      schedulePoll();
    }, POLL_MS);
  }

  /* ---- Wiring ----------------------------------------------------------- */

  ui.worklist.addEventListener("click", (ev) => {
    const row = ev.target.closest("tr.pick");
    if (row) openExam(row.dataset.id);
  });

  ui.worklist.addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    const row = ev.target.closest("tr.pick");
    if (!row) return;
    ev.preventDefault();
    openExam(row.dataset.id);
  });

  ui.form.addEventListener("submit", performScan);
  ui.notify.addEventListener("click", notifyAgain);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

  refresh().finally(schedulePoll);
})();
