import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { SessionExportSaveRequest, SessionExportSaveResult } from "@boss-harness/protocol";
import { formatCount } from "@boss-harness/shared";
import { ModalSurface } from "./ModalSurface";
import { harnessErrorText } from "../data/harnessBridge";
import { useClipboardCopy } from "../data/clipboardCopy";
import { attemptCurrent, createAttemptToken, invalidateAttempts, startAttempt } from "../data/attemptToken";
import { readExportDefaults, rememberExportDefaults } from "../data/exportDefaults";
import { savedExportResult } from "../data/exportReceipt";
import { shouldFocusExportSave } from "../data/exportSaveFocus";
import "../styles/context-panel.css";
import "../styles/export-dialog.css";

type ExportView = SessionExportSaveRequest["view"];
type ExportFormat = SessionExportSaveRequest["format"];
/** 打开弹窗时固定的导出目标：系统通知切换活动会话时，导出仍属于用户看到的那条会话。 */
export interface ExportTarget { threadId: string; title: string }
type Status =
  | { kind: "idle" }
  | { kind: "saving" }
  | { kind: "canceled" }
  | { kind: "saved"; result: Extract<SessionExportSaveResult, { saved: true }> }
  | { kind: "error"; message: string };

const number = formatCount;

function rpcError(value: unknown): Error | null {
  if (!value || typeof value !== "object" || !("__harnessRpcError" in value)) return null;
  const rpc = (value as { __harnessRpcError?: { code?: unknown; message?: unknown; data?: unknown } }).__harnessRpcError;
  const message = typeof rpc?.message === "string" && rpc.message.trim() ? rpc.message : "内核拒绝了导出请求";
  const error = new Error(message);
  if (typeof rpc?.code === "number") {
    Object.assign(error, { rpcError: true, code: rpc.code, data: rpc.data });
  }
  return error;
}

/**
 * 导出会话（只读）：选择视图、格式与是否包含工具结果明文，经主进程保存对话框写盘。
 * 正文由内核脱敏生成、由主进程直接写入用户选择的文件；本组件只看到文件名与统计。
 * 目标会话由外层在打开弹窗时固定：通知切换活动会话不能改换导出对象。
 */
