const state = { csrf: "", user: null, view: "overview" };

function csrf() {
  const match = document.cookie.match(/(?:^|; )icfcma_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : state.csrf;
}

async function api(path, options = {}) {
  const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
  if (options.method && options.method !== "GET") headers["X-CSRF-Token"] = csrf();
  if (options.body instanceof FormData) delete headers["Content-Type"];
  const response = await fetch(path, Object.assign({ credentials: "same-origin" }, options, { headers }));
  const text = await response.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { detail: text }; }
  if (!response.ok) throw new Error(data.detail || response.statusText);
  return data;
}

function showApp() {
  document.getElementById("login").hidden = true;
  document.getElementById("app").hidden = false;
  document.getElementById("who").textContent = state.user.email + " · " + state.user.role;
  render();
}

async function boot() {
  try {
    const me = await api("/api/auth/me");
    state.user = me.user;
    showApp();
  } catch {
    document.getElementById("login").hidden = false;
  }
}

document.getElementById("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  const error = document.getElementById("login-error");
  error.hidden = true;
  try {
    const data = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
    });
    state.csrf = data.csrf;
    state.user = data.user;
    showApp();
  } catch (err) {
    error.hidden = false;
    error.textContent = err.message;
  }
});

document.getElementById("logout").addEventListener("click", async () => {
  await api("/api/auth/logout", { method: "POST", body: "{}" });
  location.reload();
});

document.querySelectorAll("aside nav button").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll("aside nav button").forEach((b) => b.classList.remove("active"));
    button.classList.add("active");
    state.view = button.dataset.view;
    document.getElementById("view-title").textContent = button.textContent;
    render();
  });
});

async function render() {
  const view = document.getElementById("view");
  view.innerHTML = "<p class='muted'>Loading…</p>";
  try {
    if (state.view === "overview") return renderOverview(view);
    if (state.view === "content") return renderContent(view);
    if (state.view === "committees") return renderCommittees(view);
    if (state.view === "submissions") return renderSubmissions(view);
    if (state.view === "reviews") return renderReviews(view);
    if (state.view === "publishers") return renderPublishers(view);
    if (state.view === "integrations") return renderIntegrations(view);
    if (state.view === "users") return renderUsers(view);
    if (state.view === "backups") return renderBackups(view);
    if (state.view === "approvals") return renderApprovals(view);
    if (state.view === "mcp") return renderMcp(view);
  } catch (err) {
    view.innerHTML = "<p class='error'>" + err.message + "</p>";
  }
}

async function renderOverview(view) {
  const data = await api("/api/admin/dashboard");
  view.innerHTML = "<div class='cards'>" + Object.entries(data).map(([k, v]) =>
    "<div class='card'><span>" + k.replaceAll("_", " ") + "</span><b>" + v + "</b></div>"
  ).join("") + "</div>";
}

async function renderContent(view) {
  const data = await api("/api/admin/content");
  view.innerHTML = "<form id='content-form' class='card'><div class='row'><input name='key' placeholder='key' required><select name='lang'><option>en</option><option>ar</option></select><input name='title' placeholder='title'></div><textarea name='body' rows='4' placeholder='body'></textarea><button>Save block</button></form>" +
    table(["key", "lang", "title", "body"], data.blocks);
  document.getElementById("content-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    await api("/api/admin/content", { method: "POST", body: JSON.stringify({
      key: form.get("key"), lang: form.get("lang"), title: form.get("title"), body: form.get("body"), published: true
    })});
    render();
  };
}

async function renderCommittees(view) {
  const data = await api("/api/admin/committees");
  view.innerHTML = "<form id='committee-form' class='card'><div class='row'><select name='committee_type'><option>scientific</option><option>organizing</option></select><input name='track' placeholder='track'><input name='name_en' placeholder='Name EN' required><input name='name_ar' placeholder='Name AR'><input name='orcid' placeholder='ORCID'></div><div class='row'><input name='affiliation_en' placeholder='Affiliation EN'><input name='country_en' placeholder='Country'><input name='expertise_en' placeholder='Expertise'></div><button>Add member</button></form>" +
    table(["id", "committee_type", "track", "name_en", "name_ar", "orcid", "published"], data.members);
  document.getElementById("committee-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.target).entries());
    form.published = true;
    form.sort_order = 100;
    await api("/api/admin/committees", { method: "POST", body: JSON.stringify(form) });
    render();
  };
}

async function renderSubmissions(view) {
  const data = await api("/api/submissions");
  view.innerHTML = table(["code", "title", "track", "status", "edas_paper_id"], data.submissions);
}

async function renderReviews(view) {
  const data = await api("/api/admin/reviews");
  view.innerHTML = table(["id", "submission_id", "reviewer_email", "status", "recommendation"], data.reviews);
}

