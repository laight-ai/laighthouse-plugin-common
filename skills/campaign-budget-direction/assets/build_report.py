#!/usr/bin/env python3
"""캠페인 예산 방향 보고서: 저장된 get_campaign_budget_direction 응답 → HTML 보고서(광고비–ROAS 산점도)와 채팅 답변에 쓸 문장.

사용법:
  python3 assets/build_report.py --brand <브랜드> --campaign <캠페인> [--media <매체>] [--start YYYY-MM-DD] [--end YYYY-MM-DD]
      [--cost-metric <지표>] [--revenue-metric <지표>] [--breakeven-roas <퍼센트> | --margin <퍼센트>] [--out <경로.html>]

--media · --start · --end · --cost-metric · --revenue-metric 은 도구에 준 인자와 같게 준다(주지 않았으면 빼고).
--breakeven-roas(손익분기 ROAS) · --margin(공헌이익률)은 사용자가 말했을 때 하나만 준다. 없으면 공헌이익률 25%(손익분기 ROAS 400%)로 가정한다.

판정은 도구의 verdict(기준 100% · 탄력성 1)를 쓰지 않고 여기서 2단계로 낸다:
  1단계 최근 ROAS가 손익분기 ROAS 미만이면 줄이는 쪽
  2단계 이상이면 증분 ROAS 범위를 같은 손익분기 ROAS와 견준다(전부 이상 = 늘리는 쪽, 전부 미만 = 줄이는 쪽, 걸치거나 근거 부족 = 판단 보류)

출력(JSON 한 줄):
- 응답이 아직 없으면 {"missing": [부를 호출]}(각 항목의 "tool"이 도구 이름이다). 예산 방향 응답을 읽은 뒤에는 수수료율을 볼 get_ad_performance 를 부르라고 한다
- 도구가 거절했으면 {"errors": [{"call", "response"}]}(response 는 도구가 보낸 메시지 첫 줄)
- 아니면 {"out": HTML 경로, "facts": {...}}. facts 의 문장은 채팅에 그대로 옮겨 쓴다.
"""
import argparse
import copy
import html
import json
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in (os.path.join(HERE, "..", "shared", "assets"),           # 스킬 폴더 안 사본(Cowork·ChatGPT)
              os.path.join(HERE, "..", "..", "..", "shared", "assets")):   # 플러그인 루트 · 공통 레포
    if os.path.exists(os.path.join(_cand, "saved_responses.py")):
        sys.path.insert(0, os.path.normpath(_cand))
        break
else:
    raise SystemExit("saved_responses.py를 찾을 수 없다 (shared/assets)")
import saved_responses as sr  # noqa: E402

TOOL = "get_campaign_budget_direction"
FEE_TOOL = "get_ad_performance"      # 대행 수수료율(fees)을 읽는다
VERDICT = {
    "increase": "늘리는 쪽",
    "decrease": "줄이는 쪽",
    "explore_increase": "판단 보류 — 늘려 보는 시험 제안",
    "keep": "판단 보류 — 지금 예산 유지",
}
# 전체 ROAS는 손익분기를 넘지만 증분 ROAS가 못 넘을 때만 묻는다. 판정은 「줄이는 쪽」 그대로다.
QUESTION = ("이익을 기준으로 보면 줄이는 쪽을 제안합니다. 다만 캠페인 전체로는 이익이 나고 있어, 매출 규모나 신규 고객 확보가 더 중요하면 "
            "지금 예산을 유지할 수도 있습니다. 예산을 줄일까요, 유지할까요?")
DEFAULT_MARGIN = 25.0      # 공헌이익률 가정(%). 손익분기 ROAS = 100 / 공헌이익률 = 400%
FALLBACK_TEST_STEP = 0.20  # 도구가 시험안을 주지 않았을 때 쓰는 시험 폭
TEST_DAYS = 28
STEP_BORDER, STEP_BASE, STEP_FAR = 0.10, 0.20, 0.30   # 다음 변경폭: 경계 · 기본 · 손익분기에서 크게 벗어남(운영 기준, 매체 공식 기준 아님)
FAR_UP, FAR_DOWN = 1.5, 0.5   # 손익분기 ROAS의 1.5배 이상이면 크게 넘은 것, 절반 미만이면 크게 못 미친 것
MIN_SPEND_DAYS = 14        # 광고비를 쓴 날이 이보다 적으면 「아직 판단하기 이릅니다」
PAUSED_DAYS = 14           # 조회 마지막 날까지 이만큼 광고비를 쓰지 않았으면 「현재 집행하지 않는 캠페인」
BORDER = 0.10              # 최근 ROAS가 손익분기 ROAS의 ±10% 안이면 「경계」로 표시한다
BREAKEVEN = 400.0          # main 이 인자로 바꾼다
SEASON = {"winter": "겨울", "transition": "환절기", "summer": "여름"}
EXCLUDED = {"few_spend_days": "앞뒤 구간에 광고비를 쓴 날이 10일 미만", "zero_revenue": "앞뒤 구간 중 매출이 0 이하",
            "flat_revenue": "매출이 변하지 않아 범위를 낼 수 없음"}


# ── 숫자 ────────────────────────────────────────────────────────────────
def won(v):
    return "₩{:,}".format(int(round(v)))


def pct(v):
    """ROAS · 증분 ROAS. 손익분기 ROAS와 견주는 값이라 반올림이 기준을 넘나들지 않게 한다. 기준과 정수로 같아 보이면 소수 한 자리로 쓴다."""
    if v != BREAKEVEN and round(v) == round(BREAKEVEN):
        return "{:,.1f}%".format(v)
    return "{:,}%".format(int(round(v)))


def num(v):
    """25.0 → 25, 33.3 → 33.3"""
    return "{:,}".format(round(v, 1)).replace(".0", "") if round(v, 1) == int(round(v, 1)) else "{:,}".format(round(v, 1))


def be():
    return num(BREAKEVEN) + "%"


def whole(v):
    """비율(0.26)을 변경폭 표기(26%)로."""
    return "{}%".format(int(round(v * 100)))


def pct_range(r):
    return "{} ~ {}".format(pct(r["low"]), pct(r["high"]))


def elasticity(v):
    """탄력성. 1과 견주는 값이라 pct 와 같은 까닭으로 1 근처는 받은 자릿수(소수 셋째)까지 쓰고, 딱 1.0은 「약 1」로 쓴다."""
    if v == 1:
        return "약 1"
    if round(v, 2) == 1:
        return "{:.3f}".format(v)
    return "{:.2f}".format(v)


def el_range(r):
    return "{} ~ {}".format(elasticity(r["low"]), elasticity(r["high"]))


