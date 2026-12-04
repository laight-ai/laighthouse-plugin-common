"""미디어믹스 예산안 백테스트 타당성 점검 — prepare.py·build_report.py가 쓰는 본체.

과거 대상 달마다 backtest 예산안(get_media_mix_plan의 `baseline`)을 기준월 실적과 견주어, 업무 지침 「미디어믹스 ML 결과
현업 타당성 검증」의 기준 1 · 2 · 3으로 매체별로 판정한다. `baseline` 은 잔여 예산을 채운 배분(계획 기본값)이다.

- 기준 1 성과 추세와 예산 방향: 최근 3개월 효율 추세(개선 · 보합 · 악화)와 상대 변화(매체 증감률 − 총예산 증감률)
- 기준 2 과거 변동폭: 상대 변화를 기준월 이전 12개월 월간 상대 변화의 중앙값 · P90 · 최댓값, 고정 기준 15% · 30%와 견준다
- 기준 3 작년 동기 흐름: 작년 같은 시기(전월 → 당월)의 집행 · 효율 흐름과 올해 제안 흐름
위험마다 포화(get_media_mix_reward_curves) · 프로모션(list_promotions)으로 설명되는지 적는다. 정액제 매체는 판정에서 뺀다.
대상 달의 실제 실적은 총예산과 참고용 「예측 vs 실제」 표에만 쓴다.

월 실적은 get_ad_performance(time_grain month, group_by media, metrics 생략) 응답을 Net 비용으로 바꿔 쓴다.
"""
import html
import json
import os
import re
import statistics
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

TREND = 0.10         # 기준 1: 기준월 효율이 직전 2개월 평균보다 이만큼 높으면 개선 · 낮으면 악화
DIR = 0.05           # 기준 1: 상대 변화가 이보다 크면 추세와 어긋난 방향
NORMAL = 0.15        # 기준 2: 이 안이면 정상
LIMIT = 0.30         # 기준 2: 고정 기준
MIN_HISTORY = 3      # 기준 2: 과거 월간 상대 변화가 이보다 적으면 비교 불가
LY_EFF = 0.15        # 기준 3: 작년 효율 흐름 · 총합 효율 시즌 주의
LY_MOVE = 0.10       # 기준 3: 상대 증감
LY_GAP = 0.20        # 기준 3: 작년 집행 흐름과의 차이
SMALL = 0.03         # 기준월(기준 3은 작년 전월) 비중이 이보다 작은 매체는 소액
SMALL_SHIFT = 0.01   # 기준 2: 소액 매체 비중 변화가 이 안이면 주의까지만
FIXED_CODES = {"BRS"}   # 정액제 매체(네이버 브랜드검색). 계획의 fixed_media도 정액제로 본다
MAX_SPAN_DAYS = 730  # get_ad_performance month grain 상한
SUGGEST = 6
KST = timezone(timedelta(hours=9))


# ── 달 계산 ──────────────────────────────────────────────────────────────
def parse_month(text):
    if not re.fullmatch(r"\d{4}-\d{2}", text or "") or not 1 <= int(text[5:]) <= 12:
        raise ValueError(f"달은 YYYY-MM 이어야 한다: {text}")
    return text


def shift(month, n):
    y, m = int(month[:4]), int(month[5:]) - 1 + n
    return f"{y + m // 12:04d}-{m % 12 + 1:02d}"


def first_day(month):
    return date(int(month[:4]), int(month[5:]), 1)


def last_day(month):
    return first_day(shift(month, 1)) - timedelta(days=1)


def last_closed_month(today):
    return shift(f"{today.year:04d}-{today.month:02d}", -1)


def kst_today():
    return datetime.now(KST).date()


def label(month):
    return f"{int(month[:4])}년 {int(month[5:])}월"


# ── 응답 읽기 ────────────────────────────────────────────────────────────
def window(months, today):
    """조회할 범위: 가장 이른 대상 달의 13개월 전 1일 ~ 가장 늦은 대상 달 말일."""
    start, end = first_day(shift(min(months), -13)), last_day(max(months))
    if (end - start).days + 1 > MAX_SPAN_DAYS:
        raise ValueError("대상 달 사이가 너무 멀다 — 가장 이른 달과 가장 늦은 달이 9개월 안에 들어야 한다"
                         " (13개월 전 실적까지 한 번에 조회한다)")
    return start, end


def default_window(today):
    """대상 달을 정하기 전 첫 조회: 끝난 마지막 달까지 23개월(대상 달 후보는 그중 최근 10개월)."""
    end_month = last_closed_month(today)
    return first_day(shift(end_month, -22)), last_day(end_month)


def call_args(brand, start, end):
    return {"tool": "get_ad_performance", "brand_name": brand, "start_date": start.isoformat(),
            "end_date": end.isoformat(), "time_grain": "month", "group_by": ["media"]}


def ad_performance(recs):
    """가장 최근의 월 · 매체별 조회 응답 (기록, 봉투). 없으면 (None, None)."""
    rec = sr.pick(recs, "get_ad_performance", time_grain="month", group_by=["media"])
    if rec is None:
        return None, None
    try:
        env = json.loads(sr.response_text(rec))
    except ValueError:
        env = None
    return rec, env


