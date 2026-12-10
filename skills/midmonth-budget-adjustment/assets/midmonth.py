"""월중 예산 조정 — prepare.py · build_report.py가 쓰는 본체.

이번 달 1일부터 기준일까지의 실적(MTD)과 월 예산 · 목표를 읽어 남은 기간에 쓸 금액을 정하고, 그 금액을 남은 날에만 배분한
계획(get_media_mix_plan, `as_of_date`로 시작한 계획)으로 월말 예상 성과와 목표에 필요한 예산 범위를 계산한다.

- MTD 실적: get_ad_performance(time_grain month, group_by media, 그 달 1일 ~ 기준일, metrics 생략) 응답을 Net 비용으로 바꿔 쓴다.
- 월 예산 · 목표: get_target_progress_v2(month, as_of_date, cost_metric, revenue_metric) 원문. Gross로 오면 매체 수수료로 Net으로 바꾼다.
  shared/assets 에서는 saved_responses.py 만 쓴다(fees.py · report_kit.py 가 없는 플러그인에서도 돌아야 한다).
- 계획의 `summary[].plan` 은 남은 기간의 매체별 배분과 곡선의 예상 성과다. `mid_month.calibration` 의 비율(이번 달 실제 성과 ÷
  곡선 예측)을 예상 성과에만 곱한다 — 배분은 곡선 그대로다. `mid_month.budget_response` 는 남은 기간 예산을 바꿨을 때의 예상 성과다.
"""
import calendar
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in (os.path.join(HERE, "..", "shared", "assets"),           # 스킬 폴더 안 사본(Cowork·ChatGPT)
              os.path.join(HERE, "..", "..", "..", "shared", "assets")):   # 플러그인 루트 · 공통 레포
    if os.path.exists(os.path.join(_cand, "saved_responses.py")):
        sys.path.insert(0, os.path.normpath(_cand))
        break
else:
    raise SystemExit("saved_responses.py를 찾을 수 없다 (shared/assets)")
import saved_responses as sr  # noqa: E402

BAND = 0.15       # 남은 기간 예상 성과에 두는 오차 범위. 계정 1개 · 사례 4건에서 나온 잠정값이다
SIGNAL = 0.15     # 이번 달 실제 성과 ÷ 곡선 예측이 1에서 이만큼 벗어나면 평소보다 높다 · 낮다고 적는다
UNSPENT = 0.01    # 예산의 이 비율보다 많이 배분하지 못한 예산 수준부터는 모델이 써 본 적 없는 금액대다
CURRENCY = ("₩", "원", "KRW")   # 성과 지표의 단위가 이 가운데 하나면 금액(매출)이다
KST = timezone(timedelta(hours=9))


# ── 날짜 ────────────────────────────────────────────────────────────────
def kst_today():
    return datetime.now(KST).date()


def parse_day(text):
    try:
        return date.fromisoformat(str(text).strip())
    except ValueError:
        raise ValueError(f"날짜는 YYYY-MM-DD 로 쓴다: {text}") from None


def month_of(day):
    return f"{day:%Y-%m}"


def last_day(day):
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def check_as_of(as_of, today):
    """기준일은 끝난 날이고, 그 뒤로 그 달에 하루는 남아 있어야 한다."""
    if as_of >= today:
        raise ValueError(f"기준일은 끝난 날이어야 한다: {as_of} (어제는 {today - timedelta(days=1)})")
    if as_of == last_day(as_of):
        raise ValueError(f"{as_of}은(는) 그 달의 마지막 날이라 다시 배분할 날이 남아 있지 않다")


def label(month):
    return f"{int(month[:4])}년 {int(month[5:7])}월"


def day_label(day):
    return f"{day.month}월 {day.day}일"


# ── 저장된 응답 ──────────────────────────────────────────────────────────
def ad_call(brand, as_of):
    return {"tool": "get_ad_performance", "brand_name": brand, "start_date": as_of.replace(day=1).isoformat(),
            "end_date": as_of.isoformat(), "time_grain": "month", "group_by": ["media"]}


def target_call(brand, as_of, cost_metric, outcome_metric):
    return {"tool": "get_target_progress_v2", "brand_name": brand, "month": month_of(as_of),
            "as_of_date": as_of.isoformat(), "cost_metric": cost_metric, "revenue_metric": outcome_metric}


