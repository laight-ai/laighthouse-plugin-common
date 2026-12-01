#!/usr/bin/env python3
"""get_media_mix_plan 응답 → 예산 계획 HTML 보고서. 숫자 계산 · 서식 · 모양을 모두 여기서 정한다.

사용법:
  python3 assets/build_report.py --brand <브랜드> [--json <응답 파일>] [--out <경로.html>]  (--json 이 없으면 stdin)

출력(JSON 한 줄): {"out": HTML 경로, "efficiency": 효율 열 이름, "actual": 실적 이름}
입력이 JSON 이 아니거나 `summary` 가 없으면 stderr 에 이유를 쓰고 종료 코드 2.
"""
import argparse
import calendar
import html
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

MONEY_UNITS = {"₩", "KRW", "원"}
COST_METRICS = {"광고비", "cost"}
CLICK_METRICS = {"클릭", "클릭수", "clicks"}
IMPRESSION_METRICS = {"노출", "노출수", "impressions"}
COLORS = ["#4a7fe0", "#3f8f73", "#d08a2c", "#8a80e8", "#ef7a68", "#9fbcf3", "#81d0b0", "#f5bf79", "#b7b2f7", "#9aa3ad"]
CONTEXT = {"hard_fact": "꼭 지킬 조건", "soft_judgment": "가능하면 지킬 조건"}
DASH = "–"

CSS = """:root{box-sizing:border-box;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}
body{margin:0;background:#f5f6f8;color:#262c34;font:14px/1.5 -apple-system,'Apple SD Gothic Neo','Malgun Gothic','Noto Sans KR',sans-serif}
.page{max-width:1280px;margin:0 auto;padding:24px 24px 64px}
.head{display:flex;align-items:center;gap:8px;margin-bottom:16px;flex-wrap:wrap}
h1{margin:0 4px 0 0;font-size:24px;font-weight:700;letter-spacing:-.015em}
.badge{display:inline-flex;align-items:center;height:20px;padding:0 7px;border-radius:4px;font-size:12px;font-weight:600;color:#245c4a;background:#eef9f4;border:1px solid #b2e7d1}
.badge.fb{color:#3a3591;background:#f1f0fe;border-color:#cfcbf9}
dl{display:grid;grid-template-columns:auto 1fr;gap:6px 16px;margin:0 0 20px}dt{color:#6b7683}dd{margin:0}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:20px}
.kpi,.card{background:#fff;border:1px solid #e6e8ec;border-radius:12px;box-shadow:0 1px 2px rgba(23,27,33,.04)}
.card+.card{margin-top:20px}
.kpi{min-width:0;padding:16px 18px}.k-label{color:#6b7683;font-size:13px}
.k-value{font-size:22px;font-weight:700;margin-top:4px;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.k-sub{display:flex;flex-wrap:wrap;gap:8px;margin-top:4px;font-size:12px;color:#6b7683}
.card-head{display:flex;align-items:center;justify-content:space-between;padding:14px 20px;border-bottom:1px solid #e6e8ec;gap:8px;flex-wrap:wrap}
.card-head h2{margin:0;font-size:16px}.note{font-size:12px;color:#6b7683}
.wrap{overflow-x:auto}table{width:100%;border-collapse:collapse}
th{font-size:12px;font-weight:600;color:#4f5a66;background:#fafbfc;border-bottom:1px solid #dcdfe4;padding:8px 12px;white-space:nowrap;text-align:left}
th.grp{text-align:center}th.num{text-align:right}
td{border-bottom:1px solid #eef0f3;padding:7px 12px;vertical-align:middle}td:first-child{white-space:nowrap}
.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.g{border-left:1px solid #dcdfe4}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:8px}.media{font-weight:600}
.sub{font-size:12px;color:#6b7683}.up{color:#c93b3b;font-weight:600}.down{color:#2e5bd8;font-weight:600}
tr.total td{font-weight:700;background:#fafbfc;border-top:1px solid #dcdfe4;border-bottom:0}
.share{background:#fffbea}tr.total td.share{background:#fff3c4}"""


