#!/usr/bin/env python3
"""월중 예산 조정 보고서: 저장된 MTD 광고 성과 · 목표 · get_media_mix_plan 응답 → HTML 보고서와 채팅 의견에 쓸 값.

사용법:
  python3 assets/build_report.py --brand <브랜드> --cost <비용 지표> --outcome <성과 지표> --outcome-unit <단위> \
      --as-of YYYY-MM-DD --remaining <남은 기간에 쓸 금액, Net 원> [--month-budget <월 예산>] [--target <월 성과 목표>] [--out <경로.html>]

인자는 prepare.py 에 준 것과 같게 준다(--remaining 은 prepare.py 가 낸 remaining_budget).

출력(JSON 한 줄):
- 광고 성과 · 목표 응답이 없으면 {"missing": [...]}, 광고 성과 응답이 오류면 {"errors": [...]}
- 끝난 계획이 없으면 {"missing_plan": true}(마지막 조회가 오류로 끝난 계획이 있으면 "errors"도)
- 계획이 끝내 실패했으면 {"out": null, "failed": 사유}
- 아니면 {"out": HTML 경로, "facts": {...}}
"""
import argparse
import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I 실행에서도 옆 모듈을 찾는다
import midmonth as mm  # noqa: E402
import prepare  # noqa: E402

CSS = """body{margin:0;background:#f5f6f8;color:#262c34;font:14px/1.55 'Pretendard Variable',Pretendard,-apple-system,'Apple SD Gothic Neo','Malgun Gothic',sans-serif}
.page{max-width:1200px;margin:0 auto;padding:24px 24px 64px}h1{margin:0 0 6px;font-size:24px}h2{margin:0;font-size:16px}
.sub{color:#6b7683;font-size:12px}.note{background:#fff8e6;border:1px solid #f3d58a;border-radius:10px;padding:12px 16px;margin:16px 0}.note ul{margin:4px 0;padding-left:18px}
.card{background:#fff;border:1px solid #e6e8ec;border-radius:12px;margin-top:20px}.card-head{padding:14px 20px;border-bottom:1px solid #e6e8ec}.card-body{padding:12px 20px}
.wrap{overflow-x:auto}table{width:100%;border-collapse:collapse}th{font-size:12px;color:#4f5a66;background:#fafbfc;border-bottom:1px solid #dcdfe4;padding:8px 10px;text-align:left;white-space:nowrap}
td{border-bottom:1px solid #eef0f3;padding:7px 10px;vertical-align:top}.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}th.num{text-align:right}
tr.total td{font-weight:700;background:#fafbfc}tr.muted td{color:#8a94a0}tr.now td{background:#f3f7ff}
.tag{display:inline-block;padding:0 6px;border-radius:4px;font-size:12px;font-weight:600;white-space:nowrap}
.ok{background:#eef9f4;color:#245c4a}.warn{background:#fff4e0;color:#8a5a00}.flag{background:#fdecec;color:#a12f2f}.na{background:#f1f2f4;color:#5b6570}
.up{color:#d92d20}.down{color:#1f6feb}.totals{display:flex;flex-wrap:wrap;gap:12px 40px}.totals>div>span{display:block;font-size:12px;color:#4f5a66}
.totals b{font-size:18px;font-weight:600;font-variant-numeric:tabular-nums}.totals small{display:block;color:#6b7683;font-size:12px}p{margin:6px 0}"""

TAG = {"달성 가능": "ok", "오차 범위 안": "warn", "달성 어려움": "flag", "높음": "ok", "낮음": "flag", "평소 수준": "na", "판단 보류": "na"}


BAND_PCT = f"{round(mm.BAND * 100)}%"
SIGNAL_PCT = f"{round(mm.SIGNAL * 100)}%"


def esc(v):
    return html.escape(str(v))


def tag(word):
    return f'<span class="tag {TAG.get(word, "na")}">{esc(word)}</span>'


def signed(text):
    if text.startswith("+"):
        return f"<span class='up'>▲{text[1:]}</span>"
    if text.startswith("-"):
        return f"<span class='down'>▼{text[1:]}</span>"
    return text


def card(title, sub, body):
    return (f'<section class="card"><div class="card-head"><h2>{esc(title)}</h2><div class="sub">{esc(sub)}</div></div>'
            f'<div class="card-body">{body}</div></section>')