def ad_performance(recs, as_of):
    """그 달 1일 ~ 기준일의 매체별 조회 응답 (기록, 봉투). 없으면 (None, None)."""
    rec = sr.pick(recs, "get_ad_performance", time_grain="month", group_by=["media"],
                  start_date=as_of.replace(day=1).isoformat(), end_date=as_of.isoformat())
    if rec is None:
        return None, None
    try:
        env = json.loads(sr.response_text(rec))
    except ValueError:
        env = None
    return rec, env


def target_progress(recs, as_of, cost_metric, outcome_metric):
    """그 달 · 기준일 · 두 지표로 부른 목표 응답 원문. 없으면 None."""
    rec = sr.pick(recs, "get_target_progress_v2", month=month_of(as_of), as_of_date=as_of.isoformat(), media=None,
                  cost_metric=cost_metric, revenue_metric=outcome_metric)
    return None if rec is None else sr.response_text(rec)


def month_to_date(env, cost_metric, outcome_metric, month):
    """{매체: [Net 비용, 성과]}. 비용은 응답 기준(fee_basis)이 gross면 매체 · 달 수수료로 Net으로 바꾼다."""
    for name in (cost_metric, outcome_metric):
        if name not in (env.get("metrics") or []):
            raise ValueError(f"광고 성과 응답에 지표 '{name}'이 없다 — 있는 지표: {', '.join(env.get('metrics') or [])}")
    table = {(f["media"], str(f["month"])[:7]): f for f in env.get("fees") or []} if env.get("fee_basis") == "gross" else {}
    out = {}
    for row in env.get("rows") or []:
        media = row.get("media")
        if media is None or str(row.get("month") or "")[:7] != month:
            continue
        cost = float(row.get(cost_metric) or 0)
        fee = table.get((media, month))
        if fee:
            r = float(fee["rate"]) / 100
            cost = cost / (1 + r) if fee["fee_mode"] == "markup" else cost * (1 - r)
        cell = out.setdefault(str(media), [0.0, 0.0])
        cell[0] += cost
        cell[1] += float(row.get(outcome_metric) or 0)
    return out


def _cells(line):
    line = line.strip()
    return [c.strip() for c in line.strip("|").split("|")] if line.startswith("|") else None


def _amount(cell):
    try:
        return float(cell.replace(",", ""))
    except ValueError:
        return None


def targets(text):
    """목표 원문 → {"budget": 월 예산(Net) 또는 None, "revenue_target": 월 매출 목표 또는 None,
    "media_budgets": {매체: 예산(Net)}, "fee_basis"}. 표가 없는 한 줄 응답(목표 없음)은 모두 비어 있다.

    원문은 첫째 표(| metric | target | … |: cost · revenue 행), 둘째 표(| media | <세부 열…> | metric | target | … |), 수수료가
    있으면 셋째 표(| media | fee_mode | rate |)다. 둘째 표의 세부 열은 서버마다 다르다(campaign_name | included, 또는 그 달의
    디멘션 키 0개 이상). 그래서 머리 행에서 metric · target 열의 자리를 찾고, 세부 열이 모두 `-` 인 행을 매체 행으로 읽는다.
    `fee_basis: gross` 면 매체 예산을 그 매체 수수료로 Net으로 바꾸고(markup: ÷ (1 + r) · commission: × (1 − r)), 월 예산은 바꾼 매체
    예산의 합으로 둔다(첫째 표의 cost 는 매체 예산의 합이다). Gross 인데 매체 행을 읽지 못하면 Net으로 바꿀 수 없으므로 월 예산을
    모르는 것으로 둔다(None)."""
    basis = re.search(r"^fee_basis:\s*(\w+)", text or "", re.M)
    basis = basis.group(1).lower() if basis else None
    first, media, fee = {}, {}, {}
    scope = None   # 둘째 표 안에 있는 동안 (metric 열, target 열)
    for line in (text or "").splitlines():
        cells = _cells(line)
        if cells is None:
            scope = None
            continue
        if set(cells[0]) <= {"-", ":", " "}:
            continue
        if cells[0] == "media":
            scope = (cells.index("metric"), cells.index("target")) if "metric" in cells and "target" in cells else None
        elif scope:
            at_metric, at_target = scope
            if len(cells) > at_target and cells[at_metric] == "cost" and all(c == "-" for c in cells[1:at_metric]):
                media[cells[0]] = _amount(cells[at_target])
        elif len(cells) == 4 and cells[0] in ("cost", "revenue"):
            first[cells[0]] = _amount(cells[1])
        elif len(cells) == 3 and cells[1] in ("markup", "commission"):
            fee[cells[0]] = (cells[1], _amount(cells[2]))
    media = {name: v for name, v in media.items() if v}
    budget = first.get("cost") or None
    if basis == "gross":
        for name, (mode, rate) in fee.items():
            if name in media and rate:
                media[name] = media[name] / (1 + rate / 100) if mode == "markup" else media[name] * (1 - rate / 100)
        budget = sum(media.values()) or None
    return {"budget": budget, "revenue_target": first.get("revenue") or None, "media_budgets": media, "fee_basis": basis}


