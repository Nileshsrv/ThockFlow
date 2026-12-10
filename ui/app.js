const AMBIENT_COLORS = {
  none: "#38bdf8",
  rain: "#38bdf8",
  ocean: "#2dd4bf",
  fire: "#f97316",
};

const state = {
  catalog: [],
  config: {
    enabled: true,
    active_switch: "boba_u4t",
    master_volume: 0.78,
    spatial_enabled: true,
    spatial_width: 0.85,
    play_keyup: true,
    per_app_enabled: true,
    ambient_track: "none",
    ambient_volume: 0.30,
    wpm_widget_enabled: true,
    mute_on_lock: true,
    start_with_windows: false,
    global_hotkey: "Ctrl+Alt+T",
    onboarding_done: true,
    app_rules: [
      { id: "rule_vscode", enabled: true, match_type: "exe", match: "code.exe", label: "VS Code", switch_id: "holy_panda" },
      { id: "rule_word", enabled: true, match_type: "exe", match: "winword.exe", label: "Microsoft Word", switch_id: "boba_u4t" },
      { id: "rule_zoom", enabled: true, match_type: "exe", match: "zoom.exe", label: "Zoom", switch_id: "__SILENCE__" },
      { id: "rule_meet", enabled: true, match_type: "title_contains", match: "google meet", label: "Google Meet (Browser)", switch_id: "__SILENCE__" },
    ],
  },
  filterCat: "All",
  search: "",
  matchedRuleId: null,
};

// The bridge object can exist before its methods are attached; require a real method.
const hasBackend = () =>
  Boolean(window.pywebview && window.pywebview.api && typeof window.pywebview.api.get_initial_state === "function");

async function apiCall(method, ...args) {
  if (!hasBackend() || typeof window.pywebview.api[method] !== "function") return null;
  return window.pywebview.api[method](...args);
}

// Coalescing sender for high-frequency controls (sliders). Each pywebview call runs on its own
// Python thread and the backend writes config to disk, so firing one call per `input` event
// floods the bridge and could even persist values out of order. This keeps at most one call
// in flight per key and always sends the latest value, so the final value always wins.
function createCoalescedConfigSender(key) {
  let latest;
  let dirty = false;
  let inFlight = false;
  return (value) => {
    latest = value;
    dirty = true;
    if (inFlight) return;
    inFlight = true;
    (async () => {
      try {
        while (dirty) {
          dirty = false;
          try {
            await apiCall("set_config", { [key]: latest });
          } catch (err) {
            console.error(`set_config(${key}) failed`, err);
          }
        }
      } finally {
        inFlight = false;
      }
    })();
  };
}

function updateAmbientTint() {
  const sw = state.catalog.find((s) => s.id === state.config.active_switch);
  const c1 = sw ? sw.color : "#8b5cf6";
  const c2 = AMBIENT_COLORS[state.config.ambient_track] || "#38bdf8";
  document.documentElement.style.setProperty("--accent-1", c1);
  document.documentElement.style.setProperty("--accent-2", c2);
}

function renderSidebar() {
  const sw = state.catalog.find((s) => s.id === state.config.active_switch) || state.catalog[0];
  if (!sw) return;
  document.getElementById("sidebar-switch-name").textContent = sw.name;
  document.getElementById("sidebar-switch-cat").textContent = sw.category;
  document.getElementById("sidebar-switch-tone").textContent =
    sw.brightness < 26 ? "Deep · Warm" : sw.brightness < 55 ? "Balanced · Creamy" : "Crisp · Bright";
  document.getElementById("sidebar-switch-desc").textContent = sw.description;
  document.getElementById("sidebar-tone-marker").style.left = `${sw.brightness}%`;

  const ambNames = { none: "Off", rain: "Rain", ocean: "Ocean", fire: "Fire" };
  document.getElementById("ambience-status").textContent = ambNames[state.config.ambient_track] || "Off";
  document.querySelectorAll(".amb-pill").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.amb === state.config.ambient_track);
  });
  updateAmbientTint();
}

