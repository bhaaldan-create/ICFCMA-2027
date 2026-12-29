const I = window.ICFCMA;
const state = { csrf: "", user: null, view: "overview", contentFlash: "", inboxFocus: "" };

function t(key) { return I.t(key); }
function esc(value) { return I.escapeHtml(value); }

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
  if (!response.ok) throw new Error(I.labelError(data.detail || response.statusText));
  return data;
}

function applyChrome() {
  I.applyDocument();
  I.bindToggles();
  document.querySelectorAll("aside nav button").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === state.view);
  });
  const titleKey = state.view === "automation" ? "automation" : state.view === "inbox" ? "conferenceInbox" : state.view === "testmode" ? "testMode" : state.view;
  document.getElementById("view-title").textContent = t(titleKey);
  if (state.user) {
    document.getElementById("who").innerHTML = I.ltr(state.user.email) + " · " + esc(I.labelValue(state.user.role));
  }
}

function showApp() {
  document.getElementById("login").hidden = true;
  document.getElementById("app").hidden = false;
  applyChrome();
  bindNotifications();
  refreshTestModeBanner();
  render();
}

async function refreshTestModeBanner() {
  const banner = document.getElementById("test-mode-banner");
  if (!banner) return;
  try {
    const data = await api("/api/admin/test-mode");
    banner.hidden = !data.enabled;
    banner.textContent = t("testModeBanner") + " · " + (data.recipient || "");
  } catch (_err) {
    banner.hidden = true;
  }
}

async function boot() {
  applyChrome();
  const params = new URLSearchParams(location.search);
  if (params.get("view")) state.view = params.get("view");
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
    state.view = button.dataset.view;
    applyChrome();
    render();
  });
});

document.addEventListener("icfcma:langchange", () => {
  applyChrome();
  if (!document.getElementById("app").hidden) render();
});

async function render() {
  const view = document.getElementById("view");
  view.innerHTML = "<p class='muted'>" + esc(t("loading")) + "</p>";
  try {
    if (state.view === "overview") return renderOverview(view);
    if (state.view === "automation") return renderAutomation(view);
    if (state.view === "operations") return renderOperations(view);
    if (state.view === "inbox") return renderInbox(view);
    if (state.view === "templates") return renderTemplates(view);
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
    if (state.view === "testmode") return renderTestMode(view);
  } catch (err) {
    view.innerHTML = "<p class='error'>" + esc(err.message) + "</p>";
  }
}

function cell(column, value) {
  if (value === null || value === undefined || value === "") return "";
  if (I.LTR_COLUMNS.has(column)) return I.ltr(value);
  if (column === "summary") return esc(labelSummary(value));
  if (column === "status" && (value === "ok" || value === "done")) return esc(t("completed"));
  if (typeof value === "boolean" || ["status", "role", "mode", "trigger", "committee_type", "track", "lang", "recommendation", "kind", "published", "is_active", "written_confirmation"].includes(column)) {
    return esc(I.labelValue(value));
  }
  return esc(I.labelValue(value) === String(value) ? value : I.labelValue(value));
}

function labelSummary(value) {
  const text = String(value || "");
  if (I.lang() !== "ar") return text;
  return text
    .replace("Email and Committees", "البريد واللجان")
    .replace("Manuscripts and Peer Review", "البحوث والتحكيم")
    .replace("Publishers", "الناشرون")
    .replace("Website and EDAS", "الموقع وEDAS")
    .replace("Monitoring, Reports and Backups", "المراقبة والتقارير والنسخ الاحتياطي")
    .replace("completed in automatic mode.", "اكتمل في الوضع التلقائي.")
    .replace("completed in approval mode.", "اكتمل في وضع انتظار الموافقة.")
    .replace("completed in manual mode.", "اكتمل في الوضع اليدوي.")
    .replace("Scheduled run skipped because the workflow is in manual mode.", "تم تخطي التشغيل المجدول لأن سير العمل في الوضع اليدوي.");
}

function table(columns, rows) {
  if (!rows || !rows.length) return "<p class='muted'>" + esc(t("empty")) + "</p>";
  const id = "tbl-" + Math.random().toString(36).slice(2);
  return "<input class='search-box' data-filter='" + id + "' placeholder='" + esc(t("searchPlaceholder")) + "' aria-label='" + esc(t("search")) + "'>" +
    "<div class='table-wrap'><table id='" + id + "'><thead><tr>" +
    columns.map((c) => "<th>" + esc(t(columnKey(c))) + "</th>").join("") +
    "</tr></thead><tbody>" +
    rows.map((row) => "<tr>" + columns.map((c) => "<td>" + cell(c, row[c]) + "</td>").join("") + "</tr>").join("") +
    "</tbody></table></div>";
}

function columnKey(column) {
  const map = {
    workflow_key: "workflow",
    committee_type: "committeeType",
    name_en: "nameEn",
    name_ar: "nameAr",
    edas_paper_id: "edasPaperId",
    submission_id: "submissionId",
    reviewer_email: "reviewerEmail",
    written_confirmation: "writtenConfirmation",
    full_name: "fullName",
    is_active: "active",
    size_bytes: "sizeBytes",
    created_at: "createdAt",
    requested_by: "requestedBy",
    client_id: "id",
    is_active: "active",
  };
  return map[column] || column;
}

function bindSearch(view) {
  view.querySelectorAll("[data-filter]").forEach((input) => {
    input.addEventListener("input", () => {
      const needle = input.value.trim().toLowerCase();
      view.querySelectorAll("#" + input.dataset.filter + " tbody tr").forEach((row) => {
        row.hidden = needle && !row.textContent.toLowerCase().includes(needle);
      });
    });
  });
}

function kv(pairs) {
  return "<dl class='kv'>" + pairs.map(([label, value]) =>
    "<dt>" + esc(label) + "</dt><dd>" + value + "</dd>"
  ).join("") + "</dl>";
}

function statusText(value) {
  return esc(I.labelValue(value));
}

