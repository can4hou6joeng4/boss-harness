// 供队列焦点检查复用的 TypeScript AST 分析器：只做事实提取，不做断言。
// 用法：node scripts/queue_focus_ast.mjs <tsx> <组件名> <ref1,ref2> <call1,call2>
// 输出 JSON；找不到组件或解析失败时输出 { "error": "..." } 并以 0 退出。
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(process.cwd() + "/");
const ts = require("typescript");

const [file, componentName, refNamesArg = "", callNamesArg = "", watchNamesArg = ""] = process.argv.slice(2);
const refNames = new Set(refNamesArg.split(",").filter(Boolean));
const callNames = new Set(callNamesArg.split(",").filter(Boolean));
const watchNames = new Set(watchNamesArg.split(",").filter(Boolean));

const norm = value => value.replace(/\s+/g, " ").trim();
const unwrap = node => {
  let current = node;
  while (current && ts.isParenthesizedExpression(current)) current = current.expression;
  return current;
};

let text;
let sf;
try {
  text = readFileSync(file, "utf8");
  sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
} catch (error) {
  process.stdout.write(JSON.stringify({ error: `无法读取或解析 ${file}: ${error.message}` }));
  process.exit(0);
}

const lineOf = node => sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;

const parents = new Map();
const walk = (node, parent = null) => {
  parents.set(node, parent);
  ts.forEachChild(node, child => walk(child, node));
};
walk(sf);

const fail = message => {
  process.stdout.write(JSON.stringify({ error: message }));
  process.exit(0);
};

let component = null;
for (const statement of sf.statements) {
  if (ts.isFunctionDeclaration(statement) && statement.name?.text === componentName) component = statement;
  if (component || !ts.isVariableStatement(statement)) continue;
  for (const declaration of statement.declarationList.declarations) {
    if (!ts.isIdentifier(declaration.name) || declaration.name.text !== componentName) continue;
    const initializer = declaration.initializer ? unwrap(declaration.initializer) : null;
    if (initializer && (ts.isArrowFunction(initializer) || ts.isFunctionExpression(initializer))
        && ts.isBlock(initializer.body)) {
      component = initializer;
    }
  }
}
// 组件也可能由 forwardRef / memo 包裹：在顶层变量初始化的调用里查找同名的具名函数表达式。
if (!component) {
  const findNamed = node => {
    if (ts.isFunctionExpression(node) && node.name?.text === componentName && ts.isBlock(node.body)) return node;
    let found = null;
    ts.forEachChild(node, child => { if (!found) found = findNamed(child); });
    return found;
  };
  for (const statement of sf.statements) {
    if (component || !ts.isVariableStatement(statement)) continue;
    for (const declaration of statement.declarationList.declarations) {
      if (component || !declaration.initializer || !ts.isCallExpression(declaration.initializer)) continue;
      component = findNamed(declaration.initializer);
    }
  }
}
if (!component?.body) fail(`找不到 ${componentName} 函数声明`);

const functionName = node => {
  let current = node;
  while (current) {
    if (ts.isFunctionDeclaration(current)) return current.name?.text ?? null;
    if (ts.isArrowFunction(current) || ts.isFunctionExpression(current)) {
      const parent = parents.get(current);
      if (parent && ts.isVariableDeclaration(parent) && ts.isIdentifier(parent.name)) return parent.name.text;
      return null;
    }
    if (ts.isMethodDeclaration(current)) return current.name?.getText(sf) ?? null;
    current = parents.get(current);
  }
  return null;
};

const enclosingIf = node => {
  let current = node;
  while (current) {
    if (ts.isIfStatement(current)) return norm(current.expression.getText(sf));
    current = parents.get(current);
  }
  return null;
};

const hookLocalNames = [];
let hookImportSource = null;
for (const statement of sf.statements) {
  if (!ts.isImportDeclaration(statement)) continue;
  const bindings = statement.importClause?.namedBindings;
  if (!bindings || !ts.isNamedImports(bindings)) continue;
  for (const element of bindings.elements) {
    const imported = element.propertyName?.text ?? element.name.text;
    if (imported === "useLayoutEffect") {
      hookImportSource = statement.moduleSpecifier.text;
      hookLocalNames.push(element.name.text);
    }
  }
}
const hookNames = new Set(hookLocalNames);