function renderSwitchGrid() {
  const grid = document.getElementById("switch-grid");
  const q = state.search.trim().toLowerCase();
  const items = state.catalog.filter((sw) => {
    const catOk = state.filterCat === "All" || sw.category === state.filterCat;
    const qOk = !q || sw.name.toLowerCase().includes(q) || sw.category.toLowerCase().includes(q);
    return catOk && qOk;
  });

  grid.innerHTML = items
    .map((sw) => {
      const selected = sw.id === state.config.active_switch ? "selected" : "";
      return `
        <div class="switch-card ${selected}" role="option" tabindex="0" aria-selected="${Boolean(selected)}" data-id="${sw.id}" style="--sw-color: ${sw.color}">
          <div class="sw-top">
            <span class="sw-cat">${sw.category}</span>
            <span class="sw-num">#${String(sw.index).padStart(2, "0")}</span>
          </div>
          <div class="sw-name" title="${sw.name}">${sw.name}</div>
          <div class="sw-bar-wrap">
            <div class="sw-bar-fill" style="width: ${Math.max(8, sw.brightness)}%"></div>
          </div>
        </div>
      `;
    })
    .join("");

  const selectSwitch = async (id) => {
    state.config.active_switch = id;
    grid.querySelectorAll(".switch-card").forEach((c) => {
      const isSel = c.dataset.id === id;
      c.classList.toggle("selected", isSel);
      c.setAttribute("aria-selected", String(isSel));
    });
    renderSidebar();
    await apiCall("set_config", { active_switch: id });
    await apiCall("preview_switch", id);
  };

  grid.querySelectorAll(".switch-card").forEach((card) => {
    card.addEventListener("click", () => selectSwitch(card.dataset.id));
    card.addEventListener("mouseenter", () => apiCall("preload_switch", card.dataset.id));
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        selectSwitch(card.dataset.id);
      }
    });
  });
}

function buildSwitchSelectOptions(selectedId) {
  const silenceOpt = `<option value="__SILENCE__" ${selectedId === "__SILENCE__" ? "selected" : ""}>Silence (Auto-Mute)</option>`;
  const opts = state.catalog
    .map((sw) => `<option value="${sw.id}" ${sw.id === selectedId ? "selected" : ""}>${sw.name} (${sw.category})</option>`)
    .join("");
  return silenceOpt + opts;
}

function renderRules() {
  const list = document.getElementById("rules-list");
  const rules = state.config.app_rules || [];
  list.innerHTML = rules
    .map((r, idx) => {
      const isMatch = state.matchedRuleId && state.matchedRuleId === r.id ? "matching" : "";
      return `
      <div class="rule-row ${isMatch}" data-idx="${idx}" data-rule-id="${r.id}">
        <input type="checkbox" class="rule-enable" ${r.enabled !== false ? "checked" : ""} aria-label="Enable rule ${r.label}" />
        <div class="rule-info">
          <div class="rule-title">${r.label || r.match}</div>
          <div class="rule-match">${r.match_type || "exe"}: ${r.match}</div>
        </div>
        <select class="rule-select" aria-label="Switch for ${r.label}">${buildSwitchSelectOptions(r.switch_id)}</select>
        <div class="rule-actions">
          <button class="btn-mini btn-up" title="Move up" aria-label="Move rule up">&#9650;</button>
          <button class="btn-mini btn-down" title="Move down" aria-label="Move rule down">&#9660;</button>
        </div>
        <button class="btn-del" title="Remove rule" aria-label="Remove rule">&times;</button>
      </div>
    `;
    })
    .join("");

  list.querySelectorAll(".rule-row").forEach((row) => {
    const idx = Number(row.dataset.idx);
    row.querySelector(".rule-enable").addEventListener("change", async (e) => {
      state.config.app_rules[idx].enabled = e.target.checked;
      await apiCall("save_app_rules", state.config.app_rules);
    });
    row.querySelector(".rule-select").addEventListener("change", async (e) => {
      state.config.app_rules[idx].switch_id = e.target.value;
      await apiCall("save_app_rules", state.config.app_rules);
    });
    row.querySelector(".btn-up").addEventListener("click", async () => {
      if (idx <= 0) return;
      const [item] = state.config.app_rules.splice(idx, 1);
      state.config.app_rules.splice(idx - 1, 0, item);
      renderRules();
      await apiCall("save_app_rules", state.config.app_rules);
    });
    row.querySelector(".btn-down").addEventListener("click", async () => {
      if (idx >= state.config.app_rules.length - 1) return;
      const [item] = state.config.app_rules.splice(idx, 1);
      state.config.app_rules.splice(idx + 1, 0, item);
      renderRules();
      await apiCall("save_app_rules", state.config.app_rules);
    });
    row.querySelector(".btn-del").addEventListener("click", async () => {
      state.config.app_rules.splice(idx, 1);
      renderRules();
      await apiCall("save_app_rules", state.config.app_rules);
    });
  });

  const newSelect = document.getElementById("new-rule-switch");
  if (newSelect) newSelect.innerHTML = buildSwitchSelectOptions("boba_u4t");
}

