import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { formatCount } from "@boss-harness/shared";
import type { WorkspaceInstructionsState, WorkspaceInstructionsText } from "@boss-harness/protocol";
import { harnessErrorText, readWorkspaceInstructions } from "../data/harnessBridge";
import { workspaceInstructionBytesOf, workspaceInstructionDigestOf, workspaceInstructionStatusOf } from "../data/workspaceInstructions";
import { shouldFocusInstructionsEntry } from "../data/instructionsFocus";
import { WorkspaceInstructionsEditor } from "./WorkspaceInstructionsEditor";
import "../styles/workspace-instructions.css";

export interface WorkspaceInstructionsSectionProps {
  /** 内核声明 workspaceInstructionsEdit 时才提供状态与编辑入口。 */
  editable: boolean;
  connected: boolean;
  preview: boolean;
  /** 未保存状态交给外层页面，离开页面前提示，避免整块卸载时静默丢稿。 */
  onDirtyChange?: (dirty: boolean) => void;
  /** 保存在途状态交给外层，完成前不得离开页面。 */
  onSavingChange?: (saving: boolean) => void;
}

const STATUS_TEXT: Record<WorkspaceInstructionsState["status"], string> = {
  loaded: "已加载",
  empty: "文件为空，未注入",
  too_large: "超过上限，已忽略",
  unreadable: "无法读取（需普通 UTF-8 文件且不是符号链接），已忽略",
};
const number = formatCount;

/**
 * 「技能与工具」页的工作区常驻说明：没有活动会话也能查看状态并编辑，
 * 复用上下文面板的编辑器；写入规则仍由内核裁定。
 */
export function WorkspaceInstructionsSection(props: WorkspaceInstructionsSectionProps) {
  const [info, setInfo] = useState<WorkspaceInstructionsText | null>(null);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [reload, setReload] = useState(0);
  /** 关闭内联编辑器回执：编辑入口重新出现且可用后把焦点交回该按钮。 */
  const closeFocus = useRef(false);
  const sectionRef = useRef<HTMLElement>(null);
  const reportDirty = props.onDirtyChange;
  // 页面切换会卸载整块内容：离开时撤销未保存标记，避免下次进入仍被旧状态拦截。
  useEffect(() => {
    if (!reportDirty) return;
    return () => reportDirty(false);
  }, [reportDirty]);
  useEffect(() => {
    setInfo(null); setError("");
    // 断连或能力声明消失时没有在途读取，复位读取态后再返回。
    if (!props.editable || !props.connected) { setReading(false); return; }
    let active = true;
    setReading(true);
    readWorkspaceInstructions().then(value => {
      if (!active) return;
      if (!value || typeof value.path !== "string" || workspaceInstructionStatusOf(value.status) === null
        || workspaceInstructionBytesOf(value.bytes) === undefined
        || workspaceInstructionDigestOf(value.digest) === undefined
        || typeof value.limitBytes !== "number" || !Number.isSafeInteger(value.limitBytes) || value.limitBytes < 0) {
        setError("内核返回的工作区说明状态无法识别。");
        return;
      }
      setInfo(value);
    }).catch(cause => { if (active) setError(`读取工作区说明失败：${harnessErrorText(cause)}`); })
      .finally(() => { if (active) setReading(false); });
    return () => { active = false; };
  }, [props.editable, props.connected, reload]);
  useLayoutEffect(() => {
    if (editing || !closeFocus.current) return;
    // 读取期间编辑入口禁用：等读取结束、按钮可用后再结算。
    if (!props.editable || !props.connected || reading) return;
    closeFocus.current = false;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.instructionsEdit !== undefined;
    const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-instructions-edit]") ?? null;
    // 编辑器关闭后焦点退回页面根部或仍在该入口时接管；用户已移到别处时不抢占。
    if (!shouldFocusInstructionsEntry(button !== null, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [editing, reading, props.editable, props.connected]);
  return <section className="workspace-instructions-section" aria-labelledby="workspace-instructions-heading" ref={sectionRef}>
    <div className="page-section-head">
      <h2 className="page-section-title" id="workspace-instructions-heading">工作区常驻说明</h2>
      {props.editable && !editing && <button type="button" className="subtle-button" data-instructions-edit onClick={() => setEditing(true)} disabled={!props.connected || reading}>{info ? "编辑工作区说明…" : "添加工作区说明…"}</button>}
    </div>
    {!props.editable && <div className="page-tool-empty">{props.preview ? "浏览器预览未连接工作区说明。启动桌面端后可查看或保存。" : "当前内核未声明工作区说明读取能力。"}</div>}
    {props.editable && !props.connected && <div className="page-tool-empty">连接本地 Harness 后可查看或保存工作区说明。</div>}
    {props.editable && props.connected && reading && !info && <div className="page-tool-empty">正在读取工作区说明…</div>}
    {props.editable && error && <p className="page-tool-empty" role="alert">{error}</p>}
    {info && <p className="workspace-instructions-status">生效文件：<code>{info.path}</code> · {STATUS_TEXT[info.status]}{info.bytes === null ? "" : `（${number(info.bytes)} 字节，上限 ${number(info.limitBytes)}）`}</p>}
    {/* 能力声明在断连期间暂时消失，保持已打开的编辑器挂载以保留草稿。 */}
    {(props.editable || editing) && <WorkspaceInstructionsEditor open={editing} connected={props.connected} onClose={() => { closeFocus.current = true; setEditing(false); }} onSaved={() => setReload(previous => previous + 1)} onDirtyChange={reportDirty} onSavingChange={props.onSavingChange} />}
    <p className="page-empty-note">内容作为每回合的上下文注入，最多 8 KiB；不改变工具权限、审批要求或只读限制，保存后下一回合生效。</p>
  </section>;
}
