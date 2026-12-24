#!/usr/bin/env python3
"""固化 CI 接线不变量：每个检查脚本都在工作流里被命名步骤执行。

`npm run check` 在本地通过 `scripts/run_checks_parallel.py` 按
`scripts/check_manifest.txt` 并行遍历全部检查脚本；CI 的元检查（版本、协议、
工作流安全、本脚本与离线边界）保留为 `.github/workflows/build.yml` 中独立的
`- name: Verify ...` / `run: python scripts/check_*.py` 步骤，其余脚本由工作流
调用同一个并行执行器按清单调度。新增脚本漏接 CI 时回归保护只在本地生效，
删除脚本后残留清单行会让 CI 直接失败。这里解析工作流中的脚本引用与清单条目，
与 `scripts/check_*.py` 的实际文件双向核对：每个脚本要么由 `run:` 命令真正
执行且所在步骤带 Verify 名称，要么在清单中占一行且该行保留原 Verify 步骤名。
单行 `run:` 与 `run: |` 多行块都计入；仅出现在 `env:`、注释或文档文本中的
路径不算接线。清单脚本路径允许追加 `|<主版本>.<次版本>+` 版本约束后缀（如
`scripts/check_codex_config.py|3.11+`），运行时由 `run_checks_parallel.py`
按解释器版本跳过；接线核对只看约束前的脚本路径。
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

DOCS = "docs/TECHNICAL_REFERENCE.md"
WORKFLOW = ".github/workflows/build.yml"
MANIFEST = "scripts/check_manifest.txt"
SCRIPT_DIR = "scripts"
SCRIPT_GLOB = "check_*.py"
RUN_PATTERN = re.compile(r"^\s*-?\s*run:\s*(.*)$")
REFERENCE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_.-])(scripts/check_[a-z0-9_]+\.py)(?![A-Za-z0-9_.])"
)
INVOCATION_PATTERN = re.compile(r"\bpython\s+(scripts/check_[a-z0-9_]+\.py)\b")
MANIFEST_LINE = re.compile(
    r"^(Verify [^\s].*?)  (scripts/check_[a-z0-9_]+\.py)(?:\|\d+\.\d+\+)?$"
)
STEP_NAME_LINE = re.compile(r"^\s*-\s+name:\s*(.*?)\s*$")
STEP_START = re.compile(r"^\s+-\s")
BLOCK_SCALARS = {"|", "|-", "|+", ">", ">-", ">+"}
STEP_NAME_PREFIX = "Verify "


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


@dataclass(frozen=True)
class ManifestEntry:
    """清单里的一行：原 Verify 步骤名与脚本的仓库相对路径。"""

    step_name: str
    script: str


def scan_scripts() -> list[str]:
    return [
        f"{SCRIPT_DIR}/{path.name}"
        for path in sorted((ROOT / SCRIPT_DIR).glob(SCRIPT_GLOB))
    ]


def manifest_line(line: str) -> tuple[str, str] | None:
    """解析一行清单；空行、注释与不合规行分别跳过或报格式错误。

    返回的脚本路径不含 `|<主版本>.<次版本>+` 版本约束后缀。
    """
    if not line.strip() or line.lstrip().startswith("#"):
        return None
    match = MANIFEST_LINE.match(line)
    if match is None:
        raise ValueError(f"清单项不是 `Verify <步骤名>  <脚本路径>` 形态：{line}")
    return match.group(1), match.group(2)


def scan_manifest_text(text: str) -> list[ManifestEntry]:
    return [
        ManifestEntry(*parsed)
        for line in text.splitlines()
        if (parsed := manifest_line(line)) is not None
    ]


def scan_manifest() -> list[ManifestEntry]:
    return scan_manifest_text(_read(MANIFEST))


def referenced_scripts(workflow: str) -> list[str]:
    found: list[str] = []
    for line in workflow.splitlines():
        if line.strip().startswith("#"):
            continue
        found.extend(match.group(1) for match in REFERENCE_PATTERN.finditer(line))
    return found


def missing_from_workflow(files: list[str], referenced: list[str]) -> list[str]:
    cited = set(referenced)
    return sorted(path for path in files if path not in cited)


def unknown_references(referenced: list[str], files: list[str]) -> list[str]:
    known = set(files)
    return sorted({path for path in referenced if path not in known})


def script_invocations(workflow: str) -> list[tuple[str, str]]:
    """列出 `run:` 命令实际执行的检查脚本及其所在步骤名。

    多行 `run: |` 的缩进行属于同一命令块；块内注释和块外文本只算引用，
    不算执行。步骤名在遇到下一个列表项时清空，避免裸 `- run:` 继承上一步。
    """
    found: list[tuple[str, str]] = []
    step_name = ""
    run_indent: int | None = None
    for line in workflow.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        name_match = STEP_NAME_LINE.match(line)
        if name_match:
            step_name = name_match.group(1)
            run_indent = None
            continue
        if STEP_START.match(line):
            step_name = ""
            run_indent = None
        run_match = RUN_PATTERN.match(line)
        if run_match:
            inline = run_match.group(1)
            if inline in BLOCK_SCALARS:
                run_indent = len(line) - len(line.lstrip())
            else:
                run_indent = None
                found.extend(
                    (match.group(1), step_name)
                    for match in INVOCATION_PATTERN.finditer(inline)
                )
            continue
        if run_indent is not None:
            indent = len(line) - len(line.lstrip())
            if stripped and indent <= run_indent:
                run_indent = None
            elif stripped:
                found.extend(
                    (match.group(1), step_name)
                    for match in INVOCATION_PATTERN.finditer(stripped)
                )
    return found


def unexecuted_scripts(workflow: str, files: list[str]) -> list[str]:
    invoked = {script for script, _ in script_invocations(workflow)}
    return sorted(path for path in files if path not in invoked)


def unnamed_manifest_entries(entries: list[ManifestEntry]) -> list[str]:
    return sorted(
        entry.script for entry in entries
        if not entry.step_name.startswith(STEP_NAME_PREFIX)
    )


def duplicate_manifest_entries(entries: list[ManifestEntry]) -> list[str]:
    seen: set[str] = set()
    duplicated: set[str] = set()
    for entry in entries:
        if entry.script in seen:
            duplicated.add(entry.script)
        seen.add(entry.script)
    return sorted(duplicated)


def unnamed_steps(workflow: str) -> list[str]:
    return sorted(
        {script for script, name in script_invocations(workflow)
         if not name.startswith(STEP_NAME_PREFIX)}
    )


def _check_real_workflow() -> None:
    files = scan_scripts()
    workflow = _read(WORKFLOW)
    entries = scan_manifest()
    referenced = referenced_scripts(workflow)
    if not referenced:
        raise ValueError(f"{WORKFLOW} 未找到检查脚本引用")
    cited = set(referenced) | {entry.script for entry in entries}
    missing = sorted(path for path in files if path not in cited)
    if missing:
        raise ValueError("以下检查脚本未接入 CI：" + "、".join(missing))
    unknown = unknown_references(sorted(cited), files)
    if unknown:
        raise ValueError("工作流引用了不存在的检查脚本：" + "、".join(unknown))
    unnamed = unnamed_steps(workflow)
    if unnamed:
        raise ValueError("以下 CI 步骤缺少 Verify 名称：" + "、".join(unnamed))
    unlisted = unnamed_manifest_entries(entries)
    if unlisted:
        raise ValueError("以下清单项缺少 Verify 名称：" + "、".join(unlisted))
    duplicated = duplicate_manifest_entries(entries)
    if duplicated:
        raise ValueError("以下清单项重复：" + "、".join(duplicated))
    unexecuted = sorted(
        path for path in unexecuted_scripts(workflow, files)
        if path not in {entry.script for entry in entries}
    )
    if unexecuted:
        raise ValueError("以下检查脚本没有 run 命令执行：" + "、".join(unexecuted))


def _check_behaviors() -> int:
    _check_real_workflow()

    sample = (
        "steps:\n"
        "  - name: Verify alpha\n"
        "    run: python scripts/check_alpha.py\n"
        "  - name: Verify beta\n"
        "    run: python scripts/check_beta.py\n"
    )
    if referenced_scripts(sample) != ["scripts/check_alpha.py", "scripts/check_beta.py"]:
        raise ValueError("引用解析内容或顺序不符")
    if referenced_scripts("") != []:
        raise ValueError("空工作流应无引用")
    if missing_from_workflow(
        ["scripts/check_alpha.py", "scripts/check_gamma.py"], referenced_scripts(sample)
    ) != ["scripts/check_gamma.py"]:
        raise ValueError("遗漏脚本应被列出")
    if missing_from_workflow(
        ["scripts/check_beta.py", "scripts/check_alpha.py"], referenced_scripts(sample)
    ) != []:
        raise ValueError("完整覆盖不应报遗漏")
    if unknown_references(
        referenced_scripts(sample), ["scripts/check_alpha.py", "scripts/check_beta.py"]
    ) != []:
        raise ValueError("真实引用不应报悬空")
    if unknown_references(["scripts/check_gamma.py"], ["scripts/check_alpha.py"]) != [
        "scripts/check_gamma.py"
    ]:
        raise ValueError("悬空引用应被列出")
    if unnamed_steps("      - run: python scripts/check_alpha.py\n") != [
        "scripts/check_alpha.py"
    ]:
        raise ValueError("无名步骤应被列出")
    if unnamed_steps(
        "      - name: Verify alpha\n        run: python scripts/check_alpha.py\n"
    ) != []:
        raise ValueError("命名步骤不应被列出")
    if unnamed_steps("") != []:
        raise ValueError("空工作流应无无名步骤")
    embedded = (
        "env:\n"
        '  SOURCE_VERSION="$(python scripts/check_alpha.py)"\n'
        "steps:\n"
        "  # python scripts/check_beta.py\n"
        "  - name: Verify gamma\n"
        "    run: python scripts/check_gamma.py\n"
    )
    if referenced_scripts(embedded) != ["scripts/check_alpha.py", "scripts/check_gamma.py"]:
        raise ValueError("内嵌命令应算作引用且注释行不算")
    if referenced_scripts("xscripts/check_alpha.py") != []:
        raise ValueError("前缀相近的脚本路径不应算作引用")
    if referenced_scripts("scripts/check_alpha.pyc") != []:
        raise ValueError("后缀相近的脚本路径不应算作引用")
    if missing_from_workflow(
        ["scripts/check_gamma.py", "scripts/check_beta.py", "scripts/check_alpha.py"],
        ["scripts/check_alpha.py"],
    ) != ["scripts/check_beta.py", "scripts/check_gamma.py"]:
        raise ValueError("遗漏列表应稳定排序")
    if unnamed_steps(
        "      - name: Run alpha\n        run: python scripts/check_alpha.py\n"
    ) != ["scripts/check_alpha.py"]:
        raise ValueError("非 Verify 名称应被列出")
    named_block = (
        "      - name: Verify alpha\n"
        "        run: |\n"
        "          echo start\n"
        "          python scripts/check_alpha.py\n"
    )
    if unnamed_steps(named_block) != []:
        raise ValueError("已命名多行块不应被列出")
    if script_invocations(named_block) != [("scripts/check_alpha.py", "Verify alpha")]:
        raise ValueError("多行块调用未关联到步骤名")
    if unnamed_steps(
        "      - name: Build alpha\n"
        "        run: |\n"
        "          python scripts/check_alpha.py\n"
    ) != ["scripts/check_alpha.py"]:
        raise ValueError("多行块非 Verify 名称应被列出")
    if script_invocations(
        "      - name: Verify alpha\n"
        "        run: |\n"
        "          # python scripts/check_alpha.py\n"
    ) != []:
        raise ValueError("多行块注释不应算执行")
    env_only = (
        "env:\n"
        '  SOURCE_VERSION="$(python scripts/check_alpha.py)"\n'
        "steps:\n"
        "  - name: Verify beta\n"
        "    run: python scripts/check_beta.py\n"
    )
    if unexecuted_scripts(env_only, ["scripts/check_alpha.py", "scripts/check_beta.py"]) != [
        "scripts/check_alpha.py"
    ]:
        raise ValueError("仅被 env 引用的脚本应判为未执行")
    if unexecuted_scripts(sample, ["scripts/check_alpha.py", "scripts/check_beta.py"]) != []:
        raise ValueError("已执行的脚本不应列入未执行")
    if manifest_line("") is not None:
        raise ValueError("空行应被跳过")
    if manifest_line("# Verify alpha  scripts/check_alpha.py") is not None:
        raise ValueError("注释行应被跳过")
    if manifest_line("Verify alpha  scripts/check_alpha.py") != (
        "Verify alpha", "scripts/check_alpha.py"
    ):
        raise ValueError("清单行解析内容不符")
    if manifest_line("Verify alpha  scripts/check_alpha.py|3.11+") != (
        "Verify alpha", "scripts/check_alpha.py"
    ):
        raise ValueError("版本约束后缀应被剥离")
    for bad in ("Verify alpha  scripts/check_alpha.py|3.11",
                "Verify alpha  scripts/check_alpha.py|3+",
                "Verify alpha  scripts/check_alpha.py|x+"):
        try:
            manifest_line(bad)
        except ValueError:
            continue
        raise ValueError(f"非法版本约束应报格式错误：{bad}")
    try:
        manifest_line("Verify alpha scripts/check_alpha.py")
    except ValueError:
        pass
    else:
        raise ValueError("单空格分隔应报格式错误")
    for bad in ("Run alpha  scripts/check_alpha.py",
                "verify alpha  scripts/check_alpha.py",
                "Verify alpha  scripts/check_alpha.txt"):
        try:
            manifest_line(bad)
        except ValueError:
            continue
        raise ValueError(f"不合规清单行应报格式错误：{bad}")
    manifest_entries = scan_manifest_text(
        "Verify alpha  scripts/check_alpha.py\n"
        "\n"
        "# 注释不计\n"
        "Verify beta  scripts/check_beta.py\n"
    )
    if manifest_entries != [
        ManifestEntry("Verify alpha", "scripts/check_alpha.py"),
        ManifestEntry("Verify beta", "scripts/check_beta.py"),
    ]:
        raise ValueError("清单扫描应跳过空行与注释并保持顺序")
    if unnamed_manifest_entries(manifest_entries) != []:
        raise ValueError("已命名清单项不应被列出")
    unnamed_entries = [ManifestEntry("Run alpha", "scripts/check_alpha.py")]
    if unnamed_manifest_entries(unnamed_entries) != ["scripts/check_alpha.py"]:
        raise ValueError("非 Verify 名称的清单项应被列出")
    if unnamed_manifest_entries([]) != []:
        raise ValueError("空清单应无无名条目")
    repeated = [
        ManifestEntry("Verify alpha", "scripts/check_alpha.py"),
        ManifestEntry("Verify alpha again", "scripts/check_alpha.py"),
    ]
    if duplicate_manifest_entries(repeated) != ["scripts/check_alpha.py"]:
        raise ValueError("重复清单项应被列出")
    if duplicate_manifest_entries(manifest_entries) != []:
        raise ValueError("不重复清单不应报重复")
    return 28


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_ci_script_coverage.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_ci_script_coverage.py")
    require_documented_counts(docs, DOCS, "check_ci_script_coverage.py", structure, behavior)


FRAGMENTS = (
    'WORKFLOW = ".github/workflows/build.yml"',
    'MANIFEST = "scripts/check_manifest.txt"',
    'SCRIPT_GLOB = "check_*.py"',
    "RUN_PATTERN = re.compile(",
    "REFERENCE_PATTERN = re.compile(",
    "INVOCATION_PATTERN = re.compile(",
    "MANIFEST_LINE = re.compile(",
    "def scan_scripts() -> list[str]:",
    "def manifest_line(line: str) -> tuple[str, str] | None:",
    "def scan_manifest_text(text: str) -> list[ManifestEntry]:",
    "def scan_manifest() -> list[ManifestEntry]:",
    "def referenced_scripts(workflow: str) -> list[str]:",
    "def missing_from_workflow(files: list[str], referenced: list[str]) -> list[str]:",
    "def unknown_references(referenced: list[str], files: list[str]) -> list[str]:",
    "def script_invocations(workflow: str) -> list[tuple[str, str]]:",
    "def unexecuted_scripts(workflow: str, files: list[str]) -> list[str]:",
    "def unnamed_manifest_entries(entries: list[ManifestEntry]) -> list[str]:",
    "def duplicate_manifest_entries(entries: list[ManifestEntry]) -> list[str]:",
    "def unnamed_steps(workflow: str) -> list[str]:",
)


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def check_ci_script_coverage() -> tuple[int, int]:
    structure = _expect(FRAGMENTS, Path(__file__).read_text(encoding="utf-8"), __file__)
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_ci_script_coverage()
    except (OSError, ValueError) as error:
        print(f"CI 脚本接线核对失败，{error}", file=sys.stderr)
        return 2
    print(f"CI 脚本接线一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
