#!/usr/bin/env node

import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(join(ROOT, "package.json"));
const ts = require("typescript");

const MAIN = "apps/desktop/src/main";
const PRELOAD = "apps/desktop/src/preload";
const TRUSTED_SENDER_FILE = `${MAIN}/trustedIpc.ts`;
const TRUSTED_SENDER_MODULE = "./trustedIpc";
const MAIN_FRAME_PUSH_FILE = `${MAIN}/mainFramePush.ts`;
const MAIN_FRAME_PUSH_MODULE = "./mainFramePush";
const IPC_VALUE_NAMES = new Set(["ipcRenderer", "ipcMain"]);
const IPC_RENDERER_METHODS = new Set([
  "invoke", "send", "sendSync", "on", "once", "addListener", "removeListener", "off",
]);
const IPC_MAIN_METHODS = new Set([
  "handle", "handleOnce", "on", "once", "addListener",
  "removeListener", "off", "removeHandler",
]);
const IPC_MAIN_MODULES = new Set(["handle", "handleOnce"]);
const IPC_MAIN_RECEIVERS = new Set(["on", "once", "addListener"]);
const DANGEROUS_SEND_METHODS = new Set([
  "send", "sendSync", "sendToFrame", "postMessage", "reply", "emit",
]);
const WRAPPER_METHODS = new Map([
  ["sendChannel", "sendToTrustedMainFrame"],
  ["sendWhenLoaded", "sendToTrustedMainFrameWhenLoaded"],
]);

function fail(message) {
  throw new Error(message);
}

function location(record, node) {
  const line = record.sourceFile.getLineAndCharacterOfPosition(node.getStart(record.sourceFile)).line + 1;
  return `${record.relative}:${line}`;
}

function failAt(record, node, message) {
  fail(`${location(record, node)}：${message}`);
}

function walk(node, visit) {
  visit(node);
  node.forEachChild(child => {
    walk(child, visit);
  });
}

function collectParents(sourceFile) {
  const parents = new Map();
  function visit(node) {
    node.forEachChild(child => {
      parents.set(child, node);
      visit(child);
    });
  }
  visit(sourceFile);
  return parents;
}

function parseRecord(relativePath, text) {
  const sourceFile = ts.createSourceFile(
    relativePath, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS,
  );
  return {
    relative: relativePath,
    text,
    sourceFile,
    parents: collectParents(sourceFile),
  };
}

function collectFiles(root, directory) {
  const files = new Map();
  function visit(folder) {
    for (const entry of readdirSync(folder, { withFileTypes: true })) {
      const absolute = join(folder, entry.name);
      if (entry.isDirectory()) visit(absolute);
      else if (entry.isFile() && entry.name.endsWith(".ts")) {
        const relativePath = relative(root, absolute).split(sep).join("/");
        files.set(relativePath, readFileSync(absolute, "utf8"));
      }
    }
  }
  visit(join(root, directory));
  return files;
}

function parseAll(files) {
  const records = new Map();
  for (const [relativePath, text] of files) {
    if (!relativePath.endsWith(".ts")) continue;
    records.set(relativePath, parseRecord(relativePath, text));
  }
  return records;
}

function recordFor(records, relativePath) {
  const record = records.get(relativePath);
  if (!record) fail(`缺少桌面文件 ${relativePath}`);
  return record;
}

function propertyName(node) {
  if (ts.isPropertyAccessExpression(node) && ts.isIdentifier(node.name)) {
    return node.name.text;
  }
  if (
    ts.isElementAccessExpression(node)
    && ts.isStringLiteral(node.argumentExpression)
  ) {
    return node.argumentExpression.text;
  }
  return null;
}

function isDoubleQuotedString(node, sourceFile) {
  return ts.isStringLiteral(node) && sourceFile.text[node.getStart(sourceFile)] === '"';
}

function requireLiteral(call, record, index, label) {
  const argument = call.arguments[index];
  if (!argument || !isDoubleQuotedString(argument, record.sourceFile)) {
    failAt(record, call, `${label}通道必须使用双引号字符串字面量`);
  }
  return argument.text;
}

