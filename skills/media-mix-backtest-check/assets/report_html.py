"""백테스트 판정 결과(backtest.judge_month) → HTML 보고서."""
import html

from backtest import LIMIT, MIN_HISTORY, NORMAL, TREND, fmt_eff, fmt_pct, fmt_pp, fmt_share, fmt_won, label, shift, won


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
.m-head{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin-bottom:8px}.m-head h3{margin:0;font-size:15px}
.nums{width:auto;margin-bottom:10px}.nums td,.nums th{padding:4px 24px 4px 0;border:0;background:none;text-align:left}
.judge{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:12px}.judge>div{background:#fafbfc;border:1px solid #eef0f3;border-radius:10px;padding:10px 14px}
.judge h4{margin:0 0 6px;font-size:13px;display:flex;gap:6px;align-items:center}.judge ul{margin:0;padding-left:18px;font-size:13px;color:#3a4450}
.chart{display:block;width:100%;max-width:420px;height:auto;margin:4px 0 2px}.legend{font-size:11px;color:#5b6570;display:flex;flex-wrap:wrap;gap:4px 12px;margin-bottom:6px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
.reasons{margin-top:8px;border-radius:8px;padding:8px 12px;font-size:13px;background:#fdecec;border:1px solid #f6c9c9}.reasons.explained{background:#eef9f4;border-color:#c7e8d9}
.reasons div{margin:2px 0}.plan-why{margin-top:12px;background:#f3f7ff;border:1px solid #d6e3fb;border-radius:10px;padding:10px 14px;font-size:13px}.plan-why h4{margin:0 0 4px;font-size:13px}.plan-why p{margin:0 0 4px}tr.total td{font-weight:700;background:#fafbfc}details.ref{padding:0 20px 14px}details.ref>summary{cursor:pointer;padding:10px 0;font-weight:600}
.month>summary{display:block;cursor:pointer;list-style:none}.month>summary::-webkit-details-marker{display:none}.month>summary h2::before{content:'▸';display:inline-block;width:1.1em;color:#6b7683}.month[open]>summary h2::before{content:'▾'}.month:not([open])>summary{border-bottom:0}
.totals{display:flex;flex-wrap:wrap;gap:8px 40px;margin-top:10px}.totals>div>span{display:block;font-size:12px;color:#4f5a66}.totals b{font-size:18px;font-weight:600;font-variant-numeric:tabular-nums}"""

TAG = {"정상": "ok", "주의": "warn", "기준 벗어남": "flag"}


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


TREND_NOTE = {"기준 벗어남": {"개선": "개선 중인데 총예산 증감률보다 5%p 넘게 낮게 잡았습니다.",
                       "악화": "악화 중인데 총예산 증감률보다 5%p 넘게 높게 잡았습니다."},
              "주의": {"개선": "개선 중인데 총예산 증감률보다 조금(5%p 이내) 낮게 잡았습니다.",
                     "악화": "악화 중인데 총예산 증감률보다 조금(5%p 이내) 높게 잡았습니다."},
              "정상": {"개선": "개선 중인 매체를 총예산 증감률만큼 또는 그보다 높게 잡았습니다.",
                     "악화": "악화 중인 매체를 총예산 증감률만큼 또는 그보다 낮게 잡았습니다."}}


def judge_c1(c, base):
    chart = trend_chart(c, base)
    effs = " → ".join(f"{label(shift(base, -k))} {fmt_eff(e)}" for k, e in zip((2, 1, 0), c["effs"]))
    lines = ([] if chart else [f"효율: {effs}"]) + [f"추세: {c['trend'] or '구할 수 없음'}"]   # 그림이 있으면 효율 값은 그림에 적힌다
    verdict = c.get("raw", c["verdict"])
    if c["trend"] in ("개선", "악화") and verdict in TREND_NOTE:
        lines.append(TREND_NOTE[verdict][c["trend"]])
    if c["verdict"] == "참고":
        lines.append(f"M-1 비중이 3% 미만이라 참고로만 봅니다(원래 판정 {c['raw']}).")
    elif c["trend"] == "보합" and c["verdict"] == "정상":
        lines.append("보합이라 추세와 어긋날 방향이 없습니다. 예산 폭은 기준 2 · 3으로 봅니다.")
    elif c["verdict"] == "판정 불가":
        lines.append("효율을 구할 수 없는 달이 있어 판정하지 않았습니다.")
    return c["verdict"], lines, chart


def trend_chart(c, base):
    """기준 1 선 그림: M-3 · M-2 · M-1 효율과, 보합으로 보는 범위(M-3 · M-2 평균 ±10%)."""
    pts = [(shift(base, -k), e) for k, e in zip((2, 1, 0), c["effs"])]
    vals = [e for _, e in pts if e is not None]
    if len(vals) < 2:
        return ""
    e0, e1 = c["effs"][0], c["effs"][1]
    band = None if e0 is None or e1 is None else ((e0 + e1) / 2 * (1 - TREND), (e0 + e1) / 2 * (1 + TREND))
    ymax = max(vals + ([band[1]] if band else [])) * 1.2 or 1
    xs, top, base_y = (70, 210, 350), 20, 100

    def y(v):
        return base_y - (base_y - top) * v / ymax

    out = [f"<svg class='chart' viewBox='0 0 420 128' role='img' aria-label='최근 3개월 효율'>"]
    if band:
        out.append(f"<rect x='20' y='{y(band[1]):.1f}' width='380' height='{y(band[0]) - y(band[1]):.1f}' fill='#eceff3'>"
                   f"<title>보합 범위: {fmt_eff(band[0])} ~ {fmt_eff(band[1])}</title></rect>")
    out.append(f"<line x1='20' x2='400' y1='{base_y}' y2='{base_y}' stroke='#c9ced6'/>")
    line = [(x, y(e)) for x, (_, e) in zip(xs, pts) if e is not None]
    out.append("<polyline fill='none' stroke='#2f6fde' stroke-width='2' points='"
               + " ".join(f"{px},{py:.1f}" for px, py in line) + "'/>")
    for x, (month, e) in zip(xs, pts):
        out.append(f"<text x='{x}' y='120' font-size='11' fill='#6b7683' text-anchor='middle'>{label(month)}</text>")
        if e is None:
            out.append(f"<text x='{x}' y='{base_y - 6}' font-size='11' fill='#6b7683' text-anchor='middle'>없음</text>")
            continue
        out.append(f"<circle cx='{x}' cy='{y(e):.1f}' r='4.5' fill='#2f6fde' stroke='#fff' stroke-width='2'>"
                   f"<title>{label(month)} 효율 {fmt_eff(e)}</title></circle>"
                   f"<text x='{x}' y='{y(e) - 9:.1f}' font-size='11' font-weight='700' fill='#262c34' text-anchor='middle'>{fmt_eff(e)}</text>")
    out.append("</svg><div class='legend'><span>● 월 효율</span>"
               + ("<span><i style='background:#eceff3'></i>보합 범위(M-3 · M-2 평균 ±10%)</span>" if band else "") + "</div>")
    return "".join(out)


def judge_c2(c, i):
    r = i["relative"]
    if c.get("kind") == "new":
        return "기준 벗어남", ["M-1에 쓰지 않은 매체를 새로 켰습니다."], ""
    if c.get("kind") == "off":
        return "기준 벗어남", ["M-1에 쓴 매체를 0원으로 껐습니다."], ""
    if c["verdict"] == "판정 불가":
        why = f"과거 비교 달이 {c['months']}개뿐이라" if c["months"] < MIN_HISTORY else "상대 변화를 구할 수 없어"
        return "판정 불가", [f"{why} 판정하지 않았습니다."], ""
    a, line = abs(r), max(c["p90"], LIMIT)
    lines = [f"과거 {len(c['history'])}개월: 중앙값 {pp(c['median'])} · P90 {pp(c['p90'])} · 최댓값 {pp(c['max'])}"]
    if c["verdict"] == "정상":
        lines.append("총예산 증감률과의 차이가 과거 중앙값 이하이거나 15%p 이내입니다.")
    elif c["verdict"] == "주의" and c.get("kind") != "small":
        lines.append(f"총예산 증감률과의 차이 {pp(a)}가 정상 범위보다 크지만, 기준선(P90과 30%p 중 큰 값)과 과거 최댓값을 넘지 않았습니다.")
    elif a > c["max"] and a <= line:
        lines.append(f"총예산 증감률과의 차이 {pp(a)}가 과거 최댓값 {pp(c['max'])}를 넘었습니다.")
    else:
        lines.append(f"총예산 증감률과의 차이 {pp(a)}가 과거 상위 10%(P90 {pp(c['p90'])})와 고정 기준 30%p 중 큰 값인 {pp(line)}를 넘었습니다.")
    if c.get("kind") == "small":
        lines.append("M-1 비중 3% 미만이고 비중 변화가 ±1%p 이내라 기준 벗어남 대신 주의로 둡니다.")
    return c["verdict"], lines, swing_chart(c, abs(r))


def judge_c3(c, target, i):
    if c["verdict"] == "판정 불가":
        return "판정 불가", ["전년 동월(M-13 → M-12)에 집행이 없거나 비중이 3% 미만이라 판정하지 않았습니다."], ""
    groups = [(f"전년 동월: {label(shift(target, -13))} 실집행 → {label(shift(target, -12))} 실집행",
               [("이 매체 집행", c["spend"], "#2f6fde"), ("총예산", c["spend"] - c["relative"], "#9aa3ad"),
                ("이 매체 효율", c["eff"], "#2f6fde")]),
              (f"올해: {label(shift(target, -1))} 실집행 → {label(target)} 예산안",
               [("이 매체 예산", i["change"], "#2f6fde"), ("총예산", i["change"] - i["relative"], "#9aa3ad")])]
    return c["verdict"], [C3_NOTE[c["verdict"]](c)], change_bars(groups)

C3_NOTE = {"기준 벗어남": lambda c: ("전년 동월 효율이 15% 이상 떨어졌는데 총예산 증감률보다 10%p 넘게 높게 잡았습니다." if c["eff"] < 0
                                 else "전년 동월 효율이 15% 이상 올랐는데 총예산 증감률보다 10%p 넘게 낮게 잡았습니다."),
           "주의": lambda c: "전년 동월 집행 흐름과 방향이 반대이고, 둘의 차이가 20%p를 넘습니다.",
           "정상": lambda c: "전년 동월 흐름과 크게 어긋나지 않습니다."}


def change_bars(groups, fmt=fmt_pct, label="증감률 비교", zero_left=False):
    """막대(0을 가운데 두고 +는 오른쪽 · −는 왼쪽). groups: [(무엇과 무엇을 견준 값인지, [(이름, 값, 색)])]. fmt: 값 서식.
    zero_left: 음수가 없을 때 0을 왼쪽에 두고 막대를 넓게 쓴다."""
    lim = max([abs(v) for _, g in groups for _, v, _ in g if v is not None] + [0.1]) * 1.15
    lx, mid, half, h = (150, 156, 214, 22) if zero_left else (150, 290, 80, 22)

    def w(v):
        return half * min(abs(v), lim) / lim

    out, yy = [], 0
    for title, g in groups:
        out.append(f"<text x='0' y='{yy + 14}' font-size='11' font-weight='700' fill='#3a4450'>{html.escape(title)}</text>")
        yy += 20
        for name, v, color in g:
            if v is None:
                continue
            x = mid if v >= 0 else mid - w(v)
            out.append(f"<line x1='{mid}' x2='{mid}' y1='{yy}' y2='{yy + h}' stroke='#c9ced6'/>"
                       f"<text x='{lx - 6}' y='{yy + 12}' font-size='11' fill='#3a4450' text-anchor='end'>{html.escape(name)}</text>"
                       f"<rect x='{x:.1f}' y='{yy + 2}' width='{max(w(v), 1):.1f}' height='13' rx='2' fill='{color}'>"
                       f"<title>{html.escape(title)} · {html.escape(name)} {fmt(v)}</title></rect>"
                       f"<text x='{(mid + w(v) + 4) if v >= 0 else (mid - w(v) - 4):.1f}' y='{yy + 12}' font-size='11' fill='#262c34'"
                       f" text-anchor='{'start' if v >= 0 else 'end'}'>{fmt(v)}</text>")
            yy += h
        yy += 8
    return f"<svg class='chart' viewBox='0 0 420 {yy}' role='img' aria-label='{label}'>" + "".join(out) + "</svg>"


ZONE = {"정상": "#e3f4ec", "주의": "#fdeccc", "기준 벗어남": "#f9dada"}


def swing_chart(c, a):
    """기준 2 띠 그림: 정상 · 주의 · 기준 벗어남 구간 위에 과거 월간 상대 변화(회색 점)와 이번 제안(검은 삼각형)을 찍고,
    중앙값 · P90 · 최댓값은 눈금이 겹쳐도 읽히도록 이름표를 세 줄에 나눠 단다."""
    med, hi, top = c["median"], c["p90"], c["max"]
    normal = max(med, NORMAL)
    risk = max(normal, min(max(hi, LIMIT), top))   # 판정식과 같다: 정상이 아니고 이 값을 넘으면 기준 벗어남
    span = max(a, hi, LIMIT)
    if top <= 2 * span:   # 최댓값이 동떨어지게 크면 축에 넣지 않고 오른쪽 끝에 「범위 밖」으로 둔다
        span = top if top > span else span
    xmax = -(-span * 1.15 * 10 // 1) / 10   # 10%p 단위로 올림
    w, x0, x1 = 420, 10, 410

    def x(v):
        return x0 + (x1 - x0) * min(v, xmax) / xmax

    out = [f"<svg class='chart' viewBox='0 0 {w} 118' role='img' aria-label='과거 변동폭과 이번 제안'>"]
    for lo, hi_, word in ((0, normal, "정상"), (normal, risk, "주의"), (risk, xmax, "기준 벗어남")):
        if hi_ > lo:
            out.append(f"<rect x='{x(lo):.1f}' y='46' width='{x(hi_) - x(lo):.1f}' height='26' fill='{ZONE[word]}'>"
                       f"<title>{word}: {pp(lo) + ' 초과' if word == '기준 벗어남' else f'{pp(lo)} ~ {pp(hi_)}'}</title></rect>")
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


def meter(value, line):
    """작은 막대: 값(채움)과 기준선(세로 눈금)."""
    if line is None:
        return ""
    top = max(value, line) * 1.1 or 1
    return (f"<svg width='140' height='12' style='vertical-align:-1px;margin:0 6px' role='img' aria-label='재배분 비율과 과거 최댓값'>"
            f"<rect x='0' y='3' width='140' height='6' rx='3' fill='#eef0f3'/>"
            f"<rect x='0' y='3' width='{140 * value / top:.1f}' height='6' rx='3' fill='#2f6fde'><title>이번 {fmt_share(value)}</title></rect>"
            f"<line x1='{140 * line / top:.1f}' x2='{140 * line / top:.1f}' y1='0' y2='12' stroke='#262c34' stroke-width='2'>"
            f"<title>과거 12개월 최댓값 {fmt_share(line)}</title></line></svg>")


def month_notes(m):
    e = html.escape
    rl, s = m["realloc"], m["season"]
    notes = [f"재배분 비율 {fmt_share(rl['value'])}(과거 12개월 최댓값 {'–' if rl['past_max'] is None else fmt_share(rl['past_max'])}) "
             + meter(rl["value"], rl["past_max"]) + tag("기준 벗어남" if rl["risk"] else "정상" if rl["past_max"] is not None else "판정 불가"),
             f"총합 효율 M-1 {fmt_eff(s['base_eff'])} → 모델 기대 {fmt_eff(s['model_eff'])}, 전년 동월 효율 흐름 {fmt_pct(s['last_year'])}"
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
        notes.append("자사 프로모션: " + (e(" · ".join(found)) if found else "전년 동월과 M-1 · 대상 달 모두 없음"))
    if m["warnings"]:
        notes.append("모델 경고: " + e(" / ".join(m["warnings"])))
    return "<ul>" + "".join(f"<li>{n}</li>" for n in notes) + "</ul>"


def criteria(cost_metric, outcome_metric):
    e = html.escape
    eff = f"효율({e(outcome_metric)} ÷ {e(cost_metric)})"
    box = [("기준 1 — 성과 추세와 예산 방향",
            "최근 3개월 효율이 좋아지는 매체를 줄이거나, 나빠지는 매체를 늘리지 않았는지 판단합니다.",
            [f"M-1 {eff}이 직전 2개월 평균보다 10% 이상 높고 M-3보다 높으면 개선, 10% 이상 낮고 M-3보다 낮으면 악화, 그 밖은 보합입니다.",
             "개선인데 상대 −5%p보다 더 줄이거나 악화인데 +5%p보다 더 늘리면 기준 벗어남, 방향은 반대지만 5%p 이내면 주의, 맞는 방향이면 크기와 상관없이 정상입니다.",
             "보합은 정상으로 두고 기준 2 · 3으로 봅니다. M-1 비중 3% 미만 매체는 참고로만 표시합니다."]),
           ("기준 2 — 과거 변동폭",
            "그 매체가 과거에 실제로 움직이던 폭보다 크게 늘리거나 줄이지 않았는지 판단합니다.",
            ["M-1 이전 12개월의 월간 상대 변화 절댓값(최대 11개, 3개 미만이면 판정 불가)으로 중앙값 · P90 · 최댓값을 구합니다.",
             "과거 중앙값 이하이거나 ±15%p 이내면 정상, P90과 30%p 중 큰 값을 넘거나 과거 최댓값을 넘으면 기준 벗어남, 그 사이는 주의입니다.",
             "M-1에 쓴 매체를 0원으로 만들거나 새로 켜면 기준 벗어남입니다. M-1 비중 3% 미만 매체는 비중 변화가 ±1%p 이내면 주의까지만 둡니다."]),
           ("기준 3 — 전년 동월 흐름",
            "전년 동월(M-13 → M-12)의 집행 · 효율 흐름과 크게 어긋나지 않았는지 판단합니다.",
            ["전년 동월 효율이 15% 이상 떨어졌는데 상대 +10%p를 넘게 늘리거나, 15% 이상 올랐는데 −10%p를 넘게 줄이면 기준 벗어남입니다.",
             "전년 동월 집행 흐름(상대)과 방향이 반대이고 차이가 20%p를 넘으면 주의입니다.",
             "전년 동월에 없었거나 비중 3% 미만이던 매체는 판정 불가입니다."])]
    return ("<section class='card'><div class='card-head'><h2>판정 기준</h2><div class='sub'>상대 변화 = 매체 증감률 − 총예산 증감률(%p). 비교 기준은 M-1(대상 달의 전월) 실집행입니다. 「기준 벗어남」은 업무 지침의 「위험」으로, 지침의 선을 넘었다는 뜻이고, 그다음 포화 · 프로모션으로 설명되는지 적습니다.</div></div><div class='card-body'><div class='crit'>"
            + "".join(f"<div><h3>{t}</h3><p class='desc'>{d}</p><ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul></div>"
                      for t, d, items in box)
            + "</div></div></section>")


def medium_html(i, m):
    """매체 하나의 섹션: 증감 숫자 한 줄, 기준 1 · 2 · 3 판정과 근거(기준 1 · 2는 그림). 기준 벗어남이면 그 칸에 설명되는지 적는다."""
    e = html.escape
    head = f"<div class='m-head'><h3>{e(i['media'])}</h3>" + ("<span class='top'>상위 2</span>" if i["top2"] else "") + "</div>"
    diff = i["proposed_cost"] - i["base_cost"]
    amount = ("+" if diff > 0 else "-" if diff < 0 else "") + fmt_won(abs(diff))
    nums = ("<div class='wrap'><table class='nums'><thead><tr><th class='num'>예산안 제안</th><th class='num'>M-1 대비 변화</th>"
            "<th class='num'>비중 변화</th></tr></thead><tbody><tr>"
            f"<td class='num'>{fmt_won(i['proposed_cost'])}</td>"
            f"<td class='num'>{signed(amount)} ({signed(fmt_pct(i['change']))})</td>"
            f"<td class='num'>{fmt_share(i['share_base'])} → {fmt_share(i['share_proposed'])} "
            f"({signed(fmt_pp(i['share_proposed'] - i['share_base']))})</td></tr></tbody></table></div>")
    if i["fixed"]:
        return (f"<div class='medium fixed'>{head}{nums}"
                f"<div class='sub'>{tag('판정 불가')} 정액제 매체라 판정하지 않고 증감만 보입니다.</div></div>")
    blocks = (("c1", "기준 1 · 효율 추세와 예산 방향", judge_c1(i["c1"], m["base_month"])),
              ("c2", "기준 2 · 과거 변동폭", judge_c2(i["c2"], i)),
              ("c3", "기준 3 · 전년 동월 흐름", judge_c3(i["c3"], m["target_month"], i)))
    drawn, cells = False, []
    for key, title, (word, lines, chart) in blocks:
        found = i["explain"].get(key)
        cells.append(f"<div><h4>{title} {tag(word)}</h4>{chart}<ul>" + "".join(f"<li>{e(x)}</li>" for x in lines) + "</ul>"
                     + explain_html(found, not drawn) + "</div>")
        drawn = drawn or bool(found and found[2])   # 같은 매체의 효율 곡선은 한 번만 그린다
    judge = "".join(cells)
    return f"<div class='medium'>{head}{nums}<div class='judge'>{judge}</div>{plan_why_html(i)}</div>"


def plan_why_html(i):
    """설명되지 않는 기준 벗어남이 있는 매체: 예산안이 왜 그렇게 배분했는지(효율 곡선상 1원을 더 쓸 때 늘어나는 성과)와 그 비교 막대."""
    why = i.get("plan_why")
    if not why:
        return ""
    groups = [("M-1 하루 평균 지출에서 1원을 더 쓸 때 늘어나는 성과",
               [(m, v, "#2f6fde" if m == i["media"] else "#9aa3ad") for m, v in why["bars"]])]
    if why["after"] is not None:
        groups.append(("예산안 하루 평균 지출에서", [(i["media"], why["after"], "#2f6fde")]))
    return ("<div class='plan-why'><h4>예산안이 이렇게 배분한 이유</h4>"
            + "".join(f"<p>{html.escape(x)}</p>" for x in why["lines"])
            + change_bars(groups, fmt_eff, "1원을 더 쓸 때 늘어나는 성과", zero_left=all(v >= 0 for _, g in groups for _, v, _ in g))
            + "</div>")


def explain_html(found, draw):
    """기준 벗어남인 기준 칸 아래: 포화 · 프로모션으로 설명되는지. 포화를 확인했으면 효율 곡선 그림을 붙인다(draw가 거짓이면 앞 칸을 가리킨다)."""
    if found is None:
        return ""
    ok, text, sat = found
    chart = "" if not sat else saturation_chart(sat) if draw else "<div class='sub'>효율 곡선 그림은 앞 칸에 있습니다.</div>"
    if ok:
        return f"<div class='reasons explained'><b>데이터로 설명됨</b> {html.escape(text)}{chart}</div>"
    return ("<div class='reasons'><b>설명되지 않음</b> "
            + html.escape(" ".join(x for x in (text, "포화 · 프로모션으로 설명할 근거를 찾지 못했습니다.") if x)) + chart + "</div>")


def saturation_chart(sat):
    """효율 곡선(하루 비용 → 평균 효율)에 정점 · 포화 구간 · 제안 하루 평균 · M-1 하루 평균을 표시한다."""
    pts, peak, falls = sat["points"], sat["peak"], sat["falls"]
    xmax = max(c for c, _ in pts) or 1
    ymax = max(m for _, m in pts) * 1.15 or 1
    x0, x1, top, base_y = 12, 408, 26, 112

    def x(v):
        return x0 + (x1 - x0) * min(max(v, 0), xmax) / xmax

    def y(v):
        return base_y - (base_y - top) * max(v, 0) / ymax

    out = ["<svg class='chart' viewBox='0 0 420 160' role='img' aria-label='효율 곡선과 제안 하루 평균'>"]
    if falls:
        out.append(f"<rect x='{x(peak):.1f}' y='{top}' width='{x1 - x(peak):.1f}' height='{base_y - top}' fill='#f1f2f4'>"
                   f"<title>포화 구간: 하루 {fmt_won(peak)}보다 많이 쓰면 평균 효율이 내려갑니다</title></rect>"
                   f"<text x='{x1 - 4}' y='{top + 12}' font-size='10' fill='#6b7683' text-anchor='end'>포화 구간</text>")
    out.append(f"<line x1='{x0}' x2='{x1}' y1='{base_y}' y2='{base_y}' stroke='#c9ced6'/>")
    out.append("<polyline fill='none' stroke='#2f6fde' stroke-width='2' points='"
               + " ".join(f"{x(c):.1f},{y(m):.1f}" for c, m in pts) + "'/>")
    pm = max(m for c, m in pts if c == peak) if any(c == peak for c, _ in pts) else None
    if pm is not None:
        anchor = "start" if x(peak) < 80 else "end" if x(peak) > 340 else "middle"
        out.append(f"<circle cx='{x(peak):.1f}' cy='{y(pm):.1f}' r='4.5' fill='#2f6fde' stroke='#fff' stroke-width='2'>"
                   f"<title>평균 효율 정점: 하루 {fmt_won(peak)}, 효율 {fmt_eff(pm)}</title></circle>"
                   f"<text x='{x(peak):.1f}' y='{y(pm) - 9:.1f}' font-size='10' fill='#262c34' text-anchor='{anchor}'>"
                   f"정점 하루 {fmt_won(peak)}</text>")
    for v, name, row, dash in ((sat["proposed"], "제안", 0, ""), (sat["base"], "M-1", 1, " stroke-dasharray='4 3'")):
        px = x(v)
        anchor = "start" if px < 80 else "end" if px > 340 else "middle"
        out.append(f"<line x1='{px:.1f}' x2='{px:.1f}' y1='{top}' y2='{base_y}' stroke='{'#262c34' if not dash else '#6b7683'}'"
                   f" stroke-width='{2 if not dash else 1.5}'{dash}><title>{name} 하루 평균 {fmt_won(v)}</title></line>"
                   f"<text x='{px:.1f}' y='{base_y + 14 + row * 13}' font-size='10' font-weight='{700 if not dash else 400}' fill='#262c34'"
                   f" text-anchor='{anchor}'>{name} 하루 평균 {fmt_won(v)}{' (곡선 범위 밖)' if v > xmax else ''}</text>")
    out.append(f"<text x='{x0}' y='{base_y + 40}' font-size='10' fill='#6b7683'>파란 선: 하루 비용별 평균 효율</text>"
               f"<text x='{x1}' y='{base_y + 40}' font-size='10' fill='#6b7683' text-anchor='end'>하루 비용(최대 {fmt_won(xmax)})</text>")
    out.append("</svg>")
    return "".join(out)


def render(brand, cost_metric, outcome_metric, months, failed, analysis=None):
    e = html.escape
    title = f"{e(brand)} 예산안 백테스트 타당성 점검({period(months)})"
    parts = [f"<!doctype html><html lang='ko'><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width, initial-scale=1'>"
             f"<title>{title}</title>"
             "<link rel='stylesheet' href='https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css'>"
             f"<style>{CSS}</style></head><body><div class='page'>",
             f"<h1>{title}</h1>",
             f"<div class='sub'>지표 {e(cost_metric)} · {e(outcome_metric)} · 대상 달 {e(', '.join(label(m['target_month']) for m in months))}"
             + (" · 달 제목을 누르면 펼쳐집니다." if len(months) > 1 else "") + "</div>",
             criteria(cost_metric, outcome_metric)]
    if failed:
        parts.append("<div class='note'><b>계산하지 못한 달</b><ul>" + "".join(
            f"<li>{e(label(m))}: {e(err or '사유 없음')}</li>" for m, err in failed) + "</ul></div>")
    opened = " open" if len(months) == 1 else ""
    for m in months:
        diff = m["budget"] - m["base_total"]
        amount = ("+" if diff > 0 else "-" if diff < 0 else "") + fmt_won(abs(diff))
        parts.append(f"<details class='card month'{opened}><summary class='card-head'><h2>{label(m['target_month'])} 예산안</h2>"
                     f"<div class='totals'><div><span>M-1({label(m['base_month'])}) 실집행</span><b>{fmt_won(m['base_total'])}</b></div>"
                     f"<div><span>{label(m['target_month'])} 총예산</span><b>{fmt_won(m['budget'])}</b></div>"
                     f"<div><span>M-1 대비 변화</span><b>{signed(amount)} ({signed(fmt_pct(m['total_change']))})</b></div></div>"
                     "</summary><div class='card-body'>"
                     f"{analysis_html(analysis[m['target_month']]) if (analysis or {}).get(m['target_month']) else ''}{month_notes(m)}</div>"
                     )
        for i in sorted(m["media"], key=lambda i: i["fixed"]):   # 정액제 매체는 맨 아래
            parts.append(medium_html(i, m))
        parts.append("<details class='ref'><summary>참고: 예측 vs 실제</summary>"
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
        parts.append("</tbody></table></div></details></details>")
    parts.append("</div></body></html>")
    return "".join(parts)
