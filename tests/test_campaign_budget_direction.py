"""campaign-budget-direction 스킬: 저장된 get_campaign_budget_direction 응답으로 판정 문장 · 시험 읽는 법 · 보고서를 만드는지 검사한다.

기대값은 아래 픽스처에서 손으로 계산한 값이다(주석에 계산을 적었다).
"""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.normpath(os.path.join(HERE, "..", "skills", "campaign-budget-direction", "assets", "build_report.py"))
BRAND = "방향브랜드"
CAMPAIGN = "봄 기획전"


def window(first, last, cost, revenue):
    return {"from": first, "to": last, "spend_days": 14, "avg_daily_cost": cost, "avg_daily_revenue": revenue,
            "roas": round(revenue / cost * 100, 1), "cpc": None, "ctr": None}


def response(code="increase", rule="revenue_kept_pace", usable=2, inc=(150.0, 120.0, 180.0), el=(1.1, 0.9, 1.3),
             exploration=None, changes=(), winters=2, summers=2, recent_roas=250.0):
    """앞 14일 하루 100,000 → 뒤 14일 200,000, 매출 300,000 → 450,000인 사건 하나(증분 ROAS 150%)와 판정에서 뺀 사건 하나."""
    return {
        "campaign": {"brand": BRAND, "media": "메타", "campaign_name": CAMPAIGN, "start_date": "2025-01-01",
                     "end_date": "2026-12-14", "first_spend_date": "2025-01-03", "last_spend_date": "2026-12-14",
                     "spend_days": 600, "zero_revenue_days": 4, "metrics": {"cost": "광고비", "revenue": "매출"},
                     "fee_basis": "net"},
        "current": {"recent_spend_days": 14, "recent_avg_daily_cost": 200_000.0, "recent_avg_daily_revenue": 500_000.0,
                    "recent_roas": recent_roas, "period_roas": 230.0},
        "events": [
            {"change_date": "2026-03-01", "direction": "up", "before": window("2026-02-15", "2026-02-28", 100_000.0, 300_000.0),
             "after": window("2026-03-01", "2026-03-14", 200_000.0, 450_000.0),
             "incremental_roas": {"value": 150.0, "low": 120.0, "high": 180.0},
             "elasticity": {"value": 0.585, "low": 0.3, "high": 0.9}, "excluded": None},
            {"change_date": "2026-06-01", "direction": "down", "before": window("2026-05-18", "2026-05-31", 200_000.0, 400_000.0),
             "after": window("2026-06-01", "2026-06-14", 80_000.0, 200_000.0),
             "incremental_roas": None, "elasticity": None, "excluded": "few_spend_days"},
        ],
        "evidence": {"usable_events": usable,
                     "incremental_roas": None if inc is None else {"value": inc[0], "low": inc[1], "high": inc[2]},
                     "elasticity": None if el is None else {"value": el[0], "low": el[1], "high": el[2]}},
        "verdict": {"code": code, "rule": rule},
        "changes": list(changes),
        "exploration": exploration,
        "chart": {
            "daily": [{"date": "2026-03-02", "cost": 200_000.0, "revenue": 450_000.0, "roas": 225.0, "season": "transition"},
                      {"date": "2026-07-20", "cost": 150_000.0, "revenue": 0.0, "roas": 0.0, "season": "summer"}],
            "monthly": [{"month": "2026-03", "spend_days": 31, "avg_daily_cost": 200_000.0, "cost": 6_200_000.0,
                         "revenue": 13_950_000.0, "roas": 225.0, "season": "transition"}],
            "seasons": [{"season": "transition", "spend_days": 31, "avg_daily_cost": 200_000.0, "roas": 225.0}],
            "winters": winters, "summers": summers,
        },
    }


def explore(direction, step, cost, revenue, cautions=(), required_days=21, days=21):
    sign = 1 if direction == "increase" else -1
    return {"direction": direction, "step": step, "days": days, "required_days": required_days,
            "baseline_daily_cost": cost, "baseline_daily_revenue": revenue, "test_daily_cost": cost * (1 + sign * step),
            "revenue_at_breakeven": revenue + sign * cost * step, "revenue_if_proportional": revenue * (1 + sign * step),
            "cautions": list(cautions)}