function syncControlsFromConfig() {
  const c = state.config;
  document.getElementById("toggle-master").checked = !!c.enabled;
  document.getElementById("master-status-label").textContent = c.enabled ? "Active" : "Muted";
  document.getElementById("toggle-wpm-widget").checked = !!c.wpm_widget_enabled;
  document.getElementById("toggle-spatial").checked = !!c.spatial_enabled;
  document.getElementById("toggle-keyup").checked = !!c.play_keyup;
  document.getElementById("toggle-per-app").checked = !!c.per_app_enabled;
  document.getElementById("toggle-mute-lock").checked = !!c.mute_on_lock;
  document.getElementById("toggle-autostart").checked = !!c.start_with_windows;
  document.getElementById("select-hotkey").value = c.global_hotkey || "Ctrl+Alt+T";

  const mv = Math.round((c.master_volume ?? 0.78) * 100);
  document.getElementById("slider-master-vol").value = mv;
  document.getElementById("val-master-vol").textContent = `${mv}%`;

  const sw = Math.round((c.spatial_width ?? 0.85) * 100);
  document.getElementById("slider-spatial-width").value = sw;
  document.getElementById("val-spatial-width").textContent = `${sw}%`;

  const av = Math.round((c.ambient_volume ?? 0.30) * 100);
  document.getElementById("slider-amb-vol").value = av;
  document.getElementById("val-amb-vol").textContent = `${av}%`;
}

function updateAudioBanner(diag) {
  const banner = document.getElementById("audio-error-banner");
  if (!diag || diag.mixer_ready !== false) {
    banner.classList.add("hidden");
  } else {
    document.getElementById("audio-error-msg").textContent = `Audio output unavailable: ${diag.init_error || "No device"}`;
    banner.classList.remove("hidden");
  }
}

