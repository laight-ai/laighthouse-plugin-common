"""owned-media-report 스킬: 조회 계획(KST → 매체 날짜)과 저장된 응답 → facts 계산을 검사한다.

기대값은 아래 픽스처에서 손으로 계산한 값이다(주석에 계산을 적었다).
"""
import json
import os
import subprocess
import sys
from datetime import date, datetime

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "skills", "owned-media-report"))
sys.path.insert(0, os.path.join(SKILL, "assets"))
import owned_media_report as om  # noqa: E402

BRAND = "점검브랜드"


# ── 조회 계획 ─────────────────────────────────────────────────────────────
def args_by_stream(planned):
    return {c["args"].get("stream", c["tool"]): c["args"] for c in planned["calls"]}


def test_default_plan_shifts_youtube_streams_one_day_but_not_the_ad_window():
    today = date(2026, 11, 30)
    start, end = om.parse_range(None, today)
    planned = om.plan(BRAND, "youtube", start, end, today)
    assert planned["range"] == {"start": "2026-11-14", "end": "2026-11-27", "days": 14}
    calls = args_by_stream(planned)
    # 직전 기간 KST 10/31~11/13 + 요청 기간 → 매체 날짜는 하루씩 앞
    assert (calls["channel_daily"]["start_date"], calls["channel_daily"]["end_date"]) == ("2026-10-30", "2026-11-26")
    assert (calls["video_daily"]["start_date"], calls["video_daily"]["end_date"]) == ("2026-11-13", "2026-11-26")
    assert (calls["videos"]["start_date"], calls["videos"]["end_date"]) == ("2026-11-24", "2026-11-30")
    assert calls["get_ad_performance"] == {"brand_name": BRAND, "start_date": "2026-11-14", "end_date": "2026-11-27",
                                           "time_grain": "day", "group_by": ["source"]}
    assert all(c["args"]["offset"] == 0 and c["args"]["limit"] == 500
               for c in planned["calls"] if c["tool"] == "get_owned_media_raw")
    # 매체 날짜가 KST와 같은 매체는 옮기지 않는다
    tiktok = args_by_stream(om.plan(BRAND, "tiktok", start, end, today))
    assert (tiktok["account_daily"]["start_date"], tiktok["account_daily"]["end_date"]) == ("2026-10-31", "2026-11-27")


def test_range_rules():
    today = date(2026, 11, 30)
    assert om.parse_range("2026-08-28~2026-11-27", today)[0] == date(2026, 8, 28)    # 92일
    with pytest.raises(ValueError, match="늦다"):
        om.parse_range("2026-11-27~2026-11-20", today)
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        om.parse_range("2026/11/20~2026/11/27", today)
    with pytest.raises(ValueError, match="92일"):
        om.parse_range("2026-08-27~2026-11-27", today)
    with pytest.raises(ValueError, match="3일 전"):
        om.parse_range("2026-11-20~2026-11-28", today)


def run(tmp, *args):
    env = {**os.environ, "TMPDIR": tmp, "HOME": tmp}
    return subprocess.run([sys.executable, "-I", "-S", "assets/prepare.py", *args], cwd=SKILL, env=env,
                          capture_output=True, text=True, timeout=60)


def test_cli_without_saved_responses_asks_for_every_planned_call(tmp_path):
    p = run(str(tmp_path), "--brand", BRAND, "--media", "youtube", "--range", "2026-01-01~2026-01-05",
            "--today", "2026-03-01")
    assert p.returncode == 0, p.stderr
    missing = json.loads(p.stdout)["missing"]
    # 광고 호출은 응답이 없어도 missing이 아니다(광고 없음)
    assert {c["tool"] for c in missing} == {"get_owned_media_raw"}
    assert [(c["args"]["stream"], c["args"]["start_date"], c["args"]["end_date"]) for c in missing] == [
        ("channel_daily", "2025-12-26", "2026-01-04"), ("traffic_source_daily", "2025-12-26", "2026-01-04"),
        ("demographics_daily", "2025-12-31", "2026-01-04"), ("video_daily", "2025-12-31", "2026-01-04"),
        ("videos", "2026-02-23", "2026-03-01")]
    late = run(str(tmp_path), "plan", "--brand", BRAND, "--media", "tiktok", "--range", "2026-11-20~2026-11-28",
               "--today", "2026-11-30")
    assert late.returncode == 2 and "3일 전" in late.stderr and late.stdout == ""


