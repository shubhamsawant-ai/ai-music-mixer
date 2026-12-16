const STEPS = [
  { id: "trend_scout", label: "Trend Scout" },
  { id: "spec_drafter", label: "Spec Draft" },
  { id: "pre_render_judge", label: "Pre-Judge" },
  { id: "hitl_approval_gate", label: "Pre-Approve" },
  { id: "render_audio", label: "Audio Render" },
  { id: "post_render_judge", label: "Post-Judge" },
  { id: "post_hitl_approval_gate", label: "Post-Approve" },
  { id: "finalize_release", label: "Finalize" },
];

let validVideoModes = [
  "psy_vortex",
  "radial",
  "cinematic",
  "neon_wave",
  "void_tunnel",
  "bass_quake",
  "eclipse_halo",
  "cyber_grid",
];
let validStyles = [];
let availableCovers = [];
let pendingCoverUploadTarget = null;
let studioCategories = [];
let activeJudgePlan = null;
let llmCatalog = null;
let activeThreadId = null;
let activeDetail = null;
let activeEventSource = null;

const $ = (id) => document.getElementById(id);

function escapeHtml(s) {
  return String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
}

function showToast(msg, durationMs = 3400) {
  const t = $("toast");
  if (!t) return;
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), durationMs);
}

async function readErrorMessage(res) {
  const raw = await res.text();
  try {
    const parsed = JSON.parse(raw);
    return parsed.detail || raw;
  } catch {
    return raw || `HTTP ${res.status}`;
  }
}

function populateModeSelects() {
  const opts = validVideoModes
    .map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`)
    .join("");
  if ($("specVideoMode")) $("specVideoMode").innerHTML = opts;
  if ($("vizModeSelect")) $("vizModeSelect").innerHTML = opts;
  if ($("ovVideoMode")) {
    $("ovVideoMode").innerHTML = `<option value="">Auto</option>` + opts;
  }
}

async function loadStudioOptions() {
  try {
    const res = await fetch("/api/options");
    if (!res.ok) return;
    const data = await res.json();
    if (Array.isArray(data.video_modes) && data.video_modes.length) {
      validVideoModes = data.video_modes;
      populateModeSelects();
    }
    if (Array.isArray(data.styles) && $("stylePresetsList")) {
      validStyles = data.styles;
      $("stylePresetsList").innerHTML = data.styles
        .map((s) => `<option value="${escapeHtml(s)}"></option>`)
        .join("");
    }
    if (Array.isArray(data.keys) && $("musicalKeysList")) {
      $("musicalKeysList").innerHTML = data.keys
        .map((k) => `<option value="${escapeHtml(k)}"></option>`)
        .join("");
    }
    if (Array.isArray(data.categories)) {
      studioCategories = data.categories;
      const catOpts = data.categories
        .map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.label)}</option>`)
        .join("");
      if ($("runCategory")) {
        $("runCategory").innerHTML = `<option value="">Auto-Detect</option>` + catOpts;
      }
      if ($("judgeCategorySelect")) {
        $("judgeCategorySelect").innerHTML = `<option value="">Auto Category</option>` + catOpts;
      }
    }
  } catch {
    populateModeSelects();
  }
}

function renderModelDropdownForProvider(providerId, selectedModel) {
  const modelSel = $("llmModelSelect");
  if (!modelSel) return;
  const prov = (llmCatalog?.providers || []).find((p) => p.id === providerId);
  let options = [];

  switch (providerId) {
    case "none":
      modelSel.innerHTML = `<option value="">Disabled (Offline)</option>`;
      modelSel.disabled = true;
      return;

    case "ollama": {
      modelSel.disabled = false;
      const installed = prov?.models || [];
      const recommended = prov?.recommended || [];
      options = installed.length
        ? installed.map((m) => ({ value: m, label: `${m} (installed)` }))
        : recommended.map((m) => ({ value: m, label: `${m} (pull via ollama)` }));
      break;
    }

    case "gemini": {
      modelSel.disabled = false;
      const cat = prov?.catalog || [];
      options = cat.map((item) => ({ value: item.id, label: item.label || item.id }));
      break;
    }

    default:
      modelSel.disabled = true;
      modelSel.innerHTML = "";
      return;
  }

  if (selectedModel && !options.some((o) => o.value === selectedModel)) {
    options.unshift({ value: selectedModel, label: selectedModel });
  }

  modelSel.innerHTML = options
    .map((o) => `<option value="${escapeHtml(o.value)}">${escapeHtml(o.label)}</option>`)
    .join("");
  if (selectedModel) {
    modelSel.value = selectedModel;
  }
}

function updateLlmDot() {
  const dot = $("llmDot");
  if (!dot || !llmCatalog) return;
  const active = llmCatalog.active || {};
  const prov = (llmCatalog.providers || []).find(
    (p) => p.id === active.provider,
  );
  if (active.provider === "none") {
    dot.className = "dot warn";
    dot.title = "Offline (No LLM)";
  } else if (prov?.reachable) {
    dot.className = "dot ok";
    dot.title = `${active.provider}: ${active.model} (online)`;
  } else {
    dot.className = "dot err";
    dot.title =
      active.provider === "ollama"
        ? "Ollama unreachable — run `ollama serve`"
        : "GEMINI_API_KEY missing in .env";
  }
}

async function loadLlmModels() {
  try {
    const res = await fetch("/api/llm/models");
    if (!res.ok) return;
    llmCatalog = await res.json();
    const active = llmCatalog.active || { provider: "none", model: "" };
    const provSel = $("llmProviderSelect");
    if (provSel) {
      provSel.value = ["ollama", "gemini", "none"].includes(active.provider)
        ? active.provider
        : "none";
    }
    renderModelDropdownForProvider(provSel?.value || "none", active.model);
    updateLlmDot();
  } catch {}
}

async function applyLlmSelection(provider, model) {
  try {
    const res = await fetch("/api/llm/select", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider, model: model || "" }),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const data = await res.json();
    if (data.options) llmCatalog = data.options;
    if ($("llmProviderSelect")) $("llmProviderSelect").value = data.provider;
    renderModelDropdownForProvider(data.provider, data.model);
    updateLlmDot();
    if (data.warning) {
      showToast(data.warning, 5500);
    } else {
      showToast(
        data.provider === "none"
          ? "Switched AI to Offline mode"
          : `Active AI: ${data.provider} (${data.model})`,
      );
    }
  } catch (err) {
    showToast(`Model switch failed: ${err.message}`, 5500);
    await loadLlmModels();
  }
}

function getActiveInterruptType(detail) {
  const intr = (detail?.interrupts || [])[0];
  return intr?.type || null;
}

function renderHookChips(containerId, targetTextareaId, hooks) {
  const box = $(containerId);
  if (!box) return;
  if (!hooks || !hooks.length) {
    box.innerHTML = "";
    return;
  }
  box.innerHTML = hooks
    .map(
      (h) =>
        `<button type="button" class="hook-chip">+ ${escapeHtml(h)}</button>`,
    )
    .join("");
  box.querySelectorAll(".hook-chip").forEach((btn, idx) => {
    btn.addEventListener("click", () => {
      const ta = $(targetTextareaId);
      if (!ta) return;
      const line = hooks[idx];
      ta.value = (ta.value.trim() ? ta.value.trim() + "\n" : "") + line + "\n";
      showToast("Added hook line to lyrics");
    });
  });
}

function collectLaunchOverrides() {
  const ov = {};
  if ($("ovTitle")?.value.trim()) ov.title = $("ovTitle").value.trim();
  if ($("ovStyle")?.value.trim()) ov.style = $("ovStyle").value.trim();
  if ($("ovBpm")?.value) ov.bpm = Number($("ovBpm").value);
  if ($("ovKey")?.value.trim()) ov.key = $("ovKey").value.trim();
  if ($("ovLang")?.value) ov.lang = $("ovLang").value;
  if ($("ovVoiceType")?.value) ov.voice_type = $("ovVoiceType").value;
  if ($("ovVideoMode")?.value) ov.video_mode = $("ovVideoMode").value;
  if ($("ovVoice")?.value.trim()) ov.voice = $("ovVoice").value.trim();
  if ($("ovPrompt")?.value.trim()) ov.prompt = $("ovPrompt").value.trim();
  if ($("ovLyrics")?.value.trim()) ov.lyrics_text = $("ovLyrics").value;
  const _ovCover = $("ovCoverPath")?.value.trim();
  if (_ovCover) ov.cover_path = _ovCover;
  const _ovDurRaw = $("ovDuration")?.value;
  if (_ovDurRaw !== undefined && String(_ovDurRaw).trim() !== '') {
    const _ovDur = Number(_ovDurRaw);
    if (Number.isFinite(_ovDur) && _ovDur >= 30 && _ovDur <= 300) ov.duration = Math.round(_ovDur);
  }
  return Object.keys(ov).length ? ov : null;
}

