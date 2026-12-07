"""LLM 호출 어댑터 (v0.1). 공개 이름은 설계서 §4를 따른다."""

from llm_adapters.chat.openai_compat import ChatClient, ChatResult, ToolCall, Usage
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
from llm_adapters.providers import (
    EXAONE,
    OLLAMA,
    OPENAI,
    ProviderSpec,
    resolve_api_key,
)
from llm_adapters.testing import (
    FakeTransport,
    RecordedRequest,
    error_response,
    sse_response,
)
from llm_adapters.transport import RetryEvent, RetryPolicy, iter_sse_data

__all__ = [
    "EXAONE",
    "OLLAMA",
    "OPENAI",
    "ChatClient",
    "ChatResult",
    "ContextOverflowError",
    "FakeTransport",
    "HTTPStatusError",
    "LLMConnectError",
    "LLMError",
    "LLMTimeoutError",
    "MissingCredentialError",
    "ProviderSpec",
    "RateLimitError",
    "RecordedRequest",
    "RetryEvent",
    "RetryExhaustedError",
    "RetryPolicy",
    "StreamProtocolError",
    "ToolCall",
    "Usage",
    "error_response",
    "iter_sse_data",
    "resolve_api_key",
    "sse_response",
]
