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
llm-adapters = { git = "ssh://git@git-ssh.agentthread.dev/yarang/libs-py.git", tag = "llm-adapters-v0.1.0", subdirectory = "packages/llm-adapters" }
```

## 승격 기준

쓰는 프로젝트 2개 이상(외부 API 어댑터는 1개부터 가능), 도메인 의존 없음, 테스트와 커버리지, 시맨틱 버전과 CHANGELOG, 공개 API 문서.
