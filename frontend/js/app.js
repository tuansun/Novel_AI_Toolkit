import { api } from "./api.js";
import { closeDialog, countWords, downloadTextFile, makeEl, openDialog, setupDialogs, showToast } from "./components.js";
import { renderLineDiff, renderMarkdownSafe } from "./markdown.js";

const state = {
  presets: { providers: [], vram_presets: [] },
  llmConfig: null,
  projects: [],
  activeProject: null,
  chapters: [],
  activeChapter: null,
  activeSceneId: null,
  readSource: "content", // "content" | "edited_content"
  editTarget: "content",
  characters: [],
  worldRules: [],
  worldState: { timeline: "", current_location: "", character_states: [], active_threads: [], recent_facts: [] },
  facts: [],
  rulesList: [],
  activeRuleSlug: "craft",
  lastContextPreview: null,
  lastExtractionProposal: null,
  writeAbort: null,
  editAbort: null,
  showDiff: false,
  editDirty: false,
  saveTimer: null,
};

const $ = (id) => document.getElementById(id);

// ================= THEME (3-state per Modern Web Guidance) =================
function getStoredTheme() {
  try {
    const v = localStorage.getItem("color-scheme");
    return v === "light" || v === "dark" ? v : "system";
  } catch (_) {
    return "system";
  }
}

function applyTheme(mode) {
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (mode === "light" || mode === "dark") {
    meta.content = mode;
    try { localStorage.setItem("color-scheme", mode); } catch (_) {}
  } else {
    meta.content = "light dark";
    try { localStorage.removeItem("color-scheme"); } catch (_) {}
  }
  for (const btn of document.querySelectorAll(".theme-btn")) {
    btn.classList.toggle("is-active", btn.dataset.theme === mode);
  }
}

window.addEventListener("storage", (e) => {
  if (e.key === "color-scheme") applyTheme(getStoredTheme());
});

// ================= NAVIGATION =================
function switchView(viewName) {
  for (const tab of document.querySelectorAll(".nav-tab")) {
    tab.classList.toggle("is-active", tab.dataset.view === viewName);
  }
  for (const sec of document.querySelectorAll(".view")) {
    sec.classList.toggle("is-active", sec.id === `view-${viewName}`);
  }
  if (viewName === "memory" && state.activeProject) loadMemoryView();
  if (viewName === "bible" && state.activeProject) loadBibleView();
  if (viewName === "rules") loadRulesView();
}

function switchStudioMode(mode) {
  for (const btn of document.querySelectorAll(".mode-btn")) {
    btn.classList.toggle("is-active", btn.dataset.mode === mode);
  }
  for (const pane of document.querySelectorAll(".workspace-pane")) {
    pane.classList.toggle("is-active", pane.id === `pane-${mode}`);
  }
  if (mode === "read") renderReadPane();
  if (mode === "edit") loadEditPane();
  if (mode === "scenes") renderSceneCards();
  if (mode === "proofread") prepareProofreadPane();
}

// ================= LLM SETTINGS =================
async function loadLLMPresetsAndConfig() {
  try {
    const [presets, cfg] = await Promise.all([api.get("/api/llm/presets"), api.get("/api/llm/config")]);
    state.presets = presets;
    state.llmConfig = cfg;
    renderSettingsPresets();
    fillSettingsForm(cfg);
    updateLLMPill(null, `${cfg.provider === "unsloth_studio" ? "Unsloth" : cfg.provider === "lm_studio" ? "LM Studio" : cfg.provider} · ${Math.round(cfg.context_window / 1024)}K`);
  } catch (err) {
    showToast(`Không tải được cấu hình LLM: ${err.message}`, "error");
  }
}

function renderSettingsPresets() {
  const provHost = $("provider-preset-row");
  provHost.replaceChildren();
  for (const p of state.presets.providers || []) {
    const chip = makeEl("button", "preset-chip", p.label);
    chip.type = "button";
    chip.dataset.provider = p.id;
    chip.title = p.note || "";
    chip.addEventListener("click", () => {
      $("cfg-base-url").value = p.base_url;
      $("cfg-api-key").value = p.api_key;
      state.llmConfig = { ...(state.llmConfig || {}), provider: p.id };
      highlightPresetChips();
    });
    provHost.appendChild(chip);
  }

  const vramHost = $("vram-preset-row");
  vramHost.replaceChildren();
  for (const v of state.presets.vram_presets || []) {
    const chip = makeEl("button", "preset-chip", v.label);
    chip.type = "button";
    chip.dataset.vram = v.id;
    chip.title = v.note || "";
    chip.addEventListener("click", () => {
      $("cfg-ctx").value = v.context_window;
      $("cfg-max-out").value = v.max_output_tokens;
      $("cfg-temp").value = v.temperature;
      $("cfg-top-p").value = v.top_p;
      $("cfg-repeat").value = v.repeat_penalty;
      state.llmConfig = { ...(state.llmConfig || {}), vram_preset: v.id };
      highlightPresetChips();
    });
    vramHost.appendChild(chip);
  }
}

function highlightPresetChips() {
  const activeProv = state.llmConfig?.provider;
  const activeVram = state.llmConfig?.vram_preset;
  for (const c of document.querySelectorAll("#provider-preset-row .preset-chip")) {
    c.classList.toggle("is-active", c.dataset.provider === activeProv);
  }
  for (const c of document.querySelectorAll("#vram-preset-row .preset-chip")) {
    c.classList.toggle("is-active", c.dataset.vram === activeVram);
  }
}

function fillSettingsForm(cfg) {
  $("cfg-base-url").value = cfg.base_url || "";
  $("cfg-api-key").value = cfg.api_key || "";
  $("cfg-model").value = cfg.model || "local-model";
  $("cfg-ctx").value = cfg.context_window || 8192;
  $("cfg-max-out").value = cfg.max_output_tokens || 1000;
  $("cfg-temp").value = cfg.temperature ?? 0.72;
  $("cfg-top-p").value = cfg.top_p ?? 0.9;
  $("cfg-repeat").value = cfg.repeat_penalty ?? 1.1;
  $("cfg-strip-think").checked = cfg.strip_think_tags !== false;
  highlightPresetChips();
}

function readSettingsForm() {
  return {
    provider: state.llmConfig?.provider || "custom",
    base_url: $("cfg-base-url").value.trim(),
    api_key: $("cfg-api-key").value.trim(),
    model: $("cfg-model").value.trim() || "local-model",
    vram_preset: state.llmConfig?.vram_preset || "balanced_8k",
    context_window: Number($("cfg-ctx").value) || 8192,
    max_output_tokens: Number($("cfg-max-out").value) || 1000,
    temperature: Number($("cfg-temp").value),
    top_p: Number($("cfg-top-p").value) || 0.9,
    repeat_penalty: Number($("cfg-repeat").value) || 1.1,
    strip_think_tags: $("cfg-strip-think").checked,
    timeout_seconds: state.llmConfig?.timeout_seconds || 180,
  };
}

function updateLLMPill(ok, label) {
  const dot = $("llm-dot");
  dot.classList.remove("is-ok", "is-err");
  if (ok === true) dot.classList.add("is-ok");
  if (ok === false) dot.classList.add("is-err");
  $("llm-label").textContent = label;
}

