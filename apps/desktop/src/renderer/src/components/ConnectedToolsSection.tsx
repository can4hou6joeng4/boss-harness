import { useLayoutEffect, useRef } from "react";
import type { Ref } from "react";
import type { ToolSummary } from "../data/toolCatalog";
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

  return <section className="connected-tools-surface" aria-labelledby="connected-tools-heading" data-connected-tools-section>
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
      className={`connected-tools-state connected-tools-state-${state}${hasTools ? " connected-tools-state-with-tools" : ""}`}
    >{status}</p>}
    {hasTools && <div className="connected-tools-list" role="list" aria-label="已连接工具">
      {tools.map(tool => <article
        role="listitem"
        key={tool.name}
        data-tool-name={tool.name}
        className="connected-tools-card"
      >
        <div className="connected-tools-card-heading">
          <strong className="connected-tools-name">{tool.name}</strong>
          <span className={`connected-tools-badge connected-tools-permission ${tool.readOnly ? "is-read-only" : tool.requiresApproval ? "requires-approval" : "is-writable"}`}>
            {tool.readOnly ? "只读" : tool.requiresApproval ? "逐次授权" : "可写"}
          </span>
        </div>
        {tool.description && <p className="connected-tools-description">{tool.description}</p>}
        {tool.executionMode && <div className="connected-tools-execution">
          <span className="connected-tools-badge connected-tools-mode">{tool.executionMode === "sequential" ? "串行" : "并行"}</span>
        </div>}
      </article>)}
    </div>}
  </section>;
}
