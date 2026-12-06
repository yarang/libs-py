# 카탈로그 생성 도구 v1 (설계)

> 상태: 구현 완료 (2026-12-05). 알려진 사항 3건 해결(2026-12-06): ① 다시 내보낸 이름만 있는 모듈은 시그니처 코드 블록을 생략, ② 노트 태그를 하나하나 큰따옴표로 감싸 YAML이 `429`·`true`를 숫자·불리언으로 읽지 않게 함, ③ llm-adapters 0.1.1에서 공개 클래스 여섯 개에 docstring 보강. 남은 것: 상수(`EXAONE`·`OPENAI`·`OLLAMA`)는 docstring이 없어 설명 칸이 빔. 배경: [재사용 정보 찾기](../reuse-discovery.md)의 남은 작업 1·2.
> 진행: 작업 종류 `feature`. 테스트(zai tester) → 구현(zai developer) → 검증·리뷰·카탈로그 생성·wiki 동기화(Claude).

## 1. 목적

패키지 소스에서 공개 API 목록을 **결정적으로** 뽑아 세 곳에 둡니다.

| 산출물 | 위치 | 누가 읽나 |
|---|---|---|
| `CATALOG.md` | 저장소 루트 | 사람, Grep(zai 구현자) |
| `catalog.json` | 저장소 루트 | 스크립트, researcher |
| wiki 노트 | wiki 저장소 `wiki/internal-libs/concepts/` | wiki MCP `search_wiki`(researcher) |

소스는 **import하지 않고 `ast`로만** 읽습니다. 의존성 설치 없이 돌고, 부작용이 없습니다.

## 2. 위치와 실행

- 도구: `tools/catalog.py` (표준 라이브러리만, Python ≥ 3.11, `tomllib`·`ast`·`json`·`argparse`).
- 실행: 저장소 루트에서 `uv run python tools/catalog.py <명령>` 또는 `python3 tools/catalog.py <명령>`.
- 도구 테스트: `tools/tests/test_catalog.py`. 실행: `uv run --with pytest pytest tools/tests -q`.
- 저장소 루트: 도구 파일 위치 기준(`Path(__file__).resolve().parents[1]`). `--root <경로>`로 바꿀 수 있습니다(테스트용).

## 3. 계약

### 3-1. 명령

| 명령 | 동작 | 종료 코드 |
|---|---|---|
| `generate` | `CATALOG.md`, `catalog.json`을 새로 씁니다. 내용이 같으면 파일을 건드리지 않습니다(수정 시각 유지). | 0 |
| `check` | 메모리에서 만든 결과와 두 파일을 비교합니다. 다르거나 없으면 stderr에 `카탈로그가 최신이 아닙니다: <파일>`과 `uv run python tools/catalog.py generate`를 안내합니다. | 같으면 0, 다르면 1 |
| `wiki <디렉터리>` | 노트 파일을 `<디렉터리>`에 씁니다(§3-5). 쓴 수·바꾼 수·지운 수를 stdout 한 줄로 알립니다: `wiki: 새로 <n>, 바뀜 <n>, 그대로 <n>, 지움 <n>` | 0. 디렉터리가 없으면 2 |

공통: 패키지 소스에 문법 오류가 있으면 `<파일>: 구문 오류` 메시지로 종료 코드 2.

### 3-2. 패키지 찾기

- `packages/*/pyproject.toml`을 이름순으로 읽습니다.
- `[project]`의 `name`, `version`, `description`.
- `[tool.libs-py]`(없으면 빈 값): `keywords: list[str]`(한·영 검색어), `used-by: list[str]`(사용처, 자유 문자열).
- 소스 루트: `[tool.hatch.build.targets.wheel].packages`의 첫 항목(예: `src/llm_adapters`). 없으면 `src/<name의 '-'를 '_'로>`.
- import 이름: 소스 루트의 마지막 경로 조각(`llm_adapters`).

### 3-3. 모듈과 공개 이름

- 모듈: 소스 루트 아래 `*.py` 전부. 모듈 이름은 점 경로(`llm_adapters.chat.openai_compat`). `__init__.py`는 패키지 이름(`llm_adapters`, `llm_adapters.chat`).
- **비공개 모듈은 뺍니다:** 경로 조각 중 하나라도 `_`로 시작하면(단, `__init__.py` 제외) 목록에 넣지 않습니다(`_base_urls.py`).
- 공개 이름:
  - 모듈에 리터럴 `__all__`(list/tuple of str)이 있으면 그 순서대로 그 이름들입니다. 다시 내보낸 이름(import한 것)은 **원래 정의된 모듈을 `reexport_of`로 적고**, 시그니처는 정의된 모듈의 항목을 가리킵니다(중복 기록하지 않음).
  - `__all__`이 없으면 그 모듈에서 **정의한** 최상위 이름 중 `_`로 시작하지 않는 것(`def`, `async def`, `class`, 대문자 상수 대입 `NAME = …`/`NAME: T = …`). import한 이름, 소문자 변수, `TypeVar`는 넣지 않습니다. 소스 순서대로.