def table(head, rows):
    """head: [(제목, 숫자 열인가)], rows: [(tr class, [칸 HTML])]."""
    th = "".join(f'<th{" class=num" if num else ""}>{esc(t)}</th>' for t, num in head)
    body = "".join(
        f'<tr class="{cls}">' + "".join(f'<td{" class=num" if num else ""}>{cell}</td>' for cell, (_, num) in zip(cells, head))
        + "</tr>" for cls, cells in rows)
    return f'<div class="wrap"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def status_card(r, out):
    total_days = r["days_elapsed"] + r["days_left"]
    cells = [
        ("월 예산", mm.fmt_won(r["month_budget"]), "" if r["month_budget"] else "정해 둔 월 예산이 없습니다"),
        (f"{mm.day_label(r['as_of'])}까지 집행", mm.fmt_won(r["mtd_cost"]),
         f"소진율 {mm.fmt_pct(r['mtd_cost'] / r['month_budget'])} · 기간 경과 {mm.fmt_pct(r['days_elapsed'] / total_days)}"
         if r["month_budget"] else f"기간 경과 {mm.fmt_pct(r['days_elapsed'] / total_days)}"),
        (f"남은 {r['days_left']}일에 쓸 금액", mm.fmt_won(r["remaining_budget"]),
         f"하루 평균 {mm.fmt_won(r['remaining_budget'] / r['days_left'])} (지금까지 하루 평균 {mm.fmt_won(r['mtd_cost'] / r['days_elapsed'])})"),
        (f"{mm.day_label(r['as_of'])}까지 성과", out(r["mtd_outcome"]),
         f"목표 {out(r['outcome_target'])} · 진행율 {mm.fmt_pct(r['mtd_outcome'] / r['outcome_target'])}"
         if r["outcome_target"] else "정해 둔 월 목표가 없습니다"),
    ]
    body = '<div class="totals">' + "".join(
        f"<div><span>{esc(k)}</span><b>{esc(v)}</b><small>{esc(note)}</small></div>" for k, v, note in cells) + "</div>"
    if r["others"]:
        body += (f"<p class='sub'>이번 달에 집행했지만 계획에 없는 매체: {esc(', '.join(r['others']))} "
                 "(학습 기간에 비용이 없었거나 계획에서 뺀 매체입니다. 집행과 성과 합계에는 들어 있습니다.)</p>")
        if r["others_budget_left"] >= 1:
            body += (f"<p class='sub'>이 매체들에 정해 둔 예산에서 아직 쓰지 않은 금액은 {esc(mm.fmt_won(r['others_budget_left']))}입니다. "
                     "남은 기간에 쓸 금액을 월 예산에서 집행을 빼서 구했다면 이 금액도 계획의 매체들에 배분됐습니다.</p>")
    return card("① 이번 달 현황", f"{mm.label(r['target_month'])} 1일 ~ {mm.day_label(r['as_of'])} 실적", body)


def allocation_card(r, out):
    has_budget = any(m["budget"] is not None for m in r["media"])
    head = [("매체", False), ("지금까지 집행", True), ("하루 평균", True), ("남은 기간 배분", True), ("하루 평균", True),
            ("하루 평균 증감", True)] + ([("매체 예산까지 남은 금액", True)] if has_budget else []) + [("남은 기간 예상 성과", True)]
    rows = []
    for m in sorted(r["media"], key=lambda m: -m["cost"]):
        cells = [esc(m["media"]), mm.fmt_won(m["mtd_cost"]), mm.fmt_won(m["mtd_daily"]), mm.fmt_won(m["cost"]),
                 mm.fmt_won(m["daily"]), signed(mm.fmt_pct(m["daily_change"], True))]
        if has_budget:
            cells.append(mm.fmt_won(m["budget_left"]))
        rows.append(("", cells + [out(m["calibrated"])]))
    total = ["합계", mm.fmt_won(sum(m["mtd_cost"] for m in r["media"])),
             mm.fmt_won(sum(m["mtd_daily"] for m in r["media"])), mm.fmt_won(r["remaining_cost"]),
             mm.fmt_won(r["remaining_cost"] / r["days_left"]), ""] + ([""] if has_budget else []) + [out(r["remaining_outcome"])]
    rows.append(("total", total))
    body = table(head, rows)
    if r["unspent"] >= 1:
        body += (f"<p class='sub'>배분하지 못한 금액 {mm.fmt_won(r['unspent'])}: 매체들이 하루에 써 본 적 없는 금액대라 "
                 "모델이 더 배정하지 않았습니다.</p>")
    body += ("<p class='sub'>배분은 과거 실적으로 학습한 비용 · 성과 곡선을 따릅니다. 예상 성과에만 「⑤ 이번 달 성과 수준」의 "
             "비율을 곱했습니다. 「매체 예산까지 남은 금액」은 정해 둔 매체 예산에서 지금까지 집행을 뺀 값입니다.</p>"
             if has_budget else
             "<p class='sub'>배분은 과거 실적으로 학습한 비용 · 성과 곡선을 따릅니다. 예상 성과에만 「⑤ 이번 달 성과 수준」의 "
             "비율을 곱했습니다.</p>")
    start = r["as_of"] + mm.timedelta(days=1)
    return card("② 남은 기간 매체별 배분", f"{mm.day_label(start)} ~ {mm.day_label(mm.last_day(r['as_of']))} ({r['days_left']}일)", body)