def covers(rec, start, end):
    ti = rec.get("tool_input") or {}
    return str(ti.get("start_date"))[:10] <= start.isoformat() and str(ti.get("end_date"))[:10] >= end.isoformat()


def monthly(env, cost_metric, outcome_metric):
    """{매체: {달: [Net 비용, 성과]}}. 비용은 응답 기준(fee_basis)이 gross면 매체 · 달 수수료로 Net으로 바꾼다."""
    for name in (cost_metric, outcome_metric):
        if name not in (env.get("metrics") or []):
            raise ValueError(f"광고 성과 응답에 지표 '{name}'이 없다 — 있는 지표: {', '.join(env.get('metrics') or [])}")
    fees = {(f["media"], f["month"]): f for f in env.get("fees") or []} if env.get("fee_basis") == "gross" else {}
    out = {}
    for row in env.get("rows") or []:
        media, month = row.get("media"), str(row.get("month") or "")[:7]
        if media is None or not month:
            continue
        cost = float(row.get(cost_metric) or 0)
        fee = fees.get((media, month))
        if fee:
            r = float(fee["rate"]) / 100
            cost = cost / (1 + r) if fee["fee_mode"] == "markup" else cost * (1 - r)
        cell = out.setdefault(str(media), {}).setdefault(month, [0.0, 0.0])
        cell[0] += cost
        cell[1] += float(row.get(outcome_metric) or 0)
    return out


def month_total(data, month):
    return sum(by_month.get(month, [0, 0])[0] for by_month in data.values())


