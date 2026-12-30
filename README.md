# laighthouse-plugin-common

세 라이트하우스 플러그인이 함께 쓰는 파일의 원본을 둡니다.

| 플러그인 레포 | 플러그인 폴더 |
|---|---|
| laighthouse-plugin | `plugins/laighthouse-analytics-prod`, `laighthouse-analytics-gpt`(훅·아이콘) |
| laighthouse-plugin-agency | `plugins/laighthouse-agency` |
| laighthouse-plugin-external | 레포 루트(`gpt/`는 `gpt/sync_from_claude.py`가 루트에서 다시 만들고, 아이콘만 `gpt/assets`로 바로 받는다) |

플러그인은 설치될 때 자기 폴더만 복사되고, Cowork는 스킬 폴더를 하나씩 따로 올립니다. 그래서 공통 파일은
각 플러그인 안에 사본으로 들어가야 합니다. 이 레포가 원본이고, 플러그인 쪽 사본은 손으로 고치지 않습니다.

## 들어 있는 것

| 경로 | 쓰는 플러그인 |
|---|---|
| `shared/assets/external_context/` — 외부 요인 보고서 집계·HTML 킷 | 세 플러그인 |
| `skills/naver-blog`·`naver-news`·`naver-search`·`weather-impact` | 세 플러그인 |
| `skills/nextmonth-budget-planning` | 세 플러그인 |
| `skills/media-mix-backtest-check` — 예산안 백테스트 타당성 점검(저장 응답을 읽어 판정 · HTML 작성. `saved_responses.py` 를 쓴다) | 세 플러그인 |
| `skills/midmonth-budget-adjustment` — 월중 예산 조정: 이번 달 남은 날의 예산을 다시 배분하고 월말 예상 성과 · 목표에 필요한 예산 범위를 보인다(저장 응답을 읽어 계산 · HTML 작성. `saved_responses.py` 를 쓴다. report-backend 의 `start_media_mix_plan(as_of_date)` 가 필요하다) | 세 플러그인 |
| `skills/app-guide` — 라이트하우스 웹 화면 사용법 안내(스크립트 없음. 광고 매체의 기본 수집 항목은 report-backend의 `get_default_media_fields`가 필요하다) | 세 플러그인 |
| `skills/owned-media-metrics` — 매체(TikTok·YouTube·Instagram·Facebook)별 수집 중인 오가닉 지표 목록과 지표 설명을 채팅 표로 안내(스크립트·MCP 없음, 근거는 laighthouse-elt 커넥터의 `capability_manifest.yaml`) | analytics·agency |
| `skills/ad-preview-links` — 브랜드 광고의 미리보기 링크(Meta 공유 링크, Google Ads 미리보기 링크)를 광고별 채팅 표로 안내(스크립트 없음, MCP `get_ad_preview_links`를 쓴다) | analytics·agency |
| `skills/campaign-budget-direction` — 캠페인 하나의 예산 방향(손익분기 ROAS(기본 400% 가정)로 늘리는 쪽 · 줄이는 쪽 · 판단 보류)과 다음 변경폭, 광고비–ROAS 산점도 HTML(저장 응답을 읽는다. report-backend 의 `get_campaign_budget_direction` 과, 플러그인 `hooks.json` 저장 훅 matcher 에 그 도구가 필요하다) | 세 플러그인 |
| `skills/mix-upload` — 믹스 업로드: 미디어 믹스 엑셀을 읽어 브랜드의 월 예산·목표를 `plan_monthly_target_import` 로 보내고, 승인 화면에서 확인해야 저장된다(스크립트 없음. report-backend 의 자유 디멘션 키·승인 화면 v9 가 필요하다) | 세 플러그인 |
| `hooks/save_responses.py`, `hooks/capture_ad_performance.py` | 세 플러그인 |
| `hooks/ad_performance_domain.py`·`ad_performance_domain.md` — `get_ad_performance` 응답 뒤에 광고 성과 도메인 규칙(계약형 BRS, 광고집행/매출발생 상품 구분, 매체별 특이사항)을 세션당 한 번 넣는 훅(`capture_ad_performance.py`의 함수를 쓴다). 규칙은 `.md`에서 고친다. `hooks.json`에는 같은 명령을 PostToolUse(`get_ad_performance`)와 SessionStart(matcher `compact`, 압축 뒤 다시 넣기) 두 곳에 건다 | 세 플러그인 |
| `skills/overall-summary`, `skills/overall-summary-*/SKILL.md` | agency·external |
| `shared/references/mcp-tools.md`, `shared/references/pivot-table.md` | agency·external(analytics의 mcp-tools.md는 내용이 달라 따로 둡니다) |
| `shared/assets/report_kit.py`·`report_kit.css`·`fees.py`·`fees_legacy.py`·`saved_responses.py` — overall-summary가 쓰는 킷 | agency·external(analytics의 report_kit은 다른 라이브러리라 따로 둡니다) |
| `assets/logo.png`·`composer-icon.png` — ChatGPT 플러그인 아이콘(목록용·입력창용). GPT판 폴더의 `.codex-plugin/plugin.json`이 `interface.logo`·`composerIcon`으로 가리킨다. 흰 배경에 심볼 원본을 색·굵기 그대로 둔다 | analytics·external의 GPT판 |
| `hooks/capture_change_raw.py` — 변경 이력 응답 캡처 훅(`capture_ad_performance.py`의 함수를 쓴다) | agency·external |

