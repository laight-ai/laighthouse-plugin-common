"""media-mix-backtest-check 스킬: 저장된 응답으로 대상 달 · 총예산을 고르고, backtest 계획 결과를 업무 지침 기준 1 · 2 · 3으로 판정하는지 검사한다.

기대값은 아래 픽스처에서 손으로 계산한 값이다(주석에 계산을 적었다).
"""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.normpath(os.path.join(HERE, "..", "skills", "media-mix-backtest-check", "assets"))
TODAY = "2026-11-26"
BRAND = "점검브랜드"


def months(first, n):
    y, m = int(first[:4]), int(first[5:]) - 1
    return [f"{y + (m + i) // 12:04d}-{(m + i) % 12 + 1:02d}" for i in range(n)]


def ad_rows():
    """2025-09(i=0) ~ 2026-10(i=13) 월 실적(Gross). 검색: 비용은 줄고 효율은 오른다(수수료 markup 10%).
    쿠팡: 효율이 떨어지고, 작년 9월 → 10월에는 비용이 13,000,000 → 10,200,000(−21.5%)으로 줄었다. 메타: 19M · 21M을 오간다."""
    rows = []
    for i, m in enumerate(months("2025-09", 14)):
        rows.append({"month": m, "media": "검색", "광고비": 11_000_000 - 500_000 * i,
                     "매출": (10_000_000 - 450_000 * i) * (1 + 0.2 * i)})
        rows.append({"month": m, "media": "쿠팡", "광고비": 13_000_000 if i == 0 else 10_000_000 + 200_000 * i,
                     "매출": 50_000_000 - 1_500_000 * i})
        rows.append({"month": m, "media": "메타", "광고비": 21_000_000 if i % 2 else 19_000_000, "매출": 60_000_000})
    return rows


def envelope():
    return {"source": "elt", "tenant": BRAND, "fee_basis": "gross",
            "fees": [{"media": "검색", "month": m, "fee_mode": "markup", "rate": 10.0} for m in months("2025-09", 14)],
            "time_grain": "month", "dimensions": ["media"], "metrics": ["광고비", "매출"], "rows": ad_rows()}


# 대상 달의 총예산(Net, 원) — prepare.py가 내는 값. 2026-10(i=13): 검색 4,500,000 ÷ 1.1 + 쿠팡 12,600,000 + 메타 21,000,000.
# 2026-09(i=12): 검색 5,000,000 ÷ 1.1 = 4,545,454.55 + 쿠팡 12,400,000 + 메타 19,000,000
BUDGET = {"2026-10": 37_690_909, "2026-09": 35_945_455}


def plan(target, status="succeeded", backtest=True, number=0):
    """get_media_mix_plan 응답. summary 행마다 current(M-1 실적) · baseline(예산안 제안)이 {cost, outcome}으로 온다."""
    def row(media, cur, base):
        return {"media": media, "current": {"cost": cur[0], "outcome": cur[1]},
                "baseline": {"cost": base[0], "outcome": base[1]}, "plan": {"cost": base[0], "outcome": base[1]}}
    summary = [row("검색", (4_000_000, 20_000_000), (2_000_000, 12_000_000)),
               row("쿠팡", (12_000_000, 30_000_000), (18_000_000, 40_000_000)),
               row("메타", (21_000_000, 60_000_000), (21_500_000, 61_000_000)),
               row("*", (37_000_000, 110_000_000), (41_500_000, 113_000_000))]
    ok = status == "succeeded"
    return {"plan_id": "p-" + target, "latest_revision": {"number": number, "status": status,
                                                         "error": None if ok else "학습 데이터 부족"},
            "request": {"target_month": target, "cost_metric": "광고비", "outcome_metric": "매출",
                        "target_budget": BUDGET[target], "excluded_media": [], "backtest": backtest},
            "fill_remainder": True, "summary": summary if ok or number else None}


def save(tmp, n, tool, tool_input, response):
    """저장 훅이 남기는 모양 그대로 세션 폴더에 응답을 둔다."""
    folder = os.path.join(tmp, "laighthouse_mcp_responses", "s1")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{n:03d}_{tool}.json"), "w", encoding="utf-8") as f:
        json.dump({"tool_name": f"mcp__laighthouse__{tool}", "tool_input": {"brand_name": BRAND, **tool_input},
                   "saved_at": time.time() + n,
                   "response": response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)}, f)


