import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { formatCount } from "@boss-harness/shared";
import type { ToolResultReadResponse, ToolResultReference } from "@boss-harness/protocol";
import { MAX_WHOLE_RESULT_CHARS, readToolResultChunk, readWholeToolResult } from "../data/toolResultReads";
import { useClipboardCopy } from "../data/clipboardCopy";
import { harnessErrorText } from "../data/harnessBridge";
import { shouldFocusToolPage } from "../data/toolPageFocus";
import { shouldFocusToolCopy } from "../data/toolCopyFocus";
import "../styles/tool-result-details.css";

/** 分段读取的触发按钮；回执按它定位并交回焦点。 */
type PageTrigger = "first" | "prev" | "next";

/** 字符数按简体中文区域分组，不随系统区域变成其他分组方式。 */
const number = formatCount;

export function ToolResultDetails({ output, resultRef }: { output?: string; resultRef?: ToolResultReference }) {
  if (resultRef) return <ChunkedResult key={`${resultRef.threadId}:${resultRef.itemId}:${resultRef.sha256}`} reference={resultRef} />;
  return output ? <details className="tool-source-output tool-result-details"><summary>查看结构化结果</summary><pre>{output}</pre></details> : null;
}

function ChunkedResult({ reference }: { reference: ToolResultReference }) {
  const [chunk, setChunk] = useState<ToolResultReadResponse | null>(null);
  const [position, setPosition] = useState(0);
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [copying, setCopying] = useState(false);
  const [copyProgress, setCopyProgress] = useState<{ loaded: number; total: number } | null>(null);
  const [copyNote, setCopyNote] = useState("");
  const clipboard = useClipboardCopy();
  const requestId = useRef(0);
  const copyRequestId = useRef(0);
  const copyAbort = useRef<AbortController | null>(null);
  /** 分段读取回执：读取期间按钮被禁用，结束后（含失败）恢复时把焦点交回触发按钮。 */
  const pageFocus = useRef<{ trigger: PageTrigger; phase: "wait" | "loading" } | null>(null);
  /** 整体复制回执：复制期间按钮被禁用，结束后（含失败）恢复时把焦点交回该按钮。 */
  const copyFocus = useRef<"wait" | "loading" | null>(null);
  const controlsRef = useRef<HTMLDivElement>(null);
  useEffect(() => () => {
    requestId.current += 1;
    copyRequestId.current += 1;
    // 组件卸载后不再需要结果：中止分段读取，避免离开会话后继续发起请求。
    copyAbort.current?.abort();
  }, []);
  useLayoutEffect(() => {
    const pending = pageFocus.current;
    if (!pending) return;
    // 先见到读取态，再等它结束：按钮在读取期间禁用，不能在禁用时结算。
    if (loading) { pageFocus.current = { trigger: pending.trigger, phase: "loading" }; return; }
    if (pending.phase !== "loading") return;
    pageFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.toolPage === pending.trigger;
    const button = controlsRef.current?.querySelector<HTMLButtonElement>(`[data-tool-page="${pending.trigger}"]`) ?? null;
    // 读取结束后焦点退回页面根部或仍在该按钮时接管；翻到末尾按钮禁用、用户已移到别处时不抢占。
    if (!shouldFocusToolPage(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [loading]);
  useLayoutEffect(() => {
    const pending = copyFocus.current;
    if (!pending) return;
    // 先见到复制态，再等它结束：按钮在复制期间禁用，不能在禁用时结算。
    if (copying) { copyFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    copyFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.toolCopy !== undefined;
    const button = controlsRef.current?.querySelector<HTMLButtonElement>("[data-tool-copy]") ?? null;
    // 复制结束后焦点退回页面根部或仍在该按钮时接管；用户已移到别处时不抢占。
    if (!shouldFocusToolCopy(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [copying]);

  async function read(index: number, cursor: string | undefined, expectedOffset?: number) {
    const id = ++requestId.current;
    setLoading(true);
    setError("");
    try {
      const next = await readToolResultChunk(reference, cursor);
      if (id !== requestId.current) return;
      if (expectedOffset !== undefined && next.offset !== expectedOffset) throw new Error("结果分段顺序已变化，请重新读取第一段");
      setChunk(next);
      setPosition(index);
      setCursors(previous => [...previous.slice(0, index), cursor]);
    } catch (problem) {
      if (id === requestId.current) setError(harnessErrorText(problem));
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }

  const end = chunk ? chunk.offset + Array.from(chunk.text).length : 0;
  const copyKey = `${reference.threadId}:${reference.itemId}:${reference.sha256}:whole`;
  const copyFeedback = clipboard.feedback?.key === copyKey ? clipboard.feedback : null;
  const validLength = Number.isSafeInteger(reference.characterLength) && reference.characterLength >= 1;
  const copyTooLarge = !validLength || reference.characterLength > MAX_WHOLE_RESULT_CHARS;
  const copyTitle = !validLength
    ? "结果引用无效，无法整体复制"
    : copyTooLarge
      ? `结果共 ${number(reference.characterLength)} 字符，超过整体复制上限 ${number(MAX_WHOLE_RESULT_CHARS)} 字符`
      : "读取并复制完整结构化结果";

  async function copyWhole() {
    const id = ++copyRequestId.current;
    const controller = new AbortController();
    copyAbort.current = controller;
    setCopying(true);
    setCopyProgress({ loaded: 0, total: reference.characterLength });
    setCopyNote("");
    setError("");
    try {
      const text = await readWholeToolResult(reference, {
        signal: controller.signal,
        onProgress: (loaded, total) => {
          if (id === copyRequestId.current) setCopyProgress({ loaded, total });
        },
      });
      if (id !== copyRequestId.current) return;
      // 读取阶段结束：隐藏取消入口，避免在写入剪贴板期间取消却已复制成功。
      setCopyProgress(null);
      await clipboard.copy(text, copyKey);
    } catch (problem) {
      // 主动取消或组件卸载：不显示为读取失败，也不写入任何部分内容。
      if (id !== copyRequestId.current || controller.signal.aborted) return;
      setError(harnessErrorText(problem));
    } finally {
      if (copyAbort.current === controller) copyAbort.current = null;
      if (id === copyRequestId.current) {
        setCopying(false);
        setCopyProgress(null);
      }
    }
  }

  function cancelCopy() {
    const controller = copyAbort.current;
    if (!controller || controller.signal.aborted) return;
    // 用户明确取消：不再把焦点交回「复制完整结果」。
    copyFocus.current = null;
    controller.abort();
    // 让被取消的循环不再写状态；立即恢复界面，剩余分段不会再被请求。
    copyRequestId.current += 1;
    copyAbort.current = null;
    setCopying(false);
    setCopyProgress(null);
    setCopyNote("已取消整体复制，未写入剪贴板。");
  }

  return <details className="tool-source-output tool-result-segments tool-result-details">
    <summary>查看完整结构化结果（分段）</summary>
    <p>共 {number(reference.characterLength)} 字符，按需读取。每次最多显示 16,384 字符。</p>
    <div className="tool-result-controls" ref={controlsRef}>
      <button type="button" data-tool-page="first" disabled={loading || copying} onClick={() => { pageFocus.current = { trigger: "first", phase: "wait" }; void read(0, undefined, 0); }}>读取第一段</button>
      <button type="button" data-tool-page="prev" disabled={loading || copying || !chunk || position === 0} onClick={() => { pageFocus.current = { trigger: "prev", phase: "wait" }; void read(position - 1, cursors[position - 1]); }}>上一段</button>
      <button type="button" data-tool-page="next" disabled={loading || copying || !chunk?.nextCursor} onClick={() => { pageFocus.current = { trigger: "next", phase: "wait" }; chunk?.nextCursor && void read(position + 1, chunk.nextCursor, end); }}>下一段</button>
      <button type="button" data-tool-copy disabled={loading || copying || copyTooLarge} title={copyTitle} onClick={() => { copyFocus.current = "wait"; void copyWhole(); }}>{copying ? "正在读取…" : "复制完整结果"}</button>
      {copying && copyProgress && <button type="button" onClick={cancelCopy}>取消</button>}
    </div>
    <div role="status">{loading ? "正在读取…" : chunk ? `字符 ${number(chunk.offset + 1)}–${number(end)} / ${number(reference.characterLength)}${chunk.nextCursor ? "" : " · 已到末尾"}` : "点击读取第一段查看内容"}</div>
    {copying && copyProgress && <div role="status">正在读取 {number(copyProgress.loaded)} / {number(copyProgress.total)} 字符…</div>}
    {copyNote && <div role="status">{copyNote}</div>}
    {copyFeedback && <div role="status" style={{ fontSize: 11, color: copyFeedback.ok ? "var(--accent-green)" : "var(--text-muted)" }}>{copyFeedback.ok ? `已复制 ${number(reference.characterLength)} 字符` : `复制失败：${copyFeedback.reason}`}</div>}
    {copyTooLarge && <p className="tool-result-note">{validLength ? `结果超过整体复制上限（${number(MAX_WHOLE_RESULT_CHARS)} 字符），请分段查看。` : "结果引用无效，请分段查看。"}</p>}
    {error && <p role="alert">{error}</p>}
    {chunk && <pre>{chunk.text}</pre>}
  </details>;
}
