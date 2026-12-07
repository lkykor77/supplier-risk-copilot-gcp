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

el("upload-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const feedback = el("upload-feedback");
  feedback.classList.remove("hidden");
  feedback.textContent = "Validating file and requesting tenant-scoped Signed URL...";

  const file = el("file-input").files[0];
  if (!file) return;
  if (file.size > MAX_BYTES) {
    feedback.textContent = "File exceeds 25 MB limit.";
    return;
  }

  try {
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

    const signed = await apiFetch(`/api/v1/submissions/${sub.id}/upload-url`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: file.name,
        content_type: contentType,
        size_bytes: file.size,
      }),
    });

    feedback.textContent = `Signed URL minted (${signed.document.gcs_uri}). Running malware scan hook...`;

    const formData = new FormData();
    formData.append("file", file);
    const scanRes = await apiFetch(
      `/api/v1/submissions/${sub.id}/documents/${signed.document.id}/confirm`,
      { method: "POST", body: formData }
    );

    let msg = `Scan verdict: ${scanRes.scan.verdict} — ${scanRes.scan.detail}`;
    if (scanRes.assessment) {
      msg += ` | Live Assessment Complete (${scanRes.assessment.model}): ${scanRes.assessment.findings_count} controls evaluated, Risk Score ${scanRes.assessment.overall_risk_score} (Status: UNDER_REVIEW).`;
    } else if (scanRes.assessment_error) {
      msg += ` | Assessment warning: ${scanRes.assessment_error}`;
    }
    feedback.textContent = msg;
    el("upload-form").reset();
    await loadWorkspace();
  } catch (err) {
    feedback.textContent = `Upload failed: ${err.message}`;
  }
});