function collectSpecEditorValues() {
  const rawLufs = $("specTargetLufs")?.value;
  const parsedLufs = rawLufs !== "" && rawLufs != null ? Number(rawLufs) : NaN;
  const targetLufs = Number.isFinite(parsedLufs)
    ? Math.max(-24, Math.min(-5, parsedLufs))
    : (activeDetail?.state?.spec?.target_lufs ?? -8.0);

  return {
    title: $("specTitle").value.trim(),
    style: $("specStyle").value.trim(),
    bpm: Number($("specBpm").value) || 148,
    duration: Number($("specDuration")?.value) || activeDetail?.state?.spec?.duration || 135,
    key: $("specKey").value.trim() || "Eb minor",
    target_lufs: targetLufs,
    lang: $("specLang").value,
    voice_type: $("specVoiceType").value,
    video_mode: $("specVideoMode").value,
    cover_path: $("specCoverPath")?.value.trim() || null,
    voice: $("specVoice").value.trim(),
    prompt: $("specPrompt").value.trim(),
    lyrics_text: $("specLyrics").value,
  };
}

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    const aceDot = $("aceDot");
    aceDot.className = "dot " + (data.acestep_reachable ? "ok" : "warn");
    $("aceText").textContent = data.acestep_reachable
      ? "ACE-Step: online"
      : "ACE-Step: offline";
    $("threadCount").textContent = data.tracked_threads ?? 0;
  } catch {
    $("aceDot").className = "dot err";
    $("aceText").textContent = "API unreachable";
  }
}

async function loadRuns() {
  const res = await fetch("/api/runs");
  const runs = await res.json();
  const box = $("runList");
  if (!runs.length) {
    box.innerHTML =
      '<div style="color:var(--muted); font-size:12px;">No runs yet.</div>';
    return;
  }
  box.innerHTML = runs
    .map((r) => {
      const activeCls = r.thread_id === activeThreadId ? "active" : "";
      const scores = [
        r.pre_score != null ? `Pre:${r.pre_score}` : "",
        r.post_score != null ? `Post:${r.post_score}` : "",
      ]
        .filter(Boolean)
        .join(" · ");
      const lineage = r.parent_thread_id
        ? `<div class="lineage-pill">↳ from ${escapeHtml(r.parent_thread_id)}</div>`
        : "";
      return `
          <div class="run-item ${activeCls}" data-tid="${escapeHtml(r.thread_id)}">
            <div class="run-item-top">
              <div class="title">${escapeHtml(r.title || r.thread_id)}</div>
              <div class="run-item-actions">
                <button type="button" class="mini-regen-btn" data-regen-tid="${escapeHtml(r.thread_id)}" title="Open & Re-Generate">↻</button>
                <button type="button" class="mini-del-btn" data-del-tid="${escapeHtml(r.thread_id)}" data-del-slug="${escapeHtml(r.slug || "")}" title="Delete run">D</button>
              </div>
            </div>
            ${lineage}
            <div class="meta">
              <span class="badge ${escapeHtml(r.status)}">${escapeHtml(r.status)}</span>
              <span>${escapeHtml(scores || r.mode || "")}</span>
            </div>
          </div>`;
    })
    .join("");

  box.querySelectorAll(".run-item").forEach((el) => {
    el.addEventListener("click", () => selectRun(el.dataset.tid));
  });
  box.querySelectorAll(".mini-regen-btn").forEach((btn) => {
    btn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      await selectRun(btn.dataset.regenTid);
      $("specCard")?.scrollIntoView({ behavior: "smooth", block: "start" });
      showToast("Loaded for editing — tweak any field & click Re-Generate");
    });
  });

  box.querySelectorAll(".mini-del-btn").forEach((btn) => {
    btn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const tid = btn.dataset.delTid;
      const slug = btn.dataset.delSlug;
      const removeDir = Boolean($("deleteFromDir")?.checked);

      if (removeDir) {
        const targetLabel = slug ? `output/${slug}` : tid;
        const ok = window.confirm(
          `Remove '${tid}' AND permanently delete directory '${targetLabel}' from disk?`,
        );
        if (!ok) return;
      }

      btn.disabled = true;
      try {
        const url = `/api/runs/${encodeURIComponent(tid)}?delete_dir=${removeDir ? "true" : "false"}`;
        const res = await fetch(url, { method: "DELETE" });
        if (!res.ok) throw new Error(await readErrorMessage(res));
        const info = await res.json();

        if (activeThreadId === tid) {
          closeActiveStream();
          activeThreadId = null;
          activeDetail = null;
          $("runWorkspace")?.classList.add("hidden");
          $("emptyState")?.classList.remove("hidden");
        }

        await Promise.all([loadRuns(), loadHealth()]);
        showToast(
          info.dir_removed
            ? `Deleted ${tid} and removed output/${info.slug}`
            : `Deleted ${tid}`,
        );
      } catch (err) {
        showToast(`Delete failed: ${err.message}`, 5000);
        btn.disabled = false;
      }
    });
  });
}

function getPipelineStepClass(stepId, intrType, nextSet, visited, detail) {
  switch (stepId) {
    case "hitl_approval_gate":
      if (intrType === "spec_review") return "paused";
      break;
    case "post_hitl_approval_gate":
      if (intrType === "post_render_review") return "paused";
      break;
    default:
      break;
  }
  if (nextSet.has(stepId) && detail.is_running) return "active";
  if (visited.has(stepId) || detail.status === "completed") return "done";
  return "";
}

function renderPipeline(detail) {
  const events = detail.state?.events || [];
  const visited = new Set();
  for (const line of events) {
    const nodeKey = String(line).split(":")[0].split(" ")[0].trim();
    if (nodeKey) visited.add(nodeKey);
  }
  const nextSet = new Set(detail.next_nodes || []);
  const intrType = getActiveInterruptType(detail);

  $("pipelineSteps").innerHTML = STEPS.map((st, idx) => {
    const cls = getPipelineStepClass(st.id, intrType, nextSet, visited, detail);
    return `<div class="step ${cls}"><div class="step-num">0${idx + 1}</div><div class="step-name">${st.label}</div></div>`;
  }).join("");
}

function rewritePromptNoDeadAir(promptText) {
  let cleaned = String(promptText || "")
    .replace(/,?\s*\b(?:abrupt\s+pre-drop\s+pause|pre-drop\s+pause|dramatic\s+pause|silent\s+pause|long\s+pause|extended\s+silence)\b/gi, "")
    .replace(/\s*,\s*,+/g, ", ")
    .replace(/\s{2,}/g, " ")
    .replace(/^[\s,]+|[\s,]+$/g, "");
  const addition = "continuous non-stop energy, tight gapless transitions";
  if (!cleaned.toLowerCase().includes(addition)) {
    cleaned = cleaned ? `${cleaned}, ${addition}` : addition;
  }
  return cleaned;
}

function splitPromptClauses(text) {
  return String(text || "")
    .split(/[,;|]+/)
    .map((c) => c.trim().replace(/^\.+|\.+$/g, ""))
    .filter(Boolean);
}

function formatLyricsPayload(val) {
  if (val == null) return "";
  if (Array.isArray(val)) return val.map((x) => String(x)).join("\n").trim() + "\n";
  if (typeof val === "object") {
    return (
      Object.entries(val)
        .map(([sec, body]) => {
          const hdr = sec.trim().startsWith("[") ? sec.trim() : `[${sec.trim()}]`;
          const lines = Array.isArray(body) ? body.join("\n") : String(body || "");
          return `${hdr}\n${lines.trim()}`;
        })
        .join("\n\n")
        .trim() + "\n"
    );
  }
  const s = String(val).trim();
  return s ? `${s}\n` : "";
}