# ── 계획 ────────────────────────────────────────────────────────────────
def ended_month(as_of, today):
    """기준일이 이미 끝난 달의 날인가. 서버는 끝난 달을 backtest 로만 다시 나눈다."""
    return month_of(as_of) != month_of(today)


def plan_call(brand, as_of, cost_metric, outcome_metric, remaining, today):
    call = {"tool": "start_media_mix_plan", "brand_name": brand, "target_month": month_of(as_of),
            "as_of_date": as_of.isoformat(), "cost_metric": cost_metric, "outcome_metric": outcome_metric,
            "target_budget": remaining}
    if ended_month(as_of, today):
        call["backtest"] = True
    return call


def has_result(plan):
    rev = plan.get("latest_revision") or {}
    return bool(plan.get("summary")) and (rev.get("status") == "succeeded" or (rev.get("number") or 0) >= 1)


def gave_up(plan):
    rev = plan.get("latest_revision") or {}
    return (rev.get("number") or 0) == 0 and rev.get("status") in ("failed", "canceled")


def plan_error(plan):
    return (plan.get("latest_revision") or {}).get("error") or plan.get("error")


def find_plan(recs, as_of, cost_metric, outcome_metric, remaining, today):
    """(쓸 계획 또는 None, [조회 오류 응답]). 그 달 · 기준일 · 두 지표 · 남은 기간 예산이 같고 매체를 빼지 않은 계획 가운데
    결과가 있는 것 > 끝내 실패한 것, 그다음 나중에 저장된 것. 계산 중인 것은 고르지 않는다. 끝난 달이면 backtest 계획만,
    이번 달이면 backtest 가 아닌 계획만 본다(plan_call 이 시작하는 계획과 같다).

    잔여 예산 채우기를 껐거나 반영 중인 피드백이 있는 계획도 고르지 않는다: 예산별 예상 성과(budget_response)는 채운 배분을
    피드백 없이 센 것이라, 그런 계획의 배분으로 낸 월말 예상과 서로 맞지 않는다."""
    best, rank, errors = None, 0, {}
    for rec in recs:
        if rec["_tool"] != "get_media_mix_plan":
            continue
        text = sr.response_text(rec)
        pid = (rec.get("tool_input") or {}).get("plan_id")
        try:
            plan = json.loads(text)
        except ValueError:
            plan = None
        if not isinstance(plan, dict):
            errors[pid] = {"call": "get_media_mix_plan", "plan_id": pid, "response": str(text).strip().split("\n", 1)[0][:300]}
            continue
        errors.pop(pid, None)
        req = plan.get("request")
        if not isinstance(req, dict):
            continue
        same = (req.get("target_month") == month_of(as_of) and str(req.get("as_of_date") or "")[:10] == as_of.isoformat()
                and req.get("cost_metric") == cost_metric and req.get("outcome_metric") == outcome_metric
                and req.get("target_budget") == remaining and not req.get("excluded_media")
                and bool(req.get("backtest")) == ended_month(as_of, today)
                and plan.get("fill_remainder") is True
                and not any(c.get("state") == "active" for c in plan.get("claims") or []))
        state = 2 if has_result(plan) else 1 if gave_up(plan) else 0
        if same and state and state >= rank:
            best, rank = plan, state
    return best, list(errors.values())


