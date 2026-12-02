from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["Admin UI"])


ADMIN_HTML = r"""
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Universal Smart Report Generator | Admin</title>
  <style>
    :root { color-scheme: light; --ink:#172033; --muted:#667085; --line:#dce3ec; --blue:#2457a7; --bg:#f4f7fb; }
    * { box-sizing:border-box; }
    body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 Segoe UI,Arial,sans-serif; }
    .shell { max-width:1120px; margin:34px auto; padding:0 20px; }
    header { display:flex; justify-content:space-between; align-items:center; gap:16px; margin-bottom:22px; }
    h1 { font-size:25px; margin:0; letter-spacing:-.4px; }
    .sub { color:var(--muted); margin:4px 0 0; }
    .tag { background:#e8f1ff; color:#174a91; padding:6px 10px; border-radius:20px; font-size:12px; font-weight:700; white-space:nowrap; }
    .layout { display:grid; grid-template-columns:370px 1fr; gap:20px; align-items:start; }
    .card { background:white; border:1px solid var(--line); border-radius:14px; box-shadow:0 4px 18px #20334d0a; padding:22px; }
    h2 { font-size:17px; margin:0 0 16px; }
    label { display:block; font-size:13px; font-weight:650; margin:13px 0 5px; }
    input,select { width:100%; padding:10px 11px; border:1px solid #cbd5e1; border-radius:8px; background:white; color:var(--ink); font:14px Segoe UI,Arial,sans-serif; }
    input:focus,select:focus { outline:2px solid #c8dcff; border-color:#5787d5; }
    .grid2 { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
    .checkrow { display:flex; align-items:center; gap:8px; margin-top:14px; color:#475467; font-size:13px; }
    .checkrow input { width:auto; }
    button { width:100%; border:0; border-radius:9px; padding:12px 16px; margin-top:19px; background:var(--blue); color:white; font-size:14px; font-weight:700; cursor:pointer; }
    button:disabled { opacity:.6; cursor:wait; }
    .note { font-size:12px; color:var(--muted); margin-top:12px; }
    .status { display:none; padding:11px 13px; border-radius:8px; margin-top:14px; font-size:13px; white-space:pre-wrap; }
    .status.error { display:block; color:#9b1c1c; background:#fff0f0; border:1px solid #ffd0d0; }
    .status.ok { display:block; color:#17633a; background:#ecfdf3; border:1px solid #b7ebc9; }
    .previewHead { display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:13px; }
    .previewHead h2 { margin:0; }
    .download { display:none; text-decoration:none; background:#eaf2ff; color:#174a91; border-radius:8px; padding:8px 12px; font-weight:700; font-size:13px; }
    iframe { width:100%; height:760px; border:1px solid var(--line); border-radius:9px; background:#f8fafc; }
    .placeholder { height:760px; border:1px dashed #cbd5e1; border-radius:9px; display:flex; flex-direction:column; justify-content:center; align-items:center; color:#98a2b3; text-align:center; padding:20px; }
    .placeholder strong { color:#667085; margin-bottom:5px; }
    .hidden { display:none !important; }
    footer { color:#7b8494; font-size:11px; margin:18px 2px; }
    @media(max-width:850px) { .layout { grid-template-columns:1fr; } iframe,.placeholder { height:650px; } header { align-items:flex-start; flex-direction:column; } }
  </style>
</head>
<body>
<div class="shell">
  <header>
    <div>
      <h1>Universal Smart Report Generator</h1>
      <p class="sub">Administrator workspace · Generate and preview laboratory report drafts</p>
    </div>
    <span class="tag">LOCAL DEVELOPMENT</span>
  </header>

  <div class="layout">
    <section class="card">
      <h2>Generate report</h2>
      <form id="reportForm">
        <label for="engine">Database engine</label>
        <select id="engine" disabled><option value="mssql">Microsoft SQL Server</option></select>

        <div class="grid2">
          <div>
            <label for="host">Host</label>
            <input id="host" value="localhost" required>
          </div>
          <div>
            <label for="database">Database</label>
            <input id="database" value="solar_db" required>
          </div>
        </div>

        <label for="schema">Schema</label>
        <input id="schema" value="dbo">

        <label for="auth">Authentication</label>
        <select id="auth">
          <option value="windows">Windows Authentication</option>
          <option value="password">SQL Server username/password</option>
        </select>

        <div id="credentials" class="hidden">
          <label for="username">Username</label>
          <input id="username" autocomplete="username">
          <label for="password">Password</label>
          <input id="password" type="password" autocomplete="current-password">
        </div>

        <label for="driver">ODBC driver</label>
        <input id="driver" value="ODBC Driver 18 for SQL Server" required>

        <div class="checkrow">
          <input type="checkbox" id="encrypt" checked>
          <label for="encrypt" style="margin:0;font-weight:500">Encrypt connection</label>
        </div>
        <div class="checkrow">
          <input type="checkbox" id="trust" checked>
          <label for="trust" style="margin:0;font-weight:500">Trust server certificate (development only)</label>
        </div>

        <label for="patientId">Patient identifier</label>
        <input id="patientId" placeholder="Enter patient identifier" required>

        <label for="maxRecords">Maximum result records</label>
        <input id="maxRecords" type="number" min="1" max="5000" value="1000" required>

        <button id="generateBtn" type="submit">Generate draft PDF</button>
        <div id="status" class="status" role="status"></div>
        <p class="note">The source database is accessed through the existing read-only retrieval workflow. This interface creates draft reports only; it does not approve or release clinical reports.</p>
      </form>
    </section>

    <section class="card">
      <div class="previewHead">
        <h2>PDF preview</h2>
        <a id="downloadLink" class="download" download="universal_smart_report_draft.pdf">Download PDF</a>
      </div>
      <div id="placeholder" class="placeholder">
        <strong>No report generated yet</strong>
        <span>Enter a patient identifier and generate a draft to preview it here.</span>
      </div>
      <iframe id="pdfPreview" class="hidden" title="Generated laboratory report preview"></iframe>
    </section>
  </div>
  <footer>Universal Smart Report Generator · Internal development interface · Do not expose publicly without authentication and access controls.</footer>
</div>

<script>
(() => {
  const form = document.getElementById("reportForm");
  const auth = document.getElementById("auth");
  const credentials = document.getElementById("credentials");
  const status = document.getElementById("status");
  const button = document.getElementById("generateBtn");
  const preview = document.getElementById("pdfPreview");
  const placeholder = document.getElementById("placeholder");
  const download = document.getElementById("downloadLink");
  let currentObjectUrl = null;

  auth.addEventListener("change", () => {
    credentials.classList.toggle("hidden", auth.value !== "password");
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    status.className = "status";
    status.textContent = "";
    button.disabled = true;
    button.textContent = "Generating report…";
    download.style.display = "none";

    const authMode = auth.value;
    const connection = {
      engine: "mssql",
      host: document.getElementById("host").value.trim(),
      database: document.getElementById("database").value.trim(),
      auth_mode: authMode,
      driver: document.getElementById("driver").value.trim(),
      schema_name: document.getElementById("schema").value.trim() || null,
      encrypt: document.getElementById("encrypt").checked,
      trust_server_certificate: document.getElementById("trust").checked
    };
    if (authMode === "password") {
      connection.username = document.getElementById("username").value;
      connection.password = document.getElementById("password").value;
    }

    const body = {
      connection,
      patient_identifier: document.getElementById("patientId").value.trim(),
      max_records: Number(document.getElementById("maxRecords").value)
    };

    try {
      const response = await fetch("/api/v1/reports/generate-from-source", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body)
      });

      if (!response.ok) {
        let detail = `Request failed (${response.status})`;
        const contentType = response.headers.get("content-type") || "";
        if (contentType.includes("application/json")) {
          const data = await response.json();
          detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data, null, 2);
        } else {
          detail = (await response.text()).slice(0, 1500) || detail;
        }
        throw new Error(detail);
      }

      const contentType = response.headers.get("content-type") || "";
      if (!contentType.includes("application/pdf")) {
        throw new Error("The server response was not a PDF. Check the API response.");
      }

      const blob = await response.blob();
      if (currentObjectUrl) URL.revokeObjectURL(currentObjectUrl);
      currentObjectUrl = URL.createObjectURL(blob);
      preview.src = currentObjectUrl;
      preview.classList.remove("hidden");
      placeholder.classList.add("hidden");
      download.href = currentObjectUrl;
      download.style.display = "inline-block";
      status.className = "status ok";
      status.textContent = "Draft generated successfully. Review the PDF before any clinical use.";
    } catch (error) {
      status.className = "status error";
      status.textContent = error.message || "An unexpected error occurred.";
    } finally {
      button.disabled = false;
      button.textContent = "Generate draft PDF";
    }
  });
})();
</script>
</body>
</html>
"""


@router.get("/admin", response_class=HTMLResponse, include_in_schema=False)
def admin_workspace():
    return HTMLResponse(content=ADMIN_HTML)
