#!/usr/bin/env python3
"""离线验证 wheel 与 sdist 分发包：每包全新 venv、独立状态目录与干净 HOME。

供 `.github/workflows/build.yml` 的 `Verify distributions install and start`
步骤与本地发布验收复用。流程：

1. 按 `requirements-release.txt` 固定闭包（另含 sdist PEP 517 构建后端的
   传递依赖，如 `tomlkit`）在临时 wheelhouse 中下载与当前平台 / Python
   版本匹配的 wheel；这是唯一联网步骤，ABI wheel（`jiter`、`pydantic-core`）
   在运行机上现取，保证与验证 venv 的标签匹配。
2. 对 `dist/python` 下每个 wheel 与 sdist：新建独立 venv，
   以 `pip install` 的 `--no-index` 与 `--find-links` 选项离线安装；sdist 经
   `PIP_NO_INDEX` / `PIP_FIND_LINKS` 让 PEP 517 构建子进程同样离线。
3. `pip check` 核对依赖闭包，核对包版本与 `--version` 报告。
4. `env -i` 等价环境运行 `boss-harness --check --provider none --format json`：
   每包独立状态目录、空 HOME、无凭据环境变量、代理指向不可达端口，
   断言 `ok=true`。
5. 在同一隔离环境中导入真实 SDK 与本地 provider 模块并核对符号：
   `importlib.import_module` 加载 `anthropic` / `openai` 与本地 provider
   模块；不实例化客户端、不联网、不读取真实凭据。
6. 无论成败都在 finally 中清理整个工作目录，并在结束后确认无残留。

失败信息区分 wheelhouse 下载 / 离线安装 / pip check / 版本不符 / 状态检查 /
SDK 导入各阶段。发布授权与产物内容不受本脚本影响。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = "dist/python"
LOCKFILE = "requirements-release.txt"

# sdist 安装时 PEP 517 构建后端的传递依赖，wheelhouse 必须包含；
# hatchling 缺失或 tomlkit 未固定时隔离构建子进程会失败。
# 前七项由 requirements-release.txt 固定；`editables` 是 hatchling 的
# 可选传递依赖，不在锁定闭包内，按 wheelhouse 缺口补齐。
BUILD_BACKEND_PACKAGES = (
    "hatchling",
    "tomlkit",
    "packaging",
    "pathspec",
    "pluggy",
    "trove-classifiers",
)
BUILD_BACKEND_EXTRAS = ("editables",)

SDK_SYMBOLS = (
    ("anthropic", "Anthropic"),
    ("anthropic", "AsyncAnthropic"),
    ("openai", "OpenAI"),
    ("openai", "AsyncOpenAI"),
    ("boss_harness.models", "build_provider"),
    ("boss_harness.models", "resolve_config"),
    ("boss_harness.models", "ModelConfig"),
    ("boss_harness.models", "DEFAULT_MODEL"),
    ("boss_harness.models", "Provider"),
)

PROVIDER_MODULES = (
    "boss_harness.models.anthropic_provider",
    "boss_harness.models.openai_responses",
)

IMPORT_SNIPPET = (
    "import importlib\n"
    f"module_names = {tuple(sorted({name for name, _ in SDK_SYMBOLS} | set(PROVIDER_MODULES)))!r}\n"
    "modules = {name: importlib.import_module(name) for name in module_names}\n"
    f"for module_name, symbol in {SDK_SYMBOLS!r}:\n"
    "    if not hasattr(modules[module_name], symbol):\n"
    "        raise SystemExit(f'missing symbol: ' + module_name + '.' + symbol)\n"
    "anthropic = modules['anthropic']\n"
    "openai = modules['openai']\n"
    f"if modules[{PROVIDER_MODULES[0]!r}].anthropic is not anthropic:\n"
    "    raise SystemExit('anthropic_provider does not bind the installed anthropic SDK')\n"
    f"if modules[{PROVIDER_MODULES[1]!r}].openai is not openai:\n"
    "    raise SystemExit('openai_responses does not bind the installed openai SDK')\n"
    "print('imports ok')\n"
)

CHECK_SNIPPET = (
    "import json\n"
    "import subprocess\n"
    "import sys\n"
    "command = [\n"
    "    sys.executable, '-m', 'boss_harness',\n"
    "    '--check', '--provider', 'none', '--format', 'json',\n"
    "    '--state-dir', sys.argv[1],\n"
    "]\n"
    "completed = subprocess.run(command, capture_output=True, text=True, timeout=300)\n"
    "if completed.returncode != 0:\n"
    "    raise SystemExit('boss-harness --check exited ' + str(completed.returncode))\n"
    "payload = json.loads(completed.stdout)\n"
    "if payload.get('ok') is not True:\n"
    "    raise SystemExit('boss-harness --check did not report ok=true')\n"
    "print('check ok')\n"
)


class VerificationError(RuntimeError):
    """验证失败，消息已按阶段归类，可直接报告。"""


def parse_lockfile(path: Path) -> list[str]:
    """读取锁定闭包的 `名称==版本` 行；未固定行直接拒绝。"""
    requirements: list[str] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "==" not in line:
            raise VerificationError(f"{path}:{number} 不是名称==版本 的固定行：{line}")
        requirements.append(line)
    if not requirements:
        raise VerificationError(f"{path} 没有固定依赖")
    return requirements


def lockfile_requirements(
        requirements: list[str], required: tuple[str, ...],
        optional: tuple[str, ...] = ()) -> list[str]:
    """按（大小写、连字符不敏感的）包名从锁定闭包挑出固定行。

    `required` 缺失即失败；`optional`（如 hatchling 的可选传递依赖
    `editables`）允许不在锁定闭包内，由 wheelhouse 缺口补齐。
    """
    wanted = {name.lower().replace("-", "_") for name in required + optional}
    matched = [line for line in requirements
               if line.split("==", 1)[0].lower().replace("-", "_") in wanted]
    found = {line.split("==", 1)[0].lower().replace("-", "_") for line in matched}
    missing = sorted({name.lower().replace("-", "_") for name in required} - found)
    if missing:
        raise VerificationError("锁定闭包缺少构建后端依赖：" + "、".join(missing))
    return matched


def wheelhouse_gaps(wheelhouse: Path, requirements: list[str]) -> list[str]:
    """锁定闭包中 wheelhouse 尚未覆盖的项，用于补齐下载。"""
    covered = {
        path.name.split("-")[0].lower().replace("-", "_")
        for path in wheelhouse.glob("*.whl")
    }
    return [line for line in requirements
            if line.split("==", 1)[0].lower().replace("-", "_") not in covered]


def discover_artifacts(dist_dir: Path) -> list[Path]:
    """收集 wheel 与 sdist；两类必须各至少一个。"""
    wheels = sorted(path for path in dist_dir.glob("*.whl") if path.is_file())
    sdists = sorted(path for path in dist_dir.glob("*.tar.gz")
                    if path.is_file() and tarfile.is_tarfile(path))
    if not wheels or not sdists:
        raise VerificationError(
            f"{dist_dir} 必须同时包含 wheel 与 sdist："
            f"wheel {len(wheels)} 个、sdist {len(sdists)} 个")
    return wheels + sdists


def _run(argv: list[str], *, env: dict[str, str] | None = None,
         label: str) -> str:
    try:
        completed = subprocess.run(
            argv, env=env, capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        raise VerificationError(f"{label} 超时") from None
    except OSError as error:
        raise VerificationError(f"{label} 无法执行：{error}") from None
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[-2000:]
        raise VerificationError(
            f"{label} 失败（退出码 {completed.returncode}）：{detail}")
    return completed.stdout


def build_wheelhouse(work: Path, lockfile: Path,
                     backend_pinfile: Path) -> Path:
    """唯一联网步骤：先取锁定闭包，再按 wheelhouse 缺口补齐构建后端传递依赖。"""
    wheelhouse = work / "wheelhouse"
    wheelhouse.mkdir()
    _run(
        [sys.executable, "-m", "pip", "download", "--dest", str(wheelhouse),
         "--requirement", str(lockfile)],
        label="wheelhouse 下载")
    if not sorted(wheelhouse.glob("*.whl")):
        raise VerificationError("wheelhouse 下载后没有任何 wheel")
    requirements = parse_lockfile(lockfile) + parse_lockfile(backend_pinfile)
    gaps = wheelhouse_gaps(wheelhouse, requirements)
    if gaps:
        gapfile = work / "backend-gaps.txt"
        gapfile.write_text("\n".join(gaps) + "\n", encoding="utf-8")
        _run(
            [sys.executable, "-m", "pip", "download", "--dest", str(wheelhouse),
             "--requirement", str(gapfile)],
            label="wheelhouse 补齐构建后端")
    return wheelhouse


def isolated_env(venv_bin: Path, base: Path) -> dict[str, str]:
    """env -i 等价环境：只注入必要变量，HOME 为空目录，代理黑洞阻断外连。"""
    home = base / "home"
    home.mkdir(exist_ok=True)
    blackhole = "http://127.0.0.1:9"
    return {
        "PATH": f"{venv_bin}:/usr/bin:/bin",
        "HOME": str(home),
        "TMPDIR": str(base),
        "HTTP_PROXY": blackhole,
        "HTTPS_PROXY": blackhole,
        "http_proxy": blackhole,
        "https_proxy": blackhole,
    }


def offline_install_env(wheelhouse: Path, dist_dir: Path) -> dict[str, str]:
    """安装环境：PIP_NO_INDEX / PIP_FIND_LINKS 让 PEP 517 子进程同样离线。"""
    env = dict(os.environ)
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
                "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        env.pop(key, None)
    env.update({
        "PIP_NO_INDEX": "1",
        "PIP_NO_CACHE_DIR": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_FIND_LINKS": f"{wheelhouse}{os.pathsep}{dist_dir}",
    })
    return env


def verify_artifact(artifact: Path, version: str, wheelhouse: Path,
                    dist_dir: Path, work: Path) -> Path:
    """在每包独立的全新 venv 与状态目录中完成离线验证，返回状态目录路径。"""
    name = "".join(
        character if character.isalnum() else "-" for character in artifact.name
    ).strip("-")
    base = work / name
    base.mkdir()
    venv_path = base / "venv"
    venv.EnvBuilder(with_pip=True).create(venv_path)
    venv_bin = venv_path / "bin"
    if not (venv_bin / "python").exists():
        venv_bin = venv_path / "Scripts"
    python = venv_bin / "python"
    offline_flags = ("--no-index", "--find-links")
    _run(
        [str(python), "-m", "pip", "install", "--quiet",
         *offline_flags, str(wheelhouse), str(artifact)],
        env=offline_install_env(wheelhouse, dist_dir),
        label=f"{artifact.name} 离线安装")
    _run([str(python), "-m", "pip", "check"], label=f"{artifact.name} pip check")
    installed = _run(
        [str(python), "-c",
         "from importlib.metadata import version; print(version('boss-harness'))"],
        env=isolated_env(venv_bin, base),
        label=f"{artifact.name} 版本读取").strip()
    if installed != version:
        raise VerificationError(
            f"{artifact.name} 安装版本 {installed} 与预期 {version} 不符")
    reported = _run(
        [str(venv_bin / "boss-harness"), "--version"],
        env=isolated_env(venv_bin, base),
        label=f"{artifact.name} --version").strip()
    if reported != f"boss-harness {version}":
        raise VerificationError(f"{artifact.name} 报告版本 {reported!r} 与预期不符")
    state_dir = base / "state"
    state_dir.mkdir()
    runner = base / "run_check.py"
    runner.write_text(CHECK_SNIPPET, encoding="utf-8")
    _run([str(python), str(runner), str(state_dir)],
         env=isolated_env(venv_bin, base),
         label=f"{artifact.name} 状态检查")
    imports = base / "run_imports.py"
    imports.write_text(IMPORT_SNIPPET, encoding="utf-8")
    _run([str(python), str(imports)],
         env=isolated_env(venv_bin, base),
         label=f"{artifact.name} SDK 导入")
    return state_dir


def verify(dist_dir: Path, version: str, lockfile: Path,
           workdir: Path | None) -> None:
    if not version:
        raise VerificationError("缺少 --version")
    if not dist_dir.is_dir():
        raise VerificationError(f"分发包目录不存在：{dist_dir}")
    artifacts = discover_artifacts(dist_dir)
    parent = Path(workdir) if workdir else Path(tempfile.gettempdir())
    work = Path(tempfile.mkdtemp(prefix="boss-harness-verify-", dir=parent))
    states: list[Path] = []
    try:
        requirements = parse_lockfile(lockfile)
        backend = lockfile_requirements(
            requirements, BUILD_BACKEND_PACKAGES, BUILD_BACKEND_EXTRAS)
        pinfile = work / "backend-pinfile.txt"
        pinfile.write_text("\n".join(backend) + "\n", encoding="utf-8")
        wheelhouse = build_wheelhouse(work, lockfile, pinfile)
        for artifact in artifacts:
            states.append(
                verify_artifact(artifact, version, wheelhouse, dist_dir, work))
        if len(set(states)) != len(artifacts):
            raise VerificationError("每个分发包必须获得互不复用的独立状态目录")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    residue = [str(path.parent.parent) for path in states if path.parent.parent.exists()]
    if residue:
        raise VerificationError("验证结束后工作目录必须完全清理：" + "、".join(residue))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="分发包离线安装验证")
    parser.add_argument("--dist-dir", default=DIST_DIR)
    parser.add_argument("--version", required=True)
    parser.add_argument("--lockfile", default=str(ROOT / LOCKFILE))
    parser.add_argument("--workdir", default=None)
    args = parser.parse_args(argv)
    try:
        verify(Path(args.dist_dir), args.version, Path(args.lockfile),
               Path(args.workdir) if args.workdir else None)
    except (VerificationError, OSError, ValueError) as error:
        print(f"分发包离线验证失败：{error}", file=sys.stderr)
        return 1
    print(f"分发包离线验证通过：{args.dist_dir}（wheel 与 sdist，版本 {args.version}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