async function renderAutomation(view) {
  const data = await api("/api/admin/automation");
  document.getElementById("view-title").textContent = t("automation");
  view.innerHTML = "<div class='automation'>" +
    "<div class='row'><button id='auth-toggle'>" + esc(data.external_actions_authorized ? t("authorized") : t("unauthorized")) + "</button></div>" +
    "<p class='muted'>" + esc(t("draftOnly")) + ": " + esc(data.draft_only ? t("yes") : t("no")) + ". " + esc(t("draftOnlyOn")) + "</p>" +
    (data.last_correspondence_test ? ("<div class='card'><h3>" + esc(t("lastCorrespondenceTest")) + "</h3>" +
      kv(Object.entries(data.last_correspondence_test.display || {}).map(([label, value]) => [label, esc(value)])) +
      "</div>") : "") +
    "<div class='cards'>" + data.workflows.map((wf) => {
      const name = I.lang() === "ar" ? wf.name_ar : wf.name_en;
      return "<article class='card workflow'><h3>" + esc(name) + "</h3>" +
        "<p>" + esc(I.labelValue(wf.mode)) + " · " + esc(wf.enabled ? t("enabled") : t("disabled")) + "</p>" +
        "<p class='muted'>" + esc(t("interval")) + ": " + esc(wf.interval_minutes) + " · " + esc(t("lastStatus")) + ": " + statusText(wf.last_status === "ok" ? "completed" : (wf.last_status || "never_run")) + "</p>" +
        "<div class='row'><button data-enable='" + esc(wf.key) + "' data-on='" + (!wf.enabled) + "'>" + esc(wf.enabled ? t("disable") : t("enable")) + "</button>" +
        "<select data-mode='" + esc(wf.key) + "'>" +
        ["automatic", "approval", "manual"].map((mode) => "<option value='" + mode + "'" + (wf.mode === mode ? " selected" : "") + ">" + esc(I.labelValue(mode)) + "</option>").join("") +
        "</select>" +
        "<input data-interval='" + esc(wf.key) + "' type='number' min='0' value='" + esc(wf.interval_minutes) + "' aria-label='" + esc(t("interval")) + "'>" +
        "<button data-save='" + esc(wf.key) + "'>" + esc(t("saveSchedule")) + "</button>" +
        "<button data-run='" + esc(wf.key) + "'>" + esc(t("runNow")) + "</button></div></article>";
    }).join("") + "</div>" +
    "<h3>" + esc(t("queue")) + "</h3>" + table(["id", "workflow_key", "trigger", "status", "requested_by"], data.queue) +
    "<h3>" + esc(t("history")) + "</h3>" + table(["id", "workflow_key", "trigger", "mode", "status", "summary"], data.history) +
    "</div>";
  bindSearch(view);
  document.getElementById("auth-toggle").onclick = async () => {
    const next = !data.external_actions_authorized;
    if (next && !confirm(t("confirmAuth"))) return;
    await api("/api/admin/automation/external-actions", { method: "POST", body: JSON.stringify({ authorized: next, confirm: true }) });
    render();
  };
  view.querySelectorAll("[data-enable]").forEach((button) => {
    button.onclick = async () => {
      await api("/api/admin/automation/workflows/" + button.dataset.enable, {
        method: "PATCH",
        body: JSON.stringify({ enabled: button.dataset.on === "true" }),
      });
      render();
    };
  });
  view.querySelectorAll("[data-save]").forEach((button) => {
    button.onclick = async () => {
      const key = button.dataset.save;
      const mode = view.querySelector("[data-mode='" + key + "']").value;
      const interval = Number(view.querySelector("[data-interval='" + key + "']").value || 0);
      await api("/api/admin/automation/workflows/" + key, {
        method: "PATCH",
        body: JSON.stringify({ mode: mode, interval_minutes: interval }),
      });
      render();
    };
  });
  view.querySelectorAll("[data-run]").forEach((button) => {
    button.onclick = async () => {
      await api("/api/admin/automation/workflows/" + button.dataset.run + "/run", { method: "POST", body: "{}" });
      render();
    };
  });
}

function deadlineRows(rows) {
  const map = {
    "Full paper submissions": ["deadlinePapers", "deadlinePapersValue"],
    "Peer review and decisions": ["deadlineReview", "deadlineReviewValue"],
    "Final manuscripts": ["deadlineFinal", "deadlineFinalValue"],
    "Conference dates": ["deadlineConference", "deadlineConferenceValue"],
  };
  return (rows || []).map((row) => {
    const keys = map[row.item];
    return {
      item: keys ? t(keys[0]) : row.item,
      value: keys ? t(keys[1]) : row.value,
      status: row.status,
    };
  });
}

async function renderOverview(view) {
  const data = await api("/api/admin/dashboard");
  const automation = data.automation || {};
  const counts = [
    ["users", "usersCount"],
    ["submissions", "submissionsCount"],
    ["reviews", "reviewsCount"],
    ["committee_members", "committeeCount"],
    ["pending_approvals", "pendingApprovals"],
  ];
  const committee = data.committee_status || {};
  const publishers = data.publisher_status || {};
  const manuscripts = data.manuscript_status || {};
  const daily = data.daily_report || {};
  view.innerHTML = "<div class='cards'>" + counts.map(([field, label]) =>
    "<div class='card'><span>" + esc(t(label)) + "</span><b>" + esc(data[field] ?? "") + "</b></div>"
  ).join("") + "</div>" +
    "<div class='card'><h3>" + esc(t("systemStatus")) + "</h3>" +
    kv([
      [t("gmail"), statusText(data.gmail)],
      [t("inbox"), statusText((data.inbox && data.inbox.status) || "")],
      [t("edas"), statusText(data.edas)],
      [t("ollama"), statusText(data.ollama)],
      [t("scheduler"), statusText(automation.scheduler || "")],
      [t("draftOnly"), esc(automation.draft_only ? t("yes") : t("no"))],
    ]) +
    "<div class='row'><button id='run-monitor'>" + esc(t("runMonitoring")) + "</button><button id='open-automation'>" + esc(t("openAutomation")) + "</button></div></div>" +
    "<h3>" + esc(t("pendingApprovals")) + "</h3><p>" + esc(data.pending_approvals) + "</p>" +
    "<h3>" + esc(t("committeeStatus")) + "</h3>" + kv([
      [t("total"), esc(committee.total ?? "")],
      [t("confirmedAcceptance"), esc(committee.confirmed_acceptance ?? "")],
      [t("pendingResponse"), esc(committee.pending_response ?? "")],
      [t("published"), esc(committee.published ?? "")],
      [t("publicationConsentPending"), esc(committee.publication_consent_pending ?? "")],
    ]) +
    "<h3>" + esc(t("publisherStatus")) + "</h3>" + kv([
      [t("total"), esc(publishers.total ?? "")],
      [t("confirmed"), esc(publishers.confirmed ?? "")],
      [t("unconfirmed"), esc(publishers.unconfirmed ?? "")],
    ]) +
    "<h3>" + esc(t("manuscriptStatus")) + "</h3>" + kv([
      [t("total"), esc(manuscripts.total ?? "")],
      [t("reviewsCount"), esc(manuscripts.reviews ?? "")],
    ]) +
    "<h3>" + esc(t("pendingCorrespondence")) + "</h3><p>" + esc(data.pending_correspondence ?? "") + "</p>" +
    "<h3>" + esc(t("upcomingDeadlines")) + "</h3>" + table(["item", "value", "status"], deadlineRows(data.upcoming_deadlines)) +
    "<h3>" + esc(t("completedOperations")) + "</h3>" + table(["id", "workflow_key", "status", "summary"], data.completed_operations || []) +
    "<h3>" + esc(t("errorsAttention")) + "</h3>" + table(["id", "action", "detail"], data.errors || []) +
    "<h3>" + esc(t("dailyReport")) + "</h3>" + kv([
      [t("date"), I.ltr(daily.date || "")],
      [t("runsToday"), esc(daily.runs_today ?? "")],
      [t("pendingApprovals"), esc(daily.pending_approvals ?? "")],
      [t("draftOnly"), esc(daily.draft_only ? t("yes") : t("no"))],
      [t("authorized"), esc(daily.external_actions_authorized ? t("yes") : t("no"))],
    ]);
  bindSearch(view);
  document.getElementById("run-monitor").onclick = async () => {
    await api("/api/admin/automation/workflows/monitoring_backups/run", { method: "POST", body: "{}" });
    render();
  };
  document.getElementById("open-automation").onclick = () => {
    state.view = "automation";
    applyChrome();
    render();
  };
}

