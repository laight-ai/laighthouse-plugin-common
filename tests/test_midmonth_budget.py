"""midmonth-budget-adjustment 스킬: 저장된 응답으로 남은 기간 예산을 구하고, 월중 계획 결과로 월말 예상 · 필요한 예산을 계산하는지 검사한다.

기대값은 아래 픽스처에서 손으로 계산한 값이다(주석에 계산을 적었다).
"""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.normpath(os.path.join(HERE, "..", "skills", "midmonth-budget-adjustment", "assets"))
TODAY = "2026-03-18"
AS_OF = "2026-03-17"   # 17일 지났고 14일 남았다
BRAND = "조정브랜드"
AD_INPUT = {"start_date": "2026-03-01", "end_date": AS_OF, "time_grain": "month", "group_by": ["media"]}
TARGET_INPUT = {"month": "2026-03", "as_of_date": AS_OF, "cost_metric": "광고비", "revenue_metric": "매출"}


def envelope():
    """3월 1~17일 실적(Gross). 검색은 markup 10%라 Net 10,000,000이다. Net 합계 10,000,000 + 7,000,000 + 500,000 = 17,500,000,
    매출 합계 40,000,000 + 21,000,000 + 1,000,000 = 62,000,000. 「신규」는 계획에 없는 매체다."""
    return {"source": "elt", "tenant": BRAND, "fee_basis": "gross",
            "fees": [{"media": "검색", "month": "2026-03", "fee_mode": "markup", "rate": 10.0}],
            "time_grain": "month", "dimensions": ["media"], "metrics": ["광고비", "매출"],
            "rows": [{"month": "2026-03", "media": "검색", "광고비": 11_000_000, "매출": 40_000_000},
                     {"month": "2026-03", "media": "메타", "광고비": 7_000_000, "매출": 21_000_000},
                     {"month": "2026-03", "media": "신규", "광고비": 500_000, "매출": 1_000_000}]}


# 월 예산(Gross) 검색 22,000,000 + 메타 15,000,000 = 37,000,000 → Net 20,000,000 + 15,000,000 = 35,000,000. 매출 목표 120,000,000.
TARGET_TEXT = """month: 2026-03
as_of_date: 2026-03-17
media: all
fee_basis: gross

| metric | target | actual | progress_ratio |
| --- | --- | --- | --- |
| cost | 37000000 | 18500000 | 0.5 |
| revenue | 120000000 | 62000000 | 0.52 |

| media | campaign_name | included | metric | target | actual | achievement |
| --- | --- | --- | --- | --- | --- | --- |
| 검색 | - | - | cost | 22000000 | 11000000 | 0.5 |
| 메타 | - | - | cost | 15000000 | 7000000 | 0.47 |

| media | fee_mode | rate |
| --- | --- | --- |
| 검색 | markup | 10 |"""
NO_TARGET = "No budget/target available for 2026-03."
REMAINING = 17_500_000   # 35,000,000 − 17,500,000


