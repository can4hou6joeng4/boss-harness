#!/usr/bin/env python3
"""核对桌面启动接管、单实例与退出确认边界。

存在运行中回合或未保存的设置修改时退出必须先弹原生确认框，默认按钮与 Esc 都落在
「继续」侧，确认框重复触发只保留一个；确认或无法显示时先拦住本次退出，清理自检并
等待 Host 关闭（内核关闭卡住时由客户端的两级期限兜底），完成后再真正退出。设置页有
未保存修改时关闭窗口同样先确认，重新加载后旧脏状态不再生效。首次以新名字启动时只
接管空的新 userData 目录：旧目录非空不覆盖、删除空壳失败就不改名、改名失败保留
旧目录；整个过程不得递归删除或复制用户数据。后启动的实例只激活已有窗口。
显式 BOSS_HARNESS_USER_DATA_DIR 在任何路径读取、旧目录接管和单实例锁之前校验并
同时设置 userData / sessionData；非法或与原生目录参数冲突时退出，不回落默认配置。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
QUIT = "apps/desktop/src/main/quitConfirmation.ts"
HARNESS = "apps/desktop/src/main/harness.ts"
PROFILE = "apps/desktop/src/main/profile.ts"
INDEX = "apps/desktop/src/main/index.ts"

QUIT_FRAGMENTS = (
    'import type { MessageBoxOptions } from "electron";',
    'export type QuitConfirmationOptions = Pick<MessageBoxOptions,',
    '"type" | "title" | "message" | "detail" | "buttons" | "defaultId" | "cancelId" | "noLink">;',
    "const count = Number.isFinite(runningTurns) ? Math.floor(runningTurns) : 0;",
    "const drafts = Number.isFinite(unsavedDrafts) ? Math.floor(unsavedDrafts) : 0;",
    "if (count < 1 && drafts < 1) return null;",
    'message: "有未保存的设置修改",',
    'detail: "现在退出会丢弃模型配置或自动压缩默认值，包括刚输入的凭据；输入区草稿已保存到本机，不受影响。",',
    'buttons: ["继续编辑", "放弃并退出"],',
    'type: "warning",',
    'title: "退出 BOSS Harness",',
    'message: count === 1 ? "有 1 个招聘任务正在运行" : `有 ${count} 个招聘任务正在运行`,',
    'detail: "现在退出会中断正在运行的回合；已排队但尚未开始的后续消息会保留，已执行的招聘操作不会撤回。"',
    '"此外，未保存的设置修改（含刚输入的凭据）会丢弃；输入区草稿已保存到本机，不受影响。"',
    'buttons: ["继续运行", "停止并退出"],',
    "defaultId: 0,",
    "cancelId: 0,",
    "noLink: true,",
)
HARNESS_FRAGMENTS = (
    "let quitConfirmed = false;",
    "let quitPromptOpen = false;",
    "let quitPendingAfterClose = false;",
    "let quitClosing = false;",
    "let quitReady = false;",
    "const unsavedDraftWindows = new WeakMap<BrowserWindow, boolean>();",
    "function unsavedDraftCount(): number {",
    "if (quitConfirmed) return true;",
    "const content = quitConfirmationContent(turnStartedAt.size, unsavedDraftCount());",
    "if (!content) return true;",
    "event.preventDefault();",
    "if (quitPromptOpen) {\n    // 这里的确认框可能是关窗确认；由关窗结算决定继续退出还是随「继续编辑」丢弃。\n    quitPendingAfterClose = true;\n    return false;\n  }",
    "quitPromptOpen = true;",
    "const parent = [...windows].find((window) => !window.isDestroyed());",
    "prompt = parent ? dialog.showMessageBox(parent, content) : dialog.showMessageBox(content);",
    'prompt = Promise.reject(new Error("quit confirmation could not open"));',
    "void prompt.then(({ response }) => {",
    "if (response !== 1) { revealWindow(); return; }",
    "if (response !== 1) { revealWindow(); return; }\n    quitConfirmed = true;\n    app.quit();",
    "}, () => {\n    // 确认框无法显示或完成时按用户明确的退出意图继续退出，避免应用无法关闭。\n    quitPromptOpen = false;\n    quitPendingAfterClose = false;\n    quitConfirmed = true;\n    app.quit();\n  });",
    "app.quit();",
    "if (!confirmQuit(event)) return;",
    "platformLogin.cancel(); diagnostics?.reset(); diagnostics = null; startupCheckTarget = null;",
    "manualStartupCheck.cancel();",
    "const closing = manager.close();",
    "host = null; windows.clear();",
    "void closing.catch(() =>",
    "quitReady = true; app.quit();",
    # 设置页未保存上报：只接收布尔值，关联到具体窗口。
    'ipcMain.handle("app:unsaved-draft", (event, value: unknown): void => {',
    "unsavedDraftWindows.set(window, value === true);",
    # 关窗确认：应用退出流程或已确认的关闭不重复询问。
    "if (quitReady || quitConfirmed || closeApproved) return;",
    "if (unsavedDraftWindows.get(window) !== true) return;",
    "const content = quitConfirmationContent(0, 1);",
    "prompt = dialog.showMessageBox(window, content);",
    "closeApproved = true;",
    "window.close();",
    "unsavedDraftWindows.delete(window);",
)
PROFILE_FRAGMENTS = (
    '  accessSync,',
    'import { isAbsolute } from "node:path";',
    'export const USER_DATA_DIR_ENV = "BOSS_HARNESS_USER_DATA_DIR";',
    'export function resolveUserDataProfile(',
    "const requested = raw?.trim();",
    'if (!requested) return { kind: "default" };',
    "if (nativeDirectoryFlag(argv) !== null) {",
    r'if (requested.includes("\0") || !isAbsolute(requested)) {',
    "const canonical = realpathSync(requested);",
    "accessSync(canonical, constants.R_OK | constants.W_OK | constants.X_OK);",
    'return { kind: "isolated", userData: canonical, sessionData: canonical };',
    "try {\n    return readdirSync(path).length;\n  } catch (error) {",
    'return (error as NodeJS.ErrnoException)?.code === "ENOENT" ? 0 : null;',
    "if (current === legacy || !existsSync(legacy)) return current;",
    "const entries = directoryEntryCount(current);",
    "if (entries === null || entries > 0) return current;",
    "if (existsSync(current)) {",
    "rmdirSync(current);\n    } catch {\n      return current;\n    }",
    "renameSync(legacy, current);",
    "// 旧目录保留在原处：用户可见的代价是一次重新设置，而不是启动失败。",
    "mkdirSync(current, { recursive: true });",
)
INDEX_FRAGMENTS = (
    'app.setName("BOSS Harness");',
    'import { adoptLegacyUserData, resolveUserDataProfile, USER_DATA_DIR_ENV } from "./profile";',
    "const profile = resolveUserDataProfile(process.env[USER_DATA_DIR_ENV], process.argv);",
    'if (profile.kind === "error") {',
    "console.error(`BOSS Harness 启动失败：${profile.message}`);",
    '} else if (profile.kind === "isolated") {',
    'app.setPath("userData", profile.userData);',
    'app.setPath("sessionData", profile.sessionData);',
    "profileReady = true;",
    "if (!profileReady) {\n  app.exit(1);\n} else {",
    'adoptLegacyUserData(app.getPath("userData"), join(app.getPath("appData"), "BOSS-CLI"));',
    "setHarnessWindowFactory(showMainWindow);",
    "  if (!app.requestSingleInstanceLock()) {\n    app.quit();\n  } else {",
    'app.on("second-instance", () => { void app.whenReady().then(showMainWindow); });',
    'app.on("window-all-closed", () => {',
    'if (process.platform !== "darwin") app.quit();',
)


NODE_QUIT_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { quitConfirmationContent } = await import(pathToFileURL(process.argv[2]).href);
const content = (turns, drafts) => quitConfirmationContent(turns, drafts);
process.stdout.write(JSON.stringify({
  idle: content(0, 0),
  idleNotNumbers: content(Number.NaN, Number.NaN),
  draftOnly: content(0, 1),
  draftFraction: content(0, 1.9),
  runningOne: content(1, 0),
  runningTwoDirty: content(2, 1),
}));
"""

