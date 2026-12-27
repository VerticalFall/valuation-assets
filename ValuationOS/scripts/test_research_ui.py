"""用本机已有研报作为输入，在临时 SQLite 中执行 UI 回归。需要 Playwright 和 Edge。"""
from __future__ import annotations

import gc
import shutil
import socket
import sys
import tempfile
import threading
from pathlib import Path
from time import sleep

import uvicorn
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "backend"))


def verify(root: Path, shots: Path):
    from app import config
    config.DATA_DIR = root
    config.CONFIG_FILE = root / "config.json"
    config._settings = config.Settings(vault_root=str(BASE / "vault"))
    from app import db
    from app.main import app
    from app.services import reports_index as ri

    assert db.DB_PATH.parent == root
    for folder in ("cache", "market"):
        shutil.copytree(BASE / "backend/data" / folder, root / folder)
    ri.scan_all()
    d = BASE / "vault/research/韭菜指数/2026-12-10-全天"
    with db.connect() as conn:
        conn.execute("INSERT INTO leek_days(date,status,scores,dir_path,degraded) VALUES(?,?,?,?,?)",
                     ("2026-12-10", "degraded", (d / "_data/scores.json").read_text(encoding="utf-8-sig"), str(d), "[]"))
    conn.close()
    reports = ri.list_reports(q="宁德时代", latest_only=False)["items"]
    current = next(i for i in reports if i["report_date"] == "2026-12-09" and i["version"] == 2)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = "http://127.0.0.1:" + str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                sleep(.03)
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="msedge", headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 950}, reduced_motion="reduce")
                page.set_default_timeout(6500)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error"
                        and "Failed to load resource" not in msg.text else None)
                page.on("response", lambda r: errors.append(str(r.status) + " " + r.url) if r.status >= 500 else None)
                page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())

                def see(text):
                    page.locator("main").get_by_text(text, exact=False).first.wait_for()

                def click(text):
                    page.get_by_text(text, exact=True).first.click()

                def fill(**values):
                    for name, value in values.items():
                        page.locator(f'[name="{name}"]').first.fill(value)

                def capture(key):
                    page.wait_for_timeout(350)
                    page.evaluate("window.scrollTo(0,0)")
                    page.screenshot(path=shots / f"{key}.png")
                    width = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                    print(key, "overflow", width, flush=True)
                    if width > 1:
                        errors.append(f"{key} 水平溢出 {width}px")

                try:
                    # 使用 12 月 26 日的原稿和临时索引，人工复核记录仅保留在临时库。
                    midea = next((i for i in ri.list_reports(q="美的集团", latest_only=False)["items"]
                                  if i["report_date"] == "2026-12-26"), None)
                    if midea:
                        assert midea["audit"]["status"] == "passed" and midea["display_rating"] is None
                        page.goto(base + "/reports")
                        page.get_by_label("研究核验状态").select_option("independent")
                        see("仅列出独立复核")
                        page.locator(f'a[href="/reports/{midea["id"]}"]').first.click()
                        panel = page.locator('[data-independent-review="hold"]')
                        panel.wait_for()
                        first = panel.locator('[data-finding="gain_attribution"]')
                        first.get_by_role("button").click()
                        first.locator("blockquote").filter(has_text="衍生品重估").wait_for()
                        assert first.locator('a[href$="#page=4"]').count() == 1
                        panel.locator("[data-review-metrics] summary").click()
                        panel.locator("[data-review-coverage] summary").click()
                        assert all(k in panel.inner_text() for k in ("8.092%", "9.47%", "113.02", "96.73", "-6.35%"))
                        panel.locator('[data-report-action="independent-review"]').click()
                        see("独立复核已更新")
                        assert panel.locator("details[data-finding]").count() >= 7
                        # 元素长截图排除遮盖内容的浮动导航；完整视口截图仍保留导航。
                        panel_style = "[data-back-top], .sticky.top-0 { visibility: hidden !important }"
                        panel.screenshot(path=shots / "midea-review.png", style=panel_style)
                        click("登记人工复核")
                        page.get_by_label("复核依据").fill("隔离复测，待核对公允价值变动说明")
                        click("保存复核记录")
                        see("已人工复核")
                        page.reload()
                        panel.wait_for()
                        see("已人工复核")
                        assert ri.get_report(midea["id"])["snapshot_id"] == midea["snapshot_id"]
                        page.set_viewport_size({"width": 390, "height": 844})
                        panel.locator("[data-review-metrics] summary").click()
                        panel.locator('[data-finding="shock_mismatch"] summary').click()
                        panel.screenshot(path=shots / "mobile-midea-review.png", style=panel_style)
                        capture("mobile-midea")
                        page.set_viewport_size({"width": 1440, "height": 950})
                    page.goto(base + "/reports")
                    see("宁德时代")
                    page.get_by_role("button", name="观察", exact=False).first.click()
                    see("贵州茅台")
                    see("苹果")
                    capture("library")
                    page.goto(base + "/reports/" + current["id"])
                    see("研究核验")
                    see("换算不符")
                    page.get_by_text("对比历史研究", exact=False).click()
                    see("估值方法不同")
                    see("139.1")
                    capture("compare")
                    click("登记人工复核")
                    page.get_by_label("复核依据").fill("隔离样本，保留单位换算疑点")
                    click("保存复核记录")
                    see("已人工复核")
                    assert page.get_by_text("对比历史研究", exact=False).count() == 1
                    see("换算不符")
                    click("跟踪这家公司 →")
                    click("确认关注")
                    see("记录待验证假设")
                    capture("form")
                    fill(thesis="销售毛利率预期改善", invalidation="连续两季下降", metric="毛利率",
                         due_date="2026-01-01", period="2026Q3", forecast="20", unit="%")
                    click("保存假设")
                    see("到期 2026-01-01")
                    click("追加复核")
                    fill(actual="18", evidence="隔离回归测试样本", reason="成本高于预期")
                    click("保存复核")
                    see("最新判断")
                    page.reload()
                    page.get_by_text("复盘记录 · 1 次").click()
                    see("相对偏差 -10%")
                    capture("tracking")
                    page.goto(base + "/")
                    see("研究工作台")
                    see("有效 3/5")
                    capture("home")
                    page.goto(base + "/leek/2026-12-10")
                    see("暂停计算均值")
                    capture("day")
                    page.goto(base + "/leek#temperature-review")
                    see("温度分档与后续表现")
                    page.set_viewport_size({"width": 390, "height": 844})
                    for key, url, marker in [
                        ("mobile-review", "/tracking", "最新判断"),
                        ("mobile-report", "/reports/" + current["id"], "研究核验"),
                        ("mobile-library", "/reports", "宁德时代"),
                        ("mobile-home", "/", "研究工作台"),
                    ]:
                        page.goto(base + url)
                        see(marker)
                        capture(key)
                        if key == "mobile-library":
                            page.get_by_label("排序方式").select_option("quality_desc")
                            see("宁德时代")
                            capture("mobile-score-groups")
                    assert not errors, errors
                except Exception:
                    print(page.url, errors, page.locator("body").inner_text()[:1100])
                    page.screenshot(path=shots / "failed.png")
                    raise
                finally:
                    browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=6)


if __name__ == "__main__":
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    shots.mkdir(parents=True, exist_ok=True)
    print("Screenshots", shots)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        verify(Path(directory), shots)
        gc.collect()