def plan(status="succeeded", budget=REMAINING, as_of=AS_OF, mid_month=True, fill=True, claims=(), response=None, **request):
    """as_of_date로 시작한 계획의 get_media_mix_plan 응답. plan 열은 남은 14일의 배분과 곡선의 예상 성과다.
    보정 비율은 검색 1.2 · 메타 없음(집행 5일)이라 남은 기간 예상은 36,000,000 × 1.2 + 20,000,000 = 63,200,000이다."""
    def row(media, cur, new):
        return {"media": media, "current": {"cost": cur[0], "outcome": cur[1]},
                "baseline": {"cost": new[0], "outcome": new[1]}, "plan": {"cost": new[0], "outcome": new[1]}}
    ok = status == "succeeded"
    aid = {"calibration": {"검색": {"ratio": 1.2, "days": 17}, "메타": {"ratio": None, "days": 5}},
           "budget_response": response or [
               {"ratio": 0.8, "budget": 14_000_000, "cost": 14_000_000, "outcome": 46_000_000, "calibrated_outcome": 52_000_000, "unspent": 0},
               {"ratio": 1.0, "budget": 17_500_000, "cost": 17_500_000, "outcome": 56_000_000, "calibrated_outcome": 63_200_000, "unspent": 0},
               {"ratio": 1.2, "budget": 21_000_000, "cost": 21_000_000, "outcome": 64_000_000, "calibrated_outcome": 72_000_000, "unspent": 0},
               {"ratio": 1.4, "budget": 24_500_000, "cost": 22_000_000, "outcome": 66_000_000, "calibrated_outcome": 74_000_000, "unspent": 2_500_000}]}
    return {"plan_id": "p-1", "latest_revision": {"number": 0, "status": status, "error": None if ok else "학습 데이터 부족"},
            "request": {"target_month": "2026-03", "as_of_date": as_of, "cost_metric": "광고비", "outcome_metric": "매출",
                        "target_budget": budget, "excluded_media": [], "backtest": False, **request},
            "cost_unit": "₩", "outcome_unit": "₩", "fill_remainder": fill, "claims": [{"state": s} for s in claims],
            "warnings": [], "unspent": {"total": 0},
            "mid_month": {"as_of_date": as_of, "period": {"start": "2026-03-18", "end": "2026-03-31"},
                          **(aid if mid_month else {"calibration": None, "budget_response": None})},
            "summary": [row("검색", (10_000_000, 40_000_000), (10_500_000, 36_000_000)),
                        row("메타", (7_000_000, 21_000_000), (7_000_000, 20_000_000)),
                        row("*", (17_000_000, 61_000_000), (17_500_000, 56_000_000))] if ok else None}


def save(tmp, n, tool, tool_input, response):
    """저장 훅이 남기는 모양 그대로 세션 폴더에 응답을 둔다."""
    folder = os.path.join(tmp, "laighthouse_mcp_responses", "s1")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{n:03d}_{tool}.json"), "w", encoding="utf-8") as f:
        json.dump({"tool_name": f"mcp__laighthouse__{tool}", "tool_input": {"brand_name": BRAND, **tool_input},
                   "saved_at": time.time() + n,
                   "response": response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)}, f)


def save_inputs(tmp, target=TARGET_TEXT):
    save(tmp, 1, "get_ad_performance", AD_INPUT, envelope())
    save(tmp, 2, "get_target_progress_v2", TARGET_INPUT, target)


