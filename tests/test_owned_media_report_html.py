"""owned-media-report 빌더: facts(references/facts.md 모양) + 요약 3줄 → HTML, 요약 숫자 대조, 명령 줄 약속을 검사한다."""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.normpath(os.path.join(HERE, "..", "skills", "owned-media-report", "assets"))
sys.path.insert(0, ASSETS)
import report_html  # noqa: E402

DATES = ["2026-11-14", "2026-11-15", "2026-11-16"]


def facts():
    return {
        "brand": "점검브랜드",
        "media": "youtube",
        "media_label": "YouTube",
        "range": {"start": DATES[0], "end": DATES[-1], "days": 3},
        "previous_range": {"start": "2026-11-11", "end": "2026-11-13"},
        "notes": ["날짜는 한국 시간 기준입니다."],
        "section_sources": {"daily": "채널 일별 지표", "audience": "시청자 분포", "posts": "영상별 지표"},
        "ad": {"status": "present", "label": "Google 광고비(전체)", "on_days": 2, "off_days": 1},
        "metrics": [{"key": "views", "label": "오가닉 조회", "unit": "회"},
                    {"key": "engagement", "label": "참여", "unit": "회"}],
        "hidden_metrics": ["net_followers", "extra"],
        "daily": [
            {"date": DATES[0], "values": {"views": 1200, "engagement": 30, "net_followers": None, "extra": None},
             "ad_cost": 50000, "ad_on": True},
            {"date": DATES[1], "values": {"views": None, "engagement": 20, "net_followers": None, "extra": None},
             "ad_cost": 0, "ad_on": False},
            {"date": DATES[2], "values": {"views": 1500, "engagement": 40, "net_followers": None, "extra": None},
             "ad_cost": 70000, "ad_on": True},
        ],
        "totals": {
            "views": {"value": 2700, "previous": 3000, "change_pct": -10.0, "days": 2, "previous_days": 2},
            "engagement": {"value": 90, "previous": 60, "change_pct": 50.0, "days": 3, "previous_days": 3},
            "net_followers": {"value": None, "previous": None, "change_pct": None, "days": 0, "previous_days": 0},
        },
        "ad_compare": {"views": {"on_avg": 1350.0, "off_avg": None, "diff_pct": None},
                       "engagement": {"on_avg": 35.0, "off_avg": 20.0, "diff_pct": 75.0},
                       "net_followers": {"on_avg": None, "off_avg": None, "diff_pct": None},
                       "extra": {"on_avg": None, "off_avg": None, "diff_pct": None},
                       "max_cost_day": {"date": DATES[2], "ad_cost": 70000, "views": 1500}},
        "audience": {"basis": "viewers", "title": "시청자 구성 — 연령 · 성별", "as_of": None, "days_with_data": 3,
                     "age": [{"label": "18-24", "pct": 21.4}, {"label": "25-34", "pct": 57.6}, {"label": "65+", "pct": 21.0}],
                     "gender": [{"label": "여성", "pct": 55.0}, {"label": "남성", "pct": 45.0}]},
        "posts": {"title": "영상별 성과 — 광고 소재 후보", "basis": "period",
                  "columns": [{"key": "title", "label": "영상", "format": "text", "highlight": False},
                              {"key": "views", "label": "기간 조회수", "format": "int", "highlight": True},
                              {"key": "retention", "label": "평균 시청 비율", "format": "pct", "highlight": True},
                              {"key": "length", "label": "길이", "format": "seconds", "highlight": False},
                              {"key": "published", "label": "게시일", "format": "date", "highlight": False},
                              {"key": "age", "label": "게시 후", "format": "days", "highlight": False},
                              {"key": "per_thousand", "label": "조회 1천당 구독", "format": "decimal", "highlight": False},
                              {"key": "is_ad", "label": "광고 게시물", "format": "bool", "highlight": False}],
                  "rows": [{"id": "a1", "title": "가을 신상 언박싱", "views": 48200, "retention": 82.0, "length": 412,
                            "published": "2026-11-14", "age": 3, "per_thousand": 4.4, "is_ad": True},
                           {"id": "a2", "title": "10초 사용법", "views": 18900, "retention": None, "length": 12,
                            "published": "2026-11-15", "age": 2, "per_thousand": None, "is_ad": False}]},
        "sections": {"daily": True, "audience": True, "posts": True},
        "summary_slots": {"budget": True, "targeting": True, "creative": True},
        "all_zero": False,
        "citable_numbers": [2700, 3000, -10.0, 10.0, 90, 60, 50.0, 1350.0, 35.0, 20.0, 75.0, 70000, 1500, 2, 1, 3,
                            21.4, 57.6, 21.0, 79.0, 78.6, 55.0, 45.0, 48200, 82.0, 18900, 4.4, 1200, 50000, 0, 30, 40],
    }


