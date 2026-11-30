"""자사 매체 리포트 HTML. facts(references/facts.md)와 요약 3줄로 페이지를 그리고, 요약의 숫자를 인용 가능 숫자와 대조한다.

빌더는 facts 값을 표시 형식으로만 바꾼다(곱하거나 반올림하지 않는다). 매체 이름으로 분기하지 않는다.
"""
import html
import json
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

INSUFFICIENT = "데이터가 부족하여 표시할 수 없습니다"
ALL_ZERO = "기간 중 활동이 없어 제안할 내용이 없습니다."
CAUSATION_NOTE = "오가닉과 광고가 같은 날 함께 움직였다는 관찰이며, 광고가 원인이라는 증명은 아닙니다."
NO_AD = "광고 데이터가 없어 지표만 표시합니다."
SUMMARY_LINES = (("budget", "예산", "bud"), ("targeting", "타겟팅", "tgt"), ("creative", "소재", "cre"))
TOTAL_LABELS = {"views": "조회", "engagement": "참여", "net_followers": "순증"}  # metrics에서 빠진 지표에만 쓴다
PIE_COLORS = ["--c1", "--c2", "--c3", "--c4", "--c5", "--c6", "--muted"]
WEEKDAYS = "월화수목금토일"

# 대조에서 빼는 것: 「제목」, 날짜(2026-11-08, 2025.8/11, 2025년, 11/8, 11월 8일), 연령 구간(25-34, 25~34세, 65+, 20대), 섹션 번호 (1), 순위 1위, 지표 이름의 1천당
SKIPPED = re.compile(r"「[^」]*」|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}|[0-9]{4}\.[0-9]{1,2}/[0-9]{1,2}|[0-9]{4}년|[0-9]{1,2}/[0-9]{1,2}|[0-9]{1,2}월\s*[0-9]{1,2}일"
                     r"|[0-9]{2}-[0-9]{2}|[0-9]{2}~[0-9]{2}세|[0-9]{2}\+|[0-9]0대|\([0-9]\)|[0-9]+위|[0-9]+천당")
NUMBER = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?")


def summary_error(summary):
    """요약 JSON 모양이 틀리면 이유(한국어), 맞으면 None."""
    if not isinstance(summary, dict) or set(summary) != {key for key, _, _ in SUMMARY_LINES}:
        return "요약은 budget·targeting·creative 세 키만 가진 객체여야 합니다"
    for key, line in summary.items():
        if line is not None and not (isinstance(line, dict) and set(line) == {"proposal", "evidence"}
                                     and all(isinstance(text, str) for text in line.values())):
            return f"요약의 {key}는 proposal·evidence 문자열을 가진 객체이거나 null이어야 합니다"
    return None


def matches(written, citable):
    """쓴 자릿수로 맞춘 인용 가능 숫자 중 같은 것이 있으면 True. 부호는 보지 않는다."""
    value = Decimal(written.replace(",", ""))
    step = Decimal(1).scaleb(value.as_tuple().exponent)
    return any(Decimal(str(abs(number))).quantize(step, ROUND_HALF_UP) == value for number in citable)


def unmatched_numbers(facts, summary):
    if facts["all_zero"]:
        return []
    found = []
    for key, line in summary.items():
        if not facts["summary_slots"][key]:    # 쓸 수 없는 줄은 부족 문구로 그리므로 대조하지 않는다
            continue
        for text in (line["proposal"], line["evidence"]) if line else ():
            for written in NUMBER.findall(SKIPPED.sub(" ", text)):
                if not matches(written, facts["citable_numbers"]) and written not in found:
                    found.append(written)
    return found


def day_label(iso):
    day = date.fromisoformat(iso)
    return f"{day.month}/{day.day}({WEEKDAYS[day.weekday()]})"


def cell_text(value, kind, year=None):
    if value is None or (kind == "bool" and not value):
        return "–"
    if kind == "bool":
        return "예"
    if kind == "int":
        return f"{value:,}"
    if kind == "pct":
        return f"{value:.1f}%"
    if kind == "decimal":
        return f"{value:,.1f}"
    if kind == "seconds":
        minutes, seconds = divmod(value, 60)
        return f"{minutes:g}분 {seconds:02g}초" if minutes else f"{value:g}초"
    if kind == "date":
        label = day_label(value)
        return label if year is None or int(value[:4]) == year else f"{value[:4]}.{label}"
    if kind == "days":
        return f"{value:,}일째"
    return str(value)


