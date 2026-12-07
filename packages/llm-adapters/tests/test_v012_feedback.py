"""행 A1: 첫 사용처 피드백 다섯 건 (v0.1.2). 호환되는 추가만 다룬다.

HTTP·시간은 test_chat_openai_compat.py의 FakeClock·SleepRecorder·Run·client_for과
llm_adapters.testing의 FakeTransport·sse_response·error_response로 가짐(네트워크 없음).
라이브러리 import는 공개 진입점(llm_adapters)만 쓴다. 연결 실패는 기존 테스트처럼
httpx.ConnectError를 FakeTransport script에 넣어 일으킨다.
"""

import dataclasses
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
from test_chat_openai_compat import (
    API_KEY,
    BASE_URL,
    MESSAGES,
    MODEL,
    USAGE,
    FakeClock,
    Run,
    SleepRecorder,
    answer,
    client_for,
    error_from,
    finish_chunk,
    usage_chunk,
)

import llm_adapters
from llm_adapters import (
    EXAONE,
    ChatClient,
    HTTPStatusError,
    LLMConnectError,
    ProviderSpec,
    RateLimitError,
    RetryEvent,
    RetryExhaustedError,
    RetryPolicy,
    Usage,
    error_response,
    sse_response,
)
from llm_adapters.testing import FakeTransport

EXAONE_CHAT_URL = f"{EXAONE.base_url}/chat/completions"


# ---------- 준비 도우미 (기존 도우미는 on_retry·base_url을 받지 않아 따로 둔다) ----------


class CallbackFailure(Exception):
    """on_retry 콜백이 고의로 올리는 예외."""


def fail_on_retry(event: RetryEvent) -> None:
    raise CallbackFailure("callback failed")


@contextmanager
def client_with_on_retry(
    script: Sequence[httpx.Response | Exception],
    *,
    retry: RetryPolicy | None = None,
    on_retry: Callable[[RetryEvent], None] | None = None,
) -> Iterator[Run]:
    """on_retry를 넘긴다는 빼고 client_for과 같다(가짜 HTTP·clock·sleep과 요청·sleep 기록)."""
    fake = FakeTransport(script)
    sleep = SleepRecorder()
    with (
        fake.client() as http_client,
        ChatClient(
            BASE_URL,
            API_KEY,
            MODEL,
            retry=retry or RetryPolicy(),
            http_client=http_client,
            clock=FakeClock(0.0),
            sleep=sleep,
            on_retry=on_retry,
        ) as client,
    ):
        yield Run(client, fake, sleep)


@contextmanager
def provider_for(
    spec: ProviderSpec, script: Sequence[httpx.Response | Exception], **kwargs: Any
) -> Iterator[tuple[ChatClient, FakeTransport]]:
    """from_provider로 만든 클라이언트와 그 가짜 전송 계층. kwargs는 from_provider에 넘긴다."""
    fake = FakeTransport(script)
    with (
        fake.client() as http_client,
        ChatClient.from_provider(
            spec,
            "key",
            http_client=http_client,
            clock=FakeClock(0.0),
            sleep=SleepRecorder(),
            **kwargs,
        ) as client,
    ):
        yield client, fake


# ---------- ① Usage.reasoning_tokens ----------


def test_usage_reasoning_tokens_is_read_from_completion_tokens_details() -> None:
    """①: usage의 completion_tokens_details.reasoning_tokens가 Usage.reasoning_tokens로 들어간다."""
    usage = {**USAGE, "completion_tokens_details": {"reasoning_tokens": 12}}
    stream = sse_response([finish_chunk("stop"), usage_chunk(usage)])
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES)
    assert result.usage == Usage(
        prompt_tokens=11, completion_tokens=7, total_tokens=18, reasoning_tokens=12
    )


@pytest.mark.parametrize(
    "details",
    [
        pytest.param(..., id="absent"),  # ...는 completion_tokens_details 키를 넣지 않는 경우
        pytest.param(None, id="null"),
        pytest.param("x", id="not-an-object"),
        pytest.param({"reasoning_tokens": "3"}, id="string-value"),
        pytest.param({"reasoning_tokens": True}, id="bool-value"),
    ],
)
def test_usage_reasoning_tokens_is_none_when_details_are_missing_or_invalid(
    details: object,
) -> None:
    """①: details가 없거나 null·객체 아님·정수 아닌 값이면 None이고 프로토콜 오류는 없다."""
    usage: dict[str, object] = dict(USAGE)
    if details is not ...:
        usage["completion_tokens_details"] = details
    with client_for([sse_response([finish_chunk("stop"), usage_chunk(usage)])]) as run:
        result = run.client.chat(MESSAGES)
    assert result.usage == Usage(prompt_tokens=11, completion_tokens=7, total_tokens=18)