# ── 저장된 응답 고르기 ────────────────────────────────────────────────────
def save(root, n, tool, tool_input, response, saved_at=1e9):
    folder = os.path.join(root, "s1")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{n:03d}_{tool}.json"), "w", encoding="utf-8") as f:
        json.dump({"tool_name": f"mcp__laighthouse__{tool}", "tool_input": tool_input, "saved_at": saved_at + n,
                   "response": response if isinstance(response, str) else json.dumps(response)}, f)


def raw_body(args, rows, truncated=False, next_offset=None, columns=("date",)):
    return {"source": "elt", "brand_name": BRAND, "media": args["media"], "stream": args["stream"],
            "start_date": args["start_date"], "end_date": args["end_date"], "columns": list(columns),
            "rows": rows, "truncated": truncated, "next_offset": next_offset}


@pytest.fixture
def tiktok_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(om.sr, "ROOT", str(tmp_path))
    monkeypatch.setattr(om.sr.time, "time", lambda: 1e9 + 100)
    return str(tmp_path), om.plan(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), date(2026, 11, 30))["calls"]


def test_gather_pages_daily_streams_and_detects_missing_and_overwritten(tiktok_calls):
    root, calls = tiktok_calls
    account, audience, videos, ad = calls
    first = dict(account["args"])
    del first["offset"]                      # offset 생략 = 0쪽
    save(root, 1, "get_owned_media_raw", first, raw_body(account["args"], [{"date": "2026-11-11"}], True, 500))
    # audience_daily 파일이 videos 응답으로 덮였다 → missing
    save(root, 2, "get_owned_media_raw", audience["args"], raw_body(videos["args"], []))
    save(root, 3, "get_owned_media_raw", videos["args"], raw_body(videos["args"], [], truncated=True, next_offset=500))
    save(root, 4, "get_ad_performance", ad["args"], "Error: tool is not enabled for this brand")
    recs = om.sr.load_records(BRAND)
    assert om.gather(recs, "tiktok", calls) == {"missing": [audience]}
    save(root, 5, "get_owned_media_raw", audience["args"], raw_body(audience["args"], [], True, 500))
    recs = om.sr.load_records(BRAND)
    # 일별 스트림과 게시물별 누적(videos)은 이어 받는다. 마지막 수집일만 쓰는 audience_daily는 이어 받지 않는다
    page2 = {"tool": "get_owned_media_raw", "args": {**account["args"], "offset": 500}}
    videos2 = {"tool": "get_owned_media_raw", "args": {**videos["args"], "offset": 500}}
    assert om.gather(recs, "tiktok", calls) == {"next_calls": [page2, videos2]}
    save(root, 6, "get_owned_media_raw", page2["args"], raw_body(account["args"], [{"date": "2026-11-10"}]))
    save(root, 7, "get_owned_media_raw", videos2["args"], raw_body(videos["args"], [{"date": "2026-11-10"}]))
    data = om.gather(om.sr.load_records(BRAND), "tiktok", calls)
    assert data["account_daily"]["rows"] == [{"date": "2026-11-11"}, {"date": "2026-11-10"}]
    assert data["videos"]["rows"] == [{"date": "2026-11-10"}]
    assert data["ad"] is None                # 거절된 광고 호출은 실패가 아니라 광고 없음


def test_gather_reports_unusable_responses_as_errors(tiktok_calls):
    root, calls = tiktok_calls
    account, audience, videos, _ = calls
    save(root, 1, "get_owned_media_raw", account["args"], "Error: Unknown brand")
    save(root, 2, "get_owned_media_raw", audience["args"], raw_body(audience["args"], []))
    save(root, 3, "get_owned_media_raw", videos["args"], raw_body(videos["args"], [], truncated=True))
    assert om.gather(om.sr.load_records(BRAND), "tiktok", calls) == {"errors": [
        {"call": account, "response": "Error: Unknown brand"},
        {"call": videos, "response": "truncated인데 next_offset이 없다"}]}