NODE_PROFILE_SCRIPT = r"""
import {
  existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, rmSync,
  symlinkSync, writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const { resolveUserDataProfile, adoptLegacyUserData } = await import(pathToFileURL(process.argv[2]).href);
const root = mkdtempSync(join(tmpdir(), "boss-harness-profile-"));
let passed = 0;
function expect(label, condition) {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

try {
  const empty = join(root, "empty");
  const nonEmpty = join(root, "non-empty");
  const file = join(root, "file.txt");
  const link = join(root, "link");
  mkdirSync(empty);
  mkdirSync(nonEmpty);
  writeFileSync(join(nonEmpty, "model-settings.json"), '{"keep":true}', "utf8");
  writeFileSync(file, "not a directory", "utf8");
  symlinkSync(empty, link);

  expect("未设置沿用默认目录", resolveUserDataProfile(undefined, []).kind === "default");
  expect("空白沿用默认目录", resolveUserDataProfile(" \t ", ["electron"]).kind === "default");
  const emptyResult = resolveUserDataProfile(empty, ["electron"]);
  expect("现有空目录启用隔离", emptyResult.kind === "isolated");
  expect("隔离目录规范化", emptyResult.userData === realpathSync(empty));
  expect("sessionData 与 userData 同目录", emptyResult.sessionData === emptyResult.userData);
  expect("解析不创建文件", readdirSync(empty).length === 0);

  const nonEmptyResult = resolveUserDataProfile(` ${nonEmpty} `, ["electron"]);
  expect("复用非空目录", nonEmptyResult.kind === "isolated" && nonEmptyResult.userData === realpathSync(nonEmpty));
  expect("不修改已有设置", readFileSync(join(nonEmpty, "model-settings.json"), "utf8") === '{"keep":true}');
  expect("不覆盖已有内容", readdirSync(nonEmpty).length === 1);

  const linkResult = resolveUserDataProfile(link, ["electron"]);
  expect("符号链接按真实路径隔离", linkResult.kind === "isolated" && linkResult.userData === realpathSync(empty));
  expect("符号链接保留原位", lstatSync(link).isSymbolicLink() && existsSync(empty));

  expect("相对路径拒绝", resolveUserDataProfile("./profile", []).code === "invalid-path");
  expect("含空字符路径拒绝", resolveUserDataProfile(`${root}\0bad`, []).code === "invalid-path");
  expect("缺失目录拒绝", resolveUserDataProfile(join(root, "missing"), []).code === "missing");
  expect("普通文件拒绝", resolveUserDataProfile(file, []).code === "not-directory");
  expect("父路径不是目录拒绝", resolveUserDataProfile(join(file, "child"), []).code === "inaccessible");
  expect("缺失错误不泄漏本机路径", !resolveUserDataProfile(join(root, "missing"), []).message.includes(root));

  for (const argv of [
    ["electron", "--user-data-dir=/tmp/native"],
    ["electron", "--user-data-dir", "/tmp/native"],
    ["electron", "--session-data=/tmp/native"],
    ["electron", "--session-data", "/tmp/native"],
  ]) {
    expect(`原生参数冲突拒绝 ${argv[1]}`, resolveUserDataProfile(empty, argv).code === "native-directory-conflict");
  }
  expect("相似原生参数不误判", resolveUserDataProfile(empty, ["electron", "--user-data-dir-extra"]).kind === "isolated");
  expect("未启用时不因原生参数报冲突", resolveUserDataProfile("  ", ["electron", "--user-data-dir=/tmp/native"]).kind === "default");

  // adoptLegacyUserData：改名失败时重建空 userData 目录并保留旧目录（验收 E）。
  {
    const base = join(root, "adopt");
    mkdirSync(base);
    const legacyDir = join(base, "legacy");
    const currentDir = join(base, "current");
    mkdirSync(legacyDir);
    writeFileSync(join(legacyDir, "window-state.json"), '{"x":1}', "utf8");
    mkdirSync(currentDir); // getPath 先建的空壳目录

    // 成功路径：空 current 被删除后改名接管，旧数据落到 current，返回 current。
    const adoptedOk = adoptLegacyUserData(currentDir, legacyDir);
    expect("成功接管返回 current", adoptedOk === currentDir);
    expect("成功接管旧数据落在 current", existsSync(join(currentDir, "window-state.json")));
    expect("成功接管后 legacy 已消失", !existsSync(legacyDir));

    // 失败路径：把 current 放进 legacy 内部（current 是 legacy 的子目录）。directoryEntryCount
    // 计到 0（空壳），rmdir 删除后 renameSync(legacy, legacy/child) 触发 ENOTDIR / EPERM
    // 而失败：旧目录（连同其内容）保留在原处，current 被重建为空目录，本次会话写入不再 ENOENT。
    const legacyFail = join(base, "legacy-fail");
    mkdirSync(legacyFail);
    writeFileSync(join(legacyFail, "model-settings.json"), '{"keep":true}', "utf8");
    const currentFail = join(legacyFail, "current-fail");
    mkdirSync(currentFail);
    const logged = [];
    const originalError = console.error;
    console.error = (...args) => { logged.push(args); };
    let threw = false;
    let returned;
    try {
      returned = adoptLegacyUserData(currentFail, legacyFail);
    } catch {
      threw = true;
    } finally {
      console.error = originalError;
    }
    expect("改名失败不抛出", !threw);
    expect("改名失败返回 current", returned === currentFail);
    expect("改名失败旧目录保留", existsSync(join(legacyFail, "model-settings.json")));
    expect("改名失败 current 被重建为目录", existsSync(currentFail) && lstatSync(currentFail).isDirectory());
    expect("改名失败 current 为空目录", existsSync(currentFail) && readdirSync(currentFail).length === 0);
    expect("改名失败可写入不再 ENOENT", (() => {
      try { writeFileSync(join(currentFail, "window-state.json"), '{"y":2}', "utf8"); return true; } catch { return false; }
    })());
    expect("改名失败输出可诊断日志", logged.length >= 1);
    expect("改名失败日志含旧目录路径", logged.some(args => args.some(arg =>
      (typeof arg === "string" && arg.includes("legacy-fail"))
      || (arg && typeof arg === "object" && typeof arg.legacy === "string" && arg.legacy.includes("legacy-fail")))));
    expect("改名失败日志不泄漏目录内容", logged.every(args => !args.some(arg =>
      typeof arg === "string" && arg.includes("model-settings.json"))));
  }

  console.log(JSON.stringify({ passed }));
} finally {
  rmSync(root, { recursive: true, force: true });
}
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def _run_node(script: str, args: list[str], timeout: int = 120) -> object:
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "harness.mjs"
        harness.write_text(script, encoding="utf-8")
        try:
            completed = subprocess.run(
                ["node", "--no-warnings", str(harness), *args],
                cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 退出确认用例超时") from None
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise ValueError("Node 退出确认用例失败" + (f"：{detail}" if detail else ""))
    try:
        return json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的退出确认结果") from None


def _check_quit_behaviors() -> int:
    payload = _run_node(NODE_QUIT_SCRIPT, [str(ROOT / QUIT)], timeout=60)
    if not isinstance(payload, dict):
        raise ValueError("退出确认结果不是对象")
    if payload.get("idle") is not None or payload.get("idleNotNumbers") is not None:
        raise ValueError("没有运行回合或未保存修改时不得返回确认内容")
    for key in ("draftOnly", "draftFraction"):
        content = payload.get(key)
        if not isinstance(content, dict):
            raise ValueError(f"{key} 必须在只有未保存修改时返回确认内容")
        if content.get("message") != "有未保存的设置修改":
            raise ValueError(f"{key} 的标题必须是未保存修改文案")
        if content.get("buttons") != ["继续编辑", "放弃并退出"]:
            raise ValueError(f"{key} 的按钮必须落在继续编辑与放弃并退出")
        if content.get("defaultId") != 0 or content.get("cancelId") != 0:
            raise ValueError(f"{key} 的默认与取消按钮必须落在继续编辑")
        if "凭据" not in str(content.get("detail")):
            raise ValueError(f"{key} 的明细必须说明凭据会丢弃")
    running = payload.get("runningOne")
    if not isinstance(running, dict) or running.get("message") != "有 1 个招聘任务正在运行":
        raise ValueError("单个运行回合的标题不符")
    if running.get("buttons") != ["继续运行", "停止并退出"]:
        raise ValueError("运行中回合的按钮必须是继续运行与停止并退出")
    if "未保存" in str(running.get("detail")):
        raise ValueError("没有未保存修改时不得出现设置相关明细")
    combined = payload.get("runningTwoDirty")
    if not isinstance(combined, dict) or combined.get("message") != "有 2 个招聘任务正在运行":
        raise ValueError("两个运行回合的标题不符")
    if "未保存的设置修改" not in str(combined.get("detail")):
        raise ValueError("运行回合与未保存修改同时存在时明细必须同时说明")
    if combined.get("defaultId") != 0 or combined.get("cancelId") != 0:
        raise ValueError("组合确认的默认与取消按钮必须落在继续运行")
    return 10


def _check_profile_behaviors() -> int:
    payload = _run_node(NODE_PROFILE_SCRIPT, [str(ROOT / PROFILE)], timeout=60)
    if not isinstance(payload, dict) or payload.get("passed") != 35:
        raise ValueError(f"Node 配置目录用例数量不符：{payload!r}")
    return 35


def check_lifecycle() -> int:
    quit_ = _read(QUIT)
    harness = _read(HARNESS)
    profile = _read(PROFILE)
    index = _read(INDEX)
    checked = 0
    checked += _expect(QUIT_FRAGMENTS, quit_, QUIT)
    checked += _expect(HARNESS_FRAGMENTS, harness, HARNESS)
    checked += _expect(PROFILE_FRAGMENTS, profile, PROFILE)
    checked += _expect(INDEX_FRAGMENTS, index, INDEX)
    # 退出确认：已确认放行 → 有运行回合或未保存修改时拦截 → 单次弹框 → 选择或失败后退出。
    checked += _ordered(
        (
            "if (quitConfirmed) return true;",
            "const content = quitConfirmationContent(turnStartedAt.size, unsavedDraftCount());",
            "if (!content) return true;",
            "event.preventDefault();",
            "if (quitPromptOpen) {",
            "quitPendingAfterClose = true;",
            "quitPromptOpen = true;",
            "void prompt.then(({ response }) => {",
            "if (response !== 1) { revealWindow(); return; }",
        ),
        harness,
        HARNESS,
    )
    # 关窗确认：应用退出流程或已确认的关闭放行 → 只看当前窗口的脏状态 → 单次弹框后关闭。
    close_start = harness.index('window.on("close", (event) => {')
    close_end = harness.index('window.webContents.on("did-finish-load"', close_start)
    checked += _ordered(
        (
            'window.on("close", (event) => {',
            "if (quitReady || quitConfirmed || closeApproved) return;",
            "if (unsavedDraftWindows.get(window) !== true) return;",
            "event.preventDefault();",
            "quitPromptOpen = true;",
            "closeApproved = true;",
            "window.close();",
        ),
        harness[close_start:close_end],
        f"{HARNESS} 的关窗确认",
    )
    # 关窗结算：先记录退出意图再关闭窗口；放弃关闭后重新发起退出，继续编辑则丢弃。
    # 关窗确认已经承载了用户放弃意图，紧随其后的退出不再重复弹窗，先置 quitConfirmed
    # 再排 app.quit()，避免 before-quit 再次进入 confirmQuit 生成第二个确认框。
    checked += _ordered(
        (
            "void prompt.then(({ response }) => {\n"
            "      quitPromptOpen = false;\n"
            "      // 关窗确认期间的退出请求只在放弃关闭后继续；选择「继续编辑」按用户决定丢弃。\n"
            "      const quitAfterClose = quitPendingAfterClose;\n"
            "      quitPendingAfterClose = false;\n"
            "      if (response !== 1) { window.show(); window.focus(); return; }\n"
            "      closeApproved = true;\n"
            "      unsavedDraftWindows.set(window, false);\n"
            "      window.close();\n"
            "      // 关窗确认已经承载了用户放弃意图，紧随其后的退出不再重复弹窗；\n"
            "      // 保留 before-quit 的宿主清理路径。\n"
            "      if (quitAfterClose) {\n"
            "        quitConfirmed = true;\n"
            "        setImmediate(() => app.quit());\n"
            "      }\n"
            "    }, () => {\n"
            "      // 确认框无法显示时按用户明确的关闭意图继续，避免窗口无法关闭。\n"
            "      quitPromptOpen = false;\n"
            "      const quitAfterClose = quitPendingAfterClose;\n"
            "      quitPendingAfterClose = false;\n"
            "      closeApproved = true;\n"
            "      unsavedDraftWindows.set(window, false);\n"
            "      window.close();\n"
            "      if (quitAfterClose) {\n"
            "        quitConfirmed = true;\n"
            "        setImmediate(() => app.quit());\n"
            "      }\n"
            "    });",
        ),
        harness[close_start:close_end],
        f"{HARNESS} 的关窗结算",
    )
    # 退出清理：确认通过后先拦住本次退出，清理自检并等待 Host 关闭，完成后再放行。
    checked += _ordered(
        (
            'app.on("before-quit", (event) => {',
            "if (quitReady) return;",
            "if (!confirmQuit(event)) return;",
            "manualStartupCheck.cancel();",
            "const closing = manager.close();",
            "host = null; windows.clear();",
            "quitReady = true; app.quit();",
        ),
        harness,
        HARNESS,
    )
    # 旧目录接管：先看旧目录，再看新目录是否空壳，最后才删空壳并改名。
    checked += _ordered(
        (
            "if (current === legacy || !existsSync(legacy)) return current;",
            "const entries = directoryEntryCount(current);",
            "if (entries === null || entries > 0) return current;",
            "if (existsSync(current)) {",
            "rmdirSync(current);",
            "renameSync(legacy, current);",
        ),
        profile,
        PROFILE,
    )
    # 启动顺序：设置应用名并接管旧目录后，才读取其它本地状态；单实例锁在窗口工厂之后。
    checked += _ordered(
        (
            'app.setName("BOSS Harness");',
            "adoptLegacyUserData(app.getPath(\"userData\"), join(app.getPath(\"appData\"), \"BOSS-CLI\"));",
            "setHarnessWindowFactory(showMainWindow);",
            "if (!app.requestSingleInstanceLock()) {",
        ),
        index,
        INDEX,
    )
    # 反向断言：确认框不得把默认 / 取消按钮放到「停止并退出」，旧目录接管不得递归删除或复制。
    # rename 失败后重建空 userData 目录（`mkdirSync(current, { recursive: true })`）是
    # 验收要求，不在禁止之列；禁止的是 rmSync / cpSync 与 rmdirSync 递归清空整棵目录树。
    if "defaultId: 1" in quit_ or "cancelId: 1" in quit_:
        raise ValueError(f"{QUIT} 的默认与取消按钮必须落在继续侧")
    for forbidden in ("rmSync(", "cpSync(", "rmdirSync(current, { recursive"):
        if forbidden in profile:
            raise ValueError(f"{PROFILE} 接管旧目录不得递归删除或复制：{forbidden}")
    # 显式配置目录：先校验再设置 userData / sessionData，默认分支才接管旧目录。
    checked += _ordered(
        (
            'app.setName("BOSS Harness");',
            "const profile = resolveUserDataProfile(process.env[USER_DATA_DIR_ENV], process.argv);",
            'app.setPath("userData", profile.userData);',
            'app.setPath("sessionData", profile.sessionData);',
            'adoptLegacyUserData(app.getPath("userData"), join(app.getPath("appData"), "BOSS-CLI"));',
            "setHarnessWindowFactory(showMainWindow);",
            "if (!app.requestSingleInstanceLock()) {",
        ),
        index,
        INDEX,
    )
    isolated_start = index.index('} else if (profile.kind === "isolated") {')
    default_start = index.index("} else {", isolated_start)
    default_end = index.index("let mainWindow", default_start)
    if "adoptLegacyUserData" in index[isolated_start:default_start]:
        raise ValueError(f"{INDEX} 的隔离分支不得读取旧用户目录")
    if "adoptLegacyUserData" not in index[default_start:default_end]:
        raise ValueError(f"{INDEX} 的默认分支必须保留旧目录接管")
    if index.count('app.setPath("userData"') != 1 or index.count('app.setPath("sessionData"') != 1:
        raise ValueError(f"{INDEX} 必须各设置一次 userData 与 sessionData")
    if index.count("adoptLegacyUserData(app.getPath") != 1:
        raise ValueError(f"{INDEX} 只能在默认分支接管一次旧目录")
    if "profile.kind === \"error\"" not in index or "if (!profileReady) {\n  app.exit(1);\n} else {" not in index:
        raise ValueError(f"{INDEX} 的非法配置必须退出且不得回落默认目录")
    if "mkdir" in profile[profile.index("export function resolveUserDataProfile"):profile.index("function directoryEntryCount")]:
        raise ValueError(f"{PROFILE} 的隔离目录解析不得创建或清理指定目录")
    checked += 5
    checked += _check_profile_behaviors()
    checked += _check_quit_behaviors()
    return checked + 1


def main() -> int:
    try:
        checked = check_lifecycle()
    except ValueError as error:
        print(f"桌面生命周期边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"桌面生命周期边界一致：{checked} 项接管、单实例与退出防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
