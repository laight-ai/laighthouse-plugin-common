#!/usr/bin/env python3
"""facts JSON + 요약 3줄(표준 입력) → 자사 매체 HTML 보고서. 본체는 옆의 report_html.py.

사용법:
  python3 assets/build_report.py --json <prepare가 쓴 json> [--out <경로.html>] < 요약.json

출력(JSON 한 줄): {"out": HTML 경로, "unmatched_numbers": []}
요약에 인용 가능 숫자에 없는 숫자가 있으면 {"out": null, "unmatched_numbers": [...]}이고 파일을 쓰지 않는다.
요약 JSON 모양이 틀리면 종료 코드 2.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # -I 실행에서도 옆 모듈을 찾는다
import report_html  # noqa: E402


def chart_js():
    for cand in (os.path.join(HERE, "..", "shared", "assets"),          # 스킬 폴더 안 사본
                 os.path.join(HERE, "..", "..", "..", "shared", "assets")):  # 플러그인 루트
        path = os.path.join(cand, "external_context", "chart.umd.min.js")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return f.read()
    raise SystemExit("chart.umd.min.js를 찾을 수 없다 (shared/assets/external_context)")


def emit(result):
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))   # Windows 기본 인코딩을 타지 않는다


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    with open(a.json, encoding="utf-8") as f:
        facts = json.load(f)
    facts = facts.get("facts", facts)
    try:
        summary = json.loads(sys.stdin.buffer.read())   # Windows 기본 인코딩(cp949)을 타지 않게 바이트로 읽는다
    except ValueError as exc:
        print(f"요약이 JSON이 아닙니다: {exc}", file=sys.stderr)
        return 2
    error = report_html.summary_error(summary)
    if error:
        print(error, file=sys.stderr)
        return 2
    unmatched = report_html.unmatched_numbers(facts, summary)
    if unmatched:
        emit({"out": None, "unmatched_numbers": unmatched})
        return 0
    page = report_html.render(facts, summary, chart_js())
    safe = re.sub(r'[\\/:*?"<>| ]', "_", facts["brand"])
    span = facts["range"]
    out = a.out or os.path.join(os.path.expanduser("~"), "Downloads", "laighthouse-reports",
                                f"{safe}_owned-media-report-{facts['media']}_{span['start']}_{span['end']}.html")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    emit({"out": out.replace("\\", "/"), "unmatched_numbers": []})
    return 0


if __name__ == "__main__":
    sys.exit(main())
