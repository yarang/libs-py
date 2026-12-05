# llm-adapters v0.1 설계서

> 상태: 구현 완료 (2026-12-05) — `llm-adapters-v0.1.0`. 승인 2026-12-05
> 배경: [어댑터 후보 조사](../../../skills_for_work/docs/plans/2026-12-05-adapter-candidates.md) E1~E3. 첫 사용처는 `exaone_review.py`(두 사본)입니다.
> 진행 방식: 테스트(⑤)와 구현(⑥)은 zai를 직접 실행해 맡기고(`env -i` + `claude -p --agent work-standards:<역할>`, 모델 `glm-5.4`), 설계·검증·리뷰는 Claude가 합니다.

## 1. 단계 계획

`llm-adapters` 한 패키지를 버전별로 넓힙니다. 버전마다 사용처 하나를 실제로 옮겨 API를 검증한 뒤 다음으로 넘어갑니다.

| 버전 | 범위 | 검증할 사용처 (E3 순서) |
|---|---|---|
| **v0.1** | `errors`, `transport`(재시도·SSE), `providers`, `chat.openai_compat`(스트림으로 받아 결과 하나로 모음), `testing` | ① `exaone_review.py` |
| v0.2 | 진행 중 출력이 필요한 스트림 반복자, `chat.ollama`, `embeddings` | ② `llm-bench`, ③ `llm-tier-eval`, ④ `wiki-mcp` |
| v0.3 | `runner`(CLI 에이전트를 깨끗한 환경으로 실행) | `run_zai.sh` 대체, `exaone_review`의 서브프로세스 |
| v0.4 | `chat.anthropic`(`/v1/messages`, Z.ai Anthropic 호환 포함) | ⑤ `server-guardian`, `llm-router` |

v0.1에 넣지 않은 것은 첫 사용처가 쓰지 않는 기능입니다(O4: 두 번째 구현이 생길 때 추상화).

## 2. 요구사항

| ID | 요구사항 |
|---|---|
| REQ-1 | OpenAI 호환 `/chat/completions`를 호출해 본문, 추론 텍스트, 도구 호출, 종료 이유, 사용량을 하나의 결과로 돌려준다 |
| REQ-2 | 항상 스트림(`stream: true`)으로 받는다. EXAONE은 긴 추론 응답을 스트림 없이 받으면 HTTP 500을 낸다 |
| REQ-3 | 429·5xx와 연결 실패는 정책에 따라 재시도한다. `Retry-After`를 존중한다. 스트림이 시작된 뒤의 실패는 재시도하지 않는다(출력 중복 방지) |
| REQ-4 | 에러는 라이브러리 고유 타입으로 올린다. 비밀값(API 키)은 예외 메시지, `repr`, 로그 어디에도 나오지 않는다 |
| REQ-5 | 라이브러리는 키를 스스로 찾지 않는다. 호출자가 키를 넘긴다. 다만 "환경변수 또는 지정한 env 파일의 한 줄"에서 키를 읽는 도우미를 제공한다 |
| REQ-6 | 쓰는 쪽이 네트워크 없이 테스트할 수 있는 가짜 전송 계층을 함께 제공한다 |

## 3. 패키지 구조

```
packages/llm-adapters/
├── pyproject.toml          # name = "llm-adapters", requires-python >= 3.11, 의존성: httpx
├── README.md · CHANGELOG.md
├── src/llm_adapters/
│   ├── __init__.py         # 공개 이름만 다시 내보냄 (§4의 이름 전부)
│   ├── errors.py
│   ├── transport.py
│   ├── providers.py
│   ├── testing.py
│   └── chat/
│       ├── __init__.py
│       └── openai_compat.py
└── tests/
```

툴체인은 `uv`, `ruff check`·`ruff format`, `mypy --strict`, `pytest`입니다(work-standards `python-standards`).

## 4. 계약 (version 0.1.0)

### 4-1. `errors`