function mergePromptAmendment(currentPrompt, incomingPrompt, opts = {}) {
  const bpmRe = /^\d{2,3}\s*bpm$/i;
  const keyRe = /^[A-G](?:#|b)?\s+(?:major|minor)$/i;
  const pauseRe = /\b(?:abrupt\s+pre-drop\s+pause|pre-drop\s+pause|dramatic\s+pause|silent\s+pause|long\s+pause|extended\s+silence)\b/i;
  const metaActionRe = /^(?:eliminate|fix|correct|update|remove|reduce|increase|adjust|push|tune|make)\s+/i;
  const relaxConflictRe = /\b(?:hardstyle|distorted|reverse bass|gated kick|aggressive|phonk|rave|stadium festival|snare rolls?|club master|gym|workout)\b/i;

  const baseClauses = splitPromptClauses(currentPrompt);
  const incClauses = splitPromptClauses(incomingPrompt);
  const removeList = (opts.removePhrases || []).map((r) => String(r).toLowerCase().trim()).filter(Boolean);

  const incBpm = incClauses.find((c) => bpmRe.test(c));
  const incKey = incClauses.find((c) => keyRe.test(c));
  const targetBpmClause = opts.targetBpm ? `${opts.targetBpm} BPM` : incBpm;
  const targetKeyClause = opts.targetKey || incKey;

  const isBlocked = (clause) => {
    const low = clause.toLowerCase();
    if (opts.stripPauses && pauseRe.test(clause)) return true;
    if (opts.relaxMode && relaxConflictRe.test(clause)) return true;
    if (removeList.some((r) => low.includes(r))) return true;
    return false;
  };

  const merged = [];
  const seen = new Set();

  for (let clause of baseClauses) {
    if (isBlocked(clause)) continue;
    if (targetBpmClause && bpmRe.test(clause)) clause = targetBpmClause;
    else if (targetKeyClause && keyRe.test(clause)) clause = targetKeyClause;
    const norm = clause.toLowerCase().replace(/\s+/g, " ");
    if (!seen.has(norm)) {
      seen.add(norm);
      merged.push(clause);
    }
  }

  for (const clause of incClauses) {
    if (metaActionRe.test(clause) && clause.split(/\s+/).length >= 3) continue;
    if (isBlocked(clause)) continue;
    if (bpmRe.test(clause) && merged.some((m) => bpmRe.test(m))) continue;
    if (keyRe.test(clause) && merged.some((m) => keyRe.test(m))) continue;
    const norm = clause.toLowerCase().replace(/\s+/g, " ");
    if (!seen.has(norm)) {
      seen.add(norm);
      merged.push(clause);
    }
  }

  return merged.join(", ").replace(/^[\s,]+|[\s,]+$/g, "");
}

function resolveSuggestionPatch(suggestion) {
  const curSpec = activeDetail?.state?.spec || {};
  const currentPrompt = ($("specPrompt")?.value || curSpec.prompt || "").trim();
  const currentLufs = Number($("specTargetLufs")?.value || curSpec.target_lufs || -8.0);
  const currentBpm = Number($("specBpm")?.value || curSpec.bpm || 148);
  const raw = suggestion?.patch && typeof suggestion.patch === "object" ? suggestion.patch : {};
  const normalized = {};

  const aliasMap = {
    lufs: "target_lufs",
    loudness: "target_lufs",
    target_loudness: "target_lufs",
    lyrics: "lyrics_text",
    script: "lyrics_text",
    script_text: "lyrics_text",
    script_template: "lyrics_text",
    lyrics_script: "lyrics_text",
    vocal_lyrics: "lyrics_text",
    music_prompt: "prompt",
    prompt_update: "prompt",
    voice_prompt: "voice",
    tempo: "bpm",
  };
  const allowed = new Set([
    "title", "style", "bpm", "duration", "key", "target_lufs",
    "lang", "voice_type", "video_mode", "voice", "prompt", "lyrics_text",
  ]);

  for (const [k, v] of Object.entries(raw)) {
    if (v == null) continue;
    const key = aliasMap[k.toLowerCase()] || k;
    if (!allowed.has(key)) continue;

    switch (key) {
      case "bpm":
        if (Number(v) === currentBpm) continue;
        break;
      case "target_lufs":
        if (Math.abs(Number(v) - currentLufs) < 0.05) continue;
        break;
      case "prompt":
        if (String(v).trim() === currentPrompt) continue;
        break;
      default:
        break;
    }
    normalized[key] = v;
  }

  const text = `${suggestion?.label || ""} ${suggestion?.reason || ""}`.toLowerCase();
  const stripPauses = /(dead[- ]air|silence|gap|transition)/.test(text);
  const relaxMode = normalized.style === "relaxing_ambient";

  if (stripPauses || normalized.prompt) {
    const incoming = [
      normalized.prompt || "",
      stripPauses ? "continuous non-stop energy, tight gapless transitions" : "",
    ]
      .filter(Boolean)
      .join(", ");
    const amended = mergePromptAmendment(currentPrompt, incoming, {
      stripPauses,
      relaxMode,
      targetBpm: normalized.bpm,
      targetKey: normalized.key,
    });
    if (amended && amended !== currentPrompt) {
      normalized.prompt = amended;
    }
  }

  if (/(lufs|loudness|rms)/.test(text) && normalized.target_lufs == null) {
    const nums = (text.match(/-\d+(?:\.\d+)?/g) || []).map(Number);
    const preferred = nums.find((n) => n >= -10.5 && n <= -6.0);
    let target = preferred != null ? preferred : Math.min(-6.5, Number((currentLufs + 1.0).toFixed(1)));
    target = Math.max(-24, Math.min(-5, target));
    if (Math.abs(target - currentLufs) < 0.05) {
      target = Math.min(-6.5, Number((currentLufs + 0.5).toFixed(1)));
    }
    normalized.target_lufs = target;
    const amendedLoud = mergePromptAmendment(
      normalized.prompt || currentPrompt,
      "dense high-energy drops, tight club limiting",
      { stripPauses, relaxMode },
    );
    if (amendedLoud && amendedLoud !== currentPrompt) {
      normalized.prompt = amendedLoud;
    }
  }

  return normalized;
}

function flashPatchedField(el) {
  if (!el) return;
  el.style.transition = "box-shadow 0.25s ease, border-color 0.25s ease";
  el.style.borderColor = "#38bdf8";
  el.style.boxShadow = "0 0 0 2px rgba(56, 189, 248, 0.45)";
  setTimeout(() => {
    el.style.borderColor = "";
    el.style.boxShadow = "";
  }, 2200);
}

function getLyricsTextarea() {
  return (
    $("specLyrics") ||
    $("specLyricsText") ||
    document.querySelector('#specCard textarea[id*="lyric" i]')
  );
}

function applyPatchToSpecForm(patch, silent = false) {
  if (!patch || typeof patch !== "object") return [];
  const applied = [];

  const setField = (elOrId, val, name) => {
    const el = typeof elOrId === "string" ? $(elOrId) : elOrId;
    if (!el) return;
    if (!activeDetail?.is_running) el.disabled = false;
    el.value = val;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    flashPatchedField(el);
    applied.push(name);
  };

  // Pre-read target bpm/key/style from patch so prompt amendment stays in sync
  const targetBpm = patch.bpm != null && Number.isFinite(Number(patch.bpm)) ? Number(patch.bpm) : null;
  const targetKey = patch.key != null && String(patch.key).trim() ? String(patch.key).trim() : null;
  const relaxMode = String(patch.style || "").startsWith("relaxing_ambient");

  for (const [rawKey, rawVal] of Object.entries(patch)) {
    if (rawVal == null) continue;
    const key = rawKey.toLowerCase();

    switch (key) {
      case "title": {
        const s = String(rawVal).trim();
        if (s) setField("specTitle", s, "title");
        break;
      }
      case "style": {
        const parts = String(rawVal).split(/[,;|/]+/).map((p) => p.trim()).filter(Boolean);
        const candidate = parts[0] || "";
        const extraNotes = parts.slice(1).join(", ");
        if (candidate && (!validStyles.length || validStyles.includes(candidate))) {
          setField("specStyle", candidate, "style");
        }
        if (extraNotes) {
          const curP = ($("specPrompt")?.value || "").trim();
          const merged = mergePromptAmendment(curP, extraNotes, { targetBpm, targetKey, relaxMode });
          if (merged && merged !== curP) setField("specPrompt", merged, "prompt");
        }
        break;
      }
      case "bpm": {
        if (targetBpm != null) setField("specBpm", targetBpm, "bpm");
        break;
      }
      case "duration": {
        const n = Number(rawVal);
        if (Number.isFinite(n)) setField("specDuration", n, "duration");
        break;
      }
      case "key": {
        if (targetKey) setField("specKey", targetKey, "key");
        break;
      }
      case "target_lufs":
      case "lufs": {
        const n = Number(rawVal);
        if (Number.isFinite(n)) {
          setField("specTargetLufs", Math.max(-24, Math.min(-5, n)), "target_lufs");
        }
        break;
      }
      case "lang": {
        const s = String(rawVal).toLowerCase();
        if (s === "en" || s === "hi") setField("specLang", s, "lang");
        break;
      }
      case "voice_type": {
        const s = String(rawVal).toLowerCase();
        if (s === "male" || s === "female" || s === "duet") {
          setField("specVoiceType", s, "voice_type");
        }
        break;
      }
      case "video_mode": {
        if (validVideoModes.includes(rawVal)) setField("specVideoMode", rawVal, "video_mode");
        break;
      }
      case "voice":
      case "voice_prompt": {
        setField("specVoice", String(rawVal), "voice");
        break;
      }
      case "prompt":
      case "music_prompt":
      case "prompt_update": {
        const curP = ($("specPrompt")?.value || "").trim();
        const incoming = String(rawVal).trim();
        if (incoming) {
          const amended = mergePromptAmendment(curP, incoming, {
            stripPauses: /gapless|continuous non-stop/i.test(incoming),
            targetBpm,
            targetKey,
            relaxMode,
          });
          if (amended) setField("specPrompt", amended, "prompt");
        }
        break;
      }
      case "lyrics_text":
      case "lyrics":
      case "script":
      case "script_text":
      case "script_template":
      case "lyrics_script":
      case "vocal_lyrics": {
        const lyr = formatLyricsPayload(rawVal);
        const lyrEl = getLyricsTextarea();
        if (lyr && lyrEl) setField(lyrEl, lyr, "lyrics_text");
        break;
      }
      case "cover_path": {
        syncRunCoverPath(String(rawVal).trim(), { persist: true, flash: true });
        applied.push("cover_path");
        break;
      }
      default:
        break;
    }
  }

  const uniq = [...new Set(applied)];
  if (!silent) {
    showToast(
      uniq.length
        ? `Updated & amended [${uniq.join(", ")}] — review highlighted fields or click Re-Render`
        : "Already up to date in editor",
    );
  }
  return uniq;
}

function renderPostApprovalPanel(detail) {
  const card = $("postApprovalCard");
  if (!card) return;
  const intrType = getActiveInterruptType(detail);
  const isPostReview =
    detail.status === "awaiting_hitl" && intrType === "post_render_review";
  card.classList.toggle("hidden", !isPostReview);
  if (!isPostReview) return;

  const suggestions =
    detail.state?.post_suggestions ||
    detail.interrupts?.[0]?.post_suggestions ||
    [];
  const grid = $("postSuggestionsGrid");
  if (!suggestions.length) {
    grid.innerHTML =
      '<div style="font-size:12px; color:var(--muted);">No additional suggestions — approve or edit manually below.</div>';
    return;
  }

  grid.innerHTML = suggestions
    .map((s, idx) => {
      const resolvedPatch = resolveSuggestionPatch(s);
      const hasPatch = Object.keys(resolvedPatch).length > 0;
      const isApproveOnly = s.recommended_action === "approve" && !hasPatch;
      const recCls = isApproveOnly ? "recommended" : "";
      const previewKeys = hasPatch
        ? `<div style="font-size:11px; color:var(--accent-2); margin-top:4px; font-family:var(--mono);">Patches: ${escapeHtml(Object.keys(resolvedPatch).join(", "))}</div>`
        : "";
      return `
        <div class="suggestion-card ${recCls}">
          <div>
            <div class="s-title">${escapeHtml(s.label)}</div>
            <div class="s-reason">${escapeHtml(s.reason)}</div>
            ${previewKeys}
          </div>
          <div class="btn-row">
            ${
              isApproveOnly
                ? `<button type="button" class="ok" data-sidx="${idx}" data-mode="approve">Approve &amp; Finalize</button>`
                : `<button type="button" data-sidx="${idx}" data-mode="fill">Apply Patch to Editor</button>
                   <button type="button" class="primary" data-sidx="${idx}" data-mode="rerender">Apply &amp; Re-Render</button>`
            }
          </div>
        </div>`;
    })
    .join("");

  grid.querySelectorAll("button[data-sidx]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const s = suggestions[Number(btn.dataset.sidx)];
      switch (btn.dataset.mode) {
        case "approve":
          await sendResume("approve");
          break;
        case "rerender":
          applyPatchToSpecForm(resolveSuggestionPatch(s), true);
          await sendResume("rerender");
          break;
        case "fill":
        default:
          applyPatchToSpecForm(resolveSuggestionPatch(s), false);
          $("specCard")?.scrollIntoView({ behavior: "smooth", block: "start" });
          break;
      }
    });
  });
}