def test_gather_stops_after_ten_pages(tiktok_calls):
    root, calls = tiktok_calls
    for n in range(10):
        args = {**calls[0]["args"], "offset": n * 500}
        save(root, n + 1, "get_owned_media_raw", args, raw_body(args, [{"date": "2026-11-11"}], True, (n + 1) * 500))
    with pytest.raises(ValueError, match="기간을 줄여"):
        om.gather(om.sr.load_records(BRAND), "tiktok", calls)
    # 열 번째 쪽에서 끝나면 열 쪽을 모두 모은다
    last = {**calls[0]["args"], "offset": 9 * 500}
    save(root, 11, "get_owned_media_raw", last, raw_body(last, [{"date": "2026-11-11"}]))
    other = [(n, c) for n, c in enumerate(calls[1:3], 12)]
    for n, c in other:
        save(root, n, "get_owned_media_raw", c["args"], raw_body(c["args"], []))
    assert len(om.gather(om.sr.load_records(BRAND), "tiktok", calls)["account_daily"]["rows"]) == 10


# ── facts: YouTube ───────────────────────────────────────────────────────
def channel(day, views, likes=0, comments=0, shares=0, gained=0, lost=0):
    return {"day": day, "channel": "c", "views": views, "likes": likes, "comments": comments, "shares": shares,
            "subscribersGained": gained, "subscribersLost": lost}


def youtube_data():
    """KST 11/10~11/12(매체 날짜 11/9~11/11), 직전 기간 KST 11/7~11/9(매체 날짜 11/6~11/8).
    시청 시간 열은 이 계정 등급에 없다."""
    cols = ["day", "channel", "views", "likes", "comments", "shares", "subscribersGained", "subscribersLost"]
    video_cols = ["day", "video", "views", "likes", "comments", "shares", "subscribersGained", "subscribersLost",
                  "averageViewPercentage"]

    def video(day, vid, views, avp, likes=0, gained=0):
        return {"day": day, "video": vid, "views": views, "likes": likes, "comments": 0, "shares": 0,
                "subscribersGained": gained, "subscribersLost": 0, "averageViewPercentage": avp}

    def info(day, vid, title, published, duration="PT2M2S", privacy="public"):
        return {"day": day, "video": vid, "title": title, "publishedAt": published, "duration": duration,
                "privacyStatus": privacy}
    return {
        "channel_daily": {"columns": cols, "rows": [
            channel("2026-11-06", 100), channel("2026-11-07", 100), channel("2026-11-08", 100),
            channel("2026-11-09", 200, likes=10, comments=2, gained=5, lost=1),
            channel("2026-11-10", 600)]},          # 11/11 매체 날짜(KST 11/12) 행 없음
        "traffic_source_daily": {"columns": ["day", "insightTrafficSourceType", "views"], "rows": [
            {"day": "2026-11-09", "insightTrafficSourceType": "ADVERTISING", "views": 50},
            {"day": "2026-11-09", "insightTrafficSourceType": "YT_SEARCH", "views": 100},
            {"day": "2026-11-06", "insightTrafficSourceType": "ADVERTISING", "views": 10}]},
        "demographics_daily": {"columns": ["day", "ageGroup", "gender", "viewerPercentage"], "rows": [
            {"day": "2026-11-09", "ageGroup": "age18-24", "gender": "female", "viewerPercentage": 60},
            {"day": "2026-11-09", "ageGroup": "age18-24", "gender": "male", "viewerPercentage": 20},
            {"day": "2026-11-09", "ageGroup": "age25-34", "gender": "female", "viewerPercentage": 20},
            {"day": "2026-11-10", "ageGroup": "age18-24", "gender": "female", "viewerPercentage": 20},
            {"day": "2026-11-10", "ageGroup": "age25-34", "gender": "male", "viewerPercentage": 80}]},
        "video_daily": {"columns": video_cols, "rows": [
            video("2026-11-09", "v1", 100, 40, likes=5, gained=1), video("2026-11-10", "v1", 300, 60, likes=1),
            video("2026-11-10", "v2", 400, 0), video("2026-11-10", "v3", 50, 30),
            video("2026-11-10", "vid-b", 10, 50), video("2026-11-10", "vid-a", 10, 50)]},
        "videos": {"columns": ["day", "video", "title", "publishedAt", "duration", "privacyStatus"], "rows": [
            info("2026-11-25", "v1", "새 제목", "2026-11-01T00:00:00Z"),
            info("2026-11-24", "v1", "옛 제목", "2026-11-01T00:00:00Z"),
            info("2026-11-25", "v2", "둘째", "2026-10-01T00:00:00Z", privacy="unlisted"),
            info("2026-11-25", "vid-a", "A", "2026-09-01T00:00:00Z"),
            info("2026-11-25", "vid-b", "B", "2026-09-01T00:00:00Z")]},
        "ad": {"dimensions": ["date", "source"], "metrics": ["노출", "광고비"], "rows": [
            {"date": "2026-11-10", "source": "google_ads", "광고비": 1000, "노출": 9},
            {"date": "2026-11-12", "source": "tiktok_ads", "광고비": 500, "노출": 9}]},
    }