def run(tmp, script, *args, code=0):
    env = {**os.environ, "TMPDIR": tmp, "HOME": tmp}
    p = subprocess.run([sys.executable, "-I", "-S", os.path.join(ASSETS, script), "--brand", BRAND,
                        "--cost", "광고비", "--outcome", "매출", "--outcome-unit", "₩", "--today", TODAY, *args],
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == code, p.stderr
    return json.loads(p.stdout) if code == 0 else p.stderr


def report(tmp, *args, remaining=REMAINING):
    return run(tmp, "build_report.py", "--as-of", AS_OF, "--remaining", str(remaining), "--out",
               os.path.join(tmp, "out.html"), *args)


def scope_table(columns, rows):
    """둘째 표를 다른 세부 열로 쓴 목표 원문. rows: [(매체, [세부 열 값], 예산)]."""
    head, _, rest = TARGET_TEXT.partition("| media | campaign_name")
    _, _, fees = rest.partition("\n\n")
    lines = ["| " + " | ".join(["media", *columns, "metric", "target", "actual", "achievement"]) + " |",
             "| " + " | ".join(["---"] * (len(columns) + 5)) + " |"]
    lines += ["| " + " | ".join([media, *values, "cost", str(budget), "0", "0"]) + " |" for media, values, budget in rows]
    return head + "\n".join(lines) + "\n\n" + fees


def test_prepare_asks_for_month_to_date_and_targets_then_gives_the_remaining_budget_in_net(tmp_path):
    tmp = str(tmp_path)
    # 기준일을 말하지 않으면 어제다. 그 달 1일 ~ 기준일의 실적과 그 기준일의 목표를 부르라고 한다.
    assert run(tmp, "prepare.py") == {"missing": [
        {"tool": "get_ad_performance", "brand_name": BRAND, **AD_INPUT},
        {"tool": "get_target_progress_v2", "brand_name": BRAND, **TARGET_INPUT}]}
    save_inputs(tmp)

    out = run(tmp, "prepare.py")

    assert (out["target_month"], out["as_of_date"], out["days_elapsed"], out["days_left"]) == ("2026-03", AS_OF, 17, 14)
    assert (out["month_budget"], out["month_budget_from"]) == (35_000_000, "target")
    assert (out["mtd_cost"], out["remaining_budget"], out["remaining_from"]) == (17_500_000, REMAINING, "month_budget")
    # 하루 평균: 남은 기간 17,500,000 ÷ 14 = 1,250,000, 지금까지 17,500,000 ÷ 17 = 1,029,411.8
    assert (out["remaining_daily"], out["mtd_daily"]) == (1_250_000, 1_029_412)
    assert (out["mtd_outcome"], out["outcome_target"], out["outcome_target_from"]) == (62_000_000, 120_000_000, "target")
    assert out["media"] == [
        {"media": "검색", "mtd_cost": 10_000_000, "mtd_outcome": 40_000_000, "budget": 20_000_000},
        {"media": "메타", "mtd_cost": 7_000_000, "mtd_outcome": 21_000_000, "budget": 15_000_000},
        {"media": "신규", "mtd_cost": 500_000, "mtd_outcome": 1_000_000, "budget": None}]
    assert out["start"] == {"tool": "start_media_mix_plan", "brand_name": BRAND, "target_month": "2026-03", "as_of_date": AS_OF,
                            "cost_metric": "광고비", "outcome_metric": "매출", "target_budget": REMAINING}
    assert (out["no_spend_media"], out["remaining_without_no_spend_media"]) == ([], None)


def test_the_media_budgets_are_read_whatever_detail_columns_the_second_table_has(tmp_path):
    # 세부 열이 디멘션 키인 서버: 키가 0 · 1 · 3개여도 세부 열이 모두 `-` 인 행이 매체 행이다. 세그먼트 행(값이 있는 행)의
    # 예산 12,000,000은 매체 예산이 아니다. Net 월 예산은 22,000,000 ÷ 1.1 + 15,000,000 = 35,000,000 그대로다.
    for columns in ([], ["상품"], ["상품", "지역", "기기"]):
        tmp = str(tmp_path / f"keys{len(columns)}")
        blank = ["-"] * len(columns)
        rows = [("검색", blank, 22_000_000), ("메타", blank, 15_000_000)]
        if columns:
            rows.insert(1, ("검색", ["우유", *blank[1:]], 12_000_000))
        save_inputs(tmp, scope_table(columns, rows))

        out = run(tmp, "prepare.py")

        assert (out["month_budget"], out["remaining_budget"]) == (35_000_000, REMAINING), columns
        assert [m["budget"] for m in out["media"]] == [20_000_000, 15_000_000, None], columns


def test_a_gross_budget_whose_media_rows_cannot_be_read_is_not_used_as_net(tmp_path):
    tmp = str(tmp_path)
    # 둘째 표가 없으면 Gross 37,000,000을 Net으로 바꿀 수 없다. 그 금액을 Net인 것처럼 쓰지 않고 월 예산을 묻게 한다.
    head, _, _ = TARGET_TEXT.partition("| media | campaign_name")
    save_inputs(tmp, head)

    out = run(tmp, "prepare.py")

    assert (out["month_budget"], out["remaining_budget"], out["start"]) == (None, None, None)


def test_the_stored_revenue_target_is_not_the_target_of_a_metric_that_is_not_money(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)

    # 저장된 목표 120,000,000은 매출 목표다. 단위가 「회」인 지표의 목표로 쓰지 않는다.
    out = run(tmp, "prepare.py", "--outcome-unit", "회")
    assert (out["outcome_target"], out["outcome_target_from"]) == (None, None)
    # 사용자가 그 지표의 목표를 말하면 그 값이다.
    out = run(tmp, "prepare.py", "--outcome-unit", "회", "--target", "300000")
    assert (out["outcome_target"], out["outcome_target_from"]) == (300_000, "user")


def test_a_budget_of_a_medium_with_no_spend_this_month_is_shown_apart(tmp_path):
    tmp = str(tmp_path)
    # 옥외 30,000,000(수수료 없음)은 마트에 실적이 없는 매체다. 월 예산 35,000,000 + 30,000,000 = 65,000,000,
    # 남은 금액 65,000,000 − 17,500,000 = 47,500,000에 그 예산이 섞여 있다. 빼면 17,500,000이다.
    save_inputs(tmp, scope_table(["campaign_name", "included"], [
        ("검색", ["-", "-"], 22_000_000), ("메타", ["-", "-"], 15_000_000), ("옥외", ["-", "-"], 30_000_000)]))

    out = run(tmp, "prepare.py")

    assert (out["month_budget"], out["remaining_budget"]) == (65_000_000, 47_500_000)
    assert out["no_spend_media"] == [{"media": "옥외", "budget": 30_000_000}]
    assert out["remaining_without_no_spend_media"] == 17_500_000
    assert [m["media"] for m in out["media"]] == ["검색", "메타", "신규"]
    # 사용자가 금액을 직접 말했으면 뺀 금액을 따로 내지 않는다(40,000,000 − 30,000,000 = 10,000,000을 내지 않는다).
    assert run(tmp, "prepare.py", "--remaining", "40000000")["remaining_without_no_spend_media"] is None
    assert run(tmp, "prepare.py", "--month-budget", "80000000")["remaining_without_no_spend_media"] is None


def test_a_medium_that_spent_nothing_is_not_a_medium_of_this_month(tmp_path):
    tmp = str(tmp_path)
    env = envelope()
    env["rows"].append({"month": "2026-03", "media": "organic", "광고비": 0, "매출": 5_000})
    save(tmp, 1, "get_ad_performance", AD_INPUT, env)
    save(tmp, 2, "get_target_progress_v2", TARGET_INPUT, TARGET_TEXT)
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan())

    assert [m["media"] for m in run(tmp, "prepare.py")["media"]] == ["검색", "메타", "신규"]
    assert report(tmp)["facts"]["not_in_plan"] == ["신규"]

    # 비용을 쓴 매체가 하나도 없으면 다시 배분할 실적이 없다.
    for row in env["rows"]:
        row["광고비"] = 0
    save(tmp, 4, "get_ad_performance", AD_INPUT, env)
    assert "집행한 광고비가 없다" in run(tmp, "prepare.py", code=2)


