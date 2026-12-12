import json

import pytest

httpx2 = pytest.importorskip("httpx2")  # the HTTP library anthropic>=2 uses

from syllabot.judge import ClaudeJudge, JudgeError, get_judge, parse_verdict
from syllabot.types import Chunk, RetrievedChunk

RETRIEVED = [RetrievedChunk(Chunk("sample_notes:p2:c0", "sample_notes", 2, "The t test for the slope has n - 2 df."), 0.9)]


def test_parse_verdict():
    v = parse_verdict('{"reasoning": "ok", "correctness": "partially_correct", "faithful": true}')
    assert v.score == 0.5 and v.faithful is True
    with pytest.raises(JudgeError):
        parse_verdict("not json")
    with pytest.raises(JudgeError):
        parse_verdict('{"reasoning": "", "correctness": "great", "faithful": true}')


def test_get_judge_off_by_default():
    assert get_judge("none") is None
    assert get_judge("") is None
    with pytest.raises(ValueError):
        get_judge("gpt")


def _fake_api(reply: dict, seen: list):
    """A real Anthropic client whose HTTP calls go to a local handler instead of the API."""
    import anthropic

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json=reply)

    return anthropic.Anthropic(api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))


def _message(text: str, stop_reason: str = "end_turn") -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 10},
    }


def test_claude_judge_request_and_verdict():
    seen: list = []
    verdict_json = json.dumps({"reasoning": "matches", "correctness": "correct", "faithful": True})
    judge = ClaudeJudge(client=_fake_api(_message(verdict_json), seen))
    v = judge.grade("How many df?", "n - 2", "It has n - 2 degrees of freedom [sample_notes, p.2]", RETRIEVED)

    assert v.correctness == "correct" and v.faithful and v.score == 1.0
    body = seen[0]
    assert body["model"] == "claude-opus-5-5"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["fallbacks"] == "default"
    user_text = body["messages"][0]["content"]
    assert "n - 2" in user_text and "[S1] (source: sample_notes, page 2)" in user_text


def test_claude_judge_refusal_raises_judge_error():
    judge = ClaudeJudge(client=_fake_api(_message("", stop_reason="refusal"), []))
    with pytest.raises(JudgeError):
        judge.grade("q", "a", "answer", RETRIEVED)
