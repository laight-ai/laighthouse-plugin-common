#!/usr/bin/env python3
"""캠페인 예산 방향 보고서: 저장된 get_campaign_budget_direction 응답 → HTML 보고서(광고비–ROAS 산점도)와 채팅 답변에 쓸 문장.

사용법:
  python3 assets/build_report.py --brand <브랜드> --campaign <캠페인> [--media <매체>] [--start YYYY-MM-DD] [--end YYYY-MM-DD]
      [--cost-metric <지표>] [--revenue-metric <지표>] [--out <경로.html>]

--media · --start · --end · --cost-metric · --revenue-metric 은 도구에 준 인자와 같게 준다(주지 않았으면 빼고).

출력(JSON 한 줄):
- 응답이 아직 없으면 {"missing": [부를 호출]}(각 항목의 "tool"이 도구 이름이다)
- 도구가 거절했으면 {"errors": [{"call", "response"}]}(response 는 도구가 보낸 메시지 첫 줄)
- 아니면 {"out": HTML 경로, "facts": {...}}. facts 의 문장은 채팅에 그대로 옮겨 쓴다.
"""
import argparse
import html
import json
import os
import re
import sys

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
VERDICT = {
    "increase": "늘리는 쪽",
    "decrease": "줄이는 쪽",
    "depends_on_margin": "마진에 따라 다름",
    "explore_increase": "판단 보류 — 늘려 보는 시험 제안",
    "explore_decrease": "판단 보류 — 줄여 보는 시험 제안",
}
SEASON = {"deep_winter": "한겨울", "winter": "겨울", "transition": "환절기", "summer": "여름", "deep_summer": "한여름"}
EXCLUDED = {"few_spend_days": "앞뒤 구간에 광고비를 쓴 날이 10일 미만", "zero_revenue": "앞뒤 구간 중 매출이 0 이하",
            "flat_revenue": "매출이 변하지 않아 범위를 낼 수 없음"}
FEE_BASIS = {"net": "Net(대행 수수료 제외)", "gross": "Gross(대행 수수료 포함)"}


# ── 숫자 ────────────────────────────────────────────────────────────────
def won(v):
    return "₩{:,}".format(int(round(v)))


def pct(v):
    """ROAS · 증분 ROAS. 100% 기준과 견주는 값이라 반올림이 기준을 넘나들지 않게 한다. 99.6은 소수 한 자리로 쓰고,
    딱 100.0은 「약 100%」로 쓴다 — 도구가 소수 한 자리로 반올림해 보내므로 99.96과 100.04가 모두 100.0으로 온다."""
    if v == 100:
        return "약 100%"
    if round(v) == 100:
        return "{:.1f}%".format(v)
    return "{:,}%".format(int(round(v)))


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
def verdict_reason(d):
    ev, code, rule = d["evidence"], d["verdict"]["code"], d["verdict"]["rule"]
    n, inc, el = ev["usable_events"], ev["incremental_roas"], ev["elasticity"]
    times = "광고비 수준이 바뀐 {}번을 합치면".format(n)
    if rule == "too_few_events":
        text = ("광고비 수준이 바뀐 때 가운데 잴 수 있는 것이 {}번뿐이라(2번 이상 필요) 방향을 정하지 못했습니다.".format(n)
                if n else "광고비 수준이 바뀐 때 가운데 잴 수 있는 것이 없어 방향을 정하지 못했습니다.")
    elif rule == "incremental_below_breakeven":
        text = "{} 추가로 쓴 광고비가 매출로 {}만 돌아왔습니다(증분 ROAS, 100% 미만).".format(times, pct_range(inc))
    elif rule == "revenue_kept_pace":
        text = ("{} 추가 광고비의 증분 ROAS가 {}로 100% 이상이고, 매출이 광고비만큼 따라 늘었습니다(탄력성 {}, 1에 닿음)."
                .format(times, pct_range(inc), el_range(el)))
    elif rule == "profitable_but_diminishing":
        text = ("{} 추가 광고비의 증분 ROAS가 {}로 100% 이상이지만, 매출은 광고비보다 덜 늘었습니다(탄력성 {}, 1 미만)."
                .format(times, pct_range(inc), el_range(el)))
    elif rule == "inconclusive":
        text = "{} 증분 ROAS가 {}로 100%에 걸쳐 있어 방향을 정하지 못했습니다.".format(times, pct_range(inc))
    else:
        text = "판정 규칙 {}".format(rule)
    if code in ("explore_increase", "explore_decrease"):
        cur = d["current"]
        text += " 최근 {}일 ROAS가 {}로 100% {} {} 보는 쪽을 제안합니다.".format(
            cur["recent_spend_days"], pct(cur["recent_roas"]), "이상이라" if code == "explore_increase" else "미만이라",
            "늘려" if code == "explore_increase" else "줄여")
    return text