def test_youtube_facts():
    f = om.build_facts(BRAND, "youtube", date(2026, 11, 10), date(2026, 11, 12), youtube_data())
    # 오가닉 조회 = 채널 조회 − ADVERTISING. KST 11/10 = 200 − 50, 11/11은 광고 유입 행이 없어 600 − 0. 11/12는 행 없음 → null
    assert [d["date"] for d in f["daily"]] == ["2026-11-10", "2026-11-11", "2026-11-12"]
    assert [d["values"] for d in f["daily"]] == [
        {"views": 150, "engagement": 12, "net_followers": 4, "extra": None},
        {"views": 0 + 600, "engagement": 0, "net_followers": 0, "extra": None},
        {"views": None, "engagement": None, "net_followers": None, "extra": None}]
    assert f["hidden_metrics"] == ["extra"] and [m["key"] for m in f["metrics"]] == ["views", "engagement", "net_followers"]
    # 직전 기간 90 + 100 + 100 = 290(3일) vs 750(2일) → 값 있는 날 수가 달라 증감률 없음
    assert f["totals"]["views"] == {"value": 750, "previous": 290, "change_pct": None, "days": 2, "previous_days": 3}
    # 광고는 KST 그대로: KST 11/10 광고비가 같은 KST 날(매체 날짜 11/9)의 조회와 짝이 된다. tiktok_ads 행은 무시
    assert f["ad"] == {"status": "present", "label": "Google 광고비(전체)", "on_days": 1, "off_days": 2}
    assert [(d["ad_cost"], d["ad_on"]) for d in f["daily"]] == [(1000, True), (0, False), (0, False)]
    assert f["ad_compare"]["max_cost_day"] == {"date": "2026-11-10", "ad_cost": 1000, "views": 150}
    # 미집행일 조회 평균 = 600(값 없는 11/12 제외)
    assert f["ad_compare"]["views"] == {"on_avg": 150.0, "off_avg": 600.0, "diff_pct": -75.0}
    # 시청자 구성: 그날 채널 조회(200, 600) 가중. 18-24 = (200×80 + 600×20) / 800 = 35 (단순 평균이면 50)
    assert f["audience"]["age"] == [{"label": "18-24", "pct": 35.0}, {"label": "25-34", "pct": 65.0}]
    assert f["audience"]["gender"] == [{"label": "여성", "pct": 35.0}, {"label": "남성", "pct": 65.0}]
    assert f["audience"]["days_with_data"] == 2 and f["audience"]["as_of"] is None
    rows = f["posts"]["rows"]
    # 조회 동률(400)은 게시가 늦은 v1 먼저, 10 동률·같은 게시일은 ID 오름차순
    assert [r["id"] for r in rows] == ["v1", "v2", "v3", "vid-a", "vid-b"]
    v1, v2, v3 = rows[:3]
    # v1: 시청 비율 (100×40 + 300×60) / 400 = 55 (단순 평균이면 50), 참여 6/400 = 1.5%, 구독 1/400×1000 = 2.5
    # 기간 전체(3일) 게시 → 일평균 400/3 = 133.3, 게시 후 11/1~11/12 = 12일
    assert v1 == {"id": "v1", "title": "새 제목", "privacy": "공개", "duration": 122, "published": "2026-11-01",
                  "days_since": 12, "views": 400, "daily_views": 133.3, "engagement_rate": 1.5, "watch_rate": 55.0,
                  "followers_per_thousand": 2.5}
    # 조회가 있는데 시청 비율이 0이면 null. 참여율 0은 실제 0이라 0.0
    assert (v2["privacy"], v2["watch_rate"], v2["engagement_rate"]) == ("일부 공개", None, 0.0)
    # 영상 정보가 없으면 제목 자리에 ID, 나머지 정보는 null
    assert (v3["title"], v3["published"], v3["duration"], v3["days_since"], v3["daily_views"]) == ("v3", None, None, None, 16.7)
    assert f["summary_slots"] == {"budget": True, "targeting": True, "creative": True} and f["all_zero"] is False
    assert {150, 600, 750, 290, 1000, 35.0, 65.0, 100.0, 75.0, 55.0, 133.3} <= set(f["citable_numbers"])