const SITE_CONTENT_FIELDS = [
  ["hero_title", "cmsHeroTitle", 3],
  ["hero_lead", "cmsHeroLead", 4],
  ["conference_dates", "cmsDates", 2],
  ["conference_venue", "cmsVenue", 2],
  ["about_heading", "cmsAboutHeading", 2],
  ["about_p1", "cmsAboutP1", 4],
  ["about_p2", "cmsAboutP2", 3],
  ["submission_status", "cmsSubmissionStatus", 2],
  ["submission_detail", "cmsSubmissionDetail", 3],
  ["venue_heading", "cmsVenueHeading", 2],
  ["venue_p1", "cmsVenueP1", 4],
  ["venue_p2", "cmsVenueP2", 3],
  ["contact_name", "cmsContactName", 2],
  ["contact_role", "cmsContactRole", 2],
  ["contact_affiliation", "cmsContactAffiliation", 3],
  ["contact_email", "cmsContactEmail", 2],
];

function contentIndex(blocks) {
  const map = {};
  (blocks || []).forEach((row) => {
    map[row.key + ":" + row.lang] = row;
  });
  return map;
}

function fieldValue(map, key, lang) {
  const row = map[key + ":" + lang];
  return row ? row.body || "" : "";
}

function fieldTitle(map, key, lang, fallback) {
  const row = map[key + ":" + lang];
  return row && row.title ? row.title : fallback;
}

function fieldPublished(map, key) {
  const ar = map[key + ":ar"];
  const en = map[key + ":en"];
  if (!ar && !en) return true;
  return Boolean((ar && ar.published) || (en && en.published));
}

async function saveContentPair(key, arTitle, enTitle, arBody, enBody, published) {
  await api("/api/admin/content", { method: "POST", body: JSON.stringify({
    key, lang: "ar", title: arTitle, body: arBody, published
  })});
  await api("/api/admin/content", { method: "POST", body: JSON.stringify({
    key, lang: "en", title: enTitle, body: enBody, published
  })});
}

async function renderContent(view) {
  const data = await api("/api/admin/content");
  const map = contentIndex(data.blocks);
  const known = new Set(SITE_CONTENT_FIELDS.map((item) => item[0]));
  const extras = (data.blocks || []).filter((row) => !known.has(row.key));
  view.innerHTML =
    "<div class='card content-intro'><p>" + esc(t("contentIntro")) + "</p>" +
    "<div class='content-actions'><a class='btn-link' href='/ar.html' target='_blank' rel='noopener'>" + esc(t("previewArabicSite")) + "</a>" +
    "<a class='btn-link' href='/' target='_blank' rel='noopener'>" + esc(t("previewEnglishSite")) + "</a>" +
    "<button type='button' id='open-committees'>" + esc(t("editCommitteesOnSite")) + "</button></div>" +
    "<p class='muted'>" + esc(t("contentPreviewNote")) + "</p>" +
    "<p id='content-status' class='muted'" + (state.contentFlash ? "" : " hidden") + ">" + esc(state.contentFlash) + "</p></div>" +
    SITE_CONTENT_FIELDS.map(([key, labelKey, rows]) => {
      const published = fieldPublished(map, key);
      return "<form class='card content-field' data-key='" + esc(key) + "'>" +
        "<h3>" + esc(t(labelKey)) + "</h3>" +
        "<div class='content-grid'>" +
        "<label><span>" + esc(t("langAr")) + "</span><textarea name='ar' rows='" + rows + "' dir='rtl'>" + esc(fieldValue(map, key, "ar")) + "</textarea></label>" +
        "<label><span>" + esc(t("langEn")) + "</span><textarea name='en' rows='" + rows + "' dir='ltr'>" + esc(fieldValue(map, key, "en")) + "</textarea></label>" +
        "</div>" +
        "<label class='publish-toggle'><input type='checkbox' name='published'" + (published ? " checked" : "") + "> " + esc(t("showOnWebsite")) + "</label>" +
        "<button>" + esc(t("saveBlock")) + "</button></form>";
    }).join("") +
    "<form id='content-form' class='card'><h3>" + esc(t("advancedContent")) + "</h3><div class='row'><input name='key' placeholder='" + esc(t("key")) + "' required dir='ltr'><select name='lang'><option value='ar'>" + esc(t("langAr")) + "</option><option value='en'>" + esc(t("langEn")) + "</option></select><input name='title' placeholder='" + esc(t("title")) + "'></div><textarea name='body' rows='4' placeholder='" + esc(t("body")) + "'></textarea><button>" + esc(t("saveBlock")) + "</button></form>" +
    (extras.length ? table(["key", "lang", "title", "body", "published"], extras) : "");
  state.contentFlash = "";
  bindSearch(view);
  document.getElementById("open-committees").onclick = () => {
    state.view = "committees";
    applyChrome();
    render();
  };
  view.querySelectorAll("form.content-field").forEach((form) => {
    form.onsubmit = async (event) => {
      event.preventDefault();
      const key = form.dataset.key;
      const status = document.getElementById("content-status");
      status.hidden = false;
      status.textContent = t("saving");
      try {
        await saveContentPair(
          key,
          fieldTitle(map, key, "ar", t(SITE_CONTENT_FIELDS.find((item) => item[0] === key)[1])),
          fieldTitle(map, key, "en", t(SITE_CONTENT_FIELDS.find((item) => item[0] === key)[1])),
          form.ar.value,
          form.en.value,
          form.published.checked
        );
        state.contentFlash = t("contentSaved");
        render();
      } catch (err) {
        status.className = "error";
        status.textContent = err.message;
      }
    };
  });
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
  const members = data.members || [];
  view.innerHTML = "<div class='card content-intro'><p>" + esc(t("committeesIntro")) + "</p></div>" +
    "<form id='committee-form' class='card'><input type='hidden' name='member_id'>" +
    "<div class='row'><select name='committee_type'><option value='scientific'>" + esc(t("scientific")) + "</option><option value='organizing'>" + esc(t("organizing")) + "</option></select><input name='track' placeholder='" + esc(t("track")) + "'><input name='name_en' placeholder='" + esc(t("nameEn")) + "' required dir='ltr'><input name='name_ar' placeholder='" + esc(t("nameAr")) + "'><input name='orcid' placeholder='ORCID' dir='ltr'></div>" +
    "<div class='row'><input name='affiliation_en' placeholder='" + esc(t("affiliationEn")) + "' dir='ltr'><input name='affiliation_ar' placeholder='" + esc(t("affiliationAr")) + "'><input name='country_en' placeholder='" + esc(t("country")) + "'><input name='country_ar' placeholder='" + esc(t("countryAr")) + "'></div>" +
    "<div class='row'><input name='expertise_en' placeholder='" + esc(t("expertise")) + "' dir='ltr'><input name='expertise_ar' placeholder='" + esc(t("expertiseAr")) + "'></div>" +
    "<label class='publish-toggle'><input type='checkbox' name='published' checked> " + esc(t("showOnWebsite")) + "</label>" +
    "<button>" + esc(t("saveMember")) + "</button></form>" +
    "<input class='search-box' id='committee-search' placeholder='" + esc(t("searchPlaceholder")) + "' aria-label='" + esc(t("search")) + "'>" +
    "<div class='table-wrap'><table id='committee-table'><thead><tr><th>" + esc(t("nameAr")) + "</th><th>" + esc(t("nameEn")) + "</th><th>" + esc(t("track")) + "</th><th>" + esc(t("published")) + "</th><th></th></tr></thead><tbody>" +
    members.map((row) => "<tr data-id='" + esc(row.id) + "'><td>" + esc(row.name_ar || "") + "</td><td>" + I.ltr(row.name_en || "") + "</td><td>" + esc(I.labelValue(row.track || "")) + "</td><td>" + esc(I.labelValue(row.published)) + "</td><td><button type='button' data-edit='" + esc(row.id) + "'>" + esc(t("editMember")) + "</button></td></tr>").join("") +
    "</tbody></table></div>";
  const form = document.getElementById("committee-form");
  document.getElementById("committee-search").addEventListener("input", (event) => {
    const needle = event.target.value.trim().toLowerCase();
    view.querySelectorAll("#committee-table tbody tr").forEach((row) => {
      row.hidden = needle && !row.textContent.toLowerCase().includes(needle);
    });
  });
  view.querySelectorAll("[data-edit]").forEach((button) => {
    button.onclick = () => {
      const row = members.find((item) => String(item.id) === String(button.dataset.edit));
      if (!row) return;
      form.member_id.value = row.id;
      form.committee_type.value = row.committee_type || "scientific";
      form.track.value = row.track || "";
      form.name_en.value = row.name_en || "";
      form.name_ar.value = row.name_ar || "";
      form.orcid.value = row.orcid || "";
      form.affiliation_en.value = row.affiliation_en || "";
      form.affiliation_ar.value = row.affiliation_ar || "";
      form.country_en.value = row.country_en || "";
      form.country_ar.value = row.country_ar || "";
      form.expertise_en.value = row.expertise_en || "";
      form.expertise_ar.value = row.expertise_ar || "";
      form.published.checked = Boolean(row.published);
      form.scrollIntoView({ behavior: "smooth", block: "start" });
    };
  });
  form.onsubmit = async (event) => {
    event.preventDefault();
    const current = members.find((item) => String(item.id) === String(form.member_id.value));
    const payload = Object.assign({}, current || {}, {
      committee_type: form.committee_type.value,
      track: form.track.value,
      name_en: form.name_en.value,
      name_ar: form.name_ar.value,
      orcid: form.orcid.value,
      affiliation_en: form.affiliation_en.value,
      affiliation_ar: form.affiliation_ar.value,
      country_en: form.country_en.value,
      country_ar: form.country_ar.value,
      expertise_en: form.expertise_en.value,
      expertise_ar: form.expertise_ar.value,
      published: form.published.checked,
      sort_order: current ? current.sort_order : 100,
    });
    delete payload.id;
    if (current) {
      await api("/api/admin/committees/" + current.id, { method: "PUT", body: JSON.stringify(payload) });
    } else {
      await api("/api/admin/committees", { method: "POST", body: JSON.stringify(payload) });
    }
    render();
  };
}

