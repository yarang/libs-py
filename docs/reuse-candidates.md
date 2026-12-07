# 재사용 후보 장부

아직 라이브러리가 아닌 재사용 후보입니다. 사용처가 2개 이상이고 같은 이유로 함께 바뀌면 승격을 검토합니다(외부 API 어댑터는 1개부터 가능).

| 후보 | 지금 위치 | 언어 | 사용처 | 출처 | 상태 |
|---|---|---|---|---|---|
| TypeSafe(jev) API 클라이언트 | `jev-mcp/src/jev_mcp/client.py`, `server-guardian/cli/llm-agent/jev_verdict.py` | Python | 2 | 어댑터 조사 A4 | 다음 패키지 후보 |
| 허브·에이전트 연결 | `ccwatch-agent/src/client.rs`, `server-guardian/cli/llm-agent/agent_client.py`, `pam-cli` | Rust·Python·TS | 허브마다 1~2 | 어댑터 조사 A5 | 전역 라이브러리 아님 — 허브별 계약 |
| wiki-mcp 수집 API 클라이언트 | `workflow_manager/src-tauri/src/netx.rs` | Rust | 1 | 어댑터 조사 A6 | 보류 |
| 지리 데이터(VWorld·Overpass 등) | `drivetest-usd-mcp` | Python | 1 | 어댑터 조사 A7 | 보류 |

## llm-adapters 개선 후보 (첫 사용처 피드백)

첫 사용처 `skills_for_work`의 `exaone_review.py` 이전(2026-12-05)에서 나온 요구입니다. 다섯 건 모두 0.1.2(2026-12-07)에 반영했습니다.

| 후보 | 근거 | 반영 |
|---|---|---|
| `Usage.reasoning_tokens` | 요약 줄의 추론 토큰을 출력 토큰으로 대신 적음 | 0.1.2 `Usage.reasoning_tokens` |
| 연결 실패 재시도 선택 | `LLMConnectError`가 늘 `max_attempts`까지 재시도돼 연결 거절이 약 30초 뒤에 끝남 | 0.1.2 `RetryPolicy.retry_on_connect` |
| 재시도 알림 | 재시도 사실을 DEBUG 로그로만 알 수 있어 사용처가 로거에 핸들러를 담 | 0.1.2 `ChatClient(on_retry=)`, `RetryEvent` |
| `ChatClient.model` 읽기 | 사용처가 모델 이름을 따로 들고 있어야 함 | 0.1.2 `ChatClient.model` |
| `from_provider(base_url=)` | `EXAONE_BASE_URL` 덮어쓰기에 `dataclasses.replace`가 필요 | 0.1.2 `from_provider(base_url=)` |

### 0.1.2 사용처 검증 피드백 (2026-12-07)

`exaone_review.py`를 0.1.2로 올리며(skills_for_work 38ae8cf) 나온 요구입니다. 반영한 다섯 건은 기대대로 동작했고 우회 코드 네 곳이 사라졌습니다. 세 건 모두 0.1.3(2026-12-08)에 반영했습니다.

| 후보 | 근거 | 반영 |
|---|---|---|
| `from_provider`에 `retry`·`on_retry` 명시 | `**kwargs`로만 받아 오타가 런타임 `TypeError`로만 드러남 | 0.1.3 `from_provider(retry=, on_retry=)` |
| `ChatClient.model` 닫은 뒤 읽기 보장 | 지금은 구현 사실(`_model`을 지우지 않음)에만 기댐 | 0.1.3 docstring·테스트로 보장 |
| `RetryEvent`의 오류 종류 이름 | 사람이 읽는 알림 줄마다 `type(event.error).__name__` 관용구가 필요 | 0.1.3 `RetryEvent.error_kind` 속성(사용처 exaone_review) |