def test_without_a_stored_budget_prepare_gives_no_amount_until_the_user_says_one(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp, NO_TARGET)

    out = run(tmp, "prepare.py")
    assert (out["month_budget"], out["remaining_budget"], out["start"], out["outcome_target"]) == (None, None, None, None)

    # 사용자가 월 예산을 4,000만 원으로 말했다: 40,000,000 − 17,500,000 = 22,500,000
    out = run(tmp, "prepare.py", "--month-budget", "40000000", "--target", "130000000")
    assert (out["month_budget"], out["month_budget_from"], out["remaining_budget"]) == (40_000_000, "user", 22_500_000)
    assert (out["outcome_target"], out["outcome_target_from"]) == (130_000_000, "user")
    # 남은 기간에 쓸 금액을 바로 말했으면 그 금액이다(월 예산이 없어도 된다).
    out = run(tmp, "prepare.py", "--remaining", "9000000")
    assert (out["remaining_budget"], out["remaining_from"], out["start"]["target_budget"]) == (9_000_000, "user", 9_000_000)


def test_a_month_that_has_ended_is_split_as_a_backtest_plan(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)
    ended = ("--today", "2026-04-02", "--as-of", AS_OF)   # 4월에 3월 17일 기준으로 본다

    # 서버는 끝난 달을 backtest 로만 다시 나눈다. 이번 달이면 붙이지 않는다.
    assert run(tmp, "prepare.py", *ended)["start"]["backtest"] is True
    assert "backtest" not in run(tmp, "prepare.py")["start"]

    # 보고서도 그렇게 시작한 계획만 쓴다.
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan())
    assert report(tmp, "--today", "2026-04-02") == {"missing_plan": True}
    save(tmp, 4, "get_media_mix_plan", {"plan_id": "p-2"}, plan(backtest=True))
    assert report(tmp, "--today", "2026-04-02")["facts"]["expected"] == "₩125,200,000"
    # 이번 달의 보고서는 backtest 계획을 쓰지 않는다(p-1 을 쓴다).
    save(tmp, 5, "get_media_mix_plan", {"plan_id": "p-3"}, plan(backtest=True, status="failed"))
    assert report(tmp)["facts"]["expected"] == "₩125,200,000"


