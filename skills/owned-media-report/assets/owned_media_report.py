"""자사 매체 리포트 — prepare.py가 쓰는 본체(조회 계획 · facts 계산).

날짜 변환과 숫자 계산은 여기 한 곳에서만 한다. 매체마다 다른 것은 media_table.MEDIA에서 읽고, 매체 이름으로 가르지 않는다.
facts의 모양은 references/facts.md를 따른다.
"""
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in (os.path.join(HERE, "..", "shared", "assets"),           # 스킬 폴더 안 사본(Cowork·ChatGPT)
              os.path.join(HERE, "..", "..", "..", "shared", "assets")):   # 플러그인 루트 · 공통 레포
    if os.path.exists(os.path.join(_cand, "saved_responses.py")):
        sys.path.insert(0, os.path.normpath(_cand))
        break
else:
    raise SystemExit("saved_responses.py를 찾을 수 없다 (shared/assets)")
import saved_responses as sr  # noqa: E402
from media_table import MEDIA  # noqa: E402

KST = timezone(timedelta(hours=9))
RAW_TOOL, AD_TOOL = "get_owned_media_raw", "get_ad_performance"
LIMIT = 500
TITLE_MAX = 40          # 게시물 제목은 한 줄로 이 글자 수까지(캡션은 수백 자일 수 있다)
MAX_PAGES = 10
MAX_DAYS = 92
LAG_DAYS = 3            # 끝 날짜는 오늘(KST) 3일 전까지 — 그 뒤는 아직 집계 중이다
DEFAULT_DAYS = 14
COST_NAMES = ("광고비", "cost", "spend", "spending")


# ── 숫자 ─────────────────────────────────────────────────────────────────
def round1(x):
    return None if x is None else float(Decimal(str(x)).quantize(Decimal("0.1"), ROUND_HALF_UP))


def whole(x):
    return None if x is None else int(Decimal(str(x)).quantize(Decimal("1"), ROUND_HALF_UP))


def num(row, col):
    """열이 없거나 빈값이면 None. 0은 0이다."""
    v = row.get(col) if col else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def present_sum(values):
    values = [v for v in values if v is not None]
    return sum(values) if values else None


def net(values):
    """[얻은 수, 잃은 수…] → 순증. 하나라도 없으면 None."""
    return None if not values or None in values else values[0] - sum(values[1:])


# ── 날짜 · 기간 ───────────────────────────────────────────────────────────
def kst_today():
    return datetime.now(KST).date()


def check_range(start, end, today):
    if start > end:
        raise ValueError(f"시작 날짜가 끝 날짜보다 늦다: {start}~{end}")
    last = today - timedelta(days=LAG_DAYS)
    if end > last:
        raise ValueError(f"끝 날짜는 오늘(KST) {LAG_DAYS}일 전({last})까지만 된다 — 최근 날짜는 아직 집계 중이다: {end}")
    if (end - start).days + 1 > MAX_DAYS:
        raise ValueError(f"기간은 {MAX_DAYS}일까지만 된다: {start}~{end}")
    return start, end


def parse_range(text, today):
    """'YYYY-MM-DD~YYYY-MM-DD'(KST). 없으면 오늘 3일 전까지 14일."""
    if not text:
        end = today - timedelta(days=LAG_DAYS)
        return end - timedelta(days=DEFAULT_DAYS - 1), end
    m = re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})\s*", text)
    try:
        start, end = date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2))
    except (AttributeError, ValueError):
        raise ValueError(f"기간은 YYYY-MM-DD~YYYY-MM-DD 이어야 한다: {text}")
    return check_range(start, end, today)


def previous(start, end):
    days = (end - start).days + 1
    return start - timedelta(days=days), start - timedelta(days=1)


def dates(start, end):
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def has_day(row, col):
    """날짜 열이 없거나 비었거나 날짜가 아니면 False — 그런 행은 건너뛴다."""
    try:
        date.fromisoformat(str(row.get(col))[:10])
    except ValueError:
        return False
    return True


def to_kst(platform_day, offset):
    return date.fromisoformat(str(platform_day)[:10]) - timedelta(days=offset)


