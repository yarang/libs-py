# 재사용 후보 장부

아직 라이브러리가 아닌 재사용 후보입니다. 사용처가 2개 이상이고 같은 이유로 함께 바뀌면 승격을 검토합니다(외부 API 어댑터는 1개부터 가능).

| 후보 | 지금 위치 | 언어 | 사용처 | 출처 | 상태 |
|---|---|---|---|---|---|
| TypeSafe(jev) API 클라이언트 | `jev-mcp/src/jev_mcp/client.py`, `server-guardian/cli/llm-agent/jev_verdict.py` | Python | 2 | 어댑터 조사 A4 | 다음 패키지 후보 |
| 허브·에이전트 연결 | `ccwatch-agent/src/client.rs`, `server-guardian/cli/llm-agent/agent_client.py`, `pam-cli` | Rust·Python·TS | 허브마다 1~2 | 어댑터 조사 A5 | 전역 라이브러리 아님 — 허브별 계약 |
| wiki-mcp 수집 API 클라이언트 | `workflow_manager/src-tauri/src/netx.rs` | Rust | 1 | 어댑터 조사 A6 | 보류 |
| 지리 데이터(VWorld·Overpass 등) | `drivetest-usd-mcp` | Python | 1 | 어댑터 조사 A7 | 보류 |
