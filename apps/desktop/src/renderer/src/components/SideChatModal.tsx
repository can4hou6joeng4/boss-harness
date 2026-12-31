import React, { useState, useRef, useEffect, useLayoutEffect } from "react";
import { codePointLength } from "@boss-harness/shared";
import { harnessErrorText } from "../data/harnessBridge";
import { MAX_MESSAGE_TEXT_LENGTH } from "../data/composerDraft";
import { quickAskNotice, type SessionStartOutcome } from "../data/sessionStart";
import { attemptCurrent, createAttemptToken, invalidateAttempts, startAttempt } from "../data/attemptToken";
import { currentShortcutLabel } from "../data/shortcutLabels";
import { shouldFocusSideChatComposer } from "../data/sideChatSendFocus";
import { IconClose, IconSend, IconChat } from "./Icons";
import "../styles/sidechat.css";

export interface SideChatModalProps {
  isOpen: boolean;
  onClose: () => void;
  /** 已连接本地内核：提问会创建真实会话并发送，不在本地生成任何回复。 */
  connected: boolean;
  /** 浏览器预览（没有桌面桥）时保留演示交互，并始终标注为示例。 */
  preview: boolean;
  /** 正在创建会话；用于禁止重复提交。 */
  busy?: boolean;
  /** 提交问题；会话是否建立与消息是否送达分开返回，弹窗据此给出准确提示。 */
  onAsk?: (question: string) => Promise<SessionStartOutcome>;
}

interface SideMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
}

const UNCONFIRMED_SUBMIT_NOTICE = "上次提问在关闭时结果尚未确认；输入已保留，请先在会话列表核对会话是否已创建，不会自动重试。";

/** 浏览器预览用的示例回复；不调用模型。 */
const PREVIEW_REPLY = "示例提示：招聘判断应附上履历依据与待确认问题。此窗口未调用模型，内容仅用于预览。";