function renderSpecForm(detail) {
  const spec = detail.state?.spec || {};
  const intrType = getActiveInterruptType(detail);
  const isHitl = detail.status === "awaiting_hitl";
  const isPreReview = isHitl && intrType === "spec_review";
  // Keep fields selectable & editable on completed/history runs; lock only while actively running
  const editable = !detail.is_running;
  const showRegenBar = !detail.is_running && !isHitl;

  $("specTitle").value = spec.title || "";
  $("specSlug").value = spec.slug || "";
  $("specStyle").value = spec.style || "";
  $("specBpm").value = spec.bpm || "";
  if ($("specDuration")) $("specDuration").value = spec.duration ?? 135;
  if ($("specTargetLufs")) $("specTargetLufs").value = spec.target_lufs ?? -8.0;
  const savedRunCover = spec.cover_path || getStoredRunCover(detail.thread_id) || "";
  if (!$("specCoverPath")?.matches(":focus")) {
    syncRunCoverPath(savedRunCover, { persist: false });
  }
  $("specKey").value = spec.key || "";
  $("specLang").value = spec.lang || "en";
  $("specVoiceType").value = spec.voice_type || "male";
  if (spec.video_mode && validVideoModes.includes(spec.video_mode)) {
    $("specVideoMode").value = spec.video_mode;
    $("vizModeSelect").value = spec.video_mode;
  }
  $("specVoice").value = spec.voice || "";
  $("specPrompt").value = spec.prompt || "";
  $("specLyrics").value = spec.lyrics_text || "";

  [
    "specTitle",
    "specStyle",
    "specBpm",
    "specCoverPath",
    "specKey",
    "specLang",
    "specVoiceType",
    "specVideoMode",
    "specVoice",
    "specPrompt",
    "specLyrics",
    "lyricsInstruction",
    "specAiLyricsBtn",
  ].forEach((id) => {
    if ($(id)) $(id).disabled = !editable;
  });

  $("hitlTag")?.classList.toggle("hidden", !isHitl);
  $("historyEditTag")?.classList.toggle("hidden", !showRegenBar);
  $("specLyricsAssistBar")?.classList.toggle("hidden", !editable);
  $("hitlActions")?.classList.toggle("hidden", !isPreReview);
  $("regenBar")?.classList.toggle("hidden", !showRegenBar);

  $("retryCounter").textContent =
    `Spec retries: ${detail.state?.spec_retries ?? 0} | Audio retries: ${detail.state?.audio_retries ?? 0}`;
}

function renderJudgesAndMetrics(detail) {
  const pre = detail.state?.pre_verdict;
  const post = detail.state?.post_verdict;
  const trend = detail.state?.trend_brief;
  const m = detail.state?.audio_metrics;

  $("preScore").textContent = pre?.score != null ? `${pre.score}/10` : "—";
  $("postScore").textContent = post?.score != null ? `${post.score}/10` : "—";
  $("trendBpm").textContent = trend?.target_bpm_range
    ? `${trend.target_bpm_range[0]}–${trend.target_bpm_range[1]}`
    : "—";
  $("trendSummary").textContent = trend?.vocal_cadence_notes
    ? `Cadence: ${trend.vocal_cadence_notes}`
    : "";

  const allIssues = [...(pre?.issues || []), ...(post?.issues || [])];
  $("judgeIssuesBox").innerHTML = allIssues.length
    ? `<ul class="issues-list">${allIssues.map((i) => `<li>${escapeHtml(i)}</li>`).join("")}</ul>`
    : `<div style="font-size:12px; color:#86efac;">No active judge issues.</div>`;

  if (m && Object.keys(m).length) {
    const items = [
      ["Detected BPM", m.detected_bpm],
      ["BPM Delta", m.bpm_delta],
      ["Onsets / sec", m.onset_density_per_sec],
      ["Sub-Bass Ratio", m.sub_bass_ratio],
      ["Vocal Mid Ratio", m.vocal_mid_ratio],
      ["RMS (dB)", m.rms_db],
      ["Crest (dB)", m.crest_factor_db],
      ["Max Silence (s)", m.max_silence_gap_sec],
    ];
    $("audioMetricsGrid").innerHTML = items
      .map(
        ([k, v]) =>
          `<div class="metric"><div class="k">${k}</div><div class="v">${escapeHtml(v)}</div></div>`,
      )
      .join("");
  } else {
    $("audioMetricsGrid").innerHTML =
      '<div style="color:var(--muted); font-size:12px;">Audio metrics populate after render.</div>';
  }
}

