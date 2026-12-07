"""§4-4 `chat.openai_compat`: OpenAI 호환 `/chat/completions` 클라이언트 (행 R2).

항상 스트림(`stream: true`)로 받아 본문·추론·도구 호출·종료 이유·사용량을
`ChatResult` 하나로 모은다. 재시도는 스트림이 시작되기 전(연결 실패·429·5xx)에만 하고,
스트림이 시작된 뒤의 실패는 재시도하지 않는다(REQ-3).

api_key는 요청 헤더로만 보내고, 예외 메시지·repr·로그 어디에도 넣지 않는다(REQ-4).
"""

import json
import logging
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import chain
from typing import Any, cast

import httpx

from llm_adapters._base_urls import strip_trailing_slashes
from llm_adapters.errors import (
    ContextOverflowError,
    HTTPStatusError,
    LLMConnectError,
    LLMError,
    LLMTimeoutError,
    RateLimitError,
    RetryExhaustedError,
    StreamProtocolError,
)
from llm_adapters.providers import ProviderSpec
from llm_adapters.transport import RetryEvent, RetryPolicy, iter_sse_data

logger = logging.getLogger(__name__)

_CHAT_COMPLETIONS_PATH = "/chat/completions"
_CONTENT_TYPE = "application/json"
_RETRY_AFTER_HEADER = "Retry-After"

# 성공은 2xx만. 리다이렉트는 따르지 않으므로 3xx도 오류다.
_STATUS_OK_MIN = 200
_STATUS_OK_MAX = 300
_RATE_LIMIT_STATUS = 429
_CONTEXT_OVERFLOW_STATUS = 400
_CONTEXT_OVERFLOW_MARKERS = ("context length", "maximum context")

# 서버가 detail에 되돌려 보낸 api_key를 가릴 문자열.
_SECRET_MASK = "***"

# 응답 줄 끝에 붙이는 표식. iter_sse_data가 "[DONE]"을 만나 멈췄는지 알리지 않으므로,
# 멈춘 뒤에도 이 표식(또는 그 앞의 줄)이 남아 있으면 "[DONE]"을 받은 것으로 판정한다.
# "data" 필드가 아니라서 iter_sse_data가 건너뛴다.
_STREAM_END_MARK = "\x00llm_adapters-stream-end"


@dataclass(frozen=True, slots=True)
class ToolCall:
    """ChatResult.tool_calls에 들어가는 도구 호출 하나.

    id·name은 같은 index의 조각 중 처음 나온 값이고, 조각에 없으면 ""다.
    arguments는 조각을 도착 순서대로 이어 붙인 문자열로 JSON이 아니어도 파싱하지 않는다.
    """

    id: str
    name: str
    arguments: str  # 스트림 조각을 이어 붙인 JSON 문자열 (파싱하지 않음)


@dataclass(frozen=True, slots=True)
class Usage:
    """ChatResult.usage에 들어가는 토큰 사용량 집계.

    각 값은 토큰 수다. 스트림에 usage 청크가 없거나 청크에 해당 집계가 없으면 None이고,
    정수가 아닌 값도 None으로 둔다. usage 청크가 여러 번 오면 마지막 청크의 값 전체로
    바뀌고 이전 청크와 합치지 않는다. reasoning_tokens는 추론에 쓴 토큰 수로
    completion_tokens_details.reasoning_tokens에서 읽는다.
    """

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    reasoning_tokens: int | None = None  # completion_tokens_details.reasoning_tokens


@dataclass(frozen=True, slots=True)
class ChatResult:
    """한 번의 chat 요청에 대한 스트림 응답을 모은 결과.

    content·reasoning은 조각을 스트림 순서대로 이어 붙인 문자열이고 tool_calls는 index 순서인
    튜플이다. finish_reason과 model은 마지막으로 받은 청크 값이며 없으면 None이고, usage는
    마지막 usage 청크의 집계다. ttft_s와 elapsed_s는 주입된 clock으로 잰 시간(초)이다.
    ttft_s는 요청 시작부터 첫 content·reasoning 조각까지이고 그런 조각이 없으면 None이며,
    elapsed_s는 요청 시작부터 스트림을 다 읽을 때까지다.
    """

    content: str
    reasoning: str  # delta.reasoning_content, 없으면 delta.reasoning
    tool_calls: tuple[ToolCall, ...]
    finish_reason: str | None
    usage: Usage
    model: str | None  # 응답 청크의 model 값(있으면)
    ttft_s: float | None  # 요청 시작부터 첫 content·reasoning 조각까지
    elapsed_s: float