export const SideChatModal: React.FC<SideChatModalProps> = ({ isOpen, onClose, connected, preview, busy = false, onAsk }) => {
  const live = !preview;
  const [messages, setMessages] = useState<SideMessage[]>([]);
  const [inputText, setInputText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState("");

  const inputRef = useRef<HTMLInputElement>(null);
  // 等待回执时仍可编辑；即使编辑后改回原文，也不能清掉用户重新接手的草稿。
  const inputVersion = useRef(0);
  // 关闭期间在途提交的结果必须丢弃，否则会写进重新打开后的界面。
  const attempts = useRef(createAttemptToken());
  const submitInFlight = useRef(false);
  useEffect(() => {
    if (!isOpen) return;
    const previous = document.activeElement as HTMLElement | null;
    inputRef.current?.focus();
    return () => { if (previous?.isConnected) previous.focus(); };
  }, [isOpen]);

  // 每次关闭都作废在途回执并清掉旧提示；若关闭时提交仍未确认，记下一次性的静态提示，
  // 下次打开时提示用户先核对会话且不会自动重试；输入正文保留，便于继续编辑。
  useEffect(() => {
    if (isOpen) return;
    if (submitInFlight.current) {
      submitInFlight.current = false;
      setNotice(UNCONFIRMED_SUBMIT_NOTICE);
    } else {
      setNotice("");
    }
    invalidateAttempts(attempts.current);
    setSubmitting(false);
  }, [isOpen]);
  /** 发送回执：提交期间按钮禁用，结束后把焦点交回输入框。 */
  const sendFocus = useRef<"wait" | "loading" | null>(null);
  useLayoutEffect(() => {
    const pending = sendFocus.current;
    if (!pending) return;
    if (!isOpen) { sendFocus.current = null; return; }
    if (submitting) { sendFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    sendFocus.current = null;
    const input = inputRef.current;
    const active = document.activeElement;
    const onComposer = active === input || (active instanceof HTMLElement && active.dataset.sideChatSend !== undefined);
    if (!shouldFocusSideChatComposer(input !== null, active === null || active === document.body, onComposer)) return;
    input?.focus();
  }, [isOpen, submitting]);

  if (!isOpen) return null;

  const question = inputText.trim();
  const tooLong = codePointLength(question) > MAX_MESSAGE_TEXT_LENGTH;
  const blocked = live && !connected;
  const canSubmit = question.length > 0 && !tooLong && !submitting && !busy && !blocked;

  const handleSend = async () => {
    if (!canSubmit) return;
    if (!live) {
      // 仅浏览器预览保留演示回复，并明确标注为示例。
      setInputText("");
      setMessages(previous => [...previous,
        { id: `u-${Date.now()}`, role: "user", text: question },
        { id: `a-${Date.now()}`, role: "assistant", text: PREVIEW_REPLY }]);
      return;
    }
    const token = startAttempt(attempts.current);
    const submittedInputVersion = inputVersion.current;
    sendFocus.current = "wait";
    submitInFlight.current = true;
    setSubmitting(true);
    setNotice("");
    try {
      const outcome = await onAsk?.(question);
      // 等待期间弹窗被关闭（或已发起新提交）：这次结果不再属于当前界面。
      if (!attemptCurrent(attempts.current, token)) return;
      submitInFlight.current = false;
      if (outcome?.status === "started") {
        if (inputVersion.current !== submittedInputVersion) {
          setNotice(`问题已提交到会话「${outcome.session.title}」；新编辑的输入已保留，回复请在该会话查看。`);
        } else {
          setInputText("");
          onClose();
        }
        return;
      }
      // 会话已建立但问题没送达时，提示必须指向已经存在的会话；只有 failed 才是没建成。
      setNotice(quickAskNotice(outcome ?? { status: "failed" }) ?? "未能创建会话；输入已保留，不会自动重试。");
    } catch (cause) {
      if (!attemptCurrent(attempts.current, token)) return;
      submitInFlight.current = false;
      setNotice(`提问失败：${harnessErrorText(cause)}。输入已保留，不会自动重试。`);
    } finally {
      // 过期回执不能复位新一轮提交的忙碌态，也不能清掉关闭时记下的未确认标记。
      if (attemptCurrent(attempts.current, token)) { submitInFlight.current = false; setSubmitting(false); }
    }
  };

  const hint = !live
    ? "浏览器预览：这里的回复是示例，不会调用模型。"
    : !connected
      ? "本地内核未连接，暂时无法提问。"
      : "提问会新建一个会话并立即发送，当前会话不受影响；回复在新会话中查看。";

  return (
    <div className="sidechat-floating-window sidechat-surface" role="dialog" aria-label={live ? "快速提问" : "快速提问 · 示例"}
      onKeyDown={event => {
        // 取消输入法候选词的 Esc 不能关闭浮窗，也不能作废正在等待的提交回执。
        if (event.defaultPrevented || event.nativeEvent.isComposing || event.keyCode === 229) return;
        if (event.key === "Escape") { event.stopPropagation(); onClose(); }
      }}>
      <div className="sidechat-header sidechat-header-surface">
        <div className="sidechat-header-content">
          <IconChat size={14} className="sidechat-header-icon" />
          <span>{live ? "快速提问" : "快速提问 · 示例"}</span>
        </div>
        <button className="titlebar-btn" onClick={onClose} title={`关闭 (${currentShortcutLabel("⌘;")})`} aria-label="关闭快速提问">
          <IconClose size={12} />
        </button>
      </div>

      <div className="sidechat-messages sidechat-messages-surface">
        <p className="sidechat-note" role="note">{hint}</p>
        {messages.map((m) => (
          <div
            key={m.id}
            className={`sidechat-message sidechat-message-${m.role}`}
          >
            {m.text}
          </div>
        ))}
        {notice ? <p className="sidechat-notice" role="status">{notice}</p> : null}
        {tooLong ? <p className="sidechat-notice" role="alert">问题超过 {MAX_MESSAGE_TEXT_LENGTH} 字符，无法发送。</p> : null}
        {blocked ? <p className="sidechat-notice" role="status">连接本地内核后才能提问。</p> : null}
      </div>

      <div className="sidechat-composer sidechat-composer-surface">
        <input
          ref={inputRef} aria-label="快速提问输入"
          placeholder={live ? "输入问题，发送后在新会话查看回复…" : "试试临时提问…"}
          value={inputText}
          onChange={(e) => { inputVersion.current += 1; setInputText(e.target.value); }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing && e.keyCode !== 229) {
              e.preventDefault();
              void handleSend();
            }
          }}
        />
        <button
          className="send-arrow-btn sidechat-send-button"
          onClick={() => { void handleSend(); }}
          disabled={!canSubmit}
          data-side-chat-send
          aria-label={live ? (submitting ? "正在创建会话" : "发送提问") : "发送示例提问"}
        >
          <IconSend size={12} />
        </button>
      </div>
    </div>
  );
};
