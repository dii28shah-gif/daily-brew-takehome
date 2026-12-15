const ARABIC_RE = /[\u0600-\u06FF]/;

function applyDirection(el, text) {
  if (typeof text === "string" && ARABIC_RE.test(text)) {
    el.dir = "rtl";
    el.style.textAlign = "right";
  } else {
    el.dir = "ltr";
    el.style.textAlign = "left";
  }
}

function makeMetaItem(label, value) {
  const div = document.createElement("div");
  div.className = "meta-item";
  const strong = document.createElement("strong");
  strong.textContent = label + ": ";
  const span = document.createElement("span");
  span.textContent = String(value);
  div.appendChild(strong);
  div.appendChild(span);
  return div;
}

function buildReceiptCard(title, receipt) {
  const card = document.createElement("article");
  card.className = "receipt-card";

  const head = document.createElement("div");
  head.className = "receipt-head";
  const left = document.createElement("span");
  left.textContent = title;
  const badge = document.createElement("span");
  badge.className = "badge";
  if (receipt.skipped_llm) {
    badge.textContent = "SKIPPED LLM";
  } else if (receipt.cache_hit) {
    badge.textContent = "CACHE HIT";
  } else {
    badge.textContent = String(receipt.model);
  }
  head.appendChild(left);
  head.appendChild(badge);
  card.appendChild(head);

  const ans = document.createElement("p");
  ans.className = "receipt-answer";
  ans.textContent = String(receipt.answer);
  applyDirection(ans, receipt.answer);
  card.appendChild(ans);

  const meta = document.createElement("div");
  meta.className = "meta-grid";
  const costText =
    typeof receipt.cost_inr === "number"
      ? "₹" + receipt.cost_inr.toFixed(4)
      : String(receipt.cost_inr);
  meta.appendChild(makeMetaItem("Model", receipt.model));
  meta.appendChild(makeMetaItem("Route", receipt.route_reason));
  meta.appendChild(makeMetaItem("KB IDs", receipt.kb_ids));
  meta.appendChild(makeMetaItem("In tokens", receipt.input_tokens));
  meta.appendChild(makeMetaItem("Out tokens", receipt.output_tokens));
  meta.appendChild(makeMetaItem("Cost", costText));
  meta.appendChild(makeMetaItem("Latency (s)", receipt.latency_s));
  card.appendChild(meta);

  return card;
}

function formatSummaryCell(val, colIndex, version) {
  if (val !== "pending") {
    return String(val);
  }
  if (colIndex === 5) {
    return "pending (answers not scored yet)";
  }
  const label = String(version || "").toLowerCase();
  const reason = label === "baseline" ? "baseline run incomplete" : "improved run incomplete";
  return "pending (" + reason + ")";
}

function renderSummary(data) {
  const metaEl = document.getElementById("price-meta");
  metaEl.textContent =
    "Date: " + data.source_date + " | 1 USD = ₹" + data.usd_to_inr;
  document.getElementById("formula-text").textContent = "Formula: " + data.formula;

  const tbody = document.getElementById("summary-body");
  tbody.replaceChildren();
  for (const row of data.summary) {
    const tr = document.createElement("tr");
    const values = [
      row.version,
      row.avg_input_tokens,
      row.avg_output_tokens,
      row.cost_per_1000_inr,
      row.avg_latency_s,
      row.good_answers,
    ];
    values.forEach((val, idx) => {
      const td = document.createElement("td");
      td.textContent = formatSummaryCell(val, idx, row.version);
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  }
}

function renderPairs(items) {
  const list = document.getElementById("receipts-list");
  list.replaceChildren();
  for (const item of items) {
    const block = document.createElement("div");
    block.className = "pair-block";

    const q = document.createElement("p");
    q.className = "pair-question";
    q.textContent = item.id + ". " + item.question;
    applyDirection(q, item.question);
    block.appendChild(q);

    const grid = document.createElement("div");
    grid.className = "pair-grid";
    grid.appendChild(buildReceiptCard("BASELINE RECEIPT", item.baseline));
    grid.appendChild(buildReceiptCard("IMPROVED RECEIPT", item.improved));
    block.appendChild(grid);

    list.appendChild(block);
  }
}

let isPublicDemo = false;

function applyPublicDemoState(publicDemo) {
  isPublicDemo = Boolean(publicDemo);
  if (!isPublicDemo) {
    return;
  }
  const btn = document.getElementById("ask-btn");
  const input = document.getElementById("question-input");
  const statusEl = document.getElementById("live-status");
  btn.hidden = false;
  btn.disabled = true;
  btn.textContent = "Ask live";
  input.disabled = true;
  statusEl.textContent = "Disabled in the public demo to protect API quota. Run locally to try it.";
}

async function loadSavedResults() {
  const res = await fetch("api/results");
  if (!res.ok) {
    throw new Error("Failed to load saved results.");
  }
  const data = await res.json();
  applyPublicDemoState(data.public_demo);
  renderSummary(data);
  renderPairs(data.items);
}

async function handleAskSubmit(event) {
  event.preventDefault();
  const btn = document.getElementById("ask-btn");
  if (btn.disabled || isPublicDemo) {
    return;
  }

  const questionInput = document.getElementById("question-input");
  const errorEl = document.getElementById("live-error");
  const statusEl = document.getElementById("live-status");
  const slot = document.getElementById("live-receipt-slot");

  errorEl.hidden = true;
  errorEl.textContent = "";
  btn.disabled = true;
  btn.textContent = "Brewing...";
  statusEl.textContent = "Calling Brew Buddy...";

  try {
    const payload = {
      question: questionInput.value,
      country: document.getElementById("country-select").value,
      use_retrieval: document.getElementById("opt-retrieval").checked,
      use_skip: document.getElementById("opt-skip").checked,
      use_routing: document.getElementById("opt-routing").checked,
      use_cache: document.getElementById("opt-cache").checked,
    };
    const res = await fetch("api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "Request failed.");
    }

    const qWrap = document.createElement("p");
    qWrap.className = "pair-question";
    qWrap.textContent = "Question: " + data.receipt.question;
    applyDirection(qWrap, data.receipt.question);

    const card = buildReceiptCard(
      "LIVE RECEIPT (" + data.receipt.country.toUpperCase() + ")",
      data.receipt
    );
    slot.replaceChildren(qWrap, card);
    statusEl.textContent = "Done.";
  } catch (err) {
    errorEl.textContent = err.message || "Unexpected error.";
    errorEl.hidden = false;
    statusEl.textContent = "";
  } finally {
    btn.disabled = isPublicDemo;
    btn.textContent = "Ask live";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  loadSavedResults().catch((err) => {
    const errorEl = document.getElementById("live-error");
    errorEl.textContent = err.message;
    errorEl.hidden = false;
  });
  document.getElementById("ask-form").addEventListener("submit", handleAskSubmit);
});