async function renderPublishers(view) {
  const data = await api("/api/admin/publishers");
  view.innerHTML = "<form id='pub-form' class='card'><div class='row'><input name='name' placeholder='Publisher name' required><input name='contact_email' placeholder='Email'><input name='website' placeholder='Website'><select name='status'><option>prospect</option><option>unconfirmed</option><option>confirmed</option></select></div><textarea name='notes' placeholder='Notes'></textarea><label><input type='checkbox' name='written_confirmation'> Written confirmation received</label><button>Save publisher</button></form>" +
    table(["name", "status", "written_confirmation", "notes"], data.publishers);
  document.getElementById("pub-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    await api("/api/admin/publishers", { method: "POST", body: JSON.stringify({
      name: form.get("name"), contact_email: form.get("contact_email"), website: form.get("website"),
      status: form.get("status"), notes: form.get("notes"), written_confirmation: form.get("written_confirmation") === "on"
    })});
    render();
  };
}

async function renderIntegrations(view) {
  const data = await api("/api/admin/integrations");
  view.innerHTML = "<pre>" + JSON.stringify(data, null, 2) + "</pre>" +
    "<div class='row'><button id='probe-gmail'>Probe Gmail</button><button id='probe-orcid'>Lookup sample ORCID</button><button id='probe-ollama'>Ask Ollama</button></div>" +
    "<form id='edas-form' class='card'><label>Import EDAS spreadsheet CSV <input type='file' name='file' accept='.csv'></label><button>Import</button></form><pre id='int-out'></pre>";
  const out = document.getElementById("int-out");
  document.getElementById("probe-gmail").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/integrations/gmail/probe", { method: "POST", body: "{}" }), null, 2);
  };
  document.getElementById("probe-orcid").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/integrations/orcid", { method: "POST", body: JSON.stringify({ orcid: "0000-0002-2995-5308" }) }), null, 2);
  };
  document.getElementById("probe-ollama").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/integrations/ollama", { method: "POST", body: JSON.stringify({ prompt: "Reply with the single word ready." }) }), null, 2);
  };
  document.getElementById("edas-form").onsubmit = async (event) => {
    event.preventDefault();
    const body = new FormData(event.target);
    out.textContent = JSON.stringify(await api("/api/admin/integrations/edas/import", { method: "POST", body }), null, 2);
  };
}

async function renderUsers(view) {
  const data = await api("/api/admin/users");
  view.innerHTML = "<form id='user-form' class='card'><div class='row'><input name='email' type='email' placeholder='Email' required><input name='full_name' placeholder='Full name'><input name='password' type='password' placeholder='Password' required><select name='role'><option>author</option><option>reviewer</option><option>organizer</option><option>scientific_chair</option><option>publisher</option><option>admin</option></select></div><button>Create user</button></form>" +
    table(["email", "full_name", "role", "is_active"], data.users);
  document.getElementById("user-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.target).entries());
    await api("/api/admin/users", { method: "POST", body: JSON.stringify(form) });
    render();
  };
}

async function renderBackups(view) {
  const data = await api("/api/admin/backups");
  view.innerHTML = "<div class='row'><button id='make-backup'>Create backup</button></div>" + table(["filename", "size_bytes", "created_at"], data.backups);
  document.getElementById("make-backup").onclick = async () => {
    await api("/api/admin/backups", { method: "POST", body: "{}" });
    render();
  };
}

async function renderApprovals(view) {
  const data = await api("/api/admin/approvals");
  view.innerHTML = table(["id", "kind", "status", "requested_by", "created_at"], data.approvals) +
    "<div class='row'><input id='approval-id' placeholder='Approval ID'><button id='approve-btn'>Approve</button><button id='reject-btn'>Reject</button></div>";
  document.getElementById("approve-btn").onclick = async () => {
    await api("/api/admin/approvals/" + document.getElementById("approval-id").value + "/approve", { method: "POST", body: JSON.stringify({ note: "Approved in dashboard" }) });
    render();
  };
  document.getElementById("reject-btn").onclick = async () => {
    await api("/api/admin/approvals/" + document.getElementById("approval-id").value + "/reject", { method: "POST", body: JSON.stringify({ note: "Rejected in dashboard" }) });
    render();
  };
}

async function renderMcp(view) {
  const health = await api("/api/mcp/health");
  const data = await api("/api/admin/mcp/clients");
  view.innerHTML = "<pre>" + JSON.stringify(health, null, 2) + "</pre><p>Create a ChatGPT MCP client. The access token is shown once. Do not deploy a public URL without approval.</p><div class='row'><button id='make-mcp'>Create MCP client</button></div><pre id='mcp-secret'></pre>" +
    table(["name", "client_id", "scopes", "is_active"], data.clients);
  document.getElementById("make-mcp").onclick = async () => {
    const created = await api("/api/admin/mcp/clients", { method: "POST", body: JSON.stringify({ name: "ChatGPT" }) });
    document.getElementById("mcp-secret").textContent = JSON.stringify(created, null, 2);
  };
}

function table(columns, rows) {
  if (!rows || !rows.length) return "<p class='muted'>No records yet.</p>";
  return "<table><thead><tr>" + columns.map((c) => "<th>" + c + "</th>").join("") + "</tr></thead><tbody>" +
    rows.map((row) => "<tr>" + columns.map((c) => "<td>" + String(row[c] ?? "") + "</td>").join("") + "</tr>").join("") +
    "</tbody></table>";
}

boot();
