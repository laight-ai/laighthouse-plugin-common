"""미디어믹스 예산안 백테스트 타당성 점검 — prepare.py·build_report.py가 쓰는 본체.

과거 대상 달마다 backtest 예산안(get_media_mix_plan의 `baseline`)을 M-1 실적과 견주어, 업무 지침 「미디어믹스 ML 결과
현업 타당성 검증」의 기준 1 · 2 · 3으로 매체별로 판정한다. `baseline` 은 잔여 예산을 채운 배분(계획 기본값)이다.

- 기준 1 성과 추세와 예산 방향: 최근 3개월 효율 추세(개선 · 보합 · 악화)와 상대 변화(매체 증감률 − 총예산 증감률)
- 기준 2 과거 변동폭: 상대 변화를 M-1 이전 12개월 월간 상대 변화의 중앙값 · P90 · 최댓값, 고정 기준 15% · 30%와 견준다
- 기준 3 전년 동월 흐름: 전년 동월(M-13 → M-12)의 집행 · 효율 흐름과 올해 제안 흐름
기준 초과 판정마다 포화(get_media_mix_reward_curves) · 프로모션(list_promotions)으로 설명되는지 적는다. 정액제 매체는 판정에서 뺀다.
대상 달의 실제 실적은 총예산과 참고용 「예측 vs 실제」 표에만 쓴다.

월 실적은 get_ad_performance(time_grain month, group_by media, metrics 생략) 응답을 Net 비용으로 바꿔 쓴다.
"""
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

TREND = 0.10         # 기준 1: M-1 효율이 직전 2개월 평균보다 이만큼 높으면 개선 · 낮으면 악화
DIR = 0.05           # 기준 1: 상대 변화가 이보다 크면 추세와 어긋난 방향
NORMAL = 0.15        # 기준 2: 이 안이면 정상
LIMIT = 0.30         # 기준 2: 고정 기준
MIN_HISTORY = 3      # 기준 2: 과거 월간 상대 변화가 이보다 적으면 판정 불가
LY_EFF = 0.15        # 기준 3: 전년 동월 효율 흐름 · 총합 효율 시즌 주의
LY_MOVE = 0.10       # 기준 3: 상대 증감
LY_GAP = 0.20        # 기준 3: 전년 동월 집행 흐름과의 차이
SMALL = 0.03         # M-1(기준 3은 M-13) 비중이 이보다 작은 매체는 소액
SMALL_SHIFT = 0.01   # 기준 2: 소액 매체 비중 변화가 이 안이면 주의까지만
FIXED_RE = re.compile(r"(?<![a-z])brs(?![a-z])")   # 정액제 매체(네이버 브랜드검색). 계획의 fixed_media도 정액제로 본다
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
        if req.get("as_of_date"):   # 달 중간에서 남은 날만 다시 나눈 계획은 한 달의 예산안이 아니다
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
    """{매체: {"baseline": {cost, outcome}}} — 예산안 제안. M-1 실적은 광고 성과 응답(History)에서 읽는다."""
    rows = {}
    for r in plan.get("summary") or []:
        b = r.get("baseline") or {}
        rows[r.get("media")] = {"baseline": {"cost": float(b.get("cost") or 0), "outcome": float(b.get("outcome") or 0)}}
    return rows