def change(direction, step, daily_cost, basis=(), method="exploration_step", cautions=(), method_step=None,
           tried=300_000.0, limit="readable_step_beyond_tried", limit_daily_cost=None):
    """지금 하루 200,000에서 바꾸는 제안 하나."""
    return {"direction": direction, "method": method, "step": step, "method_step": step if method_step is None else method_step,
            "current_daily_cost": 200_000.0, "daily_cost": daily_cost, "basis_change_dates": list(basis),
            "tried_daily_cost": tried, "limit": limit, "limit_daily_cost": limit_daily_cost, "cautions": list(cautions)}


def raised(day, before, after):
    """판정에 쓴 증액 사건 하나. 문장은 날짜와 앞뒤 하루 광고비만 읽는다."""
    return {"change_date": day, "direction": "up", "before": window(day, day, before, 300_000.0),
            "after": window(day, day, after, 450_000.0), "incremental_roas": {"value": 150.0, "low": 120.0, "high": 180.0},
            "elasticity": {"value": 0.585, "low": 0.3, "high": 0.9}, "excluded": None}


def save(tmp, tool_input, resp, n=1):
    """저장 훅이 남기는 모양 그대로 세션 폴더에 응답을 둔다."""
    folder = os.path.join(tmp, "laighthouse_mcp_responses", "s1")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "{:03d}.json".format(n)), "w", encoding="utf-8") as f:
        json.dump({"tool_name": "mcp__laighthouse__get_campaign_budget_direction",
                   "tool_input": {"brand_name": BRAND, "campaign_name": CAMPAIGN, **tool_input}, "saved_at": time.time() + n,
                   "response": resp if isinstance(resp, str) else json.dumps(resp, ensure_ascii=False)}, f)