esc = html.escape


def insufficient():
    return f'<p class="desc">{INSUFFICIENT}</p>'


def section(heading, body, source):
    return (f'<section class="card"><div class="chead"><h2>{esc(heading)}</h2>{body[0]}</div>{body[1]}'
            f'<p class="src"><b>사용 지표</b> · {esc(source)}</p></section>')


def summary_card(facts, summary):
    if facts["all_zero"]:
        lines = f'<p class="head">{ALL_ZERO}</p>'
    else:
        items = []
        for key, tag, css_class in SUMMARY_LINES:
            line = summary[key] if facts["summary_slots"][key] else None
            body = (f'<span class="head">{esc(line["proposal"])}</span><span class="why">{esc(line["evidence"])}</span>'
                    if line else f'<span class="why">{INSUFFICIENT}</span>')
            items.append(f'<li><span class="tag {css_class}">{tag}</span>{body}</li>')
        lines = f'<ol>{"".join(items)}</ol>'
    note = f'<p class="note">{CAUSATION_NOTE}</p>' if facts["ad"]["status"] == "present" and facts["ad"]["on_days"] else ""
    return f'<section class="card exec" id="summary"><h2>요약 — 오가닉 신호로 본 광고 운영 제안</h2>{lines}{note}</section>'


def kpi_row(facts):
    labels = {metric["key"]: metric["label"] for metric in facts["metrics"]}
    tiles = []
    for key, total in facts["totals"].items():
        change = total["change_pct"]
        trend = "–" if change is None else f"{change:+.1f}%"
        css_class = "" if not change else ("up" if change > 0 else "down")
        tiles.append(f'<div class="card kpi"><div class="k">{esc(labels.get(key, TOTAL_LABELS.get(key, key)))}</div>'
                     f'<div class="v">{cell_text(total["value"], "int")}</div>'
                     f'<div class="d">직전 기간 대비 <span class="{css_class}">{trend}</span></div></div>')
    return f'<div class="kpis" id="totals">{"".join(tiles)}</div>'


def daily_section(facts, data):
    metrics = facts["metrics"]
    if not facts["sections"]["daily"] or not metrics:
        return section("① 광고 집행과 지표 변화", ("", insufficient()), facts["section_sources"]["daily"])
    ad = facts["ad"] if facts["ad"]["status"] != "none" else None
    data["daily"] = {
        "labels": [day_label(row["date"]) for row in facts["daily"]],
        "metrics": [{"label": m["label"], "unit": m["unit"], "values": [row["values"][m["key"]] for row in facts["daily"]]}
                    for m in metrics],
        "ad": ad and {"label": ad["label"], "cost": [row["ad_cost"] for row in facts["daily"]],
                      "on": [row["ad_on"] for row in facts["daily"]]},
    }
    buttons = "".join(f'<button type="button" aria-pressed="{str(i == 0).lower()}">{esc(m["label"])}</button>'
                      for i, m in enumerate(metrics))
    legend = ('<p style="margin-top:6px"><span class="key"><i style="background:var(--off)"></i>회색 음영 = 광고 미집행일</span></p>'
              if ad else f'<p class="note">{NO_AD}</p>')
    body = '<div class="chart"><canvas id="ch-daily" role="img" aria-label="일별 지표와 광고비"></canvas></div>' + legend
    return section("① 광고 집행과 지표 변화",
                   (f'<div class="seg" id="seg-metric" role="group" aria-label="지표 선택">{buttons}</div>', body),
                   facts["section_sources"]["daily"])


