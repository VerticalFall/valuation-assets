"""复核输入必须随完整、快速和带结构化核验的续跑任务交付。"""
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import research_jobs as jobs


@pytest.mark.parametrize("mode", ["quick", "full"])
@pytest.mark.parametrize("resume", [False, True])
def test_review_handoff_in_rendered_prompt(tmp_path, monkeypatch, mode, resume):
    skill = tmp_path / "研究方法" / "buffett"
    monkeypatch.setattr(jobs, "get_settings", lambda: SimpleNamespace(buffett_skill_dir=skill))
    params = dict(company="示例", code="000001", market="A股", focus="检验假设",
                  deliverables=["文字报告"], report_date="2026-12-26", mode=mode, audit_version=1)
    build = jobs.build_resume_prompt if resume else jobs.build_prompt
    prompt = build(params, tmp_path / "out", tmp_path / "work")
    assert "{{" not in prompt
    assert prompt.count("【独立投研复核交接】") == 1
    assert str(skill) + r"\references\12-independent-review.md" in prompt
    assert "不得自签独立复核通过" in prompt and "不得写入独立证据库" in prompt
    assert "rating 和 margin 写 null" in prompt
    for field in ("review_inputs", "rating_floor", "hurdle_rate", "dividends", "exit_price",
                  "claimed_irr", "shock", "year_index", "scope", "single", "persistent",
                  "cuts", "claimed_range"):
        assert field in prompt
    if mode == "quick":
        assert "可复算的基准情景" in prompt
        assert "不得仅凭摘要算术一致给出评级" in prompt


def test_local_framework_links_and_review_scope():
    # 项目本地库和 scripts/test_isolated.py 临时库的根目录不同。
    project = Path(__file__).resolve().parents[2]
    library = project / "vault" / "library"
    if not library.exists():
        library = project.parent / "library"
    if not library.exists():
        pytest.skip("本地 vault 资产不随源码分发")
    skill = library / "估值skills（持续更新）" / "巴菲特skills-改良版" / "skills" / "buffett"
    ref = "references/12-independent-review.md"
    assert ref in (skill / "SKILL.md").read_text(encoding="utf-8")
    review = (skill / ref).read_text(encoding="utf-8")
    assert "未覆盖" in review and "不得自签独立复核通过" in review
    assert "shock.year_index" in review and "shock.scope" in review
    data = (skill / "references/09-data-and-sources.md").read_text(encoding="utf-8")
    assert "应收款项融资" in data and "上年同季末" in data and "权益工具与套保工具" in data
    value = (skill / "references/10-valuation-and-industry.md").read_text(encoding="utf-8")
    assert "临界股权桥" in value and "一次性冲击" in value and "持续冲击" in value