function importedBindings(record) {
  const modules = new Map();
  for (const statement of record.sourceFile.statements) {
    if (!ts.isImportDeclaration(statement)) continue;
    if (!ts.isStringLiteral(statement.moduleSpecifier)) continue;
    const moduleName = statement.moduleSpecifier.text;
    const clause = statement.importClause;
    if (!clause) continue;
    const bindings = modules.get(moduleName) ?? new Map();
    if (clause.name) {
      failAt(record, clause, `不得从 ${moduleName} 使用默认导入`);
    }
    if (!clause.namedBindings) {
      modules.set(moduleName, bindings);
      continue;
    }
    if (ts.isNamespaceImport(clause.namedBindings)) {
      failAt(record, clause.namedBindings, `不得从 ${moduleName} 使用命名空间导入`);
    }
    for (const element of clause.namedBindings.elements) {
      const imported = (element.propertyName ?? element.name).text;
      const local = element.name.text;
      bindings.set(local, {
        imported,
        local,
        typeOnly: clause.isTypeOnly || element.isTypeOnly,
        node: element,
      });
    }
    modules.set(moduleName, bindings);
  }
  return modules;
}

function exactImport(record, modules, moduleName, importedName, label) {
  const bindings = modules.get(moduleName) ?? new Map();
  const matches = [...bindings.values()].filter(binding => binding.imported === importedName);
  if (matches.length !== 1) {
    fail(`${record.relative} 缺少 ${label}：必须从 ${moduleName} 具名导入 ${importedName}`);
  }
  const binding = matches[0];
  if (binding.typeOnly) {
    fail(`${record.relative} 的 ${label} 必须是值导入`);
  }
  if (binding.local !== importedName) {
    fail(`${record.relative} 的 ${label} 不得使用 import 别名`);
  }
  return binding;
}

function bindingIdentifiers(sourceFile) {
  const found = [];
  function addName(name, node) {
    if (ts.isIdentifier(name)) {
      found.push({ name: name.text, identifier: name, node });
      return;
    }
    for (const element of name.elements) {
      if (ts.isBindingElement(element)) addName(element.name, element);
    }
  }
  walk(sourceFile, node => {
    if (ts.isVariableDeclaration(node)) addName(node.name, node);
    else if (ts.isParameter(node)) addName(node.name, node);
    else if (ts.isFunctionDeclaration(node) && node.name) addName(node.name, node);
    else if (ts.isFunctionExpression(node) && node.name) addName(node.name, node);
    else if (ts.isClassDeclaration(node) && node.name) addName(node.name, node);
    else if (ts.isEnumDeclaration(node)) addName(node.name, node);
  });
  return found;
}

function validateTrustedSenderDefinitions(records) {
  const trusted = recordFor(records, TRUSTED_SENDER_FILE);
  const exported = trusted.sourceFile.statements.filter(statement =>
    ts.isFunctionDeclaration(statement)
    && statement.name?.text === "trustedSender"
    && statement.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.ExportKeyword)
  );
  if (exported.length !== 1) {
    fail(`${TRUSTED_SENDER_FILE} 必须恰好导出一个 trustedSender 函数`);
  }

  const trustedImports = new Map();
  for (const record of records.values()) {
    for (const binding of bindingIdentifiers(record.sourceFile)) {
      if (binding.name === "trustedSender" && record !== trusted) {
        failAt(record, binding.identifier, "不得在受信模块外定义或遮蔽 trustedSender");
      }
    }
    const modules = importedBindings(record);
    for (const [moduleName, bindings] of modules) {
      for (const binding of bindings.values()) {
        if (binding.imported !== "trustedSender" && binding.local !== "trustedSender") continue;
        if (moduleName !== TRUSTED_SENDER_MODULE) {
          failAt(record, binding.node, `trustedSender 必须从 ${TRUSTED_SENDER_MODULE} 导入`);
        }
        if (binding.imported !== "trustedSender" || binding.local !== "trustedSender") {
          failAt(record, binding.node, "trustedSender 不得使用 import 别名");
        }
        if (binding.typeOnly) {
          failAt(record, binding.node, "trustedSender 必须是值导入");
        }
        trustedImports.set(record.relative, binding);
      }
    }
  }
  return trustedImports;
}