def audience_section(facts, data):
    audience = facts["audience"]
    heading = f"② {audience['title']}"
    if not facts["sections"]["audience"]:
        return section(heading, ("", insufficient()), facts["section_sources"]["audience"])
    if audience["as_of"]:
        desc = f'<p class="desc">{day_label(audience["as_of"])} 수집 기준 구성입니다.</p>'
    elif audience["days_with_data"]:
        desc = f'<p class="desc">값이 있는 {audience["days_with_data"]:,}일 기준 구성입니다.</p>'
    else:
        desc = ""
    data["audience"] = []
    figures = []
    for name, parts in (("연령", audience["age"]), ("성별", audience["gender"])):
        if not parts:
            figures.append(f"<figure><figcaption>{name}</figcaption>{insufficient()}</figure>")
            continue
        colors = [PIE_COLORS[i % len(PIE_COLORS)] for i in range(len(parts))]
        canvas_id = f"aud{len(data['audience'])}"
        data["audience"].append({"id": canvas_id, "labels": [p["label"] for p in parts],
                                 "values": [p["pct"] for p in parts], "colors": colors})
        rows = "".join(f'<tr><td><i style="background:var({color})"></i>{esc(p["label"])}</td><td>{cell_text(p["pct"], "pct")}</td></tr>'
                       for p, color in zip(parts, colors))
        figures.append(f'<figure><figcaption>{name}</figcaption><div class="pie"><div class="chart">'
                       f'<canvas id="{canvas_id}" role="img" aria-label="{name} 구성"></canvas></div>'
                       f'<table class="leg">{rows}</table></div></figure>')
    return section(heading, ("", desc + f'<div class="grid2">{"".join(figures)}</div>'), facts["section_sources"]["audience"])


def posts_section(facts):
    posts = facts["posts"]
    heading = f"③ {posts['title']}"
    if not facts["sections"]["posts"]:
        return section(heading, ("", insufficient()), facts["section_sources"]["posts"])
    columns, rows = posts["columns"], posts["rows"]
    best = {}
    for column in columns:
        numbers = [row[column["key"]] for row in rows
                   if isinstance(row[column["key"]], (int, float)) and not isinstance(row[column["key"]], bool)]
        if column["highlight"] and numbers:
            best[column["key"]] = max(numbers)
    head = "".join(f'<th class="{"l" if c["format"] == "text" else ""}">{esc(c["label"])}</th>' for c in columns)
    body = ""
    for row in rows:
        cells = []
        for c in columns:
            value = row[c["key"]]
            classes = ["w"] if c["format"] == "text" else []
            if c["key"] in best and value == best[c["key"]] and not isinstance(value, bool):
                classes.append("best")
            cells.append(f'<td class="{" ".join(classes)}">{esc(cell_text(value, c["format"], int(facts["range"]["end"][:4])))}</td>')
        body += f'<tr>{"".join(cells)}</tr>'
    table = f'<div class="scroll"><table class="t" id="posts"><tr>{head}</tr>{body}</table></div>'
    return section(heading, ("", table), facts["section_sources"]["posts"])