# ── 판정 문장 ────────────────────────────────────────────────────────────
def decide(d):
    """2단계 판정. 1단계와 2단계 모두 같은 손익분기 ROAS와 견준다."""
    ev, cur = d["evidence"], d["current"]
    inc, n = ev["incremental_roas"], ev["usable_events"]
    days, roas = cur["recent_spend_days"], cur["recent_roas"]
    times = "광고비 수준이 바뀐 {}번을 합치면".format(n)
    measured = n >= 2 and inc is not None
    if roas < BREAKEVEN:
        step1 = "최근 {}일 ROAS가 {}로 손익분기 ROAS {}에 못 미칩니다. 지금 쓰는 광고비가 이익을 남기지 못하고 있습니다.".format(days, pct(roas), be())
        step2 = "1단계에서 손익분기를 넘지 못해 증액은 따지지 않습니다."
        if measured and inc["low"] >= BREAKEVEN:
            step2 += (" 다만 {} 증분 ROAS는 {}로 손익분기 이상이었습니다. 두 결과가 엇갈리므로 최근 ROAS가 일시적으로 떨어진 것인지 먼저 확인하세요."
                      .format(times, pct_range(inc)))
        return "decrease", "below_breakeven", step1, step2
    step1 = "최근 {}일 ROAS가 {}로 손익분기 ROAS {} 이상입니다.".format(days, pct(roas), be())
    if not measured:
        listed = len(d["events"])
        if not listed:
            why = "조회 기간에 하루 광고비가 뚜렷하게 바뀐 적이 없어"
        elif not n:
            why = "하루 광고비가 뚜렷하게 바뀐 적이 {}번 있지만 전후 매출을 비교할 수 있는 경우가 없어".format(listed)
        else:
            why = "하루 광고비가 바뀌기 전과 후의 매출을 비교할 수 있는 경우가 {}번뿐이라(2번 이상 필요)".format(n)
        return "explore_increase", "too_few_events", step1, why + ", 광고비를 더 쓰면 매출이 얼마나 느는지 판단할 수 없습니다. 조금 늘려 보는 시험을 제안합니다."
    head = "{} 추가로 쓴 광고비의 증분 ROAS가 {}로".format(times, pct_range(inc))
    if inc["low"] >= BREAKEVEN:
        return "increase", "incremental_above_breakeven", step1, "{} 손익분기 ROAS {} 이상입니다. 더 쓴 광고비도 이익을 남겼습니다.".format(head, be())
    if inc["high"] < BREAKEVEN:
        return ("decrease", "incremental_below_breakeven", step1,
                "{} 손익분기 ROAS {} 미만입니다. 캠페인 전체로는 이익이 나지만, 과거에 추가로 쓴 광고비는 이익을 깎았습니다.".format(head, be()))
    return "explore_increase", "inconclusive", step1, "{} 손익분기 ROAS {}에 걸쳐 있어 방향을 정하지 못했습니다. 조금 늘려 보는 시험을 제안합니다.".format(head, be())


def assumption(a):
    """(가정 여부, 답변에 옮길 문장)"""
    if a.breakeven_roas is not None:
        return False, "손익분기 ROAS는 말씀하신 {}로 계산했습니다.".format(be())
    if a.margin is not None:
        return False, "말씀하신 공헌이익률 {}%에 따라 손익분기 ROAS를 {}로 계산했습니다(100 ÷ {}).".format(num(a.margin), be(), num(a.margin))
    return True, ("광고주의 비용 구조를 알 수 없어 공헌이익률을 {}%로 가정했습니다. 이 경우 ROAS가 {} 이상이어야 손익분기를 넘깁니다. "
                  "실제 공헌이익률이나 손익분기 ROAS가 다르면 알려 주세요. 그 값으로 다시 계산합니다.").format(num(DEFAULT_MARGIN), be())


def gross_factor(d, fee_env):
    """(Gross ÷ Net, 수수료 항목). 마지막으로 광고비를 쓴 달의 수수료율을 쓴다. 이 매체에 수수료가 없으면 (1, None)."""
    c = d["campaign"]
    for f in (fee_env or {}).get("fees") or []:
        if f["media"] == c["media"] and f["month"] == c["last_spend_date"][:7] and f["rate"] and 0 < f["rate"] < 100:
            r = f["rate"] / 100
            return (1 + r if f["fee_mode"] == "markup" else 1 / (1 - r)), f
    return 1.0, None


def to_gross(d, k):
    """Net 응답의 광고비에 k 를 곱하고 ROAS · 증분 ROAS 를 k 로 나눈다. 전 기간에 같은 k 를 쓰므로 탄력성과 변경폭(비율)은 그대로다."""
    d = copy.deepcopy(d)
    cost_keys = {"recent_avg_daily_cost", "avg_daily_cost", "cost", "current_daily_cost", "daily_cost", "tried_daily_cost",
                 "limit_daily_cost", "baseline_daily_cost", "test_daily_cost"}
    roas_keys = {"recent_roas", "period_roas", "roas"}

    def walk(o):
        if isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, dict):
            for key, v in o.items():
                if key == "incremental_roas" and isinstance(v, dict):
                    o[key] = {n: (x / k if isinstance(x, (int, float)) else x) for n, x in v.items()}
                elif isinstance(v, (dict, list)):
                    walk(v)
                elif isinstance(v, (int, float)) and key in cost_keys:
                    o[key] = v * k
                elif isinstance(v, (int, float)) and key in roas_keys:
                    o[key] = v / k
    walk(d)
    d["campaign"]["fee_basis"] = "gross"
    return d


def fee_facts(basis, k, fee):
    """광고비 기준 설명. 수수료를 넣지 못했으면 warning 이 true 다."""
    if fee is None and basis == "gross":   # 도구가 이미 Gross 로 준 금액이다
        return {"basis": "Gross(대행 수수료 포함)", "warning": False, "line": "대행 수수료를 포함한 Gross 광고비로 계산했습니다."}
    if fee is None:
        return {"basis": "Net(대행 수수료 제외)", "warning": True, "line":
                "⚠️ 이 매체에 설정된 대행 수수료가 없어 수수료를 뺀 Net 광고비로 계산했습니다. 실제로 대행 수수료를 내고 있다면 ROAS가 실제보다 높게 보이고, "
                "판정이 달라질 수 있습니다. 라이트하우스에서 수수료를 설정한 뒤 다시 요청하면 수수료를 포함한 금액으로 계산합니다."}
    line = "대행 수수료를 포함한 Gross 광고비로 계산했습니다({} 기준 {} {}%).".format(
        fee["month"], "마크업" if fee["fee_mode"] == "markup" else "커미션", num(fee["rate"]))
    if basis == "net":
        line += " 이 수수료율을 전체 기간에 똑같이 적용했습니다."
    return {"basis": "Gross(대행 수수료 포함)", "warning": False, "line": line}


def border_note(roas):
    low, high = BREAKEVEN * (1 - BORDER), BREAKEVEN * (1 + BORDER)
    if not low <= roas <= high:
        return None
    return ("최근 ROAS {}가 손익분기 ROAS의 ±10%({}% ~ {}%) 안에 있는 「경계」입니다. 며칠 실적만 달라져도 판정이 바뀔 수 있으니, "
            "급하지 않으면 1~2주 더 지켜본 뒤 예산을 바꾸는 것도 방법입니다.").format(pct(roas), num(low), num(high))


def net_text(k, before, after):
    """매체 화면에는 수수료를 뺀 금액을 넣으므로 Gross 와 함께 알린다."""
    if k == 1:
        return ""
    return " 수수료를 뺀 Net 금액으로는 {}에서 {}입니다. 매체에 예산을 설정할 때는 이 금액을 쓰세요.".format(won(before / k), won(after / k))


def is_brand_search(media):
    """계약형 브랜드검색 매체인가(BRS · 브랜드검색). 계약 중에는 예산을 바꿀 수 없다."""
    m = (media or "").lower()
    return bool(re.search(r"(?<![a-z])brs(?![a-z])", m)) or "브랜드검색" in m.replace(" ", "")