def run(tmp, script, *args, code=0):
    env = {**os.environ, "TMPDIR": tmp, "HOME": tmp}
    p = subprocess.run([sys.executable, "-I", "-S", os.path.join(ASSETS, script), "--brand", BRAND,
                        "--cost", "광고비", "--outcome", "매출", "--today", TODAY, *args],
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == code, p.stderr
    return json.loads(p.stdout) if code == 0 else p.stderr


def ad_call(start, end):
    return {"start_date": start, "end_date": end, "time_grain": "month", "group_by": ["media"]}


def extras(tmp, n, *plan_ids):
    """보고서에 필요한 나머지 응답: 프로모션(없음)과 계획마다 효율 곡선(없음)."""
    save(tmp, n, "list_promotions", {"start_date": "2024-01-01", "end_date": "2026-12-31"}, [])
    for k, pid in enumerate(plan_ids, 1):
        save(tmp, n + k, "get_media_mix_reward_curves", {"plan_id": pid}, {})


def test_prepare_asks_for_the_window_then_gives_the_budget_in_net(tmp_path):
    tmp = str(tmp_path)
    (call,) = run(tmp, "prepare.py", "--months", "2026-10")["missing"]
    assert (call["start_date"], call["end_date"]) == ("2025-09-01", "2026-10-31")   # 13개월 전 1일 ~ 대상 달 말일
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    (m,) = run(tmp, "prepare.py", "--months", "2026-10")["months"]
    # 2026-10(i=13): 검색 Gross 4,500,000 ÷ 1.1 = 4,090,909.09 + 쿠팡 12,600,000 + 메타 21,000,000
    assert m == {"target_month": "2026-10", "base_month": "2026-09", "budget": 37_690_909, "last_year": True}


def test_prepare_suggests_every_other_month_from_the_latest(tmp_path):
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2024-12-01", "2026-10-31"), envelope())
    out = run(tmp, "prepare.py")
    # 후보는 13개월 전 실적까지 조회 범위에 드는 2026-01 ~ 2026-10(데이터가 2025-09부터라 모두 전월이 있다)
    assert out["eligible"] == months("2026-01", 10)
    assert [m["target_month"] for m in out["months"]] == ["2026-02", "2026-04", "2026-06", "2026-08", "2026-10"]


def test_a_month_that_has_not_ended_is_refused(tmp_path):
    assert "끝나지 않은 달" in run(str(tmp_path), "prepare.py", "--months", "2026-11", code=2)


def test_report_asks_for_promotions_and_curves_then_writes_the_page(tmp_path):
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    assert run(tmp, "build_report.py", "--months", "2026-10")["missing_plans"] == ["2026-10"]
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "p-2026-10"}, plan("2026-10", status="running"))
    assert run(tmp, "build_report.py", "--months", "2026-10")["missing_plans"] == ["2026-10"]   # 계산 중은 결과로 치지 않는다
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-2026-10"}, plan("2026-10"))
    # 프로모션은 광고 성과와 같은 범위로, 효율 곡선은 결과가 나온 계획마다 한 번 부르게 한다
    assert run(tmp, "build_report.py", "--months", "2026-10")["missing"] == [
        {"tool": "list_promotions", "brand_name": BRAND, "start_date": "2025-09-01", "end_date": "2026-10-31"},
        {"tool": "get_media_mix_reward_curves", "brand_name": BRAND, "plan_id": "p-2026-10"}]
    # 오류 응답(캘린더 꺼짐)도 받은 것으로 치고, 확인하지 못했다고 적는다
    save(tmp, 4, "list_promotions", {"start_date": "2025-09-01", "end_date": "2026-10-31"},
         "Error: Promotion calendar is not enabled for brand")
    save(tmp, 5, "get_media_mix_reward_curves", {"plan_id": "p-2026-10"}, {})
    out = run(tmp, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp, "r.html"))
    assert out["facts"]["months"] == ["2026-10"] and out["facts"]["rows"] == 3   # 검색 · 쿠팡 · 메타
    page = open(out["out"], encoding="utf-8").read()
    assert "프로모션: 일정을 확인하지 못했습니다." in page
    assert "예측 vs 실제" in page and "uplift" in page
    assert "<h1>점검브랜드 예산안 백테스트 타당성 점검(2026년 10월)</h1>" in page
    assert "읽기 전에" not in page and "점검한 달" not in page
    assert "<th class='num'>예산안 제안</th><th class='num'>M-1 대비 변화</th><th class='num'>비중 변화</th>" in page
    assert "상대 변화</th>" not in page   # 상대 변화는 기준 칸에만 적는다
    assert page.index("<h2>판정 기준</h2>") < page.index("2026년 10월 예산안") and "<h3>기준 2 — 과거 변동폭</h3>" in page
    assert "<h3>공통</h3>" not in page and "판정하지 않았는지 봅니다" not in page
    assert "class='analysis'" not in page   # --analysis 없이는 분석 글이 없다
    # facts.media: 분석 글에 쓸 매체별 요약(판정 줄 3개, 정액제 없음)
    assert len(out["facts"]["media"]) == 3 and all({"c1", "c2", "c3", "share", "relative"} <= set(x) for x in out["facts"]["media"])

    # 분석 글: 그 달 매체별 섹션 위에, 글자는 이스케이프하고 '- ' 줄은 목록으로
    note = os.path.join(tmp, "analysis.json")
    with open(note, "w", encoding="utf-8") as f:
        json.dump({"2026-10": "검색을 <b>크게</b> 줄였습니다.\n\n- 쿠팡은 늘었습니다\n- 메타는 그대로입니다"}, f, ensure_ascii=False)
    page = open(run(tmp, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp, "r.html"), "--analysis", note)["out"],
                encoding="utf-8").read()
    assert "<p>검색을 &lt;b&gt;크게&lt;/b&gt; 줄였습니다.</p><ul><li>쿠팡은 늘었습니다</li><li>메타는 그대로입니다</li></ul>" in page
    assert page.index("class='analysis'") < page.index("class='medium'", page.index("2026년 10월 예산안"))
    with open(note, "w", encoding="utf-8") as f:
        json.dump({"2026-10": 3}, f)
    assert "모양이어야 한다" in run(tmp, "build_report.py", "--months", "2026-10", "--analysis", note, code=2)


def guide_data(ly_a_outcome=100e6):
    """2025-09 ~ 2026-10 월 실적(Net). M-1 2026-09, 대상 달 2026-10. 매달 비용 합계는 100M.
    A: 50M, 효율 2.0 · 2.0 · 2.6(2026-07~09)으로 개선. B: 30M, 효율 3.0 · 2.5 · 2.0으로 악화.
    C: 15M, 효율 2.0 보합 — 작년 9월 → 10월 효율 2.0 → 3.0(+50%). BRS: 5M(정액제)."""
    data = {m: {} for m in ("A", "B", "C", "BRS")}
    for mo in months("2025-09", 14):
        data["A"][mo] = [50e6, 130e6 if mo == "2026-09" else ly_a_outcome if mo == "2025-10" else 100e6]
        data["B"][mo] = [30e6, {"2026-08": 75e6, "2026-09": 60e6}.get(mo, 90e6)]
        data["C"][mo] = [15e6, 45e6 if mo == "2025-10" else 30e6]
        data["BRS"][mo] = [5e6, 50e6]
    return data


def guide_plan(proposal):
    """get_media_mix_plan 응답(총예산 100M). proposal: {매체: (제안 비용, 예측 성과)}."""
    return {"plan_id": "g", "request": {"target_budget": 100e6}, "warnings": [], "fixed_media": [],
            "summary": [{"media": m, "baseline": {"cost": c, "outcome": o}} for m, (c, o) in proposal.items()]}


# 총예산 100M → 100M(증감 0)이라 상대 변화 = 매체 증감률. A −20%, B +20%, C −20%, BRS +40%, D 새로 켬
PROPOSAL = {"A": (40e6, 80e6), "B": (36e6, 90e6), "C": (12e6, 24e6), "BRS": (7e6, 60e6), "D": (5e6, 10e6)}
# A · B의 평균 효율은 처음부터 내려간다(포화). C는 일 1M에서 정점인데 제안 일평균은 12M ÷ 31 = 387,097(포화 아님)
DOWN = {"cost": [0, 1e6, 2e6], "mean": [3, 2, 1]}
CURVES = {"A": DOWN, "B": DOWN, "C": {"cost": [0, 1e6, 2e6], "mean": [1, 2, 1.5]}}
# 작년 10월(LY_M)에만 자사 프로모션 — 올해 M-1 · 대상 달에는 없다. 타사 프로모션은 보지 않는다
PROMOS = [{"title": "가을 세일", "start_date": "2025-10-05", "end_date": "2025-10-12", "promotion_type": "자사"},
          {"title": "경쟁사 세일", "start_date": "2026-09-01", "end_date": "2026-09-30", "promotion_type": "타사"}]


def bt():
    sys.path.insert(0, ASSETS)
    import backtest
    return backtest