function renderMediaAndSeo(detail) {
  const spec = detail.state?.spec || {};
  const art = detail.state?.artifacts || {};
  const slug = spec.slug;
  let anyMedia = false;

  if (slug && art.master_wav) {
    const fname = art.master_wav.split("/").pop();
    $("masterAudio").src =
      `/api/media/${encodeURIComponent(slug)}/${encodeURIComponent(fname)}?t=${Date.now()}`;
    $("masterPlayerWrap").classList.remove("hidden");
    anyMedia = true;
  } else {
    $("masterPlayerWrap").classList.add("hidden");
  }

  if (slug && art.raw_wav) {
    const fname = art.raw_wav.split("/").pop();
    $("rawAudio").src =
      `/api/media/${encodeURIComponent(slug)}/${encodeURIComponent(fname)}?t=${Date.now()}`;
    $("rawPlayerWrap").classList.remove("hidden");
    anyMedia = true;
  } else {
    $("rawPlayerWrap").classList.add("hidden");
  }

  if (slug && art.video_mp4) {
    const fname = art.video_mp4.split("/").pop();
    $("videoPreview").src =
      `/api/media/${encodeURIComponent(slug)}/${encodeURIComponent(fname)}?t=${Date.now()}`;
    $("videoPlayerWrap").classList.remove("hidden");
    anyMedia = true;
  } else {
    $("videoPlayerWrap").classList.add("hidden");
  }

  $("noMediaNote").classList.toggle("hidden", anyMedia);
  $("renderVizBtn").disabled = !(slug && art.master_wav);

  const seo = detail.state?.seo_report || {};
  const titleUpper = (spec.title || "MFX RELEASE").toUpperCase();
  const styleLabel = (spec.style || "electronic")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
  const ytTitle =
    seo.title ||
    `${titleUpper} (${spec.bpm || 140} BPM Mix) ⚡🔥 | ${styleLabel} 2026 | Bass Boosted`;
  const ytDesc =
    seo.description ||
    `${titleUpper} — ${styleLabel} engineered at ${spec.bpm || 140} BPM in ${spec.key || "minor"} for peak focus and high-energy momentum.\n\n` +
      `Track Specs:\n- Style: ${styleLabel}\n- BPM / Key: ${spec.bpm || "—"} BPM | ${spec.key || "—"}\n- Target Loudness: ${spec.target_lufs || -8.0} LUFS\n\n` +
      `MFX — Sound Designed for Peak Performance.\n#MFX #${(spec.style || "Electronic").replace(/[^a-zA-Z0-9]/g, "")} #BassBoosted`;
  const ytTags = Array.isArray(seo.tags)
    ? seo.tags.join(", ")
    : seo.tags ||
      `${(spec.title || "").toLowerCase()}, ${styleLabel.toLowerCase()}, ${spec.bpm || 140} bpm, bass boosted, MFX, workout music`;

  $("seoTitle").value = ytTitle;
  $("seoDesc").value = ytDesc;
  $("seoTags").value = ytTags;
}

function renderEventLog(events) {
  if (!events || !events.length) {
    $("eventLog").textContent = "Waiting for events...";
    return;
  }
  $("eventLog").textContent = events
    .map((e) => {
      const ts = e.ts ? new Date(e.ts * 1000).toLocaleTimeString() : "";
      return `[${ts}] ${e.type} :: ${JSON.stringify(e.data || {})}`;
    })
    .join("\n");
  $("eventLog").scrollTop = $("eventLog").scrollHeight;
}

function renderRunDetail(detail) {
  activeDetail = detail;
  $("emptyState").classList.add("hidden");
  $("runWorkspace").classList.remove("hidden");

  const title =
    detail.state?.spec?.title || detail.state?.user_intent || detail.thread_id;
  $("activeHeader").textContent = `${title} (${detail.thread_id})`;
  const badge = $("activeBadge");
  badge.textContent = detail.status;
  badge.className = `badge ${detail.status}`;

  const parentTid = detail.state?.parent_thread_id;
  if ($("lineageNote")) {
    if (parentTid) {
      $("lineageNote").textContent =
        `Regenerated from ${parentTid} (scope: ${detail.state?.regen_scope || "full"})`;
      $("lineageNote").classList.remove("hidden");
    } else {
      $("lineageNote").classList.add("hidden");
    }
  }

  if (detail.error) {
    $("errorBanner").textContent = `Error: ${detail.error}`;
    $("errorBanner").classList.remove("hidden");
  } else {
    $("errorBanner").classList.add("hidden");
  }

  renderPipeline(detail);
  renderPostApprovalPanel(detail);
  renderSpecForm(detail);
  renderJudgesAndMetrics(detail);
  renderMediaAndSeo(detail);
  renderEventLog(detail.stream_events || []);
}

function closeActiveStream() {
  if (activeEventSource) {
    activeEventSource.close();
    activeEventSource = null;
  }
}

function attachStream(threadId) {
  closeActiveStream();
  const es = new EventSource(
    `/api/runs/${encodeURIComponent(threadId)}/stream`,
  );
  activeEventSource = es;

  const onEvt = async (ev) => {
    try {
      const parsed = JSON.parse(ev.data);
      const log = $("eventLog");
      const ts = parsed.ts
        ? new Date(parsed.ts * 1000).toLocaleTimeString()
        : new Date().toLocaleTimeString();
      log.textContent += `\n[${ts}] ${parsed.type} :: ${JSON.stringify(parsed.data || parsed)}`;
      log.scrollTop = log.scrollHeight;
    } catch {}
    await refreshActiveRun(false);
    await loadRuns();
  };

  [
    "run_started",
    "node_update",
    "paused_hitl",
    "awaiting_hitl",
    "run_finished",
    "run_error",
    "snapshot",
  ].forEach((t) => {
    es.addEventListener(t, onEvt);
  });
  es.onerror = () => closeActiveStream();
}

async function refreshActiveRun(openStream = false) {
  if (!activeThreadId) return;
  const res = await fetch(`/api/runs/${encodeURIComponent(activeThreadId)}`);
  if (!res.ok) return;
  const detail = await res.json();
  renderRunDetail(detail);
  if (openStream) {
    if (detail.is_running) {
      attachStream(activeThreadId);
    } else {
      closeActiveStream();
    }
  }
}

async function selectRun(threadId) {
  activeThreadId = threadId;
  await refreshActiveRun(true);
  await loadRuns();
}

// --- Live AI Provider & Model Switcher Events ---
$("llmProviderSelect")?.addEventListener("change", async (e) => {
  const provider = e.target.value;
  renderModelDropdownForProvider(provider, "");
  const chosenModel = provider === "none" ? "" : ($("llmModelSelect")?.value || "");
  await applyLlmSelection(provider, chosenModel);
});

$("llmModelSelect")?.addEventListener("change", async (e) => {
  const provider = $("llmProviderSelect")?.value || "none";
  if (provider === "none") return;
  await applyLlmSelection(provider, e.target.value);
});

$("refreshModelsBtn")?.addEventListener("click", async () => {
  await loadLlmModels();
  showToast("Refreshed Ollama & Gemini model lists");
});