- 이름마다 담는 것:

| 칸 | 값 |
|---|---|
| `name` | 이름 |
| `kind` | `function` · `class` · `constant` |
| `signature` | 함수: `name(인자) -> 반환`(`ast.unparse`로 인자·기본값·어노테이션 재구성, 반환 어노테이션 없으면 `-> …` 생략). 클래스: `class Name(Base1, Base2)`. 상수: `NAME: 어노테이션` 또는 어노테이션 없으면 `NAME` |
| `summary` | docstring 첫 줄(앞뒤 공백 제거). 없으면 빈 문자열. 상수는 빈 문자열 |
| `methods` | 클래스만: `_`로 시작하지 않는 메서드와 `__init__`의 시그니처 목록(소스 순서). `@property`는 `name: 반환 어노테이션`으로, `@classmethod`·`@staticmethod`는 일반 시그니처로. dataclass면 `fields`에 `이름: 어노테이션[ = 기본값]` 목록을 더합니다 |
| `reexport_of` | 다시 내보낸 이름일 때만: 정의 모듈 점 경로 |

- 같은 패키지 안에서 정의 위치를 찾지 못한 다시 내보내기(외부 패키지 이름)는 `reexport_of: "<외부>"`, 시그니처 없이 둡니다.

### 3-4. `catalog.json`

```json
{
  "schema": 1,
  "repository": "https://github.com/yarang/libs-py",
  "packages": [
    {
      "name": "llm-adapters",
      "version": "0.1.0",
      "import": "llm_adapters",
      "description": "…",
      "keywords": ["…"],
      "used_by": ["…"],
      "tag": "llm-adapters-v0.1.0",
      "install": "llm-adapters = { git = \"https://github.com/yarang/libs-py\", tag = \"llm-adapters-v0.1.0\", subdirectory = \"packages/llm-adapters\" }",
      "modules": [
        {"module": "llm_adapters.errors", "path": "packages/llm-adapters/src/llm_adapters/errors.py", "summary": "<모듈 docstring 첫 줄>", "names": [ … ]}
      ]
    }
  ]
}
```

- **결정적:** 날짜·시각·절대 경로를 넣지 않습니다. 경로는 저장소 루트 기준 POSIX. `json.dumps(…, ensure_ascii=False, indent=2)` + 끝 줄바꿈. 모듈은 점 경로 이름순.
- `tag`는 `<name>-v<version>`. `repository`는 상수.

### 3-5. `CATALOG.md`

- 첫 줄 `# libs-py 카탈로그`, 다음 줄 `> 자동 생성 파일입니다. 고치지 말고 \`uv run python tools/catalog.py generate\`로 만드세요.`
- 패키지마다 `## <name> <version>`, 설명, 키워드 줄(`키워드: a, b`), 사용처 줄, 설치 코드 블록(toml, `install` 값).
- 모듈마다 `### <module>` + 모듈 요약 + 표 `| 이름 | 종류 | 설명 |`, 그 아래 `<details>` 없이 python 코드 블록 하나에 시그니처들(클래스는 메서드·필드를 4칸 들여 씀). 다시 내보낸 이름은 표에 `→ <reexport_of>`로 적고 코드 블록에는 넣지 않습니다.
- 같은 입력이면 바이트 단위로 같은 출력.

### 3-6. wiki 노트 (`wiki <디렉터리>`)

- 노트 단위: **패키지 하나에 노트 하나**(개요) + **공개 모듈 하나에 노트 하나**.
  - id: `libs-py-<패키지 이름>`, `libs-py-<패키지 이름>-<모듈 점 경로에서 import 이름을 뺀 나머지, '.'·'_'를 '-'로>`. 패키지 `__init__`은 개요 노트에 합칩니다(별도 노트 없음). 예: `libs-py-llm-adapters-chat-openai-compat`. id는 kebab-case 소문자, 80자 이하(넘으면 79자에서 자르고 끝 '-' 제거).
  - 파일: `<디렉터리>/<id>.md`.