async function renderSubmissions(view) {
  const data = await api("/api/submissions");
  view.innerHTML = table(["code", "title", "track", "status", "edas_paper_id"], data.submissions);
  bindSearch(view);
}

async function renderReviews(view) {
  const data = await api("/api/admin/reviews");
  view.innerHTML = table(["id", "submission_id", "reviewer_email", "status", "recommendation"], data.reviews);
  bindSearch(view);
}

async function renderPublishers(view) {
  const data = await api("/api/admin/publishers");
  view.innerHTML = "<form id='pub-form' class='card'><div class='row'><input name='name' placeholder='" + esc(t("publisherName")) + "' required><input name='contact_email' placeholder='" + esc(t("email")) + "' dir='ltr'><input name='website' placeholder='" + esc(t("website")) + "' dir='ltr'><select name='status'><option value='prospect'>" + esc(t("prospect")) + "</option><option value='unconfirmed'>" + esc(t("unconfirmed")) + "</option><option value='confirmed'>" + esc(t("confirmed")) + "</option></select></div><textarea name='notes' placeholder='" + esc(t("notes")) + "'></textarea><label><input type='checkbox' name='written_confirmation'> " + esc(t("writtenConfirmation")) + "</label><button>" + esc(t("savePublisher")) + "</button></form>" +
    table(["name", "status", "written_confirmation", "notes"], data.publishers);
  bindSearch(view);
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

function integrationNote(name, payload) {
  if (name === "edas") return payload.configured ? t("edasNoteConfigured") : t("edasNoteMissing");
  if (name === "orcid") return t("orcidNote");
  if (name === "gmail" && (payload.status === "unconfigured" || payload.status === "credentials_missing")) return t("gmailCredentialsMissing");
  if (name === "gmail" && payload.status === "authorization_required") return t("gmailAuthorizationRequired");
  if (name === "gmail" && payload.email) return payload.email;
  return payload.detail || payload.note || "";
}

function gmailWizardHtml(wizard) {
  if (!wizard) return "";
  const lang = I.lang() === "en" ? "en" : "ar";
  const steps = (lang === "en" ? wizard.steps_en : wizard.steps_ar) || [];
  const links = wizard.links || [];
  return "<article class='card gmail-wizard' id='gmail-wizard'><h3>" + esc(t("gmailWizardTitle")) + "</h3>" +
    "<p>" + esc(t("gmailWizardIntro")) + "</p>" +
    "<p><strong>" + esc(t("gmailRedirectUri")) + ":</strong> " + I.ltr(wizard.redirect_uri || "") + "</p>" +
    "<ol>" + steps.map((step) => "<li>" + esc(step) + "</li>").join("") + "</ol>" +
    "<ul class='gmail-links'>" + links.map((link) => "<li><a href='" + esc(link.url) + "' target='_blank' rel='noopener'>" + esc(lang === "en" ? link.label_en : link.label_ar) + "</a></li>").join("") + "</ul>" +
    "<form id='gmail-client-form' class='gmail-client-form' autocomplete='off'>" +
    "<label>" + esc(t("gmailClientId")) + " <input name='gmail_oauth_client_id' required dir='ltr' autocomplete='off' autocapitalize='off' spellcheck='false'></label>" +
    "<label>" + esc(t("gmailClientSecret")) + " <input name='gmail_oauth_client_secret' type='password' required dir='ltr' autocomplete='new-password'></label>" +
    "<button>" + esc(t("gmailSaveClient")) + "</button></form>" +
    "<form id='gmail-json-form' class='gmail-client-form' autocomplete='off'>" +
    "<label>" + esc(t("gmailImportJson")) + " <input name='file' type='file' accept='.json,application/json' required></label>" +
    "<button>" + esc(t("gmailImportJsonButton")) + "</button></form>" +
    "</article>";
}

async function startGmailAuth(path, out) {
  const result = await api(path, { method: "POST", body: "{}" });
  if (result.authorization_url) {
    location.href = result.authorization_url;
    return;
  }
  out.textContent = JSON.stringify(result, null, 2);
  if (result.wizard) render();
}

async function renderIntegrations(view) {
  const data = await api("/api/admin/integrations");
  const gmail = data.gmail || {};
  const names = ["gmail", "edas", "scopus", "orcid", "crossref", "ollama", "mcp"];
  const params = new URLSearchParams(location.search);
  const last = gmail.last_oauth || {};
  const callbackNote = params.get("gmail") === "connected"
    ? t("gmailConnectedNotice")
    : (params.get("gmail") === "error"
      ? t("gmailConnectFailed") + ": " + (last.error_ar || params.get("detail") || "")
      : (last.error_ar && gmail.status !== "connected" ? last.error_ar : ""));
  const solutionNote = gmail.status !== "connected" && last.solution_ar ? last.solution_ar : "";
  view.innerHTML = "<div class='cards'>" + names.map((name) => {
    const payload = data[name] || {};
    return "<article class='card'><h3>" + esc(t(name) === name && name === "mcp" ? t("mcp") : t(name)) + "</h3>" +
      "<p>" + statusText(payload.status || (payload.configured ? "configured" : "unconfigured")) + "</p>" +
      "<p class='muted'>" + esc(integrationNote(name, payload)) + "</p></article>";
  }).join("") + "</div>" +
    "<article class='card' id='gmail-panel'><h3>" + esc(t("gmail")) + "</h3>" +
    kv([
      [t("status"), statusText(gmail.status || "unconfigured")],
      [t("gmailConnectedEmail"), gmail.email ? I.ltr(gmail.email) : esc(t("gmailNoAccount"))],
      [t("gmailAuthMode"), esc(gmail.auth || "oauth")],
      [t("gmailScopes"), I.ltr((gmail.scopes || []).join(" ") || "gmail.readonly gmail.send")],
      [t("gmailInboxAccess"), esc(gmail.inbox_status || t("neverChecked"))],
      [t("gmailSendPermission"), esc(gmail.send_status || t("neverChecked"))],
      [t("gmailSentAccess"), esc(gmail.sent_status || t("neverChecked"))],
      [t("gmailTokenRefresh"), esc(gmail.refresh_status || t("neverChecked"))],
    ]) +
    ((gmail.inbox_preview || []).length
      ? "<h4>" + esc(t("gmailInboxPreview")) + "</h4><ul>" + gmail.inbox_preview.map((item) => "<li>" + esc(item.subject || "") + " — " + I.ltr(item.from || "") + "</li>").join("") + "</ul>"
      : "") +
    (callbackNote ? "<p class='error'>" + esc(callbackNote) + "</p>" : "") +
    (solutionNote ? "<p class='muted'>" + esc(solutionNote) + "</p>" : "") +
    "<div class='row'>" +
    "<button id='gmail-connect'>" + esc(t("gmailConnect")) + "</button>" +
    "<button id='gmail-test'>" + esc(t("gmailTest")) + "</button>" +
    "<button id='gmail-reauth'>" + esc(t("gmailReauth")) + "</button>" +
    "<button id='gmail-disconnect'>" + esc(t("gmailDisconnect")) + "</button>" +
    "</div></article>" +
    gmailWizardHtml(gmail.wizard) +
    "<div class='row'><button id='probe-orcid'>" + esc(t("lookupOrcid")) + "</button><button id='probe-ollama'>" + esc(t("askOllama")) + "</button></div>" +
    "<form id='edas-form' class='card'><label>" + esc(t("importEdas")) + " <input type='file' name='file' accept='.csv'></label><button>" + esc(t("import")) + "</button></form><pre id='int-out'></pre>";
  const out = document.getElementById("int-out");
  document.getElementById("gmail-connect").onclick = async () => startGmailAuth("/api/admin/integrations/gmail/connect", out);
  document.getElementById("gmail-reauth").onclick = async () => startGmailAuth("/api/admin/integrations/gmail/reauth", out);
  document.getElementById("gmail-test").onclick = async () => {
    const result = await api("/api/admin/integrations/gmail/probe", { method: "POST", body: "{}" });
    await render();
    const box = document.getElementById("int-out");
    if (box) {
      box.textContent = [
        t("gmailConnectedEmail") + ": " + (result.email || t("gmailNoAccount")),
        t("status") + ": " + (result.status || ""),
        t("gmailInboxAccess") + ": " + (result.inbox_status || t("neverChecked")),
        t("gmailSendPermission") + ": " + (result.send_status || t("neverChecked")),
        t("gmailSentAccess") + ": " + (result.sent_status || t("neverChecked")),
        t("gmailTokenRefresh") + ": " + (result.refresh_status || t("neverChecked")),
        result.detail || "",
      ].join("\n");
    }
  };
  document.getElementById("gmail-disconnect").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/integrations/gmail/disconnect", { method: "POST", body: "{}" }), null, 2);
    render();
  };
  const clientForm = document.getElementById("gmail-client-form");
  if (clientForm) {
    clientForm.onsubmit = async (event) => {
      event.preventDefault();
      const form = Object.fromEntries(new FormData(event.target).entries());
      out.textContent = JSON.stringify(await api("/api/admin/integrations/gmail/client", { method: "POST", body: JSON.stringify({ client_id: form.gmail_oauth_client_id, client_secret: form.gmail_oauth_client_secret }) }), null, 2);
      render();
    };
  }
  const jsonForm = document.getElementById("gmail-json-form");
  if (jsonForm) {
    jsonForm.onsubmit = async (event) => {
      event.preventDefault();
      const body = new FormData(event.target);
      out.textContent = JSON.stringify(await api("/api/admin/integrations/gmail/client-json", { method: "POST", body }), null, 2);
      render();
    };
  }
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
  view.innerHTML = "<form id='user-form' class='card'><div class='row'><input name='email' type='email' placeholder='" + esc(t("email")) + "' required dir='ltr'><input name='full_name' placeholder='" + esc(t("fullName")) + "'><input name='password' type='password' placeholder='" + esc(t("password")) + "' required dir='ltr'><select name='role'>" +
    ["author", "reviewer", "organizer", "scientific_chair", "publisher", "admin"].map((role) => "<option value='" + role + "'>" + esc(t(role)) + "</option>").join("") +
    "</select></div><button>" + esc(t("createUser")) + "</button></form>" +
    table(["email", "full_name", "role", "is_active"], data.users);
  bindSearch(view);
  document.getElementById("user-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.target).entries());
    await api("/api/admin/users", { method: "POST", body: JSON.stringify(form) });
    render();
  };
}