def margin_line(d):
    if d["verdict"]["code"] != "depends_on_margin":
        return None
    inc = d["evidence"]["incremental_roas"]
    return ("브랜드의 손익분기 ROAS(마진으로 본전이 되는 ROAS)가 {}보다 낮으면 늘리는 쪽, {}보다 높으면 줄이는 쪽입니다. "
            "그 사이면 아직 판단할 수 없습니다. 평균 ROAS가 아니라 이 범위와 견줍니다.").format(pct(inc["low"]), pct(inc["high"]))


def change_facts(d):
    """방향이 정해졌을 때 다음 한 번의 변경폭. 「마진에 따라 다름」은 늘릴 때와 줄일 때를 하나씩 낸다."""
    events = {e["change_date"]: e for e in d["events"]}
    items = []
    for c in d["changes"]:
        up = c["direction"] == "increase"
        verb = ("올리", "올려", "올린", "올립니다") if up else ("내리", "내려", "내린", "내립니다")
        basis = [events[day] for day in c["basis_change_dates"] if day in events]
        sizes = [abs(e["after"]["avg_daily_cost"] / e["before"]["avg_daily_cost"] - 1) for e in basis]
        if c["method"] == "median_past_change" and len(basis) == 1:
            source = "이 캠페인이 과거에 예산을 {} 것은 {} 한 번이고, 그때 폭이 {}였습니다.".format(
                verb[2], basis[0]["change_date"], whole(sizes[0]))
        elif c["method"] == "median_past_change" and basis:
            source = "이 캠페인이 과거에 예산을 {} {}번의 변동폭({})의 중앙값은 {}입니다.".format(
                verb[2], len(basis), " · ".join(whole(v) for v in sorted(sizes)), whole(c["method_step"]))
        elif c["method"] == "exploration_step":
            source = "과거에 같은 방향으로 예산을 바꾼 때 가운데 잴 수 있는 것이 없어, 시험할 때 쓰는 폭(10 · 20 · 30% 가운데 하나)으로 잡았습니다."
        else:
            source = None
        limit = None
        if "step_limited" in c["cautions"]:
            wanted = c["current_daily_cost"] * (1 + c["method_step"] if up else 1 - c["method_step"])
            tried, bound = c["tried_daily_cost"], c["limit_daily_cost"]
            edge = "높은" if up else "낮은"
            if c["limit"] == "readable_step_beyond_tried":
                limit = ("그 폭대로면 {}이지만, 14일 평균으로 써 본 가장 {} 수준은 {}입니다. 써 본 적 없는 금액대로는 14일 안에 결과를 읽을 수 있는 "
                         "가장 작은 폭({})만 더 나가도록 {}까지만 {}.").format(
                    won(wanted), edge, won(tried), whole(abs(bound / tried - 1)), won(bound), verb[3])
            elif c["limit"] == "tail_step_beyond_tried":
                limit = ("그 폭대로면 {}이지만, 14일 평균으로 써 본 가장 {} 수준은 {}입니다. 써 본 적 없는 금액대로는 한 번에 그 수준에서 "
                         "{}까지만 벗어나도록 {}까지만 {}.").format(
                    won(wanted), edge, won(tried), whole(abs(bound / tried - 1)), won(bound), verb[3])
            else:
                limit = "그 폭대로면 {}이지만, 14일 평균으로 써 본 가장 {} 수준({})을 벗어나는 금액대라 {}까지만 {}.".format(
                    won(wanted), edge, won(tried), won(bound), verb[3])
        cautions = []
        if "beyond_tried_level" in c["cautions"] and not limit:  # limit 문장이 써 본 적 없는 금액대임을 이미 말한다
            cautions.append("바꾼 뒤 금액({})은 조회 기간에 14일 평균으로 써 본 적 없는 수준입니다. 결과가 과거와 다를 수 있습니다.".format(won(c["daily_cost"])))
        items.append({"label": "하루 예산 {} {}기".format(whole(c["step"]), verb[0]),
                      "plan": "하루 광고비를 최근 {}일 평균 {}에서 {}으로 {} 씁니다.".format(
                          d["current"]["recent_spend_days"], won(c["current_daily_cost"]), won(c["daily_cost"]), verb[1]),
                      "source": source, "limit": limit, "cautions": cautions})
    if not items:
        return None
    return {"items": items, "next": "가장 알맞은 금액이 아니라 다음 한 번의 변경폭입니다. 바꾼 뒤 14일이 지나면 방향을 다시 확인하고, "
                                    "한 번 더 바꾸려면 앞 변경에서 28일을 띄웁니다. 그래야 변경마다 효과를 따로 잴 수 있습니다."}