def test_report_puts_fixed_media_last_and_marks_changes_with_arrows():
    b = bt()
    import report_html
    j = b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), CURVES, [])
    page = report_html.render(BRAND, "광고비", "매출", [j], [])
    # 매체마다 섹션이 따로 있고, 정액제는 맨 아래
    names = [x.split("</h3>", 1)[0] for x in page.split("<div class='m-head'><h3>")[1:]]
    assert sorted(names) == ["A", "B", "BRS", "C", "D"] and names[-1] == "BRS"
    # M-1 대비 변화: A 50M → 40M(−10M, −20.0%), BRS 5M → 7M(+2M, +40.0%)
    assert "<span class='down'>▼₩10,000,000</span> (<span class='down'>▼20.0%</span>)" in page
    assert "<span class='up'>▲₩2,000,000</span> (<span class='up'>▲40.0%</span>)" in page
    # 매체 이름 줄에는 판정 뱃지를 두지 않는다. 정액제는 판정 불가
    assert "<div class='m-head'><h3>A</h3></div>" in page and "상위 2" not in page
    assert '<span class="tag na">판정 불가</span> 정액제 매체라' in page[page.index("<h3>BRS</h3>"):]
    # 비중 변화: A 50.0% → 40.0%(▼10.0%p), BRS 5.0% → 7.0%(▲2.0%p)
    assert "50.0% → 40.0% (<span class='down'>▼10.0%p</span>)" in page and "<th class='num'>비중 변화</th>" in page
    assert "5.0% → 7.0% (<span class='up'>▲2.0%p</span>)" in page
    a = page[page.index("<h3>A</h3>"):page.index("<h3>B</h3>")]
    # A의 기준 1: 효율 2.0 · 2.0 · 2.6으로 개선인데 −20%p — 판정 이유가 그 섹션 안에 적힌다
    assert "기준 1 · 효율 추세와 예산 방향 <span class=\"tag flag\">기준 초과</span>" in a
    sat = "효율 곡선을 보면 이 매체는 예산을 늘릴수록 평균 효율이 처음부터 떨어집니다. 제안한 하루 평균 ₩1,290,323도 포화 구간이라 줄인 것이 설명됩니다."
    # 기준 칸 안에서 판정 이유와, 포화 · 프로모션으로 설명되는지를 함께 적는다. 포화면 효율 곡선 그림을 붙인다
    assert ("<ul><li>추세: 개선</li><li>개선 중인데 총예산 증감률보다 5%p 넘게 낮게 잡았습니다.</li></ul>"
            f"<div class='reasons explained'><b>데이터로 설명됨</b> {sat}<svg class='chart'") in a
    # 곡선(DOWN)의 정점은 하루 0원, 제안 하루 평균 40M ÷ 31일, M-1 하루 평균 50M ÷ 30일(2026년 9월)
    assert "<title>평균 효율 정점: 하루 ₩0, 효율 3.00</title>" in a and "제안 하루 평균 ₩1,290,323</text>" in a
    assert "M-1 하루 평균 ₩1,666,667</text>" in a
    # 기준 2: 과거 11개월 차이가 모두 0이라 20.0%p는 과거 최댓값을 넘는다(기준선 30%p보다는 작다). 같은 곡선은 다시 그리지 않는다
    assert ("<li>총예산 증감률과의 차이 20.0%p가 과거 최댓값 0.0%p를 넘었습니다.</li></ul>"
            f"<div class='reasons explained'><b>데이터로 설명됨</b> {sat}<div class='sub'>효율 곡선 그림은 앞 칸에 있습니다.</div></div>") in a
    assert a.count("aria-label='효율 곡선과 제안 하루 평균'") == 1
    # 기준 3 막대: 묶음마다 무엇과 무엇을 견준 증감률인지 적는다. 작년 A 집행 · 총예산 · 효율 모두 0%, 예산안 A −20%, 총예산 0%
    assert "<title>올해: 2026년 9월 실집행 → 2026년 10월 예산안 · 이 매체 예산 -20.0%</title>" in a
    assert ">전년 동월: 2025년 9월 실집행 → 2025년 10월 실집행</text>" in a and "<title>전년 동월: 2025년 9월 실집행 → 2025년 10월 실집행 · 이 매체 효율 0.0%</title>" in a
    assert "<li>이번 제안" not in page   # 증감률은 매체 머리의 숫자 표에 있다
    # 기준 1 그림: 2026-07 · 08 · 09 효율 2.00 · 2.00 · 2.60, 보합 범위는 평균 2.0의 ±10%(1.80 ~ 2.20)
    assert "<title>보합 범위: 1.80 ~ 2.20</title>" in a and "<title>2026년 9월 효율 2.60</title>" in a
    # M-1에 없던 D는 효율이 없어 그림 대신 값을 글로 적는다
    d = page[page.index("<h3>D</h3>"):page.index("<h3>BRS</h3>")]
    assert "보합 범위" not in d and "<li>효율: 2026년 7월 – → 2026년 8월 – → 2026년 9월 –</li>" in d
    # 기준 칸과 따로 떨어진 이유 카드는 없다
    assert "class='reasons" not in page[page.index("<h3>BRS</h3>"):] and "기준 초과 ·" not in page
    assert "상대 -" not in a and "참작:" not in a   # 이유는 상대 변화 대신 두 증감률을 문장으로 적는다


def test_one_month_is_open_and_several_months_start_folded():
    b = bt()
    import report_html
    one = report_html.render(BRAND, "광고비", "매출", [b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), CURVES, [])], [])
    assert one.count("<details class='card month' open>") == 1
    two = report_html.render(BRAND, "광고비", "매출", [b.judge_month(t, guide_plan(PROPOSAL), guide_data(), CURVES, [])
                                                    for t in ("2026-09", "2026-10")], [])
    # 달이 여럿이면 모두 접힌 채로 시작하고, 접힌 제목에도 M-1 실집행과 총예산이 보인다
    assert two.count("<details class='card month'>") == 2 and "<details class='card month' open>" not in two
    # M-1 실집행 100M(2026년 9월 비용 합) → 총예산 100M(계획의 target_budget), 변화 0
    assert ("<summary class='card-head'><h2>2026년 10월 예산안</h2><div class='totals'>"
            "<div><span>M-1(2026년 9월) 실집행</span><b>₩100,000,000</b></div>"
            "<div><span>2026년 10월 총예산</span><b>₩100,000,000</b></div>"
            "<div><span>M-1 대비 변화</span><b>₩0 (0.0%)</b></div></div></summary>") in two
    # 예측 vs 실제는 달 안에서 따로 접힌다
    assert two.count("<details class='ref'><summary>참고: 예측 vs 실제</summary>") == 2


def test_swing_chart_bands_match_the_verdict_lines():
    b = bt()
    import report_html
    data, x = swing_data()
    prop = {"X": (x * 1.35, 0), "Y": (100e6 - x * 1.35 - 2.5e6, 0), "Z": (2.5e6, 0)}
    j = b.judge_month("2026-10", guide_plan(prop), data, {}, [])
    c2 = next(i for i in j["media"] if i["media"] == "X")["c2"]
    # 과거 값은 달 순서대로 11개(2025-11 ~ 2026-09의 전월 대비 증감 절댓값)
    assert [m for m, _ in c2["history"]] == months("2025-11", 11)
    assert [round(v, 9) for _, v in c2["history"]] == [.05, .05, .05, .05, .05, .10, .10, .10, .20, .40, .50]
    page = report_html.render(BRAND, "광고비", "매출", [j], [])
    sec = page[page.index("<h3>X</h3>"):]
    sec = sec[:sec.index("class='medium")]
    # 중앙값 10% · P90 40% · 최댓값 50%: 정상은 max(중앙값, 15%)까지, 기준 초과는 min(max(P90, 30%), 최댓값)부터
    assert "<title>정상: 0.0%p ~ 15.0%p</title>" in sec and "<title>주의: 15.0%p ~ 40.0%p</title>" in sec
    assert "<title>기준 초과: 40.0%p 초과</title>" in sec   # 기준 초과에는 상한이 없다
    assert "이번 제안 35.0%p" in sec and "중앙값 10.0%p" in sec and "최댓값 50.0%p</text>" in sec
    c2 = sec[sec.index("기준 2 · 과거 변동폭"):sec.index("기준 3 · 전년 동월 흐름")]
    assert c2.count("<circle") == 11 and "범위 밖" not in sec   # 과거 값마다 점 하나


