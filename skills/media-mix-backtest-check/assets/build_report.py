#!/usr/bin/env python3
"""백테스트 결과 → 판정 · HTML 보고서. 저장된 월 · 매체별 광고 성과, get_media_mix_plan, list_promotions,
get_media_mix_reward_curves 응답을 읽는다.

사용법:
  python3 assets/build_report.py --brand <브랜드> --cost <비용 지표> --outcome <성과 지표> --months 2026-03,2026-05 \
      [--skipped "2026-07=사유"]... [--out <경로.html>]

--skipped: 계산을 시작하지 못했거나 기다리다 뺀 달과 그 사유. 보고서의 「계산하지 못한 달」에 함께 싣는다.
--no-promotions / --no-curves: list_promotions · get_media_mix_reward_curves 가 오류로 답했을 때. 저장 응답이 없는 것을
부르라고 하지 않고 "확인하지 못함"으로 판정한다(오류 응답은 저장되지 않을 수 있다). 저장 응답이 있으면 그것을 쓴다.
--analysis: 달마다 Claude가 쓴 분석 글 JSON 파일({"YYYY-MM": "글"}). 그 달 매체별 섹션 위에 싣는다. 처음 실행에서는 빼고,
`facts`로 글을 쓴 뒤 같은 명령에 붙여 다시 실행한다.
--months 가 비고 --skipped 만 있으면 보고서 없이 {"out": null, "facts": …}만 낸다.

출력(JSON 한 줄):
- 광고 성과 응답이 모자라면 {"missing": [...]}, 오류면 {"errors": [...]}
- 끝난 backtest 결과가 없는 달이 있으면 {"missing_plans": [달]}(마지막 조회가 오류로 끝난 계획이 있으면 plan_id 를 붙인 "errors"도)
- 프로모션 · 효율 곡선 응답이 없으면 {"missing": [부를 호출]}(각 항목의 "tool"이 도구 이름이다). 오류 응답은 "확인하지 못함"으로 판정에 적는다
- 아니면 {"out": HTML 경로(모두 실패면 null), "facts": {months, rows, risk_rows, …, failed}}
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I 실행에서도 옆 모듈을 찾는다
import backtest as bt  # noqa: E402
import report_html  # noqa: E402


def read_analysis(path):
    """--analysis 파일 → {"YYYY-MM": 글}. 없으면 {}."""
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except ValueError as exc:
            raise ValueError(f"--analysis 파일이 JSON이 아니다: {exc}") from None
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError('--analysis 파일은 {"YYYY-MM": "글"} 모양이어야 한다')
    return {bt.parse_month(k.strip()): v for k, v in data.items()}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--cost", required=True)
    ap.add_argument("--outcome", required=True)
    ap.add_argument("--months", required=True)
    ap.add_argument("--skipped", action="append", default=[])
    ap.add_argument("--no-promotions", action="store_true")
    ap.add_argument("--no-curves", action="store_true")
    ap.add_argument("--analysis")
    ap.add_argument("--out")
    ap.add_argument("--today", help="시험용(YYYY-MM-DD). 기본 오늘(KST)")
    a = ap.parse_args(argv)
    today = bt.date.fromisoformat(a.today) if a.today else bt.kst_today()
    try:
        months = sorted({bt.parse_month(m.strip()) for m in a.months.split(",") if m.strip()})
        skipped = {bt.parse_month(k.strip()): v.strip() for k, _, v in (x.partition("=") for x in a.skipped)}
        skipped = sorted((m, why) for m, why in skipped.items() if m not in months)   # --months 에 있는 달은 그쪽 결과를 쓴다
        if not months:
            if not skipped:
                raise ValueError("--months 가 비었다")
            bt.sr.emit({"out": None, "facts": bt.facts([], skipped)})
            return 0
        start, end = bt.window(months, today)
        analysis = read_analysis(a.analysis)
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2
    recs = bt.sr.load_records(a.brand)
    rec, env = bt.ad_performance(recs)
    if rec is None or not bt.covers(rec, start, end):
        bt.sr.emit({"missing": [bt.call_args(a.brand, start, end)]})
        return 0
    if not isinstance(env, dict) or not isinstance(env.get("rows"), list):
        bt.sr.emit({"errors": [{"call": "get_ad_performance", "response": bt.sr.response_text(rec).strip()[:300]}]})
        return 0
    try:
        data = bt.monthly(env, a.cost, a.outcome)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    found, errors = bt.plans(recs, a.cost, a.outcome, {m: bt.won(bt.month_total(data, m)) for m in months})
    missing = [m for m in months if m not in found]
    if missing:
        bt.sr.emit({"missing_plans": missing, **({"errors": errors} if errors else {})})
        return 0
    ready = [m for m in months if bt.has_result(found[m])]
    failed = sorted([(m, bt.plan_error(found[m])) for m in months if not bt.has_result(found[m])] + skipped)
    if not ready:
        bt.sr.emit({"out": None, "facts": bt.facts([], failed)})
        return 0
    promo = bt.sr.pick(recs, "list_promotions")
    if promo is not None and not bt.covers(promo, start, end):
        promo = None
    need = [] if promo is not None or a.no_promotions else [
        {"tool": "list_promotions", "brand_name": a.brand, "start_date": start.isoformat(), "end_date": end.isoformat()}]
    curves = {}
    for m in ready:
        pid = found[m].get("plan_id")
        rec = bt.sr.pick(recs, "get_media_mix_reward_curves", plan_id=pid, media=None)
        if rec is None and a.no_curves:
            curves[m] = None
        elif rec is None:
            need.append({"tool": "get_media_mix_reward_curves", "brand_name": a.brand, "plan_id": pid})
        else:
            curves[m] = bt.reward_curves(bt.sr.response_text(rec))
    if need:
        bt.sr.emit({"missing": need})
        return 0
    promos = None if promo is None else bt.own_promotions(bt.sr.response_text(promo))
    done = [bt.judge_month(m, found[m], data, curves[m], promos) for m in ready]
    page = report_html.render(a.brand, a.cost, a.outcome, done, failed, analysis)
    safe = re.sub(r'[\\/:*?"<>| ]', "_", a.brand)
    out = a.out or os.path.join(os.path.expanduser("~"), "Downloads", "laighthouse-reports",
                                f"{safe}_media-mix-backtest_{months[0]}_{months[-1]}.html")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    bt.sr.emit({"out": out.replace("\\", "/"), "facts": bt.facts(done, failed)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