- 프론트매터(wiki 기존 형식):
  ```
  ---
  id: <id>
  title: "<패키지> · <모듈>"            # 개요는 "<패키지> <version> (libs-py)"
  source_url: "https://github.com/yarang/libs-py/blob/<tag>/<path>"   # 개요는 패키지 디렉터리 tree 주소
  tags: ["internal-libs", "libs-py", "<패키지 이름>", "<keywords…>"]   # 태그마다 큰따옴표(YAML이 429·true를 숫자·불리언으로 읽지 않게)
  created_at: "<YYYY-MM-DD>"
  last_updated: "<YYYY-MM-DD>"
  generated_by: libs-py/tools/catalog.py
  ---
  ```
- 본문: 개요는 설명·키워드·사용처·설치 블록·모듈 목록(`[[모듈 노트 id]]` 링크). 모듈 노트는 import 줄 예(`from <module> import <공개 이름들>`), 표, 시그니처 코드 블록, `## 관련 노트`에 `[[개요 id]]`.
- 날짜: 오늘 날짜는 `--today YYYY-MM-DD`(기본 시스템 날짜). 기존 파일이 있으면 `created_at`은 그대로 둡니다. **`created_at`·`last_updated` 줄을 뺀 내용이 같으면 파일을 다시 쓰지 않습니다**(그대로).
- 지우기: `<디렉터리>`의 `*.md` 중 프론트매터에 `generated_by: libs-py/tools/catalog.py`가 있고 이번 결과에 없는 id의 파일만 지웁니다. 그 줄이 없는 파일(사람이 쓴 노트)은 건드리지 않습니다.
- 백업 파일(`*.bak*`)은 읽지도 지우지도 않습니다.

### 3-7. 보완 (2026-12-05, T1 테스터 지적 반영)

- **시그니처 문자열은 `ast.unparse` 출력 그대로**입니다: 함수는 `f"{name}({ast.unparse(node.args)})"`에 반환 어노테이션이 있으면 `f" -> {ast.unparse(node.returns)}"`. 따라서 어노테이션 있는 기본값은 `b: str='x'`(공백 없음)입니다. `async def`도 같은 형식(접두사 없음).
- 메서드 시그니처는 첫 인자(`self`·`cls`)를 **그대로 둡니다**(소스 그대로).
- 기반 클래스가 없으면 `class Name`(괄호 없음). 기반 클래스는 `ast.unparse` 그대로 쉼표+공백으로 잇습니다.
- 다시 내보낸 항목은 `{"name", "kind": "reexport", "reexport_of"}`만 담습니다(`signature`·`summary` 키 없음). 패키지 안에서 정의를 찾지 못하면 `reexport_of`는 import 문의 원래 모듈 경로(상대 import는 절대 경로로 풀어서)입니다. `"<외부>"` 글자는 쓰지 않습니다.
- `methods`·`fields`: 클래스 항목에는 늘 있고(없으면 빈 목록), 클래스가 아니면 키가 없습니다. dataclass가 아니면 `fields`는 빈 목록입니다.
- `--root`·`--today`는 하위 명령 뒤에 둡니다(`catalog.py generate --root X`).
- `check`는 최신이 아닌 파일을 **각각 한 줄씩** stderr에 적습니다. 구문 오류 메시지도 stderr입니다.
- `CATALOG.md`: 키워드 줄 `키워드: a, b`, 사용처 줄 `사용처: a, b`. 비었으면 `키워드:`·`사용처:`(뒤 공백 없음). 코드 블록의 줄은 JSON `signature` 문자열 그대로이고(`def` 접두·끝 `:` 없음), 클래스 아래 메서드·필드·property를 4칸 들여 씁니다.
- 개요 노트의 `source_url`: `https://github.com/yarang/libs-py/tree/<tag>/packages/<name>`. 패키지 `__init__`의 공개 이름은 개요 노트 본문에 표로 넣습니다.

### 3-8. 보완 (2026-12-05, T2 구현 뒤)

- 결과 id와 같은 이름의 기존 노트에 `generated_by`가 없으면(사람이 쓴 노트) 덮어쓰지 않고 stderr에 경고하며 집계에서 뺀다.
- 소스 루트가 없거나 `pyproject.toml`을 읽을 수 없으면 종료 코드 2. `[project]`의 `name`·`version`은 필수, `description`은 없으면 빈 문자열.
- `__all__`에 있지만 정의도 import도 아닌 이름은 건너뛴다. 연쇄 다시 내보내기는 첫 import 경로까지만 적는다.
- **잘린 노트 id가 다른 노트 id와 겹치면** 종료 코드 2와 `노트 id 충돌: <id>`(stderr).
- **keywords·used-by 값에 `,` `[` `]` `"` 줄바꿈이 있으면** 종료 코드 2와 `<패키지>: 쓸 수 없는 문자가 든 값: <값>`(노트 태그의 흐름 목록이 깨지기 때문).
- 구조: 진입점은 `tools/catalog.py`(명령·인자). 구현은 같은 디렉터리의 비공개 내부 모듈(`tools/_catalog_*.py`)로 나눈다. 진입점은 자기 디렉터리를 `sys.path` 앞에 명시적으로 넣어 `python -I`로 실행해도 형제 모듈을 찾는다. 파일마다 800줄 이하.