def test_a_far_away_maximum_is_drawn_outside_the_axis():
    b = bt()
    import report_html
    data, x = swing_data()
    data["X"]["2026-09"] = [data["X"]["2026-09"][0] * 10, 0]   # 마지막 달 10배(+900%) — 다른 값과 동떨어진 최댓값
    data["Y"]["2026-09"] = [98e6 - data["X"]["2026-09"][0], 0]
    xb = data["X"]["2026-09"][0]
    prop = {"X": (xb * 1.2, 0), "Y": (100e6 - xb * 1.2 - 2.5e6, 0), "Z": (2.5e6, 0)}
    j = b.judge_month("2026-10", guide_plan(prop), data, {}, [])
    page = report_html.render(BRAND, "광고비", "매출", [j], [])
    sec = page[page.index("<h3>X</h3>"):]
    assert "(범위 밖 →)" in sec[:sec.index("class='medium")]


def test_guideline_verdicts_and_reasons():
    b = bt()
    j = b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), CURVES, b.own_promotions(json.dumps(PROMOS)))
    rows = {i["media"]: i for i in j["media"]}
    v = {m: tuple(rows[m][k]["verdict"] for k in ("c1", "c2", "c3")) for m in "ABCD"}
    # A: 개선인데 −20%p → 기준 1 기준 초과. 과거 12개월 상대 변화가 모두 0(최댓값 0)이라 0.2는 기준 2 기준 초과. 작년 흐름은 같은 방향(0)
    assert v["A"] == ("기준 초과", "기준 초과", "정상")
    # B: 악화인데 +20%p → 기준 초과 · 기준 초과. 작년 상대 변화가 0이라 방향이 없어 기준 3은 정상
    assert v["B"] == ("기준 초과", "기준 초과", "정상")
    # C: 보합이라 기준 1은 정상(방향을 따지지 않는다). 작년 효율 +50%인데 −20%p(−10%p 초과)라 기준 3 기준 초과
    assert v["C"] == ("정상", "기준 초과", "기준 초과")
    # D: M-1에 없던 매체를 새로 켰다
    assert v["D"] == ("판정 불가", "기준 초과", "판정 불가") and rows["D"]["c2"]["kind"] == "new"
    assert abs(rows["A"]["relative"] + 0.2) < 1e-9

    why = {m: [t for _, _, t in rows[m]["reasons"]] for m in "ABCD"}
    # 40M ÷ 31일 = 1,290,323. 타사 프로모션은 M-1 프로모션으로 치지 않는다
    assert why["A"][0] == "효율이 좋아지고 있습니다(2026년 7월 2.00 → 2026년 9월 2.60). 예산안은 이 매체를 20.0% 줄였습니다. 총예산은 M-1과 같습니다. 효율 곡선을 보면 이 매체는 예산을 늘릴수록 평균 효율이 처음부터 떨어집니다. 제안한 하루 평균 ₩1,290,323도 포화 구간이라 줄인 것이 설명됩니다."
    assert rows["A"]["explained"]
    # B도 곡선은 포화지만 늘린 매체라 포화로 설명되지 않는다
    assert all(t.endswith("데이터(포화 · 프로모션)로는 설명되지 않습니다.") for t in why["B"]) and not rows["B"]["explained"]
    assert "효율 곡선상 평균 효율은 하루 ₩1,000,000에서 가장 높은데, 제안한 하루 평균 ₩387,097은 그보다 적어 포화 구간이 아닙니다." in why["C"][0]
    assert why["C"][1].endswith("프로모션 시기가 전년 동월과 달라 그때와 다르게 움직일 수 있습니다.")
    assert not rows["C"]["explained"]   # 기준 3은 설명되지만 기준 2가 남는다
    assert why["D"] == ["M-1에 쓰지 않은 매체에 ₩5,000,000을 새로 배정했습니다. 데이터(포화 · 프로모션)로는 설명되지 않습니다."]

    # 정액제 BRS는 판정하지 않고, 늘어난 비중을 가장 많이 내준 매체(A 50% → 40%)를 적는다
    assert rows["BRS"]["fixed"] and "c1" not in rows["BRS"] and rows["BRS"]["source"] == "A"
    # 재배분: |40−50| + |36−30| + |12−15| + |7−5| + |5−0| = 26%p ÷ 2 = 13%. 과거 12개월은 0이라 기준 초과
    assert abs(j["realloc"]["value"] - 0.13) < 1e-9 and j["realloc"]["risk"]
    # 총합 효율: M-1 270M ÷ 100M = 2.70, 모델 264M ÷ 100M = 2.64(내려감) — 시즌 주의가 아니다
    assert not j["season"]["caution"]

    t = b.tally([j])
    assert (t["rows"], t["risk"], t["explained"]) == (4, 4, 1)
    assert [i["media"] for _, i in t["top2_unexplained"]] == ["B"]   # M-1 상위 2개는 A(50M) · B(30M)


def test_missing_curves_or_promotions_are_never_counted_as_explained():
    b = bt()
    rows = {i["media"]: i for i in b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), None, None)["media"]}
    assert not rows["A"]["explained"] and "효율 곡선을 받지 못해 포화인지 확인하지 못했습니다." in rows["A"]["reasons"][0][2]
    assert "프로모션 일정을 확인하지 못했습니다." in rows["C"]["reasons"][1][2]


def test_model_efficiency_rising_against_a_seasonal_drop_is_a_caution():
    b = bt()
    # 작년 10월 A 성과 40M → 총합 효율 2025-09 270M ÷ 100M = 2.70 → 2025-10 225M ÷ 100M = 2.25(−16.7%).
    # 모델 기대 효율 (110 + 90 + 24 + 60 + 10)M ÷ 100M = 2.94는 M-1 2.70보다 높다
    j = b.judge_month("2026-10", guide_plan({**PROPOSAL, "A": (40e6, 110e6)}), guide_data(ly_a_outcome=40e6), CURVES, [])
    assert j["season"]["caution"]
    # 같은 시즌 하락이어도 모델 기대 효율(2.64)이 M-1(2.70)보다 낮으면 주의가 아니다
    assert not b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(ly_a_outcome=40e6), CURVES, [])["season"]["caution"]


def test_improving_needs_the_base_month_above_three_months_ago():
    b = bt()
    # B 효율 3.0 → 1.0 → 2.5: M-1이 직전 2개월 평균(2.0)보다 25% 높지만 M-3(3.0)보다 낮다 — 개선이 아니라 보합
    data = guide_data()
    data["B"].update({"2026-07": [30e6, 90e6], "2026-08": [30e6, 30e6], "2026-09": [30e6, 75e6]})
    rows = {i["media"]: i for i in b.judge_month("2026-10", guide_plan(PROPOSAL), data, CURVES, [])["media"]}
    assert (rows["B"]["c1"]["trend"], rows["B"]["c1"]["verdict"]) == ("보합", "정상")