export function ExportDialog({ target, onClose, branchViews, connected }: {
  target: ExportTarget | null; onClose: () => void; branchViews: boolean; connected: boolean;
}) {
  // 打开时读取上次选择的视图与格式；存储只含两个枚举，不可用时按默认值。
  const [initialDefaults] = useState(readExportDefaults);
  const [view, setView] = useState<ExportView>(initialDefaults.view);
  const [format, setFormat] = useState<ExportFormat>(initialDefaults.format);
  const [includeToolResults, setIncludeToolResults] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);
  const [status, setStatus] = useState<Status>({ kind: "idle" });
  const [revealStatus, setRevealStatus] = useState<"idle" | "shown" | "missing">("idle");
  // 文件名复制回执：只复制主进程回执里的文件名，2 秒后自动过期。
  const clipboard = useClipboardCopy();
  const revealAttempt = useRef(createAttemptToken());
  const version = useRef(0);
  const rootRef = useRef<HTMLDivElement>(null);
  /** 导出回执：系统保存对话框与写盘期间按钮被禁用，结束后（含失败 / 取消）恢复时把焦点交回该按钮。 */
  const saveFocus = useRef<"wait" | "loading" | null>(null);
  const targetId = target?.threadId ?? null;
  // 打开新目标时递增版本，使旧目标尚未返回的回执失效。
  const previousTargetId = useRef(targetId);
  useEffect(() => {
    if (previousTargetId.current === targetId) return;
    previousTargetId.current = targetId;
    version.current += 1;
  }, [targetId]);
  useEffect(() => {
    if (!target) return;
    setStatus({ kind: "idle" }); setIncludeToolResults(false); setAcknowledged(false);
  }, [target?.threadId]);
  // 保存完成或失败后改选项，旧结果不再描述当前选择。
  useEffect(() => {
    setStatus(current => current.kind === "saving" || current.kind === "idle" ? current : { kind: "idle" });
  }, [view, format, includeToolResults, acknowledged]);
  // 辅助操作回执属于当前保存结果；切换目标、重新保存或卸载后，旧请求不能恢复提示。
  useEffect(() => {
    invalidateAttempts(revealAttempt.current);
    setRevealStatus("idle");
    clipboard.reset();
    return () => { invalidateAttempts(revealAttempt.current); };
  }, [status, targetId, clipboard.reset]);
  const saving = status.kind === "saving";
  // 结算导出回执：等按钮真正进入禁用态，再在回到终态、按钮恢复后把焦点交回。
  // 用户已把焦点移到弹窗内其它控件时不抢占。
  useLayoutEffect(() => {
    const pending = saveFocus.current;
    if (!pending) return;
    if (saving) { saveFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    saveFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.exportSave !== undefined;
    const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-export-save]") ?? null;
    if (!shouldFocusExportSave(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [saving]);
  if (!target) return null;
  const { threadId } = target;
  const effectiveView: ExportView = branchViews ? view : "log";
  // 在途请求已按点击时的选项构造；完成前锁定选项与关闭入口，避免界面与文件内容脱节。
  const requestClose = () => { if (!saving) onClose(); };
  const blocked = !connected || !window.boss?.exportSession || saving || (includeToolResults && !acknowledged);
  const save = async () => {
    const mine = ++version.current;
    saveFocus.current = "wait";
    setStatus({ kind: "saving" });
    try {
      const response: unknown = await window.boss.exportSession({ threadId, view: effectiveView, format, includeToolResults,
        acknowledgePlaintext: includeToolResults && acknowledged });
      if (version.current !== mine) return;
      const failure = rpcError(response);
      if (failure) throw failure;
      const result = savedExportResult(response);
      if (!result) throw new Error("导出结果格式无法识别");
      // 记录用户选择的视图，而不是本次界面强制的 effectiveView：无分支会话不应改写偏好。
      if (result.saved) rememberExportDefaults(view, format);
      setStatus(result.saved ? { kind: "saved", result } : { kind: "canceled" });
    } catch (error) {
      if (version.current !== mine) return;
      const message = error instanceof Error && error.message ? harnessErrorText(error) : "导出失败";
      setStatus({ kind: "error", message });
    }
  };
  // 揭示最近一次导出：只按主进程返回的布尔结果给出回执，路径不进入渲染层。
  const reveal = async () => {
    const mine = startAttempt(revealAttempt.current);
    setRevealStatus("idle");
    try {
      const shown = await window.boss?.revealExported?.();
      if (!attemptCurrent(revealAttempt.current, mine)) return;
      setRevealStatus(shown ? "shown" : "missing");
    } catch {
      if (!attemptCurrent(revealAttempt.current, mine)) return;
      setRevealStatus("missing");
    }
  };
  return <ModalSurface title="导出会话" onClose={requestClose} className="context-panel export-dialog export-dialog-surface" closeDisabled={saving}>
    <div className="dialog-form" ref={rootRef}>
      <div className="context-panel-owner" data-export-owner={threadId}><strong>{target.title || "当前会话"}</strong><code>{threadId}</code></div>
      <p className="context-panel-note">导出目标在打开此窗口时确定；即使其他会话的通知切换了背景会话，这里仍导出上面这条。</p>
      <p className="context-panel-source" data-export-note>导出用于复盘与提交问题报告。内核默认脱敏：凭据、令牌、环境变量、本机绝对路径与附件内容不导出；工具结果只保留调用名、执行状态与结果结构，候选人个人信息按工具数据中识别到的字段值打码（未出现在工具数据中的姓名、联系方式可能无法识别，对外发送前请自行核对）。文件由主进程写入你选择的位置。</p>
      {branchViews && <fieldset className="export-options" aria-label="导出范围" disabled={saving}>
        <legend>范围</legend>
        <label className="branch-summary-option"><input type="radio" name="export-view" disabled={saving} checked={view === "branch"} onChange={() => setView("branch")} /><span>当前分支</span></label>
        <label className="branch-summary-option"><input type="radio" name="export-view" disabled={saving} checked={view === "log"} onChange={() => setView("log")} /><span>完整日志（含已切离的分支）</span></label>
      </fieldset>}
      <fieldset className="export-options" aria-label="导出格式" disabled={saving}>
        <legend>格式</legend>
        <label className="branch-summary-option"><input type="radio" name="export-format" disabled={saving} checked={format === "markdown"} onChange={() => setFormat("markdown")} /><span>Markdown（便于阅读与粘贴）</span></label>
        <label className="branch-summary-option"><input type="radio" name="export-format" disabled={saving} checked={format === "html"} onChange={() => setFormat("html")} /><span>HTML（自包含，可用浏览器打开与打印）</span></label>
        <label className="branch-summary-option"><input type="radio" name="export-format" disabled={saving} checked={format === "json"} onChange={() => setFormat("json")} /><span>JSON（结构化，便于工具处理）</span></label>
      </fieldset>
      <label className="branch-summary-option"><input type="checkbox" data-export-include disabled={saving} checked={includeToolResults} onChange={event => { setIncludeToolResults(event.target.checked); setAcknowledged(false); }} /><span>包含工具结果明文</span></label>
      {includeToolResults && <div className="context-panel-warning export-risk" role="alert" data-export-risk>
        <p><strong>风险提示：</strong>工具参数与结果明文可能包含候选人姓名、联系方式、简历正文与平台标识等个人信息。导出文件请仅用于本人复盘，不要上传到公开问题报告或发给无关人员；凭据与本机路径仍会脱敏。</p>
        <label className="branch-summary-option"><input type="checkbox" data-export-ack disabled={saving} checked={acknowledged} onChange={event => setAcknowledged(event.target.checked)} /><span>我了解风险，仍要包含明文</span></label>
      </div>}
      {!connected && <p className="context-panel-warning" role="status">本地内核未连接，暂不能导出。</p>}
      {connected && !window.boss?.exportSession && <p className="context-panel-warning" role="status">当前桌面外壳不支持会话导出，请更新桌面端后重试。</p>}
      {saving && <p className="context-panel-note" role="status">正在导出，完成前选项与关闭入口保持锁定。</p>}
      {status.kind === "saved" && <p className="context-panel-note" role="status" data-export-status="saved">
        已保存为「{status.result.fileName}」（{number(status.result.bytes)} 字节，{number(status.result.exportedTurnCount)} / {number(status.result.turnCount)} 个回合）。
        {status.result.truncated ? "内容超出导出上限，已截断并在文末标注。" : ""}
        {status.result.toolResults === "included" ? "本次包含工具结果明文（已确认）。" : "本次未包含工具结果明文。"}
        脱敏：凭据 {number(status.result.redactions.secrets)} 处、环境变量 {number(status.result.redactions.environment)} 处、本机路径 {number(status.result.redactions.paths)} 处、候选人信息 {number(status.result.redactions.personalInfo)} 处。
      </p>}
      {status.kind === "saved" && status.result.permissionsUnchanged && <p className="context-panel-warning" role="status" data-export-status="permissions">
        文件已写入，但未能把权限收紧为仅本人可读（覆盖已有文件时原权限保持不变）。请检查该文件权限，或换一个位置重新导出。
      </p>}
      {status.kind === "saved" && <p className="context-panel-note" data-export-status="copy-name">
        <button type="button" className="subtle-button" data-export-copy-name
          onClick={() => { void clipboard.copy(status.result.fileName, "export-file"); }}>复制文件名</button>
        {clipboard.feedback?.key === "export-file" && (clipboard.feedback.ok
          ? <span role="status" data-export-copy-feedback="ok">已复制文件名。</span>
          : <span role="alert" data-export-copy-feedback="error">复制失败：{clipboard.feedback.reason}</span>)}
      </p>}
      {status.kind === "saved" && <p className="context-panel-note" data-export-status="reveal">
        <button type="button" className="subtle-button" data-export-reveal
          onClick={() => { void reveal(); }}>在文件夹中显示</button>
        {revealStatus === "shown" && <span role="status" data-export-reveal-status="shown">已在文件管理器中显示。</span>}
        {revealStatus === "missing" && <span role="status" data-export-reveal-status="missing">未能定位文件，请按保存的文件名手动打开。</span>}
      </p>}
      {status.kind === "canceled" && <p className="context-panel-note" role="status" data-export-status="canceled">已取消保存，未写入文件。</p>}
      {status.kind === "error" && <p className="context-panel-warning" role="alert" data-export-status="error">导出失败：{status.message}</p>}
      <div className="dialog-actions">
        <button type="button" className="secondary-button" disabled={saving} onClick={onClose}>关闭</button>
        <button type="button" className="solid-button" data-export-save disabled={blocked} onClick={() => { void save(); }}>{saving ? "正在导出…" : "选择保存位置…"}</button>
      </div>
    </div>
  </ModalSurface>;
}