function validateIpcImports(record) {
  const modules = importedBindings(record);
  const electron = modules.get("electron") ?? new Map();
  const ipcLocals = new Map();
  const expected = record.relative.startsWith(`${PRELOAD}/`) ? "ipcRenderer" : "ipcMain";
  const unexpected = expected === "ipcMain" ? "ipcRenderer" : "ipcMain";
  for (const binding of electron.values()) {
    if (!IPC_VALUE_NAMES.has(binding.imported)) continue;
    if (binding.imported !== expected) {
      failAt(record, binding.node, `当前进程不得导入 ${binding.imported}`);
    }
    if (binding.typeOnly) {
      failAt(record, binding.node, `${binding.imported} 必须是值导入`);
    }
    if (binding.local !== binding.imported) {
      failAt(record, binding.node, `IPC 对象不得使用 import 别名：${binding.imported}`);
    }
    if (ipcLocals.has(binding.local)) {
      failAt(record, binding.node, `IPC 对象重复导入：${binding.imported}`);
    }
    ipcLocals.set(binding.local, binding);
  }

  for (const binding of bindingIdentifiers(record.sourceFile)) {
    if (IPC_VALUE_NAMES.has(binding.name)) {
      failAt(record, binding.identifier, `不得本地定义或遮蔽 ${binding.name}`);
    }
  }
  return ipcLocals;
}

function validateIpcReferences(record, ipcLocals, api, methods) {
  const calls = [];
  walk(record.sourceFile, node => {
    if (ts.isPropertyAccessExpression(node) && IPC_VALUE_NAMES.has(node.name.text)) {
      if (!ipcLocals.has(node.name.text)) {
        failAt(record, node, `IPC 对象必须直接来自 electron 具名导入：${node.name.text}`);
      }
    }
    if (
      ts.isElementAccessExpression(node)
      && ts.isStringLiteral(node.argumentExpression)
      && IPC_VALUE_NAMES.has(node.argumentExpression.text)
    ) {
      failAt(record, node, "IPC 对象不得通过动态属性访问");
    }
    if (!ts.isIdentifier(node) || !ipcLocals.has(node.text)) return;
    const parent = record.parents.get(node);
    if (ts.isImportSpecifier(parent)) return;
    if (ts.isPropertyAccessExpression(parent) && parent.name === node) return;
    if (!ts.isPropertyAccessExpression(parent) || parent.expression !== node) {
      failAt(record, node, "IPC 对象只能作为已登记方法调用的直接接收者，不得别名、传参或类型断言");
    }
    const call = record.parents.get(parent);
    if (
      !ts.isIdentifier(parent.name)
      || parent.questionDotToken
      || !ts.isCallExpression(call)
      || call.expression !== parent
      || call.questionDotToken
    ) {
      failAt(record, parent, "IPC 方法必须直接调用，不得动态取属性、可选调用或借用方法引用");
    }
    const method = parent.name.text;
    if (!methods.has(method)) {
      failAt(record, parent, `桌面 IPC 不支持 ${api}.${method}`);
    }
    const channel = requireLiteral(call, record, 0, `${api}.${method}`);
    if (!channel) failAt(record, call, "IPC 通道不得为空");
    calls.push({ file: record.relative, method, channel, call, property: parent });
  });
  return calls;
}

function findTopLevelFunctions(record, name) {
  return record.sourceFile.statements.filter(statement =>
    ts.isFunctionDeclaration(statement) && statement.name?.text === name
  );
}

function topLevelFunction(record, name) {
  const matches = findTopLevelFunctions(record, name);
  if (matches.length !== 1) {
    fail(`${record.relative} 必须恰好声明一个顶层函数 ${name}`);
  }
  return matches[0];
}

