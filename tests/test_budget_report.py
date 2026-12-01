"""nextmonth-budget-planning 스킬의 build_report.py: get_media_mix_plan 응답으로 정해진 모양 · 값의 HTML 을 만드는지 검사한다.

기대값은 손으로 계산했거나, 같은 응답으로 사용자가 확인한 보고서(남양유업 2026년 6월)에서 옮겼다.
"""

import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.normpath(os.path.join(HERE, "..", "skills", "nextmonth-budget-planning", "assets", "build_report.py"))


def cell(cost, outcome):
    return {"cost": cost, "outcome": outcome}


def plan(summary, *, target_month="2026-12", cost="광고비", outcome="매출", outcome_unit="₩", efficiency="ROAS",
         budget=10_000_000, end="2026-11-26", claims=()):
    return {"plan_id": "abcdef1234567890", "request": {"target_month": target_month, "cost_metric": cost,
            "outcome_metric": outcome, "target_budget": budget}, "cost_unit": "₩", "outcome_unit": outcome_unit,
            "efficiency": efficiency, "created_at": "2026-12-01T01:40:00+00:00", "fill_remainder": True,
            "result_revision": 1, "claims": list(claims), "current_period": {"start": end[:8] + "01", "end": end},
            "summary": summary}


def same(media, current, baseline):
    """피드백이 없으면 plan 은 baseline 과 같다."""
    return {"media": media, "current": current, "baseline": baseline, "plan": baseline}


def build(tmp_path, data, brand="브랜드"):
    out = tmp_path / "r.html"
    proc = subprocess.run([sys.executable, SCRIPT, "--brand", brand, "--out", str(out)],
                          input=json.dumps(data, ensure_ascii=False), capture_output=True, text=True)
    return proc, (out.read_text(encoding="utf-8") if out.exists() else None)


NAMYANG = [
    same("NVSHOP", cell(62937951, 435307638), cell(70237484, 481194528)),
    same("BRS", cell(14959787, 204224190), cell(12840012, 215836607)),
    same("NVGFA_DISPLAY", cell(6687605, 12099294), cell(2888082, 6288682)),
    same("PLINK", cell(3663483, 53167673), cell(4642504, 77450984)),
    same("NVGFA_ADVOOST", cell(8090813, 169050033), cell(9391918, 241754934)),
    same("*", cell(96339639, 873848828), cell(100000000, 1022525734)),
]


def test_roas_report_matches_confirmed_sample(tmp_path):
    proc, page = build(tmp_path, plan(NAMYANG, target_month="2026-06", budget=100_000_000, end="2026-05-31"),
                       brand="남양유업")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["actual"] == "5월 31일까지의 실적"
    assert ('<tr><td><span class="dot" style="background:#4a7fe0"></span><span class="media">NVSHOP</span></td>'
            '<td class="num g">₩62,937,951</td><td class="num share">65.3%</td><td class="num">₩435,307,638</td>'
            '<td class="num">692%</td><td class="num g">₩70,237,484</td><td class="num share">70.2%</td>'
            '<td class="num">₩481,194,528</td><td class="num">685%<div class="sub down">▼ 6.5%p</div></td></tr>') in page
    assert ('<tr class="total"><td>합계</td><td class="num g">₩96,339,639</td><td class="num share">100.0%</td>'
            '<td class="num">₩873,848,828</td><td class="num">907%</td><td class="num g">₩100,000,000</td>'
            '<td class="num share">100.0%</td><td class="num">₩1,022,525,734</td>'
            '<td class="num">1023%<div class="sub up">▲ 115.5%p</div></td></tr>') in page
    # 매체는 제안 비용이 큰 순: 입력 순서(DISPLAY가 셋째)와 달리 ADVOOST(₩9.39M)가 DISPLAY(₩2.89M)보다 먼저다
    assert page.index(">NVGFA_ADVOOST<") < page.index(">PLINK<") < page.index(">NVGFA_DISPLAY<")
    assert '<div class="k-label">5월 31일까지의 ROAS</div><div class="k-value">907%</div>' in page
    assert '<span class="up">▲ 115.5%p</span><span>5월 31일까지의 실적 대비</span>' in page
    assert "피드백 반영 배분" not in page and "반영한 피드백" not in page


@pytest.mark.parametrize("outcome, label, current_eff", [
    ("노출", "CPM", "₩2,500"),   # 1,000,000 ÷ 400,000 × 1000
    ("클릭수", "CPC", "₩2,500"),  # 1,000,000 ÷ 400
])
def test_ad_cost_names_cpc_cpm_even_when_server_says_null(tmp_path, outcome, label, current_eff):
    amount = 400_000 if label == "CPM" else 400
    data = plan([same("A", cell(1_000_000, amount), cell(2_000_000, amount * 4)),
                 same("*", cell(1_000_000, amount), cell(2_000_000, amount * 4))],
                outcome=outcome, outcome_unit="회", efficiency=None, budget=2_000_000)
    proc, page = build(tmp_path, data)
    assert proc.returncode == 0, proc.stderr
    assert f'<th class="num">{label}</th>' in page and "÷" not in page
    assert f'<div class="k-label">11월 26일까지의 {label}</div><div class="k-value">{current_eff}</div>' in page
    # 제안: 2,000,000 원에 성과 4배 → 단가 절반(₩1,250), 실적 대비 −50.0%
    assert '₩1,250<div class="sub down">▼ 50.0%</div>' in page