def exploration_facts(x):
    if x is None:
        return None
    up = x["direction"] == "increase"
    step = int(round(x["step"] * 100))
    base, test = won(x["baseline_daily_cost"]), won(x["test_daily_cost"])
    b, p = x["revenue_at_breakeven"], x["revenue_if_proportional"]
    # 시험 기준은 도구가 광고비를 쓴 마지막 28일로 잡는다(판정 카드의 「최근 14일」과 다르다).
    plan = ("하루 광고비를 기준 수준(광고비를 쓴 최근 28일 평균) {}에서 {}로 {}일 동안 {} 쓴 뒤, 같은 기간 원래대로 되돌려 비교합니다."
            .format(base, test, x["days"], "올려" if up else "내려"))
    if up:
        reading = "시험 기간 하루 평균 매출이 {} 미만이면 원래 예산이 낫고, ".format(won(b))
        reading += ("{} 이상이면 올린 예산이 낫습니다. 그 사이면 마진에 따라 다릅니다.".format(won(p)) if p > b
                    else "그 이상이면 올린 예산이 낫습니다.")
    else:
        reading = "시험 기간 하루 평균 매출이 {}보다 많으면 줄인 예산이 낫고, ".format(won(b))
        reading += ("{} 이하면 원래 예산이 낫습니다. 그 사이면 마진에 따라 다릅니다.".format(won(p)) if p < b
                    else "그 이하면 원래 예산이 낫습니다.")
    reading += " 비교 기준인 같은 28일의 하루 평균 매출은 {}입니다.".format(won(x["baseline_daily_revenue"]))
    cautions = []
    if "noisy_revenue" in x["cautions"]:
        cautions.append("이 캠페인은 하루 매출의 오르내림이 커서, 이 폭의 차이를 가려내려면 {}일쯤 필요합니다. {}일 시험으로는 결론이 나지 않을 가능성이 큽니다."
                        .format(x["required_days"], x["days"]) if x["required_days"]
                        else "최근 매출이 없어 시험 결과로 차이를 가려낼 수 없습니다.")
    if "exceeds_observed_spend" in x["cautions"]:
        cautions.append("가장 작은 폭(10%)도 조회 기간에 써 본 하루 광고비 범위를 벗어납니다. 써 본 적 없는 금액대라 결과가 평소와 다를 수 있습니다.")
    return {"label": "하루 예산 {}% {} 보기".format(step, "올려" if up else "내려"), "plan": plan, "reading": reading,
            "cautions": cautions}


def season_facts(chart):
    winters, summers = chart["deep_winters"], chart["deep_summers"]
    comparable = winters >= 2 and summers >= 2
    note = None if comparable else (
        "이 기간에 한겨울이 {}번, 한여름이 {}번 들어 있습니다. 같은 계절이 두 번 이상 있어야 계절 차이와 캠페인 자체의 변화(자리 잡기 · 운영 변경)를 "
        "구분할 수 있으므로, 계절 때문이라고 말하지 않습니다.".format(winters, summers))
    rows = [{"season": SEASON[s["season"]], "spend_days": s["spend_days"], "avg_daily_cost": won(s["avg_daily_cost"]),
             "roas": pct(s["roas"])} for s in chart["seasons"]]
    return {"deep_winters": winters, "deep_summers": summers, "comparable": comparable, "note": note, "rows": rows}