async function renderBackups(view) {
  const data = await api("/api/admin/backups");
  view.innerHTML = "<div class='row'><button id='make-backup'>" + esc(t("createBackup")) + "</button></div>" + table(["filename", "size_bytes", "created_at"], data.backups);
  bindSearch(view);
  document.getElementById("make-backup").onclick = async () => {
    await api("/api/admin/backups", { method: "POST", body: "{}" });
    render();
  };
}

async function renderApprovals(view) {
  const data = await api("/api/admin/approvals");
  const cards = (data.approvals || []).map((row) => {
    const payload = row.payload || {};
    const result = row.result || {};
    const pendingEmail = row.kind === "email_send" && row.status === "pending";
    return "<article class='card approval-card' data-approval='" + esc(row.id) + "'>" +
      kv([
        [t("approvalId"), esc(row.id)],
        [t("kind"), esc(I.labelValue(row.kind))],
        [t("status"), esc(I.labelValue(row.status))],
        [t("recipient"), I.ltr(payload.to_address || result.to_address || "")],
        [t("subject"), esc(payload.subject || result.subject || "")],
        [t("body"), "<pre class='approval-body'>" + esc(payload.body || "") + "</pre>"],
        [t("gmailMessageId"), I.ltr(result.gmail_message_id || "")],
        [t("detail"), esc(result.error || result.status || "")],
      ]) +
      (pendingEmail
        ? "<div class='row'><button data-approve-send='" + esc(row.id) + "'>" + esc(t("approveAndSend")) + "</button><button data-reject='" + esc(row.id) + "'>" + esc(t("reject")) + "</button></div>"
        : (row.status === "pending"
          ? "<div class='row'><button data-approve='" + esc(row.id) + "'>" + esc(t("approve")) + "</button><button data-reject='" + esc(row.id) + "'>" + esc(t("reject")) + "</button></div>"
          : "")) +
      "</article>";
  }).join("");
  view.innerHTML = cards || "<p class='muted'>" + esc(t("empty")) + "</p>";
  view.querySelectorAll("[data-approve-send], [data-approve]").forEach((button) => {
    button.onclick = async () => {
      const id = button.dataset.approveSend || button.dataset.approve;
      await api("/api/admin/approvals/" + id + "/approve", { method: "POST", body: JSON.stringify({ note: "Approved in dashboard" }) });
      render();
    };
  });
  view.querySelectorAll("[data-reject]").forEach((button) => {
    button.onclick = async () => {
      await api("/api/admin/approvals/" + button.dataset.reject + "/reject", { method: "POST", body: JSON.stringify({ note: "Rejected in dashboard" }) });
      render();
    };
  });
}