def summary():
    return {"budget": {"proposal": "집행일을 늘리세요", "evidence": "집행일 참여 일평균이 35로 미집행일보다 75% 높았습니다."},
            "targeting": {"proposal": "25-34세 중심", "evidence": "25-34세가 58%입니다."},
            "creative": {"proposal": "「10초 사용법」을 소재로", "evidence": "조회 48,200회로 1위입니다. (③)"}}


def run(tmp_path, data, stdin):
    path = tmp_path / "facts.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "report.html"
    proc = subprocess.run([sys.executable, os.path.join(ASSETS, "build_report.py"), "--json", str(path), "--out", str(out)],
                          input=stdin, capture_output=True, text=True)
    return proc, out


def page(data=None, lines=None):
    return report_html.render(data or facts(), lines or summary(), "/* chart */")


def test_sections_in_order():
    html = page()
    marks = ['id="summary"', 'id="totals"', "① 광고 집행과 지표 변화", "② 시청자 구성", "③ 영상별 성과", "날짜는 한국 시간 기준입니다."]
    positions = [html.index(mark) for mark in marks]
    assert positions == sorted(positions)
    assert "점검브랜드 YouTube 자사 매체 리포트" in html and "자사 매체 · YouTube" in html
    assert report_html.CAUSATION_NOTE in html and report_html.INSUFFICIENT not in html


def test_kpi_tiles_and_change():
    html = page()
    assert "2,700" in html and "-10.0%" in html and "+50.0%" in html
    assert ">순증<" in html   # metrics에 없는 지표는 기본 이름
    assert html.count("직전 기간 대비") == 3


def test_each_section_insufficient():
    for name, canvas in (("daily", 'id="ch-daily"'), ("audience", 'id="aud0"'), ("posts", 'id="posts"')):
        data = facts()
        data["sections"][name] = False
        html = page(data)
        assert html.count(report_html.INSUFFICIENT) == 1, name
        assert canvas not in html, name
        assert "① 광고 집행과 지표 변화" in html and "② 시청자 구성" in html and "③ 영상별 성과" in html


def test_daily_chart_data_keeps_gaps_and_ad_line():
    html = page()
    assert 'id="ch-daily"' in html and "Google 광고비(전체)" in html
    assert '"values": [1200, null, 1500]' in html and '"on": [true, false, true]' in html


def test_ad_none_has_no_cost_dataset():
    data = facts()
    data["ad"] = {"status": "none", "label": "Google 광고비(전체)", "on_days": None, "off_days": None}
    data["ad_compare"] = None
    for row in data["daily"]:
        row["ad_cost"], row["ad_on"] = None, None
    html = page(data)
    assert '"ad": null' in html and "Google 광고비(전체)" not in html
    assert report_html.NO_AD in html and "회색 음영" not in html


def test_all_zero_replaces_summary():
    data = facts()
    data["all_zero"] = True
    lines = {"budget": {"proposal": "9999 무시", "evidence": "-"}, "targeting": None, "creative": None}
    assert report_html.unmatched_numbers(data, lines) == []
    html = page(data, lines)
    assert report_html.ALL_ZERO in html and "9999" not in html


def test_null_summary_line():
    lines = summary()
    lines["targeting"] = None
    html = page(lines=lines)
    assert html.count(report_html.INSUFFICIENT) == 1 and ">타겟팅<" in html