def facts(d):
    c, cur, ev = d["campaign"], d["current"], d["events"]
    excluded = {}
    for e in ev:
        if e["excluded"]:
            label = EXCLUDED.get(e["excluded"], e["excluded"])
            excluded[label] = excluded.get(label, 0) + 1
    return {
        "campaign": {"brand": c["brand"], "media": c["media"], "campaign_name": c["campaign_name"],
                     "period": "{} ~ {}".format(c["start_date"], c["end_date"]), "spend_days": c["spend_days"],
                     "first_spend_date": c["first_spend_date"], "last_spend_date": c["last_spend_date"],
                     "zero_revenue_days": c["zero_revenue_days"], "fee_basis": FEE_BASIS.get(c["fee_basis"], c["fee_basis"]),
                     "cost_metric": c["metrics"]["cost"], "revenue_metric": c["metrics"]["revenue"]},
        "verdict": {"code": d["verdict"]["code"], "label": VERDICT.get(d["verdict"]["code"], d["verdict"]["code"]),
                    "reason": verdict_reason(d)},
        "margin_line": margin_line(d),
        "current": {"recent_spend_days": cur["recent_spend_days"], "recent_daily_cost": won(cur["recent_avg_daily_cost"]),
                    "recent_roas": pct(cur["recent_roas"]), "period_roas": pct(cur["period_roas"])},
        "events": {"usable": d["evidence"]["usable_events"], "listed": len(ev), "excluded": excluded},
        "change": change_facts(d),
        "exploration": exploration_facts(d["exploration"]),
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
    tag = {"increase": "up", "decrease": "down", "depends_on_margin": "mid"}.get(v["code"], "na")
    verdict = "<p><span class='tag {}'>{}</span></p><p>{}</p>".format(tag, esc(v["label"]), esc(v["reason"]))
    if f["margin_line"]:
        verdict += "<p>{}</p>".format(esc(f["margin_line"]))
    cur = f["current"]
    verdict += ("<div class=totals><div><span>최근 {}일 하루 평균 광고비</span><b>{}</b></div><div><span>최근 {}일 ROAS</span><b>{}</b></div>"
                "<div><span>조회 기간 ROAS</span><b>{}</b></div><div><span>판정에 쓴 예산 변경</span><b>{}번</b></div></div>").format(
        cur["recent_spend_days"], cur["recent_daily_cost"], cur["recent_spend_days"], cur["recent_roas"], cur["period_roas"],
        f["events"]["usable"])
    change = ""
    if f["change"]:
        for i in f["change"]["items"]:
            change += "<p><b>{}</b></p><p>{}</p>".format(esc(i["label"]), esc(" ".join(t for t in (i["plan"], i["source"], i["limit"]) if t)))
            if i["cautions"]:
                change += "<div class=note><ul>{}</ul></div>".format("".join("<li>{}</li>".format(esc(t)) for t in i["cautions"]))
        change = card("다음 변경폭", "이 캠페인이 과거에 겪은 변동폭을 기준으로 잡고, 써 본 적 없는 금액대로는 한 걸음만 나갑니다", change + "<p>{}</p>".format(esc(f["change"]["next"])))
    explore = ""
    if x:
        explore = "<p><b>{}</b></p><p>{}</p><p>{}</p>".format(esc(x["label"]), esc(x["plan"]), esc(x["reading"]))
        if x["cautions"]:
            explore += "<div class=note><ul>{}</ul></div>".format("".join("<li>{}</li>".format(esc(t)) for t in x["cautions"]))
        explore = card("시험 제안", "판단할 근거가 모자랄 때, 예산을 잠시 바꿔 보고 결과를 읽는 법", explore)
    caveat = "<p class=caveat>{}</p>".format(esc(f["seasons"]["note"])) if f["seasons"]["note"] else ""
    chart_data = {"daily": d["chart"]["daily"], "monthly": d["chart"]["monthly"],
                  "events": [{"n": i, "day": e["change_date"], "used": not e["excluded"],
                              "b": [e["before"]["avg_daily_cost"], e["before"]["roas"]],
                              "a": [e["after"]["avg_daily_cost"], e["after"]["roas"]],
                              "inc": e["incremental_roas"]} for i, e in enumerate(d["events"], 1)]}
    data = json.dumps(chart_data, ensure_ascii=False).replace("</", "<\\/")
    sub = "{} · {} · {} · 광고비 쓴 날 {}일 · 금액 기준 {} · 지표 {} / {}".format(
        c["brand"], c["media"] or "매체 없음", c["period"], c["spend_days"], c["fee_basis"], c["cost_metric"], c["revenue_metric"])
    body = (card("판정", "목표 수치 없이 증분 ROAS 100% · 탄력성 1 두 기준으로만 정합니다", verdict) + change + explore
            + card("광고비와 ROAS", "점 하나 = 하루 · 두 축 모두 로그 눈금 · 색은 계절",
                   LEGEND + caveat + CHART) + card("예산 수준이 바뀐 때", "앞 14일과 뒤 14일의 하루 평균을 비교했습니다", events_table(d["events"]))
            + card("계절별 요약", "1월 20일(한겨울) · 7월 21일(한여름)에서 며칠 떨어졌는지로 다섯 칸", season_table(f["seasons"]))
            + "<details class=card><summary>월별 표</summary><div class=card-body>{}</div></details>".format(monthly_table(d["chart"]))
            + "<details class=card><summary>일별 표</summary><div class=card-body>{}</div></details>".format(daily_table(d["chart"]))
            + "<ul class=notes>{}</ul>".format("".join("<li>{}</li>".format(n) for n in NOTES)))
    return (TEMPLATE.replace("%TITLE%", esc(c["campaign_name"])).replace("%SUB%", esc(sub)).replace("%BODY%", body)
            .replace("%DATA%", data))


def card(title, sub, body):
    return ("<section class=card><div class=card-head><h2>{}</h2><div class=sub>{}</div></div><div class=card-body>{}</div></section>"
            .format(esc(title), esc(sub), body))


NOTES = (
    "증분 ROAS = 뒤 구간과 앞 구간의 하루 평균 매출 차이 ÷ 하루 평균 광고비 차이 × 100. 추가로 쓴(아낀) 광고비 1원이 매출을 얼마나 더(덜) 냈는지입니다.",
    "탄력성 = 광고비가 1% 바뀔 때 매출이 몇 % 바뀌었는지. 1이면 매출이 광고비만큼 따라 움직였다는 뜻입니다.",
    "광고비가 0인 날은 ROAS를 계산할 수 없어 점에서 뺐습니다. 매출이 0인 날은 아래 「매출 0」 띠에 모았습니다.",
    "월별 중심점은 그 달 하루 평균 광고비(광고비를 쓴 날 기준)와 그 달 ROAS(매출 합 ÷ 광고비 합)입니다. 점 색은 그 달 15일의 계절입니다.",
    "예산 변경 선분은 앞 14일과 뒤 14일의 평균 두 점을 잇습니다. 선분이 오른쪽 아래로 기울수록 추가 광고비의 효율이 낮았다는 뜻입니다.",
    "봄과 가을은 모두 「환절기」 회색이라 서로 구분하지 않습니다. 어느 쪽인지는 월별 경로의 월 표시로 확인합니다.",
)

LEGEND = """<div class=legend id=legend></div>"""
CHART = """<div class=chart-wrap id=wrap style="aspect-ratio: 960 / 600">
<svg id=axes viewBox="0 0 960 600" aria-hidden=true></svg>
<canvas id=plot role=img aria-label="일별 광고비 대비 ROAS 산점도"></canvas>
<svg id=pathLayer viewBox="0 0 960 600" style="pointer-events:none"></svg>
<svg id=overlay viewBox="0 0 960 600" style="pointer-events:none"></svg>
<div class=tip id=tip></div></div>
<div class=toggles><label><input type=checkbox id=tMonth checked> 월별 경로</label><label><input type=checkbox id=tEvent checked> 예산 변경</label></div>"""

TEMPLATE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%TITLE% — 예산 방향</title>
<style>
.viz-root{color-scheme:light;--surface-0:#f5f6f8;--surface-1:#ffffff;--text-primary:#191919;--text-secondary:#666666;--grid:#e6e6e6;--axis:#b3b3b3;
--ev:#00b894;--s-w2:#1757ac;--s-w1:#84b9f3;--s-mid:#a6a6a6;--s-s1:#f29595;--s-s2:#b8292c;--up:#b8292c;--down:#1757ac;--note:#fff8e6;--note-b:#f3d58a}
@media (prefers-color-scheme: dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-0:#111111;--surface-1:#191919;
--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#2e2e2e;--axis:#555555;--ev:#00a888;--s-w2:#84b9f3;--s-w1:#1b64be;--s-mid:#6e6e6e;
--s-s1:#a8302f;--s-s2:#f29595;--up:#f29595;--down:#84b9f3;--note:#2a2410;--note-b:#6b5a1e}}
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
.path-key{display:inline-block;width:22px;border-top:1.5px solid var(--text-primary);position:relative}
.path-key::after{content:"";position:absolute;left:7px;top:-5px;width:7px;height:7px;border-radius:50%;border:1.5px solid var(--text-primary);background:var(--surface-1)}
.ev-key{display:inline-block;width:22px;border-top:2px solid var(--ev)}
.caveat{color:var(--text-secondary);font-size:12px;margin:0 0 8px}
.chart-wrap{position:relative;max-width:960px}.chart-wrap canvas,.chart-wrap svg{position:absolute;inset:0;width:100%;height:100%}
.grid line{stroke:var(--grid)}.axis text,.axis-label{fill:var(--text-secondary);font-size:11px}
.ref{stroke:var(--axis);stroke-dasharray:4 4}.ref-label{fill:var(--text-secondary);font-size:11px}.zero-band{fill:var(--grid);opacity:.5}
.month-path line{stroke:var(--text-primary);stroke-width:1.5;opacity:.75}.month-path circle{stroke:var(--text-primary);stroke-width:1.5}
.month-path text,.events text{fill:var(--text-primary);font-size:10px;paint-order:stroke;stroke:var(--surface-1);stroke-width:3px}
#arrow path{fill:var(--text-primary)}#evArrow path{fill:var(--ev)}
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
const SEASONS = {deep_winter:["한겨울","--s-w2"],winter:["겨울","--s-w1"],transition:["환절기","--s-mid"],summer:["여름","--s-s1"],deep_summer:["한여름","--s-s2"]};
const ORDER = ["transition","winter","summer","deep_winter","deep_summer"];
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
  const costs = [...D.daily.map(p => p.cost), ...D.monthly.map(m => m.avg_daily_cost), ...D.events.flatMap(e => [e.b[0], e.a[0]])];
  const roas = [...D.daily, ...D.monthly].map(p => p.roas).concat(D.events.flatMap(e => [e.b[1], e.a[1]])).filter(v => v > 0);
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
  if (100 > yMin && 100 < yMax) {
    el("line", {class: "ref", x1: M.l, x2: W - M.r, y1: Y(100), y2: Y(100)}, axes);
    el("text", {class: "ref-label", x: W - M.r - 4, y: Y(100) - 6, "text-anchor": "end"}, axes, "ROAS 100% (광고비 = 매출)");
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
  const showMonth = $("tMonth").checked, showEvent = $("tEvent").checked;
  const r = D.daily.length > 1000 ? 3 : 4.5;
  ctx.globalAlpha = showMonth || showEvent ? 0.45 : 0.85;
  for (const s of ORDER) {
    ctx.fillStyle = colors[s];
    for (const p of D.daily) { if (p.season !== s) continue; const x = X(p.cost), y = Y(p.roas); ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); drawn.push([x, y, p, "d"]); }
  }
  const layer = $("pathLayer"); layer.innerHTML = "";
  const defs = el("defs", {}, layer);
  for (const [id, ref] of [["arrow", 10], ["evArrow", 10]]) { const mk = el("marker", {id, viewBox: "0 0 10 10", refX: ref, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse"}, defs); el("path", {d: "M0,1 L10,5 L0,9 z"}, mk); }
  if (showMonth && D.monthly.length) {
    const g = el("g", {class: "month-path"}, layer);
    const pos = D.monthly.map(m => [X(m.avg_daily_cost), Y(m.roas)]);
    for (let i = 1; i < pos.length; i++) arrowLine(g, pos[i - 1], pos[i], 7, {"marker-end": "url(#arrow)"});
    const placed = [];
    D.monthly.forEach((m, i) => { el("circle", {cx: pos[i][0], cy: pos[i][1], r: 6, fill: colors[m.season]}, g); drawn.push([pos[i][0], pos[i][1], m, "m"]); });
    for (const i of [0, pos.length - 1, ...pos.keys()].filter((v, k, a) => a.indexOf(v) === k)) {
      const lx = pos[i][0] + 8, ly = pos[i][1] - 8;
      if (placed.some(([px, py]) => Math.abs(px - lx) < 34 && Math.abs(py - ly) < 13)) continue;
      placed.push([lx, ly]); el("text", {x: lx, y: ly}, g, D.monthly[i].month.slice(2));
    }
  }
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
  const scale = `<span class=scale>${Object.entries(SEASONS).map(([k, [name]]) => `<span class=cell><span class=bar style="background:${colors[k]}"></span>${name}</span>`).join("")}</span>`;
  $("legend").innerHTML = scale + `<span class=key><span class=path-key></span>월별 중심점 · 화살표는 시간 순서</span>`
    + (D.events.length ? `<span class=key><span class=ev-key></span>예산 변경(앞 14일 → 뒤 14일 평균, 회색 점선은 판정에서 뺀 것)</span>` : "");
  $("overlay").innerHTML = ""; $("tip").style.display = "none";
}

function hover(e) {
  const wrap = $("wrap"), box = wrap.getBoundingClientRect(), sc = box.width / W, tip = $("tip"), overlay = $("overlay");
  const mx = (e.clientX - box.left) / sc, my = (e.clientY - box.top) / sc;
  const near = kind => { let best = null, bd = (10 / sc) ** 2; for (const h of drawn) { if (h[3] !== kind) continue; const d = (h[0] - mx) ** 2 + (h[1] - my) ** 2; if (d < bd) { bd = d; best = h; } } return best; };
  const best = near("e") ?? near("m") ?? near("d");
  overlay.innerHTML = "";
  if (!best) { tip.style.display = "none"; return; }
  const [x, y, p, kind] = best;
  el("circle", {class: "hover-ring", cx: x, cy: y, r: kind === "d" ? 6 : 9}, overlay);
  const roas = v => Math.round(v).toLocaleString() + "%";
  tip.innerHTML = kind === "m"
    ? `<b>${p.month}</b> · ${SEASONS[p.season][0]} · 광고비 쓴 날 ${p.spend_days}일<br>하루 평균 광고비 ${fmtWon(p.avg_daily_cost)}<br>월 광고비 ${fmtWon(p.cost)} · 월 매출 ${fmtWon(p.revenue)}<br><b>월 ROAS ${roas(p.roas)}</b>`
    : kind === "e"
    ? `<b>E${p.n}</b> · ${p.day}에 바뀜${p.used ? "" : " (판정에서 뺌)"}<br>하루 광고비 ${fmtWon(p.b[0])} → ${fmtWon(p.a[0])}<br>ROAS ${roas(p.b[1])} → ${roas(p.a[1])}` + (p.inc ? `<br><b>증분 ROAS ${roas(p.inc.value)}</b> (${roas(p.inc.low)} ~ ${roas(p.inc.high)})` : "")
    : `<b>${p.date}</b> · ${SEASONS[p.season][0]}<br>광고비 ${fmtWon(p.cost)} · 매출 ${fmtWon(p.revenue)}<br><b>ROAS ${roas(p.roas)}</b>`;
  tip.style.display = "block";
  let left = x * sc + 12; if (left + 330 > box.width) left = x * sc - 342;
  tip.style.left = left + "px"; tip.style.top = (y * sc - 10) + "px";
}

fit();
$("wrap").addEventListener("mousemove", hover);
$("wrap").addEventListener("mouseleave", () => { $("overlay").innerHTML = ""; $("tip").style.display = "none"; });
$("tMonth").onchange = draw; $("tEvent").onchange = draw;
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
    f = facts(d)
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
    sr.emit(run(ap.parse_args(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