@dataclass(frozen=True, slots=True)
class _AttemptFailure:
    """한 번의 시도가 실패했고 재시도 후보라는 뜻. retry_after는 Retry-After 헤더 값."""

    error: LLMError
    retry_after: str | None = None


class ChatClient:
    """OpenAI 호환 `/chat/completions` 클라이언트. `with` 블록 안에서 쓰거나 끝에 close()한다."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout_s: float = 900.0,  # 읽기 타임아웃 = 스트림 청크 간격
        connect_timeout_s: float = 10.0,
        retry: RetryPolicy = RetryPolicy(),  # noqa: B008  # 계약 시그니처의 기본값
        extra_body: Mapping[str, Any] | None = None,
        http_client: httpx.Client | None = None,  # 주입 시 close()는 닫지 않음 (호출자 소유)
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        on_retry: Callable[[RetryEvent], None] | None = None,  # 재시도 직전 알림
    ) -> None:
        self._base_url = strip_trailing_slashes(base_url)
        self._model = model
        self._api_key = api_key
        self._retry = retry
        self._extra_body: dict[str, Any] = dict(extra_body) if extra_body else {}
        self._clock = clock
        self._sleep = sleep
        self._on_retry = on_retry
        self._headers = _headers(api_key)
        self._http = (
            http_client
            if http_client is not None
            else httpx.Client(timeout=httpx.Timeout(timeout_s, connect=connect_timeout_s))
        )
        self._owns_http_client = http_client is None

    @classmethod
    def from_provider(
        cls,
        spec: ProviderSpec,
        api_key: str,
        *,
        model: str | None = None,
        base_url: str | None = None,
        retry: RetryPolicy = RetryPolicy(),  # noqa: B008  # ChatClient.__init__과 같은 기본값
        on_retry: Callable[[RetryEvent], None] | None = None,
        **kwargs: Any,
    ) -> "ChatClient":
        """spec의 base_url·default_model·extra_body로 클라이언트를 만든다.

        model이 없으면 spec.default_model, 그것도 없으면 ValueError.
        base_url을 주면 spec.base_url 대신 그 주소로 보낸다(spec은 바꾸지 않는다).
        retry·on_retry는 ChatClient와 같은 뜻이다.
        kwargs의 extra_body는 spec.extra_body 위에 병합된다(같은 키는 인자가 이긴다).
        """
        resolved_model = model if model is not None else spec.default_model
        if resolved_model is None:
            raise ValueError(f"provider {spec.name!r} has no default model; pass model=")
        merged: dict[str, Any] = dict(spec.extra_body)
        if kwargs.get("extra_body") is not None:
            merged.update(kwargs["extra_body"])
        kwargs["extra_body"] = merged
        resolved_base_url = spec.base_url if base_url is None else base_url
        return cls(
            resolved_base_url, api_key, resolved_model, retry=retry, on_retry=on_retry, **kwargs
        )

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: Any = "auto",
        max_tokens: int | None = None,
        temperature: float | None = None,
        overrides: Mapping[str, Any] | None = None,  # 요청 본문에 마지막으로 덮어쓸 값
    ) -> ChatResult:
        """요청을 보내 스트림 응답을 결과 하나로 모아 돌려준다.

        연결 실패(retry_on_connect)·retry_on_status 상태 오류는 retry 정책에 따라 다시
        시도하고, 횟수를 다 쓰면 RetryExhaustedError를 올린다. 그 밖의 오류는 바로 올린다.
        재시도할 때마다 on_retry가 있으면 그것을 부르는데, 콜백이 올린 예외는 잡지 않고
        그대로 퍼진다(그때는 기다리지도 재시도하지도 않는다).
        """
        body = _build_body(
            self._model,
            messages,
            self._extra_body,
            tools=tools,
            tool_choice=tool_choice,
            max_tokens=max_tokens,
            temperature=temperature,
            overrides=overrides or {},
        )
        attempt = 1
        while True:
            outcome = self._request_once(body)
            if isinstance(outcome, ChatResult):
                return outcome
            if not _is_retryable(outcome.error, self._retry):
                raise outcome.error
            if attempt >= self._retry.max_attempts:
                raise RetryExhaustedError(
                    f"gave up after {attempt} attempt(s): {outcome.error}",
                    attempts=attempt,
                    last_error=outcome.error,
                ) from outcome.error
            self._wait_before_retry(outcome, attempt)
            attempt += 1

    def _wait_before_retry(self, failure: _AttemptFailure, attempt: int) -> None:
        """재시도 직전에 on_retry로 알린 뒤 정책이 정한 초만큼 기다린다.

        attempt는 방금 실패한 시도 번호(1부터)다.
        """
        delay_s = self._retry.delay_for(attempt, failure.retry_after)
        logger.debug(
            "chat request failed (attempt %d/%d, %s); retrying in %.3fs",
            attempt,
            self._retry.max_attempts,
            type(failure.error).__name__,
            delay_s,
        )
        if self._on_retry is not None:
            self._on_retry(
                RetryEvent(
                    attempt=attempt,
                    max_attempts=self._retry.max_attempts,
                    error=failure.error,
                    delay_s=delay_s,
                )
            )
        self._sleep(delay_s)

    def close(self) -> None:
        """직접 만든 httpx.Client만 닫는다. 주입받은 것은 호출자 소유라 그대로 둔다."""
        if self._owns_http_client:
            self._http.close()

    def __enter__(self) -> "ChatClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:  # base_url과 model만. api_key는 절대 포함하지 않음
        return f"{type(self).__name__}(base_url={self._base_url!r}, model={self._model!r})"

    @property
    def model(self) -> str:
        """생성 시 정해진 모델 이름(from_provider면 해결된 이름). 읽기 전용이고 close()나
        with 블록을 벗어난 뒤에도 읽을 수 있다."""
        return self._model

    def _request_once(self, body: Mapping[str, Any]) -> ChatResult | _AttemptFailure:
        """요청 한 번을 보내 결과(또는 재시도 후보 오류)를 돌려준다."""
        url = f"{self._base_url}{_CHAT_COMPLETIONS_PATH}"
        stream_started = False
        started_at = self._clock()  # 요청 보내기 직전
        try:
            with self._http.stream("POST", url, json=body, headers=self._headers) as response:
                if not _is_success(response.status_code):
                    response.read()
                    status_error = _status_error(
                        response.status_code, response.text, self._api_key, url
                    )
                    return _AttemptFailure(status_error, response.headers.get(_RETRY_AFTER_HEADER))
                stream_started = True
                return self._consume(response, started_at=started_at)
        except httpx.RequestError as exc:
            transport_error = _transport_error(exc, stream_started=stream_started, url=url)
            if isinstance(transport_error, LLMConnectError):
                # 응답이 시작되기 전의 실패다. 재시도 후보로 돌려주고 루프가 판단한다.
                return _AttemptFailure(transport_error)
            # 읽기 타임아웃·스트림 도중 끊김은 재시도하지 않는다.
            raise transport_error from exc

    def _consume(self, response: httpx.Response, *, started_at: float) -> ChatResult:
        """성공 응답의 SSE 스트림을 끝까지 읽어 결과 하나로 모은다."""
        lines: Iterator[str] = chain(response.iter_lines(), [_STREAM_END_MARK])
        accumulator = _StreamAccumulator(self._clock)
        for payload in iter_sse_data(lines):
            accumulator.feed(_decode_chunk(payload))
        # iter_sse_data는 "[DONE]"에서만 입력을 다 쓰기 전에 멈춘다. 멈춘 뒤 줄이 남아
        # 있으면(표식이든 그 앞의 줄이든) "[DONE]"을 받은 것이고, 없으면 그냥 끊긴 것이다.
        accumulator.require_terminated(saw_done=next(lines, None) is not None)
        return accumulator.to_result(started_at=started_at, ended_at=self._clock())


# ---------- 요청 ----------


def _headers(api_key: str) -> dict[str, str]:
    """요청 헤더. api_key가 빈 문자열이면 Authorization을 보내지 않는다(Ollama)."""
    headers = {"Content-Type": _CONTENT_TYPE}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _build_body(
    model: str,
    messages: Sequence[Mapping[str, Any]],
    extra_body: Mapping[str, Any],
    *,
    tools: Sequence[Mapping[str, Any]] | None,
    tool_choice: Any,
    max_tokens: int | None,
    temperature: float | None,
    overrides: Mapping[str, Any],
) -> dict[str, Any]:
    """요청 본문을 §4-4의 조립 순서대로 만든다.

    기본 키 -> extra_body -> max_tokens·temperature -> tools·tool_choice -> overrides.
    조립이 끝난 뒤 고정 키(model·messages·stream·stream_options)를 다시 넣어,
    extra_body·overrides가 REQ-2 설정을 끄지 못하게 한다.
    """
    fixed: dict[str, Any] = {
        "model": model,
        "messages": list(messages),
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    body = {**fixed, **extra_body}
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if temperature is not None:
        body["temperature"] = temperature
    if tools:
        body["tools"] = list(tools)
        body["tool_choice"] = tool_choice
    body.update(overrides)
    body.update(fixed)
    return body


# ---------- 응답 상태·전송 오류 ----------


def _is_success(status: int) -> bool:
    return _STATUS_OK_MIN <= status < _STATUS_OK_MAX


def _status_error(status: int, body: str, api_key: str, url: str) -> HTTPStatusError:
    """상태 코드와 응답 본문으로 라이브러리 예외를 고른다. 본문의 api_key는 가린다."""
    detail = _mask_secret(body, api_key)
    message = _mask_secret(f"HTTP {status} from {url}", api_key)
    if status == _RATE_LIMIT_STATUS:
        return RateLimitError(message, status=status, detail=detail)
    if status == _CONTEXT_OVERFLOW_STATUS and _is_context_overflow(detail):
        return ContextOverflowError(message, status=status, detail=detail)
    return HTTPStatusError(message, status=status, detail=detail)


def _is_context_overflow(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _CONTEXT_OVERFLOW_MARKERS)


def _mask_secret(text: str, secret: str) -> str:
    """text에 들어 있는 secret을 "***"로 바꾼다. 빈 secret은 아무것도 바꾸지 않는다."""
    if not secret:
        return text
    return text.replace(secret, _SECRET_MASK)


def _is_retryable(error: LLMError, policy: RetryPolicy) -> bool:
    """재시도 대상인지 판단한다. 연결 실패는 retry_on_connect가 참일 때만,
    상태 오류는 retry_on_status에 있을 때만 재시도한다."""
    if isinstance(error, LLMConnectError):
        return policy.retry_on_connect
    return isinstance(error, HTTPStatusError) and error.status in policy.retry_on_status


def _transport_error(exc: httpx.RequestError, *, stream_started: bool, url: str) -> LLMError:
    """httpx 전송 오류를 라이브러리 예외로 바꾼다.

    읽기 타임아웃은 단계와 무관하게 LLMTimeoutError(재시도하지 않는다: 긴 추론 응답에서
    대기가 배로 늘어난다). 그 밖은 응답이 시작되기 전이면 LLMConnectError(재시도),
    스트림 도중이면 StreamProtocolError(재시도하지 않는다: 출력 중복 방지).
    """
    if isinstance(exc, httpx.ReadTimeout):
        return LLMTimeoutError(f"timed out waiting for the model: {url}")
    kind = type(exc).__name__
    if stream_started:
        return StreamProtocolError(f"stream interrupted mid-response ({kind})")
    return LLMConnectError(f"could not connect ({kind}): {url}")


# ---------- 스트림 조립 ----------


def _decode_chunk(payload: str) -> dict[str, object]:
    """data 줄 하나를 JSON 객체로 파싱한다. JSON이 아니거나 객체가 아니면 프로토콜 오류."""
    try:
        chunk = json.loads(payload)
    except ValueError as exc:
        raise StreamProtocolError("stream sent a data line that is not JSON") from exc
    if not isinstance(chunk, dict):
        raise StreamProtocolError("stream sent a data line that is not a JSON object")
    # json 객체의 키는 언제나 문자열이다.
    return cast("dict[str, object]", chunk)


def _text(value: object, field_name: str) -> str:
    """텍스트 조각을 돌려준다. None은 빈 조각, 문자열이 아니면 프로토콜 오류."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise StreamProtocolError(f"stream delta {field_name!r} is not a string")
    return value