```python
class LLMError(Exception): ...                       # 모든 라이브러리 예외의 기반
class MissingCredentialError(LLMError): ...          # 메시지에 환경변수 이름만, 값은 없음
class LLMConnectError(LLMError): ...                 # 연결 실패·연결 타임아웃
class LLMTimeoutError(LLMError): ...                 # 읽기 타임아웃 (스트림 청크 간격 초과)
class HTTPStatusError(LLMError):
    status: int
    detail: str                                      # 응답 본문 앞 500자. Authorization 등 헤더는 넣지 않음
class RateLimitError(HTTPStatusError): ...           # 429
class ContextOverflowError(HTTPStatusError): ...     # 400 + 본문에 "context length" 또는 "maximum context" (대소문자 무시)
class StreamProtocolError(LLMError): ...             # 스트림 시작 후 끊김, JSON이 아닌 data 줄
class RetryExhaustedError(LLMError):
    attempts: int
    last_error: LLMError
```

생성자 (2026-12-05 보완, R1 테스터의 계약 문제 지적 반영):

```python
HTTPStatusError(message: str, *, status: int, detail: str)        # detail은 생성자에서 앞 500자로 자른다. 하위 예외도 같음
RetryExhaustedError(message: str, *, attempts: int, last_error: LLMError)
# 나머지 예외는 Exception과 같은 생성자(message 하나)
```

### 4-2. `transport`

```python
@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 3                            # 첫 시도 포함
    base_delay_s: float = 0.5
    max_delay_s: float = 60.0
    retry_on_status: frozenset[int] = frozenset({429, 500, 502, 503, 504})

    def delay_for(self, attempt: int, retry_after: str | None) -> float: ...
    # attempt는 1부터. retry_after가 숫자(초)면 그 값, 아니면(없음·HTTP-date·잘못된 값)
    # base_delay_s * 2 ** (attempt - 1). 결과는 [0, max_delay_s]로 자른다.
    # 보완: 숫자 Retry-After에도 상한을 적용한다(서버가 큰 값을 줘도 max_delay_s까지만 기다림).
    # "2.5" 같은 소수 초도 숫자로 본다. 음수는 0으로 자른다.

def iter_sse_data(lines: Iterable[str]) -> Iterator[str]: ...
# "data:" 줄의 내용(앞뒤 공백 제거)을 차례로 낸다. 빈 data, 주석(":"로 시작), 다른 필드 줄은 건너뛴다.
# "[DONE]"을 만나면 멈춘다. 줄 끝 \r\n은 무시한다.
```

### 4-3. `providers`

```python
@dataclass(frozen=True, slots=True)
class ProviderSpec:
    name: str
    base_url: str                                    # 끝의 "/"는 생성 시(__post_init__) 없앤다. "https://x/v1/" → "https://x/v1"
    key_env: str                                     # 키를 담는 환경변수 "이름"
    default_model: str | None = None
    extra_body: Mapping[str, Any] = field(default_factory=dict)  # 요청 본문에 늘 넣을 값

EXAONE: ProviderSpec   # name="exaone", base_url="https://api.exaone.ai/v1", key_env="EXAONE_API_KEY", default_model="k-exaone_v2.5"
OPENAI: ProviderSpec   # name="openai", base_url="https://api.openai.com/v1", key_env="OPENAI_API_KEY", default_model=None
OLLAMA: ProviderSpec   # name="ollama", default_model=None, base_url="http://localhost:11434/v1", key_env="OLLAMA_API_KEY" (키 없으면 빈 문자열 허용, §4-3 아래)
# DGX·vLLM·Spark처럼 주소가 환경마다 다른 것은 프리셋을 두지 않고 ProviderSpec을 직접 만든다.
# Z.ai는 지금 Anthropic 호환 경로만 확인되어 v0.4에서 추가한다.

def resolve_api_key(
    spec: ProviderSpec,
    *,
    environ: Mapping[str, str],
    env_file: Path | None = None,
    allow_empty: bool = False,
) -> str: ...
# 1) environ[spec.key_env]가 비어 있지 않으면 그 값.
# 2) env_file이 있으면 "KEY=값" 또는 "export KEY=값" 형식에서 spec.key_env 줄 하나만 쓴다.
#    다른 줄의 값은 저장하거나 돌려주지 않는다. 값 양끝의 따옴표(' 또는 ")는 벗긴다.
# 3) 없으면 allow_empty=True일 때 "", 아니면 MissingCredentialError(메시지에 spec.key_env 이름만).
# 보완: env_file이 존재하지 않으면 읽지 않고 3)으로 간다(OSError를 올리지 않음).
#       해당 줄의 값이 비었으면("KEY=") 없는 것으로 본다. 같은 키가 여러 줄이면 첫 줄.
# environ을 인자로 받는 이유: os.environ 직접 접근을 막아 테스트에서 교체할 수 있게(의존성 주입).
```