async function renderMcp(view) {
  const health = await api("/api/mcp/health");
  const data = await api("/api/admin/mcp/clients");
  view.innerHTML = "<div class='card'><h3>" + esc(t("mcp")) + "</h3>" + kv([
    [t("status"), statusText(health.ok ? "ready" : "failed")],
    [t("detail"), I.ltr(health.endpoint || "/mcp")],
    [t("gmail"), statusText(health.gmail_configured ? "configured" : "unconfigured")],
    [t("pendingApprovals"), esc(health.pending_approvals ?? "")],
    [t("committeeCount"), esc(health.committee_members ?? "")],
  ]) + "</div><p>" + esc(t("mcpHelp")) + "</p><div class='row'><button id='make-mcp'>" + esc(t("createMcp")) + "</button><button id='revoke-mcp'>" + esc(t("revokeMcp")) + "</button></div><pre id='mcp-secret'></pre>" +
    table(["name", "client_id", "scopes", "is_active"], data.clients);
  bindSearch(view);
  document.getElementById("make-mcp").onclick = async () => {
    const created = await api("/api/admin/mcp/clients", { method: "POST", body: JSON.stringify({ name: "ChatGPT" }) });
    document.getElementById("mcp-secret").textContent = t("accessTokenOnce") + ": " + created.access_token;
  };
  document.getElementById("revoke-mcp").onclick = async () => {
    await api("/api/admin/mcp/clients/revoke-all", { method: "POST", body: "{}" });
    render();
  };
}

async function renderOperations(view) {
  const data = await api("/api/admin/ops/status");
  view.innerHTML = "<div class='row'>" +
    "<button id='op-mail'>" + esc(t("syncMail")) + "</button>" +
    "<button id='op-approvals'>" + esc(t("reviewNewApprovals")) + "</button>" +
    "<button id='op-committees'>" + esc(t("updateCommittees")) + "</button>" +
    "<button id='op-excel'>" + esc(t("updateExcel")) + "</button>" +
    "<button id='op-templates'>" + esc(t("officialTemplates")) + "</button>" +
    "<button id='op-thanks'>" + esc(t("prepareThanks")) + "</button>" +
    "<button id='op-site'>" + esc(t("previewWebsite")) + "</button>" +
    "<button id='op-errors'>" + esc(t("reviewErrors")) + "</button>" +
    "<button id='op-log'>" + esc(t("operationsLog")) + "</button>" +
    "<button id='op-check'>" + esc(t("fullSystemCheck")) + "</button>" +
    "</div>" +
    kv([
      [t("lastSync"), esc(data.last_sync || "—")],
      [t("pendingApprovals"), esc(data.pending_approvals ?? "")],
      [t("pendingThanks"), esc((data.pending_thank_you || []).length)],
      [t("missingAcademic"), esc((data.missing_academic_information || []).length)],
      [t("gmail"), statusText(data.gmail_configured ? "configured" : "unconfigured")],
    ]) +
    "<h3>" + esc(t("identityConflicts")) + "</h3>" +
    ((data.identity_conflicts || []).map((item) => "<div class='card'><b>" + esc(item.topic_ar) + "</b><p>" + esc(item.detail_ar) + "</p><pre>" + esc((item.values || []).join("\n")) + "</pre></div>").join("") || "<p class='muted'>" + esc(t("empty")) + "</p>") +
    "<h3>" + esc(t("pendingThanks")) + "</h3>" + table(["id", "name_en", "email", "thank_you_status"], data.pending_thank_you || []) +
    "<pre id='ops-output'></pre>";
  const out = document.getElementById("ops-output");
  document.getElementById("op-mail").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/ops/mail/preview", { method: "POST", body: "{}" }), null, 2);
  };
  document.getElementById("op-approvals").onclick = () => { state.view = "approvals"; applyChrome(); render(); };
  document.getElementById("op-committees").onclick = () => { state.view = "committees"; applyChrome(); render(); };
  document.getElementById("op-excel").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/ops/excel/retry", { method: "POST", body: "{}" }), null, 2);
  };
  document.getElementById("op-templates").onclick = () => { state.view = "templates"; applyChrome(); render(); };
  document.getElementById("op-thanks").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/ops/thank-you/prepare", { method: "POST", body: "{}" }), null, 2);
  };
  document.getElementById("op-site").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/ops/website/preview"), null, 2);
  };
  document.getElementById("op-errors").onclick = async () => {
    const status = await api("/api/admin/ops/status");
    out.textContent = JSON.stringify({ excel_errors: status.excel_errors, queued_sync: status.queued_sync }, null, 2);
  };
  document.getElementById("op-log").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/ops/audit"), null, 2);
  };
  document.getElementById("op-check").onclick = async () => {
    out.textContent = JSON.stringify(await api("/api/admin/ops/scan", { method: "POST", body: "{}" }), null, 2);
  };
}

async function renderTemplates(view) {
  const data = await api("/api/admin/ops/templates");
  const cards = (data.categories || []).map((category) => {
    const items = (category.templates || []).map((item) =>
      "<article class='card'><h3>" + esc(item.name) + "</h3>" + kv([
        [t("language"), esc(item.language)],
        ["المصدر", I.ltr(item.source_file)],
        ["آخر تعديل", esc(item.mtime || "—")],
        ["حالة الاعتماد", esc(item.approval_status)],
        ["المتغيرات", esc((item.variables || []).join(", "))],
        ["الإصدار", esc(item.version || "—")],
      ]) + "<pre class='approval-body'>" + esc(item.preview || "") + "</pre></article>"
    ).join("");
    return "<section><h3>" + esc(category.code + " · " + category.name_ar) + " — " + esc(category.status) + "</h3>" +
      (items || "<p class='muted'>missing</p>") + "</section>";
  }).join("");
  view.innerHTML = "<p>" + esc(data.note_ar || "") + "</p>" + cards;
}

let notifyTimer = 0;
let lastUnread = 0;

function bindNotifications() {
  const bell = document.getElementById("notify-bell");
  if (!bell || bell.dataset.bound) return;
  bell.dataset.bound = "1";
  bell.onclick = async () => {
    const panel = document.getElementById("notify-panel");
    panel.hidden = !panel.hidden;
    if (!panel.hidden) await renderNotifications();
  };
  refreshNotifications();
  if (!notifyTimer) notifyTimer = setInterval(refreshNotifications, 20000);
}

