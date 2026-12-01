#!/usr/bin/env python3
"""核对 README 界面预览截图。

README 的「界面预览」用仓库内截图展示桌面布局。截图必须来自浏览器预览的
示例数据、保持固定宽度并控制体积；引用缺失、外链图片、alt 为空或文件被
替换都会让首页失真。`check_readme_stability.py` 约束版本类文案，这里只
核对截图引用与文件本身，不执行图片渲染。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
README = "README.md"
DOCS = "docs/TECHNICAL_REFERENCE.md"
HEADING = "## 界面预览"
EXPECTED_WIDTH = 1440
MAX_BYTES = 300 * 1024
SCREENSHOTS = (
    ("docs/images/home.png", "首页：从招聘任务模板开始"),
    ("docs/images/recents.png", "最近聊天：从上次停下的地方继续"),
    ("docs/images/session-approval.png", "会话中的敏感操作审批与文件变更摘要"),
    ("docs/images/skills.png", "技能与工具：工作区技能与招聘任务模板"),
)
README_FRAGMENTS = (
    HEADING,
    "截图来自浏览器预览模式，使用仓库内置示例数据",
    "不含真实候选人、招聘记录、凭据或本机路径。",
)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    start = text.find(heading)
    if start < 0:
        raise ValueError(f"缺少 {heading} 小节")
    end = text.find("\n## ", start + len(heading))
    return text[start:end if end >= 0 else len(text)]


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != PNG_SIGNATURE or data[12:16] != b"IHDR":
        raise ValueError(f"{path.relative_to(ROOT)} 不是有效的 PNG")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def check_readme_screenshots() -> int:
    readme = _read(README)
    section = _section(readme, HEADING)
    missing = [fragment for fragment in README_FRAGMENTS if fragment not in section]
    if missing:
        raise ValueError(f"{README} 的界面预览小节缺少：" + "、".join(missing))
    checked = len(README_FRAGMENTS)

    images = re.findall(r'<img\s+src="(docs/images/[^"]+)"\s+alt="([^"]+)"', section)
    if len(images) != len(SCREENSHOTS):
        raise ValueError(f"{README} 的界面预览必须恰有 {len(SCREENSHOTS)} 张仓库内截图，实际 {len(images)}")
    if [item[0] for item in images] != [item[0] for item in SCREENSHOTS]:
        raise ValueError(f"{README} 的界面预览截图顺序或路径与约定不一致")
    for (relative, alt), (_, expected_alt) in zip(images, SCREENSHOTS):
        if alt != expected_alt:
            raise ValueError(f"{relative} 的 alt 文案必须为「{expected_alt}」")
    checked += len(images)
    # 截图必须留在仓库内：外链图片离线不可见，也不受体积与内容核对。
    if 'src="http' in section:
        raise ValueError(f"{README} 的界面预览不得引用外链图片")
    checked += 1

    for relative, _ in SCREENSHOTS:
        path = ROOT / relative
        if not path.is_file():
            raise ValueError(f"缺少截图文件 {relative}")
        width, height = _png_size(path)
        if width != EXPECTED_WIDTH or height <= 0:
            raise ValueError(f"{relative} 的宽度必须为 {EXPECTED_WIDTH} 且高度为正，实际 {width}x{height}")
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise ValueError(f"{relative} 体积 {size} 字节超过上限 {MAX_BYTES}")
        checked += 3
    return checked


def _check_documentation() -> None:
    document = _read(DOCS)
    if "`check_readme_screenshots.py`" not in document:
        raise ValueError(f"{DOCS} 缺少 check_readme_screenshots.py")
    if "(#check_readme_screenshotspy)" not in document:
        raise ValueError(f"{DOCS} 索引缺少 check_readme_screenshots.py 链接")
    section = _section(document, "### `check_readme_screenshots.py`")
    for fragment in ("四张", "1440", "300 KiB", "示例数据"):
        if fragment not in section:
            raise ValueError(f"{DOCS} 的截图小节缺少：{fragment}")


def main() -> int:
    try:
        checked = check_readme_screenshots()
        _check_documentation()
    except (OSError, ValueError) as error:
        print(f"界面截图核对失败，{error}", file=sys.stderr)
        return 2
    print(f"界面截图一致：{checked} 项引用、尺寸与体积校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
