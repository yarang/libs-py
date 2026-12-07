# Changelog

## 0.1.3 (2026-12-08)

호환되는 추가. 기존 호출의 동작은 같다. 0.1.2 첫 사용처(exaone_review) 검증에서 나온 요구.

- `ChatClient.from_provider(retry=, on_retry=)`: 재시도 정책과 재시도 알림 콜백을 `base_url`처럼 키워드 전용 인자로 받는다. 기본값은 `ChatClient`와 같다(`RetryPolicy()`, `None`). `**kwargs`로 넘기던 호출도 그대로 동작한다.
- `ChatClient.model`: `close()`나 `with` 블록을 벗어난 뒤에도 읽을 수 있음을 docstring으로 보장한다(동작은 그대로다).
- `RetryEvent.error_kind`: 오류 종류 이름(`type(error).__name__`, 예: `"RateLimitError"`)을 돌려주는 읽기 전용 속성. 필드가 아니라서 생성자 인자는 바뀌지 않는다.

## 0.1.2 (2026-12-07)

호환되는 추가. 기존 호출의 동작은 같다.

- `Usage.reasoning_tokens`: usage 청크의 `completion_tokens_details.reasoning_tokens`를 담는다. 없거나 정수가 아니면 `None`(프로토콜 오류 아님).
- `RetryPolicy.retry_on_connect`: 거짓이면 첫 연결 실패(`LLMConnectError`)를 그대로 올리고 재시도하지 않는다(기본값 `True`). 상태 코드 재시도는 그대로다.
- `RetryEvent`, `ChatClient(on_retry=)`: 재시도로 기다리기 직전에 `RetryEvent(attempt, max_attempts, error, delay_s)`를 넘겨 콜백을 부른다. 콜백이 올린 예외는 그대로 퍼진다.
- `ChatClient.model`: 생성 시 정해진 모델 이름을 돌려주는 읽기 전용 속성.
- `ChatClient.from_provider(base_url=)`: `spec.base_url` 대신 쓸 주소. `spec`은 바꾸지 않는다.

## 0.1.1 (2026-12-06)

동작 변경 없음. 공개 클래스 여섯 개에 docstring을 더했다(카탈로그 설명 칸).

- `chat.openai_compat`: `ToolCall`, `Usage`, `ChatResult`.
- `providers`: `ProviderSpec`.
- `testing`: `RecordedRequest`.
- `transport`: `RetryPolicy`.

## 0.1.0 (2026-12-05)

처음 배포. 테스트 185건, 커버리지 95%.

- `chat.openai_compat.ChatClient`: OpenAI 호환 `/chat/completions`. 항상 스트림으로 받아 `ChatResult`로 모음. 고정 키(`model`·`messages`·`stream`·`stream_options`)는 `extra_body`·`overrides`로 바꿀 수 없음.
- `transport`: `RetryPolicy`(Retry-After 존중, 지수 백오프, 상한), `iter_sse_data`.
- `providers`: `ProviderSpec`, 프리셋 `EXAONE`·`OPENAI`·`OLLAMA`, `resolve_api_key`.
- `errors`: `LLMError` 계층. 서버가 오류 본문에 되돌려 보낸 API 키는 `***`로 가림.
- `testing`: `FakeTransport`, `sse_response`, `error_response`.

알려진 사항 (다음 버전에서 다룸):
- `iter_sse_data`가 `[DONE]` 수신 여부를 알려 주지 않아, `ChatClient`는 줄 끝 표식으로 판정한다. v0.2 스트림 반복자에서 전송 계층이 종료 여부를 직접 알려 주도록 정리한다.
- `_mask_secret`은 v0.4 `chat.anthropic`이 두 번째 사용처가 되면 비공개 내부 모듈로 옮긴다(구현자 재사용 제안).