def own_promotions(text):
    """list_promotions 응답 → [자사 프로모션]. 읽을 수 없는 응답(캘린더 꺼짐 등)이면 None."""
    try:
        body = json.loads(text)
    except ValueError:
        return None
    if not isinstance(body, list):
        return None
    return [p for p in body if isinstance(p, dict) and p.get("promotion_type") != "타사"]   # 유형이 비면 자사로 본다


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
    """계획이 고정한 매체, 또는 네이버 브랜드검색(저장 훅 ad_performance_domain.is_naver_brs와 같은 규칙)."""
    name = str(media).lower()
    return (media in (plan.get("fixed_media") or []) or bool(FIXED_RE.search(name))
            or ("브랜드검색" in name and ("네이버" in name or "naver" in name)))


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
        item["reasons"], item["explain"] = _reasons(item, base, target, (curves or {}).get(m), promos, curves is not None, days)
        item["risk"] = bool(item["reasons"])
        item["explained"] = item["risk"] and all(ok for _, ok, _ in item["reasons"])
        items.append(item)
    base_days = (last_day(base) - first_day(base)).days + 1
    gain = {i["media"]: _gain((curves or {}).get(i["media"]), i["base_cost"] / base_days) for i in items if not i["fixed"]}
    for i in items:
        if not i["fixed"] and not all(ok for _, ok, _ in i["reasons"]):
            i["plan_why"] = _plan_why(i, gain, (curves or {}).get(i["media"]), base_days, days)
    past = [x for x in (h.realloc(shift(base, -k)) for k in range(11)) if x is not None]
    moved = sum(abs(share_p[m] - h.share(base, m)) for m in h.media) / 2
    ly, ly1 = shift(target, -12), shift(target, -13)
    ly_eff = (ratio(h.total_outcome(ly) / h.total(ly), h.total_outcome(ly1) / h.total(ly1))
              if h.total(ly) and h.total(ly1) and h.total_outcome(ly1) else None)
    model_eff = sum(rows[m]["baseline"]["outcome"] for m in names) / budget if budget else None
    base_eff = h.total_outcome(base) / base_total if base_total else None
    judged = [i for i in items if not i["fixed"]]
    for i in items:
        if i["fixed"]:   # 정액제 매체의 비중이 늘었으면, 그 몫을 가장 많이 내준 매체
            losers = sorted(judged, key=lambda j: j["share_proposed"] - j["share_base"])
            grew = i["share_proposed"] > i["share_base"]
            i["source"] = losers[0]["media"] if grew and losers and losers[0]["share_proposed"] < losers[0]["share_base"] else None
    return {
        "target_month": target, "base_month": base, "budget": budget, "base_total": base_total,
        "total_change": total_change, "media": items, "warnings": list(plan.get("warnings") or []),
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
        res["verdict"] = "판정 불가"
        return res
    avg = (effs[0] + effs[1]) / 2
    if effs[2] >= (1 + TREND) * avg and effs[2] > effs[0]:
        res["trend"] = "개선"
    elif effs[2] <= (1 - TREND) * avg and effs[2] < effs[0]:
        res["trend"] = "악화"
    else:
        res["trend"] = "보합"
    if r is None:
        res["verdict"] = "판정 불가"
    elif res["trend"] == "보합":   # 지침: 보합은 기준 2 · 3으로만 본다 — 기준 1로는 주의 · 기준 초과를 내지 않는다
        res["verdict"] = "정상"
    else:
        up = res["trend"] == "개선"
        against = r < -DIR if up else r > DIR
        opposite = r < 0 if up else r > 0   # 지침 「±5%p 이내 → 주의(방향은 맞지 않지만 크지 않음)」: 맞는 방향이면 크기와 상관없이 정상
        res["verdict"] = "기준 초과" if against else "주의" if opposite else "정상"
    if small and res["verdict"] in ("기준 초과", "주의", "정상"):
        res.update(verdict="참고", raw=res["verdict"])
    return res


def _swing(h, base, m, cb, pr, r, small, share_shift):
    """기준 2: 상대 변화를 M-1 이전 12개월(MoM 11개)의 상대 변화 절댓값 분포와 견준다."""
    if not cb:
        return {"verdict": "기준 초과", "kind": "new"}
    if not pr:
        return {"verdict": "기준 초과", "kind": "off"}
    history = []   # (달, 그 달의 전월 대비 상대 변화 절댓값)
    for k in range(11):
        t1 = shift(base, -k)
        t0 = shift(t1, -1)
        if h.cost(t0, m) and h.total(t0):
            history.append((t1, abs(ratio(h.cost(t1, m), h.cost(t0, m)) - ratio(h.total(t1), h.total(t0)))))
    if len(history) < MIN_HISTORY or r is None:
        return {"verdict": "판정 불가", "months": len(history)}
    s = sorted(v for _, v in history)
    med, hi, top = statistics.median(s), p90(s), s[-1]
    a = abs(r)
    verdict = "정상" if a <= med or a <= NORMAL else "기준 초과" if a > max(hi, LIMIT) or a > top else "주의"
    res = {"verdict": verdict, "median": med, "p90": hi, "max": top, "history": history[::-1]}
    if small and verdict == "기준 초과" and abs(share_shift) <= SMALL_SHIFT:
        res.update(verdict="주의", kind="small")
    return res


def _season(h, target, m, r):
    """기준 3: 전년 동월(M-13 → M-12)의 집행 · 효율 흐름과 올해 제안 흐름."""
    ly, ly1 = shift(target, -12), shift(target, -13)
    if r is None or not h.cost(ly1, m) or not h.cost(ly, m) or h.share(ly1, m) < SMALL:
        return {"verdict": "판정 불가"}
    spend = ratio(h.cost(ly, m), h.cost(ly1, m))
    rel = spend - ratio(h.total(ly), h.total(ly1))
    eff = ratio(h.eff(ly, m), h.eff(ly1, m))
    if eff is not None and ((eff <= -LY_EFF and r > LY_MOVE) or (eff >= LY_EFF and r < -LY_MOVE)):
        verdict = "기준 초과"
    elif rel * r < 0 and abs(rel - r) > LY_GAP:   # 방향이 반대(어느 쪽이든 0이면 방향이 없다)
        verdict = "주의"
    else:
        verdict = "정상"
    return {"verdict": verdict, "spend": spend, "eff": eff, "relative": rel}


def _is_zero(v):
    return fmt_share(abs(v)) == "0.0%"


def _moved(g, tc):
    """예산안이 이 매체를 얼마나 움직였는지와 총예산 흐름을 문장으로. 상대 변화(g − tc)를 말로 푼다."""
    if g is None:
        move = "예산안은 이 매체에 새로 예산을 배정했습니다."
    elif _is_zero(g):
        move = "예산안은 이 매체 예산을 M-1과 같게 두었습니다."
    else:
        same = tc is not None and not _is_zero(tc) and (g > 0) == (tc > 0)
        how = ("만" if abs(g) < abs(tc) else "나") if same else ""
        move = f"예산안은 이 매체를 {fmt_share(abs(g))}{how} {'늘렸습니다' if g > 0 else '줄였습니다'}."
    if tc is None:
        return move
    total = "총예산은 M-1과 같습니다." if _is_zero(tc) else f"총예산은 M-1보다 {fmt_share(abs(tc))} {'늘었습니다' if tc > 0 else '줄었습니다'}."
    return f"{move} {total}"


def _reasons(item, base, target, curve, promos, have_curves, days):
    """기준 초과 판정마다 (기준, 데이터로 설명되는가, 이유 문장)의 목록과, 기준별 (설명되는가, 설명 · 확인한 것만 적은 문장,
    포화를 확인했으면 그림용 효율 곡선 · 정점 · 제안 · M-1 하루 평균).
    참작하는 이유는 지침대로 포화와 프로모션(일회성)뿐이다."""
    out, explain = [], {}
    r, g = item["relative"], item["change"]
    tc = None if r is None or g is None else g - r
    for key in ("c1", "c2", "c3"):
        c = item[key]
        if c["verdict"] != "기준 초과":
            continue
        cut = r is not None and r < 0
        if key == "c1":
            e0, e2 = c["effs"][0], c["effs"][2]
            what = (f"효율이 {'좋아지고' if c['trend'] == '개선' else '나빠지고'} 있습니다"
                    f"({label(shift(base, -2))} {fmt_eff(e0)} → {label(base)} {fmt_eff(e2)}). {_moved(g, tc)}")
        elif c.get("kind") == "new":
            what, cut = f"M-1에 쓰지 않은 매체에 {josa(fmt_won(item['proposed_cost']), '을')} 새로 배정했습니다.", False
        elif c.get("kind") == "off":
            what, cut = f"M-1에 {josa(fmt_won(item['base_cost']), '을')} 쓴 매체를 0원으로 껐습니다.", False
        elif key == "c2":
            line = max(c["p90"], LIMIT)
            past = (f"과거 {len(c['history'])}개월 동안 이 매체 증감률은 총예산 증감률과 보통 {fmt_share(c['median'])}p, "
                    f"가장 크게는 {fmt_share(c['max'])}p 벌어졌습니다.")
            now = (f"이번 예산안은 {fmt_share(abs(r))}p 벌어져(이 매체 {fmt_pct(g)}, 총예산 {fmt_pct(tc)}) "
                   + ("과거 최댓값보다 크게 움직였습니다." if abs(r) > c["max"] and abs(r) <= line
                      else f"과거 상위 10%(P90 {fmt_share(c['p90'])}p)와 고정 기준 30%p 중 큰 값인 {fmt_share(line)}p를 넘었습니다."))
            what = f"{past} {now}"
        else:
            ly = f"{label(shift(target, -13))} → {label(shift(target, -12))}"
            what = (f"전년 동월({ly})에는 이 매체 효율이 {fmt_share(abs(c['eff']))} "
                    f"{'올랐습니다' if c['eff'] > 0 else '떨어졌습니다'}. {_moved(g, tc)}")
        why = None
        if key == "c1" and c["trend"] == "개선" and promos_in(promos, base):
            why = f"M-1에 자사 프로모션 「{promos_in(promos, base)[0]}」 기간이 있어 효율 개선이 일회성일 수 있습니다."
        if key == "c3" and promos is not None:
            ly = (bool(promos_in(promos, shift(target, -13))), bool(promos_in(promos, shift(target, -12))))
            if ly != (bool(promos_in(promos, base)), bool(promos_in(promos, target))):
                why = "프로모션 시기가 전년 동월과 달라 그때와 다르게 움직일 수 있습니다."
        notes, sat = [], None
        if why is None and cut:
            top, x = _peak(curve), item["proposed_cost"] / days
            peak, falls = top or (None, False)
            if top is not None:   # 보고서 그림용: 효율 곡선과 정점 · 제안 · M-1 하루 평균
                sat = {"points": [(c_, m_) for c_, m_ in zip(curve["cost"], curve["mean"]) if isinstance(m_, (int, float))],
                       "peak": peak, "falls": falls, "proposed": x,
                       "base": item["base_cost"] / ((last_day(base) - first_day(base)).days + 1)}
            if top is None:
                notes.append("효율 곡선이 없어 포화인지 확인하지 못했습니다." if have_curves else "효율 곡선을 받지 못해 포화인지 확인하지 못했습니다.")
            elif not falls:
                notes.append(f"효율 곡선의 평균 효율이 곡선 끝(하루 {fmt_won(peak)})까지 떨어지지 않아 포화로 볼 수 없습니다.")
            elif x > peak and not peak:
                why = (f"효율 곡선을 보면 이 매체는 예산을 늘릴수록 평균 효율이 처음부터 떨어집니다. "
                       f"제안한 하루 평균 {fmt_won(x)}도 포화 구간이라 줄인 것이 설명됩니다.")
            elif x > peak:
                why = (f"효율 곡선상 평균 효율은 하루 {fmt_won(peak)}에서 가장 높은데, 줄인 뒤에도 하루 평균 {josa(fmt_won(x), '으로')} 그보다 많습니다. "
                       "포화 구간이라 줄인 것이 설명됩니다.")
            else:
                notes.append(f"효율 곡선상 평균 효율은 하루 {fmt_won(peak)}에서 가장 높은데, 제안한 하루 평균 {josa(fmt_won(x), '은')} 그보다 적어 포화 구간이 아닙니다.")
        if why is None and promos is None and (key == "c3" or c.get("trend") == "개선"):
            notes.append("프로모션 일정을 확인하지 못했습니다.")
        tail = why if why else " ".join(notes + ["데이터(포화 · 프로모션)로는 설명되지 않습니다."])
        out.append((key, why is not None, f"{what} {tail}"))
        explain[key] = (why is not None, why or " ".join(notes), sat)
    return out, explain


def _gain(curve, x):
    """효율 곡선에서 하루 x원을 쓰다가 1원을 더 쓸 때 늘어나는 성과 — (하루 비용 × 평균 효율)의, x가 든 구간 기울기.
    곡선 끝을 넘으면 마지막 구간으로 본다. 곡선이 없거나 모양이 다르면 None."""
    if not isinstance(curve, dict) or not isinstance(curve.get("cost"), list) or not isinstance(curve.get("mean"), list):
        return None
    pts = [(c, m) for c, m in zip(curve["cost"], curve["mean"]) if isinstance(c, (int, float)) and isinstance(m, (int, float))]
    if len(pts) < 2 or len(curve["cost"]) != len(curve["mean"]):
        return None
    k = next((n for n in range(1, len(pts)) if pts[n][0] >= x), len(pts) - 1)
    (c0, m0), (c1, m1) = pts[k - 1], pts[k]
    return None if c1 == c0 else (c1 * m1 - c0 * m0) / (c1 - c0)


def _plan_why(item, gain, curve, base_days, days):
    """설명되지 않는 기준 초과가 있는 매체: 예산안이 왜 그렇게 배분했는지. 배분은 1원을 더 쓸 때 늘어나는 성과가 큰 매체로
    예산을 옮기므로, M-1 하루 평균에서의 그 값을 정액제를 뺀 매체끼리 견준다. 이 매체 곡선이 없으면 None."""
    mine = gain.get(item["media"])
    if mine is None:
        return None
    xb, xp = item["base_cost"] / base_days, item["proposed_cost"] / days
    after = _gain(curve, xp)
    ranked = sorted(((m, v) for m, v in gain.items() if v is not None), key=lambda mv: -mv[1])
    rank = 1 + sum(v > mine for _, v in ranked)
    place = "가장 많습니다" if rank == 1 else "가장 적습니다" if rank == len(ranked) else f"{rank}번째입니다"
    where = f"M-1 하루 평균 {fmt_won(xb)}에서 이 매체에 1원을 더 쓰면" if xb else "M-1에 쓰지 않은 이 매체에 1원을 처음 쓰면"
    moves = ("늘지 않" if fmt_eff(abs(mine)) == "0.00" else f"{fmt_eff(abs(mine))} {'늘' if mine > 0 else '오히려 줄'}")
    effect = f"효율 곡선으로 보면 {where} 성과가 {moves}"
    text = [f"예산 증가에 대한 성과 효율이 가장 좋은 매체로 예산을 재분배합니다. "
            + (f"{effect}어, 효율 곡선이 있는 매체 {len(ranked)}개 중 {place}." if len(ranked) > 1 else f"{effect}습니다.")]
    if after is not None and fmt_eff(after) != fmt_eff(mine):
        text.append(f"예산안대로 하루 평균 {josa(fmt_won(xp), '을')} 쓰면 이 값은 {josa(fmt_eff(after), '으로')} "
                    f"{'줄어듭니다' if after < mine else '늘어납니다'}.")
    c1 = item["c1"]
    if c1["verdict"] == "기준 초과" and not item["explain"]["c1"][0]:
        text.append(f"다만 효율 곡선은 M-1 ~ M-4와 전년 동월의 실적 데이터를 학습합니다. 최근 데이터일수록 가중치를 높이지만 그 차이가 크지 않아, "
                    f"최근 3개월 동안 효율이 {'나빠진' if c1['trend'] == '악화' else '좋아진'} 흐름은 약하게만 반영됩니다.")
    return {"text": " ".join(text), "lines": text, "bars": ranked, "base_daily": xb, "proposed_daily": xp, "after": after}


def _peak(curve):
    """(평균 효율이 가장 높은 일 비용, 그 뒤에 평균 효율이 내려가는 점이 있는가). 곡선이 없거나 모양이 다르면 None."""
    if not isinstance(curve, dict):
        return None
    cost, mean = curve.get("cost"), curve.get("mean")
    if not isinstance(cost, list) or not isinstance(mean, list) or not cost or len(cost) != len(mean):
        return None
    valid = [i for i in range(len(mean)) if isinstance(mean[i], (int, float))]
    if not valid:
        return None
    top = max(valid, key=lambda i: (mean[i], i))   # 같은 값이면 뒤쪽 — 평평한 구간은 내려가는 구간이 아니다
    return cost[top], any(mean[i] < mean[top] for i in valid if i > top)


def tally(months):
    """판정 줄(정액제 뺀 매체 × 달)과 기준 초과 줄 집계."""
    rows = [(m, i) for m in months for i in m["media"] if not i["fixed"]]
    risk = [(m, i) for m, i in rows if i["risk"]]
    unexplained = [(m, i) for m, i in risk if not i["explained"]]
    return {"rows": len(rows), "risk": len(risk), "explained": len(risk) - len(unexplained),
            "unexplained": len(unexplained), "top2_unexplained": [(m, i) for m, i in unexplained if i["top2"]]}


# ── 서식 ────────────────────────────────────────────────────────────────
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


def josa(text, particle):
    """숫자(₩1,290,323 · 5.43)나 한글 뒤에 받침에 맞는 조사를 붙인다. particle: 을 · 은 · 으로.
    ₩ 금액은 「원」으로 읽으므로 받침 뒤 조사다. 그 밖의 숫자는 마지막 숫자를 읽는 소리로 본다
    (0은 영 · 십 · 백 · 천 · 만 모두 받침, 1 · 7 · 8은 ㄹ, 2 · 4 · 5 · 9는 받침 없음)."""
    last = text[-1]
    if text.startswith("₩"):
        kind = "final"
    elif last.isdigit():
        kind = "vowel" if last in "2459" else "rieul" if last in "178" else "final"
    elif "가" <= last <= "힣":
        jong = (ord(last) - 0xAC00) % 28
        kind = "vowel" if jong == 0 else "rieul" if jong == 8 else "final"
    else:
        kind = "final"
    after_final, after_vowel = {"을": ("을", "를"), "은": ("은", "는"), "으로": ("으로", "로")}[particle]
    light = kind == "vowel" or (particle == "으로" and kind == "rieul")
    return text + (after_vowel if light else after_final)


def ratio_text(n, d):
    return "–" if not d else fmt_pct(n / d, False)


CRIT = {"c1": "기준 1", "c2": "기준 2", "c3": "기준 3"}


def facts(months, failed):
    t = tally(months)
    risks = [{"target_month": m["target_month"], "media": i["media"], "top2": i["top2"], "explained": i["explained"],
              "reasons": [f"{CRIT[k]}: {text}" for k, _, text in i["reasons"]],
             **({"plan_why": i["plan_why"]["text"]} if i.get("plan_why") else {})}
             for m in months for i in m["media"] if not i["fixed"] and i["risk"]]
    fixed = [{"target_month": m["target_month"], "media": i["media"], "change": fmt_pct(i["change"]),
              "share": f"{fmt_share(i['share_base'])} → {fmt_share(i['share_proposed'])}", "source": i.get("source")}
             for m in months for i in m["media"] if i["fixed"]]
    month_flags = [{"target_month": m["target_month"], "realloc_risk": m["realloc"]["risk"], "season_caution": m["season"]["caution"]}
                   for m in months if m["realloc"]["risk"] or m["season"]["caution"]]
    media = [{"target_month": m["target_month"], "media": i["media"], "fixed": i["fixed"], "top2": i["top2"],
              "change": fmt_pct(i["change"]), "relative": fmt_pp(i["relative"]),
              "share": f"{fmt_share(i['share_base'])} → {fmt_share(i['share_proposed'])}",
              **({} if i["fixed"] else {k: i[k]["verdict"] for k in ("c1", "c2", "c3")}),
              **({} if i["fixed"] or not i["c1"].get("trend") else {"trend": i["c1"]["trend"]})}
             for m in months for i in m["media"]]
    return {"months": [m["target_month"] for m in months], "rows": t["rows"], "risk_rows": t["risk"],
            "risk_ratio": ratio_text(t["risk"], t["rows"]), "explained": t["explained"], "unexplained": t["unexplained"],
            "top2_unexplained": [f"{m['target_month']} {i['media']}" for m, i in t["top2_unexplained"]],
            "risks": risks, "fixed": fixed, "month_flags": month_flags, "media": media,
            "failed": [{"target_month": m, "error": err} for m, err in failed]}