def test_dates_that_cannot_be_adjusted_are_refused(tmp_path):
    tmp = str(tmp_path)
    assert "끝난 날" in run(tmp, "prepare.py", "--as-of", TODAY, code=2)
    assert "마지막 날" in run(tmp, "prepare.py", "--as-of", "2026-02-28", code=2)
    save_inputs(tmp)
    # 월 예산을 이미 다 썼으면 배분할 금액이 없다.
    assert "남은 기간에 쓸 금액이 없다" in run(tmp, "prepare.py", "--month-budget", "17500000", code=2)


def test_report_waits_for_the_plan_then_projects_the_month_end_and_the_budget_the_target_needs(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)
    assert report(tmp) == {"missing_plan": True}
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan())

    out = report(tmp)

    facts = out["facts"]
    assert (facts["spend_rate"], facts["time_rate"]) == ("50.0%", "54.8%")   # 17.5 ÷ 35, 17 ÷ 31
    assert (facts["remaining_budget"], facts["remaining_daily"]) == (REMAINING, 1_250_000)
    # 월말 예상 62,000,000 + 63,200,000 = 125,200,000. 범위는 남은 기간 예상에만 ±15%: 62,000,000 + 53,720,000 · 72,680,000
    assert facts["expected"] == "₩125,200,000"
    assert facts["expected_range"] == ["₩115,720,000", "₩134,680,000"]
    # 목표 120,000,000은 범위 안이라 어느 쪽이라고 말하지 않는다. 125.2 ÷ 120 = 104.3%
    assert (facts["expected_vs_target"], facts["verdict"]) == ("104.3%", "오차 범위 안")
    # 필요한 예산은 배분하지 못한 금액이 없는 세 점(1,400만 · 1,750만 · 2,100만)으로만 구한다.
    # 예상: 114,000,000 → 125,200,000 사이. 14,000,000 + 3,500,000 × 6 ÷ 11.2 = 15,875,000
    # 15% 높으면: 62,000,000 + 52,000,000 × 1.15 = 121,800,000으로 가장 작은 예산에서 이미 닿는다
    # 15% 낮으면: 115,720,000 → 123,200,000 사이. 17,500,000 + 3,500,000 × 4.28 ÷ 7.48 = 19,502,674
    assert facts["needed_budget"] == {"optimistic": {"where": "below", "budget": 14_000_000},
                                      "expected": {"where": "inside", "budget": 15_875_000},
                                      "pessimistic": {"where": "inside", "budget": 19_502_674},
                                      "range": [14_000_000, 21_000_000]}
    # 하루 평균: 검색 10,000,000 ÷ 17 = 588,235 → 10,500,000 ÷ 14 = 750,000(+27.5%), 메타 411,765 → 500,000(+21.4%)
    assert facts["media"] == [
        {"media": "검색", "mtd_daily": 588_235, "daily": 750_000, "daily_change": "+27.5%", "signal": "높음", "ratio": 1.2},
        {"media": "메타", "mtd_daily": 411_765, "daily": 500_000, "daily_change": "+21.4%", "signal": "판단 보류", "ratio": None}]
    assert (facts["not_in_plan"], facts["not_in_plan_budget_left"]) == (["신규"], 0)
    page = open(out["out"], encoding="utf-8").read()
    assert "₩125,200,000" in page and "₩15,875,000" in page and "써 본 적 없는 금액대" in page
    assert "₩10,000,000" in page   # 검색의 매체 예산까지 남은 금액: 20,000,000 − 10,000,000


