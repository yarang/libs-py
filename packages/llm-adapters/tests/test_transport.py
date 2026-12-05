"""§4-2 `transport`: RetryPolicy와 delay_for(AC-14), iter_sse_data(AC-15) (행 R1)."""

import dataclasses
from collections.abc import Iterator

import pytest

from llm_adapters.transport import RetryPolicy, iter_sse_data

# ---------- AC-14: RetryPolicy.delay_for ----------


def test_retry_policy_defaults_match_the_contract() -> None:
    """§4-2: RetryPolicy 기본값은 3회, 0.5초, 60초, 재시도 상태 {429,500,502,503,504}다."""
    policy = RetryPolicy()
    assert policy.max_attempts == 3
    assert policy.base_delay_s == 0.5
    assert policy.max_delay_s == 60.0
    assert policy.retry_on_status == frozenset({429, 500, 502, 503, 504})


def test_retry_policy_is_frozen() -> None:
    """§4-2: RetryPolicy는 frozen dataclass다."""
    policy = RetryPolicy()
    with pytest.raises(dataclasses.FrozenInstanceError):
        policy.max_attempts = 5  # type: ignore[misc]


def test_delay_for_returns_numeric_retry_after_as_seconds() -> None:
    """AC-14: 숫자 Retry-After는 그 값(초)을 그대로 돌려준다."""
    assert RetryPolicy().delay_for(1, "7") == 7.0


def test_delay_for_numeric_retry_after_wins_over_backoff() -> None:
    """AC-14: 숫자 Retry-After가 있으면 지수 백오프 대신 그 값을 쓴다."""
    policy = RetryPolicy(base_delay_s=10.0)
    assert policy.delay_for(3, "2") == 2.0  # 백오프라면 40.0


@pytest.mark.parametrize(
    "retry_after",
    [None, "Wed, 21 Oct 2015 07:28:00 GMT", "abc", "12s", ""],
    ids=["none", "http-date", "not-a-number", "number-with-unit", "empty"],
)
def test_delay_for_uses_exponential_backoff_when_retry_after_is_not_numeric(
    retry_after: str | None,
) -> None:
    """AC-14: Retry-After가 없음, HTTP-date, 잘못된 값이면 base_delay_s * 2 ** (attempt - 1)."""
    policy = RetryPolicy(base_delay_s=0.5)
    assert policy.delay_for(1, retry_after) == 0.5
    assert policy.delay_for(2, retry_after) == 1.0
    assert policy.delay_for(3, retry_after) == 2.0
    assert policy.delay_for(4, retry_after) == 4.0


def test_delay_for_backoff_is_clamped_to_max_delay() -> None:
    """AC-14: 백오프 결과가 max_delay_s를 넘으면 max_delay_s로 자른다."""
    policy = RetryPolicy(base_delay_s=0.5, max_delay_s=60.0)
    assert policy.delay_for(10, None) == 60.0  # 0.5 * 2**9 = 256.0 -> 60.0


def test_delay_for_honours_custom_max_delay() -> None:
    """AC-14: max_delay_s를 바꾸면 그 값 아래는 그대로, 넘으면 그 값으로 자른다."""
    policy = RetryPolicy(base_delay_s=1.0, max_delay_s=5.0)
    assert policy.delay_for(3, None) == 4.0  # 1.0 * 2**2
    assert policy.delay_for(4, None) == 5.0  # 1.0 * 2**3 = 8.0 -> 5.0


def test_delay_for_retry_after_is_clamped_to_max_delay() -> None:
    """AC-14: 숫자 Retry-After라도 결과는 [0, max_delay_s] 안이다."""
    policy = RetryPolicy(max_delay_s=60.0)
    assert policy.delay_for(1, "120") == 60.0


# ---------- AC-15: iter_sse_data ----------


def test_iter_sse_data_yields_data_payloads_in_order() -> None:
    """AC-15: "data:" 줄의 내용을 앞뒤 공백 떼고 순서대로 낸다(내용 안의 콜론은 보존)."""
    lines = [
        'data: {"id": 1, "delta": {"content": "a:b"}}',
        'data:{"id": 2}',
        "data:   spaced   ",
    ]
    assert list(iter_sse_data(lines)) == [
        '{"id": 1, "delta": {"content": "a:b"}}',
        '{"id": 2}',
        "spaced",
    ]


def test_iter_sse_data_accepts_any_iterable() -> None:
    """§4-2: lines는 Iterable[str]이라 시퀀스가 아닌 반복 가능 객체도 받는다."""
    result = iter_sse_data(line for line in ["data: a", "data: b"])
    assert isinstance(result, Iterator)
    assert list(result) == ["a", "b"]


@pytest.mark.parametrize(
    "line",
    [
        "data:",  # 빈 data
        "data:   ",  # 공백만 있는 data
        ": keep-alive",  # 주석
        ":",  # 내용 없는 주석
        "event: message",  # 다른 필드
        "id: 3",
        "retry: 100",
        "datax: 1",  # "data"로 시작하지만 다른 필드
        "",  # 빈 줄
    ],
)
def test_iter_sse_data_skips_lines_without_payload(line: str) -> None:
    """AC-15: 빈 data, 주석(":") 줄, event 등 다른 필드 줄, 빈 줄은 건너뛴다."""
    assert list(iter_sse_data([line, "data: x"])) == ["x"]


def test_iter_sse_data_stops_at_done() -> None:
    """AC-15: [DONE]을 만나면 멈춘다. [DONE] 자체와 그 뒤의 줄은 내지 않는다."""
    assert list(iter_sse_data(["data: one", "data: [DONE]", "data: two"])) == ["one"]


def test_iter_sse_data_detects_done_after_trimming() -> None:
    """AC-15: [DONE]은 앞뒤 공백을 떼고 판단한다."""
    assert list(iter_sse_data(["data:  [DONE]  ", "data: two"])) == []


@pytest.mark.parametrize("ending", ["\r\n", "\r", "\n"], ids=["crlf", "cr", "lf"])
def test_iter_sse_data_ignores_line_endings(ending: str) -> None:
    """AC-15: 줄 끝의 \r\n은 무시한다."""
    assert list(iter_sse_data([f"data: a{ending}", f"data: b{ending}"])) == ["a", "b"]
