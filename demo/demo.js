"use strict";

const el = (id) => document.getElementById(id);
const reports = new Map();
const stageNames = {
  first: "First region",
  second: "Second region",
  review1: "First source check",
  review2: "Second source check",
  retry: "Feedback decision",
};
let current,
  active,
  timer,
  generation = 0,
  selectedRegion;
let shown = new Set();

function node(tag, value) {
  const item = document.createElement(tag);
  if (value !== undefined) item.textContent = value;
  return item;
}

function formatAnswer(value) {
  if (!value) return "—";
  const [number, scale] = value;
  if (number == null) return "Unanswered";
  return scale === "percent"
    ? number + "%"
    : [number, scale].filter(Boolean).join(" ");
}

async function api(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok)
    throw Object.assign(new Error(data.error || "Request failed."), { data });
  return data;
}

function status(message, state = "") {
  if (el("phase").textContent !== message) el("phase").textContent = message;
  el("status").dataset.state = state;
}

function buttons() {
  el("example").disabled = !reports.size;
  el("live").disabled =
    !reports.size || Boolean(current && active && current.token === active.id);
  el("live").textContent = active
    ? current?.token === active.id
      ? "Running live…"
      : "View active live run"
    : "▶  Run live";
  el("recorded").disabled = !reports.size || current?.token === "recorded";
}

function reset(uid) {
  ++generation;
  clearTimeout(timer);
  el("example").value = uid;
  const report = reports.get(uid);
  el("question").textContent = report.question;
  const path = "/media/page/" + uid;
  el("page").src = path;
  el("page").alt = report.company + " financial report page";
  el("open-page").href = path;
  el("caption").textContent =
    report.company + " · TAT-DQA document page " + report.page;
  el("box").hidden = true;
  selectedRegion = null;
  el("a").textContent = el("c").textContent = "—";
  el("outcome").hidden = true;
  el("mode").textContent = "";
  el("elapsed").textContent = "";
  el("trace").replaceChildren();
  shown = new Set();
  current = null;
  buttons();
}

function placeholder(text) {
  const p = node("p", text);
  p.className = "empty";
  el("trace").replaceChildren(p);
}

function choose(uid) {
  reset(uid);
  history.replaceState(null, "", "#example/" + uid);
  placeholder(
    "Run the agent or open a recorded example to inspect its actions.",
  );
  status("Live runs use the local model and can take several minutes.");
}

function highlight(event, navigate) {
  const [l, t, r, b] = event.box;
  Object.assign(el("box").style, {
    left: l * 100 + "%",
    top: t * 100 + "%",
    width: (r - l) * 100 + "%",
    height: (b - t) * 100 + "%",
  });
  el("box").hidden = false;
  el("caption").textContent =
    reports.get(current.uid).company +
    " · " +
    stageNames[event.name] +
    " outlined on the original page";
  if (navigate) {
    selectedRegion = event.name;
    document.querySelector(".document").scrollIntoView({ block: "nearest" });
  }
}

function region(event) {
  const row = el("region-template").content.firstElementChild.cloneNode(true);
  row.querySelector("h3").textContent = stageNames[event.name];
  row.querySelector(".locate").onclick = () => highlight(event, true);
  row.querySelector("a").href = event.crop;
  const img = row.querySelector("img");
  img.src = event.crop;
  img.alt =
    stageNames[event.name] +
    " rendered from the original PDF at higher resolution";
  img.onerror = () =>
    (img.alt = "Crop image unavailable. Check the local source PDF.");
  row.querySelector("summary").textContent =
    "OCR text · " + event.ocr.length + " fragments";
  row.querySelector("pre").textContent =
    event.ocr.join("\n") || "No text recognized.";
  if (event.plan?.action)
    row
      .querySelector(".eventhead")
      .after(node("p", "Model action · " + words(event.plan.action)));
  if (!selectedRegion) highlight(event, false);
  return row;
}

function words(label) {
  return String(label || "").replaceAll("_", " ");
}