def is_paused(c):
    return (date.fromisoformat(c["end_date"][:10]) - date.fromisoformat(c["last_spend_date"][:10])).days >= PAUSED_DAYS


def is_early(c):
    return c["spend_days"] < MIN_SPEND_DAYS and not is_brand_search(c["media"])


def no_proposal(d, code, k):
    """예산 변경 제안을 빼야 하는 까닭(문장 목록). 비어 있으면 평소대로 제안한다."""
    c, cost = d["campaign"], d["current"]["recent_avg_daily_cost"]
    lines, contract = [], is_brand_search(c["media"])
    if contract:
        lines.append("브랜드 검색은 계약한 금액으로 운영하는 정액제 광고라 계약 기간 중에는 예산을 늘리거나 줄일 수 없습니다. 그래서 변경폭을 제안하지 않습니다. "
                     "데이터의 광고비가 실제 계약 금액과 다를 수 있으니 ROAS도 참고로만 보고, 다음 계약을 검토할 때 활용하세요.")
    if is_early(c):
        lines.append("아직 판단하기 이릅니다. 조회 기간에 광고비를 쓴 날이 {}일뿐이고(14일 이상 필요), 광고를 보고 며칠 뒤에 구매한 매출은 아직 잡히지 않았을 수 있습니다. "
                     "그래서 예산을 늘리거나 줄이는 제안을 하지 않습니다. 광고비를 쓴 날이 14일 이상 쌓이면 다시 확인하세요.".format(c["spend_days"]))
    if d["current"]["recent_roas"] < 1:
        lines.append("ROAS가 1%도 되지 않아 매출이 제대로 잡히지 않는 것으로 보입니다. 그래서 변경폭을 제안하지 않습니다. 매출이 목표인 캠페인이면 전환 측정부터 "
                     "확인하고, 인지도처럼 매출이 목표가 아닌 캠페인이면 이 판정을 쓰지 마세요.")
    if is_paused(c):
        text = "현재 집행하지 않는 캠페인입니다(마지막으로 광고비를 쓴 날 {}). 위 판정은 마지막으로 집행한 기간의 실적으로 낸 참고용입니다.".format(c["last_spend_date"][:10])
        if not contract:
            net = "(매체에 설정할 Net 금액 {})".format(won(cost / k)) if k != 1 else ""
            level = "마지막 집행 수준인 하루 {}{}".format(won(cost), net)
            text += (" 다시 집행한다면 {}보다 낮게 시작하고, ".format(level) if code == "decrease" and not is_early(c) else " 다시 집행한다면 {}에서 시작하고, ".format(level))
            text += "14일이 지난 뒤 다시 확인해 늘릴지 줄일지 정하세요."
        lines.append(text)
    return lines


def scope_note():
    """캠페인 유형은 데이터에 없어 판정에 반영하지 못한다. 모든 답변에 밝힌다."""
    return ("이 판정은 캠페인 유형을 구분하지 않고 손익분기 ROAS {}를 똑같이 적용했습니다. 도달·트래픽 캠페인, 리타겟팅 캠페인, 브랜드 검색 캠페인에는 "
            "이 기준이 적합하지 않을 수 있으니, 해당하는 캠페인이면 이 점을 감안해 판단해 주세요. "
            "할인 행사 같은 프로모션의 영향도 구분하지 못했습니다. 예산을 바꾼 때와 프로모션이 겹쳤다면 결과가 실제와 다를 수 있습니다.").format(be())


def tried_level(d, up):
    """14일 평균으로 써 본 가장 높은(낮은) 하루 광고비. 도구가 준 값이 있으면 그것을, 없으면 일별 광고비로 구한다."""
    for c in d["changes"]:
        if c["direction"] == ("increase" if up else "decrease") and c.get("tried_daily_cost"):
            return c["tried_daily_cost"]
    costs = [p["cost"] for p in d["chart"]["daily"]]
    if not costs:
        return None
    n = min(14, len(costs))
    means = [sum(costs[i:i + n]) / n for i in range(len(costs) - n + 1)]
    return max(means) if up else min(means)


def beyond_tried(d, up, cost):
    tried = tried_level(d, up)
    return tried is not None and (cost > tried * 1.001 if up else cost < tried * 0.999)


def pick_change(d, code):
    """다음 한 번의 변경폭. 손익분기 ROAS에서 얼마나 떨어져 있는지로 정한다(도구의 changes 폭은 쓰지 않는다)."""
    if code not in ("increase", "decrease"):
        return None
    up, roas, inc = code == "increase", d["current"]["recent_roas"], d["evidence"]["incremental_roas"]
    if border_note(roas):
        step, why = STEP_BORDER, "최근 ROAS가 손익분기 ROAS 근처(경계)라 작은 폭인 {}로 잡았습니다."
    elif up and inc["low"] >= BREAKEVEN * FAR_UP:
        step, why = STEP_FAR, "증분 ROAS 범위의 가장 낮은 값({})도 손익분기 ROAS의 1.5배({}%) 이상이라 큰 폭인 {{}}로 잡았습니다.".format(
            pct(inc["low"]), num(BREAKEVEN * FAR_UP))
    elif not up and roas < BREAKEVEN * FAR_DOWN:
        step, why = STEP_FAR, "최근 ROAS({})가 손익분기 ROAS의 절반({}%)에도 못 미쳐 큰 폭인 {{}}로 잡았습니다.".format(
            num(roas) + "%", num(BREAKEVEN * FAR_DOWN))
    else:
        step, why = STEP_BASE, "기본 폭인 {}로 잡았습니다."
    cost = d["current"]["recent_avg_daily_cost"]
    new = cost * (1 + step if up else 1 - step)
    return {"up": up, "step": step, "source": why.format(whole(step)), "current_daily_cost": cost, "daily_cost": new,
            "beyond_tried": beyond_tried(d, up, new)}


def pick_exploration(d, code):
    """시험안을 손익분기 ROAS 기준으로 다시 낸다. 도구의 시험안은 100% 기준이라 기준 매출을 그대로 쓰지 않는다."""
    if code != "explore_increase":
        return None
    x = d["exploration"]
    if x and x["direction"] == "increase":
        base, test, days, revenue = x["baseline_daily_cost"], x["test_daily_cost"], x["days"], x["baseline_daily_revenue"]
        step, basis = x["step"], "광고비를 쓴 최근 28일 평균"
        cautions, required = x["cautions"], x["required_days"]
    else:
        cur = d["current"]
        base = cur["recent_avg_daily_cost"]
        step = FALLBACK_TEST_STEP
        test, days = base * (1 + step), TEST_DAYS
        revenue, basis = base * cur["recent_roas"] / 100, "최근 {}일 평균".format(cur["recent_spend_days"])
        cautions, required = (["exceeds_observed_spend"] if beyond_tried(d, True, test) else []), None
    return {"step": step, "days": days, "baseline_daily_cost": base, "test_daily_cost": test, "baseline_daily_revenue": revenue,
            "revenue_at_breakeven": revenue + (test - base) * BREAKEVEN / 100, "basis": basis, "cautions": cautions, "required_days": required}


