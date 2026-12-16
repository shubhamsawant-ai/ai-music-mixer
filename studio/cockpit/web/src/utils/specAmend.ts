import type { JudgeAiPlan, TrackSpec } from "../types/studio";

export type BuildStep = JudgeAiPlan["build_steps"][number];

function splitPromptClauses(text: string): string[] {
  return String(text || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

/** Appends new comma-separated cues to Music Prompt without wiping existing clauses or duplicating text. */
export function amendPrompt(currentPrompt: string, addition: string): string {
  const existing = splitPromptClauses(currentPrompt);
  const existingLower = existing.map((c) => c.toLowerCase());
  const incoming = splitPromptClauses(addition);

  for (const clause of incoming) {
    const lc = clause.toLowerCase();
    const alreadyPresent = existingLower.some((e) => e === lc || e.includes(lc));
    if (!alreadyPresent) {
      existing.push(clause);
      existingLower.push(lc);
    }
  }
  return existing.join(", ");
}

interface LyricBlock {
  header: string; // e.g. "[Drop 1]" or "" for preamble
  lines: string[];
}

function parseLyricBlocks(text: string): LyricBlock[] {
  const blocks: LyricBlock[] = [];
  let current: LyricBlock = { header: "", lines: [] };

  for (const rawLine of String(text || "").replace(/\r\n/g, "\n").split("\n")) {
    const trimmed = rawLine.trim();
    if (/^\[[^\]]+\]$/.test(trimmed) && isSectionHeader(trimmed)) {
      if (current.header || current.lines.some((l) => l.trim())) {
        blocks.push(current);
      }
      current = { header: trimmed, lines: [] };
    } else {
      current.lines.push(rawLine);
    }
  }
  if (current.header || current.lines.some((l) => l.trim())) {
    blocks.push(current);
  }
  return blocks;
}

function isSectionHeader(bracketed: string): boolean {
  const inner = bracketed.slice(1, -1).trim().toLowerCase();
  return /^(intro|verse|pre-?chorus|chorus|hook|build-?up|drop|bridge|breakdown|outro|refrain|interlude)\b/.test(
    inner,
  );
}

function normalizeSectionKey(header: string): string {
  return header
    .replace(/^\[|\]$/g, "")
    .trim()
    .toLowerCase()
    .replace(/[\s_-]+/g, " ");
}

function formatLyricBlocks(blocks: LyricBlock[]): string {
  return blocks
    .map((b) => {
      const body = [...b.lines];
      while (body.length && !body[body.length - 1].trim()) body.pop();
      return b.header ? [b.header, ...body].join("\n") : body.join("\n");
    })
    .filter((chunk) => chunk.trim().length > 0)
    .join("\n\n");
}

function splitStepSections(sectionRaw: string): string[] {
  return String(sectionRaw || "")
    .split(/\s*(?:->|→|\/)\s*/)
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) => (s.startsWith("[") && s.endsWith("]") ? s : `[${s.replace(/^\[|\]$/g, "")}]`));
}

/**
 * Merges Build Steps into existing lyrics WITHOUT deleting or overwriting user lyrics.
 * - Matching [Section]: inserts bracketed cue right under the section header (if not already present).
 * - Missing [Section]: inserts the section (before [Outro] when possible) with its cue.
 */
export function amendLyricsWithBuildSteps(currentLyrics: string, steps: BuildStep[]): string {
  const blocks = parseLyricBlocks(currentLyrics);

  for (const step of steps) {
    const sections = splitStepSections(step.section);
    const cueText = String(step.music_cue || step.goal || "").trim();
    const cueLine = cueText ? `[${cueText.replace(/^\[|\]$/g, "")}]` : "";
    const scriptHint = String(step.script_cue || "").trim();

    for (const secHeader of sections) {
      const targetKey = normalizeSectionKey(secHeader);
      const existing = blocks.find((b) => normalizeSectionKey(b.header) === targetKey);

      if (existing) {
        if (cueLine) {
          const hasCue = existing.lines.some(
            (l) => l.trim().toLowerCase() === cueLine.toLowerCase(),
          );
          if (!hasCue) {
            existing.lines.unshift(cueLine);
          }
        }
      } else {
        const newLines: string[] = [];
        if (cueLine) newLines.push(cueLine);
        if (scriptHint) newLines.push(`(${scriptHint})`);
        const newBlock: LyricBlock = { header: secHeader, lines: newLines };

        const outroIdx = blocks.findIndex((b) => normalizeSectionKey(b.header).startsWith("outro"));
        if (outroIdx !== -1 && !targetKey.startsWith("outro")) {
          blocks.splice(outroIdx, 0, newBlock);
        } else {
          blocks.push(newBlock);
        }
      }
    }
  }

  return formatLyricBlocks(blocks);
}

/**
 * Merges an AI script template into existing lyrics without overwriting user lines.
 * If currentLyrics is empty, returns the template directly.
 */
