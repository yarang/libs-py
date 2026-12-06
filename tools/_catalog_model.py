"""카탈로그 도구의 상수·예외·중간 모델 (설계서 docs/designs/2026-12-05-catalog-tool.md §3).

세 출력(`catalog.json`·`CATALOG.md`·wiki 노트)은 모두 여기의 중간 모델
(`Catalog` → `Package` → `Module` → `PublicName`)에서 렌더링된다.
표준 라이브러리만 쓰며 다른 내부 모듈에 의존하지 않는다.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

# ---------- 상수·예외 ----------

SCHEMA = 1
REPOSITORY = "https://github.com/yarang/libs-py"
GENERATED_BY = "libs-py/tools/catalog.py"
GUIDE = "uv run python tools/catalog.py generate"
STALE = "카탈로그가 최신이 아닙니다"
SYNTAX_ERROR = "구문 오류"
UNSAFE_VALUE = "쓸 수 없는 문자가 든 값"
# 노트 태그는 YAML 흐름 목록(`["a", "b"]`)이다. 태그마다 큰따옴표로 감싸지만, §3-8 계약대로
# 이 문자들은 keywords·used-by 값에 쓰지 않는다(역슬래시는 따옴표가 이스케이프하므로 보지 않는다).
TAG_UNSAFE = ',[]"\n\r'
ID_CONFLICT = "노트 id 충돌"
CATALOG_JSON = "catalog.json"
CATALOG_MD = "CATALOG.md"
# 도구 파일 기준 저장소 루트(`tools/`의 부모). 진입점과 같은 디렉터리에 있으므로 값이 같다.
DEFAULT_ROOT = Path(__file__).resolve().parents[1]
MD_TITLE = "# libs-py 카탈로그"
MD_NOTICE = (
    "> 자동 생성 파일입니다. 고치지 말고 `uv run python tools/catalog.py generate`로 만드세요."
)
TABLE_HEADER = ("| 이름 | 종류 | 설명 |", "|---|---|---|")
BASE_TAGS = ("internal-libs", "libs-py")
NOTE_ID_PREFIX = "libs-py"
MAX_NOTE_ID = 80
NOTE_ID_CUT = MAX_NOTE_ID - 1


class CatalogError(Exception):
    """소스·메타데이터를 읽을 수 없어 카탈로그를 만들지 못할 때."""


# ---------- 중간 모델 ----------

Kind = Literal["function", "class", "constant", "reexport"]


@dataclass(frozen=True, slots=True)
class PublicName:
    """공개 이름 하나. 시그니처는 `ast.unparse` 출력 그대로다(§3-7)."""

    name: str
    kind: Kind
    signature: str = ""
    summary: str = ""
    methods: tuple[str, ...] = ()
    fields: tuple[str, ...] = ()
    reexport_of: str | None = None

    def to_json(self) -> dict[str, object]:
        """reexport는 세 키만, `methods`·`fields`는 클래스에만 둔다(중복 기록하지 않는다)."""
        entry: dict[str, object] = {"name": self.name, "kind": self.kind}
        if self.kind == "reexport":
            entry["reexport_of"] = self.reexport_of
            return entry
        entry.update(signature=self.signature, summary=self.summary)
        if self.kind == "class":
            entry.update(methods=list(self.methods), fields=list(self.fields))
        return entry


@dataclass(frozen=True, slots=True)
class Module:
    """공개 모듈 하나. `path`는 저장소 루트 기준 POSIX 경로다."""

    module: str
    path: str
    summary: str
    names: tuple[PublicName, ...]

    def to_json(self) -> dict[str, object]:
        return {
            "module": self.module,
            "path": self.path,
            "summary": self.summary,
            "names": [entry.to_json() for entry in self.names],
        }


@dataclass(frozen=True, slots=True)
class Package:
    """패키지 하나. `modules`는 점 경로 이름순이다."""

    name: str
    version: str
    import_name: str
    description: str
    keywords: tuple[str, ...]
    used_by: tuple[str, ...]
    modules: tuple[Module, ...]

    @property
    def tag(self) -> str:
        return f"{self.name}-v{self.version}"

    @property
    def install(self) -> str:
        return (
            f'{self.name} = {{ git = "{REPOSITORY}", tag = "{self.tag}", '
            f'subdirectory = "packages/{self.name}" }}'
        )

    @property
    def directory(self) -> str:
        """저장소 루트 기준 패키지 디렉터리."""
        return f"packages/{self.name}"

    @property
    def root_module(self) -> Module | None:
        """패키지 `__init__`(import 이름과 같은 모듈). wiki에서 개요 노트에 합친다."""
        return next((m for m in self.modules if m.module == self.import_name), None)

    def to_json(self) -> dict[str, object]:
        return {
            "name": self.name,
            "version": self.version,
            "import": self.import_name,
            "description": self.description,
            "keywords": list(self.keywords),
            "used_by": list(self.used_by),
            "tag": self.tag,
            "install": self.install,
            "modules": [module.to_json() for module in self.modules],
        }


@dataclass(frozen=True, slots=True)
class Catalog:
    """저장소의 카탈로그. json·MD·wiki 세 출력이 함께 읽는 중간 모델이다."""

    packages: tuple[Package, ...]

    def to_json(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "repository": REPOSITORY,
            "packages": [package.to_json() for package in self.packages],
        }
