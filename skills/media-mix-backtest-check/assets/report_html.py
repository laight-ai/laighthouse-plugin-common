"""백테스트 판정 결과(backtest.judge_month) → HTML 보고서. build_report.py가 쓴다."""
import html

from backtest import CRIT, MIN_HISTORY, fmt_eff, fmt_pct, fmt_pp, fmt_share, fmt_won, label, ratio_text, tally, won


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
