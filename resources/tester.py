#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BooAdmin 资源检查 / 编译工具（tester）。

用法：
    python resources/tester.py check [--group css|js|tailwind|all]
    python resources/tester.py build [--group css|js|tailwind|all]
    python resources/tester.py all   [--group css|js|tailwind|all]   # 默认

只依赖 Python 标准库；构建时调用项目内 npm 安装的 tailwindcss / terser / clean-css（Node CLI）。
任务清单见 resources/build.json，约定见 resources/README.md。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_FILE = HERE / "build.json"
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
THEME_DEF_RE = re.compile(r"--booadmin-[a-z0-9-]+\s*:\s*(#[0-9a-fA-F]{3,8})\b", re.I)
DIRECT_COLOR_RE = re.compile(
    r"(?:^|[;{}\s])(?:color|background-color|border-color|fill|stroke)\s*:\s*(#[0-9a-fA-F]{3,8})\b",
    re.I,
)
GROUPS = ("css", "js", "tailwind")


class Report:
    def __init__(self) -> None:
        self.passed = 0
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def section(self, title: str) -> None:
        print(f"\n== {title} ==")

    def ok(self, msg: str) -> None:
        print(f"  [OK]   {msg}")
        self.passed += 1

    def warn(self, msg: str) -> None:
        print(f"  [WARN] {msg}")
        self.warnings.append(msg)

    def fail(self, msg: str) -> None:
        print(f"  [FAIL] {msg}")
        self.errors.append(msg)

    def summary(self) -> int:
        print(f"\n结果：{self.passed} 项通过，{len(self.warnings)} 条提醒，{len(self.errors)} 个错误")
        if self.errors:
            print("失败项：")
            for error in self.errors:
                print(f"  - {error}")
            return 1
        print("PASS")
        return 0


def resolve(relative: str) -> Path:
    return (HERE / relative).resolve()


def source_of(task: dict) -> Path:
    return resolve(task.get("src") or task.get("input"))


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def npm_bin(root: Path, name: str) -> str | None:
    """项目内 node_modules/.bin 的 CLI 路径（Windows 优先 .cmd）。"""
    bin_dir = root / "node_modules" / ".bin"
    for candidate in (bin_dir / (name + ".cmd"), bin_dir / name):
        if candidate.is_file():
            return str(candidate)
    return None


def strip_css_comments(text: str) -> str:
    """移除 CSS 注释（含 /*! */），字符串内的内容保持不变。"""
    out: list[str] = []
    i = 0
    in_comment = False
    quote = ""
    while i < len(text):
        ch = text[i]
        if in_comment:
            if ch == "*" and i + 1 < len(text) and text[i + 1] == "/":
                in_comment = False
                i += 2
            else:
                i += 1
            continue
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "/" and i + 1 < len(text) and text[i + 1] == "*":
            in_comment = True
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
        out.append(ch)
        i += 1
    return "".join(out)


def load_config() -> dict:
    if not CONFIG_FILE.is_file():
        raise SystemExit(f"缺少构建清单：{CONFIG_FILE}")
    try:
        config = json.loads(read_text(CONFIG_FILE))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"build.json 不是合法 JSON：{exc}") from exc
    if config.get("version") != 1 or not isinstance(config.get("tasks"), list):
        raise SystemExit("build.json 格式错误：需要 version=1 与 tasks 数组")
    return config


def validate_config(config: dict, report: Report, root: Path, selected: set[str]) -> list[dict]:
    """校验清单结构、路径边界，并检查是否有未登记的源文件。"""
    tasks: list[dict] = []
    seen_dest: dict[Path, str] = {}
    seen_src: set[Path] = set()
    admin_root = (root / "admin").resolve()

    for index, task in enumerate(config["tasks"], 1):
        label = f"task#{index} {task.get('src') or task.get('input')}"
        if task.get("group") not in GROUPS or task.get("kind") not in ("copy", "minify-js", "minify-css", "tailwind"):
            report.fail(f"{label}: 未知 group/kind")
            continue
        if task["group"] not in selected:
            continue
        tasks.append(task)

        src = source_of(task)
        dest = resolve(task["dest"])
        if not src.is_file():
            report.fail(f"{label}: 源文件不存在 {src}")
        if src in seen_src:
            report.fail(f"{label}: 源文件被多个任务使用 {src}")
        seen_src.add(src)
        if src == dest:
            report.fail(f"{label}: 源与产物路径相同")
        try:
            dest.relative_to(admin_root)
        except ValueError:
            report.fail(f"{label}: 产物必须写入 admin/，当前为 {dest}")
        if dest in seen_dest:
            report.fail(f"{label}: 产物路径与 {seen_dest[dest]} 冲突")
        seen_dest[dest] = label
        if task["kind"] == "tailwind" and not resolve(task["config"]).is_file():
            report.fail(f"{label}: Tailwind 配置不存在 {task['config']}")
        if task["kind"] == "minify-js" and src.suffix != ".js":
            report.fail(f"{label}: minify-js 仅接受 .js 源文件")
        if task["kind"] == "minify-css" and src.suffix != ".css":
            report.fail(f"{label}: minify-css 仅接受 .css 源文件")

    # 源目录下新增文件必须登记（按完整清单判断，--group 只缩小执行范围）。
    registered = {source_of(t).resolve() for t in config["tasks"]}
    for sub, suffix in (("css", ".css"), ("js", ".js")):
        folder = HERE / sub
        if not folder.is_dir():
            report.fail(f"缺少源目录 {folder}")
            continue
        for path in sorted(folder.glob("*" + suffix)):
            if path.resolve() not in registered:
                report.fail(f"{rel(path, root)} 未登记到 build.json（请补充任务后重跑）")

    tools = config["tools"]
    if not shutil.which(tools["node"]):
        report.fail(f"未找到 Node.js：{tools['node']}（node --check 需要）")
    if not shutil.which(tools["npm"]):
        report.fail(f"未找到 npm：{tools['npm']}（请先安装 Node.js/npm）")
    if any(t["kind"] == "minify-js" for t in tasks) and not npm_bin(root, tools["terser"]):
        report.fail(f"缺少本地 terser：node_modules/.bin/{tools['terser']}（请在项目根目录运行 npm install）")
    if any(t["kind"] == "minify-css" for t in tasks) and not npm_bin(root, tools["cssmin"]):
        report.fail(f"缺少本地 clean-css：node_modules/.bin/{tools['cssmin']}（请在项目根目录运行 npm install）")
    if any(t["kind"] == "tailwind" for t in tasks) and not npm_bin(root, tools["tailwind"]):
        report.fail(f"缺少本地 Tailwind CLI：node_modules/.bin/{tools['tailwind']}（请在项目根目录运行 npm install）")
    return tasks