### 4-4. `chat.openai_compat`

```python
@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: str                                   # 스트림 조각을 이어 붙인 JSON 문자열 (파싱하지 않음)

@dataclass(frozen=True, slots=True)
class Usage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None

@dataclass(frozen=True, slots=True)
class ChatResult:
    content: str
    reasoning: str                                   # delta.reasoning_content, 없으면 delta.reasoning
    tool_calls: tuple[ToolCall, ...]
    finish_reason: str | None
    usage: Usage
    model: str | None                                # 응답 청크의 model 값(있으면)
    ttft_s: float | None                             # 요청 시작부터 첫 content·reasoning 조각까지
    elapsed_s: float

class ChatClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout_s: float = 900.0,                    # 읽기 타임아웃 = 스트림 청크 간격
        connect_timeout_s: float = 10.0,
        retry: RetryPolicy = RetryPolicy(),
        extra_body: Mapping[str, Any] | None = None,
        http_client: httpx.Client | None = None,     # 주입 시 close()는 닫지 않음 (호출자 소유)
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None: ...

    @classmethod
    def from_provider(cls, spec: ProviderSpec, api_key: str, *, model: str | None = None, **kwargs: Any) -> "ChatClient": ...
    # model이 없으면 spec.default_model, 그것도 없으면 ValueError. spec.extra_body를 extra_body 기본값으로.

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: Any = "auto",
        max_tokens: int | None = None,
        temperature: float | None = None,
        overrides: Mapping[str, Any] | None = None,  # 요청 본문에 마지막으로 덮어쓸 값
    ) -> ChatResult: ...

    def close(self) -> None: ...
    def __enter__(self) -> "ChatClient": ...
    def __exit__(self, *exc: object) -> None: ...
    def __repr__(self) -> str: ...                   # base_url과 model만. api_key는 절대 포함하지 않음
```

보완 (2026-12-05, R2 테스터의 계약 문제 지적 반영):

- **요청:** `POST {base_url}/chat/completions`. `ChatClient`도 `base_url` 끝의 "/"를 없앤다. `api_key`가 빈 문자열이면 `Authorization` 헤더를 보내지 않는다(Ollama).
- **고정 키:** 조립이 끝난 뒤 `model`·`messages`·`stream: true`·`stream_options.include_usage: true`를 다시 넣어, `extra_body`·`overrides`가 이 넷을 바꾸지 못하게 한다(REQ-2). 그 밖의 키는 조립 순서대로 뒤가 이긴다.
- **도구 호출 조각:** OpenAI 표준 경로 `choices[].delta.tool_calls[].{index, id, function.name, function.arguments}`.
- **clock 호출 시점:** 정확히 세 번 — 요청 보내기 직전, 첫 content·reasoning 조각을 받았을 때, 스트림이 끝났을 때. 재시도하면 마지막 시도 기준으로 다시 잰다. content·reasoning 조각이 없으면(도구 호출만 있어도) `ttft_s`는 None.
- **스트림 종료 판정:** `[DONE]`을 받았거나 `finish_reason`이 하나라도 왔으면 정상 종료. 둘 다 없이 끝나면 `StreamProtocolError`.
- **타임아웃:** 연결 타임아웃은 `LLMConnectError`로 재시도한다. 읽기 타임아웃(`httpx.ReadTimeout`)은 `LLMTimeoutError`로 올리고 **재시도하지 않는다**(긴 추론 응답에서 대기 시간이 배로 늘어나므로).
- **키 마스킹:** `HTTPStatusError.detail`에 서버가 api_key를 되돌려 보낸 경우, 그 문자열을 `***`로 바꾼 뒤 자른다(AC-11 확장).
- **`from_provider`의 `extra_body`:** 인자로 주면 `spec.extra_body` 위에 병합한다(같은 키는 인자가 이긴다).
- **주입하지 않은 클라이언트 종료(AC-17 후반):** 공개 API로 관찰할 수 없어 테스트하지 않고 리뷰로 확인한다.

