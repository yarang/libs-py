"""네트워크 없이 테스트하기 위한 가짜 전송 계층 (설계서 §4-5)."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

_SSE_CONTENT_TYPE = "text/event-stream"
_SSE_DONE_BLOCK = "data: [DONE]\n\n"


@dataclass
class RecordedRequest:
    """FakeTransport가 받은 요청 하나의 기록.

    method·url은 요청의 메서드와 전체 URL이다. headers는 httpx.Headers의 사본이라
    대소문자 무시 조회가 되고 repr이 Authorization 값을 가린다. json은 요청 본문을
    파싱한 값이며 본문이 없거나 JSON이 아니면 None이다.
    """

    method: str
    url: str
    headers: Mapping[str, str]
    json: Any  # 본문이 없거나 JSON이 아니면 None


class FakeTransport:
    """httpx.MockTransport를 감싸, 미리 정한 응답·예외를 차례로 돌려주고 요청을 기록한다.

    script를 다 쓴 뒤 더 호출되면 그 요청도 requests에 기록한 다음 AssertionError를 올린다.
    """

    def __init__(self, script: Sequence[httpx.Response | Exception]) -> None:
        self.requests: list[RecordedRequest] = []
        self._script = list(script)
        self._position = 0
        self._transport = httpx.MockTransport(self._handle)

    def client(self) -> httpx.Client:
        """이 전송 계층을 쓰는 httpx.Client. client()를 여러 번 부르면 같은 script를 공유한다."""
        return httpx.Client(transport=self._transport)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        # MockTransport가 handler를 부르기 전에 request.read()를 호출하므로 본문을 읽을 수 있다.
        self.requests.append(_record(request))
        if self._position >= len(self._script):
            raise AssertionError(
                f"FakeTransport script exhausted: all {len(self._script)} scripted item(s) were "
                f"consumed, but request #{len(self.requests)} "
                f"({request.method} {request.url}) was not scripted."
            )
        item = self._script[self._position]
        self._position += 1
        if isinstance(item, Exception):
            raise item
        return item


def _record(request: httpx.Request) -> RecordedRequest:
    return RecordedRequest(
        method=request.method,
        url=str(request.url),
        # httpx.Headers의 사본: 대소문자 무시 조회가 되고 repr이 Authorization 값을 가린다.
        headers=request.headers.copy(),
        json=_parse_json_body(request.content),
    )


def _parse_json_body(content: bytes) -> Any:
    """요청 본문을 JSON으로 읽는다. 본문이 없거나 JSON이 아니면 None."""
    if not content:
        return None
    try:
        return json.loads(content)
    except ValueError:
        # JSON이 아닌 본문은 계약대로 None으로 표기한다(예: form 본문, 빈 문자열).
        return None


def sse_response(
    chunks: Sequence[Mapping[str, Any] | str],
    *,
    status: int = 200,
    done: bool = True,
    headers: Mapping[str, str] | None = None,
) -> httpx.Response:
    """chunks를 이어 붙인 text/event-stream 응답을 만든다. done이면 끝에 "data: [DONE]".

    각 chunk는 "data: <json>\\n\\n"으로(문자열이면 그대로) 이어 붙인다. headers는 기본
    content-type을 덮어쓸 수 있다.
    """
    body = "".join(_sse_block(chunk) for chunk in chunks)
    if done:
        body += _SSE_DONE_BLOCK
    return httpx.Response(status, headers=_sse_headers(headers), text=body)


def _sse_block(chunk: Mapping[str, Any] | str) -> str:
    if isinstance(chunk, str):
        return f"{chunk}\n\n"
    return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"


def _sse_headers(extra: Mapping[str, str] | None) -> httpx.Headers:
    # httpx.Headers.update는 이름을 대소문자 무시로 덮어쓴다. dict로 합치면
    # "content-type"과 "Content-Type"이 함께 남아 값이 ", "로 이어 붙여진다.
    merged = httpx.Headers({"content-type": _SSE_CONTENT_TYPE})
    merged.update(extra)
    return merged


def error_response(
    status: int,
    body: str = "",
    *,
    headers: Mapping[str, str] | None = None,
) -> httpx.Response:
    """오류 상태 코드와 본문, 헤더를 가진 응답을 만든다."""
    return httpx.Response(status, headers=headers, text=body)
