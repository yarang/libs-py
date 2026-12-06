# Changelog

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