# ── facts: TikTok ────────────────────────────────────────────────────────
def kst_unix(y, m, d, h=0, mi=0):
    return int(datetime(y, m, d, h, mi, tzinfo=om.KST).timestamp())


def account(day, views, likes=0):
    return {"date": day, "video_views": views, "profile_views": 3, "likes": likes, "comments": 0, "shares": 0,
            "daily_new_followers": 2, "daily_lost_followers": 1}


def post(day, item, views, rate, media_type="VIDEO", created=None, is_ad=False, **over):
    return {"date": day, "item_id": item, "caption": item.upper(), "create_time": created or kst_unix(2026, 11, 1),
            "is_ad": is_ad, "media_type": media_type, "video_duration": 15, "video_views": views, "likes": 50,
            "comments": 5, "shares": 5, "average_time_watched": 7.5, "full_video_watched_rate": rate,
            "new_followers": 3, **over}


def tiktok_data(current=(300, 100)):
    """KST = 매체 날짜. 요청 11/10~11/11, 직전 11/8~11/9."""
    account_cols = ["date", "video_views", "profile_views", "likes", "comments", "shares", "daily_new_followers",
                    "daily_lost_followers"]
    return {
        "account_daily": {"columns": account_cols, "rows": [
            account("2026-11-08", 100), account("2026-11-09", 100),
            account("2026-11-10", current[0]), account("2026-11-11", current[1])]},
        "audience_daily": {"columns": ["date", "dimension", "key", "percentage"], "rows": [
            {"date": "2026-11-10", "dimension": "age", "key": "18-24", "percentage": 0.9},
            {"date": "2026-11-11", "dimension": "age", "key": "25-34", "percentage": 0.3},
            {"date": "2026-11-11", "dimension": "age", "key": "18-24", "percentage": 0.6},
            {"date": "2026-11-11", "dimension": "gender", "key": "Female", "percentage": 0.7},
            {"date": "2026-11-11", "dimension": "gender", "key": "MALE", "percentage": 0.25},
            {"date": "2026-11-11", "dimension": "gender", "key": "other", "percentage": 0.05}]},
        "videos": {"columns": list(post("d", "p", 0, 0)), "rows": [
            post("2026-11-11", "p1", 1000, 0.0947, is_ad=True, average_time_watched=7.46),
            post("2026-11-10", "p1", 900, 0.5),
            post("2026-11-11", "p2", 500, 0.5, media_type="PHOTO"),
            post("2026-11-11", "p3", 200, 0, average_time_watched=0, likes=0, comments=0, shares=0, new_followers=0),
            # 앞 날에만 수집된 게시물도 그 게시물의 마지막 수집 행으로 표에 든다
            post("2026-11-10", "p5", 26605, 0.3),
            # UTC 11/11 15:30 = KST 11/12 00:30 → 끝 날짜 뒤 게시라 제외
            post("2026-11-11", "p4", 5000, 0.5, created=kst_unix(2026, 11, 12, 0, 30))]},
        "ad": {"dimensions": ["date", "source"], "metrics": ["cost"], "rows": [
            {"date": "2026-11-10", "source": "google_ads", "cost": 1000}]},
    }


