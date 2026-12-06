"""`tools/catalog.py` 인수 테스트 (설계서 docs/designs/2026-12-05-catalog-tool.md §2~§5, 행 T1).

도구를 `sys.executable tools/catalog.py <명령> --root <가짜 저장소>`로 subprocess 실행하는
블랙박스 테스트다. 구현 내부 함수를 import하지 않는다. C-14만 실제 저장소의 복사본을 쓴다.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "catalog.py"
TODAY = "2026-01-01"
OLD_MTIME_NS = 1_000_000_000_000_000_000
GUIDE = "uv run python tools/catalog.py generate"
REPOSITORY = "https://github.com/yarang/libs-py"
GENERATED_BY = "libs-py/tools/catalog.py"
DEMO_INSTALL = (
    f'demo-pkg = {{ git = "{REPOSITORY}", tag = "demo-pkg-v1.2.3", '
    'subdirectory = "packages/demo-pkg" }'
)

# `ast.unparse` 결과(기본값 `=` 앞뒤 공백 없음). 비교 때 양쪽을 squeeze()로 맞춘다.
HELPER = "helper(a: int, /, b: str='x', *args: int, c: bool=True, **kw: Any) -> None"
FETCH = "fetch(url: str, *, timeout: float=1.0)"
CLIENT_MEMBERS = [
    "__init__(name: str, retries: int=MAX_RETRIES) -> None",
    "run(payload: bytes) -> dict[str, int]",
    "name: str",
    "from_env(env: dict[str, str]) -> Client",
    "parse(raw: str | None=None) -> bytes",
]
POINT_FIELDS = ["x: int", "y: int=0", "label: str | None=None"]
# 다시 내보내기만 하는 모듈(`demo_pkg.facade`)과 이름이 아예 없는 모듈(`demo_pkg.sub`)은
# 시그니처 코드 블록에 넣을 이름이 없다.
DEMO_MODULES = [
    "demo_pkg",
    "demo_pkg.api",
    "demo_pkg.facade",
    "demo_pkg.sub",
    "demo_pkg.sub.deep_helper",
]
NOTE_IDS = {
    "libs-py-demo-pkg",
    "libs-py-demo-pkg-api",
    "libs-py-demo-pkg-facade",
    "libs-py-demo-pkg-sub",
    "libs-py-demo-pkg-sub-deep-helper",
    "libs-py-zz-pkg",
}

# ---------- 가짜 저장소 소스 ----------

DEMO_PYPROJECT = """\
[project]
name = "demo-pkg"
version = "1.2.3"
description = "데모 패키지"

[tool.libs-py]
keywords = ["재시도", "retry"]
used-by = ["cli-agent", "mcp-server"]

[tool.hatch.build.targets.wheel]
packages = ["src/demo_pkg"]
"""

DEMO_INIT = '''\
"""데모 패키지 루트."""

from demo_pkg.api import Client, helper
from demo_pkg.sub.deep_helper import deep_helper

__all__ = ["helper", "Client", "deep_helper"]
'''

API_SOURCE = '''\
"""공개 API 모음.

둘째 줄은 요약에 들어가지 않는다.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")
cache: dict[str, int] = {}
_HIDDEN = 1
MAX_RETRIES: int = 3
DEFAULT_NAME = "x"


def helper(a: int, /, b: str = "x", *args: int, c: bool = True, **kw: Any) -> None:
    """모든 종류의 인자를 가진 함수."""


async def fetch(url: str, *, timeout: float = 1.0):
    """반환 어노테이션이 없는 async 함수."""


def _private_helper(): ...


class Client(BaseOne, BaseTwo):
    """클라이언트.

    긴 설명은 요약에 들어가지 않는다.
    """

    def __init__(self, name: str, retries: int = MAX_RETRIES) -> None:
        ...

    def run(self, payload: bytes) -> dict[str, int]:
        """실행한다."""

    def _secret(self):
        ...

    @property
    def name(self) -> str:
        ...

    @classmethod
    def from_env(cls, env: dict[str, str]) -> Client:
        ...

    @staticmethod
    def parse(raw: str | None = None) -> bytes:
        ...


@dataclass
class Point:
    """점."""

    x: int
    y: int = 0
    label: str | None = None
'''

DEEP_SOURCE = '''\
"""깊은 모듈."""

_PRIVATE = 0
NOT_EXPORTED = 1


def deep_helper():
    """깊은 도우미."""


__all__ = ("deep_helper",)
'''

# `__all__`이 import한 이름만 가리킨다: 공개 이름은 모두 `reexport`라 코드 블록에 넣을 게 없다.
FACADE_SOURCE = '''\
"""다른 모듈의 이름을 다시 내보내기만 하는 모듈."""

from demo_pkg.api import Client, helper

