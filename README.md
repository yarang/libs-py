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

## 승격 기준

쓰는 프로젝트 2개 이상(외부 API 어댑터는 1개부터 가능), 도메인 의존 없음, 테스트와 커버리지, 시맨틱 버전과 CHANGELOG, 공개 API 문서.