def test_a_target_out_of_reach_says_so_instead_of_extrapolating(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan())

    facts = report(tmp, "--target", "140000000")["facts"]

    # 범위 위쪽 134,680,000도 목표에 못 미친다. 2,100만 원에서도 62,000,000 + 72,000,000 = 134,000,000이라 닿지 않는다.
    assert facts["verdict"] == "달성 어려움"
    assert facts["needed_budget"]["expected"] == {"where": "above", "budget": None}
    # 15% 높으면 62,000,000 + 72,680,000 = 134,680,000 → 62,000,000 + 82,800,000 = 144,800,000 사이:
    # 17,500,000 + 3,500,000 × 5.32 ÷ 10.12 = 19,339,921
    assert facts["needed_budget"]["optimistic"] == {"where": "inside", "budget": 19_339_921}


def test_a_budget_left_on_a_medium_outside_the_plan_is_named(tmp_path):
    tmp = str(tmp_path)
    # 「신규」에 매체 예산 2,000,000이 있다: 월 예산 37,000,000, 남은 금액 19,500,000. 신규는 500,000을 썼으니 1,500,000이 남았고,
    # 계획에 없는 매체라 그 금액이 계획의 매체들에 배분된다.
    save_inputs(tmp, scope_table(["campaign_name", "included"], [
        ("검색", ["-", "-"], 22_000_000), ("메타", ["-", "-"], 15_000_000), ("신규", ["-", "-"], 2_000_000)]))
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan(budget=19_500_000))

    out = report(tmp, remaining=19_500_000)

    assert out["facts"]["not_in_plan_budget_left"] == 1_500_000
    assert "₩1,500,000" in open(out["out"], encoding="utf-8").read()


def test_a_target_already_covered_is_reachable(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan())

    facts = report(tmp, "--target", "115720000")["facts"]

    assert facts["verdict"] == "달성 가능"   # 범위 아래쪽 115,720,000이 목표와 같다


def test_without_a_target_the_report_projects_but_names_no_needed_budget(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp, NO_TARGET)
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan())

    facts = report(tmp)["facts"]

    assert (facts["month_budget"], facts["spend_rate"], facts["outcome_target"], facts["verdict"]) == (None, None, None, None)
    assert facts["expected"] == "₩125,200,000" and "needed_budget" not in facts
    assert "needed_budget_unavailable" not in facts   # 목표가 없으면 계산하지 못한 것이 아니다