async function refreshNotifications() {
  try {
    const data = await api("/api/admin/inbox/notifications");
    const count = document.getElementById("notify-count");
    if (count) count.textContent = String(data.unread || 0);
    if ((data.unread || 0) > lastUnread && lastUnread !== 0) {
      showBrowserNotice(data.notifications && data.notifications[0]);
    }
    lastUnread = data.unread || 0;
    const panel = document.getElementById("notify-panel");
    if (panel && !panel.hidden) await renderNotifications(data);
  } catch (_err) {
    /* Keep the dashboard usable if notifications are temporarily unavailable. */
  }
}

function showBrowserNotice(item) {
  if (!item || !window.Notification) return;
  const show = () => {
    const notice = new Notification(item.title_ar || "ICFCMA 2027", {
      body: item.lock_screen_ar || "وصلت رسالة مؤتمر جديدة وتحتاج إلى مراجعة المسؤول.",
      tag: "icfcma-" + item.id,
    });
    notice.onclick = () => {
      window.focus();
      if (item.inbound_id) {
        state.view = "inbox";
        state.inboxFocus = item.inbound_id;
        applyChrome();
        render();
      }
    };
  };
  if (Notification.permission === "granted") show();
  else if (Notification.permission !== "denied") Notification.requestPermission().then((value) => { if (value === "granted") show(); });
}

async function renderNotifications(existing) {
  const data = existing || await api("/api/admin/inbox/notifications");
  const panel = document.getElementById("notify-panel");
  panel.innerHTML = "<h3>" + esc(t("notifications")) + "</h3>" +
    ((data.notifications || []).map((item) =>
      "<div class='notify-item'><div><b>" + esc(item.title_ar) + "</b><p>" + esc(item.body_ar) + "</p></div>" +
      "<div class='row'><button type='button' data-open-note='" + esc(item.id) + "' data-inbound='" + esc(item.inbound_id || "") + "'>" + esc(t("viewOriginal")) + "</button>" +
      "<button type='button' data-review-note='" + esc(item.id) + "'>" + esc(t("markReviewed")) + "</button></div></div>"
    ).join("") || "<p class='muted'>" + esc(t("empty")) + "</p>");
  panel.querySelectorAll("[data-review-note]").forEach((button) => {
    button.onclick = async () => {
      await api("/api/admin/inbox/notifications/" + button.dataset.reviewNote + "/review", { method: "POST", body: "{}" });
      await refreshNotifications();
    };
  });
  panel.querySelectorAll("[data-open-note]").forEach((button) => {
    button.onclick = async () => {
      await api("/api/admin/inbox/notifications/" + button.dataset.openNote + "/review", { method: "POST", body: "{}" });
      state.view = "inbox";
      state.inboxFocus = button.dataset.inbound;
      applyChrome();
      await refreshNotifications();
      render();
    };
  });
}

function healthValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  return I.labelValue(value);
}