def change_facts(d, c, k):
    """방향이 정해졌을 때 다음 한 번의 변경폭."""
    if c is None:
        return None
    verb = ("올리", "올려") if c["up"] else ("내리", "내려")
    cautions = []
    if c["beyond_tried"]:
        cautions.append("바꾼 뒤 금액({})은 조회 기간에 14일 평균으로 써 본 적 없는 수준입니다. 결과가 과거와 다를 수 있습니다.".format(won(c["daily_cost"])))
    return {"label": "하루 예산 {} {}기".format(whole(c["step"]), verb[0]),
            "plan": "하루 광고비를 최근 {}일 평균 {}에서 {}으로 {} 씁니다.".format(
                d["current"]["recent_spend_days"], won(c["current_daily_cost"]), won(c["daily_cost"]), verb[1])
            + net_text(k, c["current_daily_cost"], c["daily_cost"]),
            "source": c["source"], "cautions": cautions,
            "next": "가장 알맞은 금액이 아니라 다음 한 번의 변경폭입니다. 바꾼 뒤 14일이 지나면 결과를 다시 확인하고, "
                    "한 번 더 바꾸려면 앞 변경에서 28일을 띄웁니다. 그래야 변경마다 효과를 따로 잴 수 있습니다."}


def keep_facts(d, x, k):
    """시험해도 결론이 나지 않을 만큼 매출의 오르내림이 크면 시험 대신 지금 예산을 유지하라고 한다."""
    if x is None or "noisy_revenue" not in x["cautions"]:
        return None
    cost = d["current"]["recent_avg_daily_cost"]
    net = "(매체에 설정할 Net 금액 {})".format(won(cost / k)) if k != 1 else ""
    return {"label": "지금 예산 유지하기",
            "plan": "하루 광고비를 지금 수준인 {}{}로 유지하세요.".format(won(cost), net),
            "source": "하루 매출의 오르내림이 커서, 예산을 올려 시험해도 {}일 안에는 효과가 있었는지 가려내기 어렵습니다.".format(x["days"]),
            "next": "14일이 지난 뒤 다시 확인하세요."}


def exploration_facts(x, k):
    if x is None:
        return None
    step = int(round(x["step"] * 100))
    b = won(x["revenue_at_breakeven"])
    plan = "하루 광고비를 기준 수준({}) {}에서 {}로 {}일 동안 올려 쓴 뒤, 같은 기간 원래대로 되돌려 비교합니다.".format(
        x["basis"], won(x["baseline_daily_cost"]), won(x["test_daily_cost"]), x["days"])
    plan += net_text(k, x["baseline_daily_cost"], x["test_daily_cost"])
    reading = ("시험 기간 하루 평균 매출이 {} 이상이면 올린 예산이 낫고, 그보다 적으면 원래 예산이 낫습니다. 더 쓴 광고비가 손익분기 ROAS {}를 넘기는 매출입니다. "
               "비교 기준인 원래 수준의 하루 평균 매출은 {}입니다.").format(b, be(), won(x["baseline_daily_revenue"]))
    cautions = []
    if "exceeds_observed_spend" in x["cautions"]:
        cautions.append("시험할 금액이 조회 기간에 써 본 하루 광고비 수준을 벗어납니다. 써 본 적 없는 금액대라 결과가 평소와 다를 수 있습니다.")
    return {"label": "하루 예산 {}% 올려 보기".format(step), "plan": plan, "reading": reading, "cautions": cautions}


def season_facts(chart):
    winters, summers = chart["winters"], chart["summers"]
    comparable = winters >= 2 and summers >= 2
    note = None if comparable else (
        "이 기간에 겨울이 {}번, 여름이 {}번 들어 있습니다. 같은 계절이 두 번 이상 있어야 계절 차이와 캠페인 자체의 변화(자리 잡기 · 운영 변경)를 "
        "구분할 수 있으므로, 계절 때문이라고 말하지 않습니다.".format(winters, summers))
    rows = [{"season": SEASON[s["season"]], "spend_days": s["spend_days"], "avg_daily_cost": won(s["avg_daily_cost"]),
             "roas": pct(s["roas"])} for s in chart["seasons"]]
    return {"winters": winters, "summers": summers, "comparable": comparable, "note": note, "rows": rows}


def facts(d, a, k=1.0, fee=None, basis="net"):
    border = border_note(d["current"]["recent_roas"])
    code, rule, step1, step2 = decide(d)
    assumed, line = assumption(a)
    hold = no_proposal(d, code, k)
    test = None if hold else pick_exploration(d, code)
    keep = keep_facts(d, test, k)
    label = VERDICT["keep" if keep else code]
    if keep:
        step2 = step2.replace("조금 늘려 보는 시험을 제안합니다.", "지금 예산을 유지하는 쪽을 제안합니다.")
    if hold:  # 제안을 빼므로 시험을 권하는 말도 뺀다
        label = "아직 판단하기 이릅니다" if is_early(d["campaign"]) else label.split(" — ")[0]
        step2 = step2.replace(" 조금 늘려 보는 시험을 제안합니다.", "")
    if is_paused(d["campaign"]):
        step1 = step1.replace("최근 ", "마지막으로 집행한 ", 1).replace("지금 쓰는 광고비가 이익을 남기지 못하고 있습니다.", "당시 쓴 광고비가 이익을 남기지 못했습니다.")
    c, cur, ev = d["campaign"], d["current"], d["events"]
    excluded = {}
    for e in ev:
        if e["excluded"]:
            why = EXCLUDED.get(e["excluded"], e["excluded"])
            excluded[why] = excluded.get(why, 0) + 1
    return {
        "campaign": {"brand": c["brand"], "media": c["media"], "campaign_name": c["campaign_name"],
                     "period": "{} ~ {}".format(c["start_date"], c["end_date"]), "spend_days": c["spend_days"],
                     "first_spend_date": c["first_spend_date"], "last_spend_date": c["last_spend_date"],
                     "zero_revenue_days": c["zero_revenue_days"], "fee_basis": fee_facts(basis, k, fee)["basis"],
                     "cost_metric": c["metrics"]["cost"], "revenue_metric": c["metrics"]["revenue"]},
        "verdict": {"code": code, "rule": rule, "label": label + (" (경계)" if border and not is_early(d["campaign"]) else ""), "border": None if hold else border, "no_proposal": hold, "step1": step1, "step2": step2,
                    "question": QUESTION if rule == "incremental_below_breakeven" and not hold else None},
        "fee": fee_facts(basis, k, fee),
        "breakeven": {"roas": be(), "assumed": assumed, "line": line, "scope_note": scope_note()},
        "current": {"recent_spend_days": cur["recent_spend_days"], "recent_daily_cost": won(cur["recent_avg_daily_cost"]),
                    "recent_roas": pct(cur["recent_roas"]), "period_roas": pct(cur["period_roas"])},
        "events": {"usable": d["evidence"]["usable_events"], "listed": len(ev), "excluded": excluded},
        "change": None if hold else change_facts(d, pick_change(d, code), k),
        "keep": keep,
        "exploration": None if keep else exploration_facts(test, k),
        "seasons": season_facts(d["chart"]),
        "monthly": [{"month": m["month"], "avg_daily_cost": won(m["avg_daily_cost"]), "roas": pct(m["roas"]),
                     "season": SEASON[m["season"]]} for m in d["chart"]["monthly"]],
    }


# ── HTML ────────────────────────────────────────────────────────────────
def esc(v):
    return html.escape(str(v))


def range_cell(r, fmt):
    return "—" if r is None else "{} <span class=meta>({})</span>".format(fmt(r["value"]), fmt(r["low"]) + " ~ " + fmt(r["high"]))


