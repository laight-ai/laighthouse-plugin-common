"""백테스트 판정 결과(backtest.judge_month) → HTML 보고서."""
import html

from backtest import CRIT, LIMIT, MIN_HISTORY, NORMAL, fmt_eff, fmt_pct, fmt_pp, fmt_share, fmt_won, label, shift, won


CSS = """body{margin:0;background:#f5f6f8;color:#262c34;font:14px/1.55 'Pretendard Variable',Pretendard,-apple-system,'Apple SD Gothic Neo','Malgun Gothic',sans-serif}
.page{max-width:1400px;margin:0 auto;padding:24px 24px 64px}h1{margin:0 0 6px;font-size:24px}h2{margin:0;font-size:16px}
.sub{color:#6b7683;font-size:12px}.note{background:#fff8e6;border:1px solid #f3d58a;border-radius:10px;padding:12px 16px;margin:16px 0}
.note li,.card li{margin:2px 0}
.card{background:#fff;border:1px solid #e6e8ec;border-radius:12px}.up{color:#d92d20}.down{color:#1f6feb}
.crit{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:12px}.crit>div{background:#fafbfc;border:1px solid #eef0f3;border-radius:10px;padding:12px 14px}
h3{margin:0 0 4px;font-size:14px}.crit .desc{margin:0 0 6px;font-weight:600;color:#3a4450}.crit ul{margin:0;padding-left:18px;color:#4f5a66;font-size:13px}
.analysis{background:#f3f7ff;border:1px solid #d6e3fb;border-radius:10px;padding:12px 16px;margin:4px 0 10px}.analysis p{margin:4px 0}.analysis ul{margin:4px 0;padding-left:18px}
.card{margin-top:20px}.card-head{padding:14px 20px;border-bottom:1px solid #e6e8ec}.card-body{padding:10px 20px}.wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse}th{font-size:12px;color:#4f5a66;background:#fafbfc;border-bottom:1px solid #dcdfe4;padding:8px 10px;text-align:left;white-space:nowrap}
td{border-bottom:1px solid #eef0f3;padding:7px 10px;vertical-align:top}.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.tag{display:inline-block;padding:0 6px;border-radius:4px;font-size:12px;font-weight:600;white-space:nowrap}
.ok{background:#eef9f4;color:#245c4a}.warn{background:#fff4e0;color:#8a5a00}.flag{background:#fdecec;color:#a12f2f}.na{background:#f1f2f4;color:#5b6570}
.top{display:inline-block;margin-left:4px;padding:0 4px;border:1px solid #c9ced6;border-radius:4px;font-size:11px;color:#4f5a66}
.medium{border-top:1px solid #e6e8ec;padding:16px 20px}.medium.fixed{background:#fafbfc}
.m-head{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin-bottom:8px}.m-head h3{margin:0;font-size:15px}.m-head .v{font-size:12px;color:#4f5a66}
.nums{width:auto;margin-bottom:10px}.nums td,.nums th{padding:4px 24px 4px 0;border:0;background:none;text-align:left}
.judge{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:12px}.judge>div{background:#fafbfc;border:1px solid #eef0f3;border-radius:10px;padding:10px 14px}
.judge h4{margin:0 0 6px;font-size:13px;display:flex;gap:6px;align-items:center}.judge ul{margin:0;padding-left:18px;font-size:13px;color:#3a4450}
.chart{display:block;width:100%;max-width:420px;height:auto;margin:4px 0 2px}.legend{font-size:11px;color:#5b6570;display:flex;flex-wrap:wrap;gap:4px 12px;margin-bottom:6px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
.reasons{margin-top:10px;border-radius:10px;padding:8px 14px;font-size:13px;background:#fdecec;border:1px solid #f6c9c9}.reasons.explained{background:#eef9f4;border-color:#c7e8d9}
.reasons div{margin:2px 0}tr.total td{font-weight:700;background:#fafbfc}details{padding:0 20px 14px}summary{cursor:pointer;padding:10px 0;font-weight:600}"""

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


def pp(v):
    """상대 변화 절댓값 같은 %p 값(부호 없음)."""
    return fmt_share(v) + "p"


TREND_NOTE = {"위험": {"개선": "개선 중인데 상대 −5%p보다 더 줄였습니다.", "악화": "악화 중인데 상대 +5%p보다 더 늘렸습니다."},
              "주의": {"개선": "개선 중인데 상대 변화가 ±5%p 이내입니다.", "악화": "악화 중인데 상대 변화가 ±5%p 이내입니다."},
              "정상": {"개선": "개선 중인 매체를 상대 +5%p보다 더 늘렸습니다.", "악화": "악화 중인 매체를 상대 −5%p보다 더 줄였습니다."}}


