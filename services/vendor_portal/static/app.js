const MAX_BYTES = 25 * 1024 * 1024;
let authToken = null;

const el = (id) => document.getElementById(id);

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (authToken) headers["Authorization"] = `Bearer ${authToken}`;
  const res = await fetch(path, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

function badgeClass(status) {
  if (["CLEAN", "APPROVED", "INDEXED", "UPLOADED"].includes(status)) return "badge-ok";
  if (["QUARANTINED", "FAILED", "HIGH"].includes(status)) return "badge-danger";
  return "badge-warn";
}

function renderWorkspace(data) {
  el("vendor-name").textContent = `${data.vendor.name} (${data.vendor.contact_email})`;
  el("user-badge").classList.remove("hidden");
  el("auth-view").classList.add("hidden");
  el("workspace-view").classList.remove("hidden");

  const fuList = el("followups-list");
  if (!data.open_follow_ups.length) {
    fuList.innerHTML = `<p class="muted">No open follow-up questions right now.</p>`;
  } else {
    fuList.innerHTML = data.open_follow_ups
      .map(
        (f) => `
        <div class="item">
          <div class="item-header">
            <strong>${f.control_id}</strong>
            <span class="badge ${badgeClass(f.priority)}">${f.priority}</span>
          </div>
          <p>${f.question_text}</p>
        </div>`
      )
      .join("");
  }

  const subList = el("submissions-list");
  if (!data.submissions.length) {
    subList.innerHTML = `<p class="muted">No submissions yet.</p>`;
  } else {
    subList.innerHTML = data.submissions
      .map(
        (s) => `
        <div class="item">
          <div class="item-header">
            <strong>v${s.version_number} · ${s.submission_type}</strong>
            <span class="badge ${badgeClass(s.status)}">${s.status}</span>
          </div>
          <p class="muted">${s.notes || "No notes"}</p>
          ${(s.documents || [])
            .map(
              (d) => `
              <div class="item-header" style="margin-top:6px; font-size:13px;">
                <span>${d.original_filename} (${(d.size_bytes / 1024).toFixed(1)} KB)</span>
                <span>
                  <span class="badge ${badgeClass(d.scan_status)}">Scan: ${d.scan_status}</span>
                  <span class="badge ${badgeClass(d.ingest_status)}">${d.ingest_status}</span>
                </span>
              </div>`
            )
            .join("")}
        </div>`
      )
      .join("");
  }
}

async function loadWorkspace() {
  const data = await apiFetch("/api/v1/workspace");
  renderWorkspace(data);
}

el("sign-in-btn").addEventListener("click", async () => {
  el("auth-error").classList.add("hidden");
  authToken = el("token-input").value.trim();
  try {
    await loadWorkspace();
  } catch (err) {
    authToken = null;
    el("auth-error").textContent = err.message;
    el("auth-error").classList.remove("hidden");
  }
});

el("sign-out-btn").addEventListener("click", () => {
  authToken = null;
  el("user-badge").classList.add("hidden");
  el("workspace-view").classList.add("hidden");
  el("auth-view").classList.remove("hidden");
});

function setProgress(pct, stageText, etaText = "") {
  const wrap = el("progress-wrap");
  wrap.classList.remove("hidden");
  const clamped = Math.max(0, Math.min(100, Math.round(pct)));
  el("progress-bar").style.width = `${clamped}%`;
  el("progress-pct").textContent = `${clamped}%`;
  el("progress-stage").textContent = stageText;
  el("progress-eta").textContent = etaText;
}

el("upload-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const feedback = el("upload-feedback");
  const uploadBtn = el("upload-btn");
  feedback.classList.remove("hidden");
  feedback.textContent = "Starting upload & assessment pipeline...";

  const file = el("file-input").files[0];
  if (!file) return;
  if (file.size > MAX_BYTES) {
    feedback.textContent = "File exceeds 25 MB limit.";
    return;
  }

  uploadBtn.disabled = true;
  let timer = null;
  const startedAt = Date.now();

  try {
    setProgress(10, "Step 1/4: Creating versioned submission...", "Est. ~45-75s total (CPU Gemma 3 4B)");
    const sub = await apiFetch("/api/v1/submissions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        submission_type: el("submission-type").value,
        notes: el("submission-notes").value,
      }),
    });

    const contentType = file.name.toLowerCase().endsWith(".json")
      ? "application/json"
      : "application/pdf";

    setProgress(25, "Step 2/4: Minting tenant-scoped GCS V4 Signed URL...", "Enforcing 4-layer tenant isolation");
    const signed = await apiFetch(`/api/v1/submissions/${sub.id}/upload-url`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: file.name,
        content_type: contentType,
        size_bytes: file.size,
      }),
    });

    feedback.textContent = `Signed URL minted (${signed.document.gcs_uri}).`;
    setProgress(15, "Step 3/4: Running file-type validation, PDF heuristics & parsing...", "Fast check (< 2s)");

    const formData = new FormData();
    formData.append("file", file);
    const scanRes = await apiFetch(
      `/api/v1/submissions/${sub.id}/documents/${signed.document.id}/confirm`,
      { method: "POST", body: formData }
    );

    let msg = `Scan verdict: ${scanRes.scan.verdict} — ${scanRes.scan.detail}`;

    if (scanRes.assessment_session) {
      const sess = scanRes.assessment_session;
      const total = sess.total_controls;
      const controlTimes = [];
      let lastScore = 0;

      for (let i = 0; i < total; i++) {
        const ctl = sess.controls[i];
        const basePct = 20 + (i / total) * 80;
        const avgSec = controlTimes.length
          ? controlTimes.reduce((a, b) => a + b, 0) / controlTimes.length
          : 20;
        const estRemaining = Math.round(avgSec * (total - i));
        setProgress(
          basePct,
          `Evaluating ${ctl.control_id} (${i + 1}/${total}): ${ctl.title}...`,
          `Est. ~${estRemaining}s remaining (${Math.round(avgSec)}s/control via ${sess.model})`
        );

        const ctlRes = await apiFetch(
          `/api/v1/submissions/${sub.id}/assessments/${sess.assessment_id}/controls/${i}`,
          { method: "POST" }
        );
        controlTimes.push(ctlRes.elapsed_sec || 15);
        lastScore = ctlRes.overall_risk_score;

        const donePct = 20 + ((i + 1) / total) * 80;
        const newAvg = controlTimes.reduce((a, b) => a + b, 0) / controlTimes.length;
        const remAfter = Math.round(newAvg * (total - i - 1));
        feedback.textContent =
          `${msg} | Completed ${i + 1}/${total}: ${ctlRes.control_id} → ${ctlRes.verdict} (${ctlRes.elapsed_sec}s)`;
        setProgress(
          donePct,
          i + 1 < total
            ? `Completed ${i + 1}/${total} controls (${ctlRes.control_id}: ${ctlRes.verdict})`
            : `Complete — All ${total}/${total} controls evaluated!`,
          i + 1 < total
            ? `Avg ${newAvg.toFixed(1)}s/control · est. ~${remAfter}s remaining`
            : `Finished in ${((Date.now() - startedAt) / 1000).toFixed(1)}s · Overall Risk Score: ${lastScore}`
        );
      }
      msg += ` | Live Assessment Complete (${sess.model}): ${total} controls evaluated, Risk Score ${lastScore} (Status: UNDER_REVIEW — open Admin Console to review!).`;
    } else if (scanRes.assessment_error) {
      setProgress(100, "Uploaded & Scanned (Assessment Warning)", "");
      msg += ` | Assessment warning: ${scanRes.assessment_error}`;
    } else {
      setProgress(100, "Complete", "");
    }

    feedback.textContent = msg;
    el("upload-form").reset();
    await loadWorkspace();
  } catch (err) {
    if (timer) clearInterval(timer);
    setProgress(0, "Upload failed", err.message);
    feedback.textContent = `Upload failed: ${err.message}`;
  } finally {
    uploadBtn.disabled = false;
  }
});