// --- Pre-Launch AI Suggest Fields & Lyrics ---
$("suggestFieldsBtn")?.addEventListener("click", async () => {
  const mood = $("userIntent").value.trim();
  if (!mood) {
    showToast("Enter a mood or prompt concept first");
    return;
  }
  const btn = $("suggestFieldsBtn");
  btn.disabled = true;
  showToast("Asking AI to generate fields & original lyrics...");
  try {
    const res = await fetch("/api/assist/spec", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mood,
        mode: $("runMode").value,
        category: $("runCategory")?.value || null,
        reference_query: $("referenceQuery").value.trim() || null,
        current_overrides: collectLaunchOverrides(),
      }),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const data = await res.json();
    const s = data.spec || {};
    $("ovTitle").value = s.title || "";
    $("ovStyle").value = s.style || "";
    $("ovBpm").value = s.bpm || "";
    $("ovKey").value = s.key || "";
    if ($("ovDuration") && s.duration != null) $("ovDuration").value = s.duration;
    if ($("ovCoverPath")) {
      $("ovCoverPath").value = s.cover_path || "";
      updateCoverPreview("ovCoverPath", "ovCoverPreview");
    }
    $("ovLang").value = s.lang || "en";
    $("ovVoiceType").value = s.voice_type || "male";
    if (s.video_mode) $("ovVideoMode").value = s.video_mode;
    $("ovVoice").value = s.voice || "";
    $("ovPrompt").value = s.prompt || "";
    $("ovLyrics").value = s.lyrics_text || "";
    renderHookChips("ovHookChips", "ovLyrics", data.hook_options || []);
    if ($("overrideDrawer")) $("overrideDrawer").open = true;
    showToast("AI fields & lyrics ready — tweak anything before launch");
  } catch (err) {
    showToast(`AI Suggest error: ${err.message}`, 5500);
  } finally {
    btn.disabled = false;
  }
});

// --- Pre-Launch AI Lyrics Creator ---
$("ovLyricsBtn")?.addEventListener("click", async () => {
  const mood = $("userIntent").value.trim() || $("ovPrompt")?.value.trim();
  if (!mood) {
    showToast("Enter a mood or prompt concept first");
    return;
  }
  const btn = $("ovLyricsBtn");
  btn.disabled = true;
  showToast("Generating original AI lyrics...");
  try {
    const res = await fetch("/api/assist/lyrics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mood,
        bpm: Number($("ovBpm")?.value) || 148,
        style: $("ovStyle")?.value.trim() || "shamanic_psy_mantra",
        lang: $("ovLang")?.value || "en",
        voice_type: $("ovVoiceType")?.value || "male",
        current_lyrics: $("ovLyrics")?.value || "",
      }),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const data = await res.json();
    $("ovLyrics").value = data.lyrics_text || "";
    if (data.voice_suggestion && !$("ovVoice").value.trim()) {
      $("ovVoice").value = data.voice_suggestion;
    }
    renderHookChips("ovHookChips", "ovLyrics", data.hook_options || []);
    showToast("AI lyrics generated");
  } catch (err) {
    showToast(`AI Lyrics error: ${err.message}`, 5500);
  } finally {
    btn.disabled = false;
  }
});

// --- Spec / History Editor AI Lyrics Creator / Refiner ---
$("specAiLyricsBtn")?.addEventListener("click", async () => {
  const mood =
    activeDetail?.state?.user_intent ||
    $("specPrompt").value.trim() ||
    "high energy track";
  const btn = $("specAiLyricsBtn");
  btn.disabled = true;
  showToast("Generating / refining lyrics with active AI...");
  try {
    const res = await fetch("/api/assist/lyrics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mood,
        bpm: Number($("specBpm").value) || 148,
        style: $("specStyle").value.trim() || "shamanic_psy_mantra",
        lang: $("specLang").value || "en",
        voice_type: $("specVoiceType").value || "male",
        instruction: $("lyricsInstruction")?.value.trim() || "",
        current_lyrics: $("specLyrics").value || "",
      }),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const data = await res.json();
    $("specLyrics").value = data.lyrics_text || "";
    if (data.voice_suggestion) $("specVoice").value = data.voice_suggestion;
    renderHookChips("specHookChips", "specLyrics", data.hook_options || []);
    showToast("Updated lyrics & voice cue via AI");
  } catch (err) {
    showToast(`AI Lyrics error: ${err.message}`, 5500);
  } finally {
    btn.disabled = false;
  }
});

// --- History / Completed Run Re-Generate Handlers ---
async function triggerRegenerate(scope) {
  if (!activeThreadId) return;
  const btns = ["regenAudioBtn", "regenSpecBtn", "regenFullBtn"];
  btns.forEach((id) => {
    if ($(id)) $(id).disabled = true;
  });
  try {
    const payload = {
      scope,
      spec: collectSpecEditorValues(),
      instruction: $("regenInstruction")?.value.trim() || "",
      new_version: $("regenNewVersion") ? $("regenNewVersion").checked : true,
      auto_approve: false,
      pause_after_render: $("regenPauseAfter")
        ? $("regenPauseAfter").checked
        : true,
    };
    const res = await fetch(
      `/api/runs/${encodeURIComponent(activeThreadId)}/regenerate`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    );
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const detail = await res.json();
    activeThreadId = detail.thread_id;
    renderRunDetail(detail);
    attachStream(detail.thread_id);
    await loadRuns();
    await loadHealth();
    showToast(`Started ${scope} regeneration (${detail.thread_id})`);
  } catch (err) {
    showToast(`Regenerate failed: ${err.message}`, 5500);
  } finally {
    btns.forEach((id) => {
      if ($(id)) $(id).disabled = false;
    });
  }
}

$("regenAudioBtn")?.addEventListener("click", () =>
  triggerRegenerate("audio_only"),
);
$("regenSpecBtn")?.addEventListener("click", () =>
  triggerRegenerate("spec_only"),
);
$("regenFullBtn")?.addEventListener("click", () => triggerRegenerate("full"));

$("loadComposerBtn")?.addEventListener("click", () => {
  if (!activeDetail) return;
  const st = activeDetail.state || {};
  const s = collectSpecEditorValues();
  $("userIntent").value = st.user_intent || s.title || "";
  $("referenceQuery").value = st.reference_query || "";
  const mode = st.mode || st.spec?.mode || "create";
  $("runMode").value = mode;
  $("inputAudioWrap").style.display = mode === "remix" ? "block" : "none";
  $("inputAudioPath").value =
    st.input_audio_path || st.spec?.input_audio_path || "";

  $("ovTitle").value = s.title || "";
  $("ovStyle").value = s.style || "";
  $("ovBpm").value = s.bpm || "";
  $("ovKey").value = s.key || "";
    if ($("ovDuration") && s.duration != null) $("ovDuration").value = s.duration;
    if ($("ovCoverPath")) {
      $("ovCoverPath").value = s.cover_path || "";
      updateCoverPreview("ovCoverPath", "ovCoverPreview");
    }
  $("ovLang").value = s.lang || "en";
  $("ovVoiceType").value = s.voice_type || "male";
  if (s.video_mode) $("ovVideoMode").value = s.video_mode;
  $("ovVoice").value = s.voice || "";
  $("ovPrompt").value = s.prompt || "";
  $("ovLyrics").value = s.lyrics_text || "";

  if ($("overrideDrawer")) $("overrideDrawer").open = true;
  window.scrollTo({ top: 0, behavior: "smooth" });
  showToast("Copied track settings into New Production Run composer");
});

// --- Launch New Run ---
$("runMode").addEventListener("change", (e) => {
  $("inputAudioWrap").style.display =
    e.target.value === "remix" ? "block" : "none";
});

$("launchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("launchBtn").disabled = true;
  try {
    const autoApprove = $("autoApprove").checked;
    const pauseAfterRender = $("pauseAfterRender")
      ? $("pauseAfterRender").checked
      : false;
    const payload = {
      user_intent: $("userIntent").value.trim(),
      reference_query: $("referenceQuery").value.trim() || null,
      mode: $("runMode").value,
      input_audio_path:
        $("runMode").value === "remix"
          ? $("inputAudioPath").value.trim() || null
          : null,
      auto_approve: autoApprove,
      pause_after_render: !autoApprove && pauseAfterRender,
      initial_spec: collectLaunchOverrides(),
    };
    const res = await fetch("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const detail = await res.json();
    activeThreadId = detail.thread_id;
    renderRunDetail(detail);
    attachStream(detail.thread_id);
    await loadRuns();
    await loadHealth();
    showToast(`Launched ${detail.thread_id}`);
  } catch (err) {
    showToast(`Launch failed: ${err.message}`, 5000);
  } finally {
    $("launchBtn").disabled = false;
  }
});

// --- Pre/Post HITL Resume ---
async function sendResume(action) {
  if (!activeThreadId) return;
  const body = { action };
  if (action === "edit" || action === "rerender" || action === "approve") {
    body.spec = collectSpecEditorValues();
  }
  const res = await fetch(
    `/api/runs/${encodeURIComponent(activeThreadId)}/resume`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  );
  if (!res.ok) {
    showToast(`Resume failed: ${await readErrorMessage(res)}`, 5000);
    return;
  }
  const detail = await res.json();
  renderRunDetail(detail);
  attachStream(activeThreadId);
  showToast(`Action '${action}' submitted`);
}

