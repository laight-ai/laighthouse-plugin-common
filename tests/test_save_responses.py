"""저장 훅(hooks/save_responses.py): 같은 밀리초에 저장된 응답이 서로 덮어쓰지 않는지 검사한다."""

import importlib.util
import io
import json
import os
import sys

HOOK = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "save_responses.py"))


def load_hook():
    spec = importlib.util.spec_from_file_location("save_responses_hook", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_two_responses_saved_in_the_same_millisecond_keep_their_own_files(tmp_path, monkeypatch):
    hook = load_hook()
    monkeypatch.setattr(hook, "ROOT", str(tmp_path))
    monkeypatch.setattr(hook.time, "time", lambda: 1_796_368_348.554)   # 두 저장이 같은 밀리초에 일어난다
    for pid in ("plan-a", "plan-b"):
        call = {"session_id": "s1", "tool_name": "mcp__laighthouse__get_media_mix_reward_curves",
                "tool_input": {"brand_name": "브랜드", "plan_id": pid},
                "tool_response": json.dumps({"for": pid})}
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(call).encode("utf-8")), encoding="utf-8"))
        hook.main()

    folder = tmp_path / "s1"
    with open(folder / "index.jsonl", encoding="utf-8") as f:
        index = [json.loads(line) for line in f]
    assert len({e["file"] for e in index}) == 2
    # 색인이 가리키는 파일마다 그 호출의 응답이 들어 있다(앞 응답이 뒤 응답으로 바뀌지 않았다)
    for e in index:
        with open(folder / e["file"], encoding="utf-8") as f:
            saved = json.load(f)
        assert json.loads(saved["response"]) == {"for": e["tool_input"]["plan_id"]}
        assert e["file"].endswith("_get_media_mix_reward_curves.json")   # 도구 이름 꼬리로 고르는 읽기 코드가 그대로 찾는다