# ── 계산 ────────────────────────────────────────────────────────────────
def won(v):
    return int(Decimal(str(v)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def signal(ratio):
    """이번 달 실제 성과 ÷ 곡선 예측 → 높음 · 낮음 · 평소 수준. 비율이 없으면 판단 보류."""
    if ratio is None:
        return "판단 보류"
    if ratio >= 1 + SIGNAL:
        return "높음"
    if ratio <= 1 - SIGNAL:
        return "낮음"
    return "평소 수준"


def _reach(points, value_of, target):
    """예산 오름차순 점들에서 value_of(점)이 target에 처음 닿는 예산을 이웃한 두 점 사이 직선으로 구한다.
    → ("below", 가장 작은 예산): 가장 작은 예산에서 이미 닿는다 · ("inside", 예산) · ("above", None): 범위 안에서 닿지 않는다."""
    if value_of(points[0]) >= target:
        return "below", points[0]["budget"]
    for a, b in zip(points, points[1:]):
        va, vb = value_of(a), value_of(b)
        if vb >= target:
            return "inside", won(a["budget"] + (b["budget"] - a["budget"]) * (target - va) / (vb - va))
    return "above", None


def analyze(plan, mtd, as_of, month_budget, outcome_target, media_budgets):
    """계획 · MTD 실적 → 보고서와 facts가 쓰는 값. mtd는 month_to_date의 결과, month_budget · outcome_target은 없으면 None."""
    days_elapsed = as_of.day
    days_left = (last_day(as_of) - as_of).days
    calibration = (plan.get("mid_month") or {}).get("calibration")
    response = (plan.get("mid_month") or {}).get("budget_response")
    mtd_cost = sum(v[0] for v in mtd.values())
    mtd_outcome = sum(v[1] for v in mtd.values())

    media = []
    for row in plan.get("summary") or []:
        name = row.get("media")
        if name == "*":
            continue
        cost, outcome = float(row["plan"]["cost"]), float(row["plan"]["outcome"])
        cal = (calibration or {}).get(name) or {}
        ratio = cal.get("ratio")
        spent, earned = mtd.get(name, [0.0, 0.0])
        budget = media_budgets.get(name)
        media.append({
            "media": name, "mtd_cost": spent, "mtd_outcome": earned, "mtd_daily": spent / days_elapsed,
            "cost": cost, "daily": cost / days_left,
            "daily_change": None if not spent else (cost / days_left) / (spent / days_elapsed) - 1,
            "outcome": outcome, "ratio": ratio, "days": cal.get("days"), "signal": signal(ratio) if calibration else None,
            "calibrated": outcome * (1.0 if ratio is None else ratio),
            "budget": budget, "budget_left": None if budget is None else budget - spent,
        })
    # 계획에 없는 매체(이번 달에 썼지만 학습 기간에 비용이 없던 매체 등)도 MTD에는 들어 있다. 비용이 0인 매체는 집행한 매체가 아니다.
    others = sorted(name for name, v in mtd.items() if v[0] > 0 and name not in {m["media"] for m in media})
    # 그 매체들에 정해 둔 예산에서 아직 쓰지 않은 금액. 월 예산 − 집행으로 남은 금액을 구했다면 계획 매체에 배분된다.
    others_budget_left = sum(max(media_budgets[name] - mtd[name][0], 0) for name in others if name in media_budgets)
    remaining_cost = sum(m["cost"] for m in media)
    remaining = sum(m["calibrated"] for m in media)
    expected = mtd_outcome + remaining
    low, high = mtd_outcome + remaining * (1 - BAND), mtd_outcome + remaining * (1 + BAND)

    verdict = None
    if outcome_target:
        verdict = "달성 가능" if low >= outcome_target else "달성 어려움" if high < outcome_target else "오차 범위 안"

    points, needed = None, None
    unavailable = "이 서버는 아직 예산별 예상 성과를 제공하지 않아 목표에 필요한 예산을 계산하지 못했습니다." if outcome_target else None
    if response:
        points = []
        known = True
        for p in sorted(response, key=lambda p: p["budget"]):
            known = known and p["unspent"] <= UNSPENT * p["budget"]
            points.append({**p, "known": known, "month_end": mtd_outcome + p["calibrated_outcome"],
                           "month_cost": mtd_cost + p["cost"]})
        usable = [p for p in points if p["known"]]
        if outcome_target and not usable:
            unavailable = "남은 기간에 쓸 금액이 매체들이 써 본 적 없는 금액대라 목표에 필요한 예산을 계산하지 못했습니다."
        if outcome_target and usable:
            needed = {
                key: dict(zip(("where", "budget"), _reach(usable, lambda p: mtd_outcome + p["calibrated_outcome"] * f, outcome_target)))
                for key, f in (("optimistic", 1 + BAND), ("expected", 1.0), ("pessimistic", 1 - BAND))
            }
            needed["range"] = [usable[0]["budget"], usable[-1]["budget"]]
    return {
        "target_month": month_of(as_of), "as_of": as_of, "days_elapsed": days_elapsed, "days_left": days_left,
        "month_budget": month_budget, "outcome_target": outcome_target,
        "mtd_cost": mtd_cost, "mtd_outcome": mtd_outcome, "others": others, "others_budget_left": others_budget_left,
        "remaining_budget": (plan.get("request") or {}).get("target_budget"), "remaining_cost": remaining_cost,
        "remaining_outcome": remaining, "expected": expected, "low": low, "high": high, "verdict": verdict,
        "media": media, "points": points, "needed": needed, "needed_unavailable": None if needed else unavailable,
        "has_calibration": calibration is not None,
        "outcome_unit": plan.get("outcome_unit"), "warnings": plan.get("warnings") or [],
        "unspent": ((plan.get("unspent") or {}).get("total") or 0),
    }


# ── 서식 ────────────────────────────────────────────────────────────────
def fmt_won(v):
    return "–" if v is None else "₩" + f"{won(v):,}"


def _dec(v, q):
    d = Decimal(str(v)).quantize(Decimal(q), rounding=ROUND_HALF_UP)
    return abs(d) if d == 0 else d


def fmt_pct(v, sign=False):
    if v is None:
        return "–"
    d = _dec(v * 100, "0.1")
    return f"{'+' if sign and d > 0 else ''}{d}%"


def fmt_ratio(v):
    return "–" if v is None else f"{_dec(v, '0.01')}배"


def fmt_outcome(v, unit=None):
    """성과 값. 통화 단위(₩ · 원)면 ₩ 정수, 그 밖에는 100 이상은 정수 · 미만은 소수 둘째 자리까지에 단위를 붙인다."""
    if v is None:
        return "–"
    if unit in CURRENCY:
        return fmt_won(v)
    text = f"{won(v):,}" if abs(v) >= 100 else f"{_dec(v, '0.01')}"
    return text + (unit or "")


def facts(r):
    """채팅 의견에 쓸 값. 예산 · 집행 금액은 원 단위 정수, 성과는 단위를 붙인 글자, 비율(rate · change · vs_target)은 % 글자다."""
    unit = r["outcome_unit"]
    out = {
        "target_month": r["target_month"], "as_of_date": r["as_of"].isoformat(),
        "days_elapsed": r["days_elapsed"], "days_left": r["days_left"],
        "month_budget": None if r["month_budget"] is None else won(r["month_budget"]),
        "mtd_cost": won(r["mtd_cost"]),
        "spend_rate": None if not r["month_budget"] else fmt_pct(r["mtd_cost"] / r["month_budget"]),
        "time_rate": fmt_pct(r["days_elapsed"] / (r["days_elapsed"] + r["days_left"])),
        "remaining_budget": r["remaining_budget"], "remaining_daily": won(r["remaining_cost"] / r["days_left"]),
        "mtd_outcome": fmt_outcome(r["mtd_outcome"], unit),
        "outcome_target": None if not r["outcome_target"] else fmt_outcome(r["outcome_target"], unit),
        "expected": fmt_outcome(r["expected"], unit),
        "expected_range": [fmt_outcome(r["low"], unit), fmt_outcome(r["high"], unit)],
        "expected_vs_target": None if not r["outcome_target"] else fmt_pct(r["expected"] / r["outcome_target"]),
        "verdict": r["verdict"],
        "media": [{"media": m["media"], "mtd_daily": won(m["mtd_daily"]), "daily": won(m["daily"]),
                   "daily_change": fmt_pct(m["daily_change"], True), "signal": m["signal"],
                   "ratio": None if m["ratio"] is None else float(_dec(m["ratio"], "0.01"))} for m in r["media"]],
        "not_in_plan": r["others"], "not_in_plan_budget_left": won(r["others_budget_left"]),
        "unspent": won(r["unspent"]), "warnings": r["warnings"],
    }
    if r["needed"]:
        out["needed_budget"] = {k: v for k, v in r["needed"].items()}
    if r["needed_unavailable"]:
        out["needed_budget_unavailable"] = r["needed_unavailable"]
    return out