function namedHandler(record, identifier) {
  const matches = [];
  for (const statement of record.sourceFile.statements) {
    if (ts.isFunctionDeclaration(statement) && statement.name?.text === identifier.text) {
      matches.push(statement);
      continue;
    }
    if (!ts.isVariableStatement(statement)) continue;
    for (const declaration of statement.declarationList.declarations) {
      if (
        ts.isIdentifier(declaration.name)
        && declaration.name.text === identifier.text
        && declaration.initializer
        && (ts.isArrowFunction(declaration.initializer) || ts.isFunctionExpression(declaration.initializer))
      ) {
        matches.push(declaration.initializer);
      }
    }
  }
  if (matches.length !== 1) {
    failAt(record, identifier, `具名 IPC handler ${identifier.text} 必须解析到唯一的本地函数`);
  }
  return matches[0];
}

function callbackFunction(record, argument) {
  if (ts.isArrowFunction(argument) || ts.isFunctionExpression(argument)) return argument;
  if (ts.isIdentifier(argument)) return namedHandler(record, argument);
  failAt(record, argument, "IPC 接收型处理器必须是可静态解析的函数或具名本地函数");
}

function validateTrustedCallback(record, callback, trustedImport) {
  if (!trustedImport) {
    fail(`${record.relative} 的 IPC handler 所在文件必须从 ${TRUSTED_SENDER_MODULE} 导入 trustedSender`);
  }
  const firstParameter = callback.parameters[0];
  if (!firstParameter || !ts.isIdentifier(firstParameter.name) || firstParameter.name.text !== "event") {
    failAt(record, callback, "IPC 接收型处理器首参必须命名为 event");
  }
  let statement;
  let firstExpression;
  if (ts.isBlock(callback.body)) {
    statement = callback.body.statements[0];
    if (!statement || !ts.isExpressionStatement(statement)) {
      failAt(record, callback, "IPC 处理器首条语句必须是 trustedSender(event)");
    }
    firstExpression = statement.expression;
  } else {
    statement = callback.body;
    firstExpression = callback.body;
  }
  if (
    !ts.isCallExpression(firstExpression)
    || !ts.isIdentifier(firstExpression.expression)
    || firstExpression.expression.text !== "trustedSender"
    || firstExpression.arguments.length !== 1
    || !ts.isIdentifier(firstExpression.arguments[0])
    || firstExpression.arguments[0].text !== "event"
  ) {
    failAt(record, statement, "IPC 处理器首条语句必须是 trustedSender(event)");
  }
}

function validateMainFramePush(records) {
  const record = recordFor(records, MAIN_FRAME_PUSH_FILE);
  const sender = topLevelFunction(record, "sendToTrustedMainFrame");
  const sends = [];
  walk(sender.body, node => {
    if (ts.isPropertyAccessExpression(node) && node.name.text === "send") sends.push(node);
  });
  if (sends.length !== 1) {
    fail(`${MAIN_FRAME_PUSH_FILE} 的 sendToTrustedMainFrame 必须恰好直发一次 webContents.send`);
  }
  const send = sends[0];
  const contents = send.expression;
  const call = record.parents.get(send);
  if (
    !ts.isPropertyAccessExpression(contents)
    || contents.name.text !== "webContents"
    || !ts.isIdentifier(contents.expression)
    || contents.expression.text !== "window"
    || !ts.isCallExpression(call)
    || call.expression !== send
    || call.questionDotToken
    || send.questionDotToken
    || !ts.isIdentifier(call.arguments[0])
    || call.arguments[0].text !== "channel"
    || !ts.isIdentifier(call.arguments[1])
    || call.arguments[1].text !== "payload"
  ) {
    failAt(record, send, "受信发送器只允许 window.webContents.send(channel, payload)");
  }
  return send;
}