def run(tmp, *args):
    env = {**os.environ, "TMPDIR": tmp, "HOME": tmp}
    p = subprocess.run([sys.executable, "-I", "-S", SCRIPT, "--brand", BRAND, "--campaign", CAMPAIGN, *args],
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_without_a_saved_response_it_asks_for_the_call_with_the_same_arguments(tmp_path):
    assert run(str(tmp_path), "--media", "메타")["missing"] == [
        {"tool": "get_campaign_budget_direction", "brand_name": BRAND, "campaign_name": CAMPAIGN, "media": "메타"}]


def test_a_response_for_another_media_is_not_used(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {"media": "구글"}, response())
    assert "missing" in run(tmp, "--media", "메타")


def test_a_refusal_is_passed_on_as_an_error(tmp_path):
    tmp = str(tmp_path)
    refusal = "campaign '봄 기획전' runs under several media ['구글', '메타']; pass media"
    save(tmp, {}, refusal)
    (err,) = run(tmp)["errors"]
    assert err["response"] == refusal


def test_increase_writes_the_page_and_the_reason_with_the_pooled_ranges(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {"media": "메타"}, response())
    out = run(tmp, "--media", "메타")
    f = out["facts"]
    assert f["verdict"] == {
        "code": "increase", "label": "늘리는 쪽",
        "reason": "광고비 수준이 바뀐 2번을 합치면 추가 광고비의 증분 ROAS가 120% ~ 180%로 100% 이상이고, "
                  "매출이 광고비만큼 따라 늘었습니다(탄력성 0.90 ~ 1.30, 1에 닿음)."}
    assert f["margin_line"] is None and f["exploration"] is None
    assert f["events"] == {"usable": 2, "listed": 2, "excluded": {"앞뒤 구간에 광고비를 쓴 날이 10일 미만": 1}}
    assert f["current"]["recent_daily_cost"] == "₩200,000"
    assert out["out"] == os.path.join(tmp, "Downloads", "laighthouse-reports",
                                      "방향브랜드_budget-direction_메타_봄_기획전_2025-01-01_2026-12-14.html")
    with open(out["out"], encoding="utf-8") as fh:
        page = fh.read()
    # 사건 표: 늘린 사건은 「늘림」, 하루 광고비 앞 → 뒤, 뺀 사건은 이유
    assert "<td class=l>늘림</td><td>₩100,000 → ₩200,000</td>" in page
    assert "<td class=l>줄임</td>" in page and "판정에 씀" in page
    assert "<h2>판정</h2></div>" in page  # 판정 기준 설명은 싣지 않는다
    assert '"events": [{"n": 1, "day": "2026-03-01", "used": true' in page
    # 월별 값은 표로만 남고 차트에는 그리지 않는다
    assert "<summary>월별 표</summary>" in page and '"monthly"' not in page and "월별 경로" not in page
    assert 'const SEASONS = {winter:["겨울","--s-w"],transition:["환절기","--s-mid"],summer:["여름","--s-s"]};' in page


def test_margin_line_splits_at_the_low_and_high_of_the_incremental_range(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response("depends_on_margin", "profitable_but_diminishing", inc=(200.0, 140.0, 260.0), el=(0.6, 0.4, 0.8)))
    f = run(tmp)["facts"]
    assert f["verdict"]["label"] == "마진에 따라 다름"
    assert f["margin_line"].startswith("브랜드의 손익분기 ROAS(마진으로 본전이 되는 ROAS)가 140%보다 낮으면 늘리는 쪽, 260%보다 높으면 줄이는 쪽입니다.")


def test_decrease_keeps_one_decimal_when_rounding_would_reach_100(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response("decrease", "incremental_below_breakeven", inc=(60.0, 20.4, 99.6)))
    assert run(tmp)["facts"]["verdict"]["reason"] == (
        "광고비 수준이 바뀐 2번을 합치면 추가로 쓴 광고비가 매출로 20% ~ 99.6%만 돌아왔습니다(증분 ROAS, 100% 미만).")


def test_values_at_the_thresholds_never_read_as_the_other_side(tmp_path):
    tmp = str(tmp_path)
    # 도구는 반올림 전 값으로 판정하고 ROAS는 소수 한 자리, 탄력성은 셋째 자리로 보낸다. 99.96은 100.0으로 오므로
    # 「100%」로 쓰면 "100%로 100% 미만"이 된다. 1.0으로 온 탄력성(0.9996)도 같다.
    save(tmp, {}, response("depends_on_margin", "profitable_but_diminishing", inc=(150.0, 100.0, 180.0),
                           el=(0.7, 0.4, 0.996)))
    assert run(tmp)["facts"]["verdict"]["reason"].endswith(
        "증분 ROAS가 약 100% ~ 180%로 100% 이상이지만, 매출은 광고비보다 덜 늘었습니다(탄력성 0.40 ~ 0.996, 1 미만).")
    save(tmp, {}, response("explore_decrease", "inconclusive", inc=(130.0, 70.0, 190.0), el=(0.7, 0.4, 1.0),
                           recent_roas=100.0, exploration=explore("decrease", 0.1, 100_000.0, 99_960.0)), n=2)
    reason = run(tmp)["facts"]["verdict"]["reason"]
    assert reason.endswith("최근 14일 ROAS가 약 100%로 100% 미만이라 줄여 보는 쪽을 제안합니다.")
    save(tmp, {}, response("depends_on_margin", "profitable_but_diminishing", inc=(150.0, 110.0, 180.0),
                           el=(0.7, 0.4, 1.0)), n=3)
    assert "(탄력성 0.40 ~ 약 1, 1 미만)" in run(tmp)["facts"]["verdict"]["reason"]


def test_metric_arguments_pick_the_response_and_go_into_the_missing_call(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {"cost_metric": "광고비"}, response())
    assert "facts" in run(tmp, "--cost-metric", "광고비")
    assert run(tmp, "--cost-metric", "광고비", "--revenue-metric", "매출_AB")["missing"] == [
        {"tool": "get_campaign_budget_direction", "brand_name": BRAND, "campaign_name": CAMPAIGN,
         "cost_metric": "광고비", "revenue_metric": "매출_AB"}]


def test_a_raise_test_above_100_roas_has_a_margin_band(tmp_path):
    tmp = str(tmp_path)
    # 하루 100,000 → 110,000. 손익분기 매출 300,000 + 10,000 = 310,000, 비례 매출 300,000 × 1.1 = 330,000
    save(tmp, {}, response("explore_increase", "inconclusive", inc=(130.0, 70.0, 190.0),
                           exploration=explore("increase", 0.1, 100_000.0, 300_000.0)))
    f = run(tmp)["facts"]
    assert f["verdict"]["reason"] == ("광고비 수준이 바뀐 2번을 합치면 증분 ROAS가 70% ~ 190%로 100%에 걸쳐 있어 방향을 정하지 못했습니다. "
                                      "최근 14일 ROAS가 250%로 100% 이상이라 늘려 보는 쪽을 제안합니다.")
    x = f["exploration"]
    assert x["label"] == "하루 예산 10% 올려 보기"
    assert x["plan"] == ("하루 광고비를 기준 수준(광고비를 쓴 최근 28일 평균) ₩100,000에서 ₩110,000로 21일 동안 올려 쓴 뒤, "
                         "같은 기간 원래대로 되돌려 비교합니다.")
    assert x["reading"] == ("시험 기간 하루 평균 매출이 ₩310,000 미만이면 원래 예산이 낫고, ₩330,000 이상이면 올린 예산이 낫습니다. "
                            "그 사이면 마진에 따라 다릅니다. 비교 기준인 같은 28일의 하루 평균 매출은 ₩300,000입니다.")
    assert x["cautions"] == []


def test_a_cut_test_below_100_roas_is_read_at_the_break_even_alone(tmp_path):
    tmp = str(tmp_path)
    # 하루 100,000 → 80,000, 매출 50,000. 손익분기 매출 50,000 − 20,000 = 30,000, 비례 매출 50,000 × 0.8 = 40,000.
    # 30,000보다 많으면 줄인 20,000원이 매출 20,000원 미만을 잃은 것(증분 ROAS 100% 미만)이라 줄인 예산,
    # 30,000 이하면 증분 ROAS 100% 이상이고 매출이 40% 넘게 줄어 탄력성도 1 이상이라 원래 예산이다.
    save(tmp, {}, response("explore_decrease", "too_few_events", usable=1, inc=None, el=None, recent_roas=50.0,
                           exploration=explore("decrease", 0.2, 100_000.0, 50_000.0, ["noisy_revenue"], 140, 28)))
    f = run(tmp)["facts"]
    assert f["verdict"]["reason"] == ("하루 광고비가 바뀌기 전과 후의 매출을 비교할 수 있는 경우가 1번뿐입니다(2번 이상 필요). 그래서 늘릴지 줄일지 정하지 못했습니다. "
                                      "최근 14일 ROAS가 50%로 100% 미만이라 줄여 보는 쪽을 제안합니다.")
    x = f["exploration"]
    assert x["label"] == "하루 예산 20% 내려 보기"
    assert x["reading"].startswith("시험 기간 하루 평균 매출이 ₩30,000보다 많으면 줄인 예산이 낫고, 그 이하면 원래 예산이 낫습니다.")
    assert x["cautions"] == ["이 캠페인은 하루 매출의 오르내림이 커서, 이 폭의 차이를 가려내려면 140일쯤 필요합니다. "
                             "28일 시험으로는 결론이 나지 않을 가능성이 큽니다."]


def test_a_cut_test_above_100_roas_has_a_margin_band(tmp_path):
    tmp = str(tmp_path)
    # 하루 100,000 → 90,000, 매출 300,000. 손익분기 매출 300,000 − 10,000 = 290,000, 비례 매출 270,000
    save(tmp, {}, response("explore_decrease", "too_few_events", usable=0, inc=None, el=None,
                           exploration=explore("decrease", 0.1, 100_000.0, 300_000.0)))
    assert run(tmp)["facts"]["exploration"]["reading"].startswith(
        "시험 기간 하루 평균 매출이 ₩290,000보다 많으면 줄인 예산이 낫고, ₩270,000 이하면 원래 예산이 낫습니다. 그 사이면 마진에 따라 다릅니다.")


def test_a_cut_that_saves_more_than_all_the_revenue_needs_no_reading(tmp_path):
    tmp = str(tmp_path)
    # 하루 100,000 → 70,000이면 30,000을 아낀다. 매출 20,000을 모두 잃어도 그보다 적다(손익분기 매출 −10,000).
    save(tmp, {}, response("explore_decrease", "too_few_events", usable=0, inc=None, el=None, recent_roas=20.0,
                           exploration=explore("decrease", 0.3, 100_000.0, 20_000.0)))
    assert run(tmp)["facts"]["exploration"]["reading"] == (
        "하루 평균 매출 ₩20,000을 모두 잃더라도 아끼는 광고비 ₩30,000보다 적으므로, 매출만 보면 시험 결과와 상관없이 줄인 예산이 낫습니다.")


def test_a_cut_that_saves_exactly_the_revenue_is_still_read_by_revenue(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response("explore_decrease", "too_few_events", usable=0, inc=None, el=None, recent_roas=30.0,
                           exploration=explore("decrease", 0.3, 100_000.0, 30_000.0)))
    assert run(tmp)["facts"]["exploration"]["reading"].startswith("시험 기간 하루 평균 매출이 ₩0보다 많으면 줄인 예산이 낫고,")


def test_a_campaign_without_recent_revenue_is_not_read_by_revenue(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response("explore_decrease", "too_few_events", usable=0, inc=None, el=None, recent_roas=0.0,
                           exploration=explore("decrease", 0.3, 325_142.0, 0.0, ["noisy_revenue"], None, 28)))
    x = run(tmp)["facts"]["exploration"]
    assert x["reading"] == ("최근 28일에 잡힌 매출이 없어 시험 결과를 매출로 읽을 수 없습니다. 매출이 목표인 캠페인이면 전환이 제대로 측정되는지부터 확인하고, "
                            "인지도처럼 매출이 목표가 아닌 캠페인이면 이 제안을 쓰지 마세요.")
    assert x["cautions"] == []


def test_a_change_names_the_past_sizes_their_median_and_the_untried_level(tmp_path):
    tmp = str(tmp_path)
    # 과거 증액 82% · 130% · 538%의 중앙값 130%. 지금 200,000에서 460,000, 써 본 최고 수준 300,000을 넘지만 한도(500,000) 안이다.
    resp = response(changes=[change("increase", 1.3, 460_000.0, ["2026-01-05", "2026-03-01", "2026-05-01"], "median_past_change",
                                    ["beyond_tried_level"], limit_daily_cost=500_000.0)])
    resp["events"] = [raised("2026-01-05", 100_000.0, 638_000.0), raised("2026-03-01", 100_000.0, 182_000.0),
                      raised("2026-05-01", 100_000.0, 230_000.0)]
    save(tmp, {}, resp)
    out = run(tmp)
    (item,) = out["facts"]["change"]["items"]
    assert item == {
        "label": "하루 예산 130% 올리기",
        "plan": "하루 광고비를 최근 14일 평균 ₩200,000에서 ₩460,000으로 올려 씁니다.",
        "source": "이 캠페인이 과거에 예산을 올린 3번의 변동폭(82% · 130% · 538%)의 중앙값은 130%입니다.",
        "limit": None,
        "cautions": ["바꾼 뒤 금액(₩460,000)은 조회 기간에 14일 평균으로 써 본 적 없는 수준입니다. 결과가 과거와 다를 수 있습니다."]}
    with open(out["out"], encoding="utf-8") as fh:
        page = fh.read()
    assert all(t in page for t in ("다음 변경폭", item["label"], item["plan"], item["source"], item["cautions"][0]))


def test_a_change_held_back_says_what_the_past_size_would_reach_and_where_it_stops(tmp_path):
    tmp = str(tmp_path)
    # 과거 증액은 100,000 → 200,000 한 번(100%). 지금 200,000에서 그대로면 400,000인데 써 본 최고 수준이 250,000이고,
    # 읽을 수 있는 가장 작은 폭이 20%라 250,000 × 1.2 = 300,000에서 멈춘다. 지금에서 50% 올리는 것이다.
    save(tmp, {}, response(changes=[change("increase", 0.5, 300_000.0, ["2026-03-01"], "median_past_change",
                                           ["step_limited", "beyond_tried_level"], method_step=1.0, tried=250_000.0,
                                           limit_daily_cost=300_000.0)]))
    out = run(tmp)
    (item,) = out["facts"]["change"]["items"]
    assert item["label"] == "하루 예산 50% 올리기"
    assert item["plan"] == "하루 광고비를 최근 14일 평균 ₩200,000에서 ₩300,000으로 올려 씁니다."
    assert item["source"] == "이 캠페인이 과거에 예산을 올린 것은 2026-03-01 한 번이고, 그때 폭이 100%였습니다."
    assert item["limit"] == ("그 폭대로면 ₩400,000이지만, 14일 평균으로 써 본 가장 높은 수준은 ₩250,000입니다. 써 본 적 없는 금액대로는 "
                             "14일 안에 결과를 읽을 수 있는 가장 작은 폭(20%)만 더 나가도록 ₩300,000까지만 올립니다.")
    assert item["cautions"] == [], "the limit sentence already says the amount is untried"
    with open(out["out"], encoding="utf-8") as fh:
        assert item["limit"] in fh.read()


def test_a_cut_held_back_stops_above_the_lowest_level_tried(tmp_path):
    tmp = str(tmp_path)
    # 지금 200,000에서 60% 내리면 80,000. 써 본 최저 수준 150,000에서 20% 아래인 120,000에서 멈춘다(40% 내림).
    save(tmp, {}, response("decrease", "incremental_below_breakeven", inc=(60.0, 20.0, 90.0),
                           changes=[change("decrease", 0.4, 120_000.0, cautions=["step_limited", "beyond_tried_level"],
                                           method_step=0.6, tried=150_000.0, limit_daily_cost=120_000.0)]))
    (item,) = run(tmp)["facts"]["change"]["items"]
    assert item["label"] == "하루 예산 40% 내리기"
    assert item["limit"] == ("그 폭대로면 ₩80,000이지만, 14일 평균으로 써 본 가장 낮은 수준은 ₩150,000입니다. 써 본 적 없는 금액대로는 "
                             "14일 안에 결과를 읽을 수 있는 가장 작은 폭(20%)만 더 나가도록 ₩120,000까지만 내립니다.")


def test_a_change_held_by_the_tail_step_says_how_far_past_the_level_tried_it_goes(tmp_path):
    tmp = str(tmp_path)
    # 올릴 때: 지금 200,000에서 100% 올리면 400,000. 써 본 최고 수준 240,000의 4/3배인 320,000에서 멈춘다(60% 올림).
    save(tmp, {}, response(changes=[change("increase", 0.6, 320_000.0, cautions=["step_limited", "beyond_tried_level"],
                                           method_step=1.0, tried=240_000.0, limit="tail_step_beyond_tried",
                                           limit_daily_cost=320_000.0)]))
    (item,) = run(tmp)["facts"]["change"]["items"]
    assert item["label"] == "하루 예산 60% 올리기"
    assert item["limit"] == ("그 폭대로면 ₩400,000이지만, 14일 평균으로 써 본 가장 높은 수준은 ₩240,000입니다. 써 본 적 없는 금액대로는 "
                             "한 번에 그 수준에서 33%까지만 벗어나도록 ₩320,000까지만 올립니다.")
    # 내릴 때: 60% 내리면 80,000. 써 본 최저 수준 160,000의 3/4배인 120,000에서 멈춘다(40% 내림).
    save(tmp, {}, response("decrease", "incremental_below_breakeven", inc=(60.0, 20.0, 90.0),
                           changes=[change("decrease", 0.4, 120_000.0, cautions=["step_limited", "beyond_tried_level"],
                                           method_step=0.6, tried=160_000.0, limit="tail_step_beyond_tried",
                                           limit_daily_cost=120_000.0)]), n=2)
    (item,) = run(tmp)["facts"]["change"]["items"]
    assert item["limit"] == ("그 폭대로면 ₩80,000이지만, 14일 평균으로 써 본 가장 낮은 수준은 ₩160,000입니다. 써 본 적 없는 금액대로는 "
                             "한 번에 그 수준에서 25%까지만 벗어나도록 ₩120,000까지만 내립니다.")


def test_a_margin_verdict_gives_one_change_for_each_direction(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response("depends_on_margin", "profitable_but_diminishing", inc=(200.0, 140.0, 260.0), el=(0.6, 0.4, 0.8),
                           changes=[change("increase", 0.1, 220_000.0), change("decrease", 0.2, 160_000.0, tried=100_000.0)]))
    up, down = run(tmp)["facts"]["change"]["items"]
    assert (up["label"], down["label"]) == ("하루 예산 10% 올리기", "하루 예산 20% 내리기")
    assert down["plan"] == "하루 광고비를 최근 14일 평균 ₩200,000에서 ₩160,000으로 내려 씁니다."
    assert down["source"].startswith("과거에 같은 방향으로 예산을 바꾼 적 가운데 전후 매출을 비교할 수 있는 경우가 없어")
    assert (down["limit"], down["cautions"]) == (None, [])


def test_a_method_or_limit_the_script_does_not_know_still_gives_the_amounts(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response(changes=[change("increase", 0.15, 230_000.0, method="some_new_method")]))
    (item,) = run(tmp)["facts"]["change"]["items"]
    assert item["label"] == "하루 예산 15% 올리기" and item["source"] is None
    save(tmp, {}, response(changes=[change("increase", 0.5, 300_000.0, method="some_new_method", cautions=["step_limited"],
                                           method_step=1.0, tried=250_000.0, limit="some_new_limit",
                                           limit_daily_cost=300_000.0)]), n=2)
    (item,) = run(tmp)["facts"]["change"]["items"]
    assert item["limit"] == "그 폭대로면 ₩400,000이지만, 14일 평균으로 써 본 가장 높은 수준(₩250,000)을 벗어나는 금액대라 ₩300,000까지만 올립니다."


def test_an_undecided_verdict_has_no_change(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response("explore_increase", "inconclusive", inc=(130.0, 70.0, 190.0),
                           exploration=explore("increase", 0.1, 100_000.0, 300_000.0)))
    out = run(tmp)
    assert out["facts"]["change"] is None
    with open(out["out"], encoding="utf-8") as fh:
        assert "다음 변경폭" not in fh.read()


def test_one_pass_of_a_season_says_the_season_cannot_be_compared(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response(winters=1, summers=2))
    s = run(tmp)["facts"]["seasons"]
    assert s["comparable"] is False and s["note"].startswith("이 기간에 겨울이 1번, 여름이 2번 들어 있습니다.")
    save(tmp, {}, response(winters=2, summers=2), n=2)
    s = run(tmp)["facts"]["seasons"]
    assert s["comparable"] is True and s["note"] is None


def test_no_comparable_change_says_whether_spend_ever_changed(tmp_path):
    tmp = str(tmp_path)
    d = response("explore_decrease", "too_few_events", usable=0, inc=None, el=None, recent_roas=50.0,
                 exploration=explore("decrease", 0.2, 100_000.0, 50_000.0))
    d["events"] = d["events"][1:]
    save(tmp, {}, d)
    assert run(tmp)["facts"]["verdict"]["reason"].startswith(
        "하루 광고비가 뚜렷하게 바뀐 적이 1번 있지만, 바뀌기 전과 후의 매출을 비교할 수 있는 경우가 없습니다. 그래서 늘릴지 줄일지 정하지 못했습니다.")
    d["events"] = []
    save(tmp, {}, d)
    assert run(tmp)["facts"]["verdict"]["reason"].startswith(
        "조회 기간에 하루 광고비가 뚜렷하게 바뀐 적이 없어, 예산을 바꾸면 매출이 어떻게 달라지는지 비교할 수 없습니다. 그래서 늘릴지 줄일지 정하지 못했습니다.")
