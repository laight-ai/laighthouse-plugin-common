#!/usr/bin/env python3
"""자사 매체 리포트 조회 계획 · facts 생성.

사용법:
  python3 assets/prepare.py plan --brand <브랜드> --media youtube|tiktok [--range S~E] [--today YYYY-MM-DD]
    → {"range": {"start", "end", "days"}, "calls": [{"tool", "args"}]}
  python3 assets/prepare.py --brand <브랜드> --media youtube|tiktok --range S~E [--today YYYY-MM-DD]
    → {"missing": [...]} | {"next_calls": [...]} | {"errors": [...]} | {"json": 경로, "facts": {...}}

기간은 KST다. 사용자가 고칠 수 있는 문제(기간 · 데이터 없음 · 쪽 수 초과)는 종료 코드 2와 stderr 문구로 알린다.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I 실행에서도 옆 모듈을 찾는다
import owned_media_report as om  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", choices=["plan"])
    ap.add_argument("--brand", required=True)
    ap.add_argument("--media", required=True, choices=sorted(om.MEDIA))
    ap.add_argument("--range", help="KST 'YYYY-MM-DD~YYYY-MM-DD'. plan에서 생략하면 오늘 3일 전까지 14일")
    ap.add_argument("--today", help="시험용(YYYY-MM-DD). 기본 오늘(KST)")
    a = ap.parse_args(argv)
    try:
        today = om.date.fromisoformat(a.today) if a.today else om.kst_today()
        if a.command is None and not a.range:
            raise ValueError("--range(시작~끝, KST)가 필요하다 — plan 출력의 range를 그대로 넘긴다.")
        start, end = om.parse_range(a.range, today)
        planned = om.plan(a.brand, a.media, start, end, today)
        if a.command == "plan":
            om.sr.emit(planned)
            return 0
        data = om.gather(om.sr.load_records(a.brand), a.media, planned["calls"])
        if {"missing", "next_calls", "errors"} & set(data):
            om.sr.emit(data)
            return 0
        facts = om.build_facts(a.brand, a.media, start, end, data)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    path = om.sr.Workdir(f"owned-media-report_{a.brand}_{a.media}_{start}_{end}").write(facts)
    om.sr.emit({"json": path, "facts": facts})
    return 0


if __name__ == "__main__":
    sys.exit(main())