def events_table(events):
    if not events:
        return "<p class=meta>조회 기간에 광고비 수준이 뚜렷하게 바뀐 때가 없습니다.</p>"
    rows = []
    for i, e in enumerate(events, 1):
        b, a = e["before"], e["after"]
        rows.append(
            "<tr{cls}><td class=l>E{i}</td><td class=l>{day}</td><td class=l>{dir}</td><td>{bc} → {ac}</td><td>{br} → {ar}</td>"
            "<td>{inc}</td><td>{el}</td><td class=l>{why}</td></tr>".format(
                cls=" class=muted" if e["excluded"] else "", i=i, day=e["change_date"],
                dir="늘림" if e["direction"] == "up" else "줄임",
                bc=won(b["avg_daily_cost"]), ac=won(a["avg_daily_cost"]), br=pct(b["roas"]), ar=pct(a["roas"]),
                inc=range_cell(e["incremental_roas"], pct), el=range_cell(e["elasticity"], elasticity),
                why=esc(EXCLUDED.get(e["excluded"], e["excluded"])) if e["excluded"] else "판정에 씀"))
    return ("<div class=wrap><table><tr><th class=l>#</th><th class=l>바뀐 날</th><th class=l>방향</th>"
            "<th>하루 광고비(앞 14일 → 뒤 14일)</th><th>ROAS</th><th>증분 ROAS (95% 범위)</th><th>탄력성 (95% 범위)</th>"
            "<th class=l>판정에</th></tr>" + "".join(rows) + "</table></div>")


def season_table(seasons):
    rows = "".join("<tr><td class=l>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
        esc(s["season"]), s["spend_days"], s["avg_daily_cost"], s["roas"]) for s in seasons["rows"])
    return ("<div class=wrap><table><tr><th class=l>계절</th><th>광고비 쓴 날</th><th>하루 평균 광고비</th><th>ROAS</th></tr>"
            + rows + "</table></div>")


def monthly_table(chart):
    rows = "".join("<tr><td class=l>{}</td><td class=l>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
        m["month"], SEASON[m["season"]], m["spend_days"], won(m["avg_daily_cost"]), won(m["cost"]), won(m["revenue"]),
        pct(m["roas"])) for m in chart["monthly"])
    return ("<div class=wrap><table><tr><th class=l>월</th><th class=l>계절</th><th>광고비 쓴 날</th><th>하루 평균 광고비</th>"
            "<th>월 광고비</th><th>월 매출</th><th>월 ROAS</th></tr>" + rows + "</table></div>")


def daily_table(chart):
    rows = "".join("<tr><td class=l>{}</td><td class=l>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
        p["date"], SEASON[p["season"]], won(p["cost"]), won(p["revenue"]), pct(p["roas"])) for p in chart["daily"])
    return ("<div class=wrap><table><tr><th class=l>날짜</th><th class=l>계절</th><th>광고비</th><th>매출</th><th>ROAS</th></tr>"
            + rows + "</table></div>")


def page(d, f):
    c, v, x = f["campaign"], f["verdict"], f["exploration"]
    tag = "na" if is_early(d["campaign"]) else {"increase": "up", "decrease": "down"}.get(v["code"], "na")
    verdict = "<p><span class='tag {}'>{}</span></p><p><b>1단계 · 지금 손익분기를 넘는가</b><br>{}</p><p><b>2단계 · 더 쓴 광고비도 손익분기를 넘는가</b><br>{}</p>".format(
        tag, esc(v["label"]), esc(v["step1"]), esc(v["step2"]))
    for t in v["no_proposal"]:
        verdict += "<div class=note>{}</div>".format(esc(t))
    notes = "".join("<div class=note>{}</div>".format(esc(t)) for t in (
        v["border"], f["fee"]["line"], f["breakeven"]["line"], f["breakeven"]["scope_note"]) if t)
    cur = f["current"]
    verdict += ("<div class=totals><div><span>최근 {}일 하루 평균 광고비</span><b>{}</b></div><div><span>최근 {}일 ROAS</span><b>{}</b></div>"
                "<div><span>조회 기간 ROAS</span><b>{}</b></div><div><span>판정에 쓴 예산 변경</span><b>{}번</b></div></div>").format(
        cur["recent_spend_days"], cur["recent_daily_cost"], cur["recent_spend_days"], cur["recent_roas"], cur["period_roas"],
        f["events"]["usable"])
    change = ""
    if f["change"]:
        i = f["change"]
        change = "<p><b>{}</b></p><p>{}</p>".format(esc(i["label"]), esc(i["plan"] + " " + i["source"]))
        if i["cautions"]:
            change += "<div class=note><ul>{}</ul></div>".format("".join("<li>{}</li>".format(esc(t)) for t in i["cautions"]))
        change = card("다음 변경폭", "손익분기 ROAS에서 얼마나 떨어져 있는지로 정한 한 번의 변경폭입니다", change + "<p>{}</p>".format(esc(i["next"]))
                      + ("<div class=note>{}</div>".format(esc(v["question"])) if v["question"] else ""))
    if f["keep"]:
        i = f["keep"]
        change = card("예산 제안", None, "<p><b>{}</b></p><p>{}</p>".format(esc(i["label"]), esc(" ".join((i["plan"], i["source"], i["next"])))))
    explore = ""
    if x:
        explore = "<p><b>{}</b></p><p>{}</p><p>{}</p>".format(esc(x["label"]), esc(x["plan"]), esc(x["reading"]))
        if x["cautions"]:
            explore += "<div class=note><ul>{}</ul></div>".format("".join("<li>{}</li>".format(esc(t)) for t in x["cautions"]))
        explore = card("시험 제안", "판단할 근거가 모자랄 때, 예산을 잠시 바꿔 보고 결과를 읽는 법", explore)
    caveat = "<p class=caveat>{}</p>".format(esc(f["seasons"]["note"])) if f["seasons"]["note"] else ""
    chart_data = {"daily": d["chart"]["daily"],
                  "now": {"cost": d["current"]["recent_avg_daily_cost"], "days": d["current"]["recent_spend_days"]},
                  "events": [{"n": i, "day": e["change_date"], "used": not e["excluded"],
                              "b": [e["before"]["avg_daily_cost"], e["before"]["roas"]],
                              "a": [e["after"]["avg_daily_cost"], e["after"]["roas"]],
                              "inc": e["incremental_roas"]} for i, e in enumerate(d["events"], 1)]}
    data = json.dumps(chart_data, ensure_ascii=False).replace("</", "<\\/")
    sub = "{} · {} · {} · 광고비 쓴 날 {}일 · 금액 기준 {} · 지표 {} / {}".format(
        c["brand"], c["media"] or "매체 없음", c["period"], c["spend_days"], c["fee_basis"], c["cost_metric"], c["revenue_metric"])
    body = (card("판정", None, verdict) + change + explore + card("감안할 점", None, notes)
            + card("광고비와 ROAS", "점 하나 = 하루 · 두 축 모두 로그 눈금 · 색은 계절",
                   LEGEND + caveat + CHART) + card("예산 수준이 바뀐 때", "앞 14일과 뒤 14일의 하루 평균을 비교했습니다", events_table(d["events"]))
            + card("계절별 요약", "1월 20일(겨울 한가운데)에서 며칠 떨어졌는지로 세 칸", season_table(f["seasons"]))
            + "<details class=card><summary>월별 표</summary><div class=card-body>{}</div></details>".format(monthly_table(d["chart"]))
            + "<details class=card><summary>일별 표</summary><div class=card-body>{}</div></details>".format(daily_table(d["chart"]))
            + "<ul class=notes>{}</ul>".format("".join("<li>{}</li>".format(n) for n in NOTES)))
    return (TEMPLATE.replace("%TITLE%", esc(c["campaign_name"])).replace("%SUB%", esc(sub)).replace("%BODY%", body)
            .replace("%BE%", str(BREAKEVEN)).replace("%BELABEL%", be()).replace("%DATA%", data))