__all__ = ["helper", "Client"]
'''

STALE_NOTE = f"""\
---
id: libs-py-old-thing
title: "옛 노트"
tags: [internal-libs, libs-py, demo-pkg]
created_at: "2025-01-01"
last_updated: "2025-01-01"
generated_by: {GENERATED_BY}
---

본문
"""

HUMAN_NOTE = """\
---
id: human
title: "사람이 쓴 노트"
tags: [internal-libs]
created_at: "2025-01-01"
last_updated: "2025-01-01"
---

사람이 쓴 본문
"""

# 긴 이름 패키지: 노트 id가 84자가 되어 79자에서 잘리고 끝의 '-'가 떨어져야 한다.
LONG_PKG = "aaaaaaaaaa-bbbbbbbbbb-cccccccccc-dddddddddd"
LONG_IMPORT = LONG_PKG.replace("-", "_")
LONG_SUBPACKAGE = "m" * 26
LONG_ID_EXPECTED = "libs-py-aaaaaaaaaa-bbbbbbbbbb-cccccccccc-dddddddddd-" + LONG_SUBPACKAGE
KEBAB_CASE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


# ---------- 실행·읽기 도우미 ----------


def run_script(
    script: Path, *args: str, root: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """도구 스크립트를 subprocess로 실행한다. root를 주면 `--root`를 붙인다."""
    command = [sys.executable, str(script), *args]
    if root is not None:
        command += ["--root", str(root)]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def run_tool(*args: str, root: Path | None = None) -> subprocess.CompletedProcess[str]:
    """저장소의 `tools/catalog.py`를 실행한다."""
    return run_script(TOOL, *args, root=root)


def write(path: Path, content: str) -> None:
    """부모 디렉터리를 만들고 UTF-8로 쓴다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def freeze_mtime(path: Path) -> None:
    """수정 시각을 과거의 고정값으로 맞춘다. 도구가 다시 쓰면 값이 달라진다."""
    os.utime(path, ns=(OLD_MTIME_NS, OLD_MTIME_NS))


def squeeze(text: str) -> str:
    """`=` 앞뒤 공백을 없앤다.

    프롬프트 예시는 `b: str = 'x'`, `ast.unparse`는 `b: str='x'`처럼 공백이 달라
    양쪽을 같은 방식으로 정규화해 인자 구조만 비교한다.
    """
    return re.sub(r"(?<![<>=!])\s*=\s*(?!=)", "=", text)


def drop_receiver(signature: str) -> str:
    """메서드 시그니처의 첫 인자 self/cls를 덜어낸다(계약이 포함 여부를 정하지 않았다)."""
    return re.sub(r"^(\s*\w+\()(?:self|cls), ", r"\1", signature)


def load_catalog(root: Path) -> dict[str, Any]:
    return json.loads((root / "catalog.json").read_text(encoding="utf-8"))


def package_of(catalog: dict[str, Any], name: str) -> dict[str, Any]:
    for package in catalog["packages"]:
        if package["name"] == name:
            return package
    raise AssertionError(f"패키지 없음: {name}")


def module_of(catalog: dict[str, Any], package: str, module: str) -> dict[str, Any]:
    for entry in package_of(catalog, package)["modules"]:
        if entry["module"] == module:
            return entry
    raise AssertionError(f"모듈 없음: {package}.{module}")


def name_of(catalog: dict[str, Any], package: str, module: str, name: str) -> dict[str, Any]:
    for entry in module_of(catalog, package, module)["names"]:
        if entry["name"] == name:
            return entry
    raise AssertionError(f"이름 없음: {module}.{name}")


def module_section(markdown: str, module: str) -> str:
    """CATALOG.md의 `### <module>` 절(다음 `##`/`###` 머리말 앞까지)을 돌려준다."""
    header = f"### {module}\n"
    start = markdown.index(header)
    rest = markdown[start + len(header) :]
    end = re.search(r"^#{2,3} ", rest, re.MULTILINE)
    return rest[: end.start()] if end else rest


def code_block(section: str) -> str:
    """절 안의 첫 python 코드 블록 내용을 돌려준다."""
    assert "```python\n" in section, section
    return section.split("```python\n", 1)[1].split("```", 1)[0]


def frontmatter(path: Path) -> dict[str, str]:
    """노트 파일의 프론트매터를 `키: 값` 줄 dict로 읽는다(값은 따옴표 포함 원문)."""
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), text
    _, block, _ = text.split("---\n", 2)
    return dict(line.split(": ", 1) for line in block.splitlines())


def note_ids(directory: Path) -> set[str]:
    """디렉터리의 노트 id(`.md` 파일명, 백업 `*.bak*` 제외)."""
    return {path.name[:-3] for path in directory.glob("*.md") if ".bak" not in path.name}


def snapshot(directory: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(directory.iterdir())}


def run_wiki(root: Path, directory: Path, today: str = TODAY) -> subprocess.CompletedProcess[str]:
    """노트 디렉터리를 만들고 `wiki`를 실행한다."""
    directory.mkdir(parents=True, exist_ok=True)
    return run_tool("wiki", str(directory), "--today", today, root=root)


# ---------- fixture ----------


@pytest.fixture
def fake_repo(tmp_path: Path) -> Path:
    """가짜 저장소 `tmp_path/repo`.

    demo-pkg: 메타데이터, `__all__`이 있는 루트(다시 내보내기만), 공개 API 모듈, 다시 내보내기만 하는
    모듈, 이름이 없는 하위 패키지, 비공개 모듈·하위 패키지.
    zz-pkg: `[tool.libs-py]`·hatch 설정이 없는 패키지(이름순에서 뒤).
    """
    root = tmp_path / "repo"
    demo = root / "packages" / "demo-pkg"
    src = demo / "src" / "demo_pkg"
    write(demo / "pyproject.toml", DEMO_PYPROJECT)
    write(src / "__init__.py", DEMO_INIT)
    write(src / "api.py", API_SOURCE)
    write(src / "facade.py", FACADE_SOURCE)
    write(src / "_hidden.py", '"""비공개 모듈."""\n\nPUBLIC_BUT_HIDDEN = 1\n')
    write(src / "_inner" / "mod.py", "ALSO_HIDDEN = 2\n")
    write(src / "sub" / "__init__.py", '"""하위 패키지."""\n')
    write(src / "sub" / "deep_helper.py", DEEP_SOURCE)
    zz = root / "packages" / "zz-pkg"
    write(
        zz / "pyproject.toml",
        '[project]\nname = "zz-pkg"\nversion = "0.0.1"\ndescription = "메타데이터 없는 패키지"\n',
    )
    write(zz / "src" / "zz_pkg" / "__init__.py", '"""zz 루트."""\n')
    return root


@pytest.fixture
def generated(fake_repo: Path) -> Path:
    """`generate`를 한 번 돌린 가짜 저장소."""
    result = run_tool("generate", root=fake_repo)
    assert result.returncode == 0, result.stderr
    return fake_repo


@pytest.fixture
def long_repo(tmp_path: Path) -> Path:
    """패키지 이름이 길어 모듈 노트 id가 80자를 넘는 가짜 저장소."""
    root = tmp_path / "long"
    src = root / "packages" / LONG_PKG / "src" / LONG_IMPORT
    write(
        root / "packages" / LONG_PKG / "pyproject.toml",
        f'[project]\nname = "{LONG_PKG}"\nversion = "0.1.0"\ndescription = "긴 이름"\n',
    )
    write(src / "__init__.py", '"""긴 패키지."""\n')
    write(src / LONG_SUBPACKAGE / "ggggg.py", '"""모듈."""\n')
    return root


@pytest.fixture
def long_repo_with_subpackage_init(long_repo: Path) -> Path:
    """`long_repo`에 하위 패키지 `__init__.py`를 더해 그 id(78자)가 잘린 id와 겹치게 한다."""
    src = long_repo / "packages" / LONG_PKG / "src" / LONG_IMPORT
    write(src / LONG_SUBPACKAGE / "__init__.py", '"""긴 하위 패키지."""\n')
    return long_repo


# ---------- C-1~C-3: 공개 이름 ----------


def test_c1_all_module_keeps_all_order_and_marks_reexports(generated: Path) -> None:
    """C-1: `__all__`이 있는 모듈은 그 순서대로, 다시 내보낸 이름은 `reexport_of`만 담는다."""
    catalog = load_catalog(generated)
    names = module_of(catalog, "demo-pkg", "demo_pkg")["names"]
    assert [entry["name"] for entry in names] == ["helper", "Client", "deep_helper"]
    reexports = ["demo_pkg.api", "demo_pkg.api", "demo_pkg.sub.deep_helper"]
    assert [entry["reexport_of"] for entry in names] == reexports
    for entry in names:
        # 시그니처는 정의 모듈의 항목을 가리킬 뿐 중복 기록하지 않는다.
        assert not entry.get("signature")
        assert not entry.get("methods")
    defined = name_of(catalog, "demo-pkg", "demo_pkg.api", "Client")
    assert squeeze(defined["signature"]) == "class Client(BaseOne, BaseTwo)"
    assert defined["methods"]


def test_c1_tuple_all_governs_over_auto_discovery(generated: Path) -> None:
    """C-1: 튜플 `__all__`도 리터럴로 읽어 그 이름만, 정의 순서가 아니라 `__all__` 순서로 담는다."""
    names = module_of(load_catalog(generated), "demo-pkg", "demo_pkg.sub.deep_helper")["names"]
    assert [entry["name"] for entry in names] == ["deep_helper"]
    assert "reexport_of" not in names[0] or names[0]["reexport_of"] is None


def test_c2_module_without_all_lists_only_defined_public_names(generated: Path) -> None:
    """C-2: `__all__`이 없으면 정의한 공개 이름만(import·소문자 변수·TypeVar·`_` 제외)."""
    module = module_of(load_catalog(generated), "demo-pkg", "demo_pkg.api")
    assert module["path"] == "packages/demo-pkg/src/demo_pkg/api.py"
    assert module["summary"] == "공개 API 모음."
    assert [(entry["name"], entry["kind"]) for entry in module["names"]] == [
        ("MAX_RETRIES", "constant"),
        ("DEFAULT_NAME", "constant"),
        ("helper", "function"),
        ("fetch", "function"),
        ("Client", "class"),
        ("Point", "class"),
    ]
    public_names = {entry["name"] for entry in module["names"]}
    assert public_names.isdisjoint(
        {"Path", "dataclass", "Any", "TypeVar", "T", "cache", "_HIDDEN", "_private_helper"}
    )


def test_c2_constants_carry_annotation_but_no_summary(generated: Path) -> None:
    """C-2(상수): `NAME: T = …`은 `NAME: T`, `NAME = …`은 `NAME`. 상수의 summary는 빈 문자열."""
    catalog = load_catalog(generated)
    annotated = name_of(catalog, "demo-pkg", "demo_pkg.api", "MAX_RETRIES")
    plain = name_of(catalog, "demo-pkg", "demo_pkg.api", "DEFAULT_NAME")
    assert annotated["signature"] == "MAX_RETRIES: int"
    assert plain["signature"] == "DEFAULT_NAME"
    assert annotated["summary"] == "" and plain["summary"] == ""


def test_c3_private_modules_and_private_packages_are_excluded(generated: Path) -> None:
    """C-3: `_x.py`와 `_pkg/` 아래 모듈은 카탈로그 어디에도 나오지 않는다."""
    catalog = load_catalog(generated)
    assert [entry["module"] for entry in package_of(catalog, "demo-pkg")["modules"]] == DEMO_MODULES
    raw = (generated / "catalog.json").read_text(encoding="utf-8")
    assert "_hidden" not in raw
    assert "_inner" not in raw
    assert "PUBLIC_BUT_HIDDEN" not in raw
    assert "ALSO_HIDDEN" not in raw


# ---------- C-4·C-5: 시그니처 ----------


def test_c4_function_signature_reconstructs_every_argument_kind(generated: Path) -> None:
    """C-4: 위치 전용·키워드 전용(`*`)·`*args`·`**kwargs`·기본값·어노테이션·반환을 재구성한다."""
    catalog = load_catalog(generated)
    helper = name_of(catalog, "demo-pkg", "demo_pkg.api", "helper")
    assert squeeze(helper["signature"]) == HELPER
    assert helper["summary"] == "모든 종류의 인자를 가진 함수."


def test_c4_signature_omits_return_arrow_without_annotation(generated: Path) -> None:
    """C-4: 반환 어노테이션이 없으면 `->`를 붙이지 않는다. 인자가 없으면 `name()`이다."""
    catalog = load_catalog(generated)
    fetch = name_of(catalog, "demo-pkg", "demo_pkg.api", "fetch")
    assert squeeze(fetch["signature"]) == FETCH
    deep = name_of(catalog, "demo-pkg", "demo_pkg.sub.deep_helper", "deep_helper")
    assert deep["signature"] == "deep_helper()"


def test_c5_class_records_bases_public_methods_and_property(generated: Path) -> None:
    """C-5: 클래스는 기반 클래스, 공개 메서드·`__init__`, property를 소스 순서로 담는다."""
    client = name_of(load_catalog(generated), "demo-pkg", "demo_pkg.api", "Client")
    assert client["signature"] == "class Client(BaseOne, BaseTwo)"
    assert client["summary"] == "클라이언트."
    methods = [squeeze(drop_receiver(method)) for method in client["methods"]]
    assert methods == CLIENT_MEMBERS
    assert not client.get("fields")


def test_c5_dataclass_fields_include_defaults(generated: Path) -> None:
    """C-5: dataclass는 `fields`에 `이름: 어노테이션[ = 기본값]` 목록을 담는다."""
    point = name_of(load_catalog(generated), "demo-pkg", "demo_pkg.api", "Point")
    assert point["signature"].startswith("class Point")
    assert [squeeze(field) for field in point["fields"]] == POINT_FIELDS


# ---------- C-6·C-7: generate·check ----------


def test_c6_generate_twice_is_byte_identical_and_keeps_mtime(fake_repo: Path) -> None:
    """C-6: generate 두 번 실행 결과가 바이트 단위로 같고, 두 번째는 수정 시각을 바꾸지 않는다."""
    assert run_tool("generate", root=fake_repo).returncode == 0
    files = [fake_repo / "CATALOG.md", fake_repo / "catalog.json"]
    before = [path.read_bytes() for path in files]
    for path in files:
        freeze_mtime(path)
    assert run_tool("generate", root=fake_repo).returncode == 0
    assert [path.read_bytes() for path in files] == before
    assert [path.stat().st_mtime_ns for path in files] == [OLD_MTIME_NS, OLD_MTIME_NS]


def test_c7_check_returns_zero_when_catalog_is_current(generated: Path) -> None:
    """C-7: 메모리 결과와 두 파일이 같으면 check는 0이다."""
    result = run_tool("check", root=generated)
    assert result.returncode == 0, result.stderr


def test_c7_check_returns_one_with_guide_when_signature_changed(generated: Path) -> None:
    """C-7: 소스 시그니처를 바꾸면 1과 안내 메시지를 낸다."""
    api = generated / "packages" / "demo-pkg" / "src" / "demo_pkg" / "api.py"
    write(api, api.read_text(encoding="utf-8").replace("c: bool = True", "c: bool = False"))
    result = run_tool("check", root=generated)
    assert result.returncode == 1
    # 두 파일이 모두 바뀌므로 계약의 `<파일>`(단수)은 둘 중 어느 쪽이어도 된다.
    assert "카탈로그가 최신이 아닙니다:" in result.stderr
    assert GUIDE in result.stderr
    assert "catalog.json" in result.stderr or "CATALOG.md" in result.stderr


MISSING_FILES = ["catalog.json", "CATALOG.md"]


@pytest.mark.parametrize("missing", MISSING_FILES)
def test_c7_check_returns_one_when_a_catalog_file_is_missing(generated: Path, missing: str) -> None:
    """C-7: 카탈로그 파일이 없으면 1이고 stderr에 그 파일을 적어 안내한다."""
    (generated / missing).unlink()
    result = run_tool("check", root=generated)
    assert result.returncode == 1
    assert "카탈로그가 최신이 아닙니다:" in result.stderr
    assert GUIDE in result.stderr
    assert missing in result.stderr


# ---------- C-8·C-9: 메타데이터·결정성 ----------


def test_c8_packages_are_read_in_name_order_with_source_root(generated: Path) -> None:
    """§3-2: 패키지는 이름순. 소스 루트는 hatch packages 첫 항목, 없으면 `src/<name>`."""
    catalog = load_catalog(generated)
    assert [package["name"] for package in catalog["packages"]] == ["demo-pkg", "zz-pkg"]
    demo = package_of(catalog, "demo-pkg")
    assert demo["version"] == "1.2.3"
    assert demo["import"] == "demo_pkg"
    assert demo["description"] == "데모 패키지"
    assert package_of(catalog, "zz-pkg")["import"] == "zz_pkg"


def test_c8_keywords_and_used_by_reach_json_and_markdown(generated: Path) -> None:
    """C-8: `[tool.libs-py]`의 keywords·used-by가 JSON·MD에 들어가고, 없으면 빈 목록이다."""
    catalog = load_catalog(generated)
    demo = package_of(catalog, "demo-pkg")
    assert demo["keywords"] == ["재시도", "retry"]
    assert demo["used_by"] == ["cli-agent", "mcp-server"]
    zz = package_of(catalog, "zz-pkg")
    assert zz["keywords"] == []
    assert zz["used_by"] == []
    markdown = (generated / "CATALOG.md").read_text(encoding="utf-8")
    assert re.search(r"^키워드: 재시도, retry$", markdown, re.MULTILINE)
    assert "cli-agent" in markdown
    assert "mcp-server" in markdown
    assert re.search(r"^키워드:\s*$", markdown, re.MULTILINE)


def test_c8_keywords_reach_wiki_note_tags(generated: Path, tmp_path: Path) -> None:
    """C-8: 노트 태그에 keywords가 들어가고 없으면 패키지 이름까지만 남는다. 태그는 늘 큰따옴표로 감싼다."""
    notes = tmp_path / "notes"
    result = run_wiki(generated, notes)
    assert result.returncode == 0, result.stderr
    tags = '["internal-libs", "libs-py", "demo-pkg", "재시도", "retry"]'
    assert frontmatter(notes / "libs-py-demo-pkg.md")["tags"] == tags
    assert frontmatter(notes / "libs-py-demo-pkg-api.md")["tags"] == tags
    assert (
        frontmatter(notes / "libs-py-zz-pkg.md")["tags"] == '["internal-libs", "libs-py", "zz-pkg"]'
    )


@pytest.mark.parametrize(
    ("keywords_toml", "expected"),
    [
        ('keywords = ["429", "true"]', ["429", "true"]),  # YAML이 숫자·불리언으로 읽을 수 있는 값
        ("keywords = ['a\\b']", ["a\\b"]),  # TAG_UNSAFE가 막지 않는 역슬래시
    ],
    ids=["number-and-boolean-words", "backslash"],
)
def test_wiki_tags_are_quoted_so_yaml_keeps_them_as_strings(
    fake_repo: Path, tmp_path: Path, keywords_toml: str, expected: list[str]
) -> None:
    """계약 2: 모든 태그를 큰따옴표로 감싸 `429`·`true`가 숫자·불리언으로, `a\\b`가 이스케이프로 읽히지 않게 한다.

    프론트매터를 표준 라이브러리만으로 읽는다: 태그 줄의 `[...]`을 `json.loads`한다(YAML
    큰따옴표 문자열은 JSON 문자열과 호환). 모든 태그가 str이어야 한다.
    """
    original = 'keywords = ["재시도", "retry"]'
    pyproject = fake_repo / "packages" / "demo-pkg" / "pyproject.toml"
    write(pyproject, DEMO_PYPROJECT.replace(original, keywords_toml))
    notes = tmp_path / "notes"
    result = run_wiki(fake_repo, notes)
    assert result.returncode == 0, result.stderr
    for note_id in ("libs-py-demo-pkg", "libs-py-demo-pkg-api"):
        tags: Any = json.loads(frontmatter(notes / f"{note_id}.md")["tags"])
        assert tags == ["internal-libs", "libs-py", "demo-pkg", *expected]
        assert all(isinstance(tag, str) for tag in tags)


def test_c9_catalog_json_has_no_date_or_absolute_path(generated: Path) -> None:
    """C-9: catalog.json에 날짜·시각·절대 경로가 없고 경로는 루트 기준 POSIX이다."""
    raw = (generated / "catalog.json").read_text(encoding="utf-8")
    assert str(generated) not in raw
    assert not re.search(r"\d{4}-\d{2}-\d{2}", raw)
    for package in load_catalog(generated)["packages"]:
        for module in package["modules"]:
            assert module["path"].startswith("packages/")
            assert "\\" not in module["path"]


def test_c9_catalog_json_is_canonical_json(generated: Path) -> None:
    """§3-4: `json.dumps(…, ensure_ascii=False, indent=2)` + 끝 줄바꿈. 키·tag·install·모듈 순서."""
    raw = (generated / "catalog.json").read_text(encoding="utf-8")
    assert raw == json.dumps(json.loads(raw), ensure_ascii=False, indent=2) + "\n"
    assert "데모 패키지" in raw
    catalog = json.loads(raw)
    assert list(catalog) == ["schema", "repository", "packages"]
    assert catalog["schema"] == 1
    assert catalog["repository"] == REPOSITORY
    demo = package_of(catalog, "demo-pkg")
    project_keys = {"name", "version", "import", "description", "keywords", "used_by"}
    assert set(demo) == project_keys | {"tag", "install", "modules"}
    assert demo["tag"] == "demo-pkg-v1.2.3"
    assert demo["install"] == DEMO_INSTALL
    assert [entry["module"] for entry in demo["modules"]] == DEMO_MODULES


def test_catalog_md_has_contract_layout(generated: Path) -> None:
    """§3-5: CATALOG.md의 첫 두 줄, 패키지·모듈 절, 표, 시그니처 코드 블록(클래스 멤버 4칸)."""
    lines = (generated / "CATALOG.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# libs-py 카탈로그"
    assert lines[1] == (
        "> 자동 생성 파일입니다. 고치지 말고 `uv run python tools/catalog.py generate`로 만드세요."
    )
    assert "## demo-pkg 1.2.3" in lines
    assert "## zz-pkg 0.0.1" in lines
    assert f"```toml\n{DEMO_INSTALL}\n```" in "\n".join(lines)
    api = module_section("\n".join(lines), "demo_pkg.api")
    assert "공개 API 모음." in api
    assert "| 이름 | 종류 | 설명 |" in api
    code = "\n".join(squeeze(drop_receiver(line)) for line in code_block(api).splitlines())
    assert re.search(r"^(def )?" + re.escape(HELPER) + r":?$", code, re.MULTILINE)
    assert re.search(r"^(async def |def )?" + re.escape(FETCH) + r":?$", code, re.MULTILINE)
    assert re.search(r"^class Client\(BaseOne, BaseTwo\)", code, re.MULTILINE)
    assert re.search(r"^class Point", code, re.MULTILINE)
    for member in CLIENT_MEMBERS:
        assert re.search(r"^    " + re.escape(member) + r":?$", code, re.MULTILINE), member
    for field in POINT_FIELDS:
        assert re.search(r"^    " + re.escape(field) + r"$", code, re.MULTILINE), field


def test_catalog_md_lists_reexports_in_table_but_not_in_code(generated: Path) -> None:
    """§3-5: 다시 내보낸 이름은 표에 `→ <reexport_of>`로 적고 코드 블록에는 넣지 않는다.

    루트 모듈은 다시 내보낸 이름만 있으므로 코드 블록에 넣을 이름이 없고, 블록 자체를 생략한다.
    """
    markdown = (generated / "CATALOG.md").read_text(encoding="utf-8")
    root = module_section(markdown, "demo_pkg")
    assert "→ demo_pkg.api" in root
    assert "→ demo_pkg.sub.deep_helper" in root
    assert "```python" not in root


def test_catalog_md_omits_code_block_when_nothing_goes_in_it(generated: Path) -> None:
    """계약 1: 코드 블록에 넣을 이름이 없는 모듈(다시 내보내기만·이름 없음)은 블록을 통째로 생략한다.

    블록 앞의 빈 줄도 함께 빠져 빈 줄이 두 줄 연속 남지 않는다. 표는 그대로다.
    """
    markdown = (generated / "CATALOG.md").read_text(encoding="utf-8")
    facade = module_section(markdown, "demo_pkg.facade")
    assert "| helper | reexport | → demo_pkg.api |" in facade
    assert "```python" not in facade
    empty = module_section(markdown, "demo_pkg.sub")
    assert "| 이름 | 종류 | 설명 |" in empty
    assert "```python" not in empty
    assert "```python\n```" not in markdown
    assert "\n\n\n" not in markdown


# ---------- C-10·C-11·C-13: wiki 노트 ----------


def test_c10_wiki_first_run_counts_all_notes_as_new(generated: Path, tmp_path: Path) -> None:
    """C-10: 처음 실행은 패키지 개요 + 공개 모듈 노트 수만큼 '새로'로 세고 오늘 날짜를 적는다."""
    notes = tmp_path / "notes"
    result = run_wiki(generated, notes)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "wiki: 새로 6, 바뀜 0, 그대로 0, 지움 0"
    assert note_ids(notes) == NOTE_IDS
    for note_id in NOTE_IDS:
        fm = frontmatter(notes / f"{note_id}.md")
        assert fm["id"] == note_id
        assert fm["created_at"] == f'"{TODAY}"'
        assert fm["last_updated"] == f'"{TODAY}"'
        assert fm["generated_by"] == GENERATED_BY


def test_c10_wiki_unchanged_content_keeps_file_even_when_only_date_differs(
    generated: Path, tmp_path: Path
) -> None:
    """C-10: 내용이 같으면 '그대로'이다. `--today`가 달라도(날짜 줄만 차이) 다시 쓰지 않는다."""
    notes = tmp_path / "notes"
    assert run_wiki(generated, notes).returncode == 0
    for path in notes.iterdir():
        freeze_mtime(path)
    before = snapshot(notes)
    same_day = run_wiki(generated, notes)
    other_day = run_wiki(generated, notes, today="2026-02-02")
    assert same_day.stdout.strip() == "wiki: 새로 0, 바뀜 0, 그대로 6, 지움 0"
    assert other_day.stdout.strip() == "wiki: 새로 0, 바뀜 0, 그대로 6, 지움 0"
    assert snapshot(notes) == before
    assert {path.stat().st_mtime_ns for path in notes.iterdir()} == {OLD_MTIME_NS}
    assert frontmatter(notes / "libs-py-demo-pkg.md")["last_updated"] == f'"{TODAY}"'


def test_c10_wiki_changed_note_counts_as_changed_and_keeps_created_at(
    generated: Path, tmp_path: Path
) -> None:
    """C-10: 내용이 바뀐 노트만 '바뀜'으로 세고 created_at은 보존, last_updated는 오늘이 된다."""
    notes = tmp_path / "notes"
    assert run_wiki(generated, notes).returncode == 0
    api = generated / "packages" / "demo-pkg" / "src" / "demo_pkg" / "api.py"
    changed = api.read_text(encoding="utf-8").replace(
        "모든 종류의 인자를 가진 함수.", "요약이 바뀌었다."
    )
    write(api, changed)
    result = run_wiki(generated, notes, today="2026-03-03")
    assert result.stdout.strip() == "wiki: 새로 0, 바뀜 1, 그대로 5, 지움 0"
    api_note = notes / "libs-py-demo-pkg-api.md"
    assert "요약이 바뀌었다." in api_note.read_text(encoding="utf-8")
    assert frontmatter(api_note)["created_at"] == f'"{TODAY}"'
    assert frontmatter(api_note)["last_updated"] == '"2026-03-03"'
    untouched = frontmatter(notes / "libs-py-demo-pkg-sub.md")
    assert untouched["created_at"] == f'"{TODAY}"'
    assert untouched["last_updated"] == f'"{TODAY}"'


def test_c10_wiki_deletes_stale_note_and_counts_it(generated: Path, tmp_path: Path) -> None:
    """C-10(지우기): 이번 결과에 없는 id의 생성 노트만 지우고 '지움'으로 센다."""
    notes = tmp_path / "notes"
    assert run_wiki(generated, notes).returncode == 0
    write(notes / "libs-py-old-thing.md", STALE_NOTE)
    result = run_wiki(generated, notes)
    assert result.stdout.strip() == "wiki: 새로 0, 바뀜 0, 그대로 6, 지움 1"
    assert not (notes / "libs-py-old-thing.md").exists()
    assert note_ids(notes) == NOTE_IDS


def test_c11_wiki_leaves_human_notes_and_backups_alone(generated: Path, tmp_path: Path) -> None:
    """C-11: generated_by가 없는 파일과 `*.bak*`는 지우지 않고 노트로 세지도 않는다."""
    notes = tmp_path / "notes"
    notes.mkdir()
    keep = [
        (notes / "human.md", HUMAN_NOTE),
        (notes / "plain.md", "# 앞머리 없는 글\n"),
        (notes / "libs-py-old-thing.md.bak", STALE_NOTE),
        (notes / "libs-py-old-thing.bak.md", STALE_NOTE),
    ]
    for path, content in keep:
        write(path, content)
        freeze_mtime(path)
    result = run_wiki(generated, notes)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "wiki: 새로 6, 바뀜 0, 그대로 0, 지움 0"
    for path, content in keep:
        assert path.read_text(encoding="utf-8") == content
        assert path.stat().st_mtime_ns == OLD_MTIME_NS
    assert note_ids(notes) - {"human", "plain"} == NOTE_IDS


def test_c13_note_ids_are_kebab_case_of_package_and_module(generated: Path, tmp_path: Path) -> None:
    """C-13: 노트 id는 `.`·`_`를 `-`로 바꾼 소문자 kebab-case이고 80자 이하다."""
    notes = tmp_path / "notes"
    assert run_wiki(generated, notes).returncode == 0
    ids = note_ids(notes)
    assert ids == NOTE_IDS
    for note_id in ids:
        assert KEBAB_CASE.fullmatch(note_id), note_id
        assert len(note_id) <= 80


def test_c13_long_note_id_is_cut_at_79(long_repo: Path, tmp_path: Path) -> None:
    """C-13: 80자를 넘는 id는 79자에서 자르고 끝의 '-'를 없앤다. 80자 이하인 id는 그대로 둔다."""
    notes = tmp_path / "notes"
    result = run_wiki(long_repo, notes)
    assert result.returncode == 0, result.stderr
    too_long = f"libs-py-{LONG_PKG}-{LONG_SUBPACKAGE}-ggggg"
    assert len(too_long) == 84
    assert too_long not in note_ids(notes)
    assert len(LONG_ID_EXPECTED) == 78
    assert LONG_ID_EXPECTED in note_ids(notes)
    assert f"libs-py-{LONG_PKG}-{LONG_SUBPACKAGE}" in note_ids(notes)
    for note_id in note_ids(notes):
        assert KEBAB_CASE.fullmatch(note_id), note_id
        assert len(note_id) <= 80


def test_c13_truncated_id_conflict_exits_2(
    long_repo_with_subpackage_init: Path, tmp_path: Path
) -> None:
    """§3-8: 잘린 노트 id가 다른 노트 id와 겹치면 wiki는 종료 코드 2와 `노트 id 충돌: <id>`(stderr)로 끝난다."""
    notes = tmp_path / "notes"
    result = run_wiki(long_repo_with_subpackage_init, notes)
    assert result.returncode == 2, result.stderr
    # 78자 id는 잘리기 전 84자 id의 접두사이므로 `<id>`가 줄 끝에서 닫히는지까지 본다.
    conflict = rf"노트 id 충돌: {re.escape(LONG_ID_EXPECTED)}$"
    assert re.search(conflict, result.stderr, re.MULTILINE), result.stderr


def test_wiki_notes_carry_contract_frontmatter_and_body(generated: Path, tmp_path: Path) -> None:
    """§3-6: 프론트매터(id·title·source_url)와 본문(설치·모듈 링크·import 줄·표·코드·관련 노트)."""
    notes = tmp_path / "notes"
    assert run_wiki(generated, notes).returncode == 0
    overview = frontmatter(notes / "libs-py-demo-pkg.md")
    assert overview["title"] == '"demo-pkg 1.2.3 (libs-py)"'
    assert overview["source_url"] == f'"{REPOSITORY}/tree/demo-pkg-v1.2.3/packages/demo-pkg"'
    overview_body = (notes / "libs-py-demo-pkg.md").read_text(encoding="utf-8")
    assert DEMO_INSTALL in overview_body
    for module_note in ("api", "facade", "sub", "sub-deep-helper"):
        assert f"[[libs-py-demo-pkg-{module_note}]]" in overview_body
    api = frontmatter(notes / "libs-py-demo-pkg-api.md")
    assert api["title"] == '"demo-pkg · demo_pkg.api"'
    assert api["source_url"] == (
        f'"{REPOSITORY}/blob/demo-pkg-v1.2.3/packages/demo-pkg/src/demo_pkg/api.py"'
    )
    api_body = (notes / "libs-py-demo-pkg-api.md").read_text(encoding="utf-8")
    imported = re.search(r"^from demo_pkg\.api import (.+)$", api_body, re.MULTILINE)
    assert imported is not None
    for name in ("MAX_RETRIES", "helper", "fetch", "Client", "Point"):
        assert name in imported.group(1)
    assert "| 이름 | 종류 | 설명 |" in api_body
    assert "```python" in api_body
    assert "## 관련 노트" in api_body
    assert "[[libs-py-demo-pkg]]" in api_body.split("## 관련 노트", 1)[1]
    # 패키지 `__init__`은 개요에 합치므로 모듈이 없는 zz-pkg 개요에는 모듈 링크가 없다.
    assert "[[libs-py-" not in (notes / "libs-py-zz-pkg.md").read_text(encoding="utf-8")


def test_wiki_module_note_omits_signature_block_when_nothing_goes_in_it(
    generated: Path, tmp_path: Path
) -> None:
    """계약 1: wiki 모듈 노트도 같다. 다시 내보낸 이름만 있는 모듈은 import 줄 예만 남고 시그니처 블록은 없다.

    이름이 아예 없는 모듈은 python 블록이 하나도 없고, 이름이 있는 모듈은 import 줄 예와 시그니처
    블록 두 개다. 어느 노트에도 빈 블록이나 빈 줄 두 줄이 없다.
    """
    notes = tmp_path / "notes"
    assert run_wiki(generated, notes).returncode == 0
    facade = (notes / "libs-py-demo-pkg-facade.md").read_text(encoding="utf-8")
    assert facade.count("```python") == 1
    assert "```python\nfrom demo_pkg.facade import helper, Client\n```\n" in facade
    assert "| helper | reexport | → demo_pkg.api |" in facade
    sub = (notes / "libs-py-demo-pkg-sub.md").read_text(encoding="utf-8")
    assert "| 이름 | 종류 | 설명 |" in sub
    assert "```python" not in sub
    api = (notes / "libs-py-demo-pkg-api.md").read_text(encoding="utf-8")
    assert api.count("```python") == 2
    for path in notes.glob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert "```python\n```" not in text, path.name
        assert "\n\n\n" not in text, path.name


def test_wiki_returns_two_when_directory_is_missing(generated: Path) -> None:
    """§3-1: wiki의 디렉터리가 없으면 종료 코드 2."""
    result = run_tool("wiki", str(generated / "nowhere"), root=generated)
    assert result.returncode == 2


# ---------- C-12·C-14 ----------


@pytest.mark.parametrize("command", ["generate", "check", "wiki"])
def test_c12_syntax_error_exits_two_with_file_path(
    fake_repo: Path, tmp_path: Path, command: str
) -> None:
    """C-12: 구문 오류 소스는 종료 코드 2와 `<파일>: 구문 오류` 메시지로 끝난다(모든 명령 공통)."""
    write(fake_repo / "packages" / "demo-pkg" / "src" / "demo_pkg" / "broken.py", "def (:\n")
    notes = tmp_path / "notes"
    notes.mkdir()
    args = [command, str(notes)] if command == "wiki" else [command]
    result = run_tool(*args, root=fake_repo)
    assert result.returncode == 2
    assert re.search(r"broken\.py: 구문 오류", result.stdout + result.stderr)


def test_c14_real_repository_copy_generates_then_checks_clean(tmp_path: Path) -> None:
    """C-14: 실제 저장소의 packages/·tools/ 복사본에서 `--root` 없이 generate 뒤 check가 0이다."""
    real_root = Path(__file__).resolve().parents[2]
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".coverage")
    copied = tmp_path / "libs-py"
    shutil.copytree(real_root / "packages", copied / "packages", ignore=ignore)
    shutil.copytree(real_root / "tools", copied / "tools", ignore=ignore)
    script = copied / "tools" / "catalog.py"
    generated = run_script(script, "generate")
    assert generated.returncode == 0, generated.stderr
    checked = run_script(script, "check")
    assert checked.returncode == 0, checked.stderr
    package = package_of(load_catalog(copied), "llm-adapters")
    assert package["import"] == "llm_adapters"
    assert package["tag"] == f"llm-adapters-v{package['version']}"
    modules = [entry["module"] for entry in package["modules"]]
    assert "llm_adapters" in modules
    assert "llm_adapters.chat.openai_compat" in modules
    assert "llm_adapters._base_urls" not in modules