def test_feedback_group_card_and_deltas(tmp_path):
    fix = {"claim_id": "c1", "state": "active", "raw_params": {"v": 500000}, "refused_days": ["2026-12-03", "2026-12-04"],
           "claim": {"kind": "FIX", "params": {"v": 500000}, "affected_media": ["B"], "applies_from": "2026-12-01",
                     "applies_to": "2026-12-10", "context_type": "hard_fact", "source_evidence": "B는 하루 50만 원",
                     "amount_basis": "daily"}}
    removed = {**fix, "claim_id": "c0", "state": "removed", "claim": {**fix["claim"], "source_evidence": "되돌린 말"}}
    data = plan([{"media": "A", "current": cell(500_000, 5_000_000), "baseline": cell(600_000, 6_000_000),
                  "plan": cell(540_000, 5_400_000)},
                 {"media": "B", "current": cell(500_000, 5_000_000), "baseline": cell(400_000, 4_000_000),
                  "plan": cell(660_000, 6_600_000)},
                 {"media": "*", "current": cell(1_000_000, 10_000_000), "baseline": cell(1_000_000, 10_000_000),
                  "plan": cell(1_200_000, 12_000_000)}], budget=1_200_000, claims=[removed, fix])
    proc, page = build(tmp_path, data)
    assert proc.returncode == 0, proc.stderr
    assert '<span class="badge fb">피드백 1개 반영</span>' in page
    # 최종(피드백 반영) 비용 순: B(660,000)가 A(540,000)보다 먼저
    assert page.index(">B<") < page.index(">A<")
    # B 피드백 반영 비용 660,000 vs 예산안 400,000 → +65.0%, ROAS 1000% 그대로 → 0.0%p
    assert '₩660,000<div class="sub up">▲ 65.0%</div>' in page
    assert '1000%<div class="sub">0.0%p</div>' in page
    assert page.count('<th class="num share">비율</th>') == 3
    assert ("<tr><td>1</td><td>B는 하루 50만 원</td><td>B</td><td>하루 ₩500,000씩</td><td>12월 1일~10일</td>"
            '<td>꼭 지킬 조건</td><td class="num">2일</td></tr>') in page
    assert "되돌린 말" not in page
    assert '<span class="up">▲ 20.0%</span><span>예산안 제안 대비</span>' in page   # 예상 매출 12M vs 10M


def test_share_rounds_half_up(tmp_path):
    # 1,225 ÷ 10,000 = 12.25% → 사사오입 12.3%(짝수 쪽 반올림이면 12.2%)
    data = plan([same("A", cell(1_225, 1), cell(1_225, 1)), same("B", cell(8_775, 1), cell(8_775, 1)),
                 same("*", cell(10_000, 2), cell(10_000, 2))])
    proc, page = build(tmp_path, data)
    assert proc.returncode == 0, proc.stderr
    assert '<td class="num share">12.3%</td>' in page


def test_names_are_escaped(tmp_path):
    data = plan([same("A<B", cell(1, 1), cell(1, 1)), same("*", cell(1, 1), cell(1, 1))])
    proc, page = build(tmp_path, data, brand="<b>사</b>")
    assert proc.returncode == 0, proc.stderr
    assert "A&lt;B" in page and "&lt;b&gt;사&lt;/b&gt;" in page and "<b>사" not in page


def test_plan_without_summary_is_refused(tmp_path):
    proc, page = build(tmp_path, {**plan([]), "summary": None})
    assert proc.returncode == 2 and "summary" in proc.stderr and page is None


def test_reads_spilled_block_file_and_reports_absolute_path(tmp_path):
    # 호스트가 큰 응답을 [{"type": "text", "text": …}] 블록으로 파일에 남긴 경우. 상대 --out 도 절대 경로로 알린다
    data = plan([same("가", cell(1, 1), cell(1, 1)), same("*", cell(1, 1), cell(1, 1))])
    spilled = tmp_path / "spilled.json"
    spilled.write_text(json.dumps([{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]), encoding="utf-8")
    proc = subprocess.run([sys.executable, SCRIPT, "--brand", "브랜드", "--json", str(spilled), "--out", "rel/r.html"],
                          cwd=tmp_path, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["out"] == str(tmp_path / "rel" / "r.html").replace("\\", "/")


def test_stdin_is_utf8_regardless_of_locale(tmp_path):
    # Windows 콘솔처럼 기본 인코딩이 UTF-8 이 아니어도(cp1252 는 한글을 담지도 못한다) 한글 응답을 읽고 한글 출력을 낸다
    data = plan([same("네이버", cell(1, 1), cell(1, 1)), same("*", cell(1, 1), cell(1, 1))])
    out = tmp_path / "r.html"
    proc = subprocess.run([sys.executable, SCRIPT, "--brand", "브랜드", "--out", str(out)],
                          input=json.dumps(data, ensure_ascii=False).encode("utf-8"), capture_output=True,
                          env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert ">네이버<" in out.read_text(encoding="utf-8")
    assert json.loads(proc.stdout.decode("utf-8"))["actual"] == "11월 26일까지의 실적"
