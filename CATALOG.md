# libs-py 카탈로그
> 자동 생성 파일입니다. 고치지 말고 `uv run python tools/catalog.py generate`로 만드세요.

## llm-adapters 0.1.3

LLM 호출 어댑터: OpenAI 호환 chat, 재시도·SSE 전송 계층, provider 프리셋, 테스트용 가짜 전송 계층

키워드: LLM 호출, llm client, OpenAI 호환, openai compatible, chat completions, 스트리밍, streaming, SSE, 재시도, retry, rate limit, HTTP 429, API 키, api key, EXAONE, Ollama, 가짜 전송, fake transport, httpx
사용처: skills_for_work shared/skills/review-packet/scripts/exaone_review.py

```toml
llm-adapters = { git = "https://github.com/yarang/libs-py", tag = "llm-adapters-v0.1.3", subdirectory = "packages/llm-adapters" }
```

### llm_adapters

LLM 호출 어댑터 (v0.1). 공개 이름은 설계서 §4를 따른다.

| 이름 | 종류 | 설명 |
|---|---|---|
| EXAONE | reexport | → llm_adapters.providers |
| OLLAMA | reexport | → llm_adapters.providers |
| OPENAI | reexport | → llm_adapters.providers |
| ChatClient | reexport | → llm_adapters.chat.openai_compat |
| ChatResult | reexport | → llm_adapters.chat.openai_compat |
| ContextOverflowError | reexport | → llm_adapters.errors |
| FakeTransport | reexport | → llm_adapters.testing |
| HTTPStatusError | reexport | → llm_adapters.errors |
| LLMConnectError | reexport | → llm_adapters.errors |
| LLMError | reexport | → llm_adapters.errors |
| LLMTimeoutError | reexport | → llm_adapters.errors |
| MissingCredentialError | reexport | → llm_adapters.errors |
| ProviderSpec | reexport | → llm_adapters.providers |
| RateLimitError | reexport | → llm_adapters.errors |
| RecordedRequest | reexport | → llm_adapters.testing |
| RetryEvent | reexport | → llm_adapters.transport |
| RetryExhaustedError | reexport | → llm_adapters.errors |
| RetryPolicy | reexport | → llm_adapters.transport |
| StreamProtocolError | reexport | → llm_adapters.errors |
| ToolCall | reexport | → llm_adapters.chat.openai_compat |
| Usage | reexport | → llm_adapters.chat.openai_compat |
| error_response | reexport | → llm_adapters.testing |
| iter_sse_data | reexport | → llm_adapters.transport |
| resolve_api_key | reexport | → llm_adapters.providers |
| sse_response | reexport | → llm_adapters.testing |

### llm_adapters.chat

§4-4 `chat`: OpenAI 호환 `/chat/completions` 클라이언트. 공개 이름은 설계서 §4-4를 따른다.

| 이름 | 종류 | 설명 |
|---|---|---|
| ChatClient | reexport | → llm_adapters.chat.openai_compat |
| ChatResult | reexport | → llm_adapters.chat.openai_compat |
| ToolCall | reexport | → llm_adapters.chat.openai_compat |
| Usage | reexport | → llm_adapters.chat.openai_compat |

### llm_adapters.chat.openai_compat

§4-4 `chat.openai_compat`: OpenAI 호환 `/chat/completions` 클라이언트 (행 R2).

| 이름 | 종류 | 설명 |
|---|---|---|
| ToolCall | class | ChatResult.tool_calls에 들어가는 도구 호출 하나. |
| Usage | class | ChatResult.usage에 들어가는 토큰 사용량 집계. |
| ChatResult | class | 한 번의 chat 요청에 대한 스트림 응답을 모은 결과. |
| ChatClient | class | OpenAI 호환 `/chat/completions` 클라이언트. `with` 블록 안에서 쓰거나 끝에 close()한다. |

```python
class ToolCall
    id: str
    name: str
    arguments: str
class Usage
    prompt_tokens: int | None=None
    completion_tokens: int | None=None
    total_tokens: int | None=None
    reasoning_tokens: int | None=None
class ChatResult
    content: str
    reasoning: str
    tool_calls: tuple[ToolCall, ...]
    finish_reason: str | None
    usage: Usage
    model: str | None
    ttft_s: float | None
    elapsed_s: float
class ChatClient
    __init__(self, base_url: str, api_key: str, model: str, *, timeout_s: float=900.0, connect_timeout_s: float=10.0, retry: RetryPolicy=RetryPolicy(), extra_body: Mapping[str, Any] | None=None, http_client: httpx.Client | None=None, clock: Callable[[], float]=time.monotonic, sleep: Callable[[float], None]=time.sleep, on_retry: Callable[[RetryEvent], None] | None=None) -> None
    from_provider(cls, spec: ProviderSpec, api_key: str, *, model: str | None=None, base_url: str | None=None, retry: RetryPolicy=RetryPolicy(), on_retry: Callable[[RetryEvent], None] | None=None, **kwargs: Any) -> 'ChatClient'
    chat(self, messages: Sequence[Mapping[str, Any]], *, tools: Sequence[Mapping[str, Any]] | None=None, tool_choice: Any='auto', max_tokens: int | None=None, temperature: float | None=None, overrides: Mapping[str, Any] | None=None) -> ChatResult
    close(self) -> None
    model: str
```

