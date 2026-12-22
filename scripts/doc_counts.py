#!/usr/bin/env python3
"""共享的文档计数自洽断言。

检查脚本的小节在 `docs/TECHNICAL_REFERENCE.md` 里写明「共 N 项结构、M 项行为」。
如果脚本把 N/M 写成字面量再断言文档，这份字面量就与脚本实算的 structure/behavior
脱钩：增删一项结构或行为后，文档可以停在旧值而 CI 仍然全绿。这个辅助用脚本实算值
生成期望文案，并在脚本自己的 Markdown 小节内核对，计数一变而文档未同步时立即失败。

供检查复用，不是独立检查脚本：只读本地 Markdown，不联网、不启动浏览器、不读取
凭据，由 `check_offline_checks.py` 一并纳入离线边界扫描。
"""

from __future__ import annotations

SECTION_SEPARATOR = "\n### "


def count_summary(structure: int, behavior: int) -> str:
    """返回文档统一使用的计数文案。"""
    return f"共 {structure} 项结构、{behavior} 项行为"


def section(docs: str, script: str, docs_path: str) -> str:
    """截取 `### `script`` 小节正文，避免匹配到其它脚本的相同计数。"""
    heading = f"### `{script}`"
    start = docs.find(heading)
    if start < 0:
        raise ValueError(f"{docs_path} 缺少 {script} 小节")
    body = docs[start + len(heading):]
    end = body.find(SECTION_SEPARATOR)
    if end >= 0:
        body = body[:end]
    return body


def require_documented_counts(
    docs: str,
    docs_path: str,
    script: str,
    structure: int,
    behavior: int,
) -> None:
    """断言文档小节写出了脚本实算的计数；文档与实算不一致时抛 ValueError。"""
    expected = count_summary(structure, behavior)
    if expected not in section(docs, script, docs_path):
        raise ValueError(
            f"{docs_path} 的 {script} 小节需说明检查 {structure} 项结构、{behavior} 项行为"
        )