function wireEvents() {
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", async () => {
      document.querySelectorAll(".nav-tab").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      document.querySelectorAll(".tab-view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "stats" && hasBackend()) {
        refreshStats(true).catch((err) => console.error("stats refresh failed", err));
      }
      if (btn.dataset.tab === "apps" && hasBackend()) {
        const apps = await apiCall("get_running_apps");
        if (apps) {
          const picker = document.getElementById("running-apps-picker");
          picker.innerHTML = `<option value="">Pick running app…</option>` +
            apps.map((a) => `<option value="${a.exe}" data-title="${a.title}">${a.exe} — ${a.title}</option>`).join("");
        }
      }
    });
  });

  document.getElementById("running-apps-picker").addEventListener("change", (e) => {
    const exe = e.target.value;
    if (!exe) return;
    document.getElementById("new-rule-type").value = "exe";
    document.getElementById("new-rule-exe").value = exe;
    document.getElementById("new-rule-label").value = exe.replace(/\.exe$/i, "");
  });

  document.querySelectorAll("#category-filters .filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#category-filters .filter-pill").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.filterCat = btn.dataset.cat;
      renderSwitchGrid();
    });
  });

  document.getElementById("switch-search").addEventListener("input", (e) => {
    state.search = e.target.value;
    renderSwitchGrid();
  });

  document.getElementById("toggle-master").addEventListener("change", async (e) => {
    state.config.enabled = e.target.checked;
    document.getElementById("master-status-label").textContent = e.target.checked ? "Active" : "Muted";
    await apiCall("set_config", { enabled: e.target.checked });
  });

  document.getElementById("toggle-wpm-widget").addEventListener("change", async (e) => {
    state.config.wpm_widget_enabled = e.target.checked;
    await apiCall("set_config", { wpm_widget_enabled: e.target.checked });
  });

  document.getElementById("toggle-spatial").addEventListener("change", async (e) => {
    state.config.spatial_enabled = e.target.checked;
    await apiCall("set_config", { spatial_enabled: e.target.checked });
  });

  document.getElementById("toggle-keyup").addEventListener("change", async (e) => {
    state.config.play_keyup = e.target.checked;
    await apiCall("set_config", { play_keyup: e.target.checked });
  });

  document.getElementById("toggle-mute-lock").addEventListener("change", async (e) => {
    state.config.mute_on_lock = e.target.checked;
    await apiCall("set_config", { mute_on_lock: e.target.checked });
  });

  document.getElementById("toggle-autostart").addEventListener("change", async (e) => {
    state.config.start_with_windows = e.target.checked;
    await apiCall("set_config", { start_with_windows: e.target.checked });
  });

  document.getElementById("select-hotkey").addEventListener("change", async (e) => {
    state.config.global_hotkey = e.target.value;
    await apiCall("set_config", { global_hotkey: e.target.value });
  });

  const sendMasterVol = createCoalescedConfigSender("master_volume");
  document.getElementById("slider-master-vol").addEventListener("input", (e) => {
    const val = Number(e.target.value) / 100;
    document.getElementById("val-master-vol").textContent = `${e.target.value}%`;
    state.config.master_volume = val;
    sendMasterVol(val);
  });

  const sendSpatialWidth = createCoalescedConfigSender("spatial_width");
  document.getElementById("slider-spatial-width").addEventListener("input", (e) => {
    const val = Number(e.target.value) / 100;
    document.getElementById("val-spatial-width").textContent = `${e.target.value}%`;
    state.config.spatial_width = val;
    sendSpatialWidth(val);
  });

  document.querySelectorAll(".amb-pill").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.config.ambient_track = btn.dataset.amb;
      renderSidebar();
      await apiCall("set_config", { ambient_track: btn.dataset.amb });
    });
  });

  const sendAmbVol = createCoalescedConfigSender("ambient_volume");
  document.getElementById("slider-amb-vol").addEventListener("input", (e) => {
    const val = Number(e.target.value) / 100;
    document.getElementById("val-amb-vol").textContent = `${e.target.value}%`;
    state.config.ambient_volume = val;
    sendAmbVol(val);
  });

  document.getElementById("toggle-per-app").addEventListener("change", async (e) => {
    state.config.per_app_enabled = e.target.checked;
    await apiCall("set_config", { per_app_enabled: e.target.checked });
  });

  document.getElementById("btn-add-rule").addEventListener("click", async () => {
    const matchType = document.getElementById("new-rule-type").value;
    const exe = document.getElementById("new-rule-exe").value.trim();
    const label = document.getElementById("new-rule-label").value.trim() || exe;
    const sw = document.getElementById("new-rule-switch").value;
    if (!exe) return;
    state.config.app_rules.unshift({
      id: `rule_${Date.now()}`,
      enabled: true,
      match_type: matchType,
      match: exe,
      label,
      switch_id: sw,
    });
    document.getElementById("new-rule-exe").value = "";
    document.getElementById("new-rule-label").value = "";
    renderRules();
    await apiCall("save_app_rules", state.config.app_rules);
  });

  // Two-step confirm (no native dialog): first click arms, second click within 4s erases
  const resetBtn = document.getElementById("btn-reset-stats");
  let resetArmedTimer = null;
  resetBtn.addEventListener("click", async () => {
    if (!resetArmedTimer) {
      resetBtn.textContent = "Click again to erase";
      resetArmedTimer = setTimeout(() => {
        resetArmedTimer = null;
        resetBtn.textContent = "Reset Stats";
      }, 4000);
      return;
    }
    clearTimeout(resetArmedTimer);
    resetArmedTimer = null;
    resetBtn.textContent = "Reset Stats";
    lastWeekKey = "";
    renderStats(await apiCall("reset_typing_stats"));
  });

  document.getElementById("btn-reset-pill-pos").addEventListener("click", () => apiCall("reset_wpm_pill_position"));

  document.getElementById("btn-audition").addEventListener("click", () => apiCall("preview_switch", state.config.active_switch));
  document.getElementById("btn-retry-audio").addEventListener("click", async () => updateAudioBanner(await apiCall("retry_audio_init")));

  document.getElementById("btn-open-about").addEventListener("click", () => document.getElementById("about-modal").classList.remove("hidden"));
  document.getElementById("btn-close-about").addEventListener("click", () => document.getElementById("about-modal").classList.add("hidden"));
  document.getElementById("btn-finish-onboarding").addEventListener("click", async () => {
    document.getElementById("onboarding-modal").classList.add("hidden");
    state.config.onboarding_done = true;
    await apiCall("set_config", { onboarding_done: true });
  });
}

