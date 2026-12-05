"""§4-4 `chat.openai_compat`: ChatClient와 ChatResult (AC-1~12, 17, 18) (행 R2).

HTTP는 §4-5의 FakeTransport·sse_response·error_response로 가짜를 만들고(네트워크 없음),
시간은 clock(값 목록을 차례로 돌려주는 함수)과 sleep(인자를 기록하는 함수)으로 다룬다.
clock 값은 [요청 시작, 첫 조각, 스트림 종료] 순서이고, 넘게 불리면 마지막 값을 반복한다.
"""

import logging
import traceback
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from llm_adapters.chat.openai_compat import ChatClient, ChatResult, ToolCall, Usage
from llm_adapters.errors import (
    ContextOverflowError,
    HTTPStatusError,
    LLMConnectError,
    LLMError,
    RateLimitError,
    RetryExhaustedError,
    StreamProtocolError,
)
from llm_adapters.providers import EXAONE, OLLAMA, OPENAI, ProviderSpec
from llm_adapters.testing import FakeTransport, error_response, sse_response
from llm_adapters.transport import RetryPolicy

BASE_URL = "https://llm.test/v1"
URL = f"{BASE_URL}/chat/completions"
API_KEY = "sk-test-secret-0123456789abcdef"
MODEL = "test-model"
MESSAGES: list[dict[str, str]] = [{"role": "user", "content": "안녕"}]
TOOLS: list[dict[str, object]] = [{"type": "function", "function": {"name": "get_time"}}]
USAGE: dict[str, object] = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
LONG_BODY = "e" * 600


# ---------- 준비 도구 ----------


class FakeClock:
    """정해진 값 목록을 차례로 돌려주는 clock. 목록보다 많이 불리면 마지막 값을 반복한다."""

    def __init__(self, *values: float) -> None:
        self.values = list(values)
        self.calls = 0

    def __call__(self) -> float:
        value = self.values[min(self.calls, len(self.values) - 1)]
        self.calls += 1
        return value


