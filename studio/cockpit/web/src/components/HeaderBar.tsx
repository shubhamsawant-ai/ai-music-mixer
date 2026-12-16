import type { LlmModelsResponse } from "../types/studio";

interface HeaderBarProps {
  aceOnline: boolean;
  llmInfo: LlmModelsResponse | null;
  llmReachable?: boolean;
  threadCount: number;
  onSelectLlm: (provider: string, model: string) => void;
  onRefresh: () => void;
}

export function HeaderBar({
  aceOnline,
  llmInfo,
  llmReachable,
  threadCount,
  onSelectLlm,
  onRefresh,
}: HeaderBarProps) {
  const provider = llmInfo?.active_provider || "none";
  const model = llmInfo?.active_model || "";
  const models =
    provider === "ollama"
      ? llmInfo?.ollama?.models || []
      : provider === "gemini"
        ? llmInfo?.gemini?.models || []
        : [];
  const isLlmOnline =
    provider !== "none" && (llmReachable !== undefined ? llmReachable : true);

  return (
    <header>
      <div className="brand">
        <span>MFX Studio Cockpit</span>
        <span className="tag">React + LangGraph</span>
      </div>
      <div className="health-bar">
        <div className="pill">
          <span className={`dot ${aceOnline ? "ok" : "warn"}`} />
          <span>ACE-Step: {aceOnline ? "online" : "offline"}</span>
        </div>

        <div className="pill">
          <span className={`dot ${isLlmOnline ? "ok" : "warn"}`} />
          <select
            style={{ width: "auto", padding: "2px 6px" }}
            value={provider}
            onChange={(e) => {
              const nextProv = e.target.value;
              const nextList =
                nextProv === "ollama"
                  ? llmInfo?.ollama?.models || []
                  : nextProv === "gemini"
                    ? llmInfo?.gemini?.models || []
                    : [];
              onSelectLlm(nextProv, nextList[0]?.id || "");
            }}
          >
            <option value="ollama">Local (Ollama)</option>
            <option value="gemini">Cloud (Gemini)</option>
            <option value="none">Offline</option>
          </select>
          {models.length > 0 && (
            <select
              style={{ width: "auto", padding: "2px 6px", maxWidth: 220 }}
              value={model}
              onChange={(e) => onSelectLlm(provider, e.target.value)}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
          )}
          {provider !== "none" && !isLlmOnline && (
            <span style={{ fontSize: 11, color: "#fbbf24" }}>(unreachable)</span>
          )}
        </div>

        <div className="pill">
          Threads: <strong>{threadCount}</strong>
        </div>
        <button type="button" onClick={onRefresh}>
          Refresh
        </button>
      </div>
    </header>
  );
}
