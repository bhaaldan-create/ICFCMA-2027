const I = window.ICFCMA;
const state = { csrf: "", user: null };

function csrf() {
  const match = document.cookie.match(/(?:^|; )icfcma_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : state.csrf;
}

async function api(path, options = {}) {
  const headers = Object.assign({}, options.headers || {});
  if (!(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  if (options.method && options.method !== "GET") headers["X-CSRF-Token"] = csrf();
  const response = await fetch(path, Object.assign({ credentials: "same-origin" }, options, { headers }));
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(I.labelError(data.detail || response.statusText));
  return data;
}

function columnKey(column) {
  return ({ submission_id: "submissionId" }[column]) || column;
}

function cell(column, value) {
  if (value === null || value === undefined || value === "") return "";
  if (I.LTR_COLUMNS.has(column) || column === "code") return I.ltr(value);
  return I.escapeHtml(I.labelValue(value));
}

function table(columns, rows) {
  if (!rows || !rows.length) return "<p>" + I.escapeHtml(I.t("noneYet")) + "</p>";
  return "<div class='table-wrap'><table><thead><tr>" + columns.map((c) => "<th>" + I.escapeHtml(I.t(columnKey(c))) + "</th>").join("") + "</tr></thead><tbody>" +
    rows.map((row) => "<tr>" + columns.map((c) => "<td>" + cell(c, row[c]) + "</td>").join("") + "</tr>").join("") +
    "</tbody></table></div>";
}

function showWork() {
  document.getElementById("auth-card").hidden = true;
  document.getElementById("work").hidden = false;
  document.getElementById("who").innerHTML = I.ltr(state.user.email) + " · " + I.escapeHtml(I.labelValue(state.user.role));
  refresh();
}

async function refresh() {
  const subs = await api("/api/submissions");
  document.getElementById("subs").innerHTML = table(["code", "title", "status"], subs.submissions);
  try {
    const reviews = await api("/api/reviews/mine");
    document.getElementById("reviews").innerHTML = table(["id", "submission_id", "status", "recommendation"], reviews.reviews);
  } catch {
    document.getElementById("reviews").textContent = I.t("noReviews");
  }
}

document.getElementById("login-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    const data = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email: form.get("email"), password: form.get("password") }) });
    state.csrf = data.csrf; state.user = data.user; showWork();
  } catch (err) {
    const el = document.getElementById("auth-error"); el.hidden = false; el.textContent = err.message;
  }
};

document.getElementById("register-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    const data = await api("/api/auth/register", { method: "POST", body: JSON.stringify({
      email: form.get("email"), password: form.get("password"), full_name: form.get("full_name")
    })});
    state.csrf = data.csrf; state.user = data.user; showWork();
  } catch (err) {
    const el = document.getElementById("auth-error"); el.hidden = false; el.textContent = err.message;
  }
};

document.getElementById("logout").onclick = async () => {
  await api("/api/auth/logout", { method: "POST", body: "{}" });
  location.reload();
};

document.getElementById("submit-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  const created = await api("/api/submissions", { method: "POST", body: JSON.stringify({
    title: form.get("title"),
    abstract: form.get("abstract"),
    keywords: form.get("keywords"),
    track: form.get("track"),
    funding: form.get("funding"),
    conflicts: form.get("conflicts"),
    ai_disclosure: form.get("ai_disclosure"),
    authors: [{ full_name: form.get("author_name"), orcid: form.get("author_orcid"), is_corresponding: true }]
  })});
  const fileBody = new FormData();
  fileBody.append("manuscript", form.get("manuscript"));
  await api("/api/submissions/" + created.id + "/files", { method: "POST", body: fileBody });
  await api("/api/submissions/" + created.id + "/submit", { method: "POST", body: "{}" });
  event.target.reset();
  refresh();
};

document.addEventListener("icfcma:langchange", () => {
  I.applyDocument();
  I.bindToggles();
  if (state.user) showWork();
});

I.applyDocument();
I.bindToggles();
api("/api/auth/me").then((data) => { state.user = data.user; showWork(); }).catch(() => {});