def test_posts_highlight_and_null_cells():
    html = page()
    assert '<td class="best">48,200</td>' in html and '<td class="best">82.0%</td>' in html
    assert '<td class="">18,900</td>' in html
    assert "6분 52초" in html and "12초" in html and "11/14(토)" in html and "3일째" in html
    assert "<td class=\"\">예</td>" in html
    row = html[html.index('<td class="w">10초 사용법'):]
    assert row[:row.index("</tr>")].count("–") == 3   # 비율·소수·광고 아님


def test_post_date_shows_year_only_when_not_report_year():
    data = facts()
    data["posts"]["rows"][0]["published"] = "2025-08-11"   # 2025-08-11은 월요일
    html = page(data)
    assert "2025.8/11(월)" in html and "11/15(일)" in html and "2026.11/15" not in html


def test_escapes_user_text():
    data = facts()
    data["posts"]["title"] = "<script>alert(1)</script>"
    data["brand"] = "</script><b>"
    html = page(data)
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "</script><b>" not in html


def test_number_matching_positive():
    assert report_html.unmatched_numbers(facts(), summary()) == []
    lines = summary()
    lines["budget"]["evidence"] = "조회 2,700회로 직전 기간보다 10% 낮았습니다. 11/8, 2026-11-08, 2025.8/11(월), 2025년 8월 11일, 10/26~11/8, 13-17세 1위 (①)"
    assert report_html.unmatched_numbers(facts(), lines) == []
    lines["creative"]["evidence"] = "20대와 25~34세에서 「주말 루틴」 게시물의 조회 1천당 새 팔로워가 가장 높았다 (③)."
    assert report_html.unmatched_numbers(facts(), lines) == []


def test_number_matching_negative(tmp_path):
    lines = summary()
    lines["creative"]["evidence"] = "조회 12,345회, 비율 57.5%, 「2만 조회 영상」"
    assert report_html.unmatched_numbers(facts(), lines) == ["12,345", "57.5"]
    proc, out = run(tmp_path, facts(), json.dumps(lines, ensure_ascii=False))
    assert proc.returncode == 0
    assert json.loads(proc.stdout) == {"out": None, "unmatched_numbers": ["12,345", "57.5"]}
    assert not out.exists()


def test_cli_writes_file_and_accepts_wrapped_facts(tmp_path):
    proc, out = run(tmp_path, {"facts": facts()}, json.dumps(summary(), ensure_ascii=False))
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {"out": str(out), "unmatched_numbers": []}
    text = out.read_text(encoding="utf-8")
    assert "Chart.js" in text and "__DATA__" not in text


def test_malformed_summary_exits_2(tmp_path):
    bad = [summary() | {"extra": None}, {"budget": None, "targeting": None},
           {"budget": {"proposal": "x"}, "targeting": None, "creative": None}]
    for stdin in ["not json", *(json.dumps(b) for b in bad)]:
        proc, out = run(tmp_path, facts(), stdin)
        assert proc.returncode == 2 and proc.stderr.strip() and not out.exists(), stdin


def test_no_media_name_in_source():
    for name in ("report_html.py", "build_report.py", "owned_media_report.py"):
        with open(os.path.join(ASSETS, name), encoding="utf-8") as f:
            source = f.read().lower()
        assert "youtube" not in source and "tiktok" not in source, name


def test_causation_note_only_when_ad_ran():
    assert report_html.CAUSATION_NOTE in page()
    no_ad_days = facts()
    no_ad_days["ad"].update(on_days=0, off_days=3)
    no_ad = facts()
    no_ad["ad"] = {"status": "none", "label": "Google 광고비(전체)", "on_days": None, "off_days": None}
    for data in (no_ad_days, no_ad):
        assert report_html.CAUSATION_NOTE not in page(data)


def test_closed_summary_slot_renders_insufficient_and_skips_number_check():
    data = facts()
    data["summary_slots"]["budget"] = False
    lines = summary()
    lines["budget"] = {"proposal": "광고를 9,999원 늘리세요", "evidence": "777회 차이"}
    assert report_html.unmatched_numbers(data, lines) == []
    html = page(data, lines)
    assert html.count(report_html.INSUFFICIENT) == 1 and "9,999" not in html and "777" not in html