## 4. 최신성 검사(verify 연결)

- 패키지 테스트에 `packages/llm-adapters/tests/test_catalog_fresh.py`를 둡니다: 저장소 루트(테스트 파일 기준 `parents[3]`)의 `tools/catalog.py check`를 `sys.executable`로 subprocess 실행해 종료 코드 0을 단언합니다. `tools/catalog.py`가 없으면(패키지만 따로 받은 경우) `pytest.skip`.
- 그러면 `verify.sh packages/llm-adapters`의 pytest가 카탈로그 최신성까지 봅니다. 공개 API를 바꾸고 `generate`를 잊으면 verify가 차단합니다.
- 새 패키지를 만들 때도 같은 테스트 파일을 둡니다(README 승격 기준에 추가).

## 5. 인수 조건

| AC | 조건 |
|---|---|
| C-1 | `__all__`이 있는 모듈은 그 순서대로, 다시 내보낸 이름은 `reexport_of`만 담는다 |
| C-2 | `__all__`이 없으면 정의한 공개 이름만(import·소문자 변수·`_` 이름 제외) |
| C-3 | 비공개 모듈(`_x.py`, `_pkg/` 아래)은 빠진다 |
| C-4 | 함수 시그니처: 위치 전용·키워드 전용(`*`)·`*args`·`**kwargs`·기본값·어노테이션·반환을 재구성 |
| C-5 | 클래스: 기반 클래스, 공개 메서드·`__init__`, property, dataclass 필드(기본값 포함) |
| C-6 | `generate` 두 번 실행 결과가 바이트 단위로 같고, 두 번째는 파일 수정 시각을 바꾸지 않는다 |
| C-7 | `check`: 같으면 0, 소스 시그니처를 바꾸면 1과 안내 메시지, 파일이 없으면 1 |
| C-8 | `[tool.libs-py]`의 keywords·used-by가 JSON·MD·노트 태그에 들어가고, 없으면 빈 목록 |
| C-9 | `catalog.json`에 날짜·절대 경로가 없다 |
| C-10 | wiki: 새로/바뀜/그대로/지움 집계가 맞고, 날짜만 다른 경우는 그대로, `created_at` 보존 |
| C-11 | wiki: `generated_by`가 없는 파일과 `*.bak*`는 지우지 않는다 |
| C-12 | 구문 오류 소스는 종료 코드 2와 파일 경로 |
| C-13 | 노트 id 규칙(kebab-case, 80자 상한) |
| C-14 | 실제 저장소(`--root` 없이)에서 `generate` 뒤 `check`가 0 (llm-adapters로 확인) |

테스트는 `tmp_path`에 가짜 저장소(`packages/<p>/pyproject.toml` + 소스)를 만들어 `--root`로 돌립니다. C-14만 실제 저장소를 씁니다.

## 6. 행

| 행 | 범위 | 실행자 | 쓰는 곳 |
|---|---|---|---|
| T1 | 인수 테스트 + 최신성 테스트 | zai tester | `tools/tests/test_catalog.py`, `packages/llm-adapters/tests/test_catalog_fresh.py` |
| T2 | 도구 구현 | zai developer | `tools/catalog.py` + `tools/_catalog_*.py` (§3-8 구조) |
| T3 | `[tool.libs-py]` 값, `generate`, README·reuse-discovery 갱신, wiki 동기화, researcher 검색 순서 | Claude | `packages/llm-adapters/pyproject.toml`, `CATALOG.md`, `catalog.json`, 문서, wiki 저장소, skills_for_work |

## 7. wiki 동기화 절차 (태그 때)

1. libs-py: `uv run python tools/catalog.py generate` → 커밋 → 태그.
2. `uv run python tools/catalog.py wiki <wiki 저장소>/wiki/internal-libs/concepts`
3. wiki MCP `reindex`(바뀐 노트만 다시 임베딩).
4. wiki 저장소에서 `wiki/internal-libs/`만 골라 커밋(다른 변경은 섞지 않음).
5. 확인: `search_wiki("<키워드>", tag_filter="internal-libs")`.
