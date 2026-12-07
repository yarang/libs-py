# llm-adapters

LLM 호출 어댑터입니다. 여러 프로젝트에 흩어져 있던 OpenAI 호환 호출 코드(재시도·SSE 스트림·에러 처리)를 한 곳에 모읍니다.

- 설계: [v0.1 설계서](../../docs/designs/2026-12-05-llm-adapters-v0.1.md)
- 단계: v0.1 OpenAI 호환 chat → v0.2 스트림 반복자·Ollama·임베딩 → v0.3 CLI 에이전트 실행기 → v0.4 Anthropic

## 사용 예

```python
import os
from pathlib import Path
from llm_adapters import EXAONE, ChatClient, resolve_api_key

key = resolve_api_key(
    EXAONE, environ=os.environ, env_file=Path.home() / ".config/server-guardian/llm.env"
)
with ChatClient.from_provider(EXAONE, key) as client:
    result = client.chat([{"role": "user", "content": "안녕"}], max_tokens=512)
print(result.content, result.finish_reason, result.usage.completion_tokens)
```

- 항상 스트림으로 받아 `ChatResult` 하나로 모읍니다(본문, 추론, 도구 호출, 사용량, TTFT). `usage.reasoning_tokens`는 추론에 쓴 토큰 수입니다(없으면 `None`).
- `client.model`은 생성 시 정해진 모델 이름입니다(`from_provider`면 해결된 이름).
- `ChatClient.from_provider(..., base_url=...)`를 주면 프리셋의 `base_url` 대신 그 주소로 보냅니다(프리셋은 바뀌지 않습니다). `retry`·`on_retry`도 같은 방식으로 키워드 인자로 받습니다.
- 429·5xx·연결 실패는 `RetryPolicy`대로 재시도합니다. 스트림이 시작된 뒤의 실패와 읽기 타임아웃은 재시도하지 않습니다.
- 연결 실패를 재시도하지 않으려면 `RetryPolicy(retry_on_connect=False)`를 넘깁니다. 첫 `LLMConnectError`가 그대로 올라옵니다(상태 코드 재시도는 그대로).
- 재시도할 때마다 알림을 받으려면 `ChatClient(on_retry=...)`에 `RetryEvent`를 받는 콜백을 넘깁니다. 기다리기 직전에 `attempt`·`max_attempts`·`error`·`delay_s`가 들어옵니다. `event.error_kind`는 오류 종류 이름입니다(예: `RateLimitError`).
- 라이브러리는 키를 스스로 찾지 않습니다. `resolve_api_key`는 환경변수 또는 env 파일의 그 키 한 줄만 읽습니다.
- 예외는 `LLMError` 아래 계층입니다. API 키는 예외 메시지·repr·로그에 나오지 않습니다.

## 테스트에서 쓰기

```python
from llm_adapters import ChatClient
from llm_adapters.testing import FakeTransport, sse_response

fake = FakeTransport(
    [sse_response([{"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]}])]
)
client = ChatClient("https://fake/v1", "k", "m", http_client=fake.client())
assert client.chat([{"role": "user", "content": "x"}]).content == "hi"
assert fake.requests[0].json["stream"] is True
```

## 개발

```bash
cd packages/llm-adapters
uv run pytest && uv run mypy . && uv run ruff check . && uv run ruff format --check .
```
