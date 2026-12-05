# libs-py

여러 프로젝트가 함께 쓰는 Python 라이브러리 모노레포입니다. uv workspace로 관리합니다.

## 패키지

| 패키지 | 내용 | 상태 |
|---|---|---|
| `llm-adapters` | LLM 호출(OpenAI 호환·Anthropic·Ollama), 임베딩, CLI 에이전트 실행기 | v0.1.0 (OpenAI 호환 chat) |

## 다른 프로젝트에서 참조하기

패키지마다 `<패키지>-v<semver>` 태그를 붙입니다. 쓰는 쪽은 태그로 고정합니다.

```toml
# 쓰는 쪽 pyproject.toml
[project]
dependencies = ["llm-adapters"]

[tool.uv.sources]
llm-adapters = { git = "https://github.com/yarang/libs-py", tag = "llm-adapters-v0.1.0", subdirectory = "packages/llm-adapters" }
```

PEP 723 인라인 스크립트에서도 같은 방식으로 씁니다(`uv run --script <파일>`로 실행).

```python
# /// script
# requires-python = ">=3.11"
# dependencies = ["llm-adapters"]
# [tool.uv.sources]
# llm-adapters = { git = "https://github.com/yarang/libs-py", tag = "llm-adapters-v0.1.0", subdirectory = "packages/llm-adapters" }
# ///
```

저장소는 GitHub(공개, 위 주소)와 개인 Gitea에 함께 올립니다. 참조는 누구나 받을 수 있는 GitHub 주소를 씁니다.

## 카탈로그

공개 API 목록은 [`CATALOG.md`](CATALOG.md)(사람·Grep용)와 `catalog.json`(스크립트용)에 있습니다. 둘 다 소스에서 만드는 파일이라 직접 고치지 않습니다.

```bash
uv run python tools/catalog.py generate   # 공개 API를 바꾼 뒤
uv run python tools/catalog.py check      # 최신인지 검사 (패키지 테스트 test_catalog_fresh.py가 부름)
```

검색어(`keywords`)와 사용처(`used-by`)는 패키지 `pyproject.toml`의 `[tool.libs-py]`에 적습니다. 태그를 붙일 때 wiki MCP `internal-libs` 도메인에도 동기화합니다([절차](docs/designs/2026-12-05-catalog-tool.md#7-wiki-동기화-절차-태그-때)).

## 버전 규칙

- 0.x 동안은 minor(0.1 → 0.2)에서 호환성이 깨질 수 있습니다. 깨지는 변경은 패키지 CHANGELOG의 「깨지는 변경」 절에 적습니다. 1.0은 쓰는 곳이 2개 이상이고 API가 한 번 이상 안정된 뒤에 붙입니다.
- 쓰는 쪽이 태그를 직접 올립니다(자동 갱신 없음). 깨지는 변경을 낼 때는 카탈로그의 사용처(`used-by`)를 보고 사용처를 고치는 작업을 함께 계획합니다.
- TypeScript·Rust 공용 라이브러리는 첫 승격 후보가 생길 때 같은 구조의 `libs-ts`·`libs-rs` 저장소로 만듭니다.

## 승격 기준

쓰는 프로젝트 2개 이상(외부 API 어댑터는 1개부터 가능), 도메인 의존 없음, 테스트와 커버리지, 시맨틱 버전과 CHANGELOG, 공개 API 문서(docstring 첫 줄이 카탈로그 설명이 됩니다), `[tool.libs-py]` 검색어, 카탈로그 최신성 테스트(`tests/test_catalog_fresh.py`).