def test_tiktok_facts():
    f = om.build_facts(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), tiktok_data())
    assert f["daily"][0]["values"] == {"views": 300, "engagement": 0, "net_followers": 1, "extra": 3}
    # 400 vs 200, 값 있는 날 2일씩 → +100%
    assert f["totals"]["views"] == {"value": 400, "previous": 200, "change_pct": 100.0, "days": 2, "previous_days": 2}
    # tiktok_ads 행이 없으면 광고 없음: 광고비 · 집행일 비교를 만들지 않는다
    assert f["ad"]["status"] == "none" and f["ad"]["on_days"] is None and f["ad_compare"] is None
    assert [(d["ad_cost"], d["ad_on"]) for d in f["daily"]] == [(None, None), (None, None)]
    assert f["summary_slots"]["budget"] is False
    # 팔로워 구성: 마지막 수집일(11/11)만, 0~1 → 0~100
    assert f["audience"]["as_of"] == "2026-11-11" and f["audience"]["days_with_data"] is None
    assert f["audience"]["age"] == [{"label": "18-24", "pct": 60.0}, {"label": "25-34", "pct": 30.0}]
    assert f["audience"]["gender"] == [{"label": "여성", "pct": 70.0}, {"label": "남성", "pct": 25.0},
                                       {"label": "기타", "pct": 5.0}]
    rows = {r["id"]: r for r in f["posts"]["rows"]}
    assert list(rows) == ["p5", "p1", "p2", "p3"] and f["posts"]["basis"] == "cumulative"
    assert rows["p5"]["views"] == 26605
    # p1: 마지막 수집 행(11/11) 누적값. 끝까지 본 비율 0.0947 → 9.5, 게시 후 11/1~11/11 = 11일 → 1000/11 = 90.9
    # 초 단위 값은 prepare가 소수 첫째 자리로: 평균 시청 7.46 → 7.5
    assert rows["p1"] == {"id": "p1", "title": "P1", "published": "2026-11-01", "days_since": 11, "views": 1000,
                          "daily_views": 90.9, "engagement_rate": 6.0, "watch_seconds": 7.5, "watch_rate": 9.5,
                          "followers_per_thousand": 3.0, "is_ad": True}
    assert (rows["p2"]["watch_rate"], rows["p2"]["watch_seconds"]) == (None, None)    # 사진 게시물
    # 조회가 있는데 시청 비율·평균 시청이 0이면 null. 참여율과 1천당 새 팔로워는 실제 0이라 0.0
    assert {k: rows["p3"][k] for k in ("watch_rate", "watch_seconds", "engagement_rate", "followers_per_thousand")} \
        == {"watch_rate": None, "watch_seconds": None, "engagement_rate": 0.0, "followers_per_thousand": 0.0}


def test_post_title_is_one_line_and_cut_at_40():
    long_caption = "가" * 30 + "\n" + "나" * 69   # 공백 하나로 합치면 100자
    data = tiktok_data()
    data["videos"]["rows"] = [post("2026-11-11", "p1", 1000, 0.5, caption=long_caption),
                              post("2026-11-11", "p2", 500, 0.5, caption="짧은 제목"),
                              post("2026-11-11", "p3", 400, 0.5, caption="다" * 40),
                              post("2026-11-11", "p4", 300, 0.5, caption="라" * 41)]
    f = om.build_facts(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), data)
    titles = {r["id"]: r["title"] for r in f["posts"]["rows"]}
    assert titles["p1"] == "가" * 30 + " " + "나" * 9 + "…" and titles["p2"] == "짧은 제목"
    assert titles["p3"] == "다" * 40 and titles["p4"] == "라" * 40 + "…"


def test_all_zero_period_turns_off_every_summary_line():
    data = tiktok_data(current=(0, 0))
    for r in data["account_daily"]["rows"][2:]:
        r.update(profile_views=0, daily_new_followers=0, daily_lost_followers=0)
    f = om.build_facts(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), data)
    assert f["all_zero"] is True and f["sections"]["daily"] is True
    assert f["summary_slots"] == {"budget": False, "targeting": False, "creative": False}


def test_period_without_daily_rows_is_refused_with_the_latest_day():
    data = tiktok_data()
    data["account_daily"]["rows"] = data["account_daily"]["rows"][:2]
    with pytest.raises(ValueError, match="가장 최근 날짜는 2026-11-09"):
        om.build_facts(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), data)
    data["account_daily"] = {"columns": [], "rows": []}
    with pytest.raises(ValueError, match="연결되지 않았거나"):
        om.build_facts(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), data)


def test_youtube_organic_values_never_go_below_zero_and_watch_time_is_organic():
    data = youtube_data()
    ch = data["channel_daily"]["rows"]
    ch[3].update(estimatedMinutesWatched=30)                       # 매체 11/9 = KST 11/10
    ch[4].update(estimatedMinutesWatched=40, subscribersLost=3)    # 매체 11/10 = KST 11/11, 구독자 순증 −3
    data["traffic_source_daily"]["rows"][0].update(views=250, estimatedMinutesWatched=12)   # 광고 유입이 채널보다 많다
    f = om.build_facts(BRAND, "youtube", date(2026, 11, 10), date(2026, 11, 12), data)
    # 조회 200 − 250 → 0(음수 금지). 시청 시간 30 − 12 = 18, 광고 유입 행이 없는 날은 40 그대로
    assert [d["values"]["views"] for d in f["daily"]] == [0, 600, None]
    assert [d["values"]["extra"] for d in f["daily"]] == [18, 40, None]
    assert f["metrics"][-1] == {"key": "extra", "label": "오가닉 시청 시간", "unit": "분"}
    # 미집행일 구독자 순증 평균이 −3(0 이하)이면 차이를 내지 않는다
    assert f["ad_compare"]["net_followers"] == {"on_avg": 4.0, "off_avg": -3.0, "diff_pct": None}


