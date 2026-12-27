# -*- coding: utf-8 -*-
"""韭菜指数报告渲染：Jinja2 模板 → HTML；Chrome headless → PNG 长图；中文字数统计。"""
from __future__ import annotations

import html as html_lib
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from jinja2 import Environment, FileSystemLoader
from PIL import Image

log = logging.getLogger("valuationos.leek")

RES_DIR = Path(__file__).resolve().parents[3] / "resources" / "leek"
CHROME_DEFAULT = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
BG = (247, 244, 236)


def _find_chrome() -> str:
    """Chrome 路径：CHROME_EXE > 机器级安装 > 当前用户安装。"""
    candidates = [
        os.environ.get("CHROME_EXE"),
        CHROME_DEFAULT,
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"),
        str(Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe"),
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return os.environ.get("CHROME_EXE") or CHROME_DEFAULT

_env = Environment(
    loader=FileSystemLoader(str(RES_DIR)),
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
)


def render_html(report: dict) -> str:
    """head_prefix（样式头，含 {{日期}}/{{标题短语}} 占位符）+ Jinja2 正文。"""
    head = (RES_DIR / "head_prefix.html").read_text(encoding="utf-8")
    title_phrase = html_lib.escape(str(report.get("title_phrase", "韭菜指数")))
    head = head.replace("{{日期}}", str(report.get("date_dot", ""))).replace("{{标题短语}}", title_phrase)
    body = _env.get_template("leek_report.html.j2").render(r=report)
    return head + body


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def count_cjk(html_text: str) -> int:
    """剔除 style/script/注释/标签后的可见中文字符数（与 Legacy _字数.txt 口径一致）。"""
    text = re.sub(r"<style.*?</style>", "", html_text, flags=re.S)
    text = re.sub(r"<script.*?</script>", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_lib.unescape(text)
    return len(_CJK_RE.findall(text))


def render_png(
    html_path: Path,
    png_path: Path,
    *,
    width: int = 1200,
    height: int = 17000,
    scale: float = 1.5,
) -> tuple[int, int]:
    """Chrome headless 截长图 + PIL 自动裁底（复用 legacy render.py 口径）。"""
    chrome = _find_chrome()
    if not Path(chrome).exists():
        raise RuntimeError(f"未找到 Chrome：{chrome}（可用环境变量 CHROME_EXE 指定）")

    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        cmd = [
            chrome,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--hide-scrollbars",
            f"--force-device-scale-factor={scale}",
            f"--window-size={width},{height}",
            f"--screenshot={Path(tmp).as_posix()}",
            html_path.as_uri(),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180)
        im = Image.open(tmp).convert("RGB")
        arr = np.array(im)
        mask = np.any(np.abs(arr.astype(int) - np.array(BG)) > 3, axis=2)
        rows = np.where(mask.any(axis=1))[0]
        bottom = min(im.height, int(rows.max()) + 25) if rows.size else im.height
        out = im.crop((0, 0, im.width, bottom))
        out.save(png_path, optimize=True)
        return out.width, bottom
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def render_report(report: dict, out_dir: Path) -> dict:
    """渲染整套产物：{date_cn}-全天-韭菜指数.html / -长图.png / _字数.txt。

    PNG 失败非致命：HTML 已写盘时保留报告，返回 png=None + png_error，
    由 pipeline 记录 summary/meta 并继续归档/落库，不得因 Chrome 失败丢报告。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{report['date_cn']}-全天-韭菜指数"

    html_path = out_dir / f"{stem}.html"
    html_text = render_html(report)
    html_path.write_text(html_text, encoding="utf-8")

    cn = count_cjk(html_text)
    (out_dir / "_字数.txt").write_text(f"可见中文字符：{cn}\n预算：4500\n", encoding="utf-8")

    png_path = out_dir / f"{stem}-长图.png"
    png_size = None
    png_error = None
    try:
        w, h = render_png(html_path, png_path)
        png_size = [w, h]
    except Exception as exc:  # Chrome 缺失/超时/截图失败：保留 HTML，标记 partial
        png_error = f"{type(exc).__name__}: {exc}"
        log.warning("PNG 渲染失败（非致命，HTML 已保留）：%s", png_error)
        try:
            if png_path.exists():
                png_path.unlink()
        except OSError:
            pass

    return {
        "html": str(html_path),
        "png": str(png_path) if png_error is None else None,
        "png_size": png_size,
        "png_error": png_error,
        "cjk": cn,
    }