def rnd(x, places=0):
    """사사오입(0.5 는 올림). python round() 는 짝수 쪽으로 반올림해 쓰지 않는다."""
    return Decimal(str(x)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def won(x):
    return "₩{:,}".format(int(rnd(x)))


def sig3(x):
    """유효숫자 세 자리, 지수 표기 없이 천 단위 쉼표(0.0388 · 9.70 · 1,230)."""
    if x == 0:
        return "0"
    d = Decimal(str(abs(x)))
    exp = d.adjusted()
    q = d.quantize(Decimal(1).scaleb(exp - 2), rounding=ROUND_HALF_UP)
    exp = q.adjusted()   # 9.995 → 10.0 처럼 자리가 올라가면 다시 맞춘다
    q = q.quantize(Decimal(1).scaleb(exp - 2), rounding=ROUND_HALF_UP)
    sign = "-" if x < 0 else ""
    if exp >= 2:
        return sign + "{:,}".format(int(q))
    return sign + "{:,.{}f}".format(q, 2 - exp)


def efficiency_kind(data):
    """효율 열 종류: CPC · CPM · ROAS · COST_PER · RATIO({지표} ÷ 비용)."""
    req = data["request"]
    if req.get("cost_metric") in COST_METRICS:
        if req.get("outcome_metric") in CLICK_METRICS:
            return "CPC"
        if req.get("outcome_metric") in IMPRESSION_METRICS:
            return "CPM"
    if "efficiency" in data:
        return data["efficiency"] or "RATIO"
    unit = data.get("outcome_unit")   # efficiency 키가 없는 예전 서버
    if not unit:
        return "RATIO"
    return "ROAS" if unit in MONEY_UNITS else "COST_PER"


class Fmt:
    def __init__(self, data):
        self.metric = data["request"]["outcome_metric"]
        self.unit = data.get("outcome_unit") or ""
        self.kind = efficiency_kind(data)
        self.label = {"CPC": "CPC", "CPM": "CPM", "ROAS": "ROAS",
                      "COST_PER": f"{self.metric}당 비용"}.get(self.kind, f"{self.metric} ÷ 비용")

    def outcome(self, x):
        n = "{:,}".format(int(rnd(x)))
        if self.unit in MONEY_UNITS:
            return "₩" + n
        return n + self.unit

    def eff(self, cell):
        """화면에 보이는 효율의 반올림 전 값. 없으면 None."""
        if not cell["cost"]:
            return None
        opc = cell["outcome"] / cell["cost"]
        if self.kind == "ROAS":
            return opc * 100
        if self.kind == "RATIO":
            return opc
        if not opc:
            return None
        return {"CPC": 1, "CPM": 1000, "COST_PER": 1}[self.kind] / opc

    def eff_text(self, value):
        if value is None:
            return DASH
        if self.kind == "ROAS":
            return f"{int(rnd(value))}%"
        if self.kind == "RATIO":
            return sig3(value)
        return won(value)


def delta(new, old, pp=False):
    """(글자, class) 또는 None. pp 면 차이(%p), 아니면 비교 값 대비 증감률(%)."""
    if new is None or old is None or (not pp and old == 0):
        return None
    d = rnd(new - old if pp else (new - old) / abs(old) * 100, 1)
    unit = "%p" if pp else "%"
    if d > 0:
        return f"▲ {d:.1f}{unit}", "up"
    if d < 0:
        return f"▼ {-d:.1f}{unit}", "down"
    return f"0.0{unit}", ""


def sub_div(dl):
    if dl is None:
        return ""
    text, cls = dl
    return f'<div class="sub{" " + cls if cls else ""}">{text}</div>'


def sub_span(dl):
    text, cls = dl
    return f'<span class="{cls}">{text}</span>' if cls else f"<span>{text}</span>"


def share(cost, total):
    return f"{rnd(cost / total * 100, 1):.1f}%" if total else DASH


def month_of(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    return y, m


def actual_name(data):
    _, m = month_of(data["request"]["target_month"])
    base = m - 1 or 12
    end = (data.get("current_period") or {}).get("end")
    if end:
        return f"{int(end[5:7])}월 {int(end[8:10])}일까지의 실적"
    return f"{base}월 현재까지의 실적"


def kst(created_at):
    t = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (t.astimezone(timezone.utc) + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")


def period_text(claim, target_month):
    y, m = month_of(target_month)
    lo, hi = claim.get("applies_from"), claim.get("applies_to")
    if not lo and not hi:
        return f"{m}월 한 달"
    d1 = int(lo[8:10]) if lo else 1
    d2 = int(hi[8:10]) if hi else calendar.monthrange(y, m)[1]
    return f"{m}월 {d1}일" if d1 == d2 else f"{m}월 {d1}일~{d2}일"


def num(x):
    return format(Decimal(str(x)).normalize(), "f")


def condition_text(claim, raw):
    kind, p = claim.get("kind"), claim.get("params") or {}
    media = claim.get("affected_media") or []
    raw = raw or {}
    whole = claim.get("amount_basis") == "period_total"
    if kind == "FIX":
        text = f"하루 {won(p['v'])}씩"
        if whole and "v" in raw:
            text += f" (기간 전체 {won(raw['v'])})"
    elif kind == "BOUND":
        text = f"하루 {won(p['lo'])}~{won(p['hi'])} 사이로"
        if whole and "lo" in raw and "hi" in raw:
            text += f" (기간 전체 {won(raw['lo'])}~{won(raw['hi'])})"
    elif kind == "RATIO_LOCK":
        first, second = (media + ["", ""])[:2]
        text = f"{first} 비용을 {second} 비용의 {num(p['r'])}배(±{num(p['tol'])})로"
    elif kind == "JOINT_CAP":
        text = f"하루 비용 합을 {won(p['total'])} 이하로"
        if whole and "total" in raw:
            text += f" (기간 전체 {won(raw['total'])})"
    elif kind == "DIRECTIONAL_NUDGE":
        pct = rnd(p["delta_pct"] * 100, 1)
        sign = "+" if pct >= 0 else "−"
        text = f"날마다 그날 계획 금액의 {sign}{num(abs(pct))}%만큼 {'늘립니다' if pct >= 0 else '줄입니다'}"
    else:
        text = DASH
    return html.escape(text)


def refused_text(days):
    n = len(days) if isinstance(days, list) else int(days or 0)
    return f"{n}일" if n else DASH


def render(brand, data):
    esc = html.escape
    req = data["request"]
    fmt = Fmt(data)
    y, m = month_of(req["target_month"])
    metric = esc(req["outcome_metric"])
    label = esc(fmt.label)
    actual = actual_name(data)
    active = [c for c in data.get("claims") or [] if c.get("state") == "active"]
    final_key = "plan" if active else "baseline"
    rows = {r["media"]: r for r in data["summary"]}
    total = rows.pop("*")
    media = sorted(rows, key=lambda name: (-rows[name][final_key]["cost"], name))

    groups = [("current", esc(actual)), ("baseline", f"{m}월 예산안 제안")]
    if active:
        groups.append(("plan", "피드백 반영 배분"))

    head1 = '<tr><th rowspan="2">매체</th>' + "".join(
        f'<th colspan="4" class="grp g">{title}</th>' for _, title in groups) + "</tr>"
    head2 = "<tr>" + "\n".join(
        f'<th class="num g">비용</th><th class="num share">비율</th>'
        f'<th class="num">{metric if key == "current" else "예상 " + metric}</th><th class="num">{label}</th>'
        for key, _ in groups) + "</tr>"

    def cells(row, is_total):
        out = []
        for key, _ in groups:
            cell = row[key]
            eff = fmt.eff(cell)
            cost_sub = outcome_sub = eff_sub = ""
            if key == "baseline":
                eff_sub = sub_div(delta(eff, fmt.eff(row["current"]), fmt.kind == "ROAS"))
            elif key == "plan":
                base = row["baseline"]
                cost_sub = sub_div(delta(cell["cost"], base["cost"]))
                outcome_sub = sub_div(delta(cell["outcome"], base["outcome"]))
                eff_sub = sub_div(delta(eff, fmt.eff(base), fmt.kind == "ROAS"))
            ratio = "100.0%" if is_total and total[key]["cost"] else share(cell["cost"], total[key]["cost"])
            out.append(f'<td class="num g">{won(cell["cost"])}{cost_sub}</td><td class="num share">{ratio}</td>'
                       f'<td class="num">{fmt.outcome(cell["outcome"])}{outcome_sub}</td>'
                       f'<td class="num">{fmt.eff_text(eff)}{eff_sub}</td>')
        return "".join(out)

    body = []
    for i, name in enumerate(media):
        body.append(f'<tr><td><span class="dot" style="background:{COLORS[i % len(COLORS)]}"></span>'
                    f'<span class="media">{esc(name)}</span></td>{cells(rows[name], False)}</tr>')
    body.append(f'<tr class="total"><td>합계</td>{cells(total, True)}</tr>')

    target = req["target_budget"]
    final, current = total[final_key], total["current"]
    kpi1_sub = f"<span>목표 {won(target)} (Net)</span>"
    if final["cost"] < target * 0.995:
        kpi1_sub += f"<span>{rnd(final['cost'] / target * 100, 1):.1f}% 배분</span>"
    if active:
        dl = delta(final["outcome"], total["baseline"]["outcome"])
        kpi2_sub = (sub_span(dl) if dl else "") + "<span>예산안 제안 대비</span>"
    else:
        kpi2_sub = "<span>모델 예측치</span>"
    final_eff, current_eff = fmt.eff(final), fmt.eff(current)
    dl4 = delta(final_eff, current_eff, fmt.kind == "ROAS")
    kpi4_sub = f'<div class="k-sub">{sub_span(dl4)}<span>{esc(actual)} 대비</span></div>' if dl4 else ""
    actual_prefix = actual[:-len("실적")].rstrip() if actual.endswith("실적") else actual

    def kpi(lab, value, sub):
        return f'<div class="kpi"><div class="k-label">{lab}</div><div class="k-value">{value}</div>{sub}</div>'

    kpis = "\n".join([
        kpi(f"{m}월 예산 합계", won(final["cost"]), f'<div class="k-sub">{kpi1_sub}</div>'),
        kpi(f"{m}월 예상 {metric}", fmt.outcome(final["outcome"]), f'<div class="k-sub">{kpi2_sub}</div>'),
        kpi(f"{esc(actual_prefix)} {label}", fmt.eff_text(current_eff),
            f'<div class="k-sub"><span>비용 {won(current["cost"])}</span></div>'),
        kpi(f"{m}월 예상 {label}", fmt.eff_text(final_eff), kpi4_sub),
    ])

    badges = '<span class="badge">완료</span>'
    if active:
        badges += f'<span class="badge fb">피드백 {len(active)}개 반영</span>'

    feedback = ""
    if active:
        trs = "".join(
            f'<tr><td>{i}</td><td>{esc(c["claim"].get("source_evidence") or "")}</td>'
            f'<td>{esc(" · ".join(c["claim"].get("affected_media") or []))}</td>'
            f'<td>{condition_text(c["claim"], c.get("raw_params"))}</td>'
            f'<td>{period_text(c["claim"], req["target_month"])}</td>'
            f'<td>{CONTEXT.get(c["claim"].get("context_type"), DASH)}</td>'
            f'<td class="num">{refused_text(c.get("refused_days"))}</td></tr>'
            for i, c in enumerate(active, 1))
        feedback = ('<section class="card"><div class="card-head"><h2>반영한 피드백</h2>'
                    '<span class="note">금액은 하루 기준입니다.</span></div>\n<div class="wrap"><table><thead>\n'
                    '<tr><th>번호</th><th>피드백</th><th>매체</th><th>조건</th><th>기간</th><th>종류</th>'
                    '<th class="num">지키지 못한 날</th></tr>\n</thead><tbody>\n' + trs +
                    "\n</tbody></table></div></section>\n")

    title = f"{y}년 {m}월 예산 계획"
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{esc(brand)} {title}</title>
<style>
{CSS}
</style></head><body><div class="page">
<div class="head"><h1>{title}</h1>{badges}</div>
<dl><dt>브랜드</dt><dd>{esc(brand)}</dd><dt>목표 예산</dt><dd>{won(target)} <span class="sub">VAT 제외 Net</span></dd>
<dt>지표</dt><dd>{esc(req["cost_metric"])} · {metric}</dd><dt>시작 시각</dt><dd>{kst(data["created_at"])}</dd></dl>
<div class="kpis">
{kpis}
</div>
<section class="card"><div class="card-head"><h2>매체별 요약</h2><span class="note">비용은 VAT 제외 Net 기준입니다.</span></div>
<div class="wrap"><table><thead>
{head1}
{head2}
</thead><tbody>
{chr(10).join(body)}
</tbody></table></div></section>
{feedback}</div></body></html>
"""


def load(text):
    """응답 JSON. 호스트가 파일로 남긴 응답처럼 {"result": …} 래퍼나 [{"type": "text", "text": …}] 블록에 싸여 있으면 벗긴다."""
    data = json.loads(text)
    for _ in range(3):
        if isinstance(data, dict) and set(data) == {"result"}:
            data = data["result"]
        elif isinstance(data, list) and data and all(isinstance(b, dict) and "text" in b for b in data):
            data = "\n".join(b["text"] for b in data)
        else:
            break
        if isinstance(data, str):
            data = json.loads(data)
    return data


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--json", help="get_media_mix_plan 응답 파일. 없으면 stdin")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):   # 출력 JSON · 오류 문구의 한글이 콘솔 인코딩(cp1252 등)에 막히지 않게
        stream.reconfigure(encoding="utf-8")
    try:
        if a.json:
            with open(a.json, encoding="utf-8") as f:
                text = f.read()
        else:
            text = sys.stdin.buffer.read().decode("utf-8")   # Windows 기본 인코딩(cp949)으로 읽지 않는다
        data = load(text)
    except (OSError, ValueError) as exc:
        print(f"get_media_mix_plan 응답을 JSON 으로 읽지 못했다: {exc}", file=sys.stderr)
        return 2
    if not isinstance(data, dict) or not data.get("summary"):
        print("응답에 summary 가 없다 — 계산이 끝난(succeeded) 계획의 get_media_mix_plan 응답을 넘긴다", file=sys.stderr)
        return 2
    page = render(a.brand, data)
    safe = re.sub(r'[\\/:*?"<>| ]', "_", a.brand)
    name = (f"{safe}_media-mix_{data['request']['target_month']}_{str(data.get('plan_id') or '')[:8]}"
            f"_v{data.get('result_revision')}{'_filled' if data.get('fill_remainder') else ''}.html")
    out = os.path.abspath(os.path.expanduser(a.out or os.path.join("~", "Downloads", "laighthouse-reports", name)))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print(json.dumps({"out": out.replace("\\", "/"), "efficiency": Fmt(data).label, "actual": actual_name(data)},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