$("approveBtn")?.addEventListener("click", () => sendResume("approve"));
$("saveEditBtn")?.addEventListener("click", () => sendResume("edit"));
$("cancelRunBtn")?.addEventListener("click", () => sendResume("cancel"));
$("postApproveBtn")?.addEventListener("click", () => sendResume("approve"));
$("postRerenderBtn")?.addEventListener("click", () => sendResume("rerender"));
$("postCancelBtn")?.addEventListener("click", () => sendResume("cancel"));

// --- Visualizer Re-Render ---
$("renderVizBtn").addEventListener("click", async () => {
  const slug = activeDetail?.state?.spec?.slug;
  if (!slug) return;
  $("renderVizBtn").disabled = true;
  showToast("Rendering visualizer MP4...");
  try {
    const res = await fetch(`/api/tracks/${encodeURIComponent(slug)}/video`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: $("vizModeSelect").value,
        cover_path: normalizeCoverInput($("specCoverPath")?.value || activeDetail?.state?.spec?.cover_path || "") || null,
        vertical: $("vizVertical").checked,
        fps: Number($("vizFps").value) || 30,
        duration: $("vizDuration")?.value ? Number($("vizDuration").value) : null,
      }),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const out = await res.json();
    if (out.video_mp4) {
      const fname = out.video_mp4.split("/").pop();
      $("videoPreview").src =
        `/api/media/${encodeURIComponent(slug)}/${encodeURIComponent(fname)}?t=${Date.now()}`;
      $("videoPlayerWrap").classList.remove("hidden");
    }
    showToast(`Rendered ${out.mode} MP4`);
  } catch (err) {
    showToast(`Video render failed: ${err.message}`, 5000);
  } finally {
    $("renderVizBtn").disabled = false;
  }
});

function wireCopy(btnId, inputId, label) {
  $(btnId)?.addEventListener("click", async () => {
    await navigator.clipboard.writeText($(inputId).value || "");
    showToast(`Copied ${label}`);
  });
}
wireCopy("copyTitleBtn", "seoTitle", "Title");
wireCopy("copyDescBtn", "seoDesc", "Description");
wireCopy("copyTagsBtn", "seoTags", "Tags");

$("refreshBtn").addEventListener("click", async () => {
  await Promise.all([loadHealth(), loadLlmModels(), loadRuns()]);
  await refreshActiveRun(false);
});

// Boot sequence
populateModeSelects();
loadStudioOptions();
loadLlmModels();
loadHealth();
loadRuns();


// --- Category Pre-Fill on Launch Composer ---
$("runCategory")?.addEventListener("change", (e) => {
  const cid = e.target.value;
  if (!cid) return;
  const cat = studioCategories.find((c) => c.id === cid);
  if (!cat) return;
  if ($("ovStyle") && !$("ovStyle").value.trim()) $("ovStyle").value = cat.default_style;
  if ($("ovBpm") && !$("ovBpm").value) $("ovBpm").value = cat.default_bpm;
  if ($("ovVideoMode") && !$("ovVideoMode").value && validVideoModes.includes(cat.recommended_video_mode)) {
    $("ovVideoMode").value = cat.recommended_video_mode;
  }
  showToast(`Category '${cat.label}' selected (${cat.default_style}, ${cat.default_bpm} BPM)`);
});

// --- Pre/Post Judge AI Fix & Category Script/Music Build Plan ---
function renderJudgeAiPlan(plan) {
  activeJudgePlan = plan;
  const wrap = $("judgeAiPlanWrap");
  if (!wrap) return;
  wrap.classList.remove("hidden");

  if ($("judgeCategorySelect") && plan.category) {
    $("judgeCategorySelect").value = plan.category;
  }
  if ($("buildStepsCatLabel")) {
    $("buildStepsCatLabel").textContent = plan.category_label || plan.category || "Category";
  }
  if ($("judgeRelatabilityNote")) {
    const srcTag = plan.source === "llm" ? "Live AI" : "Category Blueprint";
    $("judgeRelatabilityNote").innerHTML =
      `<span class="badge completed">${escapeHtml(srcTag)}</span> ${escapeHtml(plan.relatability_summary || "")}`;
  }

  const fixesBox = $("judgeFixesBox");
  const fixes = Array.isArray(plan.fix_suggestions) ? plan.fix_suggestions : [];
  if (fixesBox) {
    if (!fixes.length) {
      fixesBox.innerHTML = '<div style="font-size:12px; color:var(--muted);">No spec patches needed.</div>';
    } else {
      fixesBox.innerHTML = fixes
        .map((f, idx) => {
          const resolved = resolveSuggestionPatch(f);
          const keys = Object.keys(resolved);
          const preview = keys.length
            ? `<div style="font-size:11px; color:var(--accent-2); margin-top:4px; font-family:var(--mono);">Amends: ${escapeHtml(keys.join(", "))}</div>`
            : "";
          return `
            <div class="suggestion-card">
              <div>
                <div class="s-title">${escapeHtml(f.label)}</div>
                <div class="s-reason">${escapeHtml(f.reason)}</div>
                ${preview}
              </div>
              <div class="btn-row">
                <button type="button" data-jfidx="${idx}" data-jmode="fill">Amend in Editor</button>
                <button type="button" class="primary" data-jfidx="${idx}" data-jmode="apply_run">Amend &amp; Re-Render</button>
              </div>
            </div>`;
        })
        .join("");

      fixesBox.querySelectorAll("button[data-jfidx]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const fix = fixes[Number(btn.dataset.jfidx)];
          // Re-resolve against LIVE editor values so clicking Card 1 then Card 2 accumulates both amendments
          const livePatch = resolveSuggestionPatch(fix);
          const intrType = getActiveInterruptType(activeDetail);
          switch (btn.dataset.jmode) {
            case "apply_run":
              applyPatchToSpecForm(livePatch, true);
              if (activeDetail?.status === "awaiting_hitl") {
                await sendResume(intrType === "post_render_review" ? "rerender" : "edit");
              } else {
                await triggerRegenerate("audio_only");
              }
              break;
            case "fill":
            default:
              applyPatchToSpecForm(livePatch, false);
              $("specCard")?.scrollIntoView({ behavior: "smooth", block: "start" });
              break;
          }
        });
      });
    }
  }

  const stepsBox = $("categoryBuildStepsBox");
  const steps = Array.isArray(plan.build_steps) ? plan.build_steps : [];
  if (stepsBox) {
    stepsBox.innerHTML = steps
      .map(
        (st) => `
          <div class="build-step-item">
            <div class="bs-head">
              <span class="bs-num">0${escapeHtml(st.step)}</span>
              <strong>${escapeHtml(st.section)}</strong>
              <span class="bs-goal">${escapeHtml(st.goal)}</span>
            </div>
            <div class="bs-cue"><span>Music:</span> ${escapeHtml(st.music_cue)}</div>
            <div class="bs-cue"><span>Script:</span> ${escapeHtml(st.script_cue)}</div>
          </div>`,
      )
      .join("");
  }
}