export function amendLyricsWithTemplate(currentLyrics: string, template: string): string {
  const cleanCur = String(currentLyrics || "").trim();
  const cleanTpl = String(template || "").trim();
  if (!cleanTpl) return cleanCur;
  if (!cleanCur) return cleanTpl;

  const curBlocks = parseLyricBlocks(cleanCur);
  const tplBlocks = parseLyricBlocks(cleanTpl);

  for (const tb of tplBlocks) {
    if (!tb.header) continue;
    const key = normalizeSectionKey(tb.header);
    const match = curBlocks.find((b) => normalizeSectionKey(b.header) === key);
    if (match) {
      // Only pull bracketed performance cues from the template into existing user sections
      const tplCues = tb.lines.map((l) => l.trim()).filter((l) => /^\[[^\]]+\]$/.test(l));
      for (const cue of tplCues.reverse()) {
        if (!match.lines.some((l) => l.trim().toLowerCase() === cue.toLowerCase())) {
          match.lines.unshift(cue);
        }
      }
    } else {
      const outroIdx = curBlocks.findIndex((b) => normalizeSectionKey(b.header).startsWith("outro"));
      if (outroIdx !== -1 && !key.startsWith("outro")) {
        curBlocks.splice(outroIdx, 0, { header: tb.header, lines: [...tb.lines] });
      } else {
        curBlocks.push({ header: tb.header, lines: [...tb.lines] });
      }
    }
  }

  return formatLyricBlocks(curBlocks);
}

/**
 * Applies a suggestion patch to TrackSpec.
 * - mode="amend" (default): merges prompt & lyrics_text safely while keeping existing content.
 * - mode="replace": overwrites prompt & lyrics_text directly.
 */
export function amendSpecPatch(
  current: TrackSpec,
  rawPatch: Record<string, unknown> | Partial<TrackSpec> | undefined,
  mode: "amend" | "replace" = "amend",
): { next: TrackSpec; changedKeys: string[] } {
  if (!rawPatch || typeof rawPatch !== "object") {
    return { next: current, changedKeys: [] };
  }

  // Normalize common alias keys from backend plans
  const normalized: Record<string, unknown> = { ...rawPatch };
  if (normalized.lyrics && !normalized.lyrics_text) normalized.lyrics_text = normalized.lyrics;
  if (normalized.music_prompt && !normalized.prompt) normalized.prompt = normalized.music_prompt;
  if (normalized.style_preset && !normalized.style) normalized.style = normalized.style_preset;

  const next: TrackSpec = { ...current };
  const changedKeys: string[] = [];

  const scalarKeys: Array<keyof TrackSpec> = [
    "title",
    "style",
    "bpm",
    "duration",
    "key",
    "target_lufs",
    "lang",
    "voice_type",
    "voice",
    "video_mode",
    "cover_path",
    "thumbnail_path",
  ];

  for (const k of scalarKeys) {
    const val = normalized[k];
    if (val === undefined || val === null || val === "") continue;
    if (k === "bpm" || k === "duration" || k === "target_lufs") {
      const num = Number(val);
      if (!Number.isNaN(num) && next[k] !== num) {
        (next as unknown as Record<string, unknown>)[k] = num;
        changedKeys.push(k);
      }
    } else if (next[k] !== val) {
      (next as unknown as Record<string, unknown>)[k] = val;
      changedKeys.push(k);
    }
  }

  // Handle prompt (amend vs replace)
  if (typeof normalized.prompt === "string" && normalized.prompt.trim()) {
    const incomingPrompt = normalized.prompt.trim();
    const updatedPrompt =
      mode === "replace" || !current.prompt.trim()
        ? incomingPrompt
        : amendPrompt(current.prompt, incomingPrompt);
    if (updatedPrompt !== next.prompt) {
      next.prompt = updatedPrompt;
      changedKeys.push("prompt");
    }
  }

  // Sync BPM mention inside prompt if BPM changed
  if (changedKeys.includes("bpm") && next.prompt && next.bpm) {
    const syncedPrompt = next.prompt.replace(/\b\d{2,3}\s*BPM\b/gi, `${next.bpm} BPM`);
    if (syncedPrompt !== next.prompt) {
      next.prompt = syncedPrompt;
      if (!changedKeys.includes("prompt")) changedKeys.push("prompt");
    }
  }

  // Handle lyrics_text (amend vs replace)
  if (typeof normalized.lyrics_text === "string" && normalized.lyrics_text.trim()) {
    const incomingLyrics = normalized.lyrics_text.trim();
    const updatedLyrics =
      mode === "replace" || !current.lyrics_text.trim()
        ? incomingLyrics
        : amendLyricsWithTemplate(current.lyrics_text, incomingLyrics);
    if (updatedLyrics !== next.lyrics_text) {
      next.lyrics_text = updatedLyrics;
      changedKeys.push("lyrics_text");
    }
  }

  return { next, changedKeys };
}