def test_trend_direction_decides_caution_and_normal():
    b = bt()
    # 총예산 100M → 100M이라 상대 변화 = 매체 증감률. A는 개선, B는 악화
    def verdict(media, cost):
        rows = {i["media"]: i for i in b.judge_month("2026-10", guide_plan({**PROPOSAL, media: (cost, 0)}), guide_data(), CURVES, [])["media"]}
        return rows[media]["c1"]["verdict"]
    # 맞는 방향(개선에 증액 · 악화에 감액)은 5%p 이내여도 정상
    assert verdict("A", 51.5e6) == "정상" and verdict("B", 29.1e6) == "정상"
    # 반대 방향이지만 5%p 이내면 주의, 넘으면 기준 초과
    assert verdict("A", 48.5e6) == "주의" and verdict("B", 30.9e6) == "주의"
    assert verdict("A", 47e6) == "기준 초과" and verdict("B", 33e6) == "기준 초과"


def test_an_unexplained_medium_says_why_the_plan_moved_it():
    b = bt()
    import report_html
    j = b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), CURVES, [])
    rows = {i["media"]: i for i in j["media"]}
    # 1원을 더 쓸 때 늘어나는 성과 = (하루 비용 × 평균 효율)의 구간 기울기. DOWN: 0 → 1M 구간 2.0, 1M → 2M 구간 0.0.
    # C(평균 1 · 2 · 1.5): 0 → 1M 구간 2.0. M-1(2026년 9월, 30일) 하루 평균 A 1,666,667 → 0.00, B 1,000,000 → 2.00, C 500,000 → 2.00
    assert rows["B"]["plan_why"]["bars"] == [("B", 2.0), ("C", 2.0), ("A", 0.0)]
    # B는 악화 중에 늘려 기준 1을 벗어났고 설명되지 않는다 — 곡선이 최근 흐름을 약하게만 본다는 단서를 붙인다.
    # 제안 하루 평균 36M ÷ 31일 = 1,161,290은 1M → 2M 구간이라 0.00
    assert rows["B"]["plan_why"]["text"] == (
        "예산 증가에 대한 성과 효율이 가장 좋은 매체로 예산을 재분배합니다. "
        "효율 곡선으로 보면 M-1 하루 평균 ₩1,000,000에서 이 매체에 1원을 더 쓰면 성과가 2.00 늘어, 효율 곡선이 있는 매체 3개 중 가장 많습니다. "
        "예산안대로 하루 평균 ₩1,161,290을 쓰면 이 값은 0.00으로 줄어듭니다. "
        "다만 효율 곡선은 M-1 ~ M-4와 전년 동월의 실적 데이터를 학습합니다. 최근 데이터일수록 가중치를 높이지만 그 차이가 크지 않아, "
        "최근 3개월 동안 효율이 나빠진 흐름은 약하게만 반영됩니다.")
    # C는 기준 1이 정상이라 단서가 없고, 제안 하루 평균 387,097도 같은 구간(2.00)이라 바뀐 값을 적지 않는다
    assert rows["C"]["plan_why"]["text"].endswith("효율 곡선이 있는 매체 3개 중 가장 많습니다.")
    # A는 모든 기준 초과가 포화로 설명되고, D는 효율 곡선이 없어 이유를 적지 않는다
    assert "plan_why" not in rows["A"] and rows["D"]["plan_why"] is None
    assert {r["media"] for r in b.facts([j], [])["risks"] if "plan_why" in r} == {"B", "C"}
    page = report_html.render(BRAND, "광고비", "매출", [j], [])
    sec = {m: page[page.index(f"<h3>{m}</h3>"):] for m in "AB"}
    # 설명되지 않는 칸은 이름표만, 포화를 확인한 B는 확인 결과를 붙인다(늘린 매체라 포화로 설명되지 않는다)
    assert "<div class='reasons'><b>과거 데이터로 설명되지 않음</b></div>" in sec["B"] and "근거를 찾지 못했습니다" not in page
    assert "예산안이 이렇게 배분한 이유" in sec["B"][:sec["B"].index("<h3>C</h3>")]
    assert "<title>예산안 하루 평균 지출에서 · B 0.00</title>" in sec["B"]
    assert "예산안이 이렇게 배분한 이유" not in sec["A"][:sec["A"].index("<h3>B</h3>")]


def test_particles_follow_the_last_sound_of_a_number():
    b = bt()
    # ₩ 금액은 「원」으로 읽으므로 늘 받침 뒤 조사(을 · 은 · 으로)
    assert [b.josa(t, "을") for t in ("₩1,161,290", "₩257,282", "₩1,002")] == ["₩1,161,290을", "₩257,282을", "₩1,002을"]
    assert b.josa("₩103,729", "은") == "₩103,729은" and b.josa("₩1,001", "으로") == "₩1,001으로"
    # 단위 없는 숫자는 마지막 숫자 소리: 받침 없음 · ㄹ 받침 뒤 으로는 로
    assert [b.josa(t, "으로") for t in ("5.43", "9.04", "5.97", "0.00")] == ["5.43으로", "9.04로", "5.97로", "0.00으로"]


def test_review_edge_cases_in_reasons():
    b = bt()
    import report_html
    # 효율 곡선이 이 매체(B) 하나뿐이면 순위를 말하지 않는다. 0 → 1M 구간 기울기 2.0
    j = b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), {"B": DOWN}, [])
    rows = {i["media"]: i for i in j["media"]}
    assert rows["B"]["plan_why"]["lines"][0].endswith("이 매체에 1원을 더 쓰면 성과가 2.00 늘습니다.")
    # 총성과가 줄어드는 구간(DOWN의 1M → 2M에서 기울기 0, 아래 곡선은 음수)이면 「늘어」라고 쓰지 않는다.
    # 평균 3 · 1 · 0.2: 하루 비용 × 평균 = 0 · 1M · 0.4M → 1M → 2M 구간 기울기 −0.6
    falling = {"cost": [0, 1e6, 2e6], "mean": [3, 1, 0.2]}
    data = guide_data()
    data["B"]["2026-09"] = [45e6, 90e6]   # M-1 하루 평균 1.5M → 1M → 2M 구간
    j = b.judge_month("2026-10", guide_plan({**PROPOSAL, "B": (50e6, 90e6)}), data, {**CURVES, "B": falling}, [])
    why = next(i for i in j["media"] if i["media"] == "B")["plan_why"]["lines"][0]
    assert "성과가 0.60 오히려 줄어," in why and "-0.60" not in why
    # M-1에 쓰지 않은 D는 올해 증감률이 없어 기준 3이 판정 불가 — 전년 동월 집행이 없다고 쓰지 않는다
    data = guide_data()
    data["D"] = {"2025-09": [10e6, 20e6], "2025-10": [10e6, 20e6]}
    page = report_html.render(BRAND, "광고비", "매출", [b.judge_month("2026-10", guide_plan(PROPOSAL), data, CURVES, [])], [])
    d = page[page.index("<h3>D</h3>"):page.index("<h3>BRS</h3>")]
    assert "M-1에 집행이 없어 올해 증감률을 구할 수 없습니다." in d and "전년 동월(M-13 → M-12)에 집행이 없거나" not in d
    assert "정액제 매체 BRS(판정 불가)" in page
    # 기준 1 그림의 보합 범위 밖이어도 M-3보다 높지 않으면 보합 — 그 까닭을 적는다. B 효율 2.0 · 0.5 · 1.5
    data = guide_data()
    data["B"].update({"2026-07": [30e6, 60e6], "2026-08": [30e6, 15e6], "2026-09": [30e6, 45e6]})
    page = report_html.render(BRAND, "광고비", "매출", [b.judge_month("2026-10", guide_plan(PROPOSAL), data, CURVES, [])], [])
    assert "M-1이 보합 범위 밖이지만 M-3(2.00)보다 높지 않아 보합입니다." in page


