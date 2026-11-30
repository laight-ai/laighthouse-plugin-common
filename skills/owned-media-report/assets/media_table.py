"""매체 정의표 — 매체마다 다른 것은 여기에만 둔다.

스트림 종류:
- "daily"    그날의 값(일별 지표). truncated면 이어 받는다.
- "snapshot" 수집한 날의 상태. 첫 쪽만 읽고 이어 받지 않는다. 구성은 가장 최근 수집일, 게시물 정보는 ID별 최근 행을 쓴다.
- "latest_per_id" 수집한 날의 항목별 누적 상태. 항목(posts.values.id)마다 조회 창 안 마지막 수집 행을 쓴다. 이어 받는다.
스트림 조회 창: "with_previous"(직전 기간 + 요청 기간), "current"(요청 기간), "recent_week"(오늘까지 7일).
열 이름은 응답의 열 이름과 완전히 같아야 한다. 응답에 없으면 값 없음이다.
"""

MEDIA = {
    "youtube": {
        "label": "YouTube",
        "day_offset": -1,   # KST D일 = 매체 날짜 D−1일(미국 태평양 시간)
        "streams": {
            "channel_daily": {"date": "day", "kind": "daily", "window": "with_previous"},
            "traffic_source_daily": {"date": "day", "kind": "daily", "window": "with_previous"},
            "demographics_daily": {"date": "day", "kind": "daily", "window": "current"},
            "video_daily": {"date": "day", "kind": "daily", "window": "current"},
            "videos": {"date": "day", "kind": "snapshot", "window": "recent_week"},
        },
        "daily": {"stream": "channel_daily", "views": "views", "engagement": ["likes", "comments", "shares"],
                  "followers": ["subscribersGained", "subscribersLost"], "extra": "estimatedMinutesWatched"},
        # 오가닉 = 채널 값 − 광고 유입 행의 값(0 아래로 내려가지 않는다). 키: daily 지표 → 광고 유입 행의 열
        "ad_traffic": {"stream": "traffic_source_daily", "column": "insightTrafficSourceType", "value": "ADVERTISING",
                       "subtract": {"views": "views", "extra": "estimatedMinutesWatched"}},
        "metrics": [{"key": "views", "label": "오가닉 조회", "unit": "회"},
                    {"key": "engagement", "label": "참여", "unit": "회"},
                    {"key": "net_followers", "label": "구독자 순증", "unit": "명"},
                    {"key": "extra", "label": "오가닉 시청 시간", "unit": "분"}],
        "audience": {"stream": "demographics_daily", "basis": "viewers", "title": "시청자 구성 — 연령 · 성별",
                     "age": "ageGroup", "gender": "gender", "pct": "viewerPercentage",
                     "age_labels": {"age13-17": "13-17", "age18-24": "18-24", "age25-34": "25-34",
                                    "age35-44": "35-44", "age45-54": "45-54", "age55-64": "55-64", "age65-": "65+"},
                     "gender_labels": {"female": "여성", "male": "남성", "user_specified": "기타"}},
        "posts": {
            "title": "영상별 성과 — 광고 소재 후보",
            "values": {"stream": "video_daily", "id": "video", "views": "views",
                       "engagement": ["likes", "comments", "shares"],
                       "followers": ["subscribersGained", "subscribersLost"], "rate": "averageViewPercentage"},
            "info": {"stream": "videos", "id": "video", "title": "title", "published": "publishedAt",
                     "duration": "duration", "privacy": "privacyStatus"},
            "privacy_labels": {"public": "공개", "unlisted": "일부 공개", "private": "비공개"},
            "zero_is_missing": ["watch_rate"],    # 조회가 있는데 0이면 값 없음으로 보는 열
            "columns": [{"key": "title", "label": "영상", "format": "text", "highlight": False},
                        {"key": "privacy", "label": "공개 상태", "format": "text", "highlight": False},
                        {"key": "duration", "label": "길이", "format": "seconds", "highlight": False},
                        {"key": "published", "label": "게시일", "format": "date", "highlight": False},
                        {"key": "days_since", "label": "게시 후", "format": "days", "highlight": False},
                        {"key": "views", "label": "기간 조회수", "format": "int", "highlight": True},
                        {"key": "daily_views", "label": "일평균 조회", "format": "decimal", "highlight": True},
                        {"key": "engagement_rate", "label": "참여율", "format": "pct", "highlight": True},
                        {"key": "watch_rate", "label": "평균 시청 비율", "format": "pct", "highlight": True},
                        {"key": "followers_per_thousand", "label": "조회 1천당 구독", "format": "decimal",
                         "highlight": True}],
        },
        "ad": {"source": "google_ads", "label": "Google 광고비(전체)"},
        "notes": ["YouTube 날짜는 미국 태평양 시간 기준이라 한국 날짜와 하루 경계가 17시간(서머타임 16시간) 어긋납니다.",
                  "오가닉 조회 = 채널 전체 조회 − 광고 유입 조회, 오가닉 시청 시간 = 채널 전체 시청 시간 − 광고 유입 시청 시간입니다. 광고비 선은 Google 광고 전체입니다.",
                  "참여(좋아요·댓글·공유)와 구독자 순증에는 광고로 생긴 몫이 섞여 있습니다.",
                  "조회가 적은 날은 YouTube가 연령·성별 값을 비워 보냅니다. 값이 있는 날만 그날 조회수로 가중 평균합니다.",
                  "참여율 = (좋아요 + 댓글 + 공유) ÷ 조회수. 일평균 조회 = 기간 조회수 ÷ 기간 안 게시 일수."],
        "section_sources": {"daily": "channel_daily(조회·좋아요·댓글·공유·구독자·시청 시간), traffic_source_daily(광고 유입 조회·시청 시간)",
                            "audience": "demographics_daily(연령·성별 시청 비율), channel_daily(가중치 조회수)",
                            "posts": "video_daily(영상별 일별 값), videos(제목·게시일·길이·공개 상태)"},
    },
    "tiktok": {
        "label": "TikTok",
        "day_offset": 0,    # KST D일 = 매체 날짜 D일(UTC)
        "streams": {
            "account_daily": {"date": "date", "kind": "daily", "window": "with_previous"},
            "audience_daily": {"date": "date", "kind": "snapshot", "window": "current"},
            "videos": {"date": "date", "kind": "latest_per_id", "window": "current"},
        },
        "daily": {"stream": "account_daily", "views": "video_views", "engagement": ["likes", "comments", "shares"],
                  "followers": ["daily_new_followers", "daily_lost_followers"], "extra": "profile_views"},
        "ad_traffic": None,
        "metrics": [{"key": "views", "label": "계정 조회(광고 포함)", "unit": "회"},
                    {"key": "engagement", "label": "참여", "unit": "회"},
                    {"key": "net_followers", "label": "팔로워 순증", "unit": "명"},
                    {"key": "extra", "label": "프로필 조회", "unit": "회"}],
        "audience": {"stream": "audience_daily", "basis": "followers", "title": "팔로워 구성 — 연령 · 성별",
                     "dimension": "dimension", "key": "key", "pct": "percentage",
                     "gender_labels": {"female": "여성", "male": "남성"}},
        "posts": {
            "title": "게시물 성과 — 광고 소재 후보",
            "values": {"stream": "videos", "id": "item_id", "views": "video_views",
                       "engagement": ["likes", "comments", "shares"], "followers": ["new_followers"],
                       "rate": "full_video_watched_rate", "watch_seconds": "average_time_watched"},
            "info": {"stream": "videos", "id": "item_id", "title": "caption", "published": "create_time",
                     "duration": "video_duration", "is_ad": "is_ad", "media_type": "media_type"},
            "rate_scale": 100,                 # full_video_watched_rate는 0~1
            "no_watch_media_type": "PHOTO",    # 사진 게시물은 시청 지표가 없다
            "zero_is_missing": ["watch_rate", "watch_seconds"],
            "columns": [{"key": "title", "label": "게시물", "format": "text", "highlight": False},
                        {"key": "published", "label": "게시일", "format": "date", "highlight": False},
                        {"key": "days_since", "label": "게시 후", "format": "days", "highlight": False},
                        {"key": "views", "label": "누적 조회수", "format": "int", "highlight": True},
                        {"key": "daily_views", "label": "일평균 조회", "format": "decimal", "highlight": True},
                        {"key": "engagement_rate", "label": "참여율", "format": "pct", "highlight": True},
                        {"key": "watch_seconds", "label": "평균 시청", "format": "seconds", "highlight": True},
                        {"key": "watch_rate", "label": "끝까지 본 비율", "format": "pct", "highlight": True},
                        {"key": "followers_per_thousand", "label": "조회 1천당 새 팔로워", "format": "decimal",
                         "highlight": True},
                        {"key": "is_ad", "label": "광고 게시물", "format": "bool", "highlight": False}],
        },
        "ad": {"source": "tiktok_ads", "label": "TikTok 광고비"},
        "notes": ["TikTok 날짜는 UTC 기준이라 한국 날짜와 하루 경계가 9시간 어긋납니다.",
                  "계정 조회에는 광고로 본 조회가 섞여 있습니다.",
                  "팔로워 구성은 기간 안 마지막 수집일의 값입니다. 게시물 값은 게시물마다 기간 안 마지막 수집 행의 값이며, 게시 후 누적입니다.",
                  "참여율 = (좋아요 + 댓글 + 공유) ÷ 조회수. 일평균 조회 = 조회수 ÷ 게시 후 일수."],
        "section_sources": {"daily": "account_daily(조회·프로필 조회·좋아요·댓글·공유·팔로워 증감)",
                            "audience": "audience_daily(연령·성별 팔로워 비율)",
                            "posts": "videos(게시물별 누적 조회·참여·시청·새 팔로워)"},
    },
}