def test_usage_reasoning_tokens_follows_the_last_usage_chunk() -> None:
    """①: usage 청크가 두 번 오면 reasoning_tokens도 마지막 청크 값으로 바뀐다(이어받지 않음)."""
    first = {"prompt_tokens": 11, "completion_tokens_details": {"reasoning_tokens": 12}}
    last = {"prompt_tokens": 12}
    stream = sse_response([usage_chunk(first), usage_chunk(last), finish_chunk("stop")])
    with client_for([stream]) as run:
        result = run.client.chat(MESSAGES)
    assert result.usage == Usage(prompt_tokens=12)


# ---------- ② RetryPolicy.retry_on_connect ----------


def test_retry_policy_retries_connect_failures_by_default() -> None:
    """②: RetryPolicy().retry_on_connect의 기본값은 True다."""
    assert RetryPolicy().retry_on_connect is True


def test_connect_failure_is_raised_as_is_when_connect_retry_is_off() -> None:
    """②: retry_on_connect=False면 첫 LLMConnectError를 그대로 올린다(소진 오류가 아니다)."""
    retry = RetryPolicy(retry_on_connect=False)
    with client_for([httpx.ConnectError("no connection")], retry=retry) as run:
        error = error_from(run)
    assert isinstance(error, LLMConnectError)
    assert not isinstance(error, RetryExhaustedError)
    assert run.sleep.calls == []
    assert len(run.fake.requests) == 1


def test_status_retry_is_not_affected_by_connect_retry_being_off() -> None:
    """②: retry_on_connect=False여도 retry_on_status에 든 상태 코드는 그대로 재시도한다."""
    retry = RetryPolicy(retry_on_connect=False)
    script = [error_response(429, "slow down"), answer("안녕")]
    with client_for(script, retry=retry) as run:
        result = run.client.chat(MESSAGES)
    assert result.content == "안녕"
    assert len(run.fake.requests) == 2


def test_connect_failure_retries_until_exhausted_when_connect_retry_is_on() -> None:
    """②: retry_on_connect=True(기본)이면 연결 실패는 지금처럼 max_attempts까지 재시도한다."""
    retry = RetryPolicy(max_attempts=3, base_delay_s=0.5, retry_on_connect=True)
    script = [httpx.ConnectError("no connection") for _ in range(3)]
    with client_for(script, retry=retry) as run:
        error = error_from(run)
    assert isinstance(error, RetryExhaustedError)
    assert error.attempts == 3
    assert isinstance(error.last_error, LLMConnectError)
    assert run.sleep.calls == [0.5, 1.0]
    assert len(run.fake.requests) == 3


# ---------- ③ on_retry·RetryEvent ----------


def test_on_retry_is_called_with_attempt_error_and_delay_before_each_sleep() -> None:
    """③: 재시도마다 (attempt, max_attempts, error, delay_s)를 담은 RetryEvent를 sleep 전에 준다."""
    retry = RetryPolicy(max_attempts=3)
    script = [
        error_response(429, "slow down", headers={"Retry-After": "2"}),
        error_response(503, "server error"),
        answer("안녕"),
    ]
    events: list[RetryEvent] = []
    order: list[str] = []
    sleep = SleepRecorder()

    def sleeping(seconds: float) -> None:
        order.append("sleep")
        sleep(seconds)

    def on_retry(event: RetryEvent) -> None:
        order.append("on_retry")
        events.append(event)

    fake = FakeTransport(script)
    with (
        fake.client() as http_client,
        ChatClient(
            BASE_URL,
            API_KEY,
            MODEL,
            retry=retry,
            http_client=http_client,
            clock=FakeClock(0.0),
            sleep=sleeping,
            on_retry=on_retry,
        ) as client,
    ):
        result = client.chat(MESSAGES)
    assert result.content == "안녕"
    assert order == ["on_retry", "sleep", "on_retry", "sleep"]
    assert sleep.calls == [2.0, retry.delay_for(2, None)]
    assert [(e.attempt, e.max_attempts, type(e.error), e.delay_s) for e in events] == [
        (1, 3, RateLimitError, 2.0),
        (2, 3, HTTPStatusError, retry.delay_for(2, None)),
    ]


def test_on_retry_is_not_called_when_the_first_attempt_succeeds() -> None:
    """③: 재시도 없이 성공하면 on_retry를 부르지 않는다."""
    events: list[RetryEvent] = []
    with client_with_on_retry([answer("a")], on_retry=events.append) as run:
        run.client.chat(MESSAGES)
    assert events == []
    assert run.sleep.calls == []