요청 본문 조립 순서: `{"model", "messages", "stream": true, "stream_options": {"include_usage": true}}` → `extra_body` → `max_tokens`·`temperature`(None이 아니면) → `tools`·`tool_choice`(tools가 있으면) → `overrides`. 요청 URL은 `{base_url}/chat/completions`, 헤더는 `Authorization: Bearer <api_key>`, `Content-Type: application/json`.

### 4-5. `testing`

```python
@dataclass
class RecordedRequest:
    method: str
    url: str
    headers: Mapping[str, str]
    json: Any                                        # 본문이 없거나 JSON이 아니면 None

class FakeTransport:
    """httpx.MockTransport를 감싸, 미리 정한 응답·예외를 차례로 돌려주고 요청을 기록한다."""
    def __init__(self, script: Sequence[httpx.Response | Exception]) -> None: ...
    requests: list[RecordedRequest]
    def client(self) -> httpx.Client: ...            # 이 전송 계층을 쓰는 httpx.Client
    # script를 다 쓰면 AssertionError (예상보다 많이 호출됨). 그 요청도 requests에 기록한 뒤 올린다.

def sse_response(chunks: Sequence[Mapping[str, Any] | str], *, status: int = 200, done: bool = True,
                 headers: Mapping[str, str] | None = None) -> httpx.Response: ...
# 각 chunk를 "data: <json>\n\n"(json.dumps 기본 separators, ensure_ascii=False)으로(문자열이면 그대로) 이어 붙인 text/event-stream 응답. done이면 끝에 "data: [DONE]".

def error_response(status: int, body: str = "", *, headers: Mapping[str, str] | None = None) -> httpx.Response: ...
```

## 5. 인수 조건