def judge_c1(c, base, r):
    effs = " → ".join(f"{label(shift(base, -k))} {fmt_eff(e)}" for k, e in zip((2, 1, 0), c["effs"]))
    lines = [f"효율: {effs}", f"추세: {c['trend'] or '구할 수 없음'}"]
    if r is not None and c["trend"] in ("개선", "악화"):
        lines.append(f"이번 제안: 상대 변화 {fmt_pp(r)}")
    verdict = c.get("raw", c["verdict"])
    if c["trend"] in ("개선", "악화") and verdict in TREND_NOTE:
        lines.append(TREND_NOTE[verdict][c["trend"]])
    if c["verdict"] == "참고":
        lines.append(f"기준월 비중이 3% 미만이라 참고로만 봅니다(원래 판정 {c['raw']}).")
    elif c["verdict"] == "해당 없음":
        lines.append("보합이라 기준 1로는 판정하지 않고 기준 2 · 3으로 봅니다.")
    elif c["verdict"] == "비교 불가":
        lines.append("효율을 구할 수 없는 달이 있어 판정하지 않았습니다.")
    return c["verdict"], lines, ""


def judge_c2(c, r):
    if c.get("kind") == "new":
        return "위험", ["기준월에 쓰지 않은 매체를 새로 켰습니다."], ""
    if c.get("kind") == "off":
        return "위험", ["기준월에 쓴 매체를 0원으로 껐습니다."], ""
    if c["verdict"] == "비교 불가":
        why = f"과거 비교 달이 {c['months']}개뿐이라" if c["months"] < MIN_HISTORY else "상대 변화를 구할 수 없어"
        return "비교 불가", [f"{why} 판정하지 않았습니다."], ""
    lines = [f"이번 제안: 상대 변화 {fmt_pp(r)}(크기 {pp(abs(r))})",
             f"과거 {len(c['history'])}개월: 중앙값 {pp(c['median'])} · P90 {pp(c['p90'])} · 최댓값 {pp(c['max'])}"]
    if c.get("kind") == "small":
        lines.append("기준월 비중 3% 미만이고 비중 변화가 ±1%p 이내라 위험 대신 주의로 둡니다.")
    return c["verdict"], lines, swing_chart(c, abs(r))


def judge_c3(c, target, r):
    if c["verdict"] == "비교 불가":
        return "비교 불가", ["작년 같은 시기에 집행이 없거나 비중이 3% 미만이라 판정하지 않았습니다."], ""
    ly = f"{label(shift(target, -13))} → {label(shift(target, -12))}"
    return c["verdict"], [f"작년 {ly}: 집행 {fmt_pct(c['spend'])}(상대 {fmt_pp(c['relative'])}) · 효율 {fmt_pct(c['eff'])}",
                          f"이번 제안: 상대 변화 {fmt_pp(r)}"], ""


ZONE = {"정상": "#e3f4ec", "주의": "#fdeccc", "위험": "#f9dada"}