def _optional_text(mapping: Mapping[str, object], field_name: str) -> str | None:
    """있으면 문자열, 없으면 None. 그 밖의 타입은 프로토콜 오류."""
    value = mapping.get(field_name)
    if value is None:
        return None
    return _text(value, field_name)


def _optional_int(value: object) -> int | None:
    """usage 집계값. 정수가 아니면 알 수 없음(None)으로 둔다(집계는 부가 정보다)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _reasoning_tokens(value: object) -> int | None:
    """completion_tokens_details.reasoning_tokens.

    details가 없거나(None) 객체가 아니면 None으로 둔다. 집계는 부가 정보라 프로토콜 오류를
    올리지 않는다(_optional_int와 같은 이유).
    """
    if not isinstance(value, Mapping):
        return None
    return _optional_int(value.get("reasoning_tokens"))


def _reasoning_text(delta: Mapping[str, object]) -> str:
    """추론 조각. reasoning_content가 있으면 그것만, 없으면 reasoning."""
    if delta.get("reasoning_content") is not None:
        return _text(delta["reasoning_content"], "reasoning_content")
    return _text(delta.get("reasoning"), "reasoning")


@dataclass(slots=True)
class _ToolCallParts:
    """index 하나로 묶인 도구 호출 조각. id·name은 처음 나온 값, arguments는 이어 붙인다."""

    id: str | None = None
    name: str | None = None
    arguments: list[str] = field(default_factory=list)

    def to_tool_call(self) -> ToolCall:
        return ToolCall(
            id=self.id or "",
            name=self.name or "",
            arguments="".join(self.arguments),
        )


class _StreamAccumulator:
    """SSE 청크를 받아 ChatResult 재료를 모은다. 청크 값의 타입은 여기서 검증한다."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._content: list[str] = []
        self._reasoning: list[str] = []
        self._tool_calls: dict[int, _ToolCallParts] = {}
        self._finish_reason: str | None = None
        self._usage = Usage()
        self._model: str | None = None
        self._first_token_at: float | None = None

    def feed(self, chunk: Mapping[str, object]) -> None:
        """청크 하나를 반영한다."""
        self._feed_model(chunk.get("model"))
        self._feed_usage(chunk.get("usage"))
        choices = chunk.get("choices", [])
        if not isinstance(choices, list):
            raise StreamProtocolError("stream chunk 'choices' is not a list")
        for choice in choices:
            self._feed_choice(choice)

    def require_terminated(self, saw_done: bool) -> None:
        """[DONE]도 finish_reason도 없이 끝났으면 프로토콜 오류."""
        if not saw_done and self._finish_reason is None:
            raise StreamProtocolError("stream ended without [DONE] or a finish_reason")

    def to_result(self, *, started_at: float, ended_at: float) -> ChatResult:
        """모은 값으로 ChatResult를 만든다. 시각은 clock 기준 시작·종료 시각이다."""
        return ChatResult(
            content="".join(self._content),
            reasoning="".join(self._reasoning),
            tool_calls=tuple(self._tool_calls[i].to_tool_call() for i in sorted(self._tool_calls)),
            finish_reason=self._finish_reason,
            usage=self._usage,
            model=self._model,
            ttft_s=None if self._first_token_at is None else self._first_token_at - started_at,
            elapsed_s=ended_at - started_at,
        )

    def _feed_model(self, value: object) -> None:
        if value is None:
            return
        self._model = _text(value, "model")

    def _feed_usage(self, value: object) -> None:
        if value is None:
            return
        if not isinstance(value, Mapping):
            raise StreamProtocolError("stream chunk 'usage' is not an object")
        self._usage = Usage(
            prompt_tokens=_optional_int(value.get("prompt_tokens")),
            completion_tokens=_optional_int(value.get("completion_tokens")),
            total_tokens=_optional_int(value.get("total_tokens")),
            reasoning_tokens=_reasoning_tokens(value.get("completion_tokens_details")),
        )

    def _feed_choice(self, choice: object) -> None:
        if not isinstance(choice, Mapping):
            raise StreamProtocolError("stream choice is not an object")
        if choice.get("finish_reason") is not None:
            self._finish_reason = _text(choice["finish_reason"], "finish_reason")
        delta = choice.get("delta")
        if delta is not None:
            self._feed_delta(delta)

    def _feed_delta(self, delta: object) -> None:
        if not isinstance(delta, Mapping):
            raise StreamProtocolError("stream choice 'delta' is not an object")
        content = _text(delta.get("content"), "content")
        reasoning = _reasoning_text(delta)
        self._content.append(content)
        self._reasoning.append(reasoning)
        # ttft는 첫 토큰까지의 시간이므로 빈 조각(role 알림 등)은 세지 않는다.
        if self._first_token_at is None and (content or reasoning):
            self._first_token_at = self._clock()
        tool_calls = delta.get("tool_calls")
        if tool_calls is not None:
            self._feed_tool_calls(tool_calls)

    def _feed_tool_calls(self, value: object) -> None:
        if not isinstance(value, list):
            raise StreamProtocolError("stream delta 'tool_calls' is not a list")
        for tool_call in value:
            self._feed_tool_call(tool_call)

    def _feed_tool_call(self, value: object) -> None:
        if not isinstance(value, Mapping):
            raise StreamProtocolError("stream tool call is not an object")
        index = value.get("index")
        if isinstance(index, bool) or not isinstance(index, int):
            raise StreamProtocolError("stream tool call has no integer 'index'")
        parts = self._tool_calls.setdefault(index, _ToolCallParts())
        call_id = _optional_text(value, "id")
        if parts.id is None:
            parts.id = call_id
        function = value.get("function")
        if function is None:
            return
        if not isinstance(function, Mapping):
            raise StreamProtocolError("stream tool call 'function' is not an object")
        name = _optional_text(function, "name")
        if parts.name is None:
            parts.name = name
        arguments = _optional_text(function, "arguments")
        if arguments is not None:
            parts.arguments.append(arguments)