const importSources = {};
for (const statement of sf.statements) {
  if (!ts.isImportDeclaration(statement)) continue;
  const bindings = statement.importClause?.namedBindings;
  if (!bindings || !ts.isNamedImports(bindings)) continue;
  for (const element of bindings.elements) {
    if (watchNames.has(element.name.text)) importSources[element.name.text] = statement.moduleSpecifier.text;
  }
}

const watchShadowDeclarations = [];
(function scanWatchShadows(node) {
  const record = (name, kind) => {
    if (watchNames.has(name)) watchShadowDeclarations.push({ kind, name, line: lineOf(node) });
  };
  if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name)) record(node.name.text, "var");
  if (ts.isBindingElement(node) && ts.isIdentifier(node.name)) record(node.name.text, "binding");
  if (ts.isFunctionDeclaration(node) && node.name) record(node.name.text, "function");
  if (ts.isClassDeclaration(node) && node.name) record(node.name.text, "class");
  if (ts.isParameter(node) && ts.isIdentifier(node.name)) record(node.name.text, "parameter");
  ts.forEachChild(node, scanWatchShadows);
})(component);

const hookShadowDeclarations = [];
(function scanShadows(node) {
  if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && hookNames.has(node.name.text)) {
    hookShadowDeclarations.push({ kind: "var", name: node.name.text, line: lineOf(node) });
  }
  if (ts.isFunctionDeclaration(node) && node.name && hookNames.has(node.name.text)) {
    hookShadowDeclarations.push({ kind: "function", name: node.name.text, line: lineOf(node) });
  }
  if (ts.isParameter(node) && ts.isIdentifier(node.name) && hookNames.has(node.name.text)) {
    hookShadowDeclarations.push({ kind: "parameter", name: node.name.text, line: lineOf(node) });
  }
  ts.forEachChild(node, scanShadows);
})(component);

const isHookCall = node =>
  ts.isCallExpression(node) && ts.isIdentifier(node.expression) && hookNames.has(node.expression.text);

const callbackInfo = call => {
  const fn = call.arguments[0];
  if (!fn || !ts.isArrowFunction(fn) || !ts.isBlock(fn.body)) return null;
  const statements = fn.body.statements;
  const first = statements[0] ?? null;
  const firstBindings = [];
  if (first && ts.isVariableStatement(first)) {
    for (const declaration of first.declarationList.declarations) {
      if (!ts.isIdentifier(declaration.name)) continue;
      const initializer = declaration.initializer ? unwrap(declaration.initializer) : null;
      const binding = { name: declaration.name.text, ref: null, identifier: null };
      if (initializer && ts.isPropertyAccessExpression(initializer) && ts.isIdentifier(initializer.expression)
          && initializer.name.text === "current") {
        binding.ref = initializer.expression.text;
      } else if (initializer && ts.isIdentifier(initializer)) {
        binding.identifier = initializer.text;
      }
      firstBindings.push(binding);
    }
  }
  const firstRef = firstBindings.find(binding => binding.ref)?.ref ?? null;
  return {
    firstBindings,
    firstRef,
    firstStatement: first ? norm(first.getText(sf)) : "",
    statementCount: statements.length,
    body: statements.map(statement =>
      statement.getText(sf).split("\n").map(line => line.trim()).filter(Boolean).join("\n")).join("\n"),
  };
};

const directHookStatements = component.body.statements.filter(statement =>
  ts.isExpressionStatement(statement) && isHookCall(statement.expression));
const directHooks = directHookStatements.map(statement => {
  const call = statement.expression;
  return {
    line: lineOf(statement),
    firstRef: callbackInfo(call)?.firstRef ?? null,
    firstBindings: callbackInfo(call)?.firstBindings ?? [],
    firstStatement: callbackInfo(call)?.firstStatement ?? "",
    statementCount: callbackInfo(call)?.statementCount ?? 0,
    body: callbackInfo(call)?.body ?? "",
    start: call.pos,
    end: call.end,
  };
});
const directCalls = new Set(directHookStatements.map(statement => statement.expression));

