import { useLayoutEffect, useRef } from "react";
import type { Ref } from "react";
import type { ToolSummary } from "../data/toolCatalog";
import type { ToolCatalogState } from "../data/harnessBridge";
import { shouldFocusToolCatalogTarget } from "../data/toolCatalogFocus";

export interface ConnectedToolsSectionProps {
  tools: ToolSummary[];
  state: ToolCatalogState;
  error?: string;
  preview?: boolean;
  onRefresh?: () => void;
  headingRef?: Ref<HTMLHeadingElement>;
}

const badgeStyle = {
  display: "inline-flex",
  alignItems: "center",
  minHeight: 22,
  padding: "2px 8px",
  border: "1px solid var(--border-color)",
  borderRadius: 999,
  color: "var(--text-muted)",
  fontSize: 11,
  lineHeight: 1.4,
} as const;

export function ConnectedToolsSection({ tools, state, error = "", preview = false, onRefresh, headingRef }: ConnectedToolsSectionProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  const refresh = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);

  useLayoutEffect(() => {
    if (!restoreFocus.current || state === "loading") return;
    restoreFocus.current = false;
    const active = document.activeElement;
    const refreshPresent = refresh.current !== null;
    const onRefreshTrigger = active === refresh.current;
    if (!shouldFocusToolCatalogTarget(refreshPresent, active === document.body, onRefreshTrigger)) return;
    (refresh.current ?? heading.current)?.focus();
  }, [state, tools.length]);

  const refreshAvailable = Boolean(onRefresh && !preview);
  const hasTools = tools.length > 0;
  const status = state === "loading"
    ? "正在读取工具清单…"
    : state === "error"
      ? `工具清单读取失败${error ? `：${error}` : ""}。读取没有完成，不代表内核没有可用工具。`
      : state === "empty"
        ? "内核当前没有声明可用工具。"
        : state === "unavailable"
          ? preview ? "浏览器预览未连接工具。启动桌面端后显示实际工具清单。" : "连接尚未就绪，暂时无法读取工具清单。"
          : hasTools ? "" : "工具清单为空。";

  return <section aria-labelledby="connected-tools-heading" data-connected-tools-section>
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, marginBottom: 14 }}>
      <h2
        id="connected-tools-heading"
        className="page-section-title"
        ref={node => { heading.current = node; if (typeof headingRef === "function") headingRef(node); else if (headingRef) headingRef.current = node; }}
        tabIndex={-1}
        style={{ marginBottom: 0 }}
      >
        已连接工具 <span>{state === "ready" || state === "empty" ? tools.length : "—"}</span>
      </h2>
      {refreshAvailable && <button
        type="button"
        className="subtle-button"
        aria-label="重新读取工具清单"
        data-tool-catalog-refresh
        disabled={state === "loading"}
        ref={refresh}
        onClick={() => { restoreFocus.current = true; onRefresh?.(); }}
      >
        {state === "loading" ? "正在读取…" : "重新读取"}
      </button>}
    </div>
    {status && <p
      role={state === "error" ? "alert" : "status"}
      aria-live={state === "error" ? "assertive" : "polite"}
      data-tool-catalog-state={state}
      style={{ color: state === "error" ? "var(--accent-error)" : "var(--text-faint)", fontSize: 12, lineHeight: 1.7, margin: hasTools ? "0 0 12px" : "0 0 4px", padding: hasTools ? 0 : "18px 0" }}
    >{status}</p>}
    {hasTools && <div role="list" aria-label="已连接工具" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 280px), 1fr))", gap: 10 }}>
      {tools.map(tool => <article
        role="listitem"
        key={tool.name}
        data-tool-name={tool.name}
        style={{ minWidth: 0, padding: 14, border: "1px solid var(--border-color)", borderRadius: 12, background: "var(--panel-bg)" }}
      >
        <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 10 }}>
          <strong style={{ minWidth: 0, color: "var(--text-main)", font: "12px var(--font-mono)", overflowWrap: "anywhere" }}>{tool.name}</strong>
          <span style={{ ...badgeStyle, flexShrink: 0, color: tool.readOnly ? "var(--accent-green)" : "var(--accent-warning)", borderColor: tool.readOnly ? "color-mix(in srgb, var(--accent-green) 38%, var(--border-color))" : "color-mix(in srgb, var(--accent-warning) 38%, var(--border-color))" }}>
            {tool.readOnly ? "只读" : tool.requiresApproval ? "逐次授权" : "可写"}
          </span>
        </div>
        {tool.description && <p style={{ color: "var(--text-faint)", fontSize: 11, lineHeight: 1.65, margin: "8px 0 0", overflowWrap: "anywhere" }}>{tool.description}</p>}
        {tool.executionMode && <div style={{ display: "flex", gap: 6, marginTop: 10 }}>
          <span style={badgeStyle}>{tool.executionMode === "sequential" ? "串行" : "并行"}</span>
        </div>}
      </article>)}
    </div>}
  </section>;
}