def render(facts, summary, chart_js):
    data = {}
    title = f"{facts['brand']} {facts['media_label']} 자사 매체 리포트"
    span = facts["range"]
    parts = [
        f'<div class="eyebrow">자사 매체 · {esc(facts["media_label"])}</div><h1>{esc(title)}</h1>',
        f'<p class="desc">{esc(span["start"])} ~ {esc(span["end"])} ({span["days"]}일, 한국 시간 기준)</p>',
        summary_card(facts, summary),
        kpi_row(facts),
        daily_section(facts, data),
        audience_section(facts, data),
        posts_section(facts),
    ]
    if facts["notes"]:
        parts.append('<section class="card"><ul class="notes">'
                     + "".join(f"<li>{esc(note)}</li>" for note in facts["notes"]) + "</ul></section>")
    values = {"TITLE": esc(title), "BODY": "\n".join(parts), "CHART_JS": chart_js,
              "DATA": json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")}
    # 한 번에 바꿔서 본문에 든 자리 표시 문자열이 다시 바뀌지 않게 한다
    return re.sub(r"__(TITLE|BODY|CHART_JS|DATA)__", lambda m: values[m.group(1)], PAGE)


PAGE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root {
  --bg:#f6f8fb; --card:#fff; --fg:#1e293b; --muted:#64748b; --line:#e2e8f0; --chip:#eef2f7;
  --own:#0b57d0; --ad:#d9480f; --off:rgba(100,116,139,.16);
  --c1:#0b57d0; --c2:#d08a2c; --c3:#2e9a6a; --c4:#c93b3b; --c5:#6a5fd1; --c6:#8d96a0;
  --sans:'Pretendard','Noto Sans KR',-apple-system,BlinkMacSystemFont,sans-serif;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg:#0f141b; --card:#161d27; --fg:#e2e8f0; --muted:#94a3b8; --line:#2a3442; --chip:#1f2935;
  --own:#7aa7ff; --ad:#ff8a5b; --off:rgba(148,163,184,.16);
  --c1:#7aa7ff; --c2:#e0a655; --c3:#5fc296; --c4:#ef7676; --c5:#a59cf0; --c6:#7b8794; color-scheme:dark; } }
:root[data-theme="dark"] {
  --bg:#0f141b; --card:#161d27; --fg:#e2e8f0; --muted:#94a3b8; --line:#2a3442; --chip:#1f2935;
  --own:#7aa7ff; --ad:#ff8a5b; --off:rgba(148,163,184,.16);
  --c1:#7aa7ff; --c2:#e0a655; --c3:#5fc296; --c4:#ef7676; --c5:#a59cf0; --c6:#7b8794; color-scheme:dark; }
* { box-sizing:border-box; margin:0; }
body { background:var(--bg); color:var(--fg); font-family:var(--sans); line-height:1.6; padding:28px 16px; }
.wrap { max-width:1000px; margin:0 auto; display:flex; flex-direction:column; gap:16px; }
.eyebrow { font-size:12px; letter-spacing:.06em; color:var(--muted); }
h1 { font-size:22px; text-wrap:balance; }
h2 { font-size:15px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:20px; min-width:0; }
.chead { display:flex; justify-content:space-between; align-items:center; gap:8px 16px; flex-wrap:wrap; margin-bottom:8px; }
.desc { font-size:13px; color:var(--muted); margin-bottom:12px; }
.note { font-size:12px; color:var(--muted); margin-top:10px; }
.src { font-size:11.5px; color:var(--muted); margin-top:10px; border-top:1px dashed var(--line); padding-top:8px; }
.src b { font-weight:600; }
.exec { border:2px solid var(--own); }
.exec h2 { font-size:16px; margin-bottom:10px; }
.exec ol { padding-left:0; list-style:none; display:flex; flex-direction:column; gap:12px; }
.exec li { display:grid; grid-template-columns:auto 1fr; gap:4px 12px; align-items:start; }
.exec .tag { grid-row:span 2; }
.exec .head { font-weight:700; font-size:14.5px; }
.exec .why { font-size:13px; color:var(--muted); }
.tag { display:inline-block; font-size:11.5px; border-radius:5px; padding:2px 8px; font-weight:700; white-space:nowrap; }
.tag.bud { background:rgba(217,72,15,.12); color:var(--ad); }
.tag.tgt { background:rgba(11,87,208,.12); color:var(--own); }
.tag.cre { background:rgba(46,154,106,.14); color:var(--c3); }
.kpis { display:grid; grid-template-columns:repeat(auto-fit, minmax(160px, 1fr)); gap:12px; }
.kpi { padding:14px 16px; }
.kpi .k { font-size:12.5px; color:var(--muted); }
.kpi .v { font-size:22px; font-weight:700; font-variant-numeric:tabular-nums; }
.kpi .d { font-size:12px; color:var(--muted); }
.seg { display:inline-flex; flex-wrap:wrap; background:var(--chip); border-radius:8px; padding:3px; gap:2px; }
.seg button { font:inherit; font-size:12.5px; border:0; background:transparent; color:var(--muted); padding:4px 10px; border-radius:6px; cursor:pointer; }
.seg button[aria-pressed="true"] { background:var(--card); color:var(--fg); font-weight:600; box-shadow:0 1px 2px rgba(0,0,0,.08); }
.seg button:focus-visible { outline:2px solid var(--own); outline-offset:1px; }
.chart { position:relative; height:280px; }
.grid2 { display:grid; grid-template-columns:1fr 1fr; gap:24px; }
@media (max-width:700px) { .grid2 { grid-template-columns:1fr; } }
figure figcaption { font-size:13px; font-weight:600; margin-bottom:6px; }
.pie { display:grid; grid-template-columns:180px 1fr; gap:14px; align-items:center; }
@media (max-width:420px) { .pie { grid-template-columns:1fr; } }
.pie .chart { height:180px; }
.leg { font-size:12.5px; width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; }
.leg td { padding:3px 4px; border-bottom:1px solid var(--line); }
.leg td:nth-child(2) { text-align:right; }
.leg i { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; vertical-align:-1px; }
.key { display:inline-flex; align-items:center; gap:6px; font-size:12px; color:var(--muted); margin-right:12px; }
.key i { width:14px; height:14px; border-radius:3px; border:1px solid var(--line); display:inline-block; }
.scroll { overflow-x:auto; }
table.t { width:100%; border-collapse:collapse; font-size:13px; font-variant-numeric:tabular-nums; }
table.t th, table.t td { padding:7px 8px; border-bottom:1px solid var(--line); text-align:right; white-space:nowrap; }
table.t th { font-size:12px; color:var(--muted); font-weight:600; }
table.t th.l { text-align:left; }
table.t td.w { white-space:normal; min-width:180px; text-align:left; }
.up { color:var(--c3); font-weight:600; } .down { color:var(--c4); font-weight:600; }
.best { font-weight:700; color:var(--c3); }
.notes { font-size:12px; color:var(--muted); padding-left:18px; display:flex; flex-direction:column; gap:3px; }
</style>
</head>
<body>
<div class="wrap">
__BODY__
</div>
<script>__CHART_JS__</script>
<script>
const DATA = __DATA__;
const $ = id => document.getElementById(id);
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
Chart.defaults.color = css('--muted'); Chart.defaults.borderColor = css('--line'); Chart.defaults.font.family = css('--sans');

if (DATA.daily) {
  const D = DATA.daily;
  const offBands = {id: 'offBands', beforeDatasetsDraw(ch) {
    if (!D.ad) return;
    const {ctx, chartArea: a, scales: {x}} = ch, step = x.getPixelForValue(1) - x.getPixelForValue(0);
    ctx.save(); ctx.fillStyle = css('--off');
    D.ad.on.forEach((on, i) => { if (on === false) ctx.fillRect(x.getPixelForValue(i) - step / 2, a.top, step, a.bottom - a.top); });
    ctx.restore(); }};
  const datasets = [{type: 'bar', label: D.metrics[0].label, data: D.metrics[0].values, backgroundColor: css('--own'), borderRadius: 3, yAxisID: 'y', order: 1}];
  const scales = {x: {offset: true}, y: {beginAtZero: true, title: {display: true, text: D.metrics[0].unit}}};
  if (D.ad) {
    datasets.push({type: 'line', label: D.ad.label, data: D.ad.cost, borderColor: css('--ad'), backgroundColor: css('--ad'),
      yAxisID: 'y2', order: 0, tension: .25, borderWidth: 2, pointRadius: 3});
    scales.y2 = {beginAtZero: true, position: 'right', grid: {drawOnChartArea: false}, title: {display: true, text: '광고비(원)'},
      ticks: {callback: v => v.toLocaleString('ko-KR')}};
  }
  const chart = new Chart($('ch-daily'), {type: 'bar', plugins: [offBands], data: {labels: D.labels, datasets},
    options: {maintainAspectRatio: false, interaction: {mode: 'index', intersect: false},
      plugins: {legend: {position: 'top', align: 'end', labels: {boxWidth: 10, boxHeight: 10}}}, scales}});
  [...$('seg-metric').children].forEach((button, j) => button.addEventListener('click', () => {
    const m = D.metrics[j];
    Object.assign(chart.data.datasets[0], {label: m.label, data: m.values});
    chart.options.scales.y.title.text = m.unit; chart.update();
    [...$('seg-metric').children].forEach((b, k) => b.setAttribute('aria-pressed', k === j));
  }));
}

(DATA.audience || []).forEach(p => new Chart($(p.id), {type: 'pie',
  data: {labels: p.labels, datasets: [{data: p.values, backgroundColor: p.colors.map(css), borderColor: css('--card'), borderWidth: 2}]},
  options: {maintainAspectRatio: false, plugins: {legend: {display: false}, tooltip: {callbacks: {label: c => `${c.label} ${c.raw}%`}}}}}));
</script>
</body>
</html>
"""