def projection_card(r, out):
    rows = [("", [f"{mm.day_label(r['as_of'])}까지 실적", out(r["mtd_outcome"])]),
            ("", ["남은 기간 예상", out(r["remaining_outcome"])]),
            ("total", ["월말 예상", out(r["expected"])]),
            ("", [f"예상 범위(남은 기간 예상 ±{BAND_PCT})", f"{out(r['low'])} ~ {out(r['high'])}"])]
    if r["outcome_target"]:
        rows.append(("", ["월 목표", out(r["outcome_target"])]))
        rows.append(("", ["월말 예상 ÷ 목표", f"{mm.fmt_pct(r['expected'] / r['outcome_target'])} "
                          f"({mm.fmt_pct(r['low'] / r['outcome_target'])} ~ {mm.fmt_pct(r['high'] / r['outcome_target'])}) {tag(r['verdict'])}"]))
    body = table([("항목", False), ("값", True)], rows)
    body += ("<p class='sub'>이미 끝난 날의 실적은 확정값이라 오차 범위를 두지 않고, 남은 기간 예상에만 둡니다. "
             "달성 가능: 범위 아래쪽도 목표 이상 · 달성 어려움: 범위 위쪽도 목표 미만 · 오차 범위 안: 목표가 범위 안에 있어 어느 쪽이라고 말할 수 없음.</p>")
    return card("③ 월말 예상 성과", "지금까지 실적 + 남은 기간 예상", body)


def _need(item):
    if item["where"] == "below":
        return f"{mm.fmt_won(item['budget'])} 이하"
    return "범위 안에서 닿지 않음" if item["where"] == "above" else mm.fmt_won(item["budget"])


def needed_card(r, out):
    if r["points"] is None:
        return card("④ 목표에 필요한 예산", "", "<p>이 서버는 아직 예산별 예상 성과를 제공하지 않습니다.</p>")
    body = ""
    if r["needed"]:
        n = r["needed"]
        span = f"{mm.fmt_won(n['range'][0])} ~ {mm.fmt_won(n['range'][1])}"
        lead = {"inside": f"남은 기간 예산이 <b>{esc(mm.fmt_won(n['expected']['budget']))}</b>이면 월말 예상이 목표에 닿습니다.",
                "below": f"계산한 가장 작은 예산(<b>{esc(mm.fmt_won(n['expected']['budget']))}</b>)에서도 월말 예상이 목표 이상입니다.",
                "above": f"계산한 범위({span}) 안에서는 월말 예상이 목표에 닿지 않습니다."}[n["expected"]["where"]]
        body += (f"<p>{lead}</p><ul><li>남은 기간 성과가 예상보다 {BAND_PCT} 높을 때: {esc(_need(n['optimistic']))}</li>"
                 f"<li>남은 기간 성과가 예상보다 {BAND_PCT} 낮을 때: {esc(_need(n['pessimistic']))}</li>"
                 f"<li>계산한 범위: {span}</li></ul>")
    elif not r["outcome_target"]:
        body += "<p>정해 둔 월 목표가 없어 필요한 예산은 계산하지 않았습니다. 아래 표로 예산별 예상 성과만 보입니다.</p>"
    else:
        body += f"<p>{esc(r['needed_unavailable'])}</p>"
    head = [("남은 기간 예산", True), ("지금 계획 대비", True), ("배분한 금액", True), ("월 집행 합계", True), ("월말 예상 성과", True)] + (
        [("목표 대비", True)] if r["outcome_target"] else []) + [("비고", False)]
    rows = []
    for p in r["points"]:
        note = "지금 계획" if p["ratio"] == 1 else ""
        if not p["known"]:
            note = (note + " · " if note else "") + f"배분하지 못한 금액 {mm.fmt_won(p['unspent'])} — 써 본 적 없는 금액대"
        cells = [mm.fmt_won(p["budget"]), mm.fmt_pct(p["ratio"]), mm.fmt_won(p["cost"]), mm.fmt_won(p["month_cost"]), out(p["month_end"])]
        if r["outcome_target"]:
            cells.append(mm.fmt_pct(p["month_end"] / r["outcome_target"]))
        rows.append(("now" if p["ratio"] == 1 else "" if p["known"] else "muted", cells + [esc(note)]))
    body += table(head, rows)
    body += ("<p class='sub'>남은 기간 예산만 바꿔 같은 방식으로 다시 배분한 결과입니다. 「써 본 적 없는 금액대」부터는 모델이 예산을 다 "
             "배정하지 못해 성과가 더 늘지 않는 것처럼 보이지만, 한계가 아니라 모르는 구간입니다."
             + (" 필요한 예산은 그 아래 점들로만 계산했습니다." if r["needed"] else "") + "</p>")
    return card("④ 목표에 필요한 예산", "남은 기간 예산을 바꾸면 월말 성과가 얼마나 달라지는지", body)