async function testLLMConnection() {
  const cfg = readSettingsForm();
  const banner = $("cfg-test-result");
  banner.className = "status-banner";
  banner.textContent = "Đang kiểm tra kết nối...";
  banner.classList.remove("hidden");
  try {
    const res = await api.post("/api/llm/test", cfg);
    banner.textContent = res.message;
    banner.classList.add(res.ok ? "is-ok" : "is-err");
    updateLLMPill(res.ok, res.ok ? `LLM Sẵn sàng · ${Math.round(cfg.context_window / 1024)}K` : "Mất kết nối LLM");

    const datalist = $("cfg-model-options");
    datalist.replaceChildren();
    for (const m of res.models || []) {
      const opt = document.createElement("option");
      opt.value = m;
      datalist.appendChild(opt);
    }
    if (res.models && res.models.length > 0 && ($("cfg-model").value === "local-model" || !$("cfg-model").value)) {
      $("cfg-model").value = res.models[0];
    }
  } catch (err) {
    banner.textContent = err.message;
    banner.classList.add("is-err");
    updateLLMPill(false, "Lỗi kết nối LLM");
  }
}

async function saveLLMSettings() {
  const cfg = readSettingsForm();
  try {
    const saved = await api.put("/api/llm/config", cfg);
    state.llmConfig = saved;
    closeDialog("dlg-settings");
    showToast("Đã lưu cấu hình Local LLM & VRAM.", "ok");
    updateLLMPill(null, `${saved.provider === "unsloth_studio" ? "Unsloth" : saved.provider === "lm_studio" ? "LM Studio" : saved.provider} · ${Math.round(saved.context_window / 1024)}K`);
    refreshContextPreview();
  } catch (err) {
    showToast(`Lưu thất bại: ${err.message}`, "error");
  }
}

// ================= PROJECTS & CHAPTERS =================
async function loadProjects(selectId = null) {
  state.projects = await api.get("/api/projects");
  const select = $("project-select");
  select.replaceChildren();

  if (state.projects.length === 0) {
    const opt = makeEl("option", "", "— Chưa có dự án —");
    opt.value = "";
    select.appendChild(opt);
    state.activeProject = null;
    state.chapters = [];
    state.activeChapter = null;
    $("studio-empty").classList.remove("hidden");
    $("studio-active").classList.add("hidden");
    return;
  }

  for (const p of state.projects) {
    const opt = makeEl("option", "", p.title);
    opt.value = String(p.id);
    select.appendChild(opt);
  }

  const targetId = selectId || Number(localStorage.getItem("activeProjectId")) || state.projects[0].id;
  const found = state.projects.find((p) => p.id === Number(targetId)) || state.projects[0];
  select.value = String(found.id);
  await selectProject(found.id);
}

async function selectProject(projectId) {
  try { localStorage.setItem("activeProjectId", String(projectId)); } catch (_) {}
  state.activeProject = await api.get(`/api/projects/${projectId}`);
  state.chapters = await api.get(`/api/projects/${projectId}/chapters`);
  state.activeChapter = null;
  state.activeSceneId = null;
  renderChapterList();

  if (state.chapters.length > 0) {
    await selectChapter(state.chapters[0].id);
  } else {
    $("studio-empty").classList.remove("hidden");
    $("studio-active").classList.add("hidden");
  }

  if ($("view-memory").classList.contains("is-active")) loadMemoryView();
  if ($("view-bible").classList.contains("is-active")) loadBibleView();
}

function renderChapterList() {
  const host = $("chapter-list");
  host.replaceChildren();
  if (state.chapters.length === 0) {
    host.appendChild(makeEl("p", "hint-text", "Chưa có chương nào. Nhấn '+ Chương' hoặc tạo dàn ý ở tab Thế giới."));
    return;
  }
  for (const ch of state.chapters) {
    const item = makeEl("button", `chapter-item ${state.activeChapter?.id === ch.id ? "is-active" : ""}`);
    item.type = "button";
    const top = makeEl("div", "chapter-item-top");
    top.appendChild(makeEl("span", "chapter-item-num", `Chương ${ch.chapter_number}`));
    const badge = makeEl("span", `badge ${ch.memory_synced ? "badge-ok" : "badge-muted"}`, ch.memory_synced ? "Đã nhớ" : "Nháp");
    top.appendChild(badge);
    item.appendChild(top);
    item.appendChild(makeEl("div", "chapter-item-title", ch.title || `Chương ${ch.chapter_number}`));
    item.appendChild(makeEl("div", "chapter-item-meta", `${ch.word_count || 0} từ · ${ch.scene_count || 0} cảnh`));
    item.addEventListener("click", () => selectChapter(ch.id));
    host.appendChild(item);
  }
}

async function selectChapter(chapterId) {
  if (state.editDirty && state.activeChapter) {
    await saveActiveChapter(true);
  }
  state.activeChapter = await api.get(`/api/chapters/${chapterId}`);
  state.activeSceneId = state.activeChapter.scenes?.[0]?.id || null;
  state.editDirty = false;

  $("studio-empty").classList.add("hidden");
  $("studio-active").classList.remove("hidden");

  $("active-ch-badge").textContent = `Chương ${state.activeChapter.chapter_number}`;
  $("active-ch-title").value = state.activeChapter.title || "";
  $("active-ch-outline").value = state.activeChapter.outline_brief || "";
  updateActiveWordCount();

  const syncBadge = $("memory-sync-badge");
  syncBadge.textContent = state.activeChapter.memory_synced ? "Đã đồng bộ" : "Chưa đồng bộ";
  syncBadge.className = `badge ${state.activeChapter.memory_synced ? "badge-ok" : "badge-muted"}`;

  renderChapterList();
  renderReadPane();
  loadEditPane();
  renderSceneCards();
  prepareProofreadPane();
  refreshContextPreview();
  $("quality-panel").replaceChildren(makeEl("p", "hint-text", "Nhấn 'Quét ngay' để kiểm tra từ cấm và vòng lặp."));
}

function getChapterEffectiveText() {
  if (!state.activeChapter) return "";
  const ed = (state.activeChapter.edited_content || "").trim();
  if (state.readSource === "edited_content" && ed) return ed;
  return state.activeChapter.content || "";
}

function updateActiveWordCount() {
  const txt = (state.activeChapter?.edited_content || "").trim() || (state.activeChapter?.content || "");
  $("active-ch-words").textContent = `${countWords(txt)} từ`;
}

function renderReadPane() {
  if (!state.activeChapter) return;
  const hasEdited = Boolean((state.activeChapter.edited_content || "").trim());
  const toggleBtn = $("btn-toggle-read-source");
  toggleBtn.disabled = !hasEdited;
  toggleBtn.textContent = state.readSource === "edited_content" ? "Xem bản nháp gốc" : "Xem bản đã biên tập";
  $("read-source-label").textContent =
    state.readSource === "edited_content" && hasEdited ? "Bản đã biên tập" : "Bản nháp hiện tại";
  renderMarkdownSafe($("read-content"), getChapterEffectiveText());
}

function loadEditPane() {
  if (!state.activeChapter) return;
  $("edit-target-select").value = state.editTarget;
  $("chapter-editor").value = state.activeChapter[state.editTarget] || "";
  $("edit-save-status").textContent = "Đã lưu";
}

