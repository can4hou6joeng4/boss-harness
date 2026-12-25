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
  const restoreFocus = useRef<"wait" | "loading" | null>(null);

  useLayoutEffect(() => {
    const pending = restoreFocus.current;
    if (!pending) return;
    if (state === "loading") { restoreFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    restoreFocus.current = null;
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
  const politeStatus = state === "error" ? "" : status;
  const assertiveStatus = state === "error" ? status : "";
  const statusClass = `connected-tools-status${hasTools ? " connected-tools-status--with-tools" : ""}`;

  const triggerRefresh = () => {
    if (loading || restoreFocus.current !== null) return;
    restoreFocus.current = "wait";
    onRefresh?.();
  };

  const setHeading = (node: HTMLHeadingElement | null) => {
    heading.current = node;
    if (typeof headingRef === "function") headingRef(node);
    else if (headingRef) headingRef.current = node;
  };

  return <section aria-labelledby="connected-tools-heading" aria-busy={loading || undefined} data-connected-tools-section>
    <div className="connected-tools-head">
      <h2
        id="connected-tools-heading"
        className="page-section-title connected-tools-heading"
        ref={setHeading}
        tabIndex={-1}
      >
        已连接工具 <span>{state === "ready" || state === "empty" ? tools.length : "—"}</span>
      </h2>
      {refreshAvailable && <button
        type="button"
        className="subtle-button"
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
    <p
      role="status"
      aria-live="polite"
      aria-atomic="true"
      data-tool-catalog-state={state}
      className={`${statusClass}${politeStatus ? "" : " connected-tools-status--empty"}`}
    >{politeStatus}</p>
    <p
      role="alert"
      aria-live="assertive"
      aria-atomic="true"
      data-tool-catalog-alert
      className={`${statusClass} connected-tools-status--error${assertiveStatus ? "" : " connected-tools-status--empty"}`}
    >{assertiveStatus}</p>
    {hasTools && <div role="list" aria-label="已连接工具" className="connected-tools-list">
      {tools.map(tool => <article
        role="listitem"
        key={tool.name}
        data-tool-name={tool.name}
        className="connected-tools-card"
      >
        <div className="connected-tools-card-head">
          <strong className="connected-tools-name">{tool.name}</strong>
          <span className={`connected-tools-badge ${tool.requiresApproval || !tool.readOnly ? "connected-tools-badge--guarded" : "connected-tools-badge--readonly"}`}>
            {tool.requiresApproval ? "逐次授权" : tool.readOnly ? "只读" : "可写"}
          </span>
        </div>
        {tool.description && <p className="connected-tools-description">{tool.description}</p>}
        {tool.executionMode && <div className="connected-tools-mode">
          <span className="connected-tools-badge">{tool.executionMode === "sequential" ? "串行" : "并行"}</span>
        </div>}
      </article>)}
    </div>}
  </section>;
}