def swing_data():
    """X의 2025-10 → 2026-09 월간 증감(11개): ±5% 다섯 번, ±10% 세 번, +20%, −40%, +50%. 합계는 매달 100M이라 상대 변화 = 증감률.
    절댓값 중앙값 10%, P90(정렬 11개의 9번째 · 0부터) 40%, 최댓값 50%. M-1 X = 49,150,364.
    Z: 2M(비중 2%) 고정, 효율 2.0 · 2.0 · 1.0(2026-07~09)으로 악화."""
    steps = [.05, -.05, .05, -.05, .05, .10, -.10, .10, .20, -.40, .50]
    x, data = 40e6, {"X": {}, "Y": {}, "Z": {}}
    for k, mo in enumerate(months("2025-10", 12)):
        if k:
            x *= 1 + steps[k - 1]
        data["X"][mo], data["Y"][mo] = [x, 2 * x], [98e6 - x, 98e6 - x]
        data["Z"][mo] = [2e6, {"2026-07": 4e6, "2026-08": 4e6}.get(mo, 2e6)]
    return data, x


def test_swing_bands_follow_the_advertisers_own_history():
    b = bt()
    data, x = swing_data()
    seen = {}
    for r in (0.12, 0.35, 0.45):
        prop = {"X": (x * (1 + r), 0), "Y": (100e6 - x * (1 + r) - 2.5e6, 0), "Z": (2.5e6, 0)}
        rows = {i["media"]: i for i in b.judge_month("2026-10", guide_plan(prop), data, {}, [])["media"]}
        seen[r] = rows["X"]["c2"]["verdict"]
        if r == 0.12:
            z = rows["Z"]
    # 15% 이내 정상 · P90(40%) 이하는 30%를 넘어도 주의 · P90을 넘으면 기준 초과
    assert seen == {0.12: "정상", 0.35: "주의", 0.45: "기준 초과"}
    assert abs(z["c2"]["p90"] - 0) < 1e-9 and z["c2"]["verdict"] == "주의" and z["c2"]["kind"] == "small"
    # Z: 악화인데 +25%p라 원래 기준 1 기준 초과지만, M-1 비중 2%라 참고로만 두고 기준 초과 줄로 세지 않는다
    assert (z["c1"]["verdict"], z["c1"]["raw"]) == ("참고", "기준 초과") and not z["risk"]


def test_p90_takes_the_rounded_position():
    b = bt()
    assert b.p90([.05] * 5 + [.10] * 3 + [.20, .40, .50]) == .40   # 11개: round(9.0) = 9번째
    assert b.p90([1, 2, 3, 4, 5, 6]) == 6   # 6개: round(4.5) = 5번째(0.5는 올림)


def test_a_failed_month_is_listed_and_the_rest_are_judged(tmp_path):
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-08-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10"))
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "b"}, plan("2026-09", status="failed"))
    extras(tmp, 4, "p-2026-10")
    out = run(tmp, "build_report.py", "--months", "2026-09,2026-10", "--out", os.path.join(tmp, "r.html"))
    assert out["facts"]["months"] == ["2026-10"]
    assert out["facts"]["failed"] == [{"target_month": "2026-09", "error": "학습 데이터 부족"}]


def test_a_medium_with_no_outcome_in_a_past_month_does_not_crash(tmp_path):
    # 검색의 2026-07 매출과 쿠팡의 작년 9월 매출이 0이면 효율이 0이다 — 추세 · 작년 효율 흐름을 0으로 나누다 죽지 않는다
    tmp = str(tmp_path)
    env = envelope()
    for row in env["rows"]:
        if (row["media"], row["month"]) in (("검색", "2026-07"), ("쿠팡", "2025-09")):
            row["매출"] = 0
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), env)
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10"))
    extras(tmp, 3, "p-2026-10")
    out = run(tmp, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp, "r.html"))
    assert out["facts"]["months"] == ["2026-10"]


def test_a_saved_error_for_another_range_does_not_block_a_new_call(tmp_path):
    # 앞 범위의 조회가 오류였어도 대상 달을 덮지 못하면 다시 부르게 한다(missing). 덮는 범위의 오류는 errors 로 알린다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2024-12-01", "2026-10-31"), "Error: upstream timeout")
    (call,) = run(tmp, "prepare.py", "--months", "2025-03")["missing"]
    assert call["start_date"] == "2024-02-01"
    assert run(tmp, "prepare.py", "--months", "2026-10")["errors"][0]["response"].startswith("Error: upstream timeout")
    assert run(tmp, "build_report.py", "--months", "2026-10")["errors"][0]["response"].startswith("Error: upstream timeout")


def test_a_plan_lookup_error_is_reported_instead_of_missing(tmp_path):
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, "Error: media-mix is not enabled for this brand")
    out = run(tmp, "build_report.py", "--months", "2026-10")
    assert out["missing_plans"] == ["2026-10"]
    assert out["errors"] == [{"call": "get_media_mix_plan", "plan_id": "a",
                              "response": "Error: media-mix is not enabled for this brand"}]


def test_a_plan_without_backtest_is_not_used(tmp_path):
    # backtest 없이 시작한 계획(오늘 기준 예산안)은 같은 달 · 지표여도 점검 결과로 쓰지 않는다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10", backtest=False))
    assert run(tmp, "build_report.py", "--months", "2026-10")["missing_plans"] == ["2026-10"]


def test_a_plan_without_remainder_fill_is_not_used(tmp_path):
    # 잔여 예산 채우기를 끈 계획은 baseline 합계가 총예산보다 작을 수 있다 — 채운 계획만 결과로 쓴다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, {**plan("2026-10"), "fill_remainder": False})
    assert run(tmp, "build_report.py", "--months", "2026-10")["missing_plans"] == ["2026-10"]
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "b"}, {**plan("2026-10"), "fill_remainder": True})
    extras(tmp, 4, "p-2026-10")
    assert run(tmp, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp, "r.html"))["out"]


def test_a_plan_with_excluded_media_is_not_used(tmp_path):
    # 매체를 빼고 만든 계획은 같은 달 · 지표여도 쓰지 않는다(뺀 매체가 −100%로 판정된다)
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    p = plan("2026-10")
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "b"}, {**p, "request": {**p["request"], "excluded_media": ["메타"]}})
    assert run(tmp, "build_report.py", "--months", "2026-10")["missing_plans"] == ["2026-10"]