| ID | 조건 | REQ |
|---|---|---|
| AC-1 | content 조각 여러 개가 순서대로 이어져 `ChatResult.content`가 된다 | 1 |
| AC-2 | `reasoning_content` 조각은 `reasoning`에 모인다. `reasoning_content`가 없는 청크의 `reasoning` 필드도 받는다 | 1 |
| AC-3 | 도구 호출 조각은 `index`별로 모이고, `arguments` 조각이 이어 붙는다. `id`·`name`은 처음 나온 값을 쓴다. 결과는 index 순서 | 1 |
| AC-4 | 마지막 청크의 `usage`가 `Usage`로, 마지막 `finish_reason`이 `finish_reason`으로 들어간다. 청크의 `model` 값이 `model`로 들어간다 | 1 |
| AC-5 | `ttft_s`는 첫 content 또는 reasoning 조각 시점, `elapsed_s`는 스트림 종료 시점으로, 주입한 `clock` 기준으로 계산된다. 조각이 없으면 `ttft_s`는 None | 1 |
| AC-6 | 요청 본문에 `stream: true`와 `stream_options.include_usage: true`가 늘 들어가고, §4-4의 조립 순서대로 `overrides`가 마지막에 이긴다 | 2 |
| AC-7 | 429 응답 뒤 성공하면 결과를 돌려주고, 그 사이 `sleep`이 `Retry-After` 초로 한 번 불린다 | 3 |
| AC-8 | 5xx·연결 실패가 `max_attempts`번 이어지면 `RetryExhaustedError`(attempts, last_error 포함)가 난다. `sleep` 인자는 지수 백오프이고 `max_delay_s`를 넘지 않는다 | 3 |
| AC-9 | `retry_on_status`에 없는 4xx는 재시도 없이 `HTTPStatusError`. 400 + 컨텍스트 초과 문구는 `ContextOverflowError` | 3, 4 |
| AC-10 | 200 응답의 스트림이 중간에 끊기거나 JSON이 아닌 data 줄이 오면 재시도 없이 `StreamProtocolError` | 3 |
| AC-11 | 어떤 예외의 `str()`·`repr()`에도, `ChatClient`의 `repr()`에도 api_key 문자열이 나오지 않는다 | 4 |
| AC-12 | `HTTPStatusError.detail`은 응답 본문 앞 500자를 넘지 않는다 | 4 |
| AC-13 | `resolve_api_key`: environ 값 우선 → env 파일의 해당 줄(`export ` 접두사, 따옴표 처리) → 없으면 `MissingCredentialError`(메시지에 변수 이름은 있고, 파일의 다른 줄 값은 없음). `allow_empty=True`면 "" | 5 |
| AC-14 | `RetryPolicy.delay_for`: 숫자 `Retry-After`는 그 값, HTTP-date·잘못된 값·None은 지수 백오프, 결과는 [0, max_delay_s] | 3 |
| AC-15 | `iter_sse_data`: 빈 data, 주석 줄, `event:` 등 다른 필드를 건너뛰고 `[DONE]`에서 멈춘다 | 1 |
| AC-16 | `FakeTransport`는 script 순서대로 응답·예외를 내고 요청(메서드, URL, 헤더, JSON 본문)을 기록한다. script를 넘겨 호출하면 AssertionError | 6 |
| AC-17 | 주입한 `http_client`는 `close()`·`with` 종료 후에도 닫히지 않는다. 주입하지 않았으면 닫힌다 | 6 |
| AC-18 | `from_provider`는 spec의 base_url·default_model·extra_body를 쓰고, model이 둘 다 없으면 ValueError | 1 |

모든 테스트는 네트워크를 쓰지 않습니다(`FakeTransport` 사용). 시간은 `clock`·`sleep` 주입으로 다룹니다.

## 6. 작업 분해표

| 행 | 범위 | 디렉터리 | 실행자 (⑤ / ⑥) | 선행 |
|---|---|---|---|---|
| R1 | `errors`, `transport`, `providers`, `testing` (AC-13~16) | `packages/llm-adapters/` | zai / zai | — |
| R2 | `chat.openai_compat` (AC-1~12, 17, 18) | `packages/llm-adapters/` | zai / zai | R1 |

두 행이 같은 디렉터리이므로 순차로 진행합니다. ⑤의 zai 세션과 ⑥의 zai 세션은 따로 띄웁니다(컨텍스트 공유 없음). ⑤ 뒤에 Claude가 테스트와 인수 조건을 대조합니다(AC마다 테스트가 있는지, 구현 세부를 고정하지 않는지).

### 스킬 목록: `packages/llm-adapters/`

- 근거: `packages/llm-adapters/pyproject.toml` — Python 라이브러리, httpx
- 불러올 스킬: `work-standards:code-principles`, `work-standards:python-standards`, `work-standards:verify`
- zai 세션은 에이전트 정의의 미리 로드 스킬을 받지 못하므로(2026-12-05 실험), 핸드오프에 위 세 스킬을 모두 적습니다.

## 7. 의존성 변경

| 패키지 | 용도 | 그룹 |
|---|---|---|
| `httpx` (>=0.27,<1) | HTTP·스트림 | 실행 |
| `pytest`, `pytest-cov`, `ruff`, `mypy` | 테스트·검사 | dev |

④-1에서 메인 대화가 설치합니다. 설치·빌드 중 이 패키지들의 코드가 이 컴퓨터에서 실행됩니다.

## 8. 범위 밖 (v0.1)

진행 중 출력 스트림 반복자, 비동기 클라이언트, Anthropic·Ollama 네이티브 프로토콜, 임베딩, CLI 실행기, 비용 계산, 로깅 설정(라이브러리는 `logging.getLogger("llm_adapters")`에 재시도 사실만 DEBUG로 남기고 핸들러는 달지 않음).