const nestedHooks = [];
(function scanNested(node) {
  if (isHookCall(node) && !directCalls.has(node)) {
    nestedHooks.push({
      line: lineOf(node),
      container: functionName(node),
      firstRef: callbackInfo(node)?.firstRef ?? null,
    });
  }
  ts.forEachChild(node, scanNested);
})(component);

const topLevelReturns = [];
for (const statement of component.body.statements) {
  if (ts.isReturnStatement(statement)) {
    topLevelReturns.push({ line: lineOf(statement), text: norm(statement.getText(sf)) });
  }
}

let panelReturnLine = null;
for (const statement of component.body.statements) {
  if (panelReturnLine !== null) break;
  if (ts.isReturnStatement(statement) && statement.expression
      && statement.expression.kind === ts.SyntaxKind.NullKeyword) {
    panelReturnLine = lineOf(statement);
  } else if (ts.isIfStatement(statement)) {
    for (const branch of [statement.thenStatement, statement.elseStatement]) {
      if (branch && ts.isReturnStatement(branch) && branch.expression
          && branch.expression.kind === ts.SyntaxKind.NullKeyword) {
        panelReturnLine = lineOf(branch);
      }
    }
  }
}

const directHookLine = node => {
  for (const hook of directHooks) {
    if (node.pos >= hook.start && node.end <= hook.end) return hook.line;
  }
  return null;
};

const refAssignments = [];
const calls = [];
(function scanFacts(node) {
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.EqualsToken
      && ts.isPropertyAccessExpression(node.left) && ts.isIdentifier(node.left.expression)
      && node.left.name.text === "current" && refNames.has(node.left.expression.text)) {
    refAssignments.push({
      ref: node.left.expression.text,
      rhs: norm(unwrap(node.right).getText(sf)),
      line: lineOf(node),
      container: functionName(node),
      ifCondition: enclosingIf(node),
      hookLine: directHookLine(node),
    });
  }
  if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && callNames.has(node.expression.text)) {
    calls.push({
      name: node.expression.text,
      args: node.arguments.map(argument => norm(argument.getText(sf))),
      line: lineOf(node),
      container: functionName(node),
      ifCondition: enclosingIf(node),
      hookLine: directHookLine(node),
    });
  }
  ts.forEachChild(node, scanFacts);
})(component);

const jsxElements = [];
(function scanJsx(node) {
  if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
    const attributes = {};
    let hasQueueAttribute = false;
    for (const attribute of node.attributes.properties) {
      if (!ts.isJsxAttribute(attribute)) continue;
      const name = attribute.name.getText(sf);
      if (!name.startsWith("data-queue")) continue;
      hasQueueAttribute = true;
      const initializer = attribute.initializer;
      if (!initializer) attributes[name] = null;
      else if (ts.isJsxExpression(initializer)) attributes[name] = initializer.expression ? norm(initializer.expression.getText(sf)) : null;
      else if (ts.isStringLiteral(initializer)) attributes[name] = initializer.text;
      else attributes[name] = norm(initializer.getText(sf));
    }
    if (hasQueueAttribute) {
      const handlers = {};
      for (const attribute of node.attributes.properties) {
        if (!ts.isJsxAttribute(attribute)) continue;
        const name = attribute.name.getText(sf);
        if (name !== "onClick" && name !== "onChange" && name !== "onKeyDown") continue;
        const initializer = attribute.initializer;
        if (initializer && ts.isJsxExpression(initializer) && initializer.expression) {
          handlers[name] = norm(initializer.expression.getText(sf));
        }
      }
      jsxElements.push({ tag: node.tagName.getText(sf), line: lineOf(node), attributes, handlers });
    }
  }
  ts.forEachChild(node, scanJsx);
})(component);

process.stdout.write(JSON.stringify({
  component: componentName,
  hookImportSource,
  hookLocalNames,
  hookShadowDeclarations,
  importSources,
  watchShadowDeclarations,
  directHooks: directHooks.map(({ start, end, ...rest }) => rest),
  nestedHooks,
  topLevelReturns,
  panelReturnLine,
  refAssignments,
  calls,
  jsxElements,
}));
