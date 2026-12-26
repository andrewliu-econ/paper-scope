(() => {
  "use strict";

  const data = window.RANKING_DATA;
  if (!data) {
    document.body.innerHTML = "<p style='padding:40px;font-family:sans-serif'>未找到数据文件 data/ranking-data.js。</p>";
    return;
  }

  const $ = (selector) => document.querySelector(selector);
  const journalByKey = new Map(data.journals.map((journal) => [journal.key, journal]));
  const institutionByKey = new Map(data.institutions.map((institution) => [institution.key, institution]));
  const state = {
    selected: new Set(data.journals.filter((journal) => journal.work_count > 0).map((journal) => journal.key)),
    institutionSearch: "",
    journalSearch: "",
    sort: "total",
  };

  const dialogState = {
    institutionKey: null,
    journalKey: null,
    papers: [],
    visibleCount: 20,
  };

  const groups = [
    { key: "econ-a1", label: "经济学 A1", note: "ECON · A1", match: (j) => j.discipline === "economics" && j.tier === "A1" },
    { key: "econ-a2", label: "经济学 A2", note: "ECON · A2", match: (j) => j.discipline === "economics" && j.tier === "A2" },
    { key: "econ-a3", label: "经济学 A3", note: "ECON · A3", match: (j) => j.discipline === "economics" && j.tier === "A3" },
    { key: "fin-a1", label: "金融学 A1", note: "FIN · A1", match: (j) => j.discipline === "finance" && j.tier === "A1" },
    { key: "fin-a2", label: "金融学 A2", note: "FIN · A2", match: (j) => j.discipline === "finance" && j.tier === "A2" },
    { key: "fin-a3", label: "金融学 A3", note: "FIN · A3", match: (j) => j.discipline === "finance" && j.tier === "A3" },
  ];
  const journalKeys = (discipline, tier) => data.journals
    .filter((journal) => journal.discipline === discipline && journal.tier === tier)
    .map((journal) => journal.key);
  const presetDefinitions = [
    { label: "全部期刊", keys: data.journals.map((j) => j.key) },
    { label: "经济学 A1", keys: journalKeys("economics", "A1") },
    { label: "经济学 A2", keys: journalKeys("economics", "A2") },
    { label: "经济学 A3", keys: journalKeys("economics", "A3") },
    { label: "经济学全部", keys: data.journals.filter((j) => j.discipline === "economics").map((j) => j.key) },
    { label: "金融学 A1", keys: journalKeys("finance", "A1") },
    { label: "金融学 A2", keys: journalKeys("finance", "A2") },
    { label: "金融学 A3", keys: journalKeys("finance", "A3") },
    { label: "金融学全部", keys: data.journals.filter((j) => j.discipline === "finance").map((j) => j.key) },
  ];

  const escapeHtml = (value) => String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");

  const formatNumber = (value) => new Intl.NumberFormat("zh-CN").format(value || 0);
  const formatDate = (iso) => {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso;
    return new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
  };

  function renderMeta() {
    const meta = data.meta;
    $("#sourceMeta").innerHTML = [
      `数据来源 ${escapeHtml(meta.source)}`,
      `统计区间 ${meta.from_year}—${meta.to_year}`,
      `中国大陆高校 · ${escapeHtml(meta.institution_filter)}`,
      `待核验署名 ${formatNumber(meta.review_record_count)} 条`,
      ...(meta.accepted_record_count ? [`已接收/待刊 ${formatNumber(meta.accepted_record_count)} 篇`] : []),
      `生成于 ${formatDate(meta.generated_at)}`,
    ].map((text) => `<span>${text}</span>`).join("");

    const stats = [
      { value: formatNumber(meta.total_works), label: "大陆高校相关论文" },
      { value: formatNumber(meta.total_institutions), label: "涉及高校机构" },
      { value: formatNumber(data.journals.filter((j) => j.work_count > 0).length), label: "有数据的期刊" },
      { value: `${meta.from_year}—${String(meta.to_year).slice(-2)}`, label: "统计年份" },
    ];
    $("#heroStats").innerHTML = stats.map((stat) => `
      <div class="stat"><strong>${stat.value}</strong><span>${stat.label}</span></div>
    `).join("");
    $("#footerGenerated").textContent = `生成于 ${formatDate(meta.generated_at)}`;
  }

  function renderPresets() {
    $("#presetRow").innerHTML = presetDefinitions.map((preset, index) => `
      <button class="preset" type="button" data-preset="${index}">${preset.label}</button>
    `).join("");
    $("#presetRow").addEventListener("click", (event) => {
      const button = event.target.closest("[data-preset]");
      if (!button) return;
      const preset = presetDefinitions[Number(button.dataset.preset)];
      state.selected = new Set(preset.keys);
      syncCheckboxes();
      renderAll();
    });
  }

  function renderJournalGroups() {
    const container = $("#journalGroups");
    container.innerHTML = groups.map((group) => {
      const journals = data.journals.filter(group.match);
      if (!journals.length) return "";
      return `
        <section class="journal-group" data-group="${group.key}" data-label="${escapeHtml(group.label)}">
          <div class="journal-group__head">
            <h3>${escapeHtml(group.label)}</h3>
            <span>${escapeHtml(group.note)} · ${journals.length} 本</span>
          </div>
          <div class="journal-options">
            ${journals.map((journal) => `
              <label class="journal-option" data-search="${escapeHtml(`${journal.short_name} ${journal.name}`.toLowerCase())}">
                <input type="checkbox" value="${escapeHtml(journal.key)}" aria-label="${escapeHtml(journal.short_name)}">
                <span class="journal-option__text">
                  <span class="journal-option__name">${escapeHtml(journal.short_name)}</span>
                  <span class="journal-option__count">${formatNumber(journal.work_count)} 篇</span>
                </span>
              </label>
            `).join("")}
          </div>
        </section>
      `;
    }).join("");

    container.addEventListener("change", (event) => {
      const checkbox = event.target.closest('input[type="checkbox"]');
      if (!checkbox) return;
      if (checkbox.checked) state.selected.add(checkbox.value);
      else state.selected.delete(checkbox.value);
      renderAll();
    });
  }

  function syncCheckboxes() {
    document.querySelectorAll("#journalGroups input[type='checkbox']").forEach((checkbox) => {
      checkbox.checked = state.selected.has(checkbox.value);
    });
  }

  function renderSelectionSummary() {
    const selectedJournals = data.journals.filter((journal) => state.selected.has(journal.key));
    const groupsRepresented = groups.map((group) => {
      const count = selectedJournals.filter(group.match).length;
      return count ? `${group.label} ${count}` : "";
    }).filter(Boolean);
    $("#selectionText").textContent = `已选 ${selectedJournals.length} 本期刊`;
    $("#selectionBreakdown").textContent = groupsRepresented.length ? `（${groupsRepresented.join(" · ")}）` : "（尚未选择期刊）";

    document.querySelectorAll(".preset").forEach((button) => {
      const preset = presetDefinitions[Number(button.dataset.preset)];
      const exactMatch = preset.keys.length === state.selected.size
        && preset.keys.every((key) => state.selected.has(key));
      button.classList.toggle("is-active", exactMatch);
    });
  }

  function filterJournalOptions() {
    const query = state.journalSearch.trim().toLowerCase();
    document.querySelectorAll(".journal-option").forEach((option) => {
      option.hidden = Boolean(query) && !option.dataset.search.includes(query);
    });
    document.querySelectorAll(".journal-group").forEach((group) => {
      const visible = [...group.querySelectorAll(".journal-option")].some((option) => !option.hidden);
      group.hidden = !visible;
    });
  }

  function computeResults() {
    const institutions = new Map();
    let selectedWorks = 0;
    let reviewWorks = 0;
    for (const work of data.works) {
      if (!state.selected.has(work.journal)) continue;
      selectedWorks += 1;
      if ((work.review_flags || []).length) reviewWorks += 1;
      const uniqueKeys = new Set(work.institutions);
      for (const key of uniqueKeys) {
        const institution = institutionByKey.get(key);
        if (!institution) continue;
        let entry = institutions.get(key);
        if (!entry) {
          entry = { institution, total: 0, journals: new Map() };
          institutions.set(key, entry);
        }
        entry.total += 1;
        entry.journals.set(work.journal, (entry.journals.get(work.journal) || 0) + 1);
      }
    }

    let rows = [...institutions.values()];
    const query = state.institutionSearch.trim().toLowerCase();
    if (query) {
      rows = rows.filter(({ institution }) =>
        `${institution.name} ${institution.name_en} ${institution.name_zh || ""}`.toLowerCase().includes(query)
      );
    }

    rows.sort((left, right) => {
      if (state.sort === "name") return left.institution.name.localeCompare(right.institution.name, "zh-CN");
      if (state.sort === "journals") {
        const difference = right.journals.size - left.journals.size;
        if (difference) return difference;
      }
      if (right.total !== left.total) return right.total - left.total;
      return left.institution.name.localeCompare(right.institution.name, "zh-CN");
    });

    return { rows, selectedWorks, totalInstitutions: institutions.size, reviewWorks };
  }

  function renderRankings() {
    const { rows, selectedWorks, totalInstitutions, reviewWorks } = computeResults();
    const maxTotal = rows.reduce((maximum, row) => Math.max(maximum, row.total), 1);
    const selectedArticleText = state.selected.size
      ? `已选 ${state.selected.size} 本期刊，共 ${formatNumber(selectedWorks)} 篇文章进入统计；`
      : "尚未选择期刊；";
    const reviewText = reviewWorks
      ? ` 其中 <strong>${formatNumber(reviewWorks)}</strong> 篇署名信息标为待核验。`
      : "";
    $("#resultStatus").innerHTML = `${selectedArticleText} 找到 <strong>${formatNumber(rows.length)}</strong> 所高校。${reviewText}`;
    $("#emptyState").hidden = rows.length !== 0;
    $(".table-wrap").hidden = rows.length === 0;

    $("#rankingBody").innerHTML = rows.map((row, index) => {
      const institution = row.institution;
      const journalTags = [...row.journals.entries()]
        .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
        .slice(0, 4)
        .map(([key, count]) => {
          const journal = journalByKey.get(key);
          return `<span class="journal-tag">${escapeHtml(journal?.short_name || key)} <b>${count}</b></span>`;
        }).join("");
      const more = row.journals.size > 4
        ? `<span class="journal-tag more-tag">+${row.journals.size - 4}</span>`
        : "";
      return `
        <tr tabindex="0" data-institution="${escapeHtml(institution.key)}" aria-label="查看 ${escapeHtml(institution.name)} 的期刊分布">
          <td><span class="rank-number ${index < 3 ? "top" : ""}">${index + 1}</span></td>
          <td>
            <span class="institution-name">${escapeHtml(institution.name)}</span>
            <span class="institution-name-en" title="${escapeHtml(institution.name_en)}">${escapeHtml(institution.name_en)}</span>
          </td>
          <td class="total-cell">
            <strong>${formatNumber(row.total)}</strong>
            <div class="total-bar"><span style="width:${Math.max(4, (row.total / maxTotal) * 100)}%"></span></div>
          </td>
          <td><div class="tag-row">${journalTags}${more}</div></td>
        </tr>
      `;
    }).join("");

    return { rows, totalInstitutions };
  }

  function paperUrl(work) {
    if (work.doi && work.doi.startsWith("https://doi.org/")) return work.doi;
    return `https://openalex.org/${work.id}`;
  }

  function renderInstitutionDialog() {
    const institution = institutionByKey.get(dialogState.institutionKey);
    if (!institution) return;

    const activeJournal = dialogState.journalKey ? journalByKey.get(dialogState.journalKey) : null;
    const activePapers = activeJournal
      ? dialogState.papers.filter((paper) => paper.work.journal === dialogState.journalKey)
      : dialogState.papers;
    const byJournal = new Map();
    const years = new Set();
    for (const paper of dialogState.papers) {
      byJournal.set(paper.work.journal, (byJournal.get(paper.work.journal) || 0) + 1);
    }
    for (const paper of activePapers) {
      years.add(paper.work.year);
    }
    const breakdown = [...byJournal.entries()].sort((a, b) => b[1] - a[1]);
    const max = Math.max(1, ...breakdown.map(([, count]) => count));
    const visiblePapers = activePapers.slice(0, dialogState.visibleCount);
    const remaining = activePapers.length - visiblePapers.length;

    $("#dialogContent").innerHTML = `
      <p class="dialog-kicker">INSTITUTION DETAIL</p>
      <h2>${escapeHtml(institution.name)}</h2>
      <p class="dialog-subtitle">${escapeHtml(institution.name_en)}${institution.ror ? ` · ROR ${escapeHtml(institution.ror)}` : ""}</p>
      <div class="dialog-total">
        <strong>${formatNumber(activePapers.length)}</strong>
        <span>${activeJournal ? `篇 · ${escapeHtml(activeJournal.short_name)}（当前查看）` : "篇（当前已选期刊）"}</span>
      </div>
      <div class="dialog-filter-head">
        <span>期刊分布</span>
        <span>点击期刊，只看该校在该刊的论文</span>
      </div>
      <div class="dialog-journal-filter">
        <button class="dialog-all-filter ${activeJournal ? "" : "is-active"}" type="button" data-dialog-journal="" aria-pressed="${activeJournal ? "false" : "true"}">
          全部期刊 <b>${formatNumber(dialogState.papers.length)}</b>
        </button>
        ${breakdown.map(([journalKey, count]) => {
          const journal = journalByKey.get(journalKey);
          const active = journalKey === dialogState.journalKey;
          return `
            <button class="breakdown-item ${active ? "is-active" : ""}" type="button" data-dialog-journal="${escapeHtml(journalKey)}" aria-pressed="${active ? "true" : "false"}">
              <span class="breakdown-item__name" title="${escapeHtml(journal?.name || journalKey)}">${escapeHtml(journal?.short_name || journalKey)}</span>
              <span class="breakdown-item__track"><span style="width:${(count / max) * 100}%"></span></span>
              <span class="breakdown-item__count">${formatNumber(count)}</span>
            </button>
          `;
        }).join("")}
      </div>
      <p class="dialog-subtitle dialog-years">有发表记录的年份：${[...years].sort().join("、") || "—"}</p>
      <section class="paper-section" aria-labelledby="paperSectionTitle">
        <div class="paper-section__head">
          <h3 id="paperSectionTitle">${activeJournal ? `${escapeHtml(activeJournal.short_name)} 论文记录` : "论文记录"}</h3>
          <span>显示 ${formatNumber(visiblePapers.length)} / ${formatNumber(activePapers.length)} 篇</span>
        </div>
        <div class="paper-list">
          ${visiblePapers.map((paper) => {
            const journal = journalByKey.get(paper.work.journal);
            const authors = paper.authors.length ? paper.authors.join("、") : "OpenAlex 未识别到该校作者姓名";
            const reviewFlags = paper.work.review_flags || [];
            const acceptedBadge = paper.work.status === "accepted"
              ? `<span class="paper-accepted-badge">已接收/待刊</span>`
              : "";
            const reviewBadge = reviewFlags.length
              ? `<span class="paper-review-badge" title="${escapeHtml(reviewFlags.join(" | "))}">待核验</span>`
              : "";
            const evidenceAuthors = (paper.work.authors || [])
              .filter((author) => (author.raw_affiliations || []).length)
              .map((author) => {
                const assigned = (author.institutions || [])
                  .map((key) => institutionByKey.get(key)?.name || key)
                  .join("、") || "未归属大陆高校";
                const rawAffiliation = (author.raw_affiliations || []).join("；");
                return `
                  <div class="evidence-author">
                    <div class="evidence-author__head"><strong>${escapeHtml(author.name)}</strong><span>归属：${escapeHtml(assigned)}</span></div>
                    <p>原始署名：${escapeHtml(rawAffiliation)}</p>
                  </div>
                `;
              }).join("");
            return `
              <article class="paper-item">
                <div class="paper-item__meta">
                  <span class="paper-item__year">${escapeHtml(paper.work.year)}</span>
                  <span class="paper-item__journal">${escapeHtml(journal?.short_name || paper.work.journal)}</span>
                  ${acceptedBadge}${reviewBadge}
                </div>
                <h4><a href="${escapeHtml(paperUrl(paper.work))}" target="_blank" rel="noopener noreferrer">${escapeHtml(paper.work.title)}</a></h4>
                <p class="paper-item__authors"><span>该校作者</span>${escapeHtml(authors)}</p>
                <details class="paper-evidence">
                  <summary>查看 OpenAlex 署名依据</summary>
                  <div class="evidence-list">${evidenceAuthors || "<p>无原始署名字符串可供核对。</p>"}</div>
                </details>
              </article>
            `;
          }).join("")}
        </div>
        ${remaining > 0 ? `<button class="button button--quiet paper-more" type="button" data-load-more>继续显示 ${Math.min(30, remaining)} 篇（剩余 ${formatNumber(remaining)} 篇）</button>` : ""}
      </section>
    `;
  }

  function openInstitutionDialog(key) {
    const institution = institutionByKey.get(key);
    if (!institution) return;
    const papers = [];
    for (const work of data.works) {
      if (!state.selected.has(work.journal) || !work.institutions.includes(key)) continue;
      const authors = [...new Set(
        (work.authors || [])
          .filter((author) => (author.institutions || []).includes(key))
          .map((author) => author.name)
          .filter(Boolean)
      )];
      papers.push({ work, authors });
    }
    papers.sort((left, right) =>
      right.work.year - left.work.year
      || (journalByKey.get(left.work.journal)?.short_name || "").localeCompare(journalByKey.get(right.work.journal)?.short_name || "")
      || left.work.title.localeCompare(right.work.title, "zh-CN")
    );
    dialogState.institutionKey = key;
    dialogState.journalKey = state.selected.size === 1 ? [...state.selected][0] : null;
    dialogState.papers = papers;
    dialogState.visibleCount = 20;
    renderInstitutionDialog();
    const dialog = $("#detailDialog");
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
  }

  function exportCsv() {
    const { rows } = computeResults();
    const selectedJournals = data.journals.filter((journal) => state.selected.has(journal.key));
    const header = ["排名", "高校", "英文名", "总篇数", ...selectedJournals.map((journal) => journal.short_name)];
    const lines = [header];
    rows.forEach((row, index) => {
      lines.push([
        index + 1,
        row.institution.name,
        row.institution.name_en,
        row.total,
        ...selectedJournals.map((journal) => row.journals.get(journal.key) || 0),
      ]);
    });
    const csv = lines.map((line) => line.map((cell) => {
      const value = String(cell ?? "");
      return /[",\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
    }).join(",")).join("\r\n");
    const blob = new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `mainland_china_journal_ranking_${data.meta.from_year}_${data.meta.to_year}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function renderAll() {
    renderSelectionSummary();
    renderRankings();
  }

  renderMeta();
  renderPresets();
  renderJournalGroups();
  syncCheckboxes();
  renderAll();

  $("#journalSearch").addEventListener("input", (event) => {
    state.journalSearch = event.target.value;
    filterJournalOptions();
  });
  $("#institutionSearch").addEventListener("input", (event) => {
    state.institutionSearch = event.target.value;
    renderRankings();
  });
  $("#sortSelect").addEventListener("change", (event) => {
    state.sort = event.target.value;
    renderRankings();
  });
  $("#selectAll").addEventListener("click", () => {
    state.selected = new Set(data.journals.map((journal) => journal.key));
    syncCheckboxes();
    renderAll();
  });
  $("#selectNone").addEventListener("click", () => {
    state.selected.clear();
    syncCheckboxes();
    renderAll();
  });
  $("#exportCsv").addEventListener("click", exportCsv);
  $("#rankingBody").addEventListener("click", (event) => {
    const row = event.target.closest("[data-institution]");
    if (row) openInstitutionDialog(row.dataset.institution);
  });
  $("#rankingBody").addEventListener("keydown", (event) => {
    const row = event.target.closest("[data-institution]");
    if (row && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      openInstitutionDialog(row.dataset.institution);
    }
  });
  $("#dialogContent").addEventListener("click", (event) => {
    const journalButton = event.target.closest("[data-dialog-journal]");
    if (journalButton) {
      dialogState.journalKey = journalButton.dataset.dialogJournal || null;
      dialogState.visibleCount = 20;
      renderInstitutionDialog();
      return;
    }
    const moreButton = event.target.closest("[data-load-more]");
    if (!moreButton) return;
    dialogState.visibleCount += 30;
    renderInstitutionDialog();
  });
  $("#dialogClose").addEventListener("click", () => $("#detailDialog").close());
  $("#detailDialog").addEventListener("click", (event) => {
    if (event.target === $("#detailDialog")) $("#detailDialog").close();
  });
})();

