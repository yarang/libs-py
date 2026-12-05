"""§4-5 `testing`: FakeTransport(AC-16), sse_response, error_response (행 R1)."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import pytest

from llm_adapters.testing import FakeTransport, RecordedRequest, error_response, sse_response
from llm_adapters.transport import iter_sse_data

URL = "https://llm.test/v1/chat/completions"


def lowercased(headers: Mapping[str, str]) -> dict[str, str]:
    return {key.lower(): value for key, value in headers.items()}


def payload_blocks(text: str) -> list[str]:
    """이벤트 블록(\n\n 구분) 중 내용이 있는 것만 돌려준다."""
    return [block for block in text.split("\n\n") if block.strip()]


# ---------- AC-16: FakeTransport ----------


def test_fake_transport_returns_scripted_responses_in_order() -> None:
    """AC-16: script에 적은 응답을 순서대로 돌려주는 httpx.Client를 만든다."""
    fake = FakeTransport([httpx.Response(500), httpx.Response(200, json={"ok": True})])
    with fake.client() as client:
        assert isinstance(client, httpx.Client)
        first = client.get(URL)
        second = client.get(URL)
    assert first.status_code == 500
    assert second.status_code == 200
    assert second.json() == {"ok": True}


def test_fake_transport_raises_scripted_exception_then_continues() -> None:
    """AC-16: script의 예외 차례에는 그 예외를 던지고, 다음 호출은 다음 항목을 쓴다."""
    fake = FakeTransport([httpx.ConnectError("connection refused"), httpx.Response(200)])
    with fake.client() as client:
        with pytest.raises(httpx.ConnectError):
            client.get(URL)
        assert client.get(URL).status_code == 200


def test_fake_transport_raises_plain_exception_from_script() -> None:
    """AC-16: script 항목이 httpx 예외가 아닌 Exception이어도 그대로 던진다."""
    fake = FakeTransport([RuntimeError("boom")])
    with fake.client() as client, pytest.raises(RuntimeError, match="boom"):
        client.get(URL)


def test_fake_transport_records_method_url_headers_and_json_body() -> None:
    """AC-16: 요청의 메서드, URL, 헤더, JSON 본문을 RecordedRequest로 기록한다."""
    fake = FakeTransport([httpx.Response(200)])
    assert fake.requests == []
    body = {"model": "m", "stream": True}
    headers = {"Authorization": "Bearer token", "Content-Type": "application/json"}
    with fake.client() as client:
        client.post(URL, json=body, headers=headers)
    assert len(fake.requests) == 1
    recorded = fake.requests[0]
    assert isinstance(recorded, RecordedRequest)
    assert recorded.method == "POST"
    assert recorded.url == URL
    recorded_headers = lowercased(recorded.headers)
    assert recorded_headers["authorization"] == "Bearer token"
    assert recorded_headers["content-type"] == "application/json"
    assert recorded.json == body


def test_fake_transport_records_every_request_in_call_order() -> None:
    """AC-16: 여러 요청을 부른 순서대로 requests에 쌓는다."""
    fake = FakeTransport([httpx.Response(200), httpx.Response(200)])
    with fake.client() as client:
        client.get("https://llm.test/a")
        client.post("https://llm.test/b", json={"n": 1})
    assert [(recorded.method, recorded.url) for recorded in fake.requests] == [
        ("GET", "https://llm.test/a"),
        ("POST", "https://llm.test/b"),
    ]
    assert fake.requests[1].json == {"n": 1}


@pytest.mark.parametrize(
    "script",
    [pytest.param([], id="empty-script"), pytest.param([httpx.Response(200)], id="one-response")],
)
def test_fake_transport_raises_assertion_error_when_script_is_exhausted(
    script: Sequence[httpx.Response],
) -> None:
    """AC-16: script를 다 쓴 뒤 더 부르면 AssertionError(예상보다 많이 호출됨)."""
    fake = FakeTransport(script)
    with fake.client() as client:
        for _ in script:
            assert client.get(URL).status_code == 200
        with pytest.raises(AssertionError):
            client.get(URL)


# ---------- sse_response / error_response (§4-5) ----------


def test_sse_response_builds_text_event_stream_from_chunks() -> None:
    """§4-5: chunk를 "data: <json>\\n\\n"으로(문자열은 그대로) 잇고 [DONE]으로 끝낸다."""
    chunks: list[Mapping[str, Any] | str] = [
        {"id": 1, "delta": {"content": "a"}},
        "data: raw text",
        {"id": 3},
    ]
    response = sse_response(chunks)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    blocks = payload_blocks(response.text)
    assert len(blocks) == len(chunks) + 1
    for block, chunk in zip(blocks[: len(chunks)], chunks, strict=True):
        if isinstance(chunk, str):
            assert block == chunk
        else:
            assert block.startswith("data: ")
            assert json.loads(block[len("data: ") :]) == chunk
    assert blocks[-1] == "data: [DONE]"


def test_sse_response_with_no_chunks_is_only_done_marker() -> None:
    """§4-5(경계): chunk가 없으면 [DONE] 줄만 있는 응답이다."""
    response = sse_response([])
    assert payload_blocks(response.text) == ["data: [DONE]"]


def test_sse_response_omits_done_marker_when_done_is_false() -> None:
    """§4-5: done=False면 "data: [DONE]"을 붙이지 않는다."""
    response = sse_response([{"id": 1}], done=False)
    assert "[DONE]" not in response.text
    assert len(payload_blocks(response.text)) == 1


def test_sse_response_sets_status_and_headers() -> None:
    """§4-5: status와 headers 인자가 응답에 그대로 들어간다."""
    response = sse_response([{"id": 1}], status=503, headers={"x-request-id": "abc"})
    assert response.status_code == 503
    assert response.headers["x-request-id"] == "abc"


def test_sse_response_round_trips_through_iter_sse_data() -> None:
    """§4-5 + §4-2: sse_response로 만든 응답은 iter_sse_data로 다시 읽히고 [DONE]에서 멈춘다."""
    chunks: list[Mapping[str, Any]] = [
        {"choices": [{"delta": {"content": "a"}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
    ]
    response = sse_response(chunks)
    payloads = [json.loads(item) for item in iter_sse_data(response.text.splitlines())]
    assert payloads == chunks


def test_error_response_sets_status_body_and_headers() -> None:
    """§4-5: error_response는 상태 코드, 본문, 헤더를 가진 응답을 만든다."""
    response = error_response(429, "slow down", headers={"retry-after": "7"})
    assert response.status_code == 429
    assert response.text == "slow down"
    assert response.headers["retry-after"] == "7"


def test_error_response_defaults_to_empty_body() -> None:
    """§4-5: body를 생략하면 빈 문자열이다."""
    response = error_response(500)
    assert response.status_code == 500
    assert response.text == ""


def test_helpers_work_as_fake_transport_script() -> None:
    """§4-5: error_response, sse_response로 만든 응답은 FakeTransport script에 그대로 쓸 수 있다."""
    fake = FakeTransport(
        [
            error_response(429, "slow down", headers={"retry-after": "7"}),
            sse_response([{"id": 1}]),
        ]
    )
    with fake.client() as client:
        first = client.post(URL, json={"model": "m"})
        second = client.post(URL, json={"model": "m"})
    assert first.status_code == 429
    assert first.headers["retry-after"] == "7"
    assert second.status_code == 200
    assert [json.loads(item) for item in iter_sse_data(second.text.splitlines())] == [{"id": 1}]