def card(title, sub, body):
    return ("<section class=card><div class=card-head><h2>{}</h2>{}</div><div class=card-body>{}</div></section>"
            .format(esc(title), "<div class=sub>{}</div>".format(esc(sub)) if sub else "", body))


NOTES = (
    "증분 ROAS = 뒤 구간과 앞 구간의 하루 평균 매출 차이 ÷ 하루 평균 광고비 차이 × 100. 추가로 쓴(아낀) 광고비 1원이 매출을 얼마나 더(덜) 냈는지입니다.",
    "탄력성 = 광고비가 1% 바뀔 때 매출이 몇 % 바뀌었는지. 1이면 매출이 광고비만큼 따라 움직였다는 뜻입니다. 참고 값이며 판정에는 쓰지 않습니다.",
    "손익분기 ROAS = 100 ÷ 공헌이익률(%) × 100. 공헌이익률이 25%면 400%입니다. 판정 1단계와 2단계에 같은 값을 씁니다.",
    "광고비가 0인 날은 ROAS를 계산할 수 없어 점에서 뺐습니다. 매출이 0인 날은 아래 「매출 0」 띠에 모았습니다.",
    "차트 아래 「이전에 발생한 예산 변경」을 켜면 예산 변경 선분이 보입니다. 선분은 앞 14일과 뒤 14일의 평균 두 점을 잇습니다. 선분이 오른쪽 아래로 기울수록 추가 광고비의 효율이 낮았다는 뜻입니다.",
    "봄과 가을은 모두 「환절기」 회색이라 서로 구분하지 않습니다. 어느 쪽인지는 점에 마우스를 올려 날짜로 확인합니다.",
)

LEGEND = """<div class=legend id=legend></div>"""
CHART = """<div class=chart-wrap id=wrap style="aspect-ratio: 960 / 600">
<svg id=axes viewBox="0 0 960 600" aria-hidden=true></svg>
<canvas id=plot role=img aria-label="일별 광고비 대비 ROAS 산점도"></canvas>
<svg id=pathLayer viewBox="0 0 960 600" style="pointer-events:none"></svg>
<svg id=overlay viewBox="0 0 960 600" style="pointer-events:none"></svg>
<div class=tip id=tip></div></div>
<div class=toggles><label><input type=checkbox id=tEvent> 이전에 발생한 예산 변경</label></div>"""

TEMPLATE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%TITLE% — 예산 방향</title>
<style>
.viz-root{color-scheme:light;--surface-0:#f5f6f8;--surface-1:#ffffff;--text-primary:#191919;--text-secondary:#666666;--grid:#e6e6e6;--axis:#b3b3b3;
--ev:#00b894;--s-w:#1757ac;--s-mid:#a6a6a6;--s-s:#b8292c;--up:#b8292c;--down:#1757ac;--note:#fff8e6;--note-b:#f3d58a}
@media (prefers-color-scheme: dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-0:#111111;--surface-1:#191919;
--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#2e2e2e;--axis:#555555;--ev:#00a888;--s-w:#84b9f3;--s-mid:#6e6e6e;
--s-s:#f29595;--up:#f29595;--down:#84b9f3;--note:#2a2410;--note-b:#6b5a1e}}
body{margin:0}
.viz-root{background:var(--surface-0);color:var(--text-primary);font:14px/1.55 'Pretendard Variable',Pretendard,-apple-system,'Apple SD Gothic Neo','Malgun Gothic',sans-serif;min-height:100vh}
.page{max-width:1040px;margin:0 auto;padding:24px 24px 64px}h1{margin:0 0 6px;font-size:22px}h2{margin:0;font-size:16px}
.sub,.meta{color:var(--text-secondary);font-size:12px}
.card{background:var(--surface-1);border:1px solid var(--grid);border-radius:12px;margin-top:20px}.card-head{padding:14px 20px;border-bottom:1px solid var(--grid)}
.card-body{padding:12px 20px}details.card>summary{padding:14px 20px;cursor:pointer;font-weight:600}
.tag{display:inline-block;padding:2px 10px;border-radius:6px;font-weight:700;border:1.5px solid currentColor}
.tag.up{color:var(--up)}.tag.down{color:var(--down)}.tag.mid,.tag.na{color:var(--text-primary)}
.totals{display:flex;flex-wrap:wrap;gap:12px 40px;margin-top:10px}.totals span{display:block;font-size:12px;color:var(--text-secondary)}
.totals b{font-size:18px;font-weight:600;font-variant-numeric:tabular-nums}
.note{background:var(--note);border:1px solid var(--note-b);border-radius:10px;padding:8px 14px;margin:10px 0}.note ul{margin:0;padding-left:18px}
.wrap{overflow-x:auto}table{border-collapse:collapse;font-size:12px;width:100%}th,td{padding:5px 10px;text-align:right;border-bottom:1px solid var(--grid);white-space:nowrap;font-variant-numeric:tabular-nums}
th{color:var(--text-secondary);font-weight:600}td.l,th.l{text-align:left}tr.muted td{color:var(--text-secondary)}
.legend{display:flex;gap:18px;flex-wrap:wrap;align-items:flex-end;margin-bottom:8px;font-size:12px}
.scale{display:inline-flex;gap:2px}.scale .cell{display:inline-flex;flex-direction:column;align-items:center;font-size:11px;color:var(--text-secondary)}
.scale .bar{width:44px;height:10px}.scale .cell:first-child .bar{border-radius:5px 0 0 5px}.scale .cell:last-child .bar{border-radius:0 5px 5px 0}
.key{display:inline-flex;align-items:center;gap:6px;color:var(--text-secondary)}
.ev-key{display:inline-block;width:22px;border-top:2px solid var(--ev)}.ev-key.off{border-top:2px dashed var(--axis)}
.caveat{color:var(--text-secondary);font-size:12px;margin:0 0 8px}
.chart-wrap{position:relative;max-width:960px}.chart-wrap canvas,.chart-wrap svg{position:absolute;inset:0;width:100%;height:100%}
.grid line{stroke:var(--grid)}.axis text,.axis-label{fill:var(--text-secondary);font-size:11px}
.now{stroke:var(--text-primary);stroke-width:1.5}.now-label{fill:var(--text-primary);font-size:11px;font-weight:600;paint-order:stroke;stroke:var(--surface-1);stroke-width:3px}
.ref{stroke:var(--axis);stroke-dasharray:4 4}.ref-label{fill:var(--text-secondary);font-size:11px}.zero-band{fill:var(--grid);opacity:.5}
.events text{fill:var(--text-primary);font-size:10px;paint-order:stroke;stroke:var(--surface-1);stroke-width:3px}
#evArrow path{fill:var(--ev)}
.events line{stroke:var(--ev);stroke-width:2}.events line.off{stroke:var(--axis);stroke-dasharray:4 3}
.events rect{fill:var(--ev);stroke:var(--surface-1);stroke-width:2}.events rect.off{fill:var(--axis)}
.hover-ring{fill:none;stroke:var(--text-primary);stroke-width:2}
.tip{position:absolute;pointer-events:none;background:var(--surface-1);border:1px solid var(--axis);border-radius:6px;padding:8px 10px;max-width:320px;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.15);display:none}
.toggles{display:flex;gap:16px;margin-top:6px;font-size:12px;color:var(--text-secondary)}
.notes{color:var(--text-secondary);font-size:12px;margin-top:16px}.notes li{margin:2px 0}p{margin:6px 0}
</style></head>
<body><div class="viz-root"><div class="page">
<h1>%TITLE%</h1><div class="sub">%SUB%</div>
%BODY%
</div></div>
<script>
const D = %DATA%;
const SEASONS = {winter:["겨울","--s-w"],transition:["환절기","--s-mid"],summer:["여름","--s-s"]};
const ORDER = ["transition","winter","summer"];
const W = 960, H = 600, M = {t:16, r:24, b:92, l:84}, ZERO_Y = H - M.b + 30, lg = Math.log10, NS = "http://www.w3.org/2000/svg";
let colors = {}, xMin, xMax, yMin, yMax, drawn = [];
const won = v => v >= 1e8 ? (v/1e8).toLocaleString(undefined,{maximumFractionDigits:1}) + "억" : v >= 1e4 ? Math.round(v/1e4).toLocaleString() + "만" : Math.round(v).toLocaleString();
const fmtWon = v => "₩" + Math.round(v).toLocaleString();
const X = v => M.l + (lg(v) - lg(xMin)) / (lg(xMax) - lg(xMin)) * (W - M.l - M.r);
const Y = v => v > 0 ? H - M.b - (lg(v) - lg(yMin)) / (lg(yMax) - lg(yMin)) * (H - M.t - M.b) : ZERO_Y;
const el = (tag, attrs, parent, text) => { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); if (text != null) n.textContent = text; parent.appendChild(n); return n; };
const ticks = (lo, hi, mults) => { const out = []; for (let e = Math.floor(lg(lo)); e <= Math.ceil(lg(hi)); e++) for (const m of mults) { const v = m * 10 ** e; if (v >= lo && v <= hi) out.push(v); } return out; };
const $ = id => document.getElementById(id);

