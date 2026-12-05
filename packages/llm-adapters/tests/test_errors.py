"""§4-1 `errors`: 예외 계층과 속성 (행 R1)."""

import pytest

from llm_adapters.errors import (
    ContextOverflowError,
    HTTPStatusError,
    LLMConnectError,
    LLMError,
    LLMTimeoutError,
    MissingCredentialError,
    RateLimitError,
    RetryExhaustedError,
    StreamProtocolError,
)

LEAF_ERRORS: list[type[LLMError]] = [
    MissingCredentialError,
    LLMConnectError,
    LLMTimeoutError,
    HTTPStatusError,
    RateLimitError,
    ContextOverflowError,
    StreamProtocolError,
    RetryExhaustedError,
]


@pytest.mark.parametrize("error_cls", LEAF_ERRORS)
def test_every_library_error_is_a_subclass_of_llm_error(error_cls: type[LLMError]) -> None:
    """§4-1: 모든 라이브러리 예외는 LLMError 아래에 있다."""
    assert issubclass(error_cls, LLMError)
    assert issubclass(error_cls, Exception)


@pytest.mark.parametrize("error_cls", [RateLimitError, ContextOverflowError])
def test_rate_limit_and_context_overflow_are_http_status_errors(
    error_cls: type[HTTPStatusError],
) -> None:
    """§4-1: RateLimitError와 ContextOverflowError는 HTTPStatusError를 상속한다."""
    assert issubclass(error_cls, HTTPStatusError)


def test_connect_error_and_timeout_error_are_separate_branches() -> None:
    """§4-1: LLMConnectError와 LLMTimeoutError는 서로를 상속하지 않는 별개 예외다."""
    assert not issubclass(LLMConnectError, LLMTimeoutError)
    assert not issubclass(LLMTimeoutError, LLMConnectError)


@pytest.mark.parametrize("error_cls", [HTTPStatusError, RateLimitError, ContextOverflowError])
def test_http_status_error_exposes_status_and_detail(error_cls: type[HTTPStatusError]) -> None:
    """§4-1: HTTPStatusError(와 그 하위 예외)는 status: int, detail: str 속성을 가진다."""
    err = error_cls("429 Too Many Requests", status=429, detail='{"error": "rate limited"}')
    assert err.status == 429
    assert isinstance(err.status, int)
    assert err.detail == '{"error": "rate limited"}'
    assert isinstance(err.detail, str)


def test_retry_exhausted_error_exposes_attempts_and_last_error() -> None:
    """§4-1: RetryExhaustedError는 attempts: int, last_error: LLMError 속성을 가진다."""
    inner = LLMConnectError("connection refused")
    err = RetryExhaustedError("3 attempts failed", attempts=3, last_error=inner)
    assert err.attempts == 3
    assert isinstance(err.attempts, int)
    assert err.last_error is inner
    assert isinstance(err.last_error, LLMError)