def won(v):
    return int(Decimal(str(v)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def plans(recs, cost_metric, outcome_metric, budgets):
    """({달: 쓸 backtest 계획}, [조회 오류 응답]). budgets는 {대상 달: 총예산(원)}이다.

    고르는 순서: 결과가 있는 계획 > 끝내 실패한 계획, 그다음 총예산이 같은 계획, 그다음 나중에 저장된 것. 계산 중인 것은 뺀다.
    총예산이 달라도 버리지는 않는다 — 예산을 확인한 뒤 광고 성과를 다시 받아 그 달 실적이 조금 바뀌어도 계획을 잃지 않게 한다.
    """
    out, rank, errors = {}, {}, {}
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
        errors.pop(pid, None)   # 같은 계획을 다시 불러 받았으면 앞의 일시 오류는 지난 일이다
        req = plan.get("request")
        if not isinstance(req, dict) or not req.get("backtest"):
            continue
        month = req.get("target_month")
        if req.get("cost_metric") != cost_metric or req.get("outcome_metric") != outcome_metric or month not in budgets:
            continue
        if req.get("excluded_media"):
            continue
        if plan.get("fill_remainder") is False:   # 잔여 예산을 채우지 않은 배분은 점검 기준(채운 배분)과 다르다
            continue
        state = 2 if has_result(plan) else 1 if gave_up(plan) else 0
        r = (state, req.get("target_budget") == budgets[month])
        if state and r >= rank.get(month, (0, False)):
            out[month], rank[month] = plan, r
    return out, list(errors.values())


def _revision(plan):
    rev = plan.get("latest_revision") or {}
    return rev.get("status"), rev.get("number") or 0


def has_result(plan):
    """예산안이 있다. 판 0이 끝났거나, 그 뒤 변경(피드백 등)이 실패 · 진행 중이어도 앞 판 결과는 남아 있다."""
    st, number = _revision(plan)
    return bool(plan.get("summary")) and (st == "succeeded" or number >= 1)


def gave_up(plan):
    """판 0 계산이 끝내 실패했다."""
    st, number = _revision(plan)
    return number == 0 and st in ("failed", "canceled")


def plan_error(plan):
    return (plan.get("latest_revision") or {}).get("error") or plan.get("error")


# ── 판정 ────────────────────────────────────────────────────────────────
def ratio(new, old):
    return None if not old else new / old - 1


def p90(values):
    """정렬한 값의 round(0.9 × (n − 1))번째(반올림은 0.5에서 올림)."""
    s = sorted(values)
    return s[int(Decimal(str(0.9 * (len(s) - 1))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))]


def summary_rows(plan):
    """{매체: {"current": 칸, "baseline": 칸}}. 칸은 {cost, outcome}."""
    rows = {}
    for r in plan.get("summary") or []:
        rows[r.get("media")] = {k: {"cost": float((r.get(k) or {}).get("cost") or 0),
                                    "outcome": float((r.get(k) or {}).get("outcome") or 0)} for k in ("current", "baseline")}
    return rows


def own_promotions(text):
    """list_promotions 응답 → [자사 프로모션]. 읽을 수 없는 응답(캘린더 꺼짐 등)이면 None."""
    try:
        body = json.loads(text)
    except ValueError:
        return None
    if not isinstance(body, list):
        return None
    return [p for p in body if isinstance(p, dict) and p.get("promotion_type") == "자사"]


def reward_curves(text):
    """get_media_mix_reward_curves 응답 → {매체: 곡선}. 읽을 수 없는 응답이면 None."""
    try:
        body = json.loads(text)
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def promos_in(promos, month):
    lo, hi = first_day(month).isoformat(), last_day(month).isoformat()
    return [p.get("title") or "제목 없음" for p in promos or []
            if str(p.get("start_date"))[:10] <= hi and str(p.get("end_date"))[:10] >= lo]


class History:
    """월 · 매체별 실적(Net)과 그 합계. 합계는 실적에 있는 모든 매체로 낸다."""

    def __init__(self, data, extra=()):
        self.data, self.media = data, set(data) | set(extra)

    def cost(self, month, media):
        return self.data.get(media, {}).get(month, [0, 0])[0]

    def outcome(self, month, media):
        return self.data.get(media, {}).get(month, [0, 0])[1]

    def eff(self, month, media):
        c = self.cost(month, media)
        return self.outcome(month, media) / c if c else None

    def total(self, month):
        return sum(self.cost(month, m) for m in self.media)

    def total_outcome(self, month):
        return sum(self.outcome(month, m) for m in self.media)

    def share(self, month, media):
        t = self.total(month)
        return self.cost(month, media) / t if t else 0.0

    def realloc(self, month):
        """그 달이 전월보다 다른 매체로 옮긴 비중(%p 절댓값 합 ÷ 2). 전월 합계가 0이면 None."""
        prev = shift(month, -1)
        if not self.total(prev):
            return None
        return sum(abs(self.share(month, m) - self.share(prev, m)) for m in self.media) / 2


def is_fixed(media, plan):
    return media in (plan.get("fixed_media") or []) or str(media).upper() in FIXED_CODES


def judge_month(target, plan, data, curves, promos):
    """대상 달 하나를 업무 지침 기준 1 · 2 · 3으로 판정한다. curves: {매체: 효율 곡선} 또는 None, promos: [자사 프로모션] 또는 None."""
    base = shift(target, -1)
    rows = summary_rows(plan)
    names = [m for m in rows if m != "*"]
    h = History(data, names)
    budget = float((plan.get("request") or {}).get("target_budget") or 0)
    base_total = h.total(base)
    total_change = ratio(budget, base_total)
    proposed = {m: rows[m]["baseline"]["cost"] for m in names}
    share_p = {m: (proposed.get(m, 0) / budget if budget else 0.0) for m in h.media}
    media = sorted((m for m in names if h.cost(base, m) or proposed[m]),
                   key=lambda m: (-h.cost(base, m), -proposed[m], m))
    top2 = [m for m in media if not is_fixed(m, plan) and h.cost(base, m)][:2]
    days = (last_day(target) - first_day(target)).days + 1
    items = []
    for m in media:
        cb, pr = h.cost(base, m), proposed[m]
        g = ratio(pr, cb)
        r = None if g is None or total_change is None else g - total_change
        item = {"media": m, "fixed": is_fixed(m, plan), "top2": m in top2, "base_cost": cb, "proposed_cost": pr,
                "change": g, "relative": r, "share_base": h.share(base, m), "share_proposed": share_p[m]}
        if item["fixed"]:
            items.append(item)
            continue
        small = item["share_base"] < SMALL
        item["c1"] = _trend(h, base, m, r, small)
        item["c2"] = _swing(h, base, m, cb, pr, r, small, share_p[m] - item["share_base"])
        item["c3"] = _season(h, target, m, r)
        item["reasons"] = _reasons(item, h, base, target, (curves or {}).get(m), promos, curves is not None, days)
        item["risk"] = bool(item["reasons"])
        item["explained"] = item["risk"] and all(ok for _, ok, _ in item["reasons"])
        items.append(item)
    past = [x for x in (h.realloc(shift(base, -k)) for k in range(11)) if x is not None]
    moved = sum(abs(share_p[m] - h.share(base, m)) for m in h.media) / 2
    ly, ly1 = shift(target, -12), shift(target, -13)
    ly_eff = (ratio(h.total_outcome(ly) / h.total(ly), h.total_outcome(ly1) / h.total(ly1))
              if h.total(ly) and h.total(ly1) and h.total_outcome(ly1) else None)
    model_eff = sum(rows[m]["baseline"]["outcome"] for m in names) / budget if budget else None
    base_eff = h.total_outcome(base) / base_total if base_total else None
    judged = [i for i in items if not i["fixed"]]
    for i in items:
        if i["fixed"]:   # 정액제 매체가 늘어난 몫을 가장 많이 내준 매체
            losers = sorted(judged, key=lambda j: j["share_proposed"] - j["share_base"])
            i["source"] = losers[0]["media"] if losers and losers[0]["share_proposed"] < losers[0]["share_base"] else None
    return {
        "target_month": target, "base_month": base, "budget": budget, "base_total": base_total,
        "total_change": total_change, "media": items, "top2": top2, "warnings": list(plan.get("warnings") or []),
        "realloc": {"value": moved, "past_max": max(past) if past else None, "risk": bool(past) and moved > max(past)},
        "season": {"base_eff": base_eff, "model_eff": model_eff, "last_year": ly_eff,
                   "caution": None not in (model_eff, base_eff, ly_eff) and model_eff > base_eff and ly_eff <= -LY_EFF},
        "promotions": None if promos is None else {k: promos_in(promos, k) for k in (ly1, ly, base, target)},
        "actual": [{"media": m, "proposed_cost": proposed[m], "proposed_outcome": rows[m]["baseline"]["outcome"],
                    "cost": h.cost(target, m), "outcome": h.outcome(target, m)} for m in media]
                  + [{"media": "합계", "proposed_cost": budget, "proposed_outcome": sum(rows[m]["baseline"]["outcome"] for m in names),
                      "cost": h.total(target), "outcome": h.total_outcome(target)}],
    }


def _trend(h, base, m, r, small):
    """기준 1: 최근 3개월(M-3, M-2, M-1) 효율 추세와 상대 변화."""
    effs = [h.eff(shift(base, -k), m) for k in (2, 1, 0)]
    res = {"effs": effs, "trend": None}
    if None in effs:
        res["verdict"] = "비교 불가"
        return res
    avg = (effs[0] + effs[1]) / 2
    if effs[2] >= (1 + TREND) * avg and effs[2] > effs[0]:
        res["trend"] = "개선"
    elif effs[2] <= (1 - TREND) * avg and effs[2] < effs[0]:
        res["trend"] = "악화"
    else:
        res["trend"] = "보합"
    if r is None:
        res["verdict"] = "비교 불가"
    elif res["trend"] == "보합":
        res["verdict"] = "해당 없음"
    else:
        against = r < -DIR if res["trend"] == "개선" else r > DIR
        res["verdict"] = "위험" if against else "주의" if abs(r) <= DIR else "정상"
    if small and res["verdict"] in ("위험", "주의", "정상"):
        res.update(verdict="참고", raw=res["verdict"])   # 기준월 비중 3% 미만은 참고로만 둔다
    return res


def _swing(h, base, m, cb, pr, r, small, share_shift):
    """기준 2: 상대 변화를 기준월 이전 12개월(MoM 11개)의 상대 변화 절댓값 분포와 견준다."""
    if not cb:
        return {"verdict": "위험", "kind": "new"}
    if not pr:
        return {"verdict": "위험", "kind": "off"}
    moms = []
    for k in range(11):
        t1 = shift(base, -k)
        t0 = shift(t1, -1)
        if h.cost(t0, m) and h.total(t0):
            moms.append(abs(ratio(h.cost(t1, m), h.cost(t0, m)) - ratio(h.total(t1), h.total(t0))))
    if len(moms) < MIN_HISTORY or r is None:
        return {"verdict": "비교 불가", "months": len(moms)}
    s = sorted(moms)
    med, hi, top = statistics.median(s), p90(s), s[-1]
    a = abs(r)
    verdict = "정상" if a <= med or a <= NORMAL else "위험" if a > max(hi, LIMIT) or a > top else "주의"
    res = {"verdict": verdict, "median": med, "p90": hi, "max": top}
    if small and verdict == "위험" and abs(share_shift) <= SMALL_SHIFT:
        res.update(verdict="주의", kind="small")
    return res


def _season(h, target, m, r):
    """기준 3: 작년 같은 시기(LY_M-1 → LY_M)의 집행 · 효율 흐름과 올해 제안 흐름."""
    ly, ly1 = shift(target, -12), shift(target, -13)
    if r is None or not h.cost(ly1, m) or not h.cost(ly, m) or h.share(ly1, m) < SMALL:
        return {"verdict": "비교 불가"}
    spend = ratio(h.cost(ly, m), h.cost(ly1, m))
    rel = spend - ratio(h.total(ly), h.total(ly1))
    eff = ratio(h.eff(ly, m), h.eff(ly1, m))
    if eff is not None and ((eff <= -LY_EFF and r > LY_MOVE) or (eff >= LY_EFF and r < -LY_MOVE)):
        verdict = "위험"
    elif rel * r < 0 and abs(rel - r) > LY_GAP:   # 방향이 반대(어느 쪽이든 0이면 방향이 없다)
        verdict = "주의"
    else:
        verdict = "정상"
    return {"verdict": verdict, "spend": spend, "eff": eff, "relative": rel}


def _reasons(item, h, base, target, curve, promos, have_curves, days):
    """위험마다 (기준, 데이터로 설명되는가, 한 줄 이유). 참작하는 이유는 지침대로 포화와 프로모션(일회성)뿐이다."""
    out = []
    r = item["relative"]
    for key in ("c1", "c2", "c3"):
        c = item[key]
        if c["verdict"] != "위험":
            continue
        cut = r is not None and r < 0
        if key == "c1":
            what = f"효율이 {c['trend']} 중인데 상대 {fmt_pp(r)}"
        elif c.get("kind") == "new":
            what, cut = "기준월에 없던 매체를 새로 켬", False
        elif c.get("kind") == "off":
            what, cut = "기준월에 쓴 매체를 0원으로 끔", False
        elif key == "c2":
            what = f"상대 {fmt_pp(r)}가 과거 P90 {fmt_pct(c['p90'], False)} · 최댓값 {fmt_pct(c['max'], False)} 기준을 넘음"
        else:
            what = f"작년 같은 시기 효율 {fmt_pct(c['eff'])}인데 상대 {fmt_pp(r)}"
        why = None
        if key == "c1" and c["trend"] == "개선" and promos_in(promos, base):
            why = f"기준월 프로모션 「{promos_in(promos, base)[0]}」로 일회성 개선일 수 있음"
        if key == "c3" and promos is not None:
            ly = (bool(promos_in(promos, shift(target, -13))), bool(promos_in(promos, shift(target, -12))))
            if ly != (bool(promos_in(promos, base)), bool(promos_in(promos, target))):
                why = "프로모션 시기가 작년과 다름"
        note = None
        if why is None and cut:
            peak, x = _peak(curve), item["proposed_cost"] / days
            if peak is None:
                note = "효율 곡선이 없어 포화를 확인하지 못함" if have_curves else "효율 곡선을 받지 못해 포화를 확인하지 못함"
            elif x > peak and not peak:
                why = f"포화 구간(효율 곡선의 평균 효율이 처음부터 내려가고, 제안 일평균은 {fmt_won(x)})"
            elif x > peak:
                why = f"포화 구간(제안 일평균 {fmt_won(x)}이 평균 효율 정점 일 {fmt_won(peak)}을 넘음)"
            else:
                note = f"포화 아님(제안 일평균 {fmt_won(x)}, 평균 효율 정점 일 {fmt_won(peak)})"
        if why is None and promos is None and (key == "c3" or c.get("trend") == "개선"):
            note = "; ".join(x for x in (note, "프로모션 일정을 확인하지 못함") if x)
        text = f"{what} — " + (f"참작: {why}" if why else "설명 불가" + (f": {note}" if note else ""))
        out.append((key, why is not None, text))
    return out


def _peak(curve):
    """평균 효율이 가장 높은 일 비용. 곡선이 없거나 모양이 다르면 None."""
    if not isinstance(curve, dict):
        return None
    cost, mean = curve.get("cost"), curve.get("mean")
    if not isinstance(cost, list) or not isinstance(mean, list) or not cost or len(cost) != len(mean):
        return None
    return cost[max(range(len(mean)), key=lambda i: mean[i] if mean[i] is not None else float("-inf"))]


def tally(months):
    """판정 줄(정액제 뺀 매체 × 달)과 위험 줄 집계."""
    rows = [(m, i) for m in months for i in m["media"] if not i["fixed"]]
    risk = [(m, i) for m, i in rows if i["risk"]]
    unexplained = [(m, i) for m, i in risk if not i["explained"]]
    return {"rows": len(rows), "risk": len(risk), "explained": len(risk) - len(unexplained),
            "unexplained": len(unexplained), "top2_unexplained": [(m, i) for m, i in unexplained if i["top2"]]}


# ── 서식 · HTML ─────────────────────────────────────────────────────────
def fmt_won(v):
    return "₩" + f"{won(v):,}"


def _dec(v, q):
    d = Decimal(str(v)).quantize(Decimal(q), rounding=ROUND_HALF_UP)
    return abs(d) if d == 0 else d   # -0.0 을 찍지 않는다


def fmt_pct(v, sign=True):
    if v is None:
        return "–"
    d = _dec(v * 100, "0.1")
    return f"{'+' if sign and d > 0 else ''}{d}%"


def fmt_pp(v):
    if v is None:
        return "–"
    d = _dec(v * 100, "0.1")
    return f"{'+' if d > 0 else ''}{d}%p"


def fmt_share(v):
    return f"{_dec(v * 100, '0.1')}%"


def fmt_eff(v):
    return "–" if v is None else f"{_dec(v, '0.01')}"


def ratio_text(n, d):
    return "–" if not d else fmt_pct(n / d, False)


CSS = """body{margin:0;background:#f5f6f8;color:#262c34;font:14px/1.55 'Pretendard Variable',Pretendard,-apple-system,'Apple SD Gothic Neo','Malgun Gothic',sans-serif}
.page{max-width:1400px;margin:0 auto;padding:24px 24px 64px}h1{margin:0 0 6px;font-size:24px}h2{margin:0;font-size:16px}
.sub{color:#6b7683;font-size:12px}.note{background:#fff8e6;border:1px solid #f3d58a;border-radius:10px;padding:12px 16px;margin:16px 0}
.note li,.card li{margin:2px 0}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:16px 0}
.kpi,.card{background:#fff;border:1px solid #e6e8ec;border-radius:12px}.kpi{padding:14px 16px}.k-v{font-size:22px;font-weight:700}
.card{margin-top:20px}.card-head{padding:14px 20px;border-bottom:1px solid #e6e8ec}.card-body{padding:10px 20px}.wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse}th{font-size:12px;color:#4f5a66;background:#fafbfc;border-bottom:1px solid #dcdfe4;padding:8px 10px;text-align:left;white-space:nowrap}
td{border-bottom:1px solid #eef0f3;padding:7px 10px;vertical-align:top}.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.tag{display:inline-block;padding:0 6px;border-radius:4px;font-size:12px;font-weight:600;white-space:nowrap}
.ok{background:#eef9f4;color:#245c4a}.warn{background:#fff4e0;color:#8a5a00}.flag{background:#fdecec;color:#a12f2f}.na{background:#f1f2f4;color:#5b6570}
.top{display:inline-block;margin-left:4px;padding:0 4px;border:1px solid #c9ced6;border-radius:4px;font-size:11px;color:#4f5a66}
tr.fixed td{background:#fafbfc;color:#5b6570}tr.total td{font-weight:700;background:#fafbfc}details{padding:0 20px 14px}summary{cursor:pointer;padding:10px 0;font-weight:600}"""

TAG = {"정상": "ok", "주의": "warn", "위험": "flag"}


def tag(word):
    return f'<span class="tag {TAG.get(word, "na")}">{html.escape(word)}</span>'


def cell_c1(c):
    effs = " → ".join(fmt_eff(e) for e in c["effs"])
    head = f"{c['trend'] or '추세 불명'} ({effs})"
    if c["verdict"] == "참고":
        return "참고", f"{head} · 기준월 비중 3% 미만, 원래 판정 {c['raw']}"
    if c["verdict"] == "해당 없음":
        return "해당 없음", f"{head} · 기준 2·3으로 봄"
    return c["verdict"], head


def cell_c2(c):
    if c.get("kind") == "new":
        return "위험", "새로 켬"
    if c.get("kind") == "off":
        return "위험", "0원으로 끔"
    if c["verdict"] == "비교 불가":
        return "비교 불가", f"과거 비교 달 {c['months']}개" if c["months"] < MIN_HISTORY else "기준월 실집행 없음"
    note = f"중앙 {fmt_pct(c['median'], False)} · P90 {fmt_pct(c['p90'], False)} · 최대 {fmt_pct(c['max'], False)}"
    if c.get("kind") == "small":
        note += " · 소액 매체라 주의까지만"
    return c["verdict"], note


def cell_c3(c):
    if c["verdict"] == "비교 불가":
        return "비교 불가", "작년 집행이 없거나 비중 3% 미만"
    return c["verdict"], f"집행 {fmt_pct(c['spend'])} · 효율 {fmt_pct(c['eff'])} · 상대 {fmt_pp(c['relative'])}"


CRIT = {"c1": "기준 1", "c2": "기준 2", "c3": "기준 3"}


def month_notes(m):
    e = html.escape
    rl, s = m["realloc"], m["season"]
    notes = [f"재배분 비율 {fmt_share(rl['value'])}(과거 12개월 최댓값 {'–' if rl['past_max'] is None else fmt_share(rl['past_max'])}) "
             + tag("위험" if rl["risk"] else "정상" if rl["past_max"] is not None else "비교 불가"),
             f"총합 효율 기준월 {fmt_eff(s['base_eff'])} → 모델 기대 {fmt_eff(s['model_eff'])}, 작년 같은 시기 효율 흐름 {fmt_pct(s['last_year'])}"
             + (" " + tag("주의") + " 시즌 하락을 반영하지 못했을 수 있습니다" if s["caution"] else "")]
    for i in m["media"]:
        if i["fixed"]:
            src = f" 늘어난 비중은 주로 {e(i['source'])}에서 나왔습니다." if i.get("source") else ""
            notes.append(f"정액제 매체 {e(i['media'])}(판정 제외): {fmt_won(i['base_cost'])} → {fmt_won(i['proposed_cost'])}"
                         f"({fmt_pct(i['change'])}), 비중 {fmt_share(i['share_base'])} → {fmt_share(i['share_proposed'])}.{src}")
    p = m["promotions"]
    if p is None:
        notes.append("프로모션: 일정을 확인하지 못했습니다.")
    else:
        found = [f"{label(k)} {', '.join(v)}" for k, v in p.items() if v]
        notes.append("자사 프로모션: " + (e(" · ".join(found)) if found else "작년 같은 시기와 기준월 · 대상 달 모두 없음"))
    if m["warnings"]:
        notes.append("모델 경고: " + e(" / ".join(m["warnings"])))
    return "<ul>" + "".join(f"<li>{n}</li>" for n in notes) + "</ul>"


def render(brand, cost_metric, outcome_metric, months, failed):
    e = html.escape
    t = tally(months)
    top2 = ", ".join(f"{label(m['target_month'])} {i['media']}" for m, i in t["top2_unexplained"]) or "없음"
    parts = [f"<!doctype html><html lang='ko'><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width, initial-scale=1'>"
             f"<title>{e(brand)} 예산안 백테스트 타당성 점검</title>"
             "<link rel='stylesheet' href='https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css'>"
             f"<style>{CSS}</style></head><body><div class='page'>",
             f"<h1>{e(brand)} 예산안 백테스트 타당성 점검</h1>",
             f"<div class='sub'>지표 {e(cost_metric)} · {e(outcome_metric)} · 대상 달 {e(', '.join(label(m['target_month']) for m in months))}</div>",
             "<div class='note'><b>읽기 전에</b><ul>"
             "<li>현업이 보고 설명을 요구할 만한 제안이 있는지 업무 지침의 세 기준으로 찾습니다. "
             "주의 · 위험은 모델이 틀렸다는 뜻이 아니라, 사람이 보고 근거를 물을 만한 제안이라는 뜻입니다.</li>"
             "<li>백테스트 예산안은 기준월 말일에 그 달 데이터를 모두 갖고 제안했다면 나왔을 값입니다. 당시 실제로 받은 제안과 다를 수 있습니다.</li>"
             "<li>총예산은 대상 달의 실제 집행액(VAT 제외 Net)입니다. 총액을 맞춰 배분만 따로 봅니다.</li>"
             "<li>달마다 끝에 있는 「예측 vs 실제」는 참고용입니다. 실제 집행 배분이 제안과 달라, 제안대로 했을 때의 성과(uplift)는 이 표로 판단할 수 없습니다.</li>"
             "</ul></div>",
             "<div class='kpis'>"
             f"<div class='kpi'><div class='sub'>점검한 달</div><div class='k-v'>{len(months)}개</div></div>"
             f"<div class='kpi'><div class='sub'>위험 줄(정액제 제외 매체 × 달)</div><div class='k-v'>{t['risk']} / {t['rows']}줄</div>"
             f"<div class='sub'>{ratio_text(t['risk'], t['rows'])}</div></div>"
             f"<div class='kpi'><div class='sub'>위험 가운데 데이터로 설명됨</div><div class='k-v'>{t['explained']}줄</div>"
             f"<div class='sub'>설명 불가 {t['unexplained']}줄</div></div>"
             f"<div class='kpi'><div class='sub'>기준월 집행 상위 2개 매체의 설명 불가 위험</div><div class='k-v'>{len(t['top2_unexplained'])}줄</div>"
             f"<div class='sub'>{e(top2)}</div></div></div>"]
    if failed:
        parts.append("<div class='note'><b>계산하지 못한 달</b><ul>" + "".join(
            f"<li>{e(label(m))}: {e(err or '사유 없음')}</li>" for m, err in failed) + "</ul></div>")
    for m in months:
        parts.append(f"<section class='card'><div class='card-head'><h2>{label(m['target_month'])} 예산안</h2>"
                     f"<div class='sub'>기준월 {label(m['base_month'])} 실집행 {fmt_won(m['base_total'])} → 총예산 {fmt_won(m['budget'])}"
                     f"(총예산 증감 {fmt_pct(m['total_change'])})</div></div><div class='card-body'>{month_notes(m)}</div>"
                     "<div class='wrap'><table><thead><tr>"
                     f"<th>매체</th><th class='num'>기준월 실집행</th><th class='num'>제안액</th><th class='num'>증감</th><th class='num'>상대 변화</th>"
                     "<th class='num'>비중 기준월 → 제안</th><th>기준 1 효율 추세(M-3 → M-1)</th><th>기준 2 과거 변동폭(상대)</th>"
                     "<th>기준 3 작년 흐름</th><th>비고</th></tr></thead><tbody>")
        for i in m["media"]:
            name = e(i["media"]) + ("<span class='top'>상위 2</span>" if i["top2"] else "")
            nums = (f"<td class='num'>{fmt_won(i['base_cost'])}</td><td class='num'>{fmt_won(i['proposed_cost'])}</td>"
                    f"<td class='num'>{fmt_pct(i['change'])}</td><td class='num'>{fmt_pp(i['relative'])}</td>"
                    f"<td class='num'>{fmt_share(i['share_base'])} → {fmt_share(i['share_proposed'])}</td>")
            if i["fixed"]:
                parts.append(f"<tr class='fixed'><td>{name}</td>{nums}<td colspan='4'>{tag('판정 제외')}"
                             "<div class='sub'>정액제 매체 — 판정에서 빼고 증감만 보입니다</div></td></tr>")
                continue
            cells = "".join(f"<td>{tag(w)}<div class='sub'>{e(n)}</div></td>" for w, n in
                            (cell_c1(i["c1"]), cell_c2(i["c2"]), cell_c3(i["c3"])))
            why = "".join(f"<div>{CRIT[k]}: {e(text)}</div>" for k, _, text in i["reasons"])
            parts.append(f"<tr><td>{name}</td>{nums}{cells}<td>{why}</td></tr>")
        parts.append("</tbody></table></div><details><summary>참고: 예측 vs 실제</summary>"
                     "<div class='sub'>실제 집행 배분이 제안과 달라 uplift 검증이 아닙니다. 예측이 실제 흐름과 크게 어긋나는지만 참고로 봅니다.</div>"
                     f"<div class='wrap'><table><thead><tr><th>매체</th><th class='num'>제안 {e(cost_metric)}</th><th class='num'>실제 {e(cost_metric)}</th>"
                     f"<th class='num'>예측 {e(outcome_metric)}</th><th class='num'>실제 {e(outcome_metric)}</th>"
                     "<th class='num'>예측 효율</th><th class='num'>실제 효율</th></tr></thead><tbody>")
        for a in m["actual"]:
            cls = " class='total'" if a["media"] == "합계" else ""
            parts.append(f"<tr{cls}><td>{e(a['media'])}</td><td class='num'>{fmt_won(a['proposed_cost'])}</td><td class='num'>{fmt_won(a['cost'])}</td>"
                         f"<td class='num'>{won(a['proposed_outcome']):,}</td><td class='num'>{won(a['outcome']):,}</td>"
                         f"<td class='num'>{fmt_eff(a['proposed_outcome'] / a['proposed_cost'] if a['proposed_cost'] else None)}</td>"
                         f"<td class='num'>{fmt_eff(a['outcome'] / a['cost'] if a['cost'] else None)}</td></tr>")
        parts.append("</tbody></table></div></details></section>")
    eff = f"효율({e(outcome_metric)} ÷ {e(cost_metric)})"
    parts.append("<section class='card'><div class='card-head'><h2>판정 기준(업무 지침)</h2></div><div class='card-body'><ul>"
                 "<li>상대 변화 = 매체 증감률 − 총예산 증감률. 세 기준 모두 이 값으로 봅니다.</li>"
                 f"<li>기준 1: 기준월(M-1) {eff}이 직전 2개월 평균보다 10% 이상 높고 M-3보다 높으면 개선, 10% 이상 낮고 M-3보다 낮으면 악화입니다. "
                 "개선인데 상대 −5%p보다 더 줄이거나 악화인데 +5%p보다 더 늘리면 위험, ±5%p 이내면 주의입니다. 보합은 기준 2 · 3으로만 봅니다. "
                 "기준월 비중 3% 미만 매체는 참고로만 표시합니다.</li>"
                 "<li>기준 2: 기준월 이전 12개월의 매체별 월간 상대 변화 절댓값 11개로 중앙값 · P90 · 최댓값을 구합니다. 과거 중앙값 이하이거나 ±15% 이내면 정상, "
                 "P90과 30% 중 큰 값을 넘거나 과거 최댓값을 넘으면 위험, 그 사이는 주의입니다. 기준월에 쓴 매체를 0원으로 만들거나 새로 켜면 위험입니다. "
                 "기준월 비중 3% 미만 매체는 비중 변화가 ±1%p 이내면 주의까지만 둡니다.</li>"
                 "<li>기준 3: 작년 같은 시기(전월 → 당월) 효율이 15% 이상 떨어졌는데 상대 +10%p를 넘게 늘리거나, 15% 이상 올랐는데 −10%p를 넘게 줄이면 위험입니다. "
                 "작년 집행 흐름(상대)과 방향이 반대이고 차이가 20%p를 넘으면 주의입니다. 작년에 없었거나 비중 3% 미만이던 매체는 비교 불가입니다.</li>"
                 "<li>재배분 비율 = 매체별 비중 변화 절댓값 합 ÷ 2. 과거 12개월 최댓값을 넘으면 위험입니다. "
                 "모델이 기대하는 총합 효율이 기준월보다 오르는데 작년 같은 시기 효율이 15% 이상 떨어졌다면 주의입니다.</li>"
                 "<li>위험마다 이유를 적습니다. 참작하는 이유는 포화(제안 일평균 비용이 효율 곡선의 평균 효율 정점을 넘음)와 프로모션(기준월의 일회성 개선, 작년과 다른 프로모션 시기)뿐이고, "
                 "그 밖에는 설명 불가로 둡니다.</li>"
                 "<li>정액제 매체(브랜드검색 등)는 판정에서 빼고 증감만 보입니다.</li>"
                 "<li>이 보고서는 브랜드 하나만 봅니다. 같은 기준의 위험이 여러 브랜드에서 되풀이되는지는 브랜드별 보고서를 모아 따로 확인합니다.</li>"
                 "</ul></div></section></div></body></html>")
    return "".join(parts)


def facts(months, failed):
    t = tally(months)
    risks = [{"target_month": m["target_month"], "media": i["media"], "top2": i["top2"], "explained": i["explained"],
              "reasons": [f"{CRIT[k]}: {text}" for k, _, text in i["reasons"]]}
             for m in months for i in m["media"] if not i["fixed"] and i["risk"]]
    fixed = [{"target_month": m["target_month"], "media": i["media"], "change": fmt_pct(i["change"]),
              "share": f"{fmt_share(i['share_base'])} → {fmt_share(i['share_proposed'])}", "source": i.get("source")}
             for m in months for i in m["media"] if i["fixed"]]
    month_flags = [{"target_month": m["target_month"], "realloc_risk": m["realloc"]["risk"], "season_caution": m["season"]["caution"]}
                   for m in months if m["realloc"]["risk"] or m["season"]["caution"]]
    return {"months": [m["target_month"] for m in months], "rows": t["rows"], "risk_rows": t["risk"],
            "risk_ratio": ratio_text(t["risk"], t["rows"]), "explained": t["explained"], "unexplained": t["unexplained"],
            "top2_unexplained": [f"{m['target_month']} {i['media']}" for m, i in t["top2_unexplained"]],
            "risks": risks, "fixed": fixed, "month_flags": month_flags,
            "failed": [{"target_month": m, "error": err} for m, err in failed]}
