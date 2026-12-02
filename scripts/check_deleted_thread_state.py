#!/usr/bin/env python3
"""核对删除会话通知的连接内状态清理与当前视图退出。

内核在 `thread/delete` 回执之前广播 `thread/deleted`。回执丢失或形状不符时列表按约定
保留，但通知已移除侧栏条目；被删除的正是当前会话时，界面不能停在已不存在的聊天上。
`deletedThreadState.ts` 按会话遗忘消息缓存、队列投影、失败提示、条目版本、回合标识
与记住的审批；主界面的删除通知与删除回执复用同一组目标，并清掉后台完成标记。
"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULE = "apps/desktop/src/renderer/src/data/deletedThreadState.ts"
APPROVAL = "apps/desktop/src/renderer/src/data/approvalSubmission.ts"
DIALOGS = "apps/desktop/src/renderer/src/data/deletedDialogTarget.ts"
PANEL = "apps/desktop/src/renderer/src/data/useContextPanel.ts"
BRANCHES = "apps/desktop/src/renderer/src/data/useSessionBranches.ts"
REASONING = "apps/desktop/src/renderer/src/data/useSessionReasoning.ts"
COMPACTION = "apps/desktop/src/renderer/src/data/useAutoCompaction.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
APPSHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"

MODULE_FRAGMENTS = (
    "export type ForgettableByThread = { delete(key: string): boolean };",
    "export function forgetDeletedThread(targets: readonly ForgettableByThread[], threadId: string): boolean {",
    "if (!threadId) return false;",
    "let forgotten = false;",
    "for (const target of targets) if (target.delete(threadId)) forgotten = true;",
    "return forgotten;",
)

withoutThread_FRAGMENTS = (
    "export function withoutThread<T>(record: Record<string, T>, threadId: string): Record<string, T> {",
    "if (!threadId || !Object.prototype.hasOwnProperty.call(record, threadId)) return record;",
    "const next = { ...record };",
    "delete next[threadId];",
    "return next;",
)

PANEL_FRAGMENTS = (
    'import { withoutThread } from "./deletedThreadState";',
    "const forgotten = useRef(new Set<string>());",
    "if (!alive.current || forgotten.current.has(id)) return;",
    "const forget = useCallback((id: string) => {",
    "if (!id || !alive.current || forgotten.current.has(id)) return;",
    "forgotten.current.add(id);",
    "readVersions.current.set(id, (readVersions.current.get(id) ?? 0) + 1);",
    "readFlights.current.delete(id);",
    "if (!current.current.connected || forgotten.current.has(id)) return Promise.resolve();",
    "const next = withoutThread(stateRef.current, id);",
    "forgotten.current.clear();",
    'if (event.method === "thread/deleted") {',
    "if (typeof params.deletedThreadId === \"string\") forget(params.deletedThreadId);",
)

BRANCH_FRAGMENTS = (
    'import { withoutThread } from "./deletedThreadState";',
    "const forgotten = useRef(new Set<string>());",
    "if (!alive.current || forgotten.current.has(id)) return;",
    "const forget = useCallback((id: string) => {",
    "if (!id || !alive.current || forgotten.current.has(id)) return;",
    "versions.current.set(id, (versions.current.get(id) ?? 0) + 1);",
    "if (target.current?.threadId === id) target.current = null;",
    "if (!current.current.connected || !current.current.support || forgotten.current.has(id)) return;",
    "if (!id || !available || !supported || forgotten.current.has(id)) return false;",
    "const valid = () => alive.current && epoch.current === connectionEpoch && !forgotten.current.has(id);",
    "const next = withoutThread(stateRef.current, id);",
    "forgotten.current.clear();",
    'if (event.method === "thread/deleted") {',
    "if (typeof params.deletedThreadId === \"string\") forget(params.deletedThreadId);",
)

REASONING_FRAGMENTS = (
    'import { withoutThread } from "./deletedThreadState";',
    "const forgotten = useRef(new Set<string>());",
    "if (forgotten.current.has(id)) return;",
    "const forget = useCallback((id: string) => {",
    "if (!id || forgotten.current.has(id)) return;",
    "readVersions.current.set(id, (readVersions.current.get(id) ?? 0) + 1);",
    "const next = withoutThread(stateRef.current, id);",
    'if (forgotten.current.has(id)) throw new Error("会话已删除，不再读取推理设置");',
    "const valid = () => !forgotten.current.has(id) && epoch.current === connectionEpoch && readVersions.current.get(id) === version;",
    'if (event.method === "thread/deleted") {',
    'const deleted = event.params?.deletedThreadId;',
    'if (typeof deleted === "string" && current.current.connected) forget(deleted);',
    "forgotten.current.clear();",
    "if (epoch.current !== connectionEpoch || forgotten.current.has(target.threadId)) return;",
)

COMPACTION_FRAGMENTS = (
    'if (event.method !== "thread/deleted" || typeof params.deletedThreadId !== "string") return;',
    "const id = params.deletedThreadId;",
    "sessionDrafts.current.delete(id);",
    "dirtyThreads.current.delete(id);",
    "editVersion.current += 1;",
    "if (lastThread.current === id) {",
    "const reset = resetAutoCompactionDraft(undefined);",
    "setOverrides(previous => {",
    "if (!Object.prototype.hasOwnProperty.call(previous, id)) return previous;",
    "delete next[id];",
)

APPROVAL_FRAGMENTS = (
    "export function forgetApprovalSubmission(threadId: string): boolean {",
    "if (!threadId) return false;",
    "return submissions.delete(threadId);",
    "export function approvalSubmissionIsCurrent(threadId: string, submission: ReturnType<typeof approvalSubmissionFor>): boolean {",
    "return submissions.get(threadId) === submission;",
)

DIALOG_FRAGMENTS = (
    "export type DialogThreadTarget = { threadId: string } | null;",
    "export function detachedTarget<T extends DialogThreadTarget>(target: T, deleted: string): T | null {",
    "if (!target || !deleted) return target;",
    "return target.threadId === deleted ? null : target;",
)

APP_FRAGMENTS = (
    'import { forgetDeletedThread } from "./data/deletedThreadState";',
    'import { detachedTarget } from "./data/deletedDialogTarget";',
    'import { approvalSubmissionFor, approvalSubmissionIsCurrent, forgetApprovalSubmission } from "./data/approvalSubmission";',
    'const clearDeletedConversationRef = useRef<((id: string) => void) | null>(null);',
    'const dismissDeletedTargetsRef = useRef<((id: string) => void) | null>(null);',
    "const clearDeletedConversation = useCallback((id: string) => {",
    "if (activeRef.current?.id === id) clearActiveConversation();",
    "clearDeletedConversationRef.current = clearDeletedConversation;",
    "dismissDeletedTargetsRef.current = (id: string) => {",
    "if (context !== contextTarget) { contextPanel.close(); setContextTarget(context); }",
    "if (usage !== usageTarget) { threadUsage.close(); setUsageTarget(usage); }",
    "if (exported !== exportTarget) setExportTarget(exported);",
    "if (branch !== branchTarget) { setIsBranchesOpen(false); setBranchTarget(branch); }",
    "if (rewind !== rewindTarget) setRewindTarget(rewind);",
    "applyQueuePage, clearCompletedUnread, clearModelRetry",
)

FORGET_TARGETS = "forgetDeletedThread([cache.current, queueCache.current, sessionErrors.current, versions.current, turnIds.current, rememberedApprovals.current]"

APPSHELL_FRAGMENTS = (
    "const forgetSessionLocalState = (id: string): void => {",
    "deletedSessionDraftIds.current.add(id);",
    "sessionDraftsRef.current = removeDraft(sessionDraftsRef.current);",
    "setSessionDrafts(removeDraft);",
    "persistDrafts();",
    "const remainingFeedback = clearThreadFeedback(feedback, id);",
    "setPinned(previous => previous.filter(item => item !== id));",
    "setHidden(previous => previous.filter(item => item !== id));",
    "setAliases(previous => { if (!(id in previous)) return previous; const next = { ...previous }; delete next[id]; return next; });",
    "setThreadGroups(previous => { if (!(id in previous)) return previous; const next = { ...previous }; delete next[id]; return next; });",
    'if (notification.method !== "thread/deleted") return;',
    'const params = notification.params && typeof notification.params === "object"',
    'if (typeof params.deletedThreadId !== "string") return;',
    "forgetSessionLocalState(params.deletedThreadId);",
    "setDeleteSession(previous => (previous?.id === params.deletedThreadId ? null : previous));",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _slice(text: str, start_marker: str, end_marker: str, label: str) -> str:
    start = text.find(start_marker)
    if start < 0:
        raise ValueError(f"{label} 缺少：{start_marker}")
    end = text.find(end_marker, start)
    if end < 0:
        raise ValueError(f"{label} 缺少收尾标记：{end_marker}")
    return text[start:end]


def check_deleted_thread_state() -> int:
    module = _read(MODULE)
    app = _read(APP)
    checked = _expect(MODULE_FRAGMENTS, module, MODULE)
    checked += _expect(APPROVAL_FRAGMENTS, _read(APPROVAL), APPROVAL)
    checked += _expect(DIALOG_FRAGMENTS, _read(DIALOGS), DIALOGS)
    checked += _expect(withoutThread_FRAGMENTS, module, MODULE)
    checked += _expect(PANEL_FRAGMENTS, _read(PANEL), PANEL)
    checked += _expect(BRANCH_FRAGMENTS, _read(BRANCHES), BRANCHES)
    reasoning = _read(REASONING)
    checked += _expect(REASONING_FRAGMENTS, reasoning, REASONING)
    compaction = _read(COMPACTION)
    checked += _expect(COMPACTION_FRAGMENTS, compaction, COMPACTION)
    checked += _expect(APP_FRAGMENTS, app, APP)
    appshell = _read(APPSHELL)
    checked += _expect(APPSHELL_FRAGMENTS, appshell, APPSHELL)

    # 删除通知订阅：先判方法、再取 deletedThreadId、最后调用共享清理，无关事件不触碰本地状态。
    subscription = _slice(appshell, "const unsubscribe = window.boss?.onNotification(notification => {",
                          "}, []);", APPSHELL)
    position = -1
    for fragment in ('if (notification.method !== "thread/deleted") return;',
                     'if (typeof params.deletedThreadId !== "string") return;',
                     "forgetSessionLocalState(params.deletedThreadId);",
                     "setDeleteSession(previous => (previous?.id === params.deletedThreadId ? null : previous));"):
        index = subscription.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{APPSHELL} 的删除订阅缺少或首次出现顺序变化：{fragment}")
        position = index
        checked += 1
    if subscription.count("forgetSessionLocalState(") != 1:
        raise ValueError(f"{APPSHELL} 的删除订阅必须只调用一次共享清理")
    checked += 1
    # 单实现：只有共享函数记录已删除 id，删除回执调用共享函数而不是内联同一段清理。
    if appshell.count("deletedSessionDraftIds.current.add(") != 1:
        raise ValueError(f"{APPSHELL} 只能在共享清理中记录已删除会话 id")
    checked += 1
    confirm = _slice(appshell, "const confirmDeleteSession = async () => {", "const loginEntry", APPSHELL)
    if "forgetSessionLocalState(id);" not in confirm:
        raise ValueError(f"{APPSHELL} 的删除回执必须调用共享清理")
    checked += 1
    for stale in ("deletedSessionDraftIds.current.add(id);", "persistDrafts();",
                  "clearThreadFeedback(feedback, id)"):
        if stale in confirm:
            raise ValueError(f"{APPSHELL} 的删除回执不得重复内联清理：{stale}")
    checked += 1

    # 自动压缩覆盖按会话保存：删除时复制后删除，不能原地改写已有的覆盖对象。
    override_reset = _slice(compaction, "setOverrides(previous => {", "\n      });", COMPACTION)
    if "delete previous[" in override_reset or "next[id] = undefined" in override_reset:
        raise ValueError(f"{COMPACTION} 的删除不得原地改写已有覆盖")
    if "const next = { ...previous };" not in override_reset:
        raise ValueError(f"{COMPACTION} 的删除必须复制后再移除会话覆盖")
    checked += 1
    compaction_deleted = _slice(compaction, 'if (event.method !== "thread/deleted"', "\n      if (!id) return;", COMPACTION)
    if "params.threadId" in compaction_deleted:
        raise ValueError(f"{COMPACTION} 的删除分支不得读取通用 threadId 字段")
    checked += 1

    # 推理档位：删除通知必须先于方法白名单处理；遗忘不得经 update，且必须从状态表移除。
    removal = reasoning.find('if (event.method === "thread/deleted") {')
    allowlist = reasoning.find('if (!["thread/reasoning/updated"')
    if removal < 0 or allowlist < 0 or removal > allowlist:
        raise ValueError(f"{REASONING} 的删除通知必须先于方法白名单处理")
    checked += 1
    forget = _slice(reasoning, "const forget = useCallback((id: string) => {", "\n  }, []);", REASONING)
    if "update(id" in forget:
        raise ValueError(f"{REASONING} 的遗忘不得经 update 写入状态")
    if "stateRef.current = next;" not in forget or "setStates(next);" not in forget:
        raise ValueError(f"{REASONING} 的遗忘必须从状态表移除会话并更新界面")
    deleted = _slice(reasoning, 'if (event.method === "thread/deleted") {', "\n      }\n", REASONING)
    if "deletedThreadId" not in deleted or "threadId" in deleted.replace("deletedThreadId", ""):
        raise ValueError(f"{REASONING} 的删除分支必须只读取 deletedThreadId")
    checked += 1

    # 两个 hook 都必须在通用会话 id 分支之前处理删除通知，且处理完直接返回：
    # 否则通用分支会按旧状态继续读取，或把删除事件当成任务事件刷新。
    for relative, after in ((PANEL, "const id = typeof params.threadId"), (BRANCHES, "if (!id || !current.current.support)")):
        hook = _read(relative)
        removal = hook.find('if (event.method === "thread/deleted") {')
        generic = hook.find(after)
        if removal < 0 or generic < 0 or removal > generic:
            raise ValueError(f"{relative} 的删除通知必须在通用会话分支之前处理")
        checked += 1
        deleted = _slice(hook, 'if (event.method === "thread/deleted") {', "\n      }\n", relative)
        if "return;" not in deleted:
            raise ValueError(f"{relative} 的删除通知处理必须直接返回，不进入通用刷新")
        # 内核与协议用 deletedThreadId；读通用 threadId 会让遗忘在真实通知上永远不触发。
        if "params.threadId" in deleted or "params?.threadId" in deleted:
            raise ValueError(f"{relative} 的删除分支不得读取通用 threadId 字段")
        checked += 1
        forget = _slice(hook, "const forget = useCallback((id: string) => {", "\n  }, []);", relative)
        # 遗忘直接改写状态表；经 update 写入会被自身守卫丢弃，也说明删除路径仍在走常规更新。
        if "update(id" in forget:
            raise ValueError(f"{relative} 的遗忘不得经 update 写入状态")
        if "stateRef.current = next;" not in forget or "setStates(next);" not in forget:
            raise ValueError(f"{relative} 的遗忘必须从状态表移除会话并更新界面")
        checked += 1
        # 定时器仍只遍历状态表：会话被移除后自然不再轮询，不依赖逐项跳过。
        interval = 2000 if relative == BRANCHES else 1500
        poll = "pollRunningJobs" if relative == BRANCHES else "pollActiveJobs"
        if f"setInterval({poll}, {interval});" not in hook:
            raise ValueError(f"{relative} 的轮询间隔或轮询函数变化")
        checked += 1

    branch = _slice(app, 'if (event.method === "thread/deleted")', "if (!id) return;", APP)
    # 通知分支：先让在途队列读取失效并遗忘六类连接内状态，再清完成标记与视图，最后移除列表项并刷新。
    position = -1
    for fragment in (
        "queueReads.current.invalidate(deleted);",
        f"{FORGET_TARGETS}, deleted);",
        "forgetApprovalSubmission(deleted);",
        "clearCompletedUnread(deleted);",
        "releaseInterrupt(deleted);",
        "clearDeletedConversationRef.current?.(deleted);",
        "dismissDeletedTargetsRef.current?.(deleted);",
        "setFolders(previous => previous.map(folder => ({ ...folder, sessions: folder.sessions.filter(item => item.id !== deleted) })));",
        "void refresh();",
    ):
        index = branch.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{APP} 的删除通知分支缺少或首次出现顺序变化：{fragment}")
        position = index
        checked += 1

    # 切换回执在调用 onSwitched 之前必须过一次归属判定，判定包含遗忘检查。
    switch = _slice(_read(BRANCHES), "const switchTo = useCallback", "}, [applyJob, refresh, update]);", BRANCHES)
    gate = switch.find("if (!valid()) return false;")
    callback = switch.find("await current.current.onSwitched(id);")
    if gate < 0 or callback < 0 or gate > callback:
        raise ValueError(f"{BRANCHES} 的切换回执必须在重读会话之前核对归属")
    checked += 1

    delete_session = _slice(app, "const handleDeleteSession = useCallback", "/** 归档/恢复会话", APP)
    for fragment in (
        "queueReads.current.invalidate(session.id);",
        f"{FORGET_TARGETS}, session.id);",
        "forgetApprovalSubmission(session.id);",
        "clearCompletedUnread(session.id);",
        "if (activeRef.current?.id === session.id) clearActiveConversation();",
        "dismissDeletedTargetsRef.current?.(session.id);",
    ):
        if fragment not in delete_session:
            raise ValueError(f"{APP} 的删除回执缺少：{fragment}")
        checked += 1

    # 反向断言：两条删除路径都不能退回只删缓存的旧写法，视图退出必须在列表移除之前读到会话。
    for stale in ("cache.current.delete(deleted);", "queueCache.current.delete(deleted);"):
        if stale in branch:
            raise ValueError(f"{APP} 的删除通知分支仍单独删除：{stale}")
    if "cache.current.delete(session.id);" in delete_session:
        raise ValueError(f"{APP} 的删除回执仍单独删除消息缓存")
    if "clearDeletedConversationRef.current?.(deleted);" in delete_session:
        raise ValueError(f"{APP} 的删除回执应直接退出视图，不依赖通知回调")
    # 弹窗目标只在目标会话被删除时收起：五个固定目标逐一判定，不得无条件清空。
    dismiss = _slice(app, "dismissDeletedTargetsRef.current = (id: string) => {", "\n  };", APP)
    if dismiss.count("detachedTarget(") != 5:
        raise ValueError(f"{APP} 的删除弹窗清理必须逐一判定五个固定目标")
    for stale in ("setContextTarget(null);", "setUsageTarget(null);", "setExportTarget(null);",
                  "setBranchTarget(null);", "setRewindTarget(null);"):
        if stale in dismiss:
            raise ValueError(f"{APP} 的删除弹窗清理不得无条件清空目标：{stale}")
    # 在途审批只可结算发起时的实例；检查必须先于消息回退、重读与提示写入。
    for start, end, fragments in (
        ("if (autoApproval) {", 'if (event.method === "model/retryStarted"', (
            "const submission = approvalSubmissionFor(id);",
            "void respondApproval(autoApproval.approvalId, true).then(outcome => {",
            "if (!approvalSubmissionIsCurrent(id, submission)) return;",
            'if (outcome.delivery === "accepted") return;',
            "updateThread(id,",
            "submission.reportError(",
        )),
        ("const handleApproval = useCallback", "const openRewind", (
            "const submission = approvalSubmissionFor(targetThreadId);",
            "const outcome = await respondApproval(approvalId, approved);",
            "if (!approvalSubmissionIsCurrent(targetThreadId, submission)) return outcome;",
            'if (outcome.delivery !== "accepted") {',
            "updateThread(targetThreadId,",
        )),
    ):
        callback = _slice(app, start, end, APP)
        position = -1
        for fragment in fragments:
            index = callback.find(fragment)
            if index < 0 or index <= position:
                raise ValueError(f"{APP} 的审批回执实例检查缺失或顺序变化：{fragment}")
            position = index
            checked += 1
        if ").reportError(" in callback:
            raise ValueError(f"{APP} 的审批回执不得重新取得实例写入错误")
    return checked


def main() -> int:
    try:
        checked = check_deleted_thread_state()
    except ValueError as error:
        print(f"删除会话状态清理核对失败，{error}", file=sys.stderr)
        return 2
    print(f"删除会话状态清理一致：{checked} 项遗忘、在途失效与视图退出防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