function fit() {
  const costs = [...D.daily.map(p => p.cost), ...D.events.flatMap(e => [e.b[0], e.a[0]]), ...(D.now.cost > 0 ? [D.now.cost] : [])];
  const roas = D.daily.map(p => p.roas).concat(D.events.flatMap(e => [e.b[1], e.a[1]])).filter(v => v > 0);
  xMin = Math.min(...costs) / 1.5; xMax = Math.max(...costs) * 1.5;
  if (roas.length) { yMin = Math.min(...roas) / 1.4; yMax = Math.max(...roas) * 1.4; } else { yMin = 10; yMax = 1000; }
  if (yMax / yMin < 10) { const m = Math.sqrt(yMax * yMin); yMin = m / 3.2; yMax = m * 3.2; }
  if (xMax / xMin < 10) { const m = Math.sqrt(xMax * xMin); xMin = m / 3.2; xMax = m * 3.2; }
}

function drawAxes() {
  const axes = $("axes"); axes.innerHTML = "";
  const xm = lg(xMax / xMin) < 2.5 ? [1, 2, 5] : [1, 3];
  const ym = lg(yMax / yMin) < 2.5 ? [1, 2, 5] : lg(yMax / yMin) < 4 ? [1, 3] : [1];
  const grid = el("g", {class: "grid"}, axes), axis = el("g", {class: "axis"}, axes);
  el("rect", {class: "zero-band", x: M.l, y: ZERO_Y - 12, width: W - M.l - M.r, height: 24}, axes);
  el("text", {class: "axis-label", x: M.l - 8, y: ZERO_Y + 4, "text-anchor": "end"}, axes, "매출 0");
  for (const v of ticks(xMin, xMax, xm)) { el("line", {x1: X(v), x2: X(v), y1: M.t, y2: H - M.b}, grid); el("text", {x: X(v), y: ZERO_Y + 30, "text-anchor": "middle"}, axis, won(v)); }
  for (const v of ticks(yMin, yMax, ym)) { el("line", {x1: M.l, x2: W - M.r, y1: Y(v), y2: Y(v)}, grid); el("text", {x: M.l - 8, y: Y(v) + 4, "text-anchor": "end"}, axis, v.toLocaleString() + "%"); }
  el("text", {class: "axis-label", x: (M.l + W - M.r) / 2, y: H - 6, "text-anchor": "middle"}, axes, "하루 광고비 (로그 눈금)");
  el("text", {class: "axis-label", transform: `translate(14 ${(M.t + H - M.b) / 2}) rotate(-90)`, "text-anchor": "middle"}, axes, "ROAS (%, 로그 눈금)");
  if (%BE% > yMin && %BE% < yMax) {
    el("line", {class: "ref", x1: M.l, x2: W - M.r, y1: Y(%BE%), y2: Y(%BE%)}, axes);
    el("text", {class: "ref-label", x: W - M.r - 4, y: Y(%BE%) - 6, "text-anchor": "end"}, axes, "손익분기 ROAS %BELABEL%");
  }
}

function arrowLine(g, p1, p2, gap, attrs) {
  const len = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
  if (len < gap * 2 + 4) return;
  const ux = (p2[0] - p1[0]) / len, uy = (p2[1] - p1[1]) / len;
  el("line", {x1: p1[0] + ux * gap, y1: p1[1] + uy * gap, x2: p2[0] - ux * gap, y2: p2[1] - uy * gap, ...attrs}, g);
}