def test_change_is_null_when_previous_total_is_not_positive():
    data = tiktok_data()
    for r in data["account_daily"]["rows"][:2]:
        r["daily_lost_followers"] = 5        # 직전 기간 순증 2 − 5 = −3, 이틀
    f = om.build_facts(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), data)
    assert f["totals"]["net_followers"] == {"value": 2, "previous": -6, "change_pct": None, "days": 2,
                                            "previous_days": 2}


def test_citable_numbers_include_day_counts():
    f = om.build_facts(BRAND, "youtube", date(2026, 11, 10), date(2026, 11, 12), youtube_data())
    f["totals"]["views"].update(days=17, previous_days=19)
    f["audience"]["days_with_data"] = 23
    assert {17, 19, 23} <= set(om.citable(f))


def test_no_rows_in_whole_window_says_data_may_be_outside_it():
    data = tiktok_data()
    data["account_daily"]["rows"] = [account("2026-11-01", 100)]    # 조회 범위 11/8~11/11 밖
    with pytest.raises(ValueError, match="2026-11-08~2026-11-11.*전체에 TikTok 데이터가 없습니다.*범위 밖"):
        om.build_facts(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), data)


def save_tiktok(root, calls, data, saved_at=1e9):
    """tiktok_data()의 스트림 행을 plan의 raw 호출마다 저장한다(광고 호출은 저장하지 않는다)."""
    for n, call in enumerate(c for c in calls if c["tool"] == "get_owned_media_raw"):
        stream = data[call["args"]["stream"]]
        save(root, n + 1, call["tool"], call["args"],
             raw_body(call["args"], stream["rows"], columns=stream["columns"]), saved_at)


def test_rows_with_missing_or_bad_date_are_skipped(tiktok_calls):
    root, calls = tiktok_calls
    data = tiktok_data()
    for stream in ("account_daily", "audience_daily", "videos"):
        data[stream]["rows"] += [{"video_views": 9999}, {"date": None, "video_views": 9999},
                                 {"date": "어제", "video_views": 9999}]
    save_tiktok(root, calls, data)
    f = om.build_facts(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11),
                       om.gather(om.sr.load_records(BRAND), "tiktok", calls))
    assert f["totals"]["views"]["value"] == 400
    assert [r["id"] for r in f["posts"]["rows"]] == ["p5", "p1", "p2", "p3"]
    assert f["audience"]["age"] == [{"label": "18-24", "pct": 60.0}, {"label": "25-34", "pct": 30.0}]


def test_cli_end_to_end_from_saved_responses_to_html(tmp_path):
    import time
    root = tmp_path / "laighthouse_mcp_responses"
    calls = om.plan(BRAND, "tiktok", date(2026, 11, 10), date(2026, 11, 11), date(2026, 11, 30))["calls"]
    save_tiktok(str(root), calls, tiktok_data(), saved_at=time.time())
    p = run(str(tmp_path), "--brand", BRAND, "--media", "tiktok", "--range", "2026-11-10~2026-11-11",
            "--today", "2026-11-30")
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["facts"]["totals"]["views"]["value"] == 400 and os.path.isfile(out["json"])
    assert out["facts"]["ad"]["status"] == "none"      # 광고 응답을 저장하지 않았다
    html = tmp_path / "r.html"
    b = subprocess.run([sys.executable, "-I", "-S", "assets/build_report.py", "--json", out["json"], "--out", str(html)],
                       cwd=SKILL, input=json.dumps({"budget": None, "targeting": None, "creative": None}),
                       capture_output=True, text=True, timeout=60)
    assert b.returncode == 0, b.stderr
    assert json.loads(b.stdout) == {"out": str(html), "unmatched_numbers": []}
    assert f"{BRAND} TikTok 자사 매체 리포트" in html.read_text(encoding="utf-8")
