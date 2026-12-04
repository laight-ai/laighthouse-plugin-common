"""백테스트 판정 결과(backtest.judge_month) → HTML 보고서."""
import html

from backtest import CRIT, MIN_HISTORY, fmt_eff, fmt_pct, fmt_pp, fmt_share, fmt_won, label, won


CSS = """body{margin:0;background:#f5f6f8;color:#262c34;font:14px/1.55 'Pretendard Variable',Pretendard,-apple-system,'Apple SD Gothic Neo','Malgun Gothic',sans-serif}
.page{max-width:1400px;margin:0 auto;padding:24px 24px 64px}h1{margin:0 0 6px;font-size:24px}h2{margin:0;font-size:16px}
.sub{color:#6b7683;font-size:12px}.note{background:#fff8e6;border:1px solid #f3d58a;border-radius:10px;padding:12px 16px;margin:16px 0}
.note li,.card li{margin:2px 0}
.card{background:#fff;border:1px solid #e6e8ec;border-radius:12px}.up{color:#d92d20}.down{color:#1f6feb}
.crit{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}.crit>div{background:#fafbfc;border:1px solid #eef0f3;border-radius:10px;padding:12px 14px}
h3{margin:0 0 4px;font-size:14px}.crit .desc{margin:0 0 6px;font-weight:600;color:#3a4450}.crit ul{margin:0;padding-left:18px;color:#4f5a66;font-size:13px}
.analysis{background:#f3f7ff;border:1px solid #d6e3fb;border-radius:10px;padding:12px 16px;margin:4px 0 10px}.analysis p{margin:4px 0}.analysis ul{margin:4px 0;padding-left:18px}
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


def signed(text):
    """증감 수치: +는 빨간 ▲, −는 파란 ▼로 부호를 바꿔 보인다."""
    if text.startswith("+"):
        return f"<span class='up'>▲{text[1:]}</span>"
    if text.startswith("-"):
        return f"<span class='down'>▼{text[1:]}</span>"
    return text


def period(months):
    first, last = label(months[0]["target_month"]), label(months[-1]["target_month"])
    return first if first == last else f"{first} ~ {last}"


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


def analysis_html(text):
    """Claude가 쓴 분석 글. 빈 줄로 문단을 나누고 '- '로 시작하는 줄은 목록으로 보인다."""
    out = []
    for block in text.strip().split("\n\n"):
        lines = [x.strip() for x in block.strip().splitlines() if x.strip()]
        if lines and all(x.startswith("- ") for x in lines):
            out.append("<ul>" + "".join(f"<li>{html.escape(x[2:])}</li>" for x in lines) + "</ul>")
        elif lines:
            out.append(f"<p>{html.escape(' '.join(lines))}</p>")
    return "<div class='analysis'><h3>분석</h3>" + "".join(out) + "</div>"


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


def criteria(cost_metric, outcome_metric):
    e = html.escape
    eff = f"효율({e(outcome_metric)} ÷ {e(cost_metric)})"
    box = [("기준 1 — 성과 추세와 예산 방향",
            "최근 3개월 효율이 좋아지는 매체를 줄이거나, 나빠지는 매체를 늘리지 않았는지 봅니다.",
            [f"M-1 {eff}이 직전 2개월 평균보다 10% 이상 높고 M-3보다 높으면 개선, 10% 이상 낮고 M-3보다 낮으면 악화, 그 밖은 보합입니다.",
             "개선인데 상대 −5%p보다 더 줄이거나 악화인데 +5%p보다 더 늘리면 위험, 방향은 반대지만 ±5%p 이내면 주의입니다.",
             "보합은 기준 2 · 3으로만 봅니다. M-1 비중 3% 미만 매체는 참고로만 표시합니다."]),
           ("기준 2 — 과거 변동폭",
            "그 매체가 과거에 실제로 움직이던 폭보다 크게 늘리거나 줄이지 않았는지 봅니다.",
            ["M-1 이전 12개월의 월간 상대 변화 절댓값(최대 11개, 3개 미만이면 비교 불가)으로 중앙값 · P90 · 최댓값을 구합니다.",
             "과거 중앙값 이하이거나 ±15%p 이내면 정상, P90과 30%p 중 큰 값을 넘거나 과거 최댓값을 넘으면 위험, 그 사이는 주의입니다.",
             "M-1에 쓴 매체를 0원으로 만들거나 새로 켜면 위험입니다. M-1 비중 3% 미만 매체는 비중 변화가 ±1%p 이내면 주의까지만 둡니다."]),
           ("기준 3 — 작년 같은 시기 흐름",
            "작년 같은 시기(전월 → 당월)의 집행 · 효율 흐름과 크게 어긋나지 않는지 봅니다.",
            ["작년 효율이 15% 이상 떨어졌는데 상대 +10%p를 넘게 늘리거나, 15% 이상 올랐는데 −10%p를 넘게 줄이면 위험입니다.",
             "작년 집행 흐름(상대)과 방향이 반대이고 차이가 20%p를 넘으면 주의입니다.",
             "작년에 없었거나 비중 3% 미만이던 매체는 비교 불가입니다."]),
           ("공통",
            "세 기준 모두 상대 변화로 판정하고, 위험마다 이유를 적습니다.",
            ["상대 변화 = 매체 증감률 − 총예산 증감률(%p). 비교 기준은 M-1(대상 달의 전월) 실집행입니다.",
             "참작하는 이유는 포화(예산안 일평균 비용이 효율 곡선의 평균 효율 정점을 넘음)와 프로모션(M-1의 일회성 개선, 작년과 다른 프로모션 시기)뿐이고, 그 밖에는 설명 불가입니다.",
             "재배분 비율(매체별 비중 변화 절댓값 합 ÷ 2)이 과거 12개월 최댓값을 넘으면 위험, 모델 기대 총합 효율이 M-1보다 오르는데 작년 같은 시기 효율이 15% 이상 떨어졌으면 주의입니다.",
             "정액제 매체(브랜드검색 등)는 판정에서 빼고 증감만 보입니다. 이 보고서는 브랜드 하나만 봅니다."])]
    return ("<section class='card'><div class='card-head'><h2>판정 기준(업무 지침)</h2></div><div class='card-body'><div class='crit'>"
            + "".join(f"<div><h3>{t}</h3><p class='desc'>{d}</p><ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul></div>"
                      for t, d, items in box)
            + "</div></div></section>")


def render(brand, cost_metric, outcome_metric, months, failed, analysis=None):
    e = html.escape
    title = f"{e(brand)} 예산안 백테스트 타당성 점검({period(months)})"
    parts = [f"<!doctype html><html lang='ko'><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width, initial-scale=1'>"
             f"<title>{title}</title>"
             "<link rel='stylesheet' href='https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css'>"
             f"<style>{CSS}</style></head><body><div class='page'>",
             f"<h1>{title}</h1>",
             f"<div class='sub'>지표 {e(cost_metric)} · {e(outcome_metric)} · 대상 달 {e(', '.join(label(m['target_month']) for m in months))}</div>",
             criteria(cost_metric, outcome_metric)]
    if failed:
        parts.append("<div class='note'><b>계산하지 못한 달</b><ul>" + "".join(
            f"<li>{e(label(m))}: {e(err or '사유 없음')}</li>" for m, err in failed) + "</ul></div>")
    for m in months:
        parts.append(f"<section class='card'><div class='card-head'><h2>{label(m['target_month'])} 예산안</h2>"
                     f"<div class='sub'>기준월 {label(m['base_month'])} 실집행 {fmt_won(m['base_total'])} → 총예산 {fmt_won(m['budget'])}"
                     f"(총예산 증감 {fmt_pct(m['total_change'])})</div></div><div class='card-body'>"
                     f"{analysis_html(analysis[m['target_month']]) if (analysis or {}).get(m['target_month']) else ''}{month_notes(m)}</div>"
                     "<div class='wrap'><table><thead><tr>"
                     f"<th>매체</th><th class='num'>M-1 실집행</th><th class='num'>예산안 제안</th><th class='num'>증감률</th><th class='num'>상대 변화</th>"
                     "<th class='num'>비중 변화</th><th>기준 1 효율 추세(M-3 → M-1)</th><th>기준 2 과거 변동폭(상대)</th>"
                     "<th>기준 3 작년 흐름</th><th>비고</th></tr></thead><tbody>")
        for i in sorted(m["media"], key=lambda i: i["fixed"]):   # 정액제 매체는 맨 아래
            name = e(i["media"]) + ("<span class='top'>상위 2</span>" if i["top2"] else "")
            nums = (f"<td class='num'>{fmt_won(i['base_cost'])}</td><td class='num'>{fmt_won(i['proposed_cost'])}</td>"
                    f"<td class='num'>{signed(fmt_pct(i['change']))}</td><td class='num'>{signed(fmt_pp(i['relative']))}</td>"
                    f"<td class='num'>{fmt_share(i['share_base'])} → {fmt_share(i['share_proposed'])}"
                    f"<div>{signed(fmt_pp(i['share_proposed'] - i['share_base']))}</div></td>")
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
    parts.append("</div></body></html>")
    return "".join(parts)
