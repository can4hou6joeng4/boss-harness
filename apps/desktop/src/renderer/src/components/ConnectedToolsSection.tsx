import { useLayoutEffect, useRef } from "react";
import type { Ref } from "react";
import { toolAnnotationHints, type ToolSummary } from "../data/toolCatalog";
import type { ToolCatalogState } from "../data/harnessBridge";
import { shouldFocusToolCatalogTarget } from "../data/toolCatalogFocus";
import "../styles/connected-tools.css";

export interface ConnectedToolsSectionProps {
  tools: ToolSummary[];
  state: ToolCatalogState;
  error?: string;
  preview?: boolean;
  onRefresh?: () => void;
  headingRef?: Ref<HTMLHeadingElement>;
}

export function ConnectedToolsSection({ tools, state, error = "", preview = false, onRefresh, headingRef }: ConnectedToolsSectionProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  const refresh = useRef<HTMLButtonElement>(null);
  const toolFocus = useRef<"wait" | "loading" | null>(null);

  useLayoutEffect(() => {
    const pending = toolFocus.current;
    if (!pending) return;
    if (state === "loading") { toolFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    toolFocus.current = null;
    const active = document.activeElement;
    const idle = active === null || active === document.body;
    const onTrigger = active === refresh.current || (active instanceof HTMLElement && active.dataset.toolCatalogRefresh !== undefined);
    const button = refresh.current;
    if (button !== null && !button.disabled) {
      if (!shouldFocusToolCatalogTarget(true, idle, onTrigger)) return;
      button.focus();
      return;
    }
    if (tools.length === 0) return;
    if (!shouldFocusToolCatalogTarget(heading.current !== null, idle, onTrigger)) return;
    heading.current?.focus();
  }, [state, tools.length]);

  const loading = state === "loading";
  const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty" || loading));
  const triggerRefresh = () => {
    if (loading || toolFocus.current !== null) return;
    toolFocus.current = "wait";
    onRefresh?.();
  };
  const hasTools = tools.length > 0;
  const unavailableText = preview
    ? "浏览器预览未连接工具。启动桌面端后显示实际工具清单。"
    : "连接尚未就绪，暂时无法读取工具清单。";
  const politeText = loading
    ? "正在读取工具清单…"
    : state === "empty"
      ? "内核当前没有声明可用工具。"
      : state === "unavailable"
        ? unavailableText
        : "";

  return <section className="connected-tools-surface" aria-labelledby="connected-tools-heading" aria-busy={loading || undefined} data-connected-tools-section>
    <div className="connected-tools-heading">
      <h2
        id="connected-tools-heading"
        className="page-section-title connected-tools-title"
        ref={node => { heading.current = node; if (typeof headingRef === "function") headingRef(node); else if (headingRef) headingRef.current = node; }}
        tabIndex={-1}
      >
        已连接工具 <span>{state === "ready" || state === "empty" ? tools.length : "—"}</span>
      </h2>
      {refreshAvailable && <button
        type="button"
        className="subtle-button connected-tools-refresh"
        aria-label="重新读取工具清单"
        aria-busy={loading || undefined}
        data-tool-catalog-refresh
        ref={refresh}
        disabled={loading}
        onClick={triggerRefresh}
      >
        {loading ? "正在读取…" : "重新读取"}
      </button>}
    </div>
    <div className="connected-tools-status" data-tool-catalog-state={state}>
      <span className="connected-tools-state connected-tools-state-polite" role="status" aria-live="polite" aria-atomic="true">
        {politeText}
      </span>
      <span className="connected-tools-state connected-tools-state-error" role="alert" aria-live="assertive" aria-atomic="true">
        {state === "error" ? <>工具清单读取失败{error ? `：${error}` : ""}。这只表示读取没有完成，不代表内核没有可用工具；请稍后重试。</> : null}
      </span>
    </div>
    {hasTools && <div className="connected-tools-list" role="list" aria-label="已连接工具">
      {tools.map(tool => {
        const annotationHints = toolAnnotationHints(tool.annotations);
        return <article
          role="listitem"
          key={tool.name}
          data-tool-name={tool.name}
          className="connected-tools-card"
        >
          <div className="connected-tools-card-heading">
            <strong className="connected-tools-name">{tool.name}</strong>
            {tool.title && tool.title !== tool.name && <span className="connected-tools-badge">{tool.title}</span>}
            <span className={`connected-tools-badge connected-tools-permission ${tool.requiresApproval ? "requires-approval" : tool.readOnly ? "is-read-only" : "is-writable"}`}>
              {tool.requiresApproval ? "逐次授权" : tool.readOnly ? "只读" : "可写"}
            </span>
          </div>
          {tool.description && <p className="connected-tools-description">{tool.description}</p>}
          {(tool.executionMode || annotationHints.length > 0) && <div className="connected-tools-execution">
            {tool.executionMode && <span className="connected-tools-badge connected-tools-mode">{tool.executionMode === "sequential" ? "串行" : "并行"}</span>}
            {annotationHints.map(hint => <span key={hint} className="connected-tools-badge connected-tools-mode">{hint}</span>)}
          </div>}
        </article>;
      })}
    </div>}
  </section>;
}