function validateWrappers(records, recordsByArea) {
  const harness = recordFor(records, `${MAIN}/harness.ts`);
  const modules = importedBindings(harness);
  const allowedCalls = new Set();
  const importedNames = new Map();
  for (const [wrapper, senderName] of WRAPPER_METHODS) {
    const binding = exactImport(
      harness, modules, MAIN_FRAME_PUSH_MODULE, senderName, `受信发送器 ${senderName}`,
    );
    importedNames.set(senderName, binding);
    const wrapperNode = topLevelFunction(harness, wrapper);
    const calls = [];
    walk(wrapperNode.body, node => {
      if (
        ts.isCallExpression(node)
        && ts.isIdentifier(node.expression)
        && node.expression.text === senderName
      ) {
        calls.push(node);
      }
    });
    if (calls.length !== 1) {
      fail(`${harness.relative} 的 ${wrapper} 必须恰好委托一次 ${senderName}`);
    }
    const call = calls[0];
    if (
      call.questionDotToken
      || call.arguments.length < 2
      || !ts.isIdentifier(call.arguments[1])
      || call.arguments[1].text !== "channel"
    ) {
      failAt(harness, call, `${wrapper} 必须把原始 channel 参数交给 ${senderName}`);
    }
    allowedCalls.add(call);
  }

  const wrapperNames = new Set(WRAPPER_METHODS.keys());
  for (const record of records.values()) {
    for (const binding of bindingIdentifiers(record.sourceFile)) {
      if (!wrapperNames.has(binding.name)) continue;
      if (record === harness && findTopLevelFunctions(harness, binding.name).includes(binding.node)) {
        continue;
      }
      failAt(record, binding.identifier, `不得定义或遮蔽受信发送包装 ${binding.name}`);
    }
  }

  const sentChannels = [];
  for (const record of records.values()) {
    walk(record.sourceFile, node => {
      if (!ts.isIdentifier(node) || !wrapperNames.has(node.text)) return;
      const parent = record.parents.get(node);
      if (
        record === harness
        && findTopLevelFunctions(harness, node.text).some(fn => fn.name === node)
      ) {
        return;
      }
      if (
        !ts.isCallExpression(parent)
        || parent.expression !== node
        || parent.questionDotToken
      ) {
        failAt(record, node, `受信发送包装 ${node.text} 不得别名或借用`);
      }
      if (record !== harness) {
        failAt(record, node, `受信发送包装 ${node.text} 只能来自 harness.ts`);
      }
      sentChannels.push({
        file: record.relative,
        channel: requireLiteral(parent, record, 1, node.text),
        source: node.text,
      });
    });
  }

  for (const record of recordsByArea.main) {
    if (record !== harness) continue;
    walk(record.sourceFile, node => {
      if (!ts.isIdentifier(node) || !importedNames.has(node.text)) return;
      const parent = record.parents.get(node);
      if (ts.isImportSpecifier(parent)) return;
      if (!ts.isCallExpression(parent) || parent.expression !== node || parent.questionDotToken) {
        failAt(record, node, `受信发送器 ${node.text} 不得别名、传参或借用`);
      }
      if (allowedCalls.has(parent)) return;
      sentChannels.push({
        file: record.relative,
        channel: requireLiteral(parent, record, 1, node.text),
        source: node.text,
      });
    });
  }
  return sentChannels;
}

function validateUnsafeSendAccess(records, allowedSend, ipcProperties) {
  for (const record of records.values()) {
    walk(record.sourceFile, node => {
      if (ts.isElementAccessExpression(node)) {
        const parent = record.parents.get(node);
        if (ts.isCallExpression(parent) && parent.expression === node) {
          failAt(record, node, "桌面 IPC 区域不得通过动态属性调用发送方法");
        }
        const method = propertyName(node);
        if (method && DANGEROUS_SEND_METHODS.has(method)) {
          failAt(record, node, `不得通过动态属性访问 IPC 发送方法 ${method}`);
        }
      }
      if (!ts.isPropertyAccessExpression(node)) return;
      const method = propertyName(node);
      if (!method || !DANGEROUS_SEND_METHODS.has(method)) return;
      if (node === allowedSend || ipcProperties.has(node)) return;
      failAt(
        record,
        node,
        `IPC 发送必须经受信发送器或已登记 ipcRenderer 调用，不得使用 ${method}`,
      );
    });
  }
}