async function renderInbox(view) {
  const health = await api("/api/admin/inbox/health");
  const data = await api("/api/admin/inbox/messages");
  const notifySettings = await api("/api/admin/inbox/notifications/settings");
  const focus = String(state.inboxFocus || new URLSearchParams(location.search).get("id") || "");
  view.innerHTML =
    "<div class='card'><h3>" + esc(t("monitorHealth")) + "</h3>" +
    (health.error_ar ? "<p class='health-error'>" + esc(health.error_ar) + "</p>" : "") +
    kv([
      [t("gmailConnection"), esc(healthValue(health.gmail_status) + (health.gmail_email ? " · " + health.gmail_email : ""))],
      [t("monitoringStatus"), esc(healthValue(health.monitoring_status))],
      [t("lastSuccessfulSync"), esc(healthValue(health.last_success_at))],
      [t("nextScheduledCheck"), esc(healthValue(health.next_check_at))],
      [t("newMessagesToday"), esc(healthValue(health.new_messages_today))],
      [t("pendingAdminDecisions"), esc(healthValue(health.pending_decisions))],
      [t("failedSyncAttempts"), esc(healthValue(health.failed_attempts))],
      [t("excelConnection"), esc(healthValue(health.excel_status))],
      [t("excelFile"), I.ltr(health.excel_file || health.excel_path || "—")],
      [t("excelUpdatedAt"), esc(healthValue(health.excel_updated_at))],
      [t("excelAcceptedCount"), esc(healthValue(health.accepted_count))],
      [t("excelDeclinedCount"), esc(healthValue(health.declined_count))],
      [t("excelReviewOnlyCount"), esc(healthValue(health.review_only_count))],
      [t("excelOtherCount"), esc(healthValue(health.other_count))],
    ]) +
    "<div class='row'><button id='inbox-sync'>" + esc(t("syncInboxNow")) + "</button><button id='inbox-excel-refresh'>" + esc(t("refreshCommitteeExcel")) + "</button><button id='inbox-excel-download'>" + esc(t("downloadCommitteeExcel")) + "</button><button id='inbox-toast'>" + esc(t("testWindowsNotify")) + "</button>" +
    "<label><input id='inbox-sound' type='checkbox'" + (notifySettings.play_sound ? " checked" : "") + "> " + esc(t("notificationSound")) + "</label></div></div>" +
    ((data.messages || []).filter((item) => item.processing_status !== "ignored").map((item) =>
      "<article class='card inbox-card' id='inbox-" + esc(item.id) + "'>" +
      kv([
        [t("senderName"), esc(item.from_name || item.from_email || "—")],
        [t("university"), esc(item.university || "—")],
        [t("messageSubject"), esc(item.subject || "—")],
        [t("receivedAt"), esc(item.received_at || "—")],
        [t("messageClass"), esc(item.classification_ar || item.classification || "—")],
        [t("replySummary"), esc(item.summary_ar || "—")],
        [t("proposedAction"), esc(item.proposed_action_ar || "—")],
        [t("processingStatus"), esc(I.labelValue(item.processing_status))],
        [t("excelUpdateStatus"), esc(I.labelValue(item.excel_status || "") || "—")],
        [t("thankYouStatus"), esc(I.labelValue(item.thank_you_status || "") || "—")],
      ]) +
      "<div class='row'>" +
      "<button type='button' data-original='" + esc(item.id) + "'>" + esc(t("viewOriginal")) + "</button>" +
      "<button type='button' data-approve='" + esc(item.id) + "'>" + esc(t("approveData")) + "</button>" +
      "<button type='button' data-preview='" + esc(item.id) + "'>" + esc(t("previewReply")) + "</button>" +
      "<button type='button' data-send='" + esc(item.id) + "'>" + esc(t("approveAndSend")) + "</button>" +
      "<button type='button' data-defer='" + esc(item.id) + "'>" + esc(t("deferMessage")) + "</button>" +
      "<button type='button' data-ignore='" + esc(item.id) + "'>" + esc(t("ignoreMessage")) + "</button>" +
      "</div><pre class='approval-body' id='inbox-detail-" + esc(item.id) + "' hidden></pre></article>"
    ).join("") || "<p class='muted'>" + esc(t("empty")) + "</p>");
  document.getElementById("inbox-sync").onclick = async () => {
    await api("/api/admin/inbox/sync", { method: "POST", body: "{}" });
    render();
  };
  document.getElementById("inbox-excel-refresh").onclick = async () => {
    try {
      const result = await api("/api/admin/inbox/excel/refresh", { method: "POST", body: "{}" });
      alert(result.note_ar || t("refreshCommitteeExcel"));
      render();
    } catch (err) { alert(err.message); }
  };
  document.getElementById("inbox-excel-download").onclick = async () => {
    const response = await fetch("/api/admin/inbox/excel/download", { credentials: "same-origin" });
    if (!response.ok) {
      alert(t("excelFile"));
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "سجل الموافقين - اللجنة العلمية ICFCMA 2027.xlsx";
    link.click();
    URL.revokeObjectURL(url);
  };
  document.getElementById("inbox-toast").onclick = async () => {
    await api("/api/admin/inbox/notifications/test", { method: "POST", body: "{}" });
    refreshNotifications();
  };
  document.getElementById("inbox-sound").onchange = async (event) => {
    await api("/api/admin/inbox/notifications/settings", {
      method: "POST",
      body: JSON.stringify({ windows_enabled: true, play_sound: Boolean(event.target.checked) }),
    });
  };
  view.querySelectorAll("[data-original]").forEach((button) => {
    button.onclick = async () => {
      const detail = await api("/api/admin/inbox/messages/" + button.dataset.original);
      const box = document.getElementById("inbox-detail-" + button.dataset.original);
      box.hidden = false;
      box.textContent = (detail.from_email || "") + "\n" + (detail.subject || "") + "\n\n" + (detail.body_text || "");
    };
  });
  view.querySelectorAll("[data-approve]").forEach((button) => {
    button.onclick = async () => {
      try {
        const result = await api("/api/admin/inbox/messages/" + button.dataset.approve + "/approve-data", { method: "POST", body: "{}" });
        alert(t("awaiting_approval") + " #" + result.approval_id);
        render();
      } catch (err) { alert(err.message); }
    };
  });
  view.querySelectorAll("[data-preview]").forEach((button) => {
    button.onclick = async () => {
      const detail = await api("/api/admin/inbox/messages/" + button.dataset.preview + "/reply-preview");
      const box = document.getElementById("inbox-detail-" + button.dataset.preview);
      box.hidden = false;
      box.textContent = detail.reply_preview || detail.note_ar || "";
    };
  });
  view.querySelectorAll("[data-send]").forEach((button) => {
    button.onclick = async () => {
      try {
        const result = await api("/api/admin/inbox/messages/" + button.dataset.send + "/request-send", { method: "POST", body: "{}" });
        alert(t("awaiting_approval") + " #" + result.approval_id);
      } catch (err) { alert(err.message); }
    };
  });
  view.querySelectorAll("[data-defer]").forEach((button) => {
    button.onclick = async () => {
      await api("/api/admin/inbox/messages/" + button.dataset.defer + "/status", { method: "POST", body: JSON.stringify({ status: "deferred" }) });
      render();
    };
  });
  view.querySelectorAll("[data-ignore]").forEach((button) => {
    button.onclick = async () => {
      await api("/api/admin/inbox/messages/" + button.dataset.ignore + "/status", { method: "POST", body: JSON.stringify({ status: "ignored" }) });
      render();
    };
  });
  if (focus) {
    const card = document.getElementById("inbox-" + focus);
    if (card) card.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

async function renderTestMode(view) {
  const data = await api("/api/admin/test-mode");
  const preview = data.preview || {};
  view.innerHTML =
    "<div class='card'><h3>" + esc(t("testMode")) + "</h3>" +
    kv([
      [t("status"), esc(data.enabled ? t("enabled") : t("disabled"))],
      [t("recipient"), I.ltr(data.recipient || "")],
      [t("testRecipientName"), esc(data.recipient_name || "")],
      [t("checkSeconds"), esc(String(data.check_seconds || ""))],
      [t("workbook"), I.ltr(data.workbook || "—")],
      [t("templateStatus"), esc(I.labelValue(preview.template_status || "") || preview.template_status || "")],
      [t("templatePath"), I.ltr(preview.template_path || "—")],
      [t("testMessageStatus"), esc(preview.test_only_ready ? t("testOnlyReady") : t("testOnlyMissing"))],
      [t("test001Status"), esc((data.test001_existing && data.test001_existing.found) ? t("test001Sent") : t("test001Ready"))],
      [t("gmailMessageId"), I.ltr((data.state && data.state.gmail_message_id) || (data.test001_existing && data.test001_existing.gmail_message_id) || "—")],
    ]) +
    "<p>" + esc(preview.note_ar || "") + "</p>" +
    "<p>" + esc(preview.test_note_ar || "") + "</p>" +
    "<p>" + esc((data.test001 && data.test001.note_ar) || "") + "</p>" +
    "<div class='row'><button id='test-mode-on'>" + esc(t("enableTestMode")) + "</button>" +
    "<button id='test-mode-off' class='ghost-dark'>" + esc(t("disableTestMode")) + "</button>" +
    "<button id='test-mode-preview'>" + esc(t("prepareTestThankYou")) + "</button>" +
    "<button id='test-mode-place'>" + esc(t("placeTestMessage")) + "</button>" +
    "<button id='test-mode-send001'>" + esc(t("sendTest001")) + "</button></div>" +
    "<pre class='approval-body test-preview-body' id='test-mode-preview-box'>" + esc(test001PreviewText(data)) + "</pre></div>";
  document.getElementById("test-mode-on").onclick = async () => {
    await api("/api/admin/test-mode", { method: "POST", body: JSON.stringify({ enabled: true }) });
    await refreshTestModeBanner();
    render();
  };
  document.getElementById("test-mode-off").onclick = async () => {
    await api("/api/admin/test-mode", { method: "POST", body: JSON.stringify({ enabled: false }) });
    await refreshTestModeBanner();
    render();
  };
  document.getElementById("test-mode-preview").onclick = async () => {
    const result = await api("/api/admin/test-mode/prepare-thank-you", { method: "POST", body: "{}" });
    document.getElementById("test-mode-preview-box").textContent = testPreviewText(result);
  };
  document.getElementById("test-mode-place").onclick = async () => {
    const result = await api("/api/admin/test-mode/prepare-test-message", { method: "POST", body: "{}" });
    document.getElementById("test-mode-preview-box").textContent = testPreviewText(result);
  };
  document.getElementById("test-mode-send001").onclick = async () => {
    const result = await api("/api/admin/test-mode/send-test-001", { method: "POST", body: "{}" });
    document.getElementById("test-mode-preview-box").textContent = test001PreviewText({ test001: result, state: result, test001_existing: result });
    await refreshTestModeBanner();
  };
}

function test001PreviewText(data) {
  const test001 = data.test001 || {};
  const state = data.state || {};
  return [
    test001.note_ar || "",
    test001.recipient ? ("To: " + test001.recipient) : "",
    test001.subject ? ("Subject: " + test001.subject) : "",
    test001.body || "",
    "email_sent: " + String(Boolean(test001.email_sent || data.email_sent)),
    (test001.gmail_message_id || state.gmail_message_id) ? ("gmail_message_id: " + (test001.gmail_message_id || state.gmail_message_id)) : "",
    (test001.thread_id || state.thread_id) ? ("thread_id: " + (test001.thread_id || state.thread_id)) : "",
    test001.duplicate_prevented ? "duplicate_prevented: true" : "",
  ].filter(Boolean).join("\n\n");
}

function testPreviewText(preview) {
  const testMessage = preview.test_message || {};
  const subject = preview.subject || testMessage.subject || "";
  const body = preview.body || testMessage.body || "";
  return [
    preview.note_ar || "",
    preview.test_note_ar || "",
    subject ? ("Subject: " + subject) : "",
    body,
    preview.email_sent ? "" : "email_sent: false",
  ].filter(Boolean).join("\n\n");
}

boot();
