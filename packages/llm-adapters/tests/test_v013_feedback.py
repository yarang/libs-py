"""행 A2: 0.1.2 사용처 검증 피드백 세 건 (v0.1.3). 호환되는 추가만 다룬다.

HTTP·시간은 test_chat_openai_compat.py의 FakeClock·SleepRecorder·answer과
test_v012_feedback.py의 client_with_on_retry, 그리고 llm_adapters.testing의
FakeTransport·error_response로 가짠다(네트워크 없음). 라이브러리 import는 공개 진입점
(llm_adapters)만 쓴다.

①·⑤의 새 동작(시그니처에 드러난 retry·on_retry, RetryEvent.error_kind)만 RED에서
시작한다. ②·③의 「기존처럼 동작」·「생성자는 네 인자」·「필드 불변」·「model은 닫은 뒤에도
읽힘」은 지금 코드로도 맞는 사실이라 처음부터 GREEN인 특성 테스트다(구현 뒤에도 같아야 한다).
"""

import dataclasses
import inspect
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
from test_chat_openai_compat import (
    API_KEY,
    BASE_URL,
    MESSAGES,
    MODEL,
    FakeClock,
    SleepRecorder,
    answer,
)
from test_v012_feedback import client_with_on_retry

from llm_adapters import (
    EXAONE,
    ChatClient,
    RateLimitError,
    RetryEvent,
    RetryExhaustedError,
    RetryPolicy,
    error_response,
)
from llm_adapters.testing import FakeTransport

RATE_LIMITED = RateLimitError("m", status=429, detail="")

# from_provider의 매개변수 순서. 키워드 전용 인자의 순서는 시그니처 모양(docstring·IDE 힌트)만
# 정하지만 계약이 「순서 그대로」를 요구하므로 함께 고정한다.
_FROM_PROVIDER_PARAMETERS = ["spec", "api_key", "model", "base_url", "retry", "on_retry", "kwargs"]


# ---------- 준비 도우미 (sleep 기록이 밖으로 나와야 해서 provider_for과 따로 둔다) ----------


@contextmanager
def provider_run(
    script: Sequence[httpx.Response | Exception], **kwargs: Any
) -> Iterator[tuple[ChatClient, FakeTransport, SleepRecorder]]:
    """from_provider로 만든 클라이언트와 가짜 전송 계층, sleep 기록.

    kwargs는 from_provider에 넘긴다. retry·on_retry를 생략하면 기본값이 쓰이는지도 함께 본다.
    """
    fake = FakeTransport(script)
    sleep = SleepRecorder()
    with (
        fake.client() as http_client,
        ChatClient.from_provider(
            EXAONE,
            "key",
            http_client=http_client,
            clock=FakeClock(0.0),
            sleep=sleep,
            **kwargs,
        ) as client,
    ):
        yield client, fake, sleep


# ---------- ① from_provider(retry=, on_retry=) ----------


def test_from_provider_declares_retry_and_on_retry_as_keyword_only() -> None:
    """①: retry·on_retry가 from_provider 시그니처에 base_url처럼 키워드 전용으로 드러난다."""
    params = inspect.signature(ChatClient.from_provider).parameters
    assert list(params) == _FROM_PROVIDER_PARAMETERS
    for name in ("retry", "on_retry"):
        assert params[name].kind is inspect.Parameter.KEYWORD_ONLY, name


def test_from_provider_retry_and_on_retry_defaults_match_the_constructor() -> None:
    """①: from_provider의 retry·on_retry 기본값은 ChatClient.__init__의 같은 이름 기본값과 같다."""
    factory = inspect.signature(ChatClient.from_provider).parameters
    init = inspect.signature(ChatClient.__init__).parameters
    assert factory["retry"].default == init["retry"].default
    assert factory["on_retry"].default == init["on_retry"].default


def test_from_provider_forwards_explicit_retry_and_on_retry() -> None:
    """①: retry·on_retry를 넘기면 그대로 클라이언트에 들어간다(요청 2회, 소진, 이벤트 1개)."""
    events: list[RetryEvent] = []
    script = [error_response(429, "slow down") for _ in range(2)]
    retry = RetryPolicy(max_attempts=2, base_delay_s=0)
    with (
        provider_run(script, retry=retry, on_retry=events.append) as (client, fake, sleep),
        pytest.raises(RetryExhaustedError),
    ):
        client.chat(MESSAGES)
    assert len(fake.requests) == 2
    assert [event.attempt for event in events] == [1]
    assert sleep.calls == [0.0]


