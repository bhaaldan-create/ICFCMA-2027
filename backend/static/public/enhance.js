(async function () {
  const lang = document.documentElement.lang === "ar" ? "ar" : "en";

  function bodyOf(blocks, key) {
    const row = blocks && blocks[key];
    const value = row && row.body ? String(row.body).trim() : "";
    return value;
  }

  function setText(selector, value) {
    const node = document.querySelector(selector);
    if (node && value) node.textContent = value;
  }

  function setNthText(selector, index, value) {
    const nodes = document.querySelectorAll(selector);
    if (nodes[index] && value) nodes[index].textContent = value;
  }

  function setFooterTitle(value) {
    const small = document.querySelector("footer .small");
    if (!small || !value) return;
    const first = small.firstChild;
    if (first && first.nodeType === Node.TEXT_NODE) {
      first.textContent = value + " · ";
    }
  }

  function setContactLines(name, role, affiliation) {
    const paragraph = document.querySelector("#contact .foot p");
    if (!paragraph) return;
    const strong = paragraph.querySelector("strong");
    if (strong && name) strong.textContent = name;
    const breaks = paragraph.querySelectorAll("br");
    if (breaks[0] && role && breaks[0].nextSibling && breaks[0].nextSibling.nodeType === Node.TEXT_NODE) {
      breaks[0].nextSibling.textContent = role;
    }
    if (breaks[1] && affiliation && breaks[1].nextSibling && breaks[1].nextSibling.nodeType === Node.TEXT_NODE) {
      breaks[1].nextSibling.textContent = affiliation;
    }
  }

  function setEmail(value) {
    if (!value || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) return;
    document.querySelectorAll("#contact a[href^='mailto:']").forEach((link) => {
      link.setAttribute("href", "mailto:" + value);
      const label = link.querySelector("bdi") || link;
      label.textContent = value;
    });
  }

  function setSubmissionDetail(value) {
    const box = document.getElementById("submission-status");
    if (!box || !value) return;
    const strong = box.querySelector("strong");
    if (!strong) return;
    let node = strong.nextSibling;
    while (node && node.nodeType !== Node.TEXT_NODE) node = node.nextSibling;
    if (node) node.textContent = " " + value + " ";
    else strong.after(document.createTextNode(" " + value + " "));
  }

  async function applyContent() {
    try {
      const response = await fetch("/api/public/content?lang=" + lang);
      if (!response.ok) return;
      const data = await response.json();
      const blocks = data.blocks || {};
      const title = bodyOf(blocks, "hero_title");
      if (title) {
        document.title = "ICFCMA 2027: " + title;
        setText(".hero h1", title);
        setFooterTitle(title);
      }
      setText(".hero .words > p", bodyOf(blocks, "hero_lead"));
      setNthText(".hero .facts span", 0, bodyOf(blocks, "conference_dates"));
      setNthText(".hero .facts span", 1, bodyOf(blocks, "conference_venue"));
      setText("#about h2", bodyOf(blocks, "about_heading"));
      setNthText("#about .lead p", 0, bodyOf(blocks, "about_p1"));
      setNthText("#about .lead p", 1, bodyOf(blocks, "about_p2"));
      setText("#submission-status strong", bodyOf(blocks, "submission_status"));
      setSubmissionDetail(bodyOf(blocks, "submission_detail"));
      setText("#venue h3", bodyOf(blocks, "venue_heading"));
      setNthText("#venue p", 0, bodyOf(blocks, "venue_p1"));
      setNthText("#venue p", 1, bodyOf(blocks, "venue_p2"));
      setContactLines(
        bodyOf(blocks, "contact_name"),
        bodyOf(blocks, "contact_role"),
        bodyOf(blocks, "contact_affiliation")
      );
      setEmail(bodyOf(blocks, "contact_email"));
    } catch (_err) {
      /* Keep the static public markup if the CMS API is unavailable. */
    }
  }

  async function refreshCommittees() {
    const section = document.getElementById("committees");
    if (!section) return;
    try {
      const response = await fetch("/api/public/committees?lang=" + lang + "&committee_type=scientific");
      if (!response.ok) return;
      const data = await response.json();
      if (!data.members || !data.members.length) return;
      const tracks = [
        ["management", data.tracks.management[lang]],
        ["economics", data.tracks.economics[lang]],
        ["accounting", data.tracks.accounting[lang]],
        ["interdisciplinary", data.tracks.interdisciplinary[lang]],
        ["technical", data.tracks.technical[lang]],
      ];
      const heading = section.querySelector("h2");
      const updated = section.querySelector(".committee-updated");
      const wrap = section.querySelector(".in") || section;
      wrap.querySelectorAll(".committee-track").forEach((node) => node.remove());
      tracks.forEach(([key, label], index) => {
        const block = document.createElement("div");
        block.className = "committee-track";
        const h3 = document.createElement("h3");
        h3.style.margin = "2rem 0 .65rem";
        h3.style.color = "#075975";
        h3.textContent = index + 1 + " · " + label;
        block.appendChild(h3);
        const members = data.members.filter((m) => m.track === key);
        if (!members.length) {
          const p = document.createElement("p");
          p.textContent =
            lang === "ar"
              ? "تُعلن الأسماء بعد تأكيد المشاركة وإذن النشر."
              : "Names will be announced once participation and permission to publish are confirmed.";
          block.appendChild(p);
        } else {
          members.forEach((m) => {
            const article = document.createElement("article");
            article.className = "scholar";
            const name = document.createElement("div");
            const h4 = document.createElement("h4");
            h4.style.fontSize = "1.22rem";
            h4.style.color = "#092d57";
            h4.style.margin = "0";
            h4.textContent = m.name;
            name.appendChild(h4);
            if (lang === "ar" && m.name_en) {
              const bdi = document.createElement("bdi");
              bdi.lang = "en";
              bdi.textContent = m.name_en;
              name.appendChild(bdi);
            }
            const aff = document.createElement("div");
            aff.innerHTML = "<strong></strong><br>";
            aff.querySelector("strong").textContent = m.affiliation || "";
            aff.appendChild(document.createTextNode(m.country || ""));
            const exp = document.createElement("div");
            exp.textContent = (m.expertise || "") + (m.role_note ? " · " + m.role_note : "");
            article.appendChild(name);
            article.appendChild(aff);
            article.appendChild(exp);
            if (m.orcid) {
              const a = document.createElement("a");
              a.dir = "ltr";
              a.href = "https://orcid.org/" + m.orcid;
              a.setAttribute("aria-label", "ORCID – " + m.name_en);
              a.textContent = "ORCID ↗";
              article.appendChild(a);
            }
            block.appendChild(article);
          });
        }
        wrap.appendChild(block);
      });
      if (heading) heading.dataset.enhanced = "1";
      if (updated) updated.dataset.enhanced = "1";
    } catch (_err) {
      /* Keep the static committee markup if the API is unavailable. */
    }
  }

  await applyContent();
  await refreshCommittees();
})();
