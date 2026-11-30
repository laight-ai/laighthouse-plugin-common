# facts 모양

`assets/prepare.py`가 만드는 `facts`의 키·자료형·단위다. `assets/build_report.py`와 SKILL.md는 여기 적힌 키만 읽는다.
이 문서가 기준이다 — 키를 더하거나 바꾸면 이 문서를 같은 변경에서 고친다.

## 공통 규칙

- 값 없음은 `null`이다. 키를 빼지 않고, 0이나 `"–"`로 대신하지 않는다. `"–"`는 빌더가 `null`을 그릴 때만 쓴다.
- 날짜는 모두 KST `YYYY-MM-DD`다. 매체 기준 날짜는 facts에 나오지 않는다.
- 비율은 0~100 단위, 소수 첫째 자리까지다(예: 9.5). 배율과 반올림은 prepare가 끝낸 값이다. 빌더는 곱하거나 반올림하지 않는다.
- 수(조회·좋아요 등)는 정수, 광고비는 응답 그대로의 수다.
- `seconds` 형식 값(길이, 평균 시청)은 초 단위 수이고 소수 첫째 자리까지다. 반올림은 prepare가 끝낸 값이다.

## 최상위 키

| 키 | 자료형 | 뜻 |
|---|---|---|
| `brand` | 문자열 | 브랜드 이름(사용자가 말한 그대로) |
| `media` | 문자열 | `youtube` 또는 `tiktok` |
| `media_label` | 문자열 | 화면에 쓰는 매체 이름(`YouTube`, `TikTok`) |
| `range` | 객체 | `{"start", "end", "days"}` 요청 기간 |
| `previous_range` | 객체 | `{"start", "end"}` 직전 같은 길이 기간 |
| `notes` | 문자열 배열 | 보고서 하단 주석(날짜 경계, 광고 조회 포함 등). 매체 정의표의 문구 그대로 |
| `section_sources` | 객체 | `{"daily", "audience", "posts"}` 각 문자열. 섹션 아래 "사용 지표" 줄에 그대로 쓴다 |
| `ad` | 객체 | 아래 「광고」 |
| `metrics` | 객체 배열 | 아래 「지표」. ① 버튼 순서 |
| `hidden_metrics` | 문자열 배열 | 기간 내내 값이 없어 버튼에서 뺀 지표 키 |
| `daily` | 객체 배열 | 아래 「일별」. 요청 기간의 KST 날짜를 빠짐없이 오래된 순서로 |
| `totals` | 객체 | 아래 「기간 합계」 |
| `ad_compare` | 객체 또는 `null` | 아래 「집행일 비교」. 광고 상태가 `none`이면 `null` |
| `audience` | 객체 | 아래 「구성」 |
| `posts` | 객체 | 아래 「게시물」 |
| `sections` | 객체 | `{"daily", "audience", "posts"}` 각 불리언. `false`면 빌더가 부족 문구로 대체 |
| `summary_slots` | 객체 | `{"budget", "targeting", "creative"}` 각 불리언. `false`인 줄은 모델이 `null`로 보낸다. 글을 보내도 빌더는 부족 문구를 그리고 그 줄의 숫자를 대조하지 않는다 |
| `all_zero` | 불리언 | 기간의 모든 지표 값이 0(값 없음은 제외하고 판단, 값이 하나도 없으면 `false`) |
| `citable_numbers` | 수 배열 | 요약이 인용할 수 있는 숫자 전부. 아래 「인용 가능 숫자」 |

## 광고

`ad` = `{"status", "label", "on_days", "off_days"}`

- `status`: `"none"`(저장된 응답이 없음, 호출이 거절돼 오류 문장임, 광고비 지표가 없음, 해당 source 행이 조회 창 내내 없음) 또는 `"present"`.
  광고 호출은 보고서를 막지 않는다 — 응답이 없어도 `missing`에 넣지 않고 `"none"`으로 본다.
- `label`: 광고비 선의 표시 이름(`Google 광고비(전체)`, `TikTok 광고비`).
- `on_days`·`off_days`: 요청 기간의 집행일 수·미집행일 수. `status`가 `none`이면 둘 다 `null`.

## 지표

`metrics[i]` = `{"key", "label", "unit"}`

- `key`: `views`, `engagement`, `net_followers`, `extra` 중 기간에 값이 있는 것만, 이 순서로.
- `label`: 표시 이름(예: `오가닉 조회`, `계정 조회(광고 포함)`, `참여`, `구독자 순증`, `오가닉 시청 시간`).
- `unit`: `회`, `명`, `분` 중 하나.

## 일별

`daily[i]` = `{"date", "values", "ad_cost", "ad_on"}`

- `values`: `{"views", "engagement", "net_followers", "extra"}` 각 정수 또는 `null`. 네 키는 항상 있다.
  오가닉 값(YouTube `views`·`extra`) = 채널 값 − 그날 광고 유입(`ADVERTISING`) 값이며 0보다 작아지지 않는다. 채널 값이 `null`이면 `null`, 그날 광고 유입 행이 없으면 광고 유입 값은 0이다.