def test_from_provider_without_retry_retries_with_the_default_policy() -> None:
    """①: retry를 생략한 from_provider는 기본 정책으로 429 뒤에 다시 보내 성공한다(요청 2회)."""
    script = [error_response(429, "slow down"), answer("안녕")]
    with provider_run(script) as (client, fake, sleep):
        result = client.chat(MESSAGES)
    assert result.content == "안녕"
    assert len(fake.requests) == 2
    assert sleep.calls == [RetryPolicy().base_delay_s]


def test_from_provider_without_retry_gives_up_after_three_attempts() -> None:
    """①: retry를 생략하면 기본 정책(max_attempts=3)대로 세 번까지 시도하고 소진 오류를 올린다."""
    script = [error_response(429, "slow down") for _ in range(3)]
    with (
        provider_run(script) as (client, fake, sleep),
        pytest.raises(RetryExhaustedError),
    ):
        client.chat(MESSAGES)
    assert len(fake.requests) == 3
    assert sleep.calls == [0.5, 1.0]


# ---------- ② ChatClient.model 닫은 뒤 읽기 ----------


def test_client_model_is_readable_after_the_with_block() -> None:
    """②: with 블록을 벗어난 뒤(close()가 불렸다)에도 model은 생성 인자와 같다."""
    with ChatClient(BASE_URL, API_KEY, MODEL) as client:
        pass
    assert client.model == MODEL


def test_client_model_is_readable_after_close() -> None:
    """②: close()를 부른 뒤에도 model은 생성 인자와 같다."""
    client = ChatClient(BASE_URL, API_KEY, MODEL)
    client.close()
    assert client.model == MODEL


def test_from_provider_model_is_readable_after_the_with_block() -> None:
    """②: from_provider로 만든 클라이언트도 with 블록을 벗어난 뒤에 model을 읽을 수 있다."""
    with ChatClient.from_provider(EXAONE, "key", model="m") as client:
        pass
    assert client.model == "m"


def test_from_provider_model_is_readable_after_close() -> None:
    """②: from_provider로 만든 클라이언트도 close() 뒤에 model은 해결된 default_model이다."""
    assert EXAONE.default_model is not None
    client = ChatClient.from_provider(EXAONE, "key")
    client.close()
    assert client.model == EXAONE.default_model


# ---------- ③ RetryEvent.error_kind ----------


def test_retry_event_error_kind_is_the_error_class_name() -> None:
    """③: error_kind는 error의 클래스 이름이다(필드가 아니라 읽기 전용 속성)."""
    event = RetryEvent(attempt=1, max_attempts=3, error=RATE_LIMITED, delay_s=0.0)
    assert event.error_kind == "RateLimitError"


def test_retry_event_error_kind_is_read_only() -> None:
    """③: error_kind에는 대입할 수 없다(setter 없음). 대입이 막힌 뒤 값도 그대로다.

    3.11의 frozen·slots dataclass는 필드가 아닌 이름의 대입을 super 호출로 넘겨 TypeError를
    낸다. 3.12부터는 FrozenInstanceError(AttributeError의 하위)다. 둘 다 「대입 불가」다.
    """
    event = RetryEvent(attempt=1, max_attempts=3, error=RATE_LIMITED, delay_s=0.0)
    with pytest.raises((AttributeError, TypeError)):
        event.error_kind = "x"  # type: ignore[misc]
    assert event.error_kind == "RateLimitError"


def test_retry_event_constructor_takes_only_the_four_fields() -> None:
    """③: error_kind는 생성자 인자가 아니라서 넘기면 TypeError다."""
    with pytest.raises(TypeError):
        RetryEvent(1, 3, RATE_LIMITED, 0.0, error_kind="x")  # type: ignore[call-arg]


def test_retry_event_fields_are_unchanged() -> None:
    """③: RetryEvent의 데이터클래스 필드는 넷 그대로다(error_kind는 속성이지 필드가 아니다)."""
    names = tuple(f.name for f in dataclasses.fields(RetryEvent))
    assert names == ("attempt", "max_attempts", "error", "delay_s")


@pytest.mark.parametrize(
    ("status", "expected"),
    [(429, "RateLimitError"), (503, "HTTPStatusError")],
)
def test_retry_event_error_kind_in_the_real_retry_path(status: int, expected: str) -> None:
    """③: 실제 재시도 경로의 이벤트에서 429는 RateLimitError, 503은 HTTPStatusError다."""
    events: list[RetryEvent] = []
    script = [error_response(status, "err"), answer("a")]
    with client_with_on_retry(script, on_retry=events.append) as run:
        run.client.chat(MESSAGES)
    assert [event.error_kind for event in events] == [expected]