function traceRow(event) {
  if (event.crop) return region(event);
  const item = node("article");
  item.className = "event";
  item.append(node("h3", stageNames[event.name]));
  if (event.decision)
    item.append(
      node(
        "p",
        [words(event.decision.action), event.decision.reason]
          .filter(Boolean)
          .join(" · "),
      ),
    );
  const validation = event.validation;
  if (validation?.operands?.length) {
    const list = node("ul");
    for (const op of validation.operands) {
      const entry = node("li");
      entry.append(
        node("b", op.value_text || op.value),
        document.createTextNode(
          " · " +
            [op.period, op.label, op.scale, op.unit]
              .filter(Boolean)
              .join(" · "),
        ),
      );
      list.append(entry);
    }
    item.append(list);
  }
  if (event.calculator) {
    const calc = node("p");
    calc.append(
      node("b", "Calculator · "),
      document.createTextNode(
        words(validation?.operation) +
          " → " +
          (event.calculator.ok
            ? formatAnswer(event.calculator.prediction)
            : event.calculator.error?.message),
      ),
    );
    item.append(calc);
    const operands = validation?.operands || [];
    if (
      event.calculator.ok &&
      validation.operation === "percent_change" &&
      operands.length === 2
    ) {
      const [oldValue, newValue] = operands.map(
        (op) => op.value_text || op.value,
      );
      item.append(
        node(
          "p",
          "(" + newValue + " − " + oldValue + ") ÷ " + oldValue + " × 100",
        ),
      );
    }
  }
  if (event.judge?.verdict)
    item.append(node("p", "Model verdict · " + words(event.judge.verdict)));
  if (event.pdf_source_check)
    item.append(
      node(
        "p",
        "PDF source check · " +
          (event.pdf_source_check.ok ? "matched" : "insufficient support"),
      ),
    );
  if (event.corroborated_draft)
    item.append(
      node("p", "The checked source supports the single-pass answer."),
    );
  const feedback = event.reason || event.error || validation?.reason;
  if (feedback) item.append(node("p", "Feedback · " + words(feedback)));
  return item;
}

function display(data) {
  if (Number.isFinite(data.elapsed)) {
    const minutes = Math.floor(data.elapsed / 60);
    el("elapsed").textContent =
      " · " +
      minutes +
      "m " +
      String(data.elapsed % 60).padStart(2, "0") +
      "s elapsed";
  }
  el("mode").textContent =
    data.mode === "recorded" ? "Recorded run" : "Live run";
  status(
    (data.mode === "recorded" ? "Saved final-test run" : "Live inference") +
      " · " +
      data.phase,
    data.state,
  );
  el("a").textContent = formatAnswer(data.baseline);
  if (data.events.length && shown.size === 0) el("trace").replaceChildren();
  for (const event of data.events) {
    if (!shown.has(event.name)) {
      el("trace").append(traceRow(event));
      shown.add(event.name);
    }
  }
  if (data.result) {
    const result = data.result;
    el("c").textContent = formatAnswer(result.prediction);
    const source =
      result.answer_source === "source_review"
        ? "Submitted the source-reviewed answer"
        : "Retained the full-page answer";
    el("outcome").textContent =
      source +
      ". Stop reason · " +
      words(result.stop_reason) +
      ". " +
      result.tools_used +
      " tool calls · " +
      result.calls +
      " model calls · " +
      Math.round(result.seconds) +
      " s of recorded work. Dataset reference · " +
      formatAnswer(data.reference) +
      ".";
    el("outcome").hidden = false;
  }
}

async function watch(token, uid) {
  reset(uid);
  history.replaceState(null, "", "#" + token + "/" + uid);
  current = { token, uid };
  const version = generation;
  buttons();
  placeholder(
    token === "recorded"
      ? "Opening the saved evidence…"
      : "The first region will appear when the agent selects and reads it.",
  );
  async function poll() {
    if (version !== generation) return;
    try {
      const data = await api("/api/runs/" + token + "/" + uid);
      if (version !== generation) return;
      display(data);
      if (data.state === "running") timer = setTimeout(poll, 1200);
      else {
        if (active?.id === token) active = null;
        buttons();
      }
    } catch (error) {
      if (version !== generation) return;
      status(error.message, "failed");
      if (token !== "recorded") timer = setTimeout(poll, 3000);
    }
  }
  await poll();
}

el("example").onchange = () => choose(el("example").value);
el("recorded").onclick = () => watch("recorded", el("example").value);
el("live").onclick = async () => {
  if (active) return watch(active.id, active.uid);
  const uid = el("example").value;
  el("live").disabled = el("recorded").disabled = el("example").disabled = true;
  try {
    active = await api("/api/live", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uid }),
    });
  } catch (error) {
    if (error.data?.id) active = error.data;
    else {
      status(error.message, "failed");
      buttons();
      return;
    }
  }
  await watch(active.id, active.uid);
};

async function init() {
  const catalog = await api("/api/catalog");
  el("example").replaceChildren();
  for (const report of catalog.examples) {
    reports.set(report.uid, report);
    el("example").add(new Option(report.company, report.uid));
  }
  for (const [key, name] of [
    ["A", "Single pass"],
    ["B", "One region"],
    ["C", "Full agent"],
  ]) {
    const block = node("span", name + " ");
    block.append(node("strong", catalog.scores[key].join("/")));
    el("scores").append(block);
  }
  active = catalog.active;
  const [requested, uid] = location.hash.slice(1).split("/");
  if (
    reports.has(uid) &&
    (requested === "recorded" || /^[a-f0-9]{32}$/.test(requested))
  )
    await watch(requested, uid);
  else if (requested === "example" && reports.has(uid) && !active) choose(uid);
  else if (active) await watch(active.id, active.uid);
  else choose(catalog.examples[0].uid);
}
init().catch((error) => status(error.message, "failed"));