def run(command: list[str], cwd: Path, report: Report, label: str) -> bool:
    try:
        proc = subprocess.run(command, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except OSError as exc:
        report.fail(f"{label}: 无法执行 {command[0]}（{exc}）")
        return False
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        report.fail(f"{label}: 命令失败（{proc.returncode}）{detail[-1] if detail else ''}")
        return False
    return True


def check_js(path: Path, report: Report, root: Path, node: str) -> None:
    if not path.is_file():
        report.fail(f"缺少 JS 文件 {rel(path, root)}")
        return
    if run([node, "--check", str(path)], root, report, f"JS 语法 {rel(path, root)}"):
        report.ok(f"JS 语法 {rel(path, root)}")


def check_css(path: Path, report: Report, root: Path) -> None:
    if not path.is_file():
        report.fail(f"缺少 CSS 文件 {rel(path, root)}")
        return
    text = read_text(path)
    depth = 0
    line = 1
    i = 0
    in_comment = False
    quote = ""
    while i < len(text):
        ch = text[i]
        if ch == "\n":
            line += 1
        if in_comment:
            if ch == "*" and i + 1 < len(text) and text[i + 1] == "/":
                in_comment = False
                i += 2
                continue
            i += 1
            continue
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "/" and i + 1 < len(text) and text[i + 1] == "*":
            in_comment = True
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                report.fail(f"{rel(path, root)}:{line} 出现多余的 }}")
                return
        i += 1
    if in_comment:
        report.fail(f"{rel(path, root)}: 注释未闭合")
    elif depth:
        report.fail(f"{rel(path, root)}: 花括号未闭合（depth={depth}）")
    else:
        report.ok(f"CSS 括号 {rel(path, root)}")


def check_tailwind_input(task: dict, report: Report, root: Path) -> None:
    src = source_of(task)
    # 注释里会写「不包含 @tailwind base」，必须先去掉注释再判断指令。
    text = re.sub(r"/\*.*?\*/", "", read_text(src), flags=re.S)
    has_base = "@tailwind base" in text
    has_utilities = "@tailwind utilities" in text
    expect = task.get("expect")
    if expect == "base" and not (has_base and not has_utilities):
        report.fail(f"{rel(src, root)}: base 入口只能含 @tailwind base")
    elif expect == "utilities" and not (has_utilities and not has_base):
        report.fail(f"{rel(src, root)}: utilities 入口不能含 @tailwind base")
    else:
        report.ok(f"Tailwind 入口 {rel(src, root)}")


def check_generated_css(path: Path, report: Report, root: Path,
                        allow_preflight_defaults: bool = False) -> None:
    if not path.is_file():
        report.fail(f"缺少产物 {rel(path, root)}")
        return
    text = read_text(path)
    name = rel(path, root)
    if len(text) < 500:
        report.fail(f"{name}: 产物内容过少（{len(text)} 字符）")
        return
    if ":root" in text:
        report.fail(f"{name}: 产物不应定义 :root，颜色变量只在 light.css / dark.css 中维护")
    bad_colors: list[str] = []
    for match in HEX_RE.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        line_text = text[line_start:] if line_end < 0 else text[line_start:line_end]
        # Tailwind 内部变量与 var(--booadmin-*, 回退值) 是允许的；
        # preflight 还自带 placeholder 默认灰色，仅在 base 产物中放行。
        if "--tw-" in line_text or "var(--booadmin-" in line_text:
            continue
        hit = THEME_DEF_RE.search(line_text)
        if not hit and not allow_preflight_defaults:
            hit = DIRECT_COLOR_RE.search(line_text)
        if hit:
            bad_colors.append(hit.group(1))
            if len(bad_colors) >= 3:
                break
    if bad_colors:
        report.fail(f"{name}: 出现硬编码主题色 {', '.join(bad_colors)}（应走 --booadmin-* 变量）")
    else:
        report.ok(f"产物色值 {name}")


def check_sources(tasks: list[dict], report: Report, root: Path, node: str) -> None:
    for task in tasks:
        src = source_of(task)
        if task["kind"] == "minify-js":
            check_js(src, report, root, node)
        elif task["kind"] in ("copy", "minify-css"):
            check_css(src, report, root) if src.suffix == ".css" else check_js(src, report, root, node)
        elif task["kind"] == "tailwind":
            check_tailwind_input(task, report, root)


def check_outputs(tasks: list[dict], report: Report, root: Path, node: str) -> None:
    for task in tasks:
        dest = resolve(task["dest"])
        if not dest.is_file():
            report.fail(f"缺少产物 {rel(dest, root)}（运行 build）")
            continue
        if dest.stat().st_size == 0:
            report.fail(f"产物为空 {rel(dest, root)}")
            continue
        if task["kind"] in ("copy", "minify-css"):
            check_css(dest, report, root) if dest.suffix == ".css" else check_js(dest, report, root, node)
        elif task["kind"] == "minify-js":
            check_js(dest, report, root, node)
        elif task["kind"] == "tailwind":
            check_generated_css(dest, report, root, task.get("expect") == "base")
        if task["kind"] in ("minify-css", "minify-js", "tailwind"):
            if "/*" in read_text(dest):
                report.fail(f"{rel(dest, root)}: 产物含注释（注释只保留在 resources/ 源文件中）")


def check_freshness(tasks: list[dict], report: Report, root: Path) -> None:
    for task in tasks:
        src = source_of(task)
        dest = resolve(task["dest"])
        if src.is_file() and dest.is_file() and src.stat().st_mtime > dest.stat().st_mtime + 1:
            report.warn(f"{rel(dest, root)} 比源文件旧，建议运行 build")


def build(tasks: list[dict], config: dict, report: Report, root: Path) -> None:
    terser = npm_bin(root, config["tools"]["terser"])
    cssmin = npm_bin(root, config["tools"]["cssmin"])
    tailwind = npm_bin(root, config["tools"]["tailwind"])
    for task in tasks:
        src = source_of(task)
        dest = resolve(task["dest"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        if task["kind"] == "copy":
            shutil.copyfile(src, dest)
            os.utime(dest, None)
            report.ok(f"复制 {rel(src, root)} -> {rel(dest, root)}")
        elif task["kind"] == "minify-css":
            command = [cssmin, "-O1", "specialComments:0", "-o", str(dest), str(src)]
            if run(command, root, report, f"压缩 {rel(dest, root)}"):
                report.ok(f"压缩 {rel(src, root)} -> {rel(dest, root)} ({dest.stat().st_size} B)")
        elif task["kind"] == "minify-js":
            command = [terser, str(src), "-c", "-m",
                       "--comments", "false", "-o", str(dest)]
            if run(command, root, report, f"压缩 {rel(dest, root)}"):
                report.ok(f"压缩 {rel(src, root)} -> {rel(dest, root)} ({dest.stat().st_size} B)")
        elif task["kind"] == "tailwind":
            command = [tailwind, "-i", str(src), "-o", str(dest),
                       "--config", str(resolve(task["config"])), "--minify"]
            if run(command, root, report, f"编译 {rel(dest, root)}"):
                dest.write_text(strip_css_comments(read_text(dest)), encoding="utf-8")
                report.ok(f"编译 {rel(src, root)} -> {rel(dest, root)} ({dest.stat().st_size} B)")


def main() -> int:
    parser = argparse.ArgumentParser(description="BooAdmin 资源检查 / 编译工具")
    parser.add_argument("command", nargs="?", choices=("check", "build", "all"), default="all")
    parser.add_argument("--group", choices=("all",) + GROUPS, default="all")
    args = parser.parse_args()

    config = load_config()
    root = resolve(config["root"])
    selected = set(GROUPS) if args.group == "all" else {args.group}
    report = Report()

    report.section(f"清单校验（{args.group}）")
    tasks = validate_config(config, report, root, selected)
    node = shutil.which(config["tools"]["node"]) or config["tools"]["node"]

    if args.command in ("check", "all"):
        report.section("源文件检查")
        check_sources(tasks, report, root, node)
        report.section("产物检查（构建前）")
        check_outputs(tasks, report, root, node)
        check_freshness(tasks, report, root)

    if args.command in ("build", "all"):
        report.section("编译 / 复制")
        build(tasks, config, report, root)
        report.section("产物检查（构建后）")
        check_outputs(tasks, report, root, node)

    return report.summary()


if __name__ == "__main__":
    sys.exit(main())