- `ad_cost`: 그날 광고비. 광고 상태가 `none`이면 `null`, `present`인데 행이 없으면 `0`.
- `ad_on`: 광고비가 0보다 크면 `true`. 광고 상태가 `none`이면 `null`.

## 기간 합계

`totals` = `{"views": T, "engagement": T, "net_followers": T}`, `T` = `{"value", "previous", "change_pct", "days", "previous_days"}`

- `value`·`previous`: 기간·직전 기간의 합(값 있는 날만). 값 있는 날이 없으면 `null`.
- `days`·`previous_days`: 값 있는 날 수.
- `change_pct`: `days == previous_days`이고 `previous`가 0보다 클 때만 `(value / previous − 1) × 100`. 아니면 `null`.

## 집행일 비교

`ad_compare` = `{"views": C, "engagement": C, "net_followers": C, "extra": C, "max_cost_day": {"date", "ad_cost", "views"}}`,
`C` = `{"on_avg", "off_avg", "diff_pct"}`

- `on_avg`·`off_avg`: 집행일·미집행일의 일평균(소수 첫째 자리). 그쪽 날이 없으면 `null`.
- `diff_pct`: `(on_avg / off_avg − 1) × 100`. 어느 한쪽이 `null`이거나 `off_avg`가 0 이하면 `null`.
- `max_cost_day`: 기간 중 광고비가 가장 큰 날과 그날의 `views`. 집행일이 없으면 `null`.

## 구성

`audience` = `{"basis", "title", "as_of", "days_with_data", "age", "gender"}`

- `basis`: `"viewers"`(YouTube, 영상을 본 사람) 또는 `"followers"`(TikTok).
- `title`: 섹션 제목(예: `시청자 구성 — 연령 · 성별`).
- `as_of`: 팔로워 구성의 수집일(KST). 시청자 구성이면 `null`.
- `days_with_data`: 시청자 구성에서 값이 있던 날 수. 팔로워 구성이면 `null`.
- `age`·`gender`: `[{"label", "pct"}]`, `pct` 내림차순이 아니라 구간·항목의 고정 순서. 값이 없으면 빈 배열.
  합이 100보다 작아도 다시 맞추지 않는다.

## 게시물

`posts` = `{"title", "basis", "columns", "rows"}`

- `title`: 섹션 제목(예: `영상별 성과 — 광고 소재 후보`).
- `basis`: `"period"`(YouTube, 기간 합) 또는 `"cumulative"`(TikTok, 게시물마다 기간 안 마지막 수집 행의 게시 후 누적).
- `columns`: `[{"key", "label", "format", "highlight"}]`. 빌더는 이 목록대로 열을 그린다.
  - `format`: `text`, `int`, `pct`, `decimal`, `seconds`, `date`, `days`, `bool` 중 하나.
    `date`는 `M/D(요일)`로 그린다. 게시일의 해가 `range.end`의 해와 다르면 `2025.8/11(월)`처럼 네 자리 해를 앞에 붙인다(차트 가로축은 그대로).
  - `highlight`: `true`면 그 열의 최고값을 강조한다.
- 게시물 `title`: 줄바꿈·연속 공백은 공백 하나로 합치고, 40자를 넘으면 40자 뒤에 `…`를 붙여 자른다(TikTok 캡션이 수백 자라서).
- `rows`: 최대 5개, 이미 정렬된 순서. 각 행은 `columns`의 `key`를 모두 갖는다(값 없음은 `null`).
  행마다 `"id"`(영상·게시물 ID)가 더 있다.
  조회가 있는데 시청 비율(평균 시청 비율, 끝까지 본 비율)이나 평균 시청 초가 0이면 `null`이다. 참여율과 조회 1천당 팔로워·구독은 0이면 0이다.

## 인용 가능 숫자

요약 문장에 쓸 수 있는 숫자다. 빌더는 요약에서 숫자를 뽑아 이 목록과 대조한다.

- 들어가는 것: `totals`의 `value`·`previous`·`change_pct`·`days`·`previous_days`, `ad_compare`의 모든 값, `ad.on_days`·`off_days`,
  `range.days`, `audience.days_with_data`, `audience`의 모든 `pct`와 인접 연령 구간 두 개의 합, 성별 `pct`, `posts.rows`의 모든 수 값,
  `daily`의 `ad_cost`와 `values`.
- 증감률·차이는 부호 없는 절댓값도 함께 넣는다(문장에서 "12% 낮았다"처럼 쓸 수 있게).
- 대조에서 빼는 것(빌더가 건너뛴다): 날짜(`11/8`, `2026-11-08`, `2025.8/11`, `2025년`), 연령 구간(`25-34`, `65+`), 섹션 번호(`①`, `(①)`), 순위(`1위`),
  「」 안의 글자(게시물·영상 제목은 「」 안에 쓴다 — 안의 숫자는 대조하지 않는다), `summary_slots`가 `false`인 줄.
- 대조는 표시 자릿수 기준이다: 천 단위 구분 기호를 떼고, 소수는 첫째 자리까지 같으면 맞는 것으로 본다. 정수로 쓴 비율(`58%`)은 반올림한 값이 같으면 맞다.