### llm_adapters.errors

라이브러리 예외 계층 (설계서 §4-1).

| 이름 | 종류 | 설명 |
|---|---|---|
| LLMError | class | 모든 라이브러리 예외의 기반. |
| MissingCredentialError | class | 메시지에 환경변수 이름만, 값은 없음. |
| LLMConnectError | class | 연결 실패·연결 타임아웃. |
| LLMTimeoutError | class | 읽기 타임아웃 (스트림 청크 간격 초과). |
| HTTPStatusError | class | HTTP 상태 코드 오류. detail은 응답 본문 앞 500자. Authorization 등 헤더는 넣지 않음. |
| RateLimitError | class | 429. |
| ContextOverflowError | class | 400 + 본문에 "context length" 또는 "maximum context" (대소문자 무시). |
| StreamProtocolError | class | 스트림 시작 후 끊김, JSON이 아닌 data 줄. |
| RetryExhaustedError | class | 재시도 횟수를 모두 소진. |

```python
class LLMError(Exception)
class MissingCredentialError(LLMError)
class LLMConnectError(LLMError)
class LLMTimeoutError(LLMError)
class HTTPStatusError(LLMError)
    __init__(self, message: str, *, status: int, detail: str) -> None
class RateLimitError(HTTPStatusError)
class ContextOverflowError(HTTPStatusError)
class StreamProtocolError(LLMError)
class RetryExhaustedError(LLMError)
    __init__(self, message: str, *, attempts: int, last_error: LLMError) -> None
```

### llm_adapters.providers

provider 프리셋과 API 키 해결 (설계서 §4-3).

| 이름 | 종류 | 설명 |
|---|---|---|
| ProviderSpec | class | ChatClient.from_provider가 읽는 provider 접속 정보. |
| EXAONE | constant |  |
| OPENAI | constant |  |
| OLLAMA | constant |  |
| resolve_api_key | function | provider의 API 키를 찾는다. environ -> env 파일의 해당 줄 -> 없으면 예외(또는 ""). |

```python
class ProviderSpec
    name: str
    base_url: str
    key_env: str
    default_model: str | None=None
    extra_body: Mapping[str, Any]=field(default_factory=dict)
EXAONE
OPENAI
OLLAMA
resolve_api_key(spec: ProviderSpec, *, environ: Mapping[str, str], env_file: Path | None=None, allow_empty: bool=False) -> str
```

### llm_adapters.testing

네트워크 없이 테스트하기 위한 가짜 전송 계층 (설계서 §4-5).

| 이름 | 종류 | 설명 |
|---|---|---|
| RecordedRequest | class | FakeTransport가 받은 요청 하나의 기록. |
| FakeTransport | class | httpx.MockTransport를 감싸, 미리 정한 응답·예외를 차례로 돌려주고 요청을 기록한다. |
| sse_response | function | chunks를 이어 붙인 text/event-stream 응답을 만든다. done이면 끝에 "data: [DONE]". |
| error_response | function | 오류 상태 코드와 본문, 헤더를 가진 응답을 만든다. |

```python
class RecordedRequest
    method: str
    url: str
    headers: Mapping[str, str]
    json: Any
class FakeTransport
    __init__(self, script: Sequence[httpx.Response | Exception]) -> None
    client(self) -> httpx.Client
sse_response(chunks: Sequence[Mapping[str, Any] | str], *, status: int=200, done: bool=True, headers: Mapping[str, str] | None=None) -> httpx.Response
error_response(status: int, body: str='', *, headers: Mapping[str, str] | None=None) -> httpx.Response
```

### llm_adapters.transport

재시도 정책과 SSE 파싱 (설계서 §4-2).

| 이름 | 종류 | 설명 |
|---|---|---|
| RetryPolicy | class | ChatClient의 재시도 횟수·대기 시간·재시도할 상태 코드를 정한 정책. |
| RetryEvent | class | ChatClient가 재시도하기 직전에 on_retry로 알리는 정보. |
| iter_sse_data | function | SSE 줄들에서 data 필드의 내용만 차례로 낸다. "[DONE]"을 만나면 멈춘다. |

```python
class RetryPolicy
    delay_for(self, attempt: int, retry_after: str | None) -> float
    max_attempts: int=3
    base_delay_s: float=0.5
    max_delay_s: float=60.0
    retry_on_status: frozenset[int]=frozenset({429, 500, 502, 503, 504})
    retry_on_connect: bool=True
class RetryEvent
    error_kind: str
    attempt: int
    max_attempts: int
    error: LLMError
    delay_s: float
iter_sse_data(lines: Iterable[str]) -> Iterator[str]
```