def swing_chart(c, a):
    """기준 2 띠 그림: 정상 · 주의 · 위험 구간 위에 과거 월간 상대 변화(회색 점)와 이번 제안(검은 삼각형)을 찍고,
    중앙값 · P90 · 최댓값은 눈금이 겹쳐도 읽히도록 이름표를 세 줄에 나눠 단다."""
    med, hi, top = c["median"], c["p90"], c["max"]
    normal = max(med, NORMAL)
    risk = max(normal, min(max(hi, LIMIT), top))   # 판정식과 같다: 정상이 아니고 이 값을 넘으면 위험
    span = max(a, hi, LIMIT)
    if top <= 2 * span:   # 최댓값이 동떨어지게 크면 축에 넣지 않고 오른쪽 끝에 「범위 밖」으로 둔다
        span = top if top > span else span
    xmax = -(-span * 1.15 * 10 // 1) / 10   # 10%p 단위로 올림
    w, x0, x1 = 420, 10, 410

    def x(v):
        return x0 + (x1 - x0) * min(v, xmax) / xmax

    out = [f"<svg class='chart' viewBox='0 0 {w} 118' role='img' aria-label='과거 변동폭과 이번 제안'>"]
    for lo, hi_, word in ((0, normal, "정상"), (normal, risk, "주의"), (risk, xmax, "위험")):
        if hi_ > lo:
            out.append(f"<rect x='{x(lo):.1f}' y='46' width='{x(hi_) - x(lo):.1f}' height='26' fill='{ZONE[word]}'>"
                       f"<title>{word}: {pp(lo) + ' 초과' if word == '위험' else f'{pp(lo)} ~ {pp(hi_)}'}</title></rect>")
    for v in (NORMAL, LIMIT):
        out.append(f"<line x1='{x(v):.1f}' x2='{x(v):.1f}' y1='46' y2='72' stroke='#9aa3ad' stroke-dasharray='3 3'/>")
    for row, (v, name) in enumerate(((med, "중앙값"), (hi, "P90"), (top, "최댓값"))):
        ty = 12 + row * 12
        anchor = "start" if x(v) < 40 else "end" if x(v) > w - 40 else "middle"
        out.append(f"<line x1='{x(v):.1f}' x2='{x(v):.1f}' y1='{ty + 2}' y2='72' stroke='#4f5a66' stroke-width='1'/>"
                   f"<text x='{x(v):.1f}' y='{ty}' font-size='10' fill='#3a4450' text-anchor='{anchor}'>{name} {pp(v)}"
                   f"{'(범위 밖 →)' if v > xmax else ''}</text>")
    lanes, last = (59, 52, 66), {}
    for month, v in sorted(c["history"], key=lambda t: t[1]):
        cx = x(v)
        y = next((ly for ly in lanes if cx - last.get(ly, -99) >= 7), lanes[0])
        last[y] = cx
        out.append(f"<circle cx='{cx:.1f}' cy='{y}' r='4' fill='#6b7683' stroke='#fff' stroke-width='1.5'>"
                   f"<title>{label(shift(month, -1))} → {label(month)}: {pp(v)}</title></circle>")
    px = x(a)
    anchor = "start" if px < 60 else "end" if px > w - 60 else "middle"
    out.append(f"<line x1='{px:.1f}' x2='{px:.1f}' y1='44' y2='74' stroke='#262c34' stroke-width='2'/>"
               f"<path d='M{px:.1f} 75 l-6 9 h12 z' fill='#262c34'><title>이번 제안: {pp(a)}</title></path>"
               f"<text x='{px:.1f}' y='96' font-size='11' font-weight='700' fill='#262c34' text-anchor='{anchor}'>이번 제안 {pp(a)}</text>")
    shown = []
    for v in (0, NORMAL, LIMIT, xmax):
        if all(abs(x(v) - s_) >= 40 for s_ in shown):
            shown.append(x(v))
            anchor = "start" if v == 0 else "end" if v == xmax else "middle"
            out.append(f"<text x='{x(v):.1f}' y='112' font-size='10' fill='#6b7683' text-anchor='{anchor}'>{round(v * 100)}%p</text>")
    out.append("</svg><div class='legend'>"
               + "".join(f"<span><i style='background:{ZONE[k]}'></i>{k}</span>" for k in ZONE)
               + "<span>● 과거 월간 상대 변화(크기)</span><span>▲ 이번 제안</span><span>점선 15%p · 30%p 고정 기준</span></div>")
    return "".join(out)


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


def medium_html(i, m):
    """매체 하나의 섹션: 증감 숫자 한 줄, 기준 1 · 2 · 3 판정과 근거(기준 2는 그림), 위험 이유."""
    e = html.escape
    fixed = i["fixed"]
    name = f"<h3>{e(i['media'])}</h3>" + ("<span class='top'>상위 2</span>" if i["top2"] else "")
    if fixed:
        badges = tag("판정 제외")
    else:
        badges = "".join(f"<span class='v'>{CRIT[k]} {tag(i[k]['verdict'])}</span>" for k in ("c1", "c2", "c3"))
    nums = ("<div class='wrap'><table class='nums'><thead><tr><th class='num'>M-1 실집행</th><th class='num'>예산안 제안</th><th class='num'>증감률</th>"
            "<th class='num'>상대 변화</th><th class='num'>비중 변화</th></tr></thead><tbody><tr>"
            f"<td class='num'>{fmt_won(i['base_cost'])}</td><td class='num'>{fmt_won(i['proposed_cost'])}</td>"
            f"<td class='num'>{signed(fmt_pct(i['change']))}</td><td class='num'>{signed(fmt_pp(i['relative']))}</td>"
            f"<td class='num'>{fmt_share(i['share_base'])} → {fmt_share(i['share_proposed'])} "
            f"({signed(fmt_pp(i['share_proposed'] - i['share_base']))})</td></tr></tbody></table></div>")
    head = f"<div class='m-head'>{name}{badges}</div>"
    if fixed:
        return (f"<div class='medium fixed'>{head}{nums}"
                "<div class='sub'>정액제 매체라 판정에서 빼고 증감만 보입니다.</div></div>")
    blocks = (("c1", "기준 1 · 효율 추세와 예산 방향", judge_c1(i["c1"], m["base_month"], i["relative"])),
              ("c2", "기준 2 · 과거 변동폭", judge_c2(i["c2"], i["relative"])),
              ("c3", "기준 3 · 작년 같은 시기 흐름", judge_c3(i["c3"], m["target_month"], i["relative"])))
    judge = "".join(f"<div><h4>{title} {tag(word)}</h4>{chart}<ul>" + "".join(f"<li>{e(x)}</li>" for x in lines) + "</ul></div>"
                    for _, title, (word, lines, chart) in blocks)
    reasons = ""
    if i["reasons"]:
        cls = "reasons explained" if i["explained"] else "reasons"
        reasons = (f"<div class='{cls}'><b>위험 이유</b>"
                   + "".join(f"<div>{CRIT[k]}: {e(text)}</div>" for k, _, text in i["reasons"]) + "</div>")
    return f"<div class='medium'>{head}{nums}<div class='judge'>{judge}</div>{reasons}</div>"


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
                     )
        for i in sorted(m["media"], key=lambda i: i["fixed"]):   # 정액제 매체는 맨 아래
            parts.append(medium_html(i, m))
        parts.append("<details><summary>참고: 예측 vs 실제</summary>"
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