// ---------- Typing Stats tab ----------
const STATS_REFRESH_MS = 1000;
let lastStatsFetch = 0;
let lastWeekKey = "";
let statsFetchInFlight = false;

const fmtInt = (n) => Number(n || 0).toLocaleString();
const fmtWpm = (v) => (v === null || v === undefined || v <= 0 ? "—" : String(v));

function fmtDuration(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
  if (m > 0) return `${m}m ${String(r).padStart(2, "0")}s`;
  return `${r}s`;
}

function dayLabel(iso, isToday) {
  if (isToday) return "Today";
  const [y, mo, d] = iso.split("-").map(Number);
  return new Date(y, mo - 1, d).toLocaleDateString(undefined, { weekday: "short" });
}

function dayLong(iso) {
  const [y, mo, d] = iso.split("-").map(Number);
  return new Date(y, mo - 1, d).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
}

function setText(id, text) {
  const el = document.getElementById(id);
  if (el && el.textContent !== text) el.textContent = text;
}

function renderStatBlock(prefix, b) {
  setText(`st-${prefix}-avg`, fmtWpm(b.avg_wpm));
  setText(`st-${prefix}-peak`, fmtWpm(b.peak_wpm));
  setText(`st-${prefix}-keys`, fmtInt(b.keys));
  setText(`st-${prefix}-chars`, `${fmtInt(b.chars)} characters`);
  setText(`st-${prefix}-time`, fmtDuration(b.active_sec));
}

function renderWeekChart(days) {
  // Rebuild bars only when the data changes, so hover/focus isn't interrupted every second
  const key = JSON.stringify(days.map((d) => [d.date, d.avg_wpm, d.peak_wpm, d.keys]));
  if (key === lastWeekKey) return;
  lastWeekKey = key;

  const chart = document.getElementById("week-chart");
  const labels = document.getElementById("week-labels");
  const table = document.getElementById("week-table");
  const maxAvg = Math.max(1, ...days.map((d) => d.avg_wpm || 0));
  // Direct-label only today's bar and the best day (selective labels, not a number on every bar)
  const best = days.reduce((a, d) => ((d.avg_wpm || 0) > (a ? a.avg_wpm || 0 : 0) ? d : a), null);

  chart.innerHTML = days
    .map((d, i) => {
      const has = (d.avg_wpm || 0) > 0;
      const pct = has ? Math.max(3, (d.avg_wpm / maxAvg) * 100) : 0;
      const showVal = has && (d.is_today || d === best);
      const aria = has
        ? `${dayLong(d.date)}: average ${d.avg_wpm} WPM, peak ${d.peak_wpm || "—"} WPM, ${fmtInt(d.keys)} keys`
        : `${dayLong(d.date)}: no typing recorded`;
      return `<div class="week-col" tabindex="0" data-i="${i}" aria-label="${aria}">
        <div class="week-bar ${has ? "" : "empty"}" style="height:${pct.toFixed(1)}%">${showVal ? `<span class="week-val">${d.avg_wpm}</span>` : ""}</div>
      </div>`;
    })
    .join("");

  labels.innerHTML = days
    .map((d) => `<span class="${d.is_today ? "today" : ""}">${dayLabel(d.date, d.is_today)}</span>`)
    .join("");

  table.innerHTML =
    "<tr><th>Day</th><th>Average WPM</th><th>Peak WPM</th><th>Keys</th></tr>" +
    days
      .map((d) => `<tr><td>${dayLong(d.date)}</td><td>${fmtWpm(d.avg_wpm)}</td><td>${fmtWpm(d.peak_wpm)}</td><td>${fmtInt(d.keys)}</td></tr>`)
      .join("");

  const tip = document.getElementById("week-tooltip");
  const card = chart.closest(".stats-card");
  const showTip = (col) => {
    const d = days[Number(col.dataset.i)];
    if (!d) return;
    tip.innerHTML = (d.avg_wpm || 0) > 0
      ? `<strong>${dayLong(d.date)}</strong><br>Average ${d.avg_wpm} WPM · Peak ${d.peak_wpm || "—"} WPM<br>${fmtInt(d.keys)} keys · ${fmtDuration(d.active_sec)} typing`
      : `<strong>${dayLong(d.date)}</strong><br>${d.keys > 0 ? `${fmtInt(d.keys)} keys · not enough typing for an average` : "No typing recorded"}`;
    const c = card.getBoundingClientRect();
    const r = col.getBoundingClientRect();
    tip.classList.remove("hidden");
    // Keep the tooltip inside the card horizontally
    const half = tip.offsetWidth / 2;
    const x = Math.min(c.width - half - 6, Math.max(half + 6, r.left - c.left + r.width / 2));
    tip.style.left = `${x}px`;
    // Sit just above the bar (or the baseline for empty days)
    const bar = col.querySelector(".week-bar").getBoundingClientRect();
    tip.style.top = `${Math.max(tip.offsetHeight + 4, bar.top - c.top - 6)}px`;
  };
  const hideTip = () => tip.classList.add("hidden");
  chart.querySelectorAll(".week-col").forEach((col) => {
    col.addEventListener("mouseenter", () => showTip(col));
    col.addEventListener("focus", () => showTip(col));
    col.addEventListener("mouseleave", hideTip);
    col.addEventListener("blur", hideTip);
  });
}