def published_kst(value):
    """게시 시각(UTC ISO 문자열 또는 unix 초) → KST 날짜."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, KST).date()
    if isinstance(value, str) and value:
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(KST).date()
    return None


def seconds(value):
    """길이(초 수 또는 ISO-8601 'PT2M2S') → 초."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", str(value or ""))
    if not m or not any(m.groups()):
        return None
    d, h, mi, s = (int(g or 0) for g in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


# ── 조회 계획 ─────────────────────────────────────────────────────────────
def plan(brand, media, start, end, today):
    """KST 기간 → 부를 호출 전부(인자까지). 매체 날짜로 바꾸는 곳은 여기뿐이다. 광고 창은 요청 기간(KST) 그대로."""
    table = MEDIA[media]
    prev_start, _ = previous(start, end)
    shift = timedelta(days=table["day_offset"])
    windows = {"with_previous": (prev_start + shift, end + shift), "current": (start + shift, end + shift),
               "recent_week": (today - timedelta(days=6), today)}
    calls = []
    for stream, spec in table["streams"].items():
        s, e = windows[spec["window"]]
        calls.append({"tool": RAW_TOOL, "args": {"brand_name": brand, "media": media, "stream": stream,
                                                 "start_date": s.isoformat(), "end_date": e.isoformat(),
                                                 "offset": 0, "limit": LIMIT}})
    calls.append({"tool": AD_TOOL, "args": {"brand_name": brand, "start_date": start.isoformat(),
                                            "end_date": end.isoformat(), "time_grain": "day",
                                            "group_by": ["source"]}})
    return {"range": {"start": start.isoformat(), "end": end.isoformat(), "days": (end - start).days + 1},
            "calls": calls}


# ── 저장된 응답 ───────────────────────────────────────────────────────────
def saved_body(recs, call):
    """(기록, 본문). 기록이 없거나 파일이 다른 호출로 덮였으면 (None, None). 본문이 JSON 객체가 아니면 (기록, None)."""
    args = dict(call["args"])
    offset = args.pop("offset", 0)
    args.pop("limit", None)
    args.pop("brand_name", None)    # load_records가 이미 브랜드로 골랐다
    # 저장된 호출에서 offset을 생략했으면 0이다. pick은 인자를 그대로 비교하므로 offset은 따로 맞춘다.
    same_page = [r for r in recs if int((r.get("tool_input") or {}).get("offset") or 0) == offset]
    rec = sr.pick(same_page, call["tool"], **args)
    if rec is None:
        return None, None
    try:
        body = json.loads(sr.response_text(rec))
    except ValueError:
        return rec, None
    if not isinstance(body, dict):
        return rec, None
    for key in ("stream", "start_date", "end_date"):
        if key in args and key in body and str(body[key]) != str(args[key]):
            return None, None
    return rec, body


def gather(recs, media, calls):
    """호출마다 저장된 응답(이어 받은 쪽까지)을 모은다.
    → {"missing"|"next_calls"|"errors": [...]} 또는 {스트림: {"columns", "rows"}, "ad": 본문 또는 None}."""
    streams = MEDIA[media]["streams"]
    data, missing, next_calls, errors = {}, [], [], []
    for call in calls:
        if call["tool"] == AD_TOOL:
            # 기록이 없거나(거절된 호출은 저장 훅까지 오지 않을 수 있다) 오류 문장이면 광고 없음이다. 보고서를 막지 않는다
            data["ad"] = saved_body(recs, call)[1]
            continue
        stream, page, rows = call["args"]["stream"], call, []
        for n in range(MAX_PAGES):
            rec, body = saved_body(recs, page)
            if rec is None:
                (missing if n == 0 else next_calls).append(page)
                break
            if body is None or not isinstance(body.get("rows"), list):
                errors.append({"call": page, "response": sr.response_text(rec).strip().split("\n", 1)[0][:300]})
                break
            rows += [r for r in body["rows"] if isinstance(r, dict) and has_day(r, streams[stream]["date"])]
            # shortcut: snapshot 스트림은 첫 쪽(최근 수집일부터)만 읽는다. 하루 행이 LIMIT를 넘는 계정이면 이어 받기가 필요하다.
            if not (body.get("truncated") and streams[stream]["kind"] != "snapshot"):
                data[stream] = {"columns": body.get("columns") or [], "rows": rows}
                break
            if not isinstance(body.get("next_offset"), int):
                errors.append({"call": page, "response": "truncated인데 next_offset이 없다"})
                break
            page = {"tool": page["tool"], "args": {**page["args"], "offset": body["next_offset"]}}
        else:
            raise ValueError(f"{stream} 응답이 {MAX_PAGES}쪽을 넘는다 — 기간을 줄여 다시 요청해 주세요.")
    if missing:
        return {"missing": missing}
    if next_calls:
        return {"next_calls": next_calls}
    if errors:
        return {"errors": errors}
    return data


# ── facts 계산 ────────────────────────────────────────────────────────────
def by_day(rows, date_col, offset, cols):
    """행 → {KST 날짜: {열: 그날 합 또는 None}}."""
    out = {}
    for r in rows:
        cur = out.setdefault(to_kst(r[date_col], offset), {})
        for c in cols:
            v = num(r, c)
            if v is not None:
                cur[c] = (cur.get(c) or 0) + v
            else:
                cur.setdefault(c, None)
    return out


def short_title(text):
    text = " ".join(str(text).split())
    return text[:TITLE_MAX] + "…" if len(text) > TITLE_MAX else text


def newest(rows, date_col):
    """수집한 날의 상태 스트림 → (가장 최근 수집일 문자열, 그날 행)."""
    if not rows:
        return None, []
    last = max(str(r[date_col])[:10] for r in rows)
    return last, [r for r in rows if str(r[date_col])[:10] == last]


def daily_values(table, data, start, end):
    """요청 기간 · 직전 기간의 KST 날짜별 {views, engagement, net_followers, extra}와 채널 전체 조회."""
    spec, offset = table["daily"], table["day_offset"]
    stream = data[spec["stream"]]
    cols = [spec["views"], spec["extra"]] + spec["engagement"] + spec["followers"]
    days = by_day(stream["rows"], table["streams"][spec["stream"]]["date"], offset, cols)
    ad = table["ad_traffic"]
    ad_days = {}
    if ad:
        rows = [r for r in data[ad["stream"]]["rows"] if r.get(ad["column"]) == ad["value"]]
        ad_days = by_day(rows, table["streams"][ad["stream"]]["date"], offset, list(ad["subtract"].values()))
    out, channel_views = {}, {}
    for d in dates(previous(start, end)[0], end):
        row = days.get(d)
        if row is None:
            out[d] = {"views": None, "engagement": None, "net_followers": None, "extra": None}
            continue
        channel_views[d] = row[spec["views"]]
        own = {"views": row[spec["views"]], "extra": row[spec["extra"]]}
        for key, col in (ad["subtract"].items() if ad else ()):
            if own[key] is not None:      # 그날 광고 유입 행이 없으면 광고 유입 값 0
                own[key] = max(0, own[key] - ((ad_days.get(d) or {}).get(col) or 0))
        out[d] = {"views": whole(own["views"]), "engagement": whole(present_sum([row[c] for c in spec["engagement"]])),
                  "net_followers": whole(net([row[c] for c in spec["followers"]])), "extra": whole(own["extra"])}
    return out, channel_views


def no_data_message(table, data, values, start, end):
    stream, label = data[table["daily"]["stream"]], table["label"]
    if not stream["columns"]:
        return (f"{label}가 연결되지 않았거나 아직 수집된 적이 없습니다({table['daily']['stream']} 응답에 열이 없음). "
                "매체 연결을 확인해 주세요.")
    seen = [d for d, v in values.items() if any(x is not None for x in v.values())]
    prev_start = previous(start, end)[0]
    if seen:
        return (f"요청 기간 {start}~{end}에는 {label} 데이터가 없습니다. 조회한 범위({prev_start}~{end})에서 "
                f"데이터가 있는 가장 최근 날짜는 {max(seen)}입니다. 다른 기간을 정해 주세요.")
    return (f"조회한 범위 {prev_start}~{end}(직전 기간 + 요청 기간) 전체에 {label} 데이터가 없습니다. "
            "데이터가 이 범위 밖에 있을 수 있습니다. 다른 기간을 정해 주세요.")


def ad_costs(table, body):
    """광고 응답 → {KST 날짜 문자열: 광고비} 또는 None(광고 없음: 거절 · 광고비 지표 없음 · source 행 없음)."""
    if not isinstance(body, dict) or not isinstance(body.get("rows"), list):
        return None
    lowered = {str(m).lower(): m for m in body.get("metrics") or []}
    cost = next((lowered[c.lower()] for c in COST_NAMES if c.lower() in lowered), None)
    rows = [r for r in body["rows"] if r.get("source") == table["ad"]["source"]]
    if cost is None or not rows:
        return None
    out = {}
    for r in rows:
        v, day = num(r, cost), str(r.get("date"))[:10]
        if v is not None:
            out[day] = out.get(day, 0) + v
    return out


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def audience(table, data, channel_views, start, end):
    spec = table["audience"]
    stream = table["streams"][spec["stream"]]
    out = {"basis": spec["basis"], "title": spec["title"], "as_of": None, "days_with_data": None, "age": [], "gender": []}
    rows = data[spec["stream"]]["rows"]
    if "dimension" in spec:      # 차원 · 항목 · 비율 행(수집한 날의 상태)
        rows = [r for r in rows if start <= to_kst(r[stream["date"]], table["day_offset"]) <= end]
        last, rows = newest(rows, stream["date"])
        if last is None:
            return out
        out["as_of"] = to_kst(last, table["day_offset"]).isoformat()
        # shortcut: 키 철자와 비율 단위(0~1 또는 0~100)는 dev 계정에 행이 없어 확인하지 못했다. 실제 계정 응답으로 확인할 것.
        for dim in ("age", "gender"):
            got = {}
            for r in rows:
                if str(r.get(spec["dimension"])).lower() != dim or num(r, spec["pct"]) is None:
                    continue
                key = str(r.get(spec["key"]))
                label = spec["gender_labels"].get(key.lower(), "기타") if dim == "gender" else key
                got[label] = got.get(label, 0) + num(r, spec["pct"])
            scale = 100 if got and sum(got.values()) <= 1.5 else 1
            order = ["여성", "남성", "기타"] if dim == "gender" else sorted(got)
            out[dim] = [{"label": k, "pct": round1(got[k] * scale)} for k in order if k in got]
        return out
    per_day = {}                 # 연령 × 성별 비율 행(그날의 값): 날마다 연령은 성별을, 성별은 연령을 더한다
    for r in rows:
        d, p = to_kst(r[stream["date"]], table["day_offset"]), num(r, spec["pct"])
        if p is None or not start <= d <= end:
            continue
        day = per_day.setdefault(d, {"age": {}, "gender": {}})
        for dim in ("age", "gender"):
            raw = r.get(spec[dim])
            if raw is None:
                continue
            label = spec[dim + "_labels"].get(raw, raw)
            day[dim][label] = day[dim].get(label, 0) + p
    used = [d for d in per_day if channel_views.get(d)]
    weight = sum(channel_views[d] for d in used)
    if not weight:
        return out
    out["days_with_data"] = len(used)
    for dim in ("age", "gender"):
        labels = list(spec[dim + "_labels"].values())
        labels += sorted({k for d in used for k in per_day[d][dim]} - set(labels))
        out[dim] = [{"label": k, "pct": round1(sum(channel_views[d] * per_day[d][dim].get(k, 0) for d in used) / weight)}
                    for k in labels if any(k in per_day[d][dim] for d in used)]
    return out


def latest_by_id(rows, id_col, date_col):
    """→ {ID: 그 ID의 가장 최근 수집 행}."""
    out = {}
    for r in rows:
        key = str(r.get(id_col))
        if key not in out or str(r[date_col]) > str(out[key][date_col]):
            out[key] = r
    return out


def posts(table, data, start, end):
    spec = table["posts"]
    val, info = spec["values"], spec["info"]
    v_stream, i_stream = table["streams"][val["stream"]], table["streams"][info["stream"]]
    offset = table["day_offset"]
    info_rows = latest_by_id(data[info["stream"]]["rows"], info["id"], i_stream["date"])
    period = v_stream["kind"] == "daily"
    rows = [r for r in data[val["stream"]]["rows"] if start <= to_kst(r[v_stream["date"]], offset) <= end]
    values = {}
    if period:                   # 기간 안 일별 값의 합. 시청 비율은 그날 조회수로 가중 평균
        for r in rows:
            cur = values.setdefault(str(r.get(val["id"])), {"views": 0, "eng": [], "fol": [], "rate_w": 0, "rate_v": 0})
            views = num(r, val["views"]) or 0
            cur["views"] += views
            cur["eng"] += [num(r, c) for c in val["engagement"]]
            cur["fol"].append(net([num(r, c) for c in val["followers"]]))
            rate = num(r, val["rate"])
            if rate is not None and views:
                cur["rate_w"] += rate * views
                cur["rate_v"] += views
        # 끝 날짜 뒤에 게시된 것은 아래 반복에서 뺀다
        ids = set(values) | {k for k, r in info_rows.items() if published_kst(r.get(info["published"]))}
    else:                        # latest_per_id: 게시물마다 기간 안 마지막 수집 행의 누적값
        values = latest_by_id(rows, val["id"], v_stream["date"])
        ids = set(values)
    out = []
    for key in ids:
        meta = info_rows.get(key) or {}
        published = published_kst(meta.get(info["published"]))
        if published and published > end:
            continue
        days_since = (end - published).days + 1 if published else None
        if period:
            cur = values.get(key) or {"views": 0, "eng": [], "fol": [], "rate_w": 0, "rate_v": 0}
            views, engagement = cur["views"], present_sum(cur["eng"])
            followers = None if not cur["fol"] or None in cur["fol"] else sum(cur["fol"])
            rate = cur["rate_w"] / cur["rate_v"] if cur["rate_v"] else None
            watch_seconds = None
            span = (end - max(published, start)).days + 1 if published else (end - start).days + 1
        else:
            r = values[key]
            views, engagement = num(r, val["views"]), present_sum([num(r, c) for c in val["engagement"]])
            followers = net([num(r, c) for c in val["followers"]])
            rate = num(r, val["rate"])
            rate = rate * spec.get("rate_scale", 1) if rate is not None else None
            watch_seconds = num(r, val.get("watch_seconds"))
            span = days_since
        engagement_rate = engagement / views * 100 if views and engagement is not None else None
        if spec.get("no_watch_media_type") and meta.get(info.get("media_type")) == spec["no_watch_media_type"]:
            rate = watch_seconds = None
        is_ad = meta.get(info.get("is_ad")) if info.get("is_ad") else None
        row = {
            "id": key, "title": short_title(meta.get(info["title"]) or key),
            "published": published.isoformat() if published else None, "days_since": days_since,
            "privacy": spec.get("privacy_labels", {}).get(meta.get(info.get("privacy")), meta.get(info.get("privacy"))),
            "duration": seconds(meta.get(info["duration"])), "views": views,
            "daily_views": round1(views / span) if views is not None and span else None,
            "engagement_rate": round1(engagement_rate), "watch_rate": round1(rate), "watch_seconds": watch_seconds,
            "followers_per_thousand": round1(followers / views * 1000) if views and followers is not None else None,
            "is_ad": bool(is_ad) if is_ad in (True, False) else None}
        for c in spec["columns"]:
            if c["format"] == "seconds":
                row[c["key"]] = round1(row[c["key"]])
        for k in spec.get("zero_is_missing", ()):
            if views and row[k] == 0:    # 조회가 있는데 0이면 값 없음
                row[k] = None
        out.append(row)
    # 조회수 내림차순, 같으면 게시가 늦은 것, 그다음 ID 오름차순(안정 정렬을 뒤 기준부터)
    out.sort(key=lambda p: p["id"])
    out.sort(key=lambda p: p["published"] or "", reverse=True)
    out.sort(key=lambda p: p["views"] or 0, reverse=True)
    keys = ["id"] + [c["key"] for c in spec["columns"]]
    return {"title": spec["title"], "basis": "period" if period else "cumulative", "columns": spec["columns"],
            "rows": [{k: p.get(k) for k in keys} for p in out[:5]]}


def citable(facts):
    nums = [facts["range"]["days"], facts["ad"]["on_days"], facts["ad"]["off_days"], facts["audience"]["days_with_data"]]
    for t in facts["totals"].values():
        nums += [t["value"], t["previous"], t["change_pct"], t["days"], t["previous_days"]]
        nums.append(abs(t["change_pct"]) if t["change_pct"] is not None else None)
    for key, c in (facts["ad_compare"] or {}).items():
        if key == "max_cost_day":
            nums += [c["ad_cost"], c["views"]] if c else []
        else:
            nums += [c["on_avg"], c["off_avg"], c["diff_pct"], abs(c["diff_pct"]) if c["diff_pct"] is not None else None]
    ages = [a["pct"] for a in facts["audience"]["age"]]
    nums += ages + [round1(a + b) for a, b in zip(ages, ages[1:])] + [g["pct"] for g in facts["audience"]["gender"]]
    for row in facts["posts"]["rows"]:
        nums += [v for k, v in row.items() if k != "id"]
    for d in facts["daily"]:
        nums += [d["ad_cost"]] + list(d["values"].values())
    return sorted({n for n in nums if isinstance(n, (int, float)) and not isinstance(n, bool)})


def build_facts(brand, media, start, end, data):
    """gather()가 모은 응답 → facts. 요청 기간에 일별 스트림 행이 없으면 ValueError(사용자에게 보일 이유)."""
    table = MEDIA[media]
    prev_start, prev_end = previous(start, end)
    values, channel_views = daily_values(table, data, start, end)
    current = dates(start, end)
    if all(all(v is None for v in values[d].values()) for d in current):
        raise ValueError(no_data_message(table, data, values, start, end))
    costs = ad_costs(table, data.get("ad"))
    daily = []
    for d in current:
        cost = None if costs is None else costs.get(d.isoformat(), 0)
        daily.append({"date": d.isoformat(), "values": values[d], "ad_cost": cost,
                      "ad_on": None if cost is None else cost > 0})
    hidden = [m["key"] for m in table["metrics"] if all(x["values"][m["key"]] is None for x in daily)]
    totals = {}
    for key in ("views", "engagement", "net_followers"):
        now = [values[d][key] for d in current if values[d][key] is not None]
        before = [values[d][key] for d in dates(prev_start, prev_end) if values[d][key] is not None]
        value, prev = (sum(now) if now else None), (sum(before) if before else None)
        change = round1((value / prev - 1) * 100) if len(now) == len(before) and prev and prev > 0 else None
        totals[key] = {"value": value, "previous": prev, "change_pct": change, "days": len(now),
                       "previous_days": len(before)}
    on = [x for x in daily if x["ad_on"]]
    off = [x for x in daily if x["ad_on"] is False]
    ad = {"status": "none" if costs is None else "present", "label": table["ad"]["label"],
          "on_days": None if costs is None else len(on), "off_days": None if costs is None else len(off)}
    compare = None
    if costs is not None:
        compare = {}
        for m in table["metrics"]:
            on_avg = mean([x["values"][m["key"]] for x in on])
            off_avg = mean([x["values"][m["key"]] for x in off])
            compare[m["key"]] = {"on_avg": round1(on_avg), "off_avg": round1(off_avg),
                                 "diff_pct": round1((on_avg / off_avg - 1) * 100)
                                 if on_avg is not None and off_avg and off_avg > 0 else None}
        top = max(on, key=lambda x: x["ad_cost"], default=None)    # 같으면 이른 날
        compare["max_cost_day"] = top and {"date": top["date"], "ad_cost": top["ad_cost"], "views": top["values"]["views"]}
    present = [v for x in daily for v in x["values"].values() if v is not None]
    all_zero = bool(present) and all(v == 0 for v in present)
    aud = audience(table, data, channel_views, start, end)
    post = posts(table, data, start, end)
    sections = {"daily": len(hidden) < len(table["metrics"]), "audience": bool(aud["age"] or aud["gender"]),
                "posts": bool(post["rows"])}
    facts = {
        "brand": brand, "media": media, "media_label": table["label"],
        "range": {"start": start.isoformat(), "end": end.isoformat(), "days": len(current)},
        "previous_range": {"start": prev_start.isoformat(), "end": prev_end.isoformat()},
        "notes": table["notes"], "section_sources": table["section_sources"], "ad": ad,
        "metrics": [m for m in table["metrics"] if m["key"] not in hidden], "hidden_metrics": hidden,
        "daily": daily, "totals": totals, "ad_compare": compare, "audience": aud, "posts": post,
        "sections": sections,
        "summary_slots": {"budget": not all_zero and bool(on) and bool(off),
                          "targeting": not all_zero and sections["audience"],
                          "creative": not all_zero and sections["posts"]},
        "all_zero": all_zero,
    }
    facts["citable_numbers"] = citable(facts)
    return facts
