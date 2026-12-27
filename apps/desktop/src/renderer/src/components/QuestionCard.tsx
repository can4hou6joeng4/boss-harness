import React, { useLayoutEffect, useRef } from "react";
import type { QuestionData } from "../data/mockData";
import {
  questionCanSubmit,
  questionFocusTarget,
  questionOptionStep,
  questionRadioTabIndex,
  questionStatusLabel,
  type QuestionSubmissionState,
  type QuestionSubmissionStatus,
} from "../data/questionCard";
import { IconCheck, IconHelp } from "./Icons";
import "../styles/question-card.css";

export interface QuestionCardProps {
  messageId: string;
  question: QuestionData;
  picked: readonly string[];
  submission: QuestionSubmissionState;
  onToggle: (option: string, allowMultiple: boolean) => void;
  onSubmit: () => void;
}

/**
 * 结构化提问卡：单选暴露 radiogroup / radio 与 roving tabindex，多选暴露
 * aria-pressed。状态节点始终存在，提交成功或失败后只在焦点失去落点时接管。
 */
export const QuestionCard: React.FC<QuestionCardProps> = ({
  messageId,
  question,
  picked,
  submission,
  onToggle,
  onSubmit,
}) => {
  const cardRef = useRef<HTMLDivElement>(null);
  const statusRef = useRef<HTMLDivElement>(null);
  const submitRef = useRef<HTMLButtonElement>(null);
  const priorStatusRef = useRef<QuestionSubmissionStatus | null>(null);
  const allowMultiple = question.allowMultiple === true;
  const answered = question.answered === true;
  const submitting = submission.status === "submitting";
  const effectiveStatus: QuestionSubmissionStatus = answered && submission.status === "idle"
    ? "sent" : submission.status;
  const locked = answered || submitting;
  const promptId = `question-prompt-${messageId}`;
  const failed = effectiveStatus === "rejected" || effectiveStatus === "uncertain";
  const status = questionStatusLabel(effectiveStatus, submission.notice);
  const submitDisabled = !questionCanSubmit(answered, picked, submission.status);

  useLayoutEffect(() => {
    const previous = priorStatusRef.current;
    priorStatusRef.current = effectiveStatus;
    if (previous === null) return;
    const active = document.activeElement;
    const card = cardRef.current;
    const activeState = active === null || active === document.body || !active.isConnected
      ? "lost"
      : active instanceof HTMLElement && card?.contains(active) === true
        ? "card"
        : "outside";
    const target = questionFocusTarget(effectiveStatus, previous, activeState);
    if (target === "status") statusRef.current?.focus({ preventScroll: true });
    if (target === "submit") submitRef.current?.focus({ preventScroll: true });
  }, [effectiveStatus, submission.status]);

  return (
    <div className="question-card question-card-surface" ref={cardRef}>
      <div className="question-prompt" id={promptId}>
        <IconHelp size={14} />
        <span>{question.prompt}</span>
      </div>

      <div
        className="question-options-row"
        role={allowMultiple ? "group" : "radiogroup"}
        aria-labelledby={promptId}
      >
        {question.options.map((option, index) => {
          const isPicked = picked.includes(option);
          const handleKeyDown = allowMultiple ? undefined : (event: React.KeyboardEvent<HTMLButtonElement>) => {
            const target = questionOptionStep(index, question.options.length, event.key);
            if (target === null) return;
            event.preventDefault();
            const next = question.options[target];
            if (next !== undefined && next !== option) onToggle(next, false);
            event.currentTarget.parentElement
              ?.querySelectorAll<HTMLButtonElement>('[role="radio"]')
              .item(target)
              ?.focus();
          };
          return (
            <button
              key={option}
              type="button"
              role={allowMultiple ? undefined : "radio"}
              aria-checked={allowMultiple ? undefined : isPicked}
              aria-pressed={allowMultiple ? isPicked : undefined}
              tabIndex={allowMultiple ? undefined : questionRadioTabIndex(index, picked.indexOf(option), question.options.length)}
              className={`question-opt-btn ${isPicked ? "picked" : ""}`}
              disabled={locked}
              onClick={() => onToggle(option, allowMultiple)}
              onKeyDown={handleKeyDown}
            >
              {option}
            </button>
          );
        })}
      </div>

      <div className="question-actions">
        {!answered && (
          <button
            ref={submitRef}
            type="button"
            className="approval-btn approve"
            data-question-submit={messageId}
            disabled={submitDisabled}
            aria-busy={submitting || undefined}
            onClick={onSubmit}
          >
            {submitting ? "正在提交…" : failed ? "重试提交" : "提交"}
          </button>
        )}
      </div>

      <div
        ref={statusRef}
        className={`question-status${failed ? " is-error" : effectiveStatus === "sent" ? " is-submitted" : ""}`}
        role={failed ? "alert" : "status"}
        aria-live={failed ? "assertive" : "polite"}
        aria-atomic="true"
        tabIndex={effectiveStatus === "sent" ? -1 : undefined}
        data-question-status={messageId}
        data-question-phase={effectiveStatus}
      >
        {effectiveStatus === "sent" && <IconCheck size={12} />}
        <span>{status}</span>
      </div>
    </div>
  );
};