function renderStats(snap) {
  if (!snap) return;
  renderStatBlock("session", snap.session);
  renderStatBlock("today", snap.today);
  if (snap.session.started_at) {
    const t = new Date(snap.session.started_at * 1000);
    setText("stats-session-sub", `Since ${t.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`);
  }
  const at = snap.all_time || {};
  const since = at.since ? ` since ${dayLong(at.since)}` : "";
  setText("stats-alltime", `All time${since}: ${fmtInt(at.keys)} keys · best ${fmtWpm(at.peak_wpm)} WPM`);
  renderWeekChart(snap.days || []);
}

const statsTabActive = () => document.getElementById("tab-stats").classList.contains("active");

async function refreshStats(force = false) {
  if (statsFetchInFlight) return;
  if (!force && Date.now() - lastStatsFetch < STATS_REFRESH_MS) return;
  statsFetchInFlight = true;
  try {
    renderStats(await apiCall("get_typing_stats"));
    lastStatsFetch = Date.now();
  } finally {
    statsFetchInFlight = false;
  }
}

let lastKeyTs = 0;
let miniKeyMap = null;
function getMiniKeys(label) {
  // Built once: the mini keyboard is static markup, no need to re-query it on every keystroke
  if (!miniKeyMap) {
    miniKeyMap = new Map();
    document.querySelectorAll("#mini-keyboard span").forEach((el) => {
      const k = el.textContent;
      if (!miniKeyMap.has(k)) miniKeyMap.set(k, []);
      miniKeyMap.get(k).push(el);
    });
  }
  return miniKeyMap.get(label) || [];
}

const POLL_MS = 200;
const POLL_HIDDEN_MS = 1000;
let pollingStarted = false;
function startStatusPolling() {
  if (pollingStarted) return;
  pollingStarted = true;
  // Self-scheduling loop instead of setInterval: the next poll is only queued after the
  // previous one finishes, so slow backend moments (startup, audio reinit) can't pile up
  // dozens of overlapping bridge calls. While the window is hidden in the tray, nothing is
  // visible, so poll rarely instead of 5x/second forever.
  const tick = async () => {
    try {
      if (!document.hidden) await pollStatusOnce();
    } catch (err) {
      console.error("status poll failed", err);
    } finally {
      setTimeout(tick, document.hidden ? POLL_HIDDEN_MS : POLL_MS);
    }
  };
  tick();
}