플러그인이 어느 파일을 가져가는지는 각 플러그인 레포의 `common.json`이 정합니다.

### 플러그인마다 다른 값

- **`capture_ad_performance.py`:** 동작 차이는 `hooks/hooks.json`의 명령 인자로 고릅니다.
  - `--any-group-by` — group_by가 있으면 차원과 관계없이 캡처합니다(종합 리포트용, agency·external).
    없으면 캠페인·광고그룹·광고 차원이 있을 때만 캡처합니다(analytics).
  - `--short-stub` — 스텁을 차원·지표 이름만으로 짧게 씁니다(prepare.py가 저장 응답을 읽는 플러그인, agency·external).
- **저장 훅 대상 도구:** `save_responses.py`는 도구를 가리지 않습니다. 플러그인의 `hooks/hooks.json` matcher가 정합니다.

## 버전

- 이 레포의 버전은 git 태그 `vX.Y.Z`입니다. v4.0.0에서 시작합니다(옮겨 온 스킬의 예전 버전 중 가장 높은 3.12.0보다
  크게 잡아, 어느 플러그인에서도 스킬 버전 숫자가 내려가지 않게 했습니다).
  - patch(`v4.0.1`): 문구 수정, 버그 수정
  - minor(`v4.1.0`): 기능 추가
  - major(`v5.0.0`): 플러그인 쪽도 함께 바꿔야 하는 변경(`hooks.json` 인자, `common.json`의 include 경로 등)
- 이 레포에 있는 스킬의 SKILL.md `metadata.version`은 그 스킬이 마지막으로 바뀐 태그입니다. 스킬을 고치면 다음에 붙일
  태그로 올립니다. 세 플러그인에 같은 값이 들어갑니다.
- 플러그인의 릴리스 버전(`plugin.json`의 `version`)은 이와 따로 각 플러그인이 올립니다. Claude Code는 이 값이 바뀌어야
  사용자에게 업데이트를 내려 주므로, 공통 레포 태그를 새로 가져온 릴리스에서도 올립니다.

## 고치는 순서

1. 이 레포에서 고치고 테스트를 돌립니다: `python3 -m pytest tests`. 스킬을 고쳤으면 SKILL.md의 `version`도 올립니다.
2. 플러그인 레포에서 배포 전 확인을 합니다: `python3 ../laighthouse-plugin-common/sync.py --dev`
   (태그 대신 이 레포의 작업 중인 파일로 사본을 맞춥니다)
3. 이 레포에 커밋하고, main의 CI(`.github/workflows/test.yml`)가 통과한 것을 확인한 뒤 태그를 붙입니다: `git tag v4.0.6`
4. 플러그인 레포마다 `common.json`의 `version`을 새 태그로 바꾸고 사본을 맞춥니다.

   ```sh
   python3 ../laighthouse-plugin-common/sync.py   # common.json의 version 태그로 사본을 맞춘다
   python3 scripts/bundle_skills.py               # 스킬 폴더 안 사본까지 맞춘다
   ```

   external은 이어서 `python3 gpt/sync_from_claude.py`로 GPT판도 맞춥니다.
5. 원본·사본·`common.json`을 함께 커밋합니다.

`sync.py --check`는 사본이 `common.json`의 태그와 같은지만 보고, 어긋나면 목록(differs·missing, 그리고 공통 레포에서 지운 파일의
옛 사본인 extra)을 내고 1로 끝납니다. `--check` 없이 실행하면 extra는 지웁니다.
플러그인 레포의 CI가 PR마다 이 검사를 돌립니다.

## 테스트

`tests/`는 external_context 자체 검사, 수수료 규칙(`test_fees.py`), 훅 두 개, `sync.py` 검사입니다. 수치 회귀 비교는 따로 실행합니다:
`python3 tests/regress_external_context.py --responses <응답 폴더> --baseline <기준 폴더>`
(기준은 같은 명령에 `--write`를 붙여 먼저 만듭니다).