def test_a_plan_of_the_remaining_days_of_a_month_is_not_used(tmp_path):
    # 달 중간에서 남은 날만 다시 나눈 계획은 backtest 로 시작했어도 한 달의 예산안이 아니다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    p = plan("2026-10")
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "b"}, {**p, "request": {**p["request"], "as_of_date": "2026-10-17"}})
    assert run(tmp, "build_report.py", "--months", "2026-10")["missing_plans"] == ["2026-10"]


def test_a_plan_with_the_same_budget_wins_but_another_budget_is_not_lost(tmp_path):
    # 총예산이 같은 계획을 먼저 쓴다. 그 달 실적이 다시 받은 응답에서 1원 달라져도 계획을 버리지 않는다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    p = plan("2026-10")
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, p)
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "b"}, {**p, "request": {**p["request"], "target_budget": 50_000_000}})
    extras(tmp, 4, "p-2026-10")
    out = run(tmp, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp, "r.html"))
    assert out["facts"]["months"] == ["2026-10"]
    assert "₩37,690,909" in open(out["out"], encoding="utf-8").read()   # 총예산이 같은 계획(a)을 골랐다
    tmp2 = str(tmp_path / "other")
    save(tmp2, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    save(tmp2, 2, "get_media_mix_plan", {"plan_id": "b"}, {**p, "request": {**p["request"], "target_budget": 37_690_910}})
    extras(tmp2, 3, "p-2026-10")
    assert run(tmp2, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp2, "r.html"))["facts"]["months"] == ["2026-10"]


def test_a_result_beats_a_later_failure_of_the_same_month(tmp_path):
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10"))
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "b"}, {**plan("2026-10", status="failed"), "plan_id": "p-other"})
    extras(tmp, 4, "p-2026-10")
    out = run(tmp, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp, "r.html"))
    assert out["facts"]["months"] == ["2026-10"] and out["facts"]["failed"] == []


def test_a_failed_later_change_keeps_the_earlier_result(tmp_path):
    # 판 1(피드백 반영)만 실패하면 판 0 결과가 summary에 남아 있다 — 계산하지 못한 달이 아니다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10", status="failed", number=1))
    extras(tmp, 3, "p-2026-10")
    out = run(tmp, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp, "r.html"))
    assert out["facts"]["months"] == ["2026-10"] and out["facts"]["failed"] == []


def test_skipped_months_are_listed_in_the_report(tmp_path):
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-08-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10"))
    extras(tmp, 10, "p-2026-10")
    out = run(tmp, "build_report.py", "--months", "2026-10", "--skipped", "2026-08=계산이 30분 안에 끝나지 않음",
              "--out", os.path.join(tmp, "r.html"))
    assert out["facts"]["failed"] == [{"target_month": "2026-08", "error": "계산이 30분 안에 끝나지 않음"}]
    assert "계산이 30분 안에 끝나지 않음" in open(out["out"], encoding="utf-8").read()
    # --months 에도 있는 달은 그쪽 결과를 쓰고 --skipped 는 무시한다(사유 없는 실패와 비교하다 죽지 않는다).
    # 계산이 실패한 달과 다른 --skipped 달은 달 순서로 함께 싣는다
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "c"}, {**plan("2026-09", status="canceled"),
                                                       "latest_revision": {"number": 0, "status": "canceled", "error": None}})
    out = run(tmp, "build_report.py", "--months", "2026-09,2026-10", "--skipped", "2026-09=x", "--skipped", "2026-08=y",
              "--out", os.path.join(tmp, "r2.html"))
    assert out["facts"]["failed"] == [{"target_month": "2026-08", "error": "y"}, {"target_month": "2026-09", "error": None}]
    # 모든 달을 뺐으면 보고서 없이 사유만 낸다(빈 --months 로 죽지 않는다)
    out = run(tmp, "build_report.py", "--months", "", "--skipped", "2026-10=시작하지 못함")
    assert out["out"] is None and out["facts"]["failed"] == [{"target_month": "2026-10", "error": "시작하지 못함"}]


def test_only_errors_of_plans_not_fetched_successfully_again_remain(tmp_path):
    # 계획 a 는 오류 뒤 다시 불러 결과를 받았고, 계획 b 는 오류만 남았다 — b 의 오류만 plan_id 와 함께 낸다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-08-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, "Error: upstream timeout")
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "b"}, "Error: plan not found")
    save(tmp, 4, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10"))
    out = run(tmp, "build_report.py", "--months", "2026-09,2026-10")
    assert out == {"missing_plans": ["2026-09"],
                   "errors": [{"call": "get_media_mix_plan", "plan_id": "b", "response": "Error: plan not found"}]}


def test_a_change_that_rounds_to_zero_has_no_minus_sign():
    backtest = bt()
    assert backtest.fmt_pct(-0.0004) == "0.0%"
    assert backtest.fmt_pct(0.0004) == "0.0%"
    assert backtest.fmt_pct(-0.0006) == "-0.1%"


def test_last_year_flat_is_not_the_opposite_direction():
    b = bt()
    # 작년 C 집행 · 합계 모두 그대로(상대 0) — 올해 +21%p는 "방향이 반대"가 아니다. 작년 효율 흐름은 0이라 기준 초과도 아니다
    data = guide_data()
    data["C"]["2025-10"] = [15e6, 30e6]
    prop = {**PROPOSAL, "C": (18.15e6, 36e6), "D": (1.85e6, 4e6)}   # C 15M → 18.15M = +21%
    rows = {i["media"]: i for i in b.judge_month("2026-10", guide_plan(prop), data, CURVES, [])["media"]}
    assert rows["C"]["c3"]["verdict"] == "정상"


def test_missing_promotions_are_mentioned_only_where_a_promotion_could_explain():
    b = bt()
    rows = {i["media"]: i for i in b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), CURVES, None)["media"]}
    # B는 악화인데 늘렸다 — 프로모션으로 참작할 수 없는 경우라 "확인하지 못함"을 붙이지 않는다
    assert rows["B"]["reasons"][0][2] == ("효율이 나빠지고 있습니다(2026년 7월 3.00 → 2026년 9월 2.00). 예산안은 이 매체를 20.0% 늘렸습니다. "
                                          "총예산은 M-1과 같습니다. 데이터(포화 · 프로모션)로는 설명되지 않습니다.")


def test_tool_errors_that_were_not_saved_can_be_skipped(tmp_path):
    # 프로모션 · 효율 곡선이 오류로 끝나 저장되지 않았으면 플래그로 건너뛰고 "확인하지 못함"으로 판정한다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10"))
    out = run(tmp, "build_report.py", "--months", "2026-10", "--no-promotions", "--no-curves", "--out", os.path.join(tmp, "r.html"))
    assert out["facts"]["months"] == ["2026-10"]
    page = open(out["out"], encoding="utf-8").read()
    assert "프로모션: 일정을 확인하지 못했습니다." in page and "효율 곡선을 받지 못해 포화인지 확인하지 못했습니다." in page


