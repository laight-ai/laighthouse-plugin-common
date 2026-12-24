"""campaign-budget-direction 스킬: 저장된 get_campaign_budget_direction 응답을 손익분기 ROAS 와 견줘 2단계 판정 · 변경폭 · 시험 읽는 법 · 보고서를 만드는지 검사한다.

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


def save_fees(tmp, fees, fee_basis="net"):
    """수수료율을 읽는 get_ad_performance 응답. 스크립트는 마지막으로 광고비를 쓴 달(2026-12)을 조회하라고 한다."""
    folder = os.path.join(tmp, "laighthouse_mcp_responses", "s1")
    with open(os.path.join(folder, "900.json"), "w", encoding="utf-8") as f:
        json.dump({"tool_name": "mcp__laighthouse__get_ad_performance",
                   "tool_input": {"brand_name": BRAND, "start_date": "2026-12-01", "end_date": "2026-12-14",
                                  "time_grain": "month", "group_by": ["media"]}, "saved_at": time.time() + 900,
                   "response": json.dumps({"fee_basis": fee_basis, "fees": fees}, ensure_ascii=False)}, f)


def facts(tmp_path, resp, *args):
    tmp = str(tmp_path)
    save(tmp, {}, resp)
    return run(tmp, "--no-fees", *args)["facts"]


ABOVE = dict(inc=(550.0, 450.0, 700.0), recent_roas=500.0)   # 최근 ROAS도 증분 ROAS 범위도 400% 이상
NEXT = ("가장 알맞은 금액이 아니라 다음 한 번의 변경폭입니다. 바꾼 뒤 14일이 지나면 결과를 다시 확인하고, "
        "한 번 더 바꾸려면 앞 변경에서 28일을 띄웁니다. 그래야 변경마다 효과를 따로 잴 수 있습니다.")


def test_recent_roas_below_the_breakeven_is_a_cut_without_reading_the_events(tmp_path):
    # 최근 ROAS 250% < 400%. 하루 200,000 × 0.8 = 160,000. 250%는 손익분기의 절반(200%) 이상이라 기본 폭 20%.
    f = facts(tmp_path, response(recent_roas=250.0))
    v = f["verdict"]
    assert (v["code"], v["rule"], v["label"]) == ("decrease", "below_breakeven", "줄이는 쪽")
    assert v["step1"] == "최근 14일 ROAS가 250%로 손익분기 ROAS 400%에 못 미칩니다. 지금 쓰는 광고비가 이익을 남기지 못하고 있습니다."
    assert v["step2"] == "1단계에서 손익분기를 넘지 못해 증액은 따지지 않습니다."
    assert v["question"] is None and v["no_proposal"] == [] and f["exploration"] is None and f["keep"] is None
    c = f["change"]
    assert c["label"] == "하루 예산 20% 내리기"
    assert c["plan"] == "하루 광고비를 최근 14일 평균 ₩200,000에서 ₩160,000으로 내려 씁니다."
    assert c["source"] == "기본 폭인 20%로 잡았습니다." and c["next"] == NEXT
    assert f["events"] == {"usable": 2, "listed": 2, "excluded": {"앞뒤 구간에 광고비를 쓴 날이 10일 미만": 1}}


def test_a_cut_far_below_the_breakeven_takes_the_large_step(tmp_path):
    # 최근 ROAS 150% < 손익분기의 절반 200%. 200,000 × 0.7 = 140,000.
    c = facts(tmp_path, response(recent_roas=150.0))["change"]
    assert c["label"] == "하루 예산 30% 내리기" and "₩140,000으로 내려" in c["plan"]
    assert c["source"] == "최근 ROAS(150%)가 손익분기 ROAS의 절반(200%)에도 못 미쳐 큰 폭인 30%로 잡았습니다."


def test_a_below_breakeven_cut_says_when_the_past_raises_paid(tmp_path):
    f = facts(tmp_path, response(inc=(550.0, 450.0, 700.0), recent_roas=250.0))
    assert f["verdict"]["step2"].endswith(
        "다만 광고비 수준이 바뀐 2번을 합치면 증분 ROAS는 450% ~ 700%로 손익분기 이상이었습니다. "
        "두 결과가 엇갈리므로 최근 ROAS가 일시적으로 떨어진 것인지 먼저 확인하세요.")


def test_an_incremental_range_above_the_breakeven_is_a_raise(tmp_path):
    # 범위의 가장 낮은 값 450%는 손익분기의 1.5배(600%) 미만이라 기본 폭. 200,000 × 1.2 = 240,000.
    f = facts(tmp_path, response(**ABOVE))
    v = f["verdict"]
    assert (v["code"], v["rule"], v["label"]) == ("increase", "incremental_above_breakeven", "늘리는 쪽")
    assert v["step1"] == "최근 14일 ROAS가 500%로 손익분기 ROAS 400% 이상입니다."
    assert v["step2"] == ("광고비 수준이 바뀐 2번을 합치면 추가로 쓴 광고비의 증분 ROAS가 450% ~ 700%로 손익분기 ROAS 400% 이상입니다. "
                          "더 쓴 광고비도 이익을 남겼습니다.")
    assert v["border"] is None and v["question"] is None
    assert f["change"]["label"] == "하루 예산 20% 올리기"
    assert f["change"]["plan"] == "하루 광고비를 최근 14일 평균 ₩200,000에서 ₩240,000으로 올려 씁니다."


def test_a_raise_far_above_the_breakeven_takes_the_large_step(tmp_path):
    # 범위의 가장 낮은 값 650% ≥ 600%. 200,000 × 1.3 = 260,000.
    c = facts(tmp_path, response(inc=(800.0, 650.0, 900.0), recent_roas=500.0))["change"]
    assert c["label"] == "하루 예산 30% 올리기" and "₩260,000으로 올려" in c["plan"]
    assert c["source"] == "증분 ROAS 범위의 가장 낮은 값(650%)도 손익분기 ROAS의 1.5배(600%) 이상이라 큰 폭인 30%로 잡았습니다."


def test_an_amount_never_run_at_keeps_the_step_and_warns(tmp_path):
    # 도구가 써 본 수준을 주지 않으면 일별 광고비(200,000 · 150,000)의 평균 175,000을 쓴다. 240,000은 그보다 높다.
    c = facts(tmp_path, response(**ABOVE))["change"]
    assert c["cautions"] == ["바꾼 뒤 금액(₩240,000)은 조회 기간에 14일 평균으로 써 본 적 없는 수준입니다. 결과가 과거와 다를 수 있습니다."]
    tried = change("increase", 0.2, 240_000.0, tried=300_000.0)
    assert facts(tmp_path, response(changes=[tried], **ABOVE))["change"]["cautions"] == []


def test_recent_roas_near_the_breakeven_is_marked_and_takes_the_small_step(tmp_path):
    # 420%는 400%의 ±10%(360 ~ 440) 안. 200,000 × 1.1 = 220,000.
    f = facts(tmp_path, response(inc=(550.0, 450.0, 700.0), recent_roas=420.0))
    assert f["verdict"]["label"] == "늘리는 쪽 (경계)"
    assert f["verdict"]["border"].startswith("최근 ROAS 420%가 손익분기 ROAS의 ±10%(360% ~ 440%) 안에 있는 「경계」입니다.")
    assert f["change"]["label"] == "하루 예산 10% 올리기" and "₩220,000으로 올려" in f["change"]["plan"]
    assert f["change"]["source"] == "최근 ROAS가 손익분기 ROAS 근처(경계)라 작은 폭인 10%로 잡았습니다."
    assert facts(tmp_path, response(inc=(550.0, 450.0, 700.0), recent_roas=441.0))["verdict"]["border"] is None


def test_a_value_just_under_the_breakeven_never_reads_as_reaching_it(tmp_path):
    f = facts(tmp_path, response(recent_roas=399.6))
    assert f["verdict"]["code"] == "decrease" and "ROAS가 399.6%로 손익분기 ROAS 400%에 못 미칩니다" in f["verdict"]["step1"]


def test_an_incremental_range_below_the_breakeven_is_a_cut_that_asks(tmp_path):
    f = facts(tmp_path, response(inc=(300.0, 250.0, 350.0), recent_roas=500.0))
    v = f["verdict"]
    assert (v["code"], v["rule"], v["label"]) == ("decrease", "incremental_below_breakeven", "줄이는 쪽")
    assert v["step2"] == ("광고비 수준이 바뀐 2번을 합치면 추가로 쓴 광고비의 증분 ROAS가 250% ~ 350%로 손익분기 ROAS 400% 미만입니다. "
                          "캠페인 전체로는 이익이 나지만, 과거에 추가로 쓴 광고비는 이익을 깎았습니다.")
    assert v["question"].endswith("예산을 줄일까요, 유지할까요?")
    assert f["change"]["label"] == "하루 예산 20% 내리기"


def test_a_range_across_the_breakeven_proposes_the_test_read_at_the_breakeven(tmp_path):
    # 하루 100,000 → 110,000, 기준 매출 300,000. 더 쓴 10,000원이 400%를 넘기려면 매출이 40,000원 늘어 340,000이어야 한다.
    f = facts(tmp_path, response(inc=(400.0, 250.0, 600.0), recent_roas=500.0, exploration=explore("increase", 0.1, 100_000.0, 300_000.0)))
    v = f["verdict"]
    assert (v["code"], v["rule"], v["label"]) == ("explore_increase", "inconclusive", "판단 보류 — 늘려 보는 시험 제안")
    assert v["step2"].endswith("증분 ROAS가 250% ~ 600%로 손익분기 ROAS 400%에 걸쳐 있어 방향을 정하지 못했습니다. 조금 늘려 보는 시험을 제안합니다.")
    assert f["change"] is None and f["keep"] is None
    x = f["exploration"]
    assert x["label"] == "하루 예산 10% 올려 보기"
    assert x["plan"] == "하루 광고비를 기준 수준(광고비를 쓴 최근 28일 평균) ₩100,000에서 ₩110,000로 21일 동안 올려 쓴 뒤, 같은 기간 원래대로 되돌려 비교합니다."
    assert x["reading"] == ("시험 기간 하루 평균 매출이 ₩340,000 이상이면 올린 예산이 낫고, 그보다 적으면 원래 예산이 낫습니다. "
                            "더 쓴 광고비가 손익분기 ROAS 400%를 넘기는 매출입니다. 비교 기준인 원래 수준의 하루 평균 매출은 ₩300,000입니다.")


def test_too_few_changes_proposes_a_test_from_the_recent_level_when_the_tool_gave_none(tmp_path):
    # 도구의 시험안이 줄이는 쪽이면 쓰지 않는다. 최근 하루 200,000 × 1.2 = 240,000, 매출 200,000 × 500% = 1,000,000.
    # 더 쓴 40,000원이 400%를 넘기려면 160,000원이 늘어 1,160,000이어야 한다.
    f = facts(tmp_path, response(usable=1, inc=None, el=None, recent_roas=500.0, exploration=explore("decrease", 0.2, 100_000.0, 50_000.0)))
    assert f["verdict"]["rule"] == "too_few_events"
    assert f["verdict"]["step2"] == ("하루 광고비가 바뀌기 전과 후의 매출을 비교할 수 있는 경우가 1번뿐이라(2번 이상 필요), "
                                     "광고비를 더 쓰면 매출이 얼마나 느는지 판단할 수 없습니다. 조금 늘려 보는 시험을 제안합니다.")
    x = f["exploration"]
    assert x["label"] == "하루 예산 20% 올려 보기"
    assert x["plan"].startswith("하루 광고비를 기준 수준(최근 14일 평균) ₩200,000에서 ₩240,000로 28일 동안 올려 쓴 뒤")
    assert x["reading"].startswith("시험 기간 하루 평균 매출이 ₩1,160,000 이상이면 올린 예산이 낫고")


def test_no_change_in_the_period_says_so(tmp_path):
    d = response(usable=0, inc=None, el=None, recent_roas=500.0)
    d["events"] = d["events"][1:]
    assert facts(tmp_path, d)["verdict"]["step2"].startswith("하루 광고비가 뚜렷하게 바뀐 적이 1번 있지만 전후 매출을 비교할 수 있는 경우가 없어, ")
    d["events"] = []
    assert facts(tmp_path, d)["verdict"]["step2"].startswith("조회 기간에 하루 광고비가 뚜렷하게 바뀐 적이 없어, ")


def test_revenue_too_noisy_to_test_keeps_the_budget_instead(tmp_path):
    noisy = explore("increase", 0.3, 100_000.0, 300_000.0, ["noisy_revenue"], 140, 28)
    f = facts(tmp_path, response(inc=(400.0, 250.0, 600.0), recent_roas=500.0, exploration=noisy))
    assert f["verdict"]["label"] == "판단 보류 — 지금 예산 유지"
    assert f["verdict"]["step2"].endswith("방향을 정하지 못했습니다. 지금 예산을 유지하는 쪽을 제안합니다.")
    assert f["exploration"] is None and f["change"] is None
    assert f["keep"] == {"label": "지금 예산 유지하기", "plan": "하루 광고비를 지금 수준인 ₩200,000로 유지하세요.",
                         "source": "하루 매출의 오르내림이 커서, 예산을 올려 시험해도 28일 안에는 효과가 있었는지 가려내기 어렵습니다.",
                         "next": "14일이 지난 뒤 다시 확인하세요."}


def test_the_breakeven_is_assumed_until_the_user_names_one(tmp_path):
    f = facts(tmp_path, response(recent_roas=250.0))
    assert f["breakeven"]["roas"] == "400%" and f["breakeven"]["assumed"] is True
    assert f["breakeven"]["line"].startswith("광고주의 비용 구조를 알 수 없어 공헌이익률을 25%로 가정했습니다. 이 경우 ROAS가 400% 이상이어야 손익분기를 넘깁니다.")
    assert "캠페인 유형을 구분하지 않고 손익분기 ROAS 400%를 똑같이 적용했습니다" in f["breakeven"]["scope_note"]
    # 같은 응답이 손익분기 200%에서는 늘리는 쪽이다: 최근 250% ≥ 200%, 증분 범위 250 ~ 350% ≥ 200%.
    named = facts(tmp_path, response(inc=(300.0, 250.0, 350.0), recent_roas=250.0), "--breakeven-roas", "200")
    assert named["verdict"]["code"] == "increase"
    assert named["breakeven"] == {**named["breakeven"], "roas": "200%", "assumed": False, "line": "손익분기 ROAS는 말씀하신 200%로 계산했습니다."}
    margin = facts(tmp_path, response(inc=(300.0, 250.0, 350.0), recent_roas=250.0), "--margin", "50")
    assert margin["verdict"]["code"] == "increase"
    assert margin["breakeven"]["line"] == "말씀하신 공헌이익률 50%에 따라 손익분기 ROAS를 200%로 계산했습니다(100 ÷ 50)."


def test_net_amounts_are_read_gross_with_the_fee_of_the_last_spend_month(tmp_path):
    tmp = str(tmp_path)
    # Net 응답: 하루 200,000, 최근 ROAS 625%, 증분 750% (625 ~ 1,000). 마크업 25%면 Gross ÷ Net = 1.25.
    # Gross: 하루 250,000, 최근 ROAS 500%, 증분 범위 500 ~ 800% → 늘리는 쪽, 기본 폭. 250,000 × 1.2 = 300,000(Net 200,000 → 240,000).
    save(tmp, {}, response(inc=(750.0, 625.0, 1000.0), recent_roas=625.0))
    assert run(tmp)["missing"] == [{"tool": "get_ad_performance", "brand_name": BRAND, "start_date": "2026-12-01",
                                    "end_date": "2026-12-14", "time_grain": "month", "group_by": ["media"]}]
    save_fees(tmp, [{"media": "메타", "month": "2026-12", "fee_mode": "markup", "rate": 25.0}])
    f = run(tmp)["facts"]
    assert f["verdict"]["step1"] == "최근 14일 ROAS가 500%로 손익분기 ROAS 400% 이상입니다."
    assert "증분 ROAS가 500% ~ 800%로" in f["verdict"]["step2"]
    assert f["change"]["plan"] == ("하루 광고비를 최근 14일 평균 ₩250,000에서 ₩300,000으로 올려 씁니다. "
                                   "수수료를 뺀 Net 금액으로는 ₩200,000에서 ₩240,000입니다. 매체에 예산을 설정할 때는 이 금액을 쓰세요.")
    assert f["fee"] == {"basis": "Gross(대행 수수료 포함)", "warning": False,
                        "line": "대행 수수료를 포함한 Gross 광고비로 계산했습니다(2026-12 기준 마크업 25%). 이 수수료율을 전체 기간에 똑같이 적용했습니다."}
    assert f["campaign"]["fee_basis"] == "Gross(대행 수수료 포함)"
    # 커미션 20%도 Gross ÷ Net = 1 ÷ (1 − 0.2) = 1.25 다.
    save_fees(tmp, [{"media": "메타", "month": "2026-12", "fee_mode": "commission", "rate": 20.0}])
    f = run(tmp)["facts"]
    assert f["current"]["recent_daily_cost"] == "₩250,000" and "커미션 20%" in f["fee"]["line"]


def test_without_a_fee_for_the_media_it_stays_net_and_warns(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response(**ABOVE))
    save_fees(tmp, [{"media": "구글", "month": "2026-12", "fee_mode": "markup", "rate": 25.0}])
    f = run(tmp)["facts"]
    assert f["current"]["recent_daily_cost"] == "₩200,000"
    assert f["fee"]["basis"] == "Net(대행 수수료 제외)" and f["fee"]["warning"] is True
    assert f["fee"]["line"].startswith("⚠️ 이 매체에 설정된 대행 수수료가 없어 수수료를 뺀 Net 광고비로 계산했습니다.")


def test_amounts_the_tool_already_gave_gross_are_not_called_net(tmp_path):
    d = response(**ABOVE)
    d["campaign"]["fee_basis"] = "gross"
    f = facts(tmp_path, d)
    assert f["fee"] == {"basis": "Gross(대행 수수료 포함)", "warning": False, "line": "대행 수수료를 포함한 Gross 광고비로 계산했습니다."}
    assert f["current"]["recent_daily_cost"] == "₩200,000"


def test_brand_search_gets_a_verdict_but_no_change(tmp_path):
    d = response(**ABOVE)
    d["campaign"]["media"] = "네이버 BRS"
    f = facts(tmp_path, d)
    assert f["verdict"]["label"] == "늘리는 쪽" and f["change"] is None and f["verdict"]["border"] is None
    (line,) = f["verdict"]["no_proposal"]
    assert line.startswith("브랜드 검색은 계약한 금액으로 운영하는 정액제 광고라 계약 기간 중에는 예산을 늘리거나 줄일 수 없습니다.")


def test_a_campaign_not_running_gets_the_level_to_restart_at(tmp_path):
    # 조회 마지막 날 2026-12-14, 마지막으로 광고비를 쓴 날 2026-11-30: 14일 동안 쓰지 않았다.
    d = response(recent_roas=250.0)
    d["campaign"]["last_spend_date"] = "2026-11-30"
    f = facts(tmp_path, d)
    assert f["change"] is None and f["verdict"]["label"] == "줄이는 쪽"
    assert f["verdict"]["step1"] == "마지막으로 집행한 14일 ROAS가 250%로 손익분기 ROAS 400%에 못 미칩니다. 당시 쓴 광고비가 이익을 남기지 못했습니다."
    assert f["verdict"]["no_proposal"] == [
        "현재 집행하지 않는 캠페인입니다(마지막으로 광고비를 쓴 날 2026-11-30). 위 판정은 마지막으로 집행한 기간의 실적으로 낸 참고용입니다. "
        "다시 집행한다면 마지막 집행 수준인 하루 ₩200,000보다 낮게 시작하고, 14일이 지난 뒤 다시 확인해 늘릴지 줄일지 정하세요."]
    d["campaign"]["last_spend_date"] = "2026-12-01"
    assert facts(tmp_path, d)["verdict"]["no_proposal"] == []


def test_fewer_than_14_spend_days_is_too_early_to_judge(tmp_path):
    d = response(**ABOVE)
    d["campaign"]["spend_days"] = 13
    f = facts(tmp_path, d)
    assert f["verdict"]["label"] == "아직 판단하기 이릅니다" and f["change"] is None
    assert f["verdict"]["no_proposal"][0].startswith("아직 판단하기 이릅니다. 조회 기간에 광고비를 쓴 날이 13일뿐이고(14일 이상 필요)")
    d["campaign"]["spend_days"] = 14
    assert facts(tmp_path, d)["verdict"]["label"] == "늘리는 쪽"


def test_roas_under_one_percent_points_at_conversion_tracking(tmp_path):
    f = facts(tmp_path, response(recent_roas=0.5))
    assert f["change"] is None
    assert f["verdict"]["no_proposal"][0].startswith("ROAS가 1%도 되지 않아 매출이 제대로 잡히지 않는 것으로 보입니다.")


def test_the_page_shows_both_steps_the_notes_and_the_events(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {"media": "메타"}, response(inc=(300.0, 250.0, 350.0), recent_roas=500.0))
    out = run(tmp, "--media", "메타", "--no-fees")
    assert out["out"] == os.path.join(tmp, "Downloads", "laighthouse-reports",
                                      "방향브랜드_budget-direction_메타_봄_기획전_2025-01-01_2026-12-14.html")
    with open(out["out"], encoding="utf-8") as fh:
        page = fh.read()
    assert "<span class='tag down'>줄이는 쪽</span>" in page and "<h2>판정</h2></div>" in page
    assert "1단계 · 지금 손익분기를 넘는가" in page and "2단계 · 더 쓴 광고비도 손익분기를 넘는가" in page
    assert "<h2>감안할 점</h2>" in page and "공헌이익률을 25%로 가정했습니다" in page and "예산을 줄일까요, 유지할까요?" in page
    # 사건 표: 늘린 사건은 「늘림」, 하루 광고비 앞 → 뒤, 뺀 사건은 이유
    assert "<td class=l>늘림</td><td>₩100,000 → ₩200,000</td>" in page
    assert "<td class=l>줄임</td>" in page and "판정에 씀" in page
    assert '"events": [{"n": 1, "day": "2026-03-01", "used": true' in page
    # 월별 값은 표로만 남고 차트에는 그리지 않는다
    assert "<summary>월별 표</summary>" in page and '"monthly"' not in page and "월별 경로" not in page
    assert 'const SEASONS = {winter:["겨울","--s-w"],transition:["환절기","--s-mid"],summer:["여름","--s-s"]};' in page


def test_metric_arguments_pick_the_response_and_go_into_the_missing_call(tmp_path):
    tmp = str(tmp_path)
    save(tmp, {}, response())
    assert run(tmp, "--cost-metric", "spending", "--no-fees")["missing"] == [
        {"tool": "get_campaign_budget_direction", "brand_name": BRAND, "campaign_name": CAMPAIGN, "cost_metric": "spending"}]
    save(tmp, {"cost_metric": "spending"}, response(), n=2)
    assert "facts" in run(tmp, "--cost-metric", "spending", "--no-fees")


def test_one_pass_of_a_season_says_the_season_cannot_be_compared(tmp_path):
    f = facts(tmp_path, response(winters=1, summers=2))
    assert f["seasons"]["comparable"] is False and f["seasons"]["note"].startswith("이 기간에 겨울이 1번, 여름이 2번 들어 있습니다.")
    assert facts(tmp_path, response())["seasons"]["note"] is None
