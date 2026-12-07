"""재시도 정책과 SSE 파싱 (설계서 §4-2)."""

import math
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from llm_adapters.errors import LLMError

# 2.0 ** 1024부터 float 오버플로다. 지수를 1023까지 자르면 계산 결과는 여전히
# max_delay_s 이상이라, [0, max_delay_s]로 자른 값이 달라지지 않는다.
_MAX_BACKOFF_EXPONENT = 1023

# Retry-After의 delay-seconds 형식. 정수·소수만 숫자로 본다.
# HTTP-date("Wed, 21 Oct 2015 ..."), "12s", "nan", "inf"는 숫자가 아니다.
_RETRY_AFTER_SECONDS = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")

# SSE 스트림의 끝을 알리는 data 내용.
_SSE_DONE = "[DONE]"
_SSE_DATA_FIELD = "data"


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """ChatClient의 재시도 횟수·대기 시간·재시도할 상태 코드를 정한 정책.

    max_attempts는 첫 시도를 포함한 시도 횟수의 상한이다(기본값 3은 요청을 최대 세 번
    보낸다). base_delay_s·max_delay_s는 초이고, delay_for는 재시도 전에 기다릴 초를
    [0, max_delay_s] 안에서 정한다. Retry-After가 정수나 소수로 적힌 초면 그 값을 쓰고,
    없거나 HTTP-date 같은 숫자가 아닌 값이면 지수 백오프(base_delay_s * 2 ** (attempt - 1))를
    쓴다. ChatClient는 retry_on_status에 든 상태 코드의 오류를 재시도하고, 연결 실패는
    retry_on_connect가 참일 때만 재시도한다.
    """

    max_attempts: int = 3  # 첫 시도 포함
    base_delay_s: float = 0.5
    max_delay_s: float = 60.0
    retry_on_status: frozenset[int] = frozenset({429, 500, 502, 503, 504})
    retry_on_connect: bool = True  # 거짓이면 첫 연결 실패(LLMConnectError)를 그대로 올린다

    def delay_for(self, attempt: int, retry_after: str | None) -> float:
        """attempt(1부터) 번째 재시도 전에 기다릴 초. 결과는 [0, max_delay_s] 안이다."""
        if retry_after is not None:
            seconds = _retry_after_seconds(retry_after)
            if seconds is not None:
                return _clamp(seconds, self.max_delay_s)
        return _clamp(_backoff_delay(self.base_delay_s, attempt), self.max_delay_s)


@dataclass(frozen=True, slots=True)
class RetryEvent:
    """ChatClient가 재시도하기 직전에 on_retry로 알리는 정보.

    attempt는 방금 실패한 시도 번호(1부터)이고 max_attempts는 정책의 max_attempts다.
    error는 방금 실패한 시도의 오류며 키는 이미 가려져 있다. delay_s는 다음 시도 전에
    기다릴 초(delay_for 결과)다. error_kind는 error의 오류 종류 이름이다.
    """

    attempt: int  # 방금 실패한 시도 번호(1부터)
    max_attempts: int  # 정책의 max_attempts
    error: LLMError  # 방금 실패한 시도의 오류(키는 이미 가려진 상태)
    delay_s: float  # 다음 시도 전에 기다릴 초(delay_for 결과)

    @property
    def error_kind(self) -> str:
        """error의 오류 종류 이름(예: "RateLimitError"). 읽기 전용 속성이지 필드가 아니다."""
        return type(self.error).__name__


def _retry_after_seconds(value: str) -> float | None:
    """Retry-After 값을 초로 바꾼다. 숫자가 아니면 None."""
    text = value.strip()
    if _RETRY_AFTER_SECONDS.fullmatch(text) is None:
        return None
    seconds = float(text)
    if not math.isfinite(seconds):
        return None
    return seconds


def _backoff_delay(base_delay_s: float, attempt: int) -> float:
    """지수 백오프: base_delay_s * 2 ** (attempt - 1)."""
    exponent = min(attempt - 1, _MAX_BACKOFF_EXPONENT)
    return base_delay_s * 2.0**exponent


def _clamp(seconds: float, max_delay_s: float) -> float:
    return min(max(seconds, 0.0), max_delay_s)


def iter_sse_data(lines: Iterable[str]) -> Iterator[str]:
    """SSE 줄들에서 data 필드의 내용만 차례로 낸다. "[DONE]"을 만나면 멈춘다.

    빈 data, 주석(":"로 시작) 줄, event 등 다른 필드 줄은 건너뛴다.
    """
    for line in lines:
        field, _, value = line.partition(":")
        # 내용 앞뒤의 공백과 줄 끝의 \r\n을 함께 뗀다.
        payload = value.strip()
        if field != _SSE_DATA_FIELD or not payload:
            continue
        if payload == _SSE_DONE:
            return
        yield payload
