const statusMsg = document.getElementById("status-msg");
const reportRoot = document.getElementById("report-root");

function basename(path) {
  return path.split("/").pop();
}

function renderReport(data) {
  const { inspection_id, timestamp_utc, report, ai_explanation } = data;
  const s = report.summary;

  document.getElementById("meta-id").textContent = `ID: ${inspection_id}`;
  document.getElementById("meta-time").textContent = `Time: ${timestamp_utc}`;

  const badge = document.getElementById("overall-badge");
  badge.textContent = report.overall_status;
  badge.className = `badge ${report.overall_status === "PASS" ? "badge-pass" : "badge-fail"}`;

  // Section A — Inputs
  const ts = `?t=${Date.now()}`;
  document.getElementById("in-bg-img").src = report.inputs.bg + ts;
  document.getElementById("in-bg-name").textContent = basename(report.inputs.bg);
  document.getElementById("in-fg-img").src = report.inputs.fg + ts;
  document.getElementById("in-fg-name").textContent = basename(report.inputs.fg);
  document.getElementById("in-mask-img").src = report.inputs.mask + ts;
  document.getElementById("in-mask-name").textContent = basename(report.inputs.mask);
  document.getElementById("in-json-name").textContent = basename(report.inputs.json);
  document.getElementById("in-json-count").textContent = `${s.total_in_json} parts listed`;

  // Section B — KPIs
  document.getElementById("kpi-total").textContent = s.total_in_json;
  document.getElementById("kpi-present").textContent = s.present_count;
  document.getElementById("kpi-absent").textContent = s.absent_count;
  document.getElementById("kpi-uncertain").textContent = s.uncertain_count;
  document.getElementById("kpi-extra").textContent = s.extra_in_real_count;

  // Missing Banner
  const banner = document.getElementById("missing-banner");
  const missingList = document.getElementById("missing-list");
  if (s.missing_part_names.length > 0) {
    banner.classList.remove("ok");
    missingList.innerHTML = `<strong>${s.missing_part_names.join(", ")}</strong>`;
  } else {
    banner.classList.add("ok");
    missingList.textContent = "No confirmed missing components.";
  }

  // Visual Overlays
  document.getElementById("out-real-present").src = report.outputs.real_present + ts;
  document.getElementById("out-cad-present").src = report.outputs.cad_present + ts;
  document.getElementById("out-real-absent").src = report.outputs.real_absent + ts;

  // Component Grid (3 columns, all visible parts, no scrollbar)
  const order = { ABSENT: 0, PRESENT: 1, UNCERTAIN: 2 };
  const visibleParts = report.parts
    .filter((p) => p.status !== "NOT_VISIBLE")
    .sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9));

  const partsGrid = document.getElementById("parts-grid");
  partsGrid.innerHTML = visibleParts
    .map((p) => {
      const cls = p.status === "PRESENT" ? "badge-pass" : p.status === "ABSENT" ? "badge-fail" : "badge-warn";
      return `<div class="part-row" title="${p.name}">
        <span class="muted">#${p.stencil_value}</span>
        <span class="part-name">${p.name}</span>
        <span class="part-num">${p.pixel_count.toLocaleString()}</span>
        <span class="part-num">${p.presence_score}</span>
        <span class="badge ${cls}">${p.status}</span>
      </div>`;
    })
    .join("");

  // AI Explanation
  const aiBadge = document.getElementById("ai-badge");
  aiBadge.textContent = ai_explanation.ai_available ? `GROQ (${ai_explanation.model})` : "DETERMINISTIC FALLBACK";
  aiBadge.className = `badge ${ai_explanation.ai_available ? "badge-pass" : "badge-warn"}`;
  document.getElementById("ai-overall").textContent = ai_explanation.overall_explanation;

  const recs = document.getElementById("ai-recs");
  recs.innerHTML = (ai_explanation.corrective_recommendations || [])
    .slice(0, 2)
    .map((r) => `<li>${r}</li>`)
    .join("");

  reportRoot.classList.remove("hidden");
}

document.getElementById("btn-run-sample").addEventListener("click", async () => {
  const sampleId = document.getElementById("sample-select").value;
  statusMsg.textContent = `Running inspection on ${sampleId}...`;
  try {
    const res = await fetch(`/api/inspect/sample/${sampleId}`, { method: "POST" });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    renderReport(data);
    statusMsg.textContent = `Completed ${data.inspection_id}.`;
  } catch (err) {
    statusMsg.textContent = `Error: ${err.message}`;
  }
});

document.getElementById("upload-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  statusMsg.textContent = "Uploading and running inspection...";
  try {
    const formData = new FormData(e.target);
    const res = await fetch("/api/inspect/upload", { method: "POST", body: formData });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    renderReport(data);
    statusMsg.textContent = `Completed ${data.inspection_id}.`;
  } catch (err) {
    statusMsg.textContent = `Error: ${err.message}`;
  }
});

document.getElementById("btn-submission-mode").addEventListener("click", () => {
  document.body.classList.add("submission-mode");
  document.getElementById("btn-exit-submission").classList.remove("hidden");
});

document.getElementById("btn-exit-submission").addEventListener("click", () => {
  document.body.classList.remove("submission-mode");
  document.getElementById("btn-exit-submission").classList.add("hidden");
});

document.getElementById("btn-print").addEventListener("click", () => window.print());