def signal_card(r):
    if not r["has_calibration"]:
        return card("⑤ 이번 달 성과 수준", "", "<p>이 서버는 아직 이번 달 성과 수준을 제공하지 않습니다.</p>")
    rows = [("", [esc(m["media"]), "–" if m["days"] is None else f"{m['days']}일", mm.fmt_ratio(m["ratio"]), tag(m["signal"])])
            for m in sorted(r["media"], key=lambda m: -m["cost"])]
    body = table([("매체", False), ("이번 달 집행한 날", True), ("실제 성과 ÷ 곡선 예측", True), ("이번 달 수준", False)], rows)
    body += (f"<p class='sub'>이번 달 실제 성과를 과거 곡선이 같은 비용에서 예측한 성과로 나눈 값입니다. 1배보다 {SIGNAL_PCT} 이상 "
             "높으면 「높음」, 낮으면 「낮음」입니다. 집행한 날이 7일보다 적으면 판단을 보류합니다. 이 비율로 예산을 옮기지는 않았습니다 — "
             "몇 주의 변화가 계속될지는 사람이 판단할 일입니다.</p>")
    return card("⑤ 이번 달 성과 수준", "매체별로 이번 달이 평소 곡선보다 높은지 낮은지", body)


def render(brand, cost_metric, outcome_metric, r):
    def out(v):
        return esc(mm.fmt_outcome(v, r["outcome_unit"]))

    warnings = "".join(f"<li>{esc(w)}</li>" for w in r["warnings"])
    note = ("<div class='note'><b>읽는 법</b><ul>"
            "<li>금액은 모두 VAT 제외 Net입니다.</li>"
            "<li>남은 날에 쓸 금액을 과거 실적으로 학습한 곡선에 따라 매체에 나눈 제안입니다. 이번 달 성과로 매체 예산을 옮기는 "
            "재배분이 아닙니다.</li>"
            f"<li>오차 범위 ±{BAND_PCT}는 한 계정의 사례 몇 건에서 나온 잠정값입니다.</li>"
            f"{warnings}</ul></div>")
    return (f"<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{esc(brand)} 월중 예산 조정</title><style>{CSS}</style></head><body><div class='page'>"
            f"<h1>{esc(brand)} 월중 예산 조정</h1>"
            f"<div class='sub'>{mm.label(r['target_month'])} · 기준일 {mm.day_label(r['as_of'])} · {esc(cost_metric)} · {esc(outcome_metric)}</div>"
            f"{note}{status_card(r, out)}{allocation_card(r, out)}{projection_card(r, out)}{needed_card(r, out)}{signal_card(r)}"
            "<p class='sub' style='margin-top:24px'>— by LaightAI</p></div></body></html>")


def main(argv=None):
    ap = argparse.ArgumentParser()
    prepare.arguments(ap)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    today = mm.parse_day(a.today) if a.today else mm.kst_today()
    try:
        if not a.as_of or a.remaining is None:
            raise ValueError("--as-of 와 --remaining 을 prepare.py 가 낸 값 그대로 준다")
        cond, state = prepare.conditions(a, today)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    if state is None:
        mm.sr.emit(cond)
        return 0
    as_of, mtd, goal, month_budget, outcome_target, remaining, recs = state
    plan, errors = mm.find_plan(recs, as_of, a.cost, a.outcome, remaining, today)
    if plan is None:
        mm.sr.emit({"missing_plan": True, **({"errors": errors} if errors else {})})
        return 0
    if not mm.has_result(plan):
        mm.sr.emit({"out": None, "failed": mm.plan_error(plan)})
        return 0
    r = mm.analyze(plan, mtd, as_of, month_budget, outcome_target, goal["media_budgets"])
    safe = re.sub(r'[\\/:*?"<>| ]', "_", a.brand)
    out = a.out or os.path.join(os.path.expanduser("~"), "Downloads", "laighthouse-reports",
                                f"{safe}_midmonth-budget_{as_of.isoformat()}.html")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(render(a.brand, a.cost, a.outcome, r))
    mm.sr.emit({"out": out.replace("\\", "/"), "facts": mm.facts(r)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
