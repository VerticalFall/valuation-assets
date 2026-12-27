# -*- coding: utf-8 -*-
"""外部文本 XSS：快讯标题/来源、板块名、领涨股名写入报告时必须 HTML 转义。

模板 autoescape=False（规则稿需要渲染受控 HTML），因此转义在报告数据边界完成；
规则稿自身的 <b>/<em> 等受控 HTML 仍应正常输出。
"""
from __future__ import annotations

from app.services.leek import narrative, render
from tests.test_leek_content import _bundle, _scores


def _render(bundle: dict) -> tuple[dict, str]:
    scores, _ = _scores(bundle)
    report = narrative.build_report(bundle, scores)
    return report, render.render_html(report)


def test_news_title_and_source_are_escaped():
    bundle = _bundle()
    bundle["news"] = [
        {"title": '<img src=x onerror=alert(1)>', "time": "09:30", "source": "财联社"},
        {"title": "</script><script>alert(1)</script>", "time": "09:31",
         "source": "<script>src</script>"},
        {"title": "央行开展逆回购操作，市场情绪回暖", "time": "09:32", "source": "财联社"},
    ]
    _report, html = _render(bundle)

    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "<img src=x" not in html
    assert "&lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "</script><script>" not in html
    assert "&lt;script&gt;src&lt;/script&gt;" in html
    # 正常中文标题不受影响（不乱码）
    assert "央行开展逆回购操作，市场情绪回暖" in html
    # 规则稿受控 HTML 仍正常渲染（未被全局 autoescape 破坏）
    assert "<b>一句话看懂：</b>" in html
    assert "<em>" in html


def test_board_and_lead_stock_names_are_escaped():
    bundle = _bundle()
    evil_img = '<img src=x onerror=alert(2)>'
    bundle["boards_extra"]["THS-旅游及酒店"]["name"] = evil_img
    bundle["boards_extra"]["THS-旅游及酒店"]["lead"] = "</script><script>alert(3)</script>"
    for s in bundle["raw"]["zt"]["pool"]:
        if s.get("hybk") == "旅游酒店":
            s["n"] = "<svg onload=alert(4)>"

    report, html = _render(bundle)

    assert "<img src=x" not in html
    assert "<svg onload" not in html
    assert "</script><script>" not in html
    assert "&lt;img src=x onerror=alert(2)&gt;" in html
    # 标题短语（footer 输出）中的外部板块名同样被转义
    assert evil_img in report["title_phrase"]
    assert "&lt;/script&gt;&lt;script&gt;alert(3)&lt;/script&gt;" in html