def test_when_every_budget_level_is_beyond_past_spend_the_needed_budget_is_said_to_be_unknown(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)
    # 가장 작은 예산부터 배분하지 못한 금액이 예산의 5%다(기준 1%). 필요한 예산을 구할 점이 없다.
    points = [{"ratio": r, "budget": b, "cost": b * 95 // 100, "outcome": 50_000_000, "calibrated_outcome": 55_000_000,
               "unspent": b * 5 // 100} for r, b in ((0.8, 14_000_000), (1.0, 17_500_000), (1.2, 21_000_000))]
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan(response=points))

    out = report(tmp)

    sentence = "남은 기간에 쓸 금액이 매체들이 써 본 적 없는 금액대라 목표에 필요한 예산을 계산하지 못했습니다."
    assert "needed_budget" not in out["facts"] and out["facts"]["needed_budget_unavailable"] == sentence
    page = open(out["out"], encoding="utf-8").read()
    assert sentence in page and "그 아래 점들로만 계산했습니다" not in page


def test_only_the_plan_of_this_as_of_date_and_amount_is_used(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-a"}, plan(as_of="2026-03-10"))       # 다른 기준일
    save(tmp, 4, "get_media_mix_plan", {"plan_id": "p-b"}, plan(budget=20_000_000))        # 다른 금액
    save(tmp, 5, "get_media_mix_plan", {"plan_id": "p-c"}, plan(as_of=None))               # 한 달 전체의 계획
    save(tmp, 6, "get_media_mix_plan", {"plan_id": "p-d"}, plan(excluded_media=["메타"]))   # 매체를 뺀 계획
    save(tmp, 7, "get_media_mix_plan", {"plan_id": "p-e"}, plan(status="running"))         # 계산 중
    save(tmp, 8, "get_media_mix_plan", {"plan_id": "p-f"}, plan(fill=False))               # 잔여 예산 채우기를 끈 계획
    save(tmp, 9, "get_media_mix_plan", {"plan_id": "p-g"}, plan(claims=["active"]))        # 피드백이 반영 중인 계획

    assert report(tmp) == {"missing_plan": True}
    # 피드백을 넣었다가 뺀 계획은 배분이 기준선과 같으니 쓴다.
    save(tmp, 10, "get_media_mix_plan", {"plan_id": "p-h"}, plan(claims=["removed", "rejected"]))
    assert report(tmp)["facts"]["expected"] == "₩125,200,000"


def test_a_failed_plan_and_a_lookup_error_are_reported(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-x"}, "Error: plan not found")
    assert report(tmp)["errors"][0]["plan_id"] == "p-x"
    save(tmp, 4, "get_media_mix_plan", {"plan_id": "p-1"}, plan(status="failed"))
    assert report(tmp) == {"out": None, "failed": "학습 데이터 부족"}


def test_a_server_without_the_judgment_aid_still_gets_the_split_and_the_projection(tmp_path):
    tmp = str(tmp_path)
    save_inputs(tmp)
    save(tmp, 3, "get_media_mix_plan", {"plan_id": "p-1"}, plan(mid_month=False))

    out = report(tmp)

    # 보정 비율이 없으면 곡선의 예상 성과 그대로다: 62,000,000 + 56,000,000
    assert out["facts"]["expected"] == "₩118,000,000" and "needed_budget" not in out["facts"]
    assert "제공하지 않아" in out["facts"]["needed_budget_unavailable"]
    assert [m["signal"] for m in out["facts"]["media"]] == [None, None]
    assert "아직 예산별 예상 성과를 제공하지 않습니다" in open(out["out"], encoding="utf-8").read()


def test_gross_budgets_are_read_in_net_with_each_mediums_fee():
    sys.path.insert(0, ASSETS)
    import midmonth as mm

    # Gross: 검색 markup 10% 22,000,000 ÷ 1.1 = 20,000,000, 메타 commission 20% 15,000,000 × 0.8 = 12,000,000, 틱톡 수수료 없음 3,000,000
    gross = TARGET_TEXT.replace("| 메타 | - | - | cost | 15000000 | 7000000 | 0.47 |",
                                "| 메타 | - | - | cost | 15000000 | 7000000 | 0.47 |\n"
                                "| 메타 | 캠페인A | Y | cost | 9000000 | 100 | 0.1 |\n"
                                "| 메타 | - | - | cpm | 5000 | 4800 | 0.96 |\n"
                                "| 틱톡 | - | - | cost | 3000000 | 0 | 0 |") + "\n| 메타 | commission | 20 |"
    got = mm.targets(gross)
    assert got["media_budgets"] == {"검색": 20_000_000, "메타": 12_000_000, "틱톡": 3_000_000}   # 캠페인 · cpm 행은 예산이 아니다
    assert (got["budget"], got["revenue_target"], got["fee_basis"]) == (35_000_000, 120_000_000, "gross")
    # Net으로 온 응답은 수수료 표가 있어도 바꾸지 않는다.
    net = mm.targets(TARGET_TEXT.replace("fee_basis: gross", "fee_basis: net"))
    assert (net["budget"], net["media_budgets"]) == (37_000_000, {"검색": 22_000_000, "메타": 15_000_000})
    assert mm.targets(NO_TARGET) == {"budget": None, "revenue_target": None, "media_budgets": {}, "fee_basis": None}


def test_the_signal_words_change_at_fifteen_percent_either_side():
    sys.path.insert(0, ASSETS)
    import midmonth as mm

    assert [mm.signal(v) for v in (1.15, 1.14, 0.86, 0.85, None)] == ["높음", "평소 수준", "평소 수준", "낮음", "판단 보류"]