async function saveActiveChapter(silent = false) {
  if (!state.activeChapter) return;
  const payload = {
    title: $("active-ch-title").value.trim() || `Chương ${state.activeChapter.chapter_number}`,
    outline_brief: $("active-ch-outline").value,
  };
  payload[state.editTarget] = $("chapter-editor").value;

  try {
    const updated = await api.put(`/api/chapters/${state.activeChapter.id}`, payload);
    state.activeChapter = { ...state.activeChapter, ...updated };
    state.editDirty = false;
    $("edit-save-status").textContent = "Đã lưu";
    updateActiveWordCount();
    const idx = state.chapters.findIndex((c) => c.id === updated.id);
    if (idx !== -1) state.chapters[idx] = { ...state.chapters[idx], ...updated };
    renderChapterList();
    if (!silent) showToast("Đã lưu chương.", "ok");
  } catch (err) {
    $("edit-save-status").textContent = "Lỗi lưu";
    if (!silent) showToast(`Lưu thất bại: ${err.message}`, "error");
  }
}

async function addNewChapter() {
  if (!state.activeProject) return showToast("Hãy tạo dự án trước.", "error");
  try {
    const ch = await api.post(`/api/projects/${state.activeProject.id}/chapters`, { title: "" });
    state.chapters.push({ ...ch, scene_count: 0 });
    await selectChapter(ch.id);
    switchStudioMode("scenes");
    showToast(`Đã tạo Chương ${ch.chapter_number}.`, "ok");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function deleteActiveChapter() {
  if (!state.activeChapter) return;
  if (!confirm(`Xóa Chương ${state.activeChapter.chapter_number} và toàn bộ cảnh bên trong?`)) return;
  try {
    await api.del(`/api/chapters/${state.activeChapter.id}`);
    state.chapters = state.chapters.filter((c) => c.id !== state.activeChapter.id);
    state.activeChapter = null;
    renderChapterList();
    if (state.chapters.length > 0) {
      await selectChapter(state.chapters[0].id);
    } else {
      $("studio-empty").classList.remove("hidden");
      $("studio-active").classList.add("hidden");
    }
    showToast("Đã xóa chương.", "ok");
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ================= SCENES & STREAMING WRITER =================
function renderSceneCards() {
  const host = $("scene-cards-list");
  host.replaceChildren();
  const scenes = state.activeChapter?.scenes || [];

  if (scenes.length === 0) {
    const empty = makeEl("div", "card");
    empty.appendChild(makeEl("p", "hint-text", "Chưa có thẻ cảnh nào. Nhấn 'AI Lập dàn cảnh' để chia chương thành 3–5 cảnh có mục tiêu, cái giá và móc nối rõ ràng (giúp tránh viết lan man và lặp cốt truyện)."));
    host.appendChild(empty);
    return;
  }

  for (const sc of scenes) {
    const card = makeEl("div", `scene-card ${state.activeSceneId === sc.id ? "is-selected" : ""}`);
    card.addEventListener("click", (e) => {
      if (state.activeSceneId !== sc.id && e.target.tagName !== "BUTTON") {
        state.activeSceneId = sc.id;
        for (const el of host.querySelectorAll(".scene-card")) el.classList.remove("is-selected");
        card.classList.add("is-selected");
        refreshContextPreview();
      }
    });

    const head = makeEl("div", "scene-card-head");
    const titleRow = makeEl("div", "scene-card-title-row");
    titleRow.appendChild(makeEl("span", "badge", `Cảnh ${sc.scene_number}`));
    const titleInp = document.createElement("input");
    titleInp.type = "text";
    titleInp.value = sc.title || "";
    titleInp.placeholder = "Tên cảnh...";
    titleRow.appendChild(titleInp);
    head.appendChild(titleRow);

    const actions = makeEl("div", "toolbar-actions");
    const statusBadge = makeEl("span", `badge ${sc.content ? "badge-ok" : "badge-muted"}`, sc.content ? `${countWords(sc.content)} từ` : "Chưa viết");
    const writeBtn = makeEl("button", "btn btn-primary btn-xs", sc.content ? "Viết lại cảnh" : "AI Viết cảnh");
    writeBtn.type = "button";
    const stopBtn = makeEl("button", "btn btn-danger-ghost btn-xs hidden", "Dừng");
    stopBtn.type = "button";
    const delBtn = makeEl("button", "btn btn-danger-ghost btn-xs", "Xóa");
    delBtn.type = "button";
    actions.append(statusBadge, writeBtn, stopBtn, delBtn);
    head.appendChild(actions);
    card.appendChild(head);

    const metaGrid = makeEl("div", "scene-meta-grid");
    const locInp = createMiniField("Địa điểm", sc.location || "", "input");
    const povInp = createMiniField("Góc nhìn (POV)", sc.pov_character || "", "input");
    const presentInp = createMiniField("Nhân vật có mặt (phẩy)", (sc.characters_present || []).join(", "), "input");
    metaGrid.append(locInp.wrap, povInp.wrap, presentInp.wrap);
    card.appendChild(metaGrid);

    const beatGrid = makeEl("div", "scene-beat-grid");
    const goalInp = createMiniField("Mục tiêu cảnh", sc.goal || "", "textarea");
    const costInp = createMiniField("Xung đột & Cái giá", sc.conflict_cost || "", "textarea");
    const hookInp = createMiniField("Móc nối cảnh sau", sc.ending_hook || "", "textarea");
    beatGrid.append(goalInp.wrap, costInp.wrap, hookInp.wrap);
    card.appendChild(beatGrid);

    const proseBox = document.createElement("textarea");
    proseBox.className = "scene-prose-box";
    proseBox.placeholder = "Nội dung văn xuôi của cảnh sẽ stream trực tiếp vào đây...";
    proseBox.value = sc.content || "";
    card.appendChild(proseBox);

    const footer = makeEl("div", "scene-footer");
    const sumInput = document.createElement("input");
    sumInput.type = "text";
    sumInput.style.flex = "1";
    sumInput.placeholder = "Tóm tắt 1 câu cho cảnh này (dùng chống lặp trong chương)...";
    sumInput.value = sc.summary || "";
    const saveBtn = makeEl("button", "btn btn-subtle btn-xs", "Lưu thẻ cảnh");
    saveBtn.type = "button";
    footer.append(sumInput, saveBtn);
    card.appendChild(footer);

    const persistScene = async (silent = false) => {
      const payload = {
        title: titleInp.value.trim(),
        location: locInp.input.value.trim(),
        pov_character: povInp.input.value.trim(),
        characters_present: presentInp.input.value.split(",").map((s) => s.trim()).filter(Boolean),
        goal: goalInp.input.value.trim(),
        conflict_cost: costInp.input.value.trim(),
        ending_hook: hookInp.input.value.trim(),
        content: proseBox.value,
        summary: sumInput.value.trim(),
      };
      const updated = await api.put(`/api/chapters/${state.activeChapter.id}/scenes/${sc.id}`, payload);
      Object.assign(sc, updated);
      statusBadge.textContent = sc.content ? `${countWords(sc.content)} từ` : "Chưa viết";
      statusBadge.className = `badge ${sc.content ? "badge-ok" : "badge-muted"}`;
      if (!silent) showToast(`Đã lưu Cảnh ${sc.scene_number}.`, "ok");
    };

    saveBtn.addEventListener("click", async () => {
      try {
        await persistScene(false);
        refreshContextPreview();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    delBtn.addEventListener("click", async () => {
      if (!confirm(`Xóa Cảnh ${sc.scene_number}?`)) return;
      try {
        await api.del(`/api/chapters/${state.activeChapter.id}/scenes/${sc.id}`);
        state.activeChapter.scenes = state.activeChapter.scenes.filter((s) => s.id !== sc.id);
        renderSceneCards();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    stopBtn.addEventListener("click", () => {
      if (state.writeAbort) state.writeAbort.abort();
    });

    writeBtn.addEventListener("click", async () => {
      try {
        await persistScene(true);
      } catch (_) {}
      state.activeSceneId = sc.id;
      if (state.writeAbort) state.writeAbort.abort();
      state.writeAbort = new AbortController();

      writeBtn.disabled = true;
      stopBtn.classList.remove("hidden");
      proseBox.value = "";
      statusBadge.textContent = "Đang viết...";
      statusBadge.className = "badge badge-warn";

      try {
        await api.streamSSE(
          `/api/chapters/${state.activeChapter.id}/scenes/${sc.id}/write`,
          { target_words: 550 },
          {
            context: (ctx) => {
              $("token-summary-text").textContent = `${ctx.total_tokens} / ${ctx.budget_tokens} tok`;
              $("token-pct-text").textContent = `${ctx.utilization_pct}%`;
            },
            token: (data) => {
              proseBox.value += data.text || "";
              proseBox.scrollTop = proseBox.scrollHeight;
            },
            done: async (data) => {
              sc.content = data.content || proseBox.value;
              statusBadge.textContent = `${data.word_count} từ`;
              statusBadge.className = "badge badge-ok";
              if (data.quality) renderQualityReport(data.quality);
              const refreshed = await api.get(`/api/chapters/${state.activeChapter.id}`);
              state.activeChapter.content = refreshed.content;
              state.activeChapter.ending_anchor = refreshed.ending_anchor;
              updateActiveWordCount();
              const idx = state.chapters.findIndex((c) => c.id === refreshed.id);
              if (idx !== -1) state.chapters[idx].word_count = refreshed.word_count;
              renderChapterList();
              showToast(`Đã viết xong Cảnh ${sc.scene_number} và ghép vào chương!`, "ok");
            },
            error: (data) => {
              showToast(data.message || "Lỗi khi viết cảnh.", "error");
              statusBadge.textContent = "Lỗi";
              statusBadge.className = "badge badge-danger";
            },
          },
          state.writeAbort.signal
        );
      } catch (err) {
        if (err.name === "AbortError") {
          showToast("Đã dừng viết cảnh.", "info");
          statusBadge.textContent = `${countWords(proseBox.value)} từ`;
        } else {
          showToast(err.message, "error");
          statusBadge.textContent = "Lỗi";
        }
      } finally {
        writeBtn.disabled = false;
        stopBtn.classList.add("hidden");
        state.writeAbort = null;
        refreshContextPreview();
      }
    });

    host.appendChild(card);
  }
}

function createMiniField(label, value, kind = "input") {
  const wrap = makeEl("label", "mini-field");
  wrap.appendChild(makeEl("span", "", label));
  const input = document.createElement(kind === "textarea" ? "textarea" : "input");
  if (kind === "textarea") input.rows = 2;
  else input.type = "text";
  input.value = value;
  wrap.appendChild(input);
  return { wrap, input };
}

async function planScenesAI() {
  if (!state.activeChapter) return;
  const num = Number($("plan-scene-count").value) || 4;
  const btn = $("btn-plan-scenes");
  btn.disabled = true;
  btn.textContent = "Đang lập dàn cảnh...";
  try {
    const scenes = await api.post(`/api/chapters/${state.activeChapter.id}/plan-scenes`, { num_scenes: num });
    state.activeChapter.scenes = scenes;
    state.activeSceneId = scenes[0]?.id || null;
    renderSceneCards();
    const idx = state.chapters.findIndex((c) => c.id === state.activeChapter.id);
    if (idx !== -1) state.chapters[idx].scene_count = scenes.length;
    renderChapterList();
    refreshContextPreview();
    showToast(`Đã tạo ${scenes.length} thẻ cảnh nối tiếp nhau!`, "ok");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "AI Lập dàn cảnh";
  }
}

async function addManualScene() {
  if (!state.activeChapter) return;
  try {
    const sc = await api.post(`/api/chapters/${state.activeChapter.id}/scenes`, { title: "" });
    state.activeChapter.scenes = [...(state.activeChapter.scenes || []), sc];
    state.activeSceneId = sc.id;
    renderSceneCards();
    refreshContextPreview();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function compileScenesToChapter() {
  if (!state.activeChapter) return;
  try {
    const res = await api.post(`/api/chapters/${state.activeChapter.id}/compile-from-scenes`, {});
    state.activeChapter.content = res.content;
    updateActiveWordCount();
    renderReadPane();
    showToast(`Đã ghép cảnh vào bản nháp chương (${res.word_count} từ).`, "ok");
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ================= INSPECTOR: TOKEN BUDGET, QUALITY, MEMORY SYNC =================
async function refreshContextPreview() {
  if (!state.activeChapter || !state.activeSceneId) {
    $("token-summary-text").textContent = "Chọn/thêm cảnh để tính token";
    $("token-pct-text").textContent = "0%";
    $("token-meter-bar").style.width = "0%";
    $("token-breakdown-list").replaceChildren();
    $("context-warnings").replaceChildren();
    state.lastContextPreview = null;
    return;
  }
  try {
    const preview = await api.post(
      `/api/chapters/${state.activeChapter.id}/scenes/${state.activeSceneId}/context-preview`,
      { target_words: 550 }
    );
    state.lastContextPreview = preview;
    $("token-summary-text").textContent = `${preview.total_tokens} / ${preview.budget_tokens} tok (Ctx ${Math.round(preview.context_window / 1024)}K)`;
    $("token-pct-text").textContent = `${preview.utilization_pct}%`;
    const bar = $("token-meter-bar");
    bar.style.width = `${Math.min(100, preview.utilization_pct)}%`;
    bar.className = `meter-fill ${preview.utilization_pct >= 90 ? "is-high" : preview.utilization_pct >= 75 ? "is-warn" : ""}`;

    const list = $("token-breakdown-list");
    list.replaceChildren();
    for (const sec of preview.breakdown || []) {
      const row = makeEl("div", "breakdown-row");
      row.appendChild(makeEl("span", "", sec.label));
      row.appendChild(makeEl("span", "mono", `${sec.tokens}t`));
      list.appendChild(row);
    }

    const warnHost = $("context-warnings");
    warnHost.replaceChildren();
    for (const w of preview.warnings || []) {
      warnHost.appendChild(makeEl("div", "warn-item", w));
    }
  } catch (err) {
    $("token-summary-text").textContent = "Lỗi tính ngân sách";
  }
}

async function runQualityCheck() {
  if (!state.activeChapter) return;
  try {
    const report = await api.post(`/api/chapters/${state.activeChapter.id}/quality-check`, {});
    renderQualityReport(report);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderQualityReport(report) {
  const host = $("quality-panel");
  host.replaceChildren();

  const box = makeEl("div", "quality-score-box");
  const left = makeEl("div", "");
  left.appendChild(makeEl("div", "quality-score-val", `${report.score}/100`));
  left.appendChild(makeEl("div", "meta-text", `${report.word_count} từ`));
  const statusMap = {
    good: ["Sạch", "badge-ok"],
    warning: ["Cần chú ý", "badge-warn"],
    needs_revision: ["Nên sửa", "badge-danger"],
  };
  const [label, cls] = statusMap[report.status] || ["—", "badge-muted"];
  box.append(left, makeEl("span", `badge ${cls}`, label));
  host.appendChild(box);

  const items = [];
  for (const h of report.loop_hits || []) items.push(`🔁 ${h.detail}`);
  for (const w of report.structure_warnings || []) items.push(`⚠️ ${w.message}`);
  for (const s of (report.slop_hits || []).slice(0, 6)) items.push(`✦ "${s.phrase}" (${s.count}x)`);

  if (items.length === 0) {
    host.appendChild(makeEl("p", "hint-text", "Không phát hiện vòng lặp hay cụm từ cấm."));
  } else {
    const ul = makeEl("ul", "quality-list");
    for (const txt of items) ul.appendChild(makeEl("li", "", txt));
    host.appendChild(ul);
  }
}

async function extractMemoryFlow() {
  if (!state.activeChapter) return;
  const btn = $("btn-extract-memory");
  btn.disabled = true;
  btn.textContent = "Đang đọc & trích xuất...";
  try {
    const prop = await api.post(`/api/chapters/${state.activeChapter.id}/memory/extract`, {});
    state.lastExtractionProposal = prop;
    $("dlg-mem-title").textContent = `Duyệt & Đồng bộ Ký ức — Chương ${prop.chapter_number}`;
    const warnHost = $("mem-rev-warnings");
    warnHost.replaceChildren();
    for (const w of prop.warnings || []) warnHost.appendChild(makeEl("div", "warn-item", w));

    $("mem-rev-summary").value = prop.chapter_summary || "";
    $("mem-rev-timeline").value = prop.updated_world_state?.timeline || "";
    $("mem-rev-location").value = prop.updated_world_state?.current_location || "";
    $("mem-rev-chars").value = JSON.stringify(prop.updated_world_state?.character_states || [], null, 2);
    $("mem-rev-threads").value = JSON.stringify(prop.updated_world_state?.active_threads || [], null, 2);
    $("mem-rev-facts").value = (prop.new_facts || []).map((f) => f.content).join("\n");
    $("mem-rev-arc").value = prop.updated_rolling_arc || "";
    openDialog("dlg-memory-review");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Trích xuất & Duyệt Ký ức";
  }
}

async function commitMemoryFlow() {
  if (!state.activeChapter) return;
  let charStates = [];
  let threads = [];
  try {
    charStates = JSON.parse($("mem-rev-chars").value || "[]");
    threads = JSON.parse($("mem-rev-threads").value || "[]");
  } catch (_) {
    return showToast("JSON Trạng thái nhân vật hoặc Nút thắt chưa đúng cú pháp.", "error");
  }

  const factsLines = $("mem-rev-facts").value.split("\n").map((s) => s.trim()).filter(Boolean);
  const proposal = {
    chapter_number: state.activeChapter.chapter_number,
    chapter_summary: $("mem-rev-summary").value.trim(),
    updated_world_state: {
      timeline: $("mem-rev-timeline").value.trim(),
      current_location: $("mem-rev-location").value.trim(),
      character_states: charStates,
      active_threads: threads,
      recent_facts: factsLines.slice(0, 6),
    },
    new_facts: factsLines.map((content) => ({ fact_type: "canon", entity_tags: "", content })),
    updated_rolling_arc: $("mem-rev-arc").value.trim(),
    warnings: [],
  };

  try {
    const res = await api.post(`/api/chapters/${state.activeChapter.id}/memory/commit`, proposal);
    closeDialog("dlg-memory-review");
    state.activeChapter.memory_synced = true;
    state.activeChapter.summary = proposal.chapter_summary;
    const syncBadge = $("memory-sync-badge");
    syncBadge.textContent = "Đã đồng bộ";
    syncBadge.className = "badge badge-ok";
    const idx = state.chapters.findIndex((c) => c.id === state.activeChapter.id);
    if (idx !== -1) state.chapters[idx].memory_synced = true;
    renderChapterList();
    showToast(`Đã đồng bộ Ký ức Chương ${res.chapter_number} (+${res.inserted_facts} sự thật FTS5).`, "ok");
    refreshContextPreview();
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ================= PROOFREADER =================
function prepareProofreadPane() {
  if (!state.activeChapter) return;
  if (!$("proofread-input").value.trim()) {
    $("proofread-input").value = (state.activeChapter.edited_content || "").trim() || (state.activeChapter.content || "");
  }
}

async function runProofread() {
  if (!state.activeChapter) return;
  const text = $("proofread-input").value.trim();
  if (!text) return showToast("Chưa có văn bản để biên tập.", "error");

  if (state.editAbort) state.editAbort.abort();
  state.editAbort = new AbortController();

  $("btn-run-proofread").disabled = true;
  $("btn-stop-proofread").classList.remove("hidden");
  $("btn-apply-proofread").disabled = true;
  $("proofread-output").value = "";
  $("proofread-progress").textContent = "Đang xử lý...";

  try {
    await api.streamSSE(
      `/api/chapters/${state.activeChapter.id}/edit`,
      {
        text,
        mode: $("proofread-mode").value,
        custom_instruction: $("proofread-custom").value.trim(),
      },
      {
        progress: (d) => {
          $("proofread-progress").textContent = `(Khối ${d.block}/${d.total})`;
        },
        token: (d) => {
          $("proofread-output").value += d.text || "";
          $("proofread-output").scrollTop = $("proofread-output").scrollHeight;
        },
        done: (d) => {
          $("proofread-progress").textContent = `Hoàn tất (${d.word_count} từ)`;
          $("btn-apply-proofread").disabled = false;
          if (d.quality) renderQualityReport(d.quality);
          if (state.showDiff) {
            renderLineDiff($("proofread-diff"), $("proofread-input").value, $("proofread-output").value);
          }
          showToast("AI Biên tập hoàn tất! Hãy kiểm tra và nhấn 'Áp dụng'.", "ok");
        },
        error: (d) => {
          showToast(d.message || "Lỗi biên tập.", "error");
        },
      },
      state.editAbort.signal
    );
  } catch (err) {
    if (err.name === "AbortError") {
      showToast("Đã dừng AI Biên tập.", "info");
    } else {
      showToast(err.message, "error");
    }
  } finally {
    $("btn-run-proofread").disabled = false;
    $("btn-stop-proofread").classList.add("hidden");
    state.editAbort = null;
  }
}

async function applyProofreadResult() {
  if (!state.activeChapter) return;
  const edited = $("proofread-output").value.trim();
  if (!edited) return;
  try {
    const updated = await api.put(`/api/chapters/${state.activeChapter.id}`, { edited_content: edited });
    state.activeChapter = { ...state.activeChapter, ...updated };
    state.readSource = "edited_content";
    updateActiveWordCount();
    showToast("Đã áp dụng vào bản đã biên tập.", "ok");
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ================= MEMORY VAULT VIEW =================
async function loadMemoryView() {
  if (!state.activeProject) return;
  try {
    const [proj, ws, facts] = await Promise.all([
      api.get(`/api/projects/${state.activeProject.id}`),
      api.get(`/api/projects/${state.activeProject.id}/world-state`),
      api.get(`/api/projects/${state.activeProject.id}/facts`),
    ]);
    state.activeProject = proj;
    state.worldState = ws;
    state.facts = facts;

    $("ws-timeline").value = ws.timeline || "";
    $("ws-location").value = ws.current_location || "";
    $("ws-recent-facts").value = (ws.recent_facts || []).join("\n");
    $("memory-rolling-arc").value = proj.rolling_arc_summary || "";
    renderWorldStateCharRows();
    renderWorldStateThreadRows();
    renderFactsList();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderWorldStateCharRows() {
  const host = $("ws-char-states");
  host.replaceChildren();
  for (const [idx, c] of (state.worldState.character_states || []).entries()) {
    const row = makeEl("div", "row-card");
    const grid = makeEl("div", "form-grid-2");
    const n = createMiniField("Tên nhân vật", c.name || "");
    const loc = createMiniField("Vị trí", c.location || "");
    const st = createMiniField("Tình trạng/Thương tích", c.status || "");
    const inv = createMiniField("Vật phẩm giữ", c.inventory || "");
    grid.append(n.wrap, loc.wrap, st.wrap, inv.wrap);
    const goal = createMiniField("Mục tiêu hiện tại", c.goal || "");
    n.input.addEventListener("input", () => (c.name = n.input.value));
    loc.input.addEventListener("input", () => (c.location = loc.input.value));
    st.input.addEventListener("input", () => (c.status = st.input.value));
    inv.input.addEventListener("input", () => (c.inventory = inv.input.value));
    goal.input.addEventListener("input", () => (c.goal = goal.input.value));
    const del = makeEl("button", "btn btn-danger-ghost btn-xs", "Xóa dòng");
    del.type = "button";
    del.addEventListener("click", () => {
      state.worldState.character_states.splice(idx, 1);
      renderWorldStateCharRows();
    });
    const foot = makeEl("div", "scene-footer");
    foot.appendChild(del);
    row.append(grid, goal.wrap, foot);
    host.appendChild(row);
  }
}

function renderWorldStateThreadRows() {
  const host = $("ws-threads");
  host.replaceChildren();
  for (const [idx, t] of (state.worldState.active_threads || []).entries()) {
    const row = makeEl("div", "row-card");
    const grid = makeEl("div", "form-grid-2");
    const title = createMiniField("Tên nút thắt", t.title || "");
    const selWrap = makeEl("label", "mini-field");
    selWrap.appendChild(makeEl("span", "", "Trạng thái"));
    const sel = document.createElement("select");
    sel.append(new Option("Đang mở (open)", "open"), new Option("Đã giải quyết (resolved)", "resolved"));
    sel.value = t.status || "open";
    sel.addEventListener("change", () => (t.status = sel.value));
    selWrap.appendChild(sel);
    const notes = createMiniField("Ghi chú", t.notes || "");
    title.input.addEventListener("input", () => (t.title = title.input.value));
    notes.input.addEventListener("input", () => (t.notes = notes.input.value));
    grid.append(title.wrap, selWrap);
    const del = makeEl("button", "btn btn-danger-ghost btn-xs", "Xóa");
    del.type = "button";
    del.addEventListener("click", () => {
      state.worldState.active_threads.splice(idx, 1);
      renderWorldStateThreadRows();
    });
    row.append(grid, notes.wrap, del);
    host.appendChild(row);
  }
}

async function saveWorldStateAndArc() {
  if (!state.activeProject) return;
  const wsPayload = {
    timeline: $("ws-timeline").value.trim(),
    current_location: $("ws-location").value.trim(),
    character_states: (state.worldState.character_states || []).filter((c) => (c.name || "").trim()),
    active_threads: (state.worldState.active_threads || []).filter((t) => (t.title || "").trim()),
    recent_facts: $("ws-recent-facts").value.split("\n").map((s) => s.trim()).filter(Boolean),
  };
  try {
    await Promise.all([
      api.put(`/api/projects/${state.activeProject.id}/world-state`, wsPayload),
      api.put(`/api/projects/${state.activeProject.id}`, { rolling_arc_summary: $("memory-rolling-arc").value.trim() }),
    ]);
    state.worldState = wsPayload;
    showToast("Đã lưu Sổ Trạng thái Thế giới & Rolling Arc.", "ok");
    refreshContextPreview();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderFactsList() {
  const host = $("memory-facts-list");
  host.replaceChildren();
  if (state.facts.length === 0) {
    host.appendChild(makeEl("p", "hint-text", "Chưa có sự thật canon nào. Hãy đồng bộ ký ức sau chương hoặc thêm thủ công."));
    return;
  }
  for (const f of state.facts) {
    const row = makeEl("div", "row-card");
    const top = makeEl("div", "section-row");
    top.appendChild(makeEl("span", "badge badge-muted", `Chương ${f.chapter_number} · ${f.fact_type}`));
    const del = makeEl("button", "btn btn-danger-ghost btn-xs", "Xóa");
    del.type = "button";
    del.addEventListener("click", async () => {
      await api.del(`/api/projects/${state.activeProject.id}/facts/${f.id}`);
      state.facts = state.facts.filter((x) => x.id !== f.id);
      renderFactsList();
    });
    top.appendChild(del);
    row.append(top, makeEl("div", "", f.content));
    host.appendChild(row);
  }
}

async function runMemorySearch() {
  if (!state.activeProject) return;
  const q = $("memory-search-input").value.trim();
  if (!q) return;
  const host = $("memory-search-results");
  host.replaceChildren();
  try {
    const hits = await api.get(`/api/projects/${state.activeProject.id}/memory/search?q=${encodeURIComponent(q)}`);
    if (hits.length === 0) {
      host.appendChild(makeEl("p", "hint-text", "Không tìm thấy ký ức khớp từ khóa."));
      return;
    }
    for (const h of hits) {
      const box = makeEl("div", "search-hit");
      box.appendChild(makeEl("div", "meta-text", `[C${h.chapter_number} / ${h.source_type}] · BM25 ${h.rank}`));
      box.appendChild(makeEl("div", "", h.content));
      host.appendChild(box);
    }
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ================= STORY BIBLE VIEW =================
async function loadBibleView() {
  if (!state.activeProject) return;
  const [proj, chars, rules] = await Promise.all([
    api.get(`/api/projects/${state.activeProject.id}`),
    api.get(`/api/projects/${state.activeProject.id}/characters`),
    api.get(`/api/projects/${state.activeProject.id}/world-rules`),
  ]);
  state.activeProject = proj;
  state.characters = chars;
  state.worldRules = rules;

  $("bible-title").value = proj.title || "";
  $("bible-genre").value = proj.genre || "";
  $("bible-author").value = proj.reference_author || "";
  $("bible-lang-main").value = proj.lang_main || "Tiếng Việt";
  $("bible-lang-sub").value = proj.lang_sub || "";
  $("bible-core-idea").value = proj.core_idea || "";
  $("bible-main-plot").value = proj.main_plot || "";
  $("bible-global-outline").value = proj.global_outline || "";
  renderBibleChars();
  renderBibleRules();
}

function renderBibleChars() {
  const host = $("bible-chars-list");
  host.replaceChildren();
  if (state.characters.length === 0) {
    host.appendChild(makeEl("p", "hint-text", "Chưa có nhân vật. Nhấn '+ Thêm' hoặc 'AI Tạo 3 Nhân vật'."));
    return;
  }
  for (const ch of state.characters) {
    const card = makeEl("div", "row-card");
    const grid = makeEl("div", "form-grid-2");
    const name = createMiniField("Tên nhân vật", ch.name || "");
    const role = createMiniField("Vai trò", ch.role || "");
    const mot = createMiniField("Động lực", ch.motivation || "");
    const cost = createMiniField("Năng lực & Cái giá", ch.abilities_cost || "");
    grid.append(name.wrap, role.wrap, mot.wrap, cost.wrap);
    const cardInp = createMiniField("Thẻ Prompt siêu gọn (<40 từ)", ch.prompt_card || "", "textarea");
    const foot = makeEl("div", "scene-footer");
    const save = makeEl("button", "btn btn-subtle btn-xs", "Lưu");
    const del = makeEl("button", "btn btn-danger-ghost btn-xs", "Xóa");
    save.type = del.type = "button";
    save.addEventListener("click", async () => {
      const updated = await api.put(`/api/projects/${state.activeProject.id}/characters/${ch.id}`, {
        name: name.input.value.trim(),
        role: role.input.value.trim(),
        motivation: mot.input.value.trim(),
        abilities_cost: cost.input.value.trim(),
        prompt_card: cardInp.input.value.trim(),
      });
      Object.assign(ch, updated);
      showToast(`Đã lưu ${ch.name}.`, "ok");
    });
    del.addEventListener("click", async () => {
      await api.del(`/api/projects/${state.activeProject.id}/characters/${ch.id}`);
      state.characters = state.characters.filter((x) => x.id !== ch.id);
      renderBibleChars();
    });
    foot.append(save, del);
    card.append(grid, cardInp.wrap, foot);
    host.appendChild(card);
  }
}

function renderBibleRules() {
  const host = $("bible-rules-list");
  host.replaceChildren();
  if (state.worldRules.length === 0) {
    host.appendChild(makeEl("p", "hint-text", "Chưa có quy tắc thế giới. Nhấn '+ Thêm' hoặc 'AI Tạo Quy tắc'."));
    return;
  }
  for (const r of state.worldRules) {
    const card = makeEl("div", "row-card");
    const grid = makeEl("div", "form-grid-2");
    const cat = createMiniField("Nhóm", r.category || "");
    const title = createMiniField("Tên quy tắc", r.title || "");
    grid.append(cat.wrap, title.wrap);
    const desc = createMiniField("Mô tả", r.description || "", "textarea");
    const lim = createMiniField("Giới hạn & Cái giá (Sanderson)", r.limits_and_costs || "", "textarea");
    const foot = makeEl("div", "scene-footer");
    const save = makeEl("button", "btn btn-subtle btn-xs", "Lưu");
    const del = makeEl("button", "btn btn-danger-ghost btn-xs", "Xóa");
    save.type = del.type = "button";
    save.addEventListener("click", async () => {
      const updated = await api.put(`/api/projects/${state.activeProject.id}/world-rules/${r.id}`, {
        category: cat.input.value.trim(),
        title: title.input.value.trim(),
        description: desc.input.value.trim(),
        limits_and_costs: lim.input.value.trim(),
      });
      Object.assign(r, updated);
      showToast(`Đã lưu quy tắc '${r.title}'.`, "ok");
    });
    del.addEventListener("click", async () => {
      await api.del(`/api/projects/${state.activeProject.id}/world-rules/${r.id}`);
      state.worldRules = state.worldRules.filter((x) => x.id !== r.id);
      renderBibleRules();
    });
    foot.append(save, del);
    card.append(grid, desc.wrap, lim.wrap, foot);
    host.appendChild(card);
  }
}

async function saveBibleMeta() {
  if (!state.activeProject) return;
  try {
    const updated = await api.put(`/api/projects/${state.activeProject.id}`, {
      title: $("bible-title").value.trim(),
      genre: $("bible-genre").value.trim(),
      reference_author: $("bible-author").value.trim(),
      lang_main: $("bible-lang-main").value.trim(),
      lang_sub: $("bible-lang-sub").value.trim(),
      core_idea: $("bible-core-idea").value.trim(),
      main_plot: $("bible-main-plot").value,
      global_outline: $("bible-global-outline").value,
    });
    state.activeProject = updated;
    showToast("Đã lưu thông tin Story Bible.", "ok");
    await loadProjects(updated.id);
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function runWorldbuildingStep(step, btn) {
  if (!state.activeProject) return;
  await saveBibleMeta();
  const origText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Đang chạy AI...";
  try {
    const res = await api.post(`/api/projects/${state.activeProject.id}/generate-worldbuilding`, {
      step,
      chapter_count: Number($("gen-outline-count").value) || 12,
    });
    await loadBibleView();
    if (step === "outline") {
      state.chapters = await api.get(`/api/projects/${state.activeProject.id}/chapters`);
      renderChapterList();
      if (!state.activeChapter && state.chapters.length > 0) await selectChapter(state.chapters[0].id);
    }
    showToast(`Hoàn tất bước ${res.step}! Hãy kiểm tra và tinh chỉnh lại trước bước tiếp theo.`, "ok");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = origText;
  }
}

// ================= CRAFT RULES VIEW =================
async function loadRulesView() {
  try {
    const data = await api.get("/api/rules");
    state.rulesList = data.rules || [];
    $("rules-banned-count").textContent = String(data.parsed_banned_count || 0);
    renderRuleTabs();
    showActiveRuleFile();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderRuleTabs() {
  const host = $("rules-tabs");
  host.replaceChildren();
  for (const r of state.rulesList) {
    const btn = makeEl("button", `preset-chip ${state.activeRuleSlug === r.slug ? "is-active" : ""}`, `${r.title} (${r.filename})`);
    btn.type = "button";
    btn.addEventListener("click", () => {
      state.activeRuleSlug = r.slug;
      renderRuleTabs();
      showActiveRuleFile();
    });
    host.appendChild(btn);
  }
}

function showActiveRuleFile() {
  const rule = state.rulesList.find((r) => r.slug === state.activeRuleSlug) || state.rulesList[0];
  if (!rule) return;
  $("rule-description").textContent = rule.description || "";
  $("rule-editor").value = rule.content || "";
}

async function saveActiveRuleFile() {
  try {
    const res = await api.put(`/api/rules/${state.activeRuleSlug}`, { content: $("rule-editor").value });
    const idx = state.rulesList.findIndex((r) => r.slug === state.activeRuleSlug);
    if (idx !== -1) state.rulesList[idx] = res.rule;
    $("rules-banned-count").textContent = String(res.parsed_banned_count || 0);
    showToast(`Đã lưu ${res.rule.filename} (${res.parsed_banned_count} cụm từ cấm đang hoạt động).`, "ok");
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ================= EXPORT =================
async function runExport(mode) {
  if (!state.activeProject) return showToast("Chưa chọn dự án.", "error");
  if (mode === "chapter" && !state.activeChapter) return showToast("Chưa chọn chương.", "error");
  try {
    const res = await api.post(`/api/projects/${state.activeProject.id}/export`, {
      mode,
      chapter_id: mode === "chapter" ? state.activeChapter.id : null,
      use_edited: $("exp-use-edited").checked,
    });
    downloadTextFile(res.filename, res.markdown);
    closeDialog("dlg-export");
    showToast(`Đã xuất ${res.filename} (cũng đã lưu tại ${res.path}).`, "ok");
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ================= BOOT & EVENT WIRING =================
function wireEvents() {
  for (const tab of document.querySelectorAll(".nav-tab")) {
    tab.addEventListener("click", () => switchView(tab.dataset.view));
  }
  for (const btn of document.querySelectorAll(".mode-btn")) {
    btn.addEventListener("click", () => switchStudioMode(btn.dataset.mode));
  }
  for (const btn of document.querySelectorAll(".theme-btn")) {
    btn.addEventListener("click", () => applyTheme(btn.dataset.theme));
  }

  $("project-select").addEventListener("change", (e) => {
    if (e.target.value) selectProject(Number(e.target.value));
  });
  $("btn-new-project").addEventListener("click", () => openDialog("dlg-new-project"));
  $("btn-empty-new-project").addEventListener("click", () => openDialog("dlg-new-project"));
  $("btn-open-settings").addEventListener("click", () => {
    if (state.llmConfig) fillSettingsForm(state.llmConfig);
    openDialog("dlg-settings");
  });
  $("btn-empty-settings").addEventListener("click", () => openDialog("dlg-settings"));
  $("btn-open-export").addEventListener("click", () => openDialog("dlg-export"));

  $("btn-test-llm").addEventListener("click", testLLMConnection);
  $("btn-save-llm").addEventListener("click", saveLLMSettings);

  $("btn-confirm-new-project").addEventListener("click", async () => {
    const title = $("np-title").value.trim();
    if (!title) return showToast("Vui lòng nhập tên tiểu thuyết.", "error");
    try {
      const p = await api.post("/api/projects", {
        title,
        genre: $("np-genre").value.trim() || "Fantasy",
        reference_author: $("np-author").value.trim() || "Brandon Sanderson",
        core_idea: $("np-idea").value.trim(),
      });
      $("np-title").value = "";
      $("np-idea").value = "";
      closeDialog("dlg-new-project");
      await loadProjects(p.id);
      switchView("bible");
      showToast(`Đã tạo dự án "${p.title}"!`, "ok");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  $("btn-add-chapter").addEventListener("click", addNewChapter);
  $("btn-delete-chapter").addEventListener("click", deleteActiveChapter);
  $("btn-save-chapter").addEventListener("click", () => saveActiveChapter(false));
  $("btn-switch-to-edit").addEventListener("click", () => switchStudioMode("edit"));
  $("btn-toggle-read-source").addEventListener("click", () => {
    state.readSource = state.readSource === "edited_content" ? "content" : "edited_content";
    renderReadPane();
  });
  $("edit-target-select").addEventListener("change", (e) => {
    state.editTarget = e.target.value;
    loadEditPane();
  });

  const markDirty = () => {
    state.editDirty = true;
    $("edit-save-status").textContent = "Chưa lưu...";
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(() => saveActiveChapter(true), 1800);
  };
  $("chapter-editor").addEventListener("input", markDirty);
  $("active-ch-title").addEventListener("input", markDirty);
  $("active-ch-outline").addEventListener("input", markDirty);

  $("btn-plan-scenes").addEventListener("click", planScenesAI);
  $("btn-add-scene").addEventListener("click", addManualScene);
  $("btn-compile-scenes").addEventListener("click", compileScenesToChapter);

  $("proofread-mode").addEventListener("change", (e) => {
    $("proofread-custom").classList.toggle("hidden", e.target.value !== "custom");
  });
  $("btn-run-proofread").addEventListener("click", runProofread);
  $("btn-stop-proofread").addEventListener("click", () => state.editAbort?.abort());
  $("btn-apply-proofread").addEventListener("click", applyProofreadResult);
  $("btn-toggle-diff").addEventListener("click", () => {
    state.showDiff = !state.showDiff;
    $("proofread-output").classList.toggle("hidden", state.showDiff);
    $("proofread-diff").classList.toggle("hidden", !state.showDiff);
    $("btn-toggle-diff").textContent = state.showDiff ? "Xem văn bản sửa" : "So sánh Diff";
    if (state.showDiff) renderLineDiff($("proofread-diff"), $("proofread-input").value, $("proofread-output").value);
  });

  $("btn-refresh-context").addEventListener("click", refreshContextPreview);
  $("btn-preview-prompt").addEventListener("click", () => {
    if (!state.lastContextPreview) return showToast("Hãy chọn một cảnh trước để xem prompt.", "info");
    $("preview-system-text").textContent = state.lastContextPreview.system_prompt || "";
    $("preview-user-text").textContent = state.lastContextPreview.user_prompt || "";
    openDialog("dlg-prompt-preview");
  });
  $("btn-run-quality").addEventListener("click", runQualityCheck);
  $("btn-extract-memory").addEventListener("click", extractMemoryFlow);
  $("btn-commit-memory").addEventListener("click", commitMemoryFlow);

  // Memory Vault
  $("btn-save-world-state").addEventListener("click", saveWorldStateAndArc);
  $("btn-add-char-state").addEventListener("click", () => {
    state.worldState.character_states = [...(state.worldState.character_states || []), { name: "", location: "", status: "", inventory: "", goal: "" }];
    renderWorldStateCharRows();
  });
  $("btn-add-thread").addEventListener("click", () => {
    state.worldState.active_threads = [...(state.worldState.active_threads || []), { title: "", status: "open", notes: "" }];
    renderWorldStateThreadRows();
  });
  $("btn-memory-search").addEventListener("click", runMemorySearch);
  $("memory-search-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); runMemorySearch(); }
  });
  $("btn-add-fact").addEventListener("click", async () => {
    if (!state.activeProject) return;
    const text = prompt("Nhập sự thật canon cần ghi nhớ lâu dài:");
    if (!text || !text.trim()) return;
    const chNo = state.activeChapter?.chapter_number || 0;
    const created = await api.post(`/api/projects/${state.activeProject.id}/facts`, {
      chapter_number: chNo,
      fact_type: "canon",
      content: text.trim(),
    });
    state.facts.unshift(created);
    renderFactsList();
    showToast("Đã thêm vào kho ký ức FTS5.", "ok");
  });

  // Story Bible
  $("btn-save-bible-meta").addEventListener("click", saveBibleMeta);
  $("btn-add-char").addEventListener("click", async () => {
    if (!state.activeProject) return;
    const created = await api.post(`/api/projects/${state.activeProject.id}/characters`, { name: "Nhân vật mới" });
    state.characters.push(created);
    renderBibleChars();
  });
  $("btn-add-rule").addEventListener("click", async () => {
    if (!state.activeProject) return;
    const created = await api.post(`/api/projects/${state.activeProject.id}/world-rules`, { title: "Quy tắc mới" });
    state.worldRules.push(created);
    renderBibleRules();
  });
  $("btn-gen-plot").addEventListener("click", (e) => runWorldbuildingStep("plot", e.currentTarget));
  $("btn-gen-chars").addEventListener("click", (e) => runWorldbuildingStep("characters", e.currentTarget));
  $("btn-gen-rules").addEventListener("click", (e) => runWorldbuildingStep("world_rules", e.currentTarget));
  $("btn-gen-outline").addEventListener("click", (e) => runWorldbuildingStep("outline", e.currentTarget));

  // Rules & Export
  $("btn-save-rule-file").addEventListener("click", saveActiveRuleFile);
  $("btn-export-full").addEventListener("click", () => runExport("full"));
  $("btn-export-chapter").addEventListener("click", () => runExport("chapter"));
  $("btn-export-bible").addEventListener("click", () => runExport("bible"));
}

async function init() {
  setupDialogs();
  applyTheme(getStoredTheme());
  wireEvents();
  await loadLLMPresetsAndConfig();
  await loadProjects();
}

init();