function analyze(files) {
  const records = parseAll(files);
  const recordsByArea = {
    main: [...records.values()].filter(record => record.relative.startsWith(`${MAIN}/`)),
    preload: [...records.values()].filter(record => record.relative.startsWith(`${PRELOAD}/`)),
  };
  if (!recordsByArea.main.length || !recordsByArea.preload.length) {
    fail("缺少桌面 main 或 preload TypeScript 源文件");
  }

  const trustedImports = validateTrustedSenderDefinitions(records);
  const result = {
    invokes: [],
    sends: [],
    subscriptions: [],
    subscriptionRemovals: [],
    handlers: [],
    receivers: [],
    eventRemovals: [],
    handlerRemovals: [],
  };
  const ipcProperties = new Set();

  for (const record of recordsByArea.preload) {
    const ipcLocals = validateIpcImports(record);
    const calls = validateIpcReferences(record, ipcLocals, "ipcRenderer", IPC_RENDERER_METHODS);
    for (const item of calls) {
      ipcProperties.add(item.property);
      const publicItem = { file: item.file, method: item.method, channel: item.channel };
      if (item.method === "invoke") result.invokes.push(publicItem);
      else if (item.method === "send" || item.method === "sendSync") result.sends.push(publicItem);
      else if (["on", "once", "addListener"].includes(item.method)) {
        result.subscriptions.push(publicItem);
      } else {
        result.subscriptionRemovals.push(publicItem);
      }
    }
  }

  for (const record of recordsByArea.main) {
    const ipcLocals = validateIpcImports(record);
    const calls = validateIpcReferences(record, ipcLocals, "ipcMain", IPC_MAIN_METHODS);
    for (const item of calls) {
      ipcProperties.add(item.property);
      const publicItem = { file: item.file, method: item.method, channel: item.channel };
      if (IPC_MAIN_MODULES.has(item.method)) result.handlers.push(publicItem);
      else if (IPC_MAIN_RECEIVERS.has(item.method)) result.receivers.push(publicItem);
      else if (item.method === "removeHandler") result.handlerRemovals.push(publicItem);
      else result.eventRemovals.push(publicItem);
      if (IPC_MAIN_MODULES.has(item.method) || IPC_MAIN_RECEIVERS.has(item.method)) {
        const callback = callbackFunction(record, item.call.arguments[1]);
        validateTrustedCallback(record, callback, trustedImports.get(record.relative));
      }
    }
  }

  const allowedSend = validateMainFramePush(records);
  const sentChannels = validateWrappers(records, recordsByArea);
  validateUnsafeSendAccess(records, allowedSend, ipcProperties);
  return { ...result, sentChannels };
}

function scanRepository(root) {
  const files = new Map([
    ...collectFiles(root, MAIN),
    ...collectFiles(root, PRELOAD),
  ]);
  process.stdout.write(JSON.stringify(analyze(files)));
}

function fixture({ handlers = `
function namedHandler(event: any): void {
  trustedSender(event);
}
ipcMain.handle("legal:invoke", (event) => {
  // 普通注释不改变首条语句
  trustedSender(event);
});
ipcMain.on("legal:event", namedHandler);
` } = {}) {
  return new Map([
    [`${MAIN}/trustedIpc.ts`, `
import type { IpcMainEvent, IpcMainInvokeEvent } from "electron";
import { isTrustedRendererUrl } from "./security";
const windows = new Set<any>();
export function setTrustedIpcWindows(next: ReadonlySet<any>): void {
  void windows; void next;
}
export function trustedSender(event: IpcMainEvent | IpcMainInvokeEvent): void {
  if (!event.sender || !isTrustedRendererUrl("file:///entry")) throw new Error("untrusted");
}
`],
    [`${MAIN}/security.ts`, `export function isTrustedRendererUrl(_url: string): boolean { return true; }\n`],
    [`${MAIN}/mainFramePush.ts`, `
export function sendToTrustedMainFrame(
  window: any, channel: string, payload: unknown,
): void {
  window.webContents.send(channel, payload);
}
export function sendToTrustedMainFrameWhenLoaded(
  window: any, channel: string, payload: unknown,
): void {
  sendToTrustedMainFrame(window, channel, payload);
}
`],
    [`${MAIN}/harness.ts`, `
import { ipcMain } from "electron";
import { trustedSender } from "./trustedIpc";
import {
  sendToTrustedMainFrame,
  sendToTrustedMainFrameWhenLoaded,
} from "./mainFramePush";
function sendChannel(window: any, channel: string, payload: unknown): void {
  sendToTrustedMainFrame(window, channel, payload);
}
function sendWhenLoaded(window: any, channel: string, payload: unknown): void {
  sendToTrustedMainFrameWhenLoaded(window, channel, payload);
}
${handlers}
sendChannel({}, "legal:push", {});
sendWhenLoaded({}, "legal:deferred", {});
`],
    [`${PRELOAD}/index.ts`, `
import { ipcRenderer } from "electron";
ipcRenderer.invoke("legal:invoke");
ipcRenderer.on("legal:push", () => {});
`],
  ]);
}