function draw() {
  const css = getComputedStyle(document.querySelector(".viz-root"));
  for (const k in SEASONS) colors[k] = css.getPropertyValue(SEASONS[k][1]).trim();
  const wrap = $("wrap"), canvas = $("plot"), box = wrap.getBoundingClientRect(), dpr = window.devicePixelRatio || 1, sc = box.width / W;
  canvas.width = Math.round(box.width * dpr); canvas.height = Math.round(box.height * dpr);
  const ctx = canvas.getContext("2d"); ctx.setTransform(dpr * sc, 0, 0, dpr * sc, 0, 0);
  drawAxes(); drawn = [];
  const showEvent = $("tEvent").checked;
  const r = D.daily.length > 1000 ? 3 : 4.5;
  ctx.globalAlpha = showEvent ? 0.45 : 0.85;
  for (const s of ORDER) {
    ctx.fillStyle = colors[s];
    for (const p of D.daily) { if (p.season !== s) continue; const x = X(p.cost), y = Y(p.roas); ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); drawn.push([x, y, p, "d"]); }
  }
  const layer = $("pathLayer"); layer.innerHTML = "";
  const defs = el("defs", {}, layer);
  el("path", {d: "M0,1 L10,5 L0,9 z"}, el("marker", {id: "evArrow", viewBox: "0 0 10 10", refX: 10, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse"}, defs));
  if (showEvent && D.events.length) {
    const g = el("g", {class: "events"}, layer);
    for (const e of D.events) {
      const b = [X(e.b[0]), Y(e.b[1])], a = [X(e.a[0]), Y(e.a[1])], off = e.used ? "" : "off";
      arrowLine(g, b, a, 6, {class: off, "marker-end": e.used ? "url(#evArrow)" : ""});
      for (const p of [b, a]) el("rect", {class: off, x: p[0] - 4.5, y: p[1] - 4.5, width: 9, height: 9}, g);
      el("text", {x: a[0] + 8, y: a[1] + 14}, g, "E" + e.n);
      drawn.push([a[0], a[1], e, "e"]);
    }
  }
  if (D.now.cost > 0) {
    const x = X(D.now.cost), right = x > W - M.r - 220;
    el("line", {class: "now", x1: x, x2: x, y1: M.t, y2: ZERO_Y + 12}, layer);
    el("text", {class: "now-label", x: x + (right ? -6 : 6), y: M.t + 12, "text-anchor": right ? "end" : "start"}, layer, `최근 ${D.now.days}일 하루 평균 광고비 ${fmtWon(D.now.cost)}`);
  }
  const scale = `<span class=scale>${Object.entries(SEASONS).map(([k, [name]]) => `<span class=cell><span class=bar style="background:${colors[k]}"></span>${name}</span>`).join("")}</span>`;
  $("legend").innerHTML = scale
    + (showEvent && D.events.length ? `<span class=key><span class=ev-key></span>이전에 발생한 예산 변경</span>` : "")
    + (showEvent && D.events.some(e => !e.used) ? `<span class=key><span class="ev-key off"></span>판정에서 뺀 예산 변경</span>` : "");
  $("overlay").innerHTML = ""; $("tip").style.display = "none";
}

function hover(e) {
  const wrap = $("wrap"), box = wrap.getBoundingClientRect(), sc = box.width / W, tip = $("tip"), overlay = $("overlay");
  const mx = (e.clientX - box.left) / sc, my = (e.clientY - box.top) / sc;
  const near = kind => { let best = null, bd = (10 / sc) ** 2; for (const h of drawn) { if (h[3] !== kind) continue; const d = (h[0] - mx) ** 2 + (h[1] - my) ** 2; if (d < bd) { bd = d; best = h; } } return best; };
  const best = near("e") ?? near("d");
  overlay.innerHTML = "";
  if (!best) { tip.style.display = "none"; return; }
  const [x, y, p, kind] = best;
  el("circle", {class: "hover-ring", cx: x, cy: y, r: kind === "d" ? 6 : 9}, overlay);
  const roas = v => Math.round(v).toLocaleString() + "%";
  tip.innerHTML = kind === "e"
    ? `<b>E${p.n}</b> · ${p.day}에 바뀜${p.used ? "" : " (판정에서 뺌)"}<br>하루 광고비 ${fmtWon(p.b[0])} → ${fmtWon(p.a[0])}<br>ROAS ${roas(p.b[1])} → ${roas(p.a[1])}` + (p.inc ? `<br><b>증분 ROAS ${roas(p.inc.value)}</b> (${roas(p.inc.low)} ~ ${roas(p.inc.high)})` : "")
    : `<b>${p.date}</b> · ${SEASONS[p.season][0]}<br>광고비 ${fmtWon(p.cost)} · 매출 ${fmtWon(p.revenue)}<br><b>ROAS ${roas(p.roas)}</b>`;
  tip.style.display = "block";
  let left = x * sc + 12; if (left + 330 > box.width) left = x * sc - 342;
  tip.style.left = left + "px"; tip.style.top = (y * sc - 10) + "px";
}

fit();
$("wrap").addEventListener("mousemove", hover);
$("wrap").addEventListener("mouseleave", () => { $("overlay").innerHTML = ""; $("tip").style.display = "none"; });
$("tEvent").onchange = draw;
window.addEventListener("resize", draw);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", draw);
draw();
</script></body></html>
"""


# ── 실행 ────────────────────────────────────────────────────────────────
def out_path(a, d):
    if a.out:
        return os.path.abspath(os.path.expanduser(a.out))
    c = d["campaign"]
    parts = [a.brand, "budget-direction", c["media"] or "", a.campaign, c["start_date"], c["end_date"]]
    name = re.sub(r"[^\w.-]+", "_", "_".join(p for p in parts if p))
    return os.path.join(os.path.expanduser("~"), "Downloads", "laighthouse-reports", name.strip("_")[:150] + ".html")


def call_args(a):
    call = {"tool": TOOL, "brand_name": a.brand, "campaign_name": a.campaign}
    for key, value in (("media", a.media), ("start_date", a.start), ("end_date", a.end),
                       ("cost_metric", a.cost_metric), ("revenue_metric", a.revenue_metric)):
        if value:
            call[key] = value
    return call


def run(a):
    recs = sr.load_records(a.brand)
    rec = sr.pick(recs, TOOL, campaign_name=a.campaign, media=a.media, start_date=a.start, end_date=a.end,
                  cost_metric=a.cost_metric, revenue_metric=a.revenue_metric)
    if rec is None:
        return {"missing": [call_args(a)]}
    text = sr.response_text(rec)
    try:
        d = json.loads(text)
    except ValueError:
        d = None
    if not isinstance(d, dict) or not isinstance(d.get("verdict"), dict):
        return {"errors": [{"call": call_args(a), "response": str(text).strip().split("\n", 1)[0][:300]}]}
    c, fee_env = d["campaign"], None
    if not a.no_fees and c["media"]:
        call = {"brand_name": a.brand, "start_date": c["last_spend_date"][:7] + "-01", "end_date": c["last_spend_date"],
                "time_grain": "month", "group_by": ["media"]}
        fee_rec = sr.pick(recs, FEE_TOOL, **{key: v for key, v in call.items() if key != "brand_name"})
        if fee_rec is None:
            return {"missing": [dict(call, tool=FEE_TOOL)]}
        try:
            fee_env = json.loads(sr.response_text(fee_rec))
        except ValueError:
            fee_env = None
        if not isinstance(fee_env, dict):
            fee_env = None
    k, fee = gross_factor(d, fee_env)
    basis = c["fee_basis"]
    if basis == "net" and fee:
        d = to_gross(d, k)
    f = facts(d, a, k, fee, basis)
    path = out_path(a, d)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(page(d, f))
    return {"out": path.replace("\\", "/"), "facts": f}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--campaign", required=True)
    ap.add_argument("--media")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--cost-metric")
    ap.add_argument("--revenue-metric")
    ap.add_argument("--out")
    ap.add_argument("--no-fees", action="store_true", help="수수료 조회가 안 될 때만. Net 으로 계산하고 경고를 붙인다")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--breakeven-roas", type=float, help="손익분기 ROAS(퍼센트, 예: 400)")
    g.add_argument("--margin", type=float, help="공헌이익률(퍼센트, 예: 25)")
    a = ap.parse_args(argv)
    if a.margin is not None and not 1 <= a.margin <= 100:
        ap.error("--margin 은 1~100 사이 퍼센트로 준다(25% → 25)")
    if a.breakeven_roas is not None and a.breakeven_roas < 100:
        ap.error("--breakeven-roas 는 100 이상 퍼센트로 준다(400% → 400)")
    global BREAKEVEN
    BREAKEVEN = a.breakeven_roas if a.breakeven_roas is not None else 10000 / (a.margin if a.margin is not None else DEFAULT_MARGIN)
    sr.emit(run(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
