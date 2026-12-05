"""라이브러리 예외 계층 (설계서 §4-1)."""

# HTTPStatusError.detail에 보관하는 응답 본문의 최대 길이(문자 수).
_DETAIL_LIMIT = 500


class LLMError(Exception):
    """모든 라이브러리 예외의 기반."""


class MissingCredentialError(LLMError):
    """메시지에 환경변수 이름만, 값은 없음."""


class LLMConnectError(LLMError):
    """연결 실패·연결 타임아웃."""


class LLMTimeoutError(LLMError):
    """읽기 타임아웃 (스트림 청크 간격 초과)."""


class HTTPStatusError(LLMError):
    """HTTP 상태 코드 오류. detail은 응답 본문 앞 500자. Authorization 등 헤더는 넣지 않음."""

    status: int
    detail: str

    def __init__(self, message: str, *, status: int, detail: str) -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail[:_DETAIL_LIMIT]


class RateLimitError(HTTPStatusError):
    """429."""


class ContextOverflowError(HTTPStatusError):
    """400 + 본문에 "context length" 또는 "maximum context" (대소문자 무시)."""


class StreamProtocolError(LLMError):
    """스트림 시작 후 끊김, JSON이 아닌 data 줄."""


class RetryExhaustedError(LLMError):
    """재시도 횟수를 모두 소진."""

    attempts: int
    last_error: LLMError

    def __init__(self, message: str, *, attempts: int, last_error: LLMError) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.last_error = last_error
