# 재사용 정보 찾기 (결정 기록)

> 결정: 2026-12-05. 구현은 llm-adapters v0.1 태그 뒤 별도 작업으로 진행합니다.

## 구조

재사용 정보는 Claude 조사 단계(② researcher)가 찾고, 결과를 구현 핸드오프의 `## 재사용할 것`에 경로·시그니처로 담습니다. 구현자(zai)는 MCP 도구가 없으므로 핸드오프와 저장소 안 Grep만 씁니다.

| 층 | 무엇 | 위치 | 갱신 |
|---|---|---|---|
| 원본 | docstring, `__all__`, 타입 시그니처 | 각 패키지 소스 | 구현 시 |
| 카탈로그 | 패키지·모듈, 공개 이름, 시그니처, 한 줄 설명, 키워드(한·영), 버전, 사용처, 사용 예 | `CATALOG.md` + `catalog.json` (저장소 루트) | 소스에서 스크립트로 생성. `verify`에서 최신성 검사. 태그 때 갱신 |
| 검색 인덱스 | 카탈로그 항목을 노트로 | **wiki MCP `internal-libs` 도메인** (하이브리드 검색) | 태그 때 카탈로그에서 동기화 |
| 후보 장부 | 아직 라이브러리가 아닌 코드: 구현 보고서의 「재사용 제안」, 프로젝트에 흩어진 코드 | `docs/reuse-candidates.md` | 보고서를 받을 때마다. 사용처 2개 이상이면 승격 검토 |

## researcher 검색 순서

1. 작업 저장소 안 (Grep, LSP)
2. 사내 라이브러리 (wiki `search_wiki`, 도메인 `internal-libs` / `CATALOG.md`)
3. 후보 장부 (`docs/reuse-candidates.md`)
4. 외부 (context7, PyPI)

## 남은 작업

- [x] 카탈로그 생성 스크립트와 `verify` 최신성 검사 — `tools/catalog.py`, [설계](designs/2026-12-05-catalog-tool.md)
- [x] wiki `internal-libs` 동기화 절차 — 설계 §3-6·§7
- [x] work-standards researcher 에이전트의 탐색 순서에 2·3단계 추가 (work-standards 0.3.3)
- [x] 후보 장부 초기 항목: [어댑터 후보 조사](../../skills_for_work/docs/plans/2026-12-05-adapter-candidates.md)의 A4~A7
