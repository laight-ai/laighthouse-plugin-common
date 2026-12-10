#!/usr/bin/env python3
"""월중 예산 조정의 조건 계산: 저장된 MTD 광고 성과 · 목표 응답 → 남은 기간에 쓸 금액과 확인 표의 값.

사용법:
  python3 assets/prepare.py --brand <브랜드> --cost <비용 지표> --outcome <성과 지표> [--as-of YYYY-MM-DD] \
      [--month-budget <월 예산, Net 원>] [--remaining <남은 기간에 쓸 금액, Net 원>] [--target <월 성과 목표>]

--as-of 를 주지 않으면 어제(KST)다. --month-budget · --target 은 사용자가 말한 값으로 목표 응답의 값을 대신한다.
--remaining 을 주면 월 예산 − MTD 집행 대신 그 금액을 남은 기간 예산으로 쓴다.

출력(JSON 한 줄):
- 응답이 아직 없으면 {"missing": [부를 호출]}(각 항목의 "tool"이 도구 이름이다)
- 광고 성과 응답이 오류면 {"errors": [...]}
- 아니면 {"target_month", "as_of_date", "days_elapsed", "days_left", "fee_basis", "month_budget", "mtd_cost",
  "remaining_budget", "remaining_daily", "mtd_outcome", "outcome_target", "media": [{media, mtd_cost, mtd_outcome, budget}],
  "start": 부를 start_media_mix_plan 인자}. month_budget 이 null 이면 remaining_budget · start 도 null 이다.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I 실행에서도 옆 모듈을 찾는다
import midmonth as mm  # noqa: E402


def conditions(a, today):
    """(출력 dict, 종료 코드). 보고서도 같은 값을 다시 계산해 쓴다."""
    as_of = mm.parse_day(a.as_of) if a.as_of else today - mm.timedelta(days=1)
    mm.check_as_of(as_of, today)
    recs = mm.sr.load_records(a.brand)
    rec, env = mm.ad_performance(recs, as_of)
    text = mm.target_progress(recs, as_of, a.cost, a.outcome)
    missing = ([mm.ad_call(a.brand, as_of)] if rec is None else []) + (
        [mm.target_call(a.brand, as_of, a.cost, a.outcome)] if text is None else [])
    if missing:
        return {"missing": missing}, None
    if not isinstance(env, dict) or not isinstance(env.get("rows"), list):
        return {"errors": [{"call": "get_ad_performance", "response": mm.sr.response_text(rec).strip()[:300]}]}, None
    month = mm.month_of(as_of)
    mtd = mm.month_to_date(env, a.cost, a.outcome, month)
    if not mtd:
        raise ValueError(f"{mm.label(month)} 1일부터 {mm.day_label(as_of)}까지 광고 성과가 없다")
    goal = mm.targets(text)
    month_budget = a.month_budget if a.month_budget is not None else goal["budget"]
    outcome_target = a.target if a.target is not None else goal["outcome_target"]
    mtd_cost = sum(v[0] for v in mtd.values())
    remaining = a.remaining if a.remaining is not None else (
        None if month_budget is None else mm.won(month_budget - mtd_cost))
    if remaining is not None and remaining <= 0:
        raise ValueError(f"남은 기간에 쓸 금액이 없다: 월 예산 {mm.fmt_won(month_budget)}, "
                         f"{mm.day_label(as_of)}까지 집행 {mm.fmt_won(mtd_cost)}")
    days_left = (mm.last_day(as_of) - as_of).days
    out = {
        "target_month": month, "as_of_date": as_of.isoformat(), "days_elapsed": as_of.day, "days_left": days_left,
        "fee_basis": env.get("fee_basis"),
        "month_budget": None if month_budget is None else mm.won(month_budget),
        "month_budget_from": None if month_budget is None else "user" if a.month_budget is not None else "target",
        "mtd_cost": mm.won(mtd_cost), "remaining_budget": remaining,
        "remaining_from": None if remaining is None else "user" if a.remaining is not None else "month_budget",
        "remaining_daily": None if remaining is None else mm.won(remaining / days_left),
        "mtd_daily": mm.won(mtd_cost / as_of.day),
        "mtd_outcome": sum(v[1] for v in mtd.values()), "outcome_target": outcome_target,
        "outcome_target_from": None if outcome_target is None else "user" if a.target is not None else "target",
        "media": [{"media": name, "mtd_cost": mm.won(v[0]), "mtd_outcome": v[1],
                   "budget": None if name not in goal["media_budgets"] else mm.won(goal["media_budgets"][name])}
                  for name, v in sorted(mtd.items(), key=lambda kv: -kv[1][0])],
        "start": None if remaining is None else mm.plan_call(a.brand, as_of, a.cost, a.outcome, remaining),
    }
    return out, (as_of, mtd, goal, month_budget, outcome_target, remaining, recs)


def arguments(ap):
    ap.add_argument("--brand", required=True)
    ap.add_argument("--cost", required=True)
    ap.add_argument("--outcome", required=True)
    ap.add_argument("--as-of")
    ap.add_argument("--month-budget", type=int)
    ap.add_argument("--remaining", type=int)
    ap.add_argument("--target", type=float)
    ap.add_argument("--today", help="시험용(YYYY-MM-DD). 기본 오늘(KST)")


def main(argv=None):
    ap = argparse.ArgumentParser()
    arguments(ap)
    a = ap.parse_args(argv)
    today = mm.parse_day(a.today) if a.today else mm.kst_today()
    try:
        out, _ = conditions(a, today)
    except (ValueError, SystemExit) as exc:
        print(exc, file=sys.stderr)
        return 2
    mm.sr.emit(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
