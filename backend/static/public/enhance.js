(async function () {
  const lang = document.documentElement.lang === "ar" ? "ar" : "en";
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
})();