async function pollStatusOnce() {
  {
    const st = await apiCall("get_live_status");
    if (!st) return;

    document.getElementById("header-wpm").textContent = st.wpm ?? 0;
    document.getElementById("toggle-master").checked = !!st.enabled;
    document.getElementById("toggle-wpm-widget").checked = !!st.wpm_widget_enabled;
    document.getElementById("master-status-label").textContent = st.enabled ? "Active" : "Muted";

    const appLabel = st.matched_rule
      ? `${st.matched_rule} · ${st.muted ? "Auto-Muted" : "Custom Profile"}`
      : st.active_exe
      ? `${st.active_exe} · Default`
      : "Global Keyboard Hook Active";
    document.getElementById("active-app-badge").textContent = appLabel;

    const swObj = state.catalog.find((s) => s.id === st.resolved_switch);
    const swName = st.resolved_switch === "__SILENCE__" ? "Muted (Call)" : swObj ? swObj.name : st.resolved_switch;
    document.getElementById("strip-app").textContent = `App: ${st.active_exe || "Desktop"}`;
    document.getElementById("strip-switch").textContent = `Switch: ${swName}`;
    document.getElementById("strip-stats").textContent = `${st.cpm ?? 0} CPM · ${st.total_keys ?? 0} keys`;
    if (st.diagnostics) {
      updateAudioBanner(st.diagnostics);
      const lat = st.diagnostics.last_latency_ms || st.diagnostics.buffer_ms || 5.8;
      document.getElementById("strip-latency").textContent = `Audio: ~${lat} ms`;
    }

    if (state.matchedRuleId !== st.matched_rule_id) {
      state.matchedRuleId = st.matched_rule_id;
      document.querySelectorAll(".rule-row").forEach((r) => {
        r.classList.toggle("matching", r.dataset.ruleId === state.matchedRuleId);
      });
    }

    if (statsTabActive()) await refreshStats();

    if (st.last_key && st.last_key.ts !== lastKeyTs) {
      lastKeyTs = st.last_key.ts;
      const panPct = ((st.last_key.pan * (state.config.spatial_width ?? 0.85) + 1) / 2) * 100;
      document.getElementById("pan-dot").style.left = `${Math.max(4, Math.min(96, panPct))}%`;
      getMiniKeys(st.last_key.label).forEach((el) => {
        el.classList.add("lit");
        setTimeout(() => el.classList.remove("lit"), 130);
      });
    }
  }
}

// init() can be triggered by both `pywebviewready` and the DOMContentLoaded fallback.
// On a cold first launch the bridge is slow, so both used to fire and run init twice:
// every listener was attached twice (one "Add rule" click added two rules, one delete removed
// two) and two status-polling loops ran. These flags make each phase run exactly once.
let eventsWired = false;
let backendInitStarted = false;
let previewInitStarted = false;

async function init() {
  if (!eventsWired) {
    eventsWired = true;
    wireEvents();
  }
  if (hasBackend()) {
    if (backendInitStarted) return;
    backendInitStarted = true;
    let initData = null;
    try {
      initData = await apiCall("get_initial_state");
    } catch (err) {
      // Still render with defaults and keep polling rather than leaving a blank, dead window
      console.error("get_initial_state failed", err);
    }
    if (initData) {
      state.catalog = initData.catalog || [];
      state.config = { ...state.config, ...(initData.config || {}) };
      updateAudioBanner(initData.diagnostics);
      if (!initData.hotkey_ok) {
        document.getElementById("hotkey-status-note").textContent = "Shortcut in use by another app — choose another";
      }
      if (!state.config.onboarding_done) {
        document.getElementById("onboarding-modal").classList.remove("hidden");
      }
    }
    startStatusPolling();
  } else if (window.pywebview) {
    // Running inside the app but the bridge isn't ready yet: `pywebviewready` will call init again.
    return;
  } else {
    // Plain-browser preview (no pywebview at all)
    if (previewInitStarted) return;
    previewInitStarted = true;
    let catalog = [];
    try {
      const resp = await fetch("../assets/switches_catalog.json");
      catalog = await resp.json();
    } catch {
      catalog = [];
    }
    if (backendInitStarted) return; // real backend took over while we were fetching
    state.catalog = catalog;
  }
  syncControlsFromConfig();
  renderSwitchGrid();
  renderSidebar();
  renderRules();
}

window.addEventListener("pywebviewready", init);
document.addEventListener("DOMContentLoaded", () => {
  setTimeout(() => {
    if (!backendInitStarted) init();
  }, 120);
});