$("judgeFixBtn")?.addEventListener("click", async () => {
  if (!activeDetail) {
    showToast("Open or launch a run first");
    return;
  }
  const btn = $("judgeFixBtn");
  btn.disabled = true;
  showToast("Building category fixes & music/script steps...");
  try {
    const payload = {
      user_intent: activeDetail.state?.user_intent || $("specTitle")?.value || "",
      category: $("judgeCategorySelect")?.value || null,
      spec: collectSpecEditorValues(),
      pre_verdict: activeDetail.state?.pre_verdict || null,
      post_verdict: activeDetail.state?.post_verdict || null,
      audio_metrics: activeDetail.state?.audio_metrics || null,
    };
    const res = await fetch("/api/assist/judge-fix", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const plan = await res.json();
    renderJudgeAiPlan(plan);
    showToast(`Ready: ${plan.category_label} fixes & build plan`);
  } catch (err) {
    showToast(`Judge AI Fix failed: ${err.message}`, 5500);
  } finally {
    btn.disabled = false;
  }
});

$("applyScriptPlanBtn")?.addEventListener("click", () => {
  const tpl = activeJudgePlan?.suggested_lyrics || activeJudgePlan?.script_template;
  if (!tpl) {
    showToast("Run 'AI Fix & Build Plan' first to generate a script");
    return;
  }
  const applied = applyPatchToSpecForm({ lyrics_text: tpl }, false);
  const lyrEl = getLyricsTextarea();
  if (applied.includes("lyrics_text") && lyrEl) {
    lyrEl.scrollIntoView({ behavior: "smooth", block: "center" });
    lyrEl.focus();
  }
});


// --- Cover Image Discovery, Persistence, Two-Way Sync & Bottom Preview ---
const LAUNCH_COVER_STORAGE_KEY = "mfx_launch_cover_path";
const LAST_RUN_STORAGE_KEY = "mfx_last_thread_id";
let coverPersistTimer = null;

function getStoredRunCover(threadId) {
  if (!threadId) return "";
  try {
    return localStorage.getItem(`mfx_run_cover_${threadId}`) || "";
  } catch {
    return "";
  }
}

function setStoredRunCover(threadId, val) {
  if (!threadId) return;
  try {
    if (val) localStorage.setItem(`mfx_run_cover_${threadId}`, val);
    else localStorage.removeItem(`mfx_run_cover_${threadId}`);
  } catch {
    // ignore storage quota errors
  }
}

function resolveCoverPreviewUrl(rawPath) {
  const val = String(rawPath || "").trim();
  if (!val) return null;
  const match = availableCovers.find((c) => c.path === val || c.filename === val);
  if (match) return match.url;
  if (val.startsWith("cover_image/")) {
    return `/api/covers/${encodeURIComponent(val.slice("cover_image/".length))}`;
  }
  if (!val.includes("/") && /\.(png|jpe?g|webp)$/i.test(val)) {
    return `/api/covers/${encodeURIComponent(val)}`;
  }
  const base = val.split("/").pop();
  if (base && availableCovers.some((c) => c.filename === base)) {
    return `/api/covers/${encodeURIComponent(base)}`;
  }
  return null;
}

function updateCoverPreview(inputId, previewId) {
  const input = $(inputId);
  const img = $(previewId);
  const wrap = $(`${previewId}Wrap`);
  const caption = $(previewId.replace(/Preview$/, "Caption"));
  if (!input || !img) return;
  const val = input.value.trim();
  const url = resolveCoverPreviewUrl(val);
  if (url) {
    img.src = url;
    img.classList.remove("hidden");
    if (caption) caption.textContent = val;
    if (wrap) wrap.classList.remove("hidden");
  } else {
    img.removeAttribute("src");
    img.classList.add("hidden");
    if (caption) caption.textContent = "";
    if (wrap) wrap.classList.add("hidden");
  }
}

async function persistRunCoverToServer(coverPath) {
  const tid = activeDetail?.thread_id;
  if (!tid) return;
  const slug = activeDetail?.state?.spec?.slug || activeDetail?.state?.slug || null;
  try {
    const res = await fetch(`/api/runs/${encodeURIComponent(tid)}/cover`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cover_path: coverPath || null, slug }),
    });
    if (res.ok && activeDetail?.state?.spec) {
      activeDetail.state.spec.cover_path = coverPath || null;
    }
  } catch (err) {
    console.warn("Could not persist run cover path:", err);
  }
}

function syncRunCoverPath(rawPath, opts = {}) {
  const { persist = true, immediate = false, flash = false, sourceId = null } = opts;
  const val = String(rawPath || "").trim();

  // Keep TrackSpec Editor and Visualizer strictly synced to the same cover path
  if ($("specCoverPath") && sourceId !== "specCoverPath") {
    $("specCoverPath").value = val;
  }
  if ($("vizCoverPath") && sourceId !== "vizCoverPath") {
    $("vizCoverPath").value = val;
  }
  if (flash) {
    if ($("specCoverPath")) flashPatchedField($("specCoverPath"));
  }

  updateCoverPreview("specCoverPath", "specCoverPreview");

  if (activeDetail?.thread_id) {
    setStoredRunCover(activeDetail.thread_id, val);
    if (activeDetail.state?.spec) {
      activeDetail.state.spec.cover_path = val || null;
    }
    if (persist) {
      clearTimeout(coverPersistTimer);
      if (immediate) {
        persistRunCoverToServer(val);
      } else {
        coverPersistTimer = setTimeout(() => persistRunCoverToServer(val), 300);
      }
    }
  }
}

function syncLaunchCoverPath(rawPath, flash = false) {
  const val = String(rawPath || "").trim();
  if ($("ovCoverPath") && $("ovCoverPath").value !== val) {
    $("ovCoverPath").value = val;
  }
  if (flash && $("ovCoverPath")) flashPatchedField($("ovCoverPath"));
  try {
    if (val) localStorage.setItem(LAUNCH_COVER_STORAGE_KEY, val);
    else localStorage.removeItem(LAUNCH_COVER_STORAGE_KEY);
  } catch {
    // ignore storage quota errors
  }
  updateCoverPreview("ovCoverPath", "ovCoverPreview");
}

async function loadCovers() {
  try {
    const res = await fetch("/api/covers");
    if (!res.ok) return;
    availableCovers = await res.json();
    const list = $("coverImagesList");
    if (list) {
      list.innerHTML = availableCovers
        .map((c) => `<option value="${escapeHtml(c.path)}">${escapeHtml(c.filename)}</option>`)
        .join("");
    }
    // Restore persisted Launch cover across refresh
    try {
      const savedLaunchCover = localStorage.getItem(LAUNCH_COVER_STORAGE_KEY);
      if (savedLaunchCover && $("ovCoverPath") && !$("ovCoverPath").value.trim()) {
        $("ovCoverPath").value = savedLaunchCover;
      }
    } catch {
      // ignore
    }
    updateCoverPreview("ovCoverPath", "ovCoverPreview");
    updateCoverPreview("specCoverPath", "specCoverPreview");
    } catch (err) {
    console.warn("Could not load cover_image/ list:", err);
  }
}

// Launch cover listeners (persist across refresh)
$("ovCoverPath")?.addEventListener("input", (e) => syncLaunchCoverPath(e.target.value));
$("ovCoverPath")?.addEventListener("change", (e) => syncLaunchCoverPath(e.target.value));

// Run cover two-way sync listeners (same path in Spec Editor & Visualizer + backend save)
["specCoverPath"].forEach((id) => {
  $(id)?.addEventListener("input", (e) =>
    syncRunCoverPath(e.target.value, { sourceId: id, persist: true, immediate: false }),
  );
  $(id)?.addEventListener("change", (e) =>
    syncRunCoverPath(e.target.value, { sourceId: id, persist: true, immediate: true }),
  );
});

// Clear buttons in bottom preview boxes
document.querySelectorAll(".clear-cover-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.coverClear;
    if (target === "ovCoverPath") {
      syncLaunchCoverPath("");
      showToast("Cleared launch cover image");
    } else {
      syncRunCoverPath("", { persist: true, immediate: true });
      showToast("Cleared run cover image (both places)");
    }
  });
});

document.querySelectorAll(".upload-cover-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    pendingCoverUploadTarget = btn.dataset.coverTarget || "ovCoverPath";
    const fileInput = $("coverFileInput");
    if (fileInput) {
      fileInput.value = "";
      fileInput.click();
    }
  });
});

$("coverFileInput")?.addEventListener("change", async (ev) => {
  const file = ev.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      showToast(`Uploading ${file.name} to cover_image/...`);
      const res = await fetch("/api/covers/upload", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          filename: file.name,
          data_url: String(reader.result || ""),
        }),
      });
      if (!res.ok) throw new Error(await readErrorMessage(res));
      const saved = await res.json();
      await loadCovers();

      const targetId = pendingCoverUploadTarget || "ovCoverPath";
      if (targetId === "ovCoverPath") {
        syncLaunchCoverPath(saved.path, true);
      } else {
        // Upload from either Spec Editor or Visualizer updates BOTH + persists to server
        syncRunCoverPath(saved.path, { persist: true, immediate: true, flash: true });
      }
      showToast(`Saved & locked cover: ${saved.path}`);
    } catch (err) {
      showToast(`Cover upload failed: ${err.message}`, 5000);
    }
  };
  reader.readAsDataURL(file);
});

// Remember last opened run across refresh so the active run & its cover reopen automatically
if (typeof openRun === "function") {
  const _origOpenRun = openRun;
  openRun = async function (threadId, ...rest) {
    if (threadId) {
      try {
        localStorage.setItem(LAST_RUN_STORAGE_KEY, threadId);
      } catch {
        // ignore
      }
    }
    return _origOpenRun.call(this, threadId, ...rest);
  };
}

loadCovers().then(() => {
  try {
    const lastTid = localStorage.getItem(LAST_RUN_STORAGE_KEY);
    if (lastTid && !activeDetail && typeof openRun === "function") {
      openRun(lastTid);
    }
  } catch {
    // ignore
  }
});