class SleepRecorder:
    """sleep 인자(초)를 부른 순서대로 기록한다. 실제로 기다리지 않는다."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@dataclass
class Run:
    """client_for가 돌려주는 묶음: 클라이언트와 요청·sleep 기록."""

    client: ChatClient
    fake: FakeTransport
    sleep: SleepRecorder


def make_client(http_client: httpx.Client) -> ChatClient:
    """테스트 공통 값과 가짜 clock·sleep으로 ChatClient를 만든다(생성자 직접 호출)."""
    return ChatClient(
        BASE_URL,
        API_KEY,
        MODEL,
        http_client=http_client,
        clock=FakeClock(0.0),
        sleep=SleepRecorder(),
    )


@contextmanager
def client_for(
    script: Sequence[httpx.Response | Exception],
    *,
    retry: RetryPolicy | None = None,
    clock: FakeClock | None = None,
    extra_body: Mapping[str, object] | None = None,
) -> Iterator[Run]:
    """가짜 HTTP·clock·sleep을 주입한 ChatClient와 요청·sleep 기록을 함께 돌려준다."""
    fake = FakeTransport(script)
    sleep = SleepRecorder()
    with fake.client() as http_client:
        client = ChatClient(
            BASE_URL,
            API_KEY,
            MODEL,
            retry=retry or RetryPolicy(),
            extra_body=extra_body,
            http_client=http_client,
            clock=clock or FakeClock(0.0),
            sleep=sleep,
        )
        yield Run(client, fake, sleep)


def choice(delta: Mapping[str, object], finish_reason: str | None = None) -> dict[str, object]:
    """choices 항목 하나를 가진 청크. model은 MODEL이다."""
    item: dict[str, object] = {"index": 0, "delta": dict(delta), "finish_reason": finish_reason}
    return {"model": MODEL, "choices": [item]}


def content_chunk(text: str) -> dict[str, object]:
    """content 조각 한 개."""
    return choice({"content": text})


def reasoning_chunk(text: str, field: str = "reasoning_content") -> dict[str, object]:
    """추론 조각 한 개. field는 "reasoning_content" 또는 "reasoning"."""
    return choice({field: text})


def tool_chunk(
    index: int,
    *,
    call_id: str | None = None,
    name: str | None = None,
    arguments: str | None = None,
) -> dict[str, object]:
    """도구 호출 조각 한 개(OpenAI 스트림 형식: delta.tool_calls[i].function.*)."""
    function: dict[str, object] = {}
    if name is not None:
        function["name"] = name
    if arguments is not None:
        function["arguments"] = arguments
    call: dict[str, object] = {"index": index, "type": "function", "function": function}
    if call_id is not None:
        call["id"] = call_id
    return choice({"tool_calls": [call]})


def finish_chunk(finish_reason: str) -> dict[str, object]:
    """finish_reason만 든 청크(delta는 비어 있음)."""
    return choice({}, finish_reason)


def usage_chunk(usage: Mapping[str, object]) -> dict[str, object]:
    """choices가 비고 usage만 든 청크."""
    return {"model": MODEL, "choices": [], "usage": dict(usage)}


def answer(*pieces: str) -> httpx.Response:
    """pieces를 content 조각으로 내고 "stop"으로 끝나는 정상 스트림 응답."""
    return sse_response([*(content_chunk(piece) for piece in pieces), finish_chunk("stop")])


def sent_body(fake: FakeTransport, index: int = 0) -> dict[str, object]:
    """기록된 요청 본문(JSON 객체)을 돌려준다."""
    body = fake.requests[index].json
    assert isinstance(body, dict)
    return body


def sent_headers(fake: FakeTransport, index: int = 0) -> dict[str, str]:
    """기록된 요청 헤더를 소문자 키로 돌려준다."""
    return {key.lower(): value for key, value in fake.requests[index].headers.items()}


def error_from(run: Run) -> LLMError:
    """run.client.chat(MESSAGES)가 던진 라이브러리 예외를 돌려준다(던지지 않으면 실패)."""
    with pytest.raises(LLMError) as exc_info:
        run.client.chat(MESSAGES)
    return exc_info.value


# ---------- AC-1: content ----------


def test_ac1_content_chunks_are_concatenated_in_order() -> None:
    """AC-1: content 조각 여러 개가 순서대로 이어져 ChatResult.content가 된다."""
    with client_for([answer("안녕", "하세요", "!")]) as run:
        result = run.client.chat(MESSAGES)
    assert isinstance(result, ChatResult)
    assert result.content == "안녕하세요!"


def test_ac1_content_is_empty_when_no_content_chunk_arrives() -> None:
    """AC-1(경계): content 조각이 없으면 content는 빈 문자열이다."""
    with client_for([sse_response([finish_chunk("stop")]), sse_response([])]) as run:
        assert run.client.chat(MESSAGES).content == ""
        assert run.client.chat(MESSAGES).content == ""


# ---------- AC-2: reasoning ----------


def test_ac2_reasoning_content_chunks_are_collected_in_reasoning() -> None:
    """AC-2: reasoning_content 조각은 reasoning에 모이고 content와 섞이지 않는다."""
    stream = sse_response([reasoning_chunk("생각 "), reasoning_chunk("중"), content_chunk("답")])
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES)
    assert result.reasoning == "생각 중"
    assert result.content == "답"


def test_ac2_reasoning_field_is_accepted_when_reasoning_content_is_absent() -> None:
    """AC-2: reasoning_content가 없는 청크의 reasoning 필드도 받는다."""
    stream = sse_response([reasoning_chunk("a", field="reasoning"), content_chunk("답")])
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES)
    assert result.reasoning == "a"


def test_ac2_mixed_reasoning_fields_are_concatenated_in_stream_order() -> None:
    """AC-2: 두 필드가 청크마다 섞여 와도 스트림 순서대로 이어 붙인다."""
    stream = sse_response(
        [reasoning_chunk("a"), reasoning_chunk("b", field="reasoning"), reasoning_chunk("c")]
    )
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES)
    assert result.reasoning == "abc"


def test_ac2_reasoning_is_empty_when_no_reasoning_chunk_arrives() -> None:
    """AC-2(경계): 추론 조각이 없으면 reasoning은 빈 문자열이다."""
    with client_for([answer("답")]) as run:
        result = run.client.chat(MESSAGES)
    assert result.reasoning == ""


# ---------- AC-3: 도구 호출 ----------


def test_ac3_tool_call_chunks_are_grouped_by_index_and_arguments_are_joined() -> None:
    """AC-3: 도구 호출 조각은 index별로 모이고 arguments 조각이 이어 붙는다."""
    stream = sse_response(
        [
            tool_chunk(0, call_id="call_a", name="get_time", arguments='{"tz": '),
            tool_chunk(1, call_id="call_b", name="get_weather", arguments='{"city": '),
            tool_chunk(0, arguments='"Asia/Seoul"}'),
            tool_chunk(1, arguments='"Seoul"}'),
            finish_chunk("tool_calls"),
        ]
    )
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES, tools=TOOLS)
    assert result.tool_calls == (
        ToolCall(id="call_a", name="get_time", arguments='{"tz": "Asia/Seoul"}'),
        ToolCall(id="call_b", name="get_weather", arguments='{"city": "Seoul"}'),
    )


def test_ac3_tool_calls_are_ordered_by_index_not_by_arrival() -> None:
    """AC-3: 결과는 index 순서다(도착 순서가 아니라)."""
    stream = sse_response(
        [
            tool_chunk(1, call_id="call_b", name="second", arguments="{}"),
            tool_chunk(0, call_id="call_a", name="first", arguments="{}"),
            finish_chunk("tool_calls"),
        ]
    )
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES, tools=TOOLS)
    assert [call.id for call in result.tool_calls] == ["call_a", "call_b"]


def test_ac3_tool_call_keeps_first_id_and_name() -> None:
    """AC-3: id·name은 처음 나온 값을 쓴다."""
    stream = sse_response(
        [
            tool_chunk(0, call_id="call_first", name="first_name", arguments="{"),
            tool_chunk(0, call_id="call_later", name="later_name", arguments="}"),
            finish_chunk("tool_calls"),
        ]
    )
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES, tools=TOOLS)
    assert result.tool_calls == (ToolCall(id="call_first", name="first_name", arguments="{}"),)


def test_ac3_tool_call_arguments_are_not_parsed() -> None:
    """AC-3: arguments는 이어 붙인 문자열 그대로다(JSON이 아니어도 파싱하지 않는다)."""
    stream = sse_response(
        [
            tool_chunk(0, call_id="call_x", name="f", arguments="not "),
            tool_chunk(0, arguments="json"),
            finish_chunk("tool_calls"),
        ]
    )
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES, tools=TOOLS)
    assert result.tool_calls[0].arguments == "not json"


def test_ac3_stream_without_tool_calls_gives_empty_tuple() -> None:
    """AC-3(경계): 도구 호출 조각이 없으면 tool_calls는 빈 튜플이다."""
    with client_for([answer("답")]) as run:
        result = run.client.chat(MESSAGES, tools=TOOLS)
    assert result.tool_calls == ()


# ---------- AC-4: usage·finish_reason·model ----------


def test_ac4_last_usage_chunk_becomes_usage() -> None:
    """AC-4: 마지막 청크의 usage가 Usage로 들어간다."""
    stream = sse_response([content_chunk("a"), finish_chunk("stop"), usage_chunk(USAGE)])
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES)
    assert isinstance(result.usage, Usage)
    assert result.usage == Usage(prompt_tokens=11, completion_tokens=7, total_tokens=18)


def test_ac4_usage_fields_missing_in_the_chunk_stay_none() -> None:
    """AC-4(경계): 청크의 usage에 없는 집계는 None으로 남는다."""
    stream = sse_response([content_chunk("a"), usage_chunk({"prompt_tokens": 3})])
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES)
    assert result.usage == Usage(prompt_tokens=3, completion_tokens=None, total_tokens=None)


def test_ac4_last_finish_reason_wins_and_survives_trailing_usage_chunk() -> None:
    """AC-4: finish_reason은 마지막 값을 쓰고, 뒤의 usage 청크가 지우지 않는다."""
    stream = sse_response(
        [content_chunk("a"), finish_chunk("length"), finish_chunk("stop"), usage_chunk(USAGE)]
    )
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES)
    assert result.finish_reason == "stop"


def test_ac4_missing_usage_and_finish_reason_fall_back_to_defaults() -> None:
    """AC-4(경계): usage 청크와 finish_reason이 없으면 Usage()와 None이다."""
    with client_for([sse_response([content_chunk("a")])]) as run:
        result = run.client.chat(MESSAGES)
    assert result.finish_reason is None
    assert result.usage == Usage()


def test_ac4_chunk_model_is_reported() -> None:
    """AC-4: 청크의 model 값이 ChatResult.model로 들어간다."""
    with client_for([answer("a")]) as run:
        assert run.client.chat(MESSAGES).model == MODEL


# ---------- AC-5: ttft_s·elapsed_s ----------


def test_ac5_ttft_and_elapsed_are_measured_with_the_injected_clock() -> None:
    """AC-5: ttft_s는 첫 content 조각까지, elapsed_s는 스트림 종료까지다(clock 기준)."""
    clock = FakeClock(100.0, 100.25, 101.5)  # 시작, 첫 조각, 종료
    with client_for([answer("a", "b")], clock=clock) as run:
        result = run.client.chat(MESSAGES)
    assert result.ttft_s == pytest.approx(0.25)
    assert result.elapsed_s == pytest.approx(1.5)


def test_ac5_ttft_is_measured_at_the_first_reasoning_chunk() -> None:
    """AC-5: 첫 조각이 reasoning이면 그 시점이 ttft_s다."""
    clock = FakeClock(200.0, 200.5, 203.0)
    stream = sse_response([reasoning_chunk("생각"), content_chunk("답")])
    with client_for([stream], clock=clock) as run:
        result = run.client.chat(MESSAGES)
    assert result.ttft_s == pytest.approx(0.5)
    assert result.elapsed_s == pytest.approx(3.0)


def test_ac5_ttft_is_none_without_content_or_reasoning_chunks() -> None:
    """AC-5: content·reasoning 조각이 없으면 ttft_s는 None이고 elapsed_s는 종료까지다."""
    clock = FakeClock(300.0, 301.0)  # 시작, 종료
    stream = sse_response([finish_chunk("stop"), usage_chunk(USAGE)])
    with client_for([stream], clock=clock) as run:
        result = run.client.chat(MESSAGES)
    assert result.ttft_s is None
    assert result.elapsed_s == pytest.approx(1.0)


# ---------- AC-6: 요청 본문·URL·헤더 ----------


def test_ac6_every_request_streams_and_asks_for_usage() -> None:
    """AC-6: 어떤 인자로 부르든 stream: true와 include_usage: true가 늘 들어간다."""
    with client_for([answer("a"), answer("a"), answer("a")]) as run:
        run.client.chat(MESSAGES)
        run.client.chat(MESSAGES, tools=TOOLS, max_tokens=16, temperature=0.1)
        run.client.chat(MESSAGES, overrides={"top_p": 0.9})
    assert len(run.fake.requests) == 3
    for request in run.fake.requests:
        body = request.json
        assert isinstance(body, dict)
        assert body["stream"] is True
        assert body["stream_options"] == {"include_usage": True}
        assert body["model"] == MODEL
        assert body["messages"] == MESSAGES


def test_ac6_request_method_url_and_headers() -> None:
    """AC-6(§4-4): POST {base_url}/chat/completions에 Bearer·JSON Content-Type 헤더."""
    with client_for([answer("a")]) as run:
        run.client.chat(MESSAGES)
    request = run.fake.requests[0]
    assert request.method == "POST"
    assert request.url == URL
    headers = sent_headers(run.fake)
    assert headers["authorization"] == f"Bearer {API_KEY}"
    assert headers["content-type"] == "application/json"


def test_ac6_optional_fields_are_omitted_when_not_given() -> None:
    """AC-6(경계): 값이 없는 max_tokens·temperature·tools·tool_choice는 본문에 없다."""
    with client_for([answer("a")]) as run:
        run.client.chat(MESSAGES)
    body = sent_body(run.fake)
    assert not {"max_tokens", "temperature", "tools", "tool_choice"} & body.keys()


def test_ac6_given_max_tokens_temperature_tools_and_tool_choice_are_sent() -> None:
    """AC-6: max_tokens·temperature과 tools·tool_choice는 값이 있을 때 들어간다."""
    with client_for([answer("a")]) as run:
        run.client.chat(
            MESSAGES, tools=TOOLS, tool_choice="required", max_tokens=64, temperature=0.2
        )
    body = sent_body(run.fake)
    assert body["max_tokens"] == 64
    assert body["temperature"] == 0.2
    assert body["tools"] == TOOLS
    assert body["tool_choice"] == "required"


def test_ac6_tool_choice_defaults_to_auto_when_tools_are_given() -> None:
    """AC-6(§4-4): tool_choice의 기본값은 "auto"이고 tools가 있을 때 함께 들어간다."""
    with client_for([answer("a")]) as run:
        run.client.chat(MESSAGES, tools=TOOLS)
    assert sent_body(run.fake)["tool_choice"] == "auto"


def test_ac6_extra_body_is_merged_into_the_request() -> None:
    """AC-6: extra_body의 값은 늘 들어가고, 인자가 None이면 extra_body 값이 남는다."""
    extra_body = {"top_k": 5, "temperature": 0.9}
    with client_for([answer("a")], extra_body=extra_body) as run:
        run.client.chat(MESSAGES)
    body = sent_body(run.fake)
    assert body["top_k"] == 5
    assert body["temperature"] == 0.9


def test_ac6_max_tokens_and_temperature_override_extra_body() -> None:
    """AC-6: extra_body 뒤에 조립되는 max_tokens·temperature이 extra_body 값을 덮어쓴다."""
    extra_body = {"max_tokens": 1, "temperature": 0.9, "top_k": 5}
    with client_for([answer("a")], extra_body=extra_body) as run:
        run.client.chat(MESSAGES, max_tokens=32, temperature=0.1)
    body = sent_body(run.fake)
    assert body["max_tokens"] == 32
    assert body["temperature"] == 0.1
    assert body["top_k"] == 5


def test_ac6_overrides_are_applied_last_and_win() -> None:
    """AC-6: overrides는 마지막에 덮어써 extra_body과 chat 인자 값을 모두 이긴다."""
    extra_body = {"temperature": 0.9, "top_k": 5}
    overrides = {"temperature": 0.2, "max_tokens": 16, "top_k": 9}
    with client_for([answer("a")], extra_body=extra_body) as run:
        run.client.chat(MESSAGES, max_tokens=32, temperature=0.1, overrides=overrides)
    body = sent_body(run.fake)
    assert body["temperature"] == 0.2
    assert body["max_tokens"] == 16
    assert body["top_k"] == 9


# ---------- AC-7: 429 뒤 성공 ----------


def test_ac7_recovers_after_429_and_sleeps_for_retry_after_seconds() -> None:
    """AC-7: 429 뒤 성공하면 결과를 돌려주고, sleep이 Retry-After 초로 한 번 불린다."""
    script = [error_response(429, "slow down", headers={"Retry-After": "3"}), answer("안녕")]
    with client_for(script) as run:
        result = run.client.chat(MESSAGES)
    assert result.content == "안녕"
    assert run.sleep.calls == [3.0]
    assert len(run.fake.requests) == 2


def test_ac7_429_without_retry_after_sleeps_for_the_backoff_delay() -> None:
    """AC-7: Retry-After가 없는 429는 지수 백오프 첫 단계만큼 기다린 뒤 성공한다."""
    script = [error_response(429, "slow down"), answer("안녕")]
    with client_for(script, retry=RetryPolicy(base_delay_s=0.5)) as run:
        result = run.client.chat(MESSAGES)
    assert result.content == "안녕"
    assert run.sleep.calls == [0.5]


def test_ac7_429_can_repeat_until_success_within_max_attempts() -> None:
    """AC-7(경계): 429가 여러 번 와도 max_attempts 안에서 성공하면 결과를 돌려준다."""
    script = [
        error_response(429, headers={"Retry-After": "1"}),
        error_response(429, headers={"Retry-After": "2"}),
        answer("안녕"),
    ]
    with client_for(script, retry=RetryPolicy(max_attempts=3)) as run:
        result = run.client.chat(MESSAGES)
    assert result.content == "안녕"
    assert run.sleep.calls == [1.0, 2.0]
    assert len(run.fake.requests) == 3


# ---------- AC-8: 재시도 소진 ----------


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_ac8_5xx_repeated_max_attempts_raises_retry_exhausted(status: int) -> None:
    """AC-8: 5xx가 max_attempts번 이어지면 RetryExhaustedError(attempts, last_error)."""
    retry = RetryPolicy(max_attempts=3, base_delay_s=0.5)
    script = [error_response(status, "server error") for _ in range(3)]
    with client_for(script, retry=retry) as run:
        error = error_from(run)
    assert isinstance(error, RetryExhaustedError)
    assert error.attempts == 3
    last_error = error.last_error
    assert isinstance(last_error, HTTPStatusError)
    assert last_error.status == status
    assert run.sleep.calls == [0.5, 1.0]
    assert len(run.fake.requests) == 3


@pytest.mark.parametrize(
    "failure_cls",
    [httpx.ConnectError, httpx.ConnectTimeout],
    ids=["connect-error", "connect-timeout"],
)
def test_ac8_connect_failure_repeated_max_attempts_raises_retry_exhausted(
    failure_cls: type[Exception],
) -> None:
    """AC-8: 연결 실패가 max_attempts번 이어지면 RetryExhaustedError(LLMConnectError)가 난다."""
    retry = RetryPolicy(max_attempts=3, base_delay_s=0.5)
    script = [failure_cls("no connection") for _ in range(3)]
    with client_for(script, retry=retry) as run:
        error = error_from(run)
    assert isinstance(error, RetryExhaustedError)
    assert error.attempts == 3
    assert isinstance(error.last_error, LLMConnectError)
    assert run.sleep.calls == [0.5, 1.0]
    assert len(run.fake.requests) == 3


def test_ac8_429_exhausting_attempts_reports_rate_limit_as_last_error() -> None:
    """AC-8: 429가 max_attempts번 이어져도 RetryExhaustedError(last_error는 RateLimitError)."""
    retry = RetryPolicy(max_attempts=2)
    script = [error_response(429, "slow down") for _ in range(2)]
    with client_for(script, retry=retry) as run:
        error = error_from(run)
    assert isinstance(error, RetryExhaustedError)
    assert error.attempts == 2
    assert isinstance(error.last_error, RateLimitError)
    assert run.sleep.calls == [0.5]


def test_ac8_backoff_sleep_never_exceeds_max_delay() -> None:
    """AC-8: sleep 인자는 지수 백오프이되 max_delay_s를 넘지 않는다(1, 2, 4 → 3)."""
    retry = RetryPolicy(max_attempts=4, base_delay_s=1.0, max_delay_s=3.0)
    script = [error_response(503) for _ in range(4)]
    with client_for(script, retry=retry) as run:
        error = error_from(run)
    assert isinstance(error, RetryExhaustedError)
    assert error.attempts == 4
    assert run.sleep.calls == [1.0, 2.0, 3.0]


# ---------- AC-9: 재시도하지 않는 4xx ----------


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 422])
def test_ac9_4xx_outside_retry_on_status_is_not_retried(status: int) -> None:
    """AC-9: retry_on_status에 없는 4xx는 재시도 없이 HTTPStatusError를 올린다."""
    with client_for([error_response(status, "nope")]) as run:
        error = error_from(run)
    assert isinstance(error, HTTPStatusError)
    assert not isinstance(error, ContextOverflowError)
    assert error.status == status
    assert run.sleep.calls == []
    assert len(run.fake.requests) == 1


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("This model's context length is 128000 tokens", id="context-length"),
        pytest.param("Maximum Context Length exceeded", id="maximum-context-mixed-case"),
        pytest.param("CONTEXT LENGTH EXCEEDED", id="upper-case"),
    ],
)
def test_ac9_400_with_context_overflow_body_raises_context_overflow_error(body: str) -> None:
    """AC-9: 400 + "context length"·"maximum context" 본문은 ContextOverflowError다."""
    with client_for([error_response(400, body)]) as run:
        error = error_from(run)
    assert isinstance(error, ContextOverflowError)
    assert isinstance(error, HTTPStatusError)
    assert error.status == 400
    assert run.sleep.calls == []
    assert len(run.fake.requests) == 1


def test_ac9_400_with_unrelated_body_is_not_context_overflow_error() -> None:
    """AC-9(경계): 두 문구가 없는 400은 ContextOverflowError가 아닌 HTTPStatusError다."""
    with client_for([error_response(400, "invalid request")]) as run:
        error = error_from(run)
    assert isinstance(error, HTTPStatusError)
    assert not isinstance(error, ContextOverflowError)
    assert run.sleep.calls == []


# ---------- AC-10: 스트림 프로토콜 오류 ----------


def test_ac10_stream_ending_without_done_marker_raises_stream_protocol_error() -> None:
    """AC-10: 200 응답의 스트림이 [DONE] 없이 끊기면 재시도 없이 StreamProtocolError를 올린다."""
    stream = sse_response([content_chunk("a"), content_chunk("b")], done=False)
    with client_for([stream]) as run, pytest.raises(StreamProtocolError):
        run.client.chat(MESSAGES)
    assert run.sleep.calls == []
    assert len(run.fake.requests) == 1


def test_ac10_non_json_data_line_raises_stream_protocol_error() -> None:
    """AC-10: JSON이 아닌 data 줄이 오면 재시도 없이 StreamProtocolError를 올린다."""
    chunks: list[Mapping[str, Any] | str] = [content_chunk("a"), "data: x", finish_chunk("stop")]
    with client_for([sse_response(chunks)]) as run, pytest.raises(StreamProtocolError):
        run.client.chat(MESSAGES)
    assert run.sleep.calls == []
    assert len(run.fake.requests) == 1


# ---------- AC-11: api_key 유출 없음 ----------

SECRET_CASES: list[pytest.ParameterSet] = [
    pytest.param([error_response(400, "bad request")], HTTPStatusError, id="http-status-error"),
    pytest.param([error_response(400, "context length")], ContextOverflowError, id="overflow"),
    pytest.param([error_response(429)] * 3, RetryExhaustedError, id="retry-exhausted-429"),
    pytest.param([httpx.ConnectError("x") for _ in range(3)], RetryExhaustedError, id="connect"),
    pytest.param(
        [sse_response([content_chunk("a")], done=False)], StreamProtocolError, id="stream"
    ),
]


@pytest.mark.parametrize(("script", "expected"), SECRET_CASES)
def test_ac11_api_key_never_appears_in_exception_text(
    script: Sequence[httpx.Response | Exception], expected: type[LLMError]
) -> None:
    """AC-11: 어떤 예외의 str()·repr()(과 traceback)에도 api_key 문자열이 없다."""
    with client_for(script) as run:
        error = error_from(run)
    assert isinstance(error, expected)
    assert API_KEY not in str(error)
    assert API_KEY not in repr(error)
    assert API_KEY not in "".join(traceback.format_exception(error))


def test_ac11_api_key_never_appears_in_logs(caplog: pytest.LogCaptureFixture) -> None:
    """AC-11(REQ-4): 재시도 중 남는 로그 어디에도 api_key 문자열이 없다."""
    script = [error_response(429)] * 3
    with (
        caplog.at_level(logging.DEBUG, logger="llm_adapters"),
        client_for(script) as run,
        pytest.raises(RetryExhaustedError),
    ):
        run.client.chat(MESSAGES)
    assert API_KEY not in caplog.text


def test_ac11_client_repr_has_base_url_and_model_but_not_api_key() -> None:
    """AC-11: ChatClient의 repr()에는 base_url과 model만 있고 api_key는 없다."""
    with client_for([answer("a")]) as run:
        text = repr(run.client)
        assert API_KEY not in str(run.client)
    assert API_KEY not in text
    assert BASE_URL in text
    assert MODEL in text


# ---------- AC-12: detail의 500자 상한 ----------


def test_ac12_detail_is_truncated_to_500_characters() -> None:
    """AC-12: HTTPStatusError.detail은 응답 본문 앞 500자를 넘지 않는다."""
    with client_for([error_response(400, LONG_BODY)]) as run:
        error = error_from(run)
    assert isinstance(error, HTTPStatusError)
    assert error.detail == LONG_BODY[:500]
    assert len(error.detail) == 500


def test_ac12_detail_of_last_error_after_retries_is_truncated() -> None:
    """AC-12: 재시도로 소진된 뒤 last_error(RateLimitError)의 detail도 500자로 잘린다."""
    retry = RetryPolicy(max_attempts=2)
    script = [error_response(429, LONG_BODY)] * 2
    with client_for(script, retry=retry) as run:
        error = error_from(run)
    assert isinstance(error, RetryExhaustedError)
    last_error = error.last_error
    assert isinstance(last_error, RateLimitError)
    assert last_error.detail == LONG_BODY[:500]
    assert len(last_error.detail) == 500


def test_ac12_empty_error_body_gives_empty_detail() -> None:
    """AC-12(경계): 응답 본문이 없으면 detail은 빈 문자열이다."""
    with client_for([error_response(404)]) as run:
        error = error_from(run)
    assert isinstance(error, HTTPStatusError)
    assert error.detail == ""


# ---------- AC-17: 주입한 http_client의 소유권 ----------


def test_ac17_injected_http_client_stays_open_after_close() -> None:
    """AC-17: 주입한 http_client는 ChatClient.close() 뒤에도 닫히지 않는다(호출자 소유)."""
    fake = FakeTransport([answer("a"), httpx.Response(200, json={"ok": True})])
    injected = fake.client()
    try:
        client = make_client(injected)
        client.chat(MESSAGES)
        client.close()
        assert not injected.is_closed
        assert injected.post(URL).status_code == 200  # 닫히지 않았으므로 계속 쓸 수 있다
    finally:
        injected.close()


def test_ac17_injected_http_client_stays_open_after_with_block() -> None:
    """AC-17: 주입한 http_client는 `with` 블록이 끝난 뒤에도 닫히지 않는다."""
    fake = FakeTransport([answer("a")])
    injected = fake.client()
    try:
        with make_client(injected) as client:
            client.chat(MESSAGES)
        assert not injected.is_closed
    finally:
        injected.close()


# ---------- AC-18: from_provider ----------


def provider_client(
    spec: ProviderSpec, api_key: str, http_client: httpx.Client, *, model: str | None = None
) -> ChatClient:
    """from_provider에 가짜 clock·sleep과 주입할 http_client를 넘겨 만든다."""
    return ChatClient.from_provider(
        spec,
        api_key,
        model=model,
        http_client=http_client,
        clock=FakeClock(0.0),
        sleep=SleepRecorder(),
    )


def test_ac18_from_provider_uses_spec_base_url_default_model_and_api_key() -> None:
    """AC-18: from_provider는 spec의 base_url·default_model을 쓰고 api_key를 Bearer로 보낸다."""
    fake = FakeTransport([answer("a")])
    with fake.client() as http_client:
        provider_client(EXAONE, "exaone-key", http_client).chat(MESSAGES)
    assert fake.requests[0].url == "https://api.exaone.ai/v1/chat/completions"
    assert sent_body(fake)["model"] == "k-exaone_v2.5"
    assert sent_headers(fake)["authorization"] == "Bearer exaone-key"


def test_ac18_from_provider_explicit_model_wins_over_default_model() -> None:
    """AC-18: model을 주면 spec.default_model 대신 그 값을 쓴다."""
    fake = FakeTransport([answer("a")])
    with fake.client() as http_client:
        provider_client(EXAONE, "exaone-key", http_client, model="custom-model").chat(MESSAGES)
    assert sent_body(fake)["model"] == "custom-model"


def test_ac18_from_provider_uses_spec_extra_body() -> None:
    """AC-18: from_provider는 spec.extra_body를 extra_body 기본값으로 쓴다."""
    spec = ProviderSpec(
        name="t", base_url="https://t/v1", key_env="T", extra_body={"thinking": True}
    )
    fake = FakeTransport([answer("a")])
    with fake.client() as http_client:
        provider_client(spec, "key", http_client, model="m").chat(MESSAGES)
    assert sent_body(fake)["thinking"] is True


@pytest.mark.parametrize("spec", [OPENAI, OLLAMA], ids=["openai", "ollama"])
def test_ac18_from_provider_raises_value_error_when_no_model_anywhere(spec: ProviderSpec) -> None:
    """AC-18: model도 spec.default_model도 없으면 ValueError를 올린다."""
    with FakeTransport([]).client() as http_client, pytest.raises(ValueError):
        ChatClient.from_provider(spec, "key", http_client=http_client)