def test_skipping_curves_keeps_the_ones_that_were_saved(tmp_path):
    # 2026-09 곡선만 오류로 끝나 --no-curves 를 붙였다 — 받은 2026-10 곡선은 그대로 쓴다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-08-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10"))
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "b"}, plan("2026-09"))
    extras(tmp, 4, "p-2026-10")
    out = run(tmp, "build_report.py", "--months", "2026-09,2026-10", "--no-curves", "--out", os.path.join(tmp, "r.html"))
    reasons = {(r["target_month"], r["media"]): " ".join(r["reasons"]) for r in out["facts"]["risks"]}
    # 검색은 두 달 모두 줄여서 기준 초과다. 받은 곡선({})에는 매체가 없고, 받지 못한 달은 받지 못했다고 적는다
    assert "효율 곡선이 없어 포화인지 확인하지 못했습니다." in reasons[("2026-10", "검색")]
    assert "효율 곡선을 받지 못해 포화인지 확인하지 못했습니다." in reasons[("2026-09", "검색")]


def test_fixed_media_and_promotion_without_a_type():
    b = bt()
    # 유형이 빈 프로모션은 자사로 본다 — M-1(2026-09) 프로모션이라 A의 기준 1 개선은 일회성으로 참작한다
    promos = b.own_promotions(json.dumps([{"title": "추석 세일", "start_date": "2026-09-10", "end_date": "2026-09-20"}]))
    plan = guide_plan({**PROPOSAL, "BRS": (4e6, 40e6), "D": (8e6, 10e6)})   # BRS 5M → 4M(비중 5% → 4%)
    rows = {i["media"]: i for i in b.judge_month("2026-10", plan, guide_data(), CURVES, promos)["media"]}
    assert rows["A"]["reasons"][0][2] == "효율이 좋아지고 있습니다(2026년 7월 2.00 → 2026년 9월 2.60). 예산안은 이 매체를 20.0% 줄였습니다. 총예산은 M-1과 같습니다. M-1에 자사 프로모션 「추석 세일」 기간이 있어 효율 개선이 일회성일 수 있습니다."
    # 정액제 비중이 줄었으면 "늘어난 비중을 내준 매체"가 없다
    assert rows["BRS"]["source"] is None
    # 네이버 브랜드검색은 표기가 달라도 정액제다. 비슷한 이름은 아니다
    assert b.is_fixed("NAVER_BRS", {}) and b.is_fixed("네이버 브랜드검색", {}) and not b.is_fixed("BRSX", {})
    assert not b.is_fixed("카카오 브랜드검색", {}) and b.is_fixed("META", {"fixed_media": ["META"]})


def test_a_medium_turned_off_is_a_risk():
    b = bt()
    rows = {i["media"]: i for i in b.judge_month("2026-10", guide_plan({**PROPOSAL, "C": (0, 0), "D": (17e6, 30e6)}),
                                                    guide_data(), CURVES, [])["media"]}
    assert rows["C"]["c2"] == {"verdict": "기준 초과", "kind": "off"}
    assert rows["C"]["reasons"][0][2] == "M-1에 ₩15,000,000을 쓴 매체를 0원으로 껐습니다. 데이터(포화 · 프로모션)로는 설명되지 않습니다."


def test_swing_reason_names_the_line_that_was_crossed():
    b = bt()
    data, x = swing_data()
    # P90 40%보다 크고 최댓값 50%보다는 작은 +45%p — 넘은 것은 P90 · 30% 중 큰 값(40%)이지 최댓값이 아니다
    prop = {"X": (x * 1.45, 0), "Y": (100e6 - x * 1.45 - 2e6, 0), "Z": (2e6, 0)}
    x_row = next(i for i in b.judge_month("2026-10", guide_plan(prop), data, {}, [])["media"] if i["media"] == "X")
    assert x_row["reasons"][0][2].startswith(
        "과거 11개월 동안 이 매체 증감률은 총예산 증감률과 보통 10.0%p, 가장 크게는 50.0%p 벌어졌습니다. "
        "이번 예산안은 45.0%p 벌어져(이 매체 +45.0%, 총예산 0.0%) 과거 상위 10%(P90 40.0%p)와 고정 기준 30%p 중 큰 값인 40.0%p를 넘었습니다.")
    # 과거 변동이 0인 A의 −20%p는 30% 안이지만 과거 최댓값(0)을 넘었다
    a_row = next(i for i in b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), CURVES, [])["media"] if i["media"] == "A")
    assert a_row["reasons"][1][2].startswith(
        "과거 11개월 동안 이 매체 증감률은 총예산 증감률과 보통 0.0%p, 가장 크게는 0.0%p 벌어졌습니다. "
        "이번 예산안은 20.0%p 벌어져(이 매체 -20.0%, 총예산 0.0%) 과거 최댓값보다 크게 움직였습니다.")


def test_saved_curves_reach_the_saturation_check(tmp_path):
    # 실제 응답 모양({매체: {cost, mean, ci95_low, …}})의 곡선을 저장하면 build_report를 거쳐 줄인 검색이 포화로 참작된다
    tmp = str(tmp_path)
    save(tmp, 1, "get_ad_performance", ad_call("2025-09-01", "2026-10-31"), envelope())
    save(tmp, 2, "get_media_mix_plan", {"plan_id": "a"}, plan("2026-10"))
    save(tmp, 3, "list_promotions", {"start_date": "2025-09-01", "end_date": "2026-10-31"}, [])
    curve = {"cost": [0, 50_000, 100_000], "ci95_low": [1, 1, 1], "ci95_high": [4, 3, 2], "observed": [[60_000, 2.5]],
             "trained_cost_range": [40_000, 150_000], "baseline_daily_mean_cost": 64_516}
    save(tmp, 4, "get_media_mix_reward_curves", {"plan_id": "p-2026-10"},
         {"검색": {**curve, "mean": [3.0, 2.5, 2.0]}})
    out = run(tmp, "build_report.py", "--months", "2026-10", "--out", os.path.join(tmp, "r.html"))
    reasons = {r["media"]: " ".join(r["reasons"]) for r in out["facts"]["risks"]}
    assert "효율 곡선을 보면 이 매체는 예산을 늘릴수록 평균 효율이 처음부터 떨어집니다. 제안한 하루 평균 ₩64,516도 포화 구간이라 줄인 것이 설명됩니다." in reasons["검색"]   # 2M ÷ 31일


def test_a_flat_curve_is_not_saturation():
    b = bt()
    # 평균 효율이 평평하거나 곡선 끝까지 오르면 내려가는 구간이 없다 — 제안 일평균(1,290,323)이 곡선 끝보다 커도 포화가 아니다
    for mean in ([2, 2, 2], [1, 2, 3]):
        curves = {**CURVES, "A": {"cost": [0, 2e5, 5e5], "mean": mean}}
        a_row = next(i for i in b.judge_month("2026-10", guide_plan(PROPOSAL), guide_data(), curves, [])["media"] if i["media"] == "A")
        assert not a_row["explained"]
        assert "효율 곡선의 평균 효율이 곡선 끝(하루 ₩500,000)까지 떨어지지 않아 포화로 볼 수 없습니다." in a_row["reasons"][0][2]