function runProbes() {
  let passed = 0;
  function expectFailure(name, mutate) {
    const files = fixture();
    mutate(files);
    try {
      analyze(files);
    } catch {
      passed += 1;
      return;
    }
    fail(`负向探针未拒绝：${name}`);
  }
  function expectPass(name, files) {
    try {
      analyze(files);
    } catch (error) {
      fail(`合法探针被拒绝：${name}：${error instanceof Error ? error.message : String(error)}`);
    }
    passed += 1;
  }

  expectPass("普通注释位于 trustedSender 前", fixture());
  expectPass("具名 handler", fixture({
    handlers: `
function namedHandler(event: any): void {
  trustedSender(event);
}
ipcMain.handle("legal:invoke", namedHandler);
`,
  }));

  expectFailure("ipcRenderer import 别名", files => {
    files.set(`${PRELOAD}/index.ts`, `
import { ipcRenderer as renderer } from "electron";
renderer.invoke("legal:invoke");
renderer.on("legal:push", () => {});
`);
  });
  expectFailure("类型断言后的 sendSync", files => {
    const text = files.get(`${PRELOAD}/index.ts`);
    files.set(`${PRELOAD}/index.ts`, text
      + '\n(ipcRenderer as typeof ipcRenderer).sendSync("legal:send");\n');
  });
  expectFailure("ipcMain 赋值给别名", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text + "\nconst alias = ipcMain;\nvoid alias;\n");
  });
  expectFailure("ipcMain 传给函数", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text
      + "\nfunction consume(value: unknown): void { void value; }\nconsume(ipcMain);\n");
  });
  expectFailure("webContents.send 绕过", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text
      + '\ndeclare const webContents: { send(channel: string, payload: unknown): void };\n'
      + 'webContents.send("legal:push", {});\n');
  });
  expectFailure("sendChannel 动态通道", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text
      + '\nconst dynamicChannel = "legal:push";\n'
      + 'sendChannel({}, dynamicChannel, {});\n');
  });
  expectFailure("event 动态 reply", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text.replace(
      "  trustedSender(event);\n});",
      '  trustedSender(event);\n  event["reply"]("legal:invoke", {});\n});',
    ));
  });
  expectFailure("event.senderFrame.send", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text.replace(
      "  trustedSender(event);\n});",
      '  trustedSender(event);\n  event.senderFrame.send("legal:invoke", {});\n});',
    ));
  });
  expectFailure("本地假 trustedSender", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text.replace(
      'import { trustedSender } from "./trustedIpc";',
      'function trustedSender(_event: any): void {}',
    ));
  });
  expectFailure("错误来源的 trustedSender", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text.replace("./trustedIpc", "./fakeTrusted"));
    files.set(`${MAIN}/fakeTrusted.ts`, "export function trustedSender(_event: any): void {}\n");
  });
  expectFailure("trustedSender import 别名", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text
      .replace('import { trustedSender } from "./trustedIpc";',
        'import { trustedSender as trust } from "./trustedIpc";')
      .replaceAll("trustedSender(event)", "trust(event)"));
  });
  expectFailure("ipcMain 方法引用", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text + "\nconst handle = ipcMain.handle;\nvoid handle;\n");
  });
  expectFailure("ipcMain 动态属性", files => {
    const text = files.get(`${MAIN}/harness.ts`);
    files.set(`${MAIN}/harness.ts`, text
      + '\nipcMain["handle"]("legal:dynamic", namedHandler);\n');
  });

  process.stdout.write(`PASS ${passed}`);
}

try {
  if (process.argv.includes("--probes")) runProbes();
  else scanRepository(ROOT);
} catch (error) {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(2);
}