def test_on_retry_is_not_called_for_errors_that_are_not_retried() -> None:
    """③: 재시도 대상이 아닌 400은 바로 올라가고 on_retry를 부르지 않는다."""
    events: list[RetryEvent] = []
    with client_with_on_retry([error_response(400, "nope")], on_retry=events.append) as run:
        error = error_from(run)
    assert isinstance(error, HTTPStatusError)
    assert events == []
    assert run.sleep.calls == []
    assert len(run.fake.requests) == 1


def test_on_retry_is_called_once_per_retry_when_attempts_are_exhausted() -> None:
    """③: 소진되면 재시도한 만큼(max_attempts - 1)만 부르고, 마지막 실패에서는 부르지 않는다."""
    retry = RetryPolicy(max_attempts=3)
    events: list[RetryEvent] = []
    script = [error_response(503, "server error") for _ in range(3)]
    with client_with_on_retry(script, retry=retry, on_retry=events.append) as run:
        error = error_from(run)
    assert isinstance(error, RetryExhaustedError)
    assert [event.attempt for event in events] == [1, 2]
    assert run.sleep.calls == [0.5, 1.0]


def test_on_retry_exception_propagates_and_skips_sleep() -> None:
    """③: on_retry가 올린 예외는 chat()에서 그대로 나오고 sleep·재요청은 하지 않는다."""
    script = [error_response(429, "slow down"), answer("a")]
    with (
        client_with_on_retry(script, on_retry=fail_on_retry) as run,
        pytest.raises(CallbackFailure),
    ):
        run.client.chat(MESSAGES)
    assert run.sleep.calls == []
    assert len(run.fake.requests) == 1


def test_from_provider_forwards_on_retry_to_the_client() -> None:
    """③: from_provider(..., on_retry=f)로 만든 클라이언트도 이벤트를 받는다(kwargs로 넘어감)."""
    events: list[RetryEvent] = []
    script = [error_response(429, "slow down"), answer("a")]
    with provider_for(EXAONE, script, on_retry=events.append) as (client, _):
        client.chat(MESSAGES)
    assert [event.attempt for event in events] == [1]


def test_retry_event_is_frozen() -> None:
    """③: RetryEvent는 frozen dataclass다."""
    event = RetryEvent(attempt=1, max_attempts=3, error=LLMConnectError("x"), delay_s=0.5)
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.attempt = 2  # type: ignore[misc]


def test_retry_event_is_in_the_public_all_list() -> None:
    """③: RetryEvent는 llm_adapters.__all__에 있고 공개 진입점에서 같은 객체다."""
    assert "RetryEvent" in llm_adapters.__all__
    assert llm_adapters.RetryEvent is RetryEvent


# ---------- ④ ChatClient.model ----------


def test_client_model_is_the_constructor_argument() -> None:
    """④: ChatClient.model은 생성자에 넘긴 모델 이름이다."""
    with client_for([answer("a")]) as run:
        assert run.client.model == MODEL


def test_client_model_is_read_only() -> None:
    """④: model에는 대입할 수 없다(setter 없음 → AttributeError)."""
    with client_for([answer("a")]) as run, pytest.raises(AttributeError):
        run.client.model = "x"  # type: ignore[misc]


def test_from_provider_model_is_the_resolved_default_model() -> None:
    """④: from_provider가 해결한 default_model이 client.model로 보인다."""
    assert EXAONE.default_model is not None
    with provider_for(EXAONE, [answer("a")]) as (client, _):
        assert client.model == EXAONE.default_model
        assert client.model == "k-exaone_v2.5"


def test_from_provider_model_is_the_explicit_model() -> None:
    """④: from_provider(spec, k, model="m").model은 "m"이다."""
    with provider_for(EXAONE, [answer("a")], model="m") as (client, _):
        assert client.model == "m"


# ---------- ⑤ from_provider(base_url=) ----------


def test_from_provider_base_url_replaces_the_spec_base_url() -> None:
    """⑤: base_url을 주면 spec.base_url 대신 그 주소로 보낸다(끝의 "/"는 없앰). spec은 그대로다."""
    with provider_for(EXAONE, [answer("a")], base_url="http://h:1/v1/") as (client, fake):
        client.chat(MESSAGES)
    assert fake.requests[0].url == "http://h:1/v1/chat/completions"
    assert EXAONE.base_url == "https://api.exaone.ai/v1"


def test_from_provider_without_base_url_uses_the_spec_base_url() -> None:
    """⑤: base_url을 생략하면 지금처럼 spec.base_url로 보낸다."""
    with provider_for(EXAONE, [answer("a")]) as (client, fake):
        client.chat(MESSAGES)
    assert fake.requests[0].url == EXAONE_CHAT_URL
