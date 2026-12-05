"""카탈로그 도구의 소스 읽기 (설계서 docs/designs/2026-12-05-catalog-tool.md §3-2, §3-3, §3-8).

`packages/*/pyproject.toml`에서 메타데이터를 읽고, 소스 루트 아래의 공개 모듈을 찾아
`ast`로만 공개 이름을 뽑아 중간 모델을 만든다. 소스는 import하지 않는다.
"""

import ast
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeGuard

from _catalog_model import (
    SYNTAX_ERROR,
    TAG_UNSAFE,
    UNSAFE_VALUE,
    Catalog,
    CatalogError,
    Module,
    Package,
    PublicName,
)

# ---------- 패키지 메타데이터(pyproject.toml) ----------


@dataclass(frozen=True, slots=True)
class _PackageMeta:
    name: str
    version: str
    description: str
    keywords: tuple[str, ...]
    used_by: tuple[str, ...]
    source_root: Path


def _load_toml(path: Path) -> object:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise CatalogError(f"{path}: 읽을 수 없음: {exc}") from exc


def _table(data: object, key: str) -> dict[str, object]:
    """TOML 테이블 하나. 없거나 테이블이 아니면 빈 딕셔너리."""
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, dict) else {}


def _string(table: dict[str, object], key: str, where: str) -> str:
    """TOML 문자열 값. 없거나 문자열이 아니면 CatalogError."""
    value = table.get(key)
    if isinstance(value, str):
        return value
    raise CatalogError(f"{where}: [project] {key} 값이 없거나 문자열이 아닙니다")


def _string_list(table: dict[str, object], key: str, where: str) -> tuple[str, ...]:
    """TOML 문자열 목록 값. 없으면 빈 튜플, 목록이 아니면 CatalogError.

    keywords·used-by는 노트 태그에 그대로 들어가므로 `TAG_UNSAFE` 문자가 든 값은 받지 않는다(§3-8).
    """
    value = table.get(key)
    if value is None:
        return ()
    if _is_str_list(value):
        return _tag_safe(value, where)
    raise CatalogError(f"{where}: [tool.libs-py] {key} 값이 문자열 목록이 아닙니다")


def _is_str_list(value: object) -> TypeGuard[list[str]]:
    """모든 항목이 str인 list인가."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _tag_safe(values: list[str], where: str) -> tuple[str, ...]:
    """문자열 목록이 태그에 쓸 수 있는지 검사하고 튜플로 돌려준다. 못 쓰는 문자가 있으면 CatalogError."""
    for value in values:
        if any(char in value for char in TAG_UNSAFE):
            raise CatalogError(f"{where}: {UNSAFE_VALUE}: {value}")
    return tuple(values)


def _read_package_meta(pyproject: Path) -> _PackageMeta:
    """`packages/<name>/pyproject.toml`에서 이름·버전·설명·`[tool.libs-py]`·소스 루트를 읽는다."""
    data = _load_toml(pyproject)
    project = _table(data, "project")
    name = _string(project, "name", pyproject.parent.name)
    description = project.get("description")
    tool = _table(data, "tool")
    wheel = _table(_table(_table(tool, "hatch"), "build"), "targets")
    packages = _table(wheel, "wheel").get("packages")
    source = f"src/{name.replace('-', '_')}"  # hatch 설정이 없으면 src/<name>
    if isinstance(packages, list) and packages and isinstance(packages[0], str):
        source = packages[0]
    return _PackageMeta(
        name=name,
        version=_string(project, "version", name),
        description=description if isinstance(description, str) else "",
        keywords=_string_list(_table(tool, "libs-py"), "keywords", name),
        used_by=_string_list(_table(tool, "libs-py"), "used-by", name),
        source_root=pyproject.parent / source,
    )


def _discover_modules(source_root: Path, import_name: str) -> list[tuple[str, Path]]:
    """소스 루트 아래의 공개 모듈 (점 경로, 파일)을 점 경로 이름순으로 돌려준다.

    경로 조각이 하나라도 `_`로 시작하면 비공개라 뺀다. `__init__.py`는 예외이며,
    그 모듈 이름은 그 디렉터리 경로가 된다.
    """
    if not source_root.is_dir():
        raise CatalogError(f"{source_root.name}: 소스 루트가 없습니다")
    found: list[tuple[str, Path]] = []
    for path in source_root.rglob("*.py"):
        parts = path.relative_to(source_root).parts
        if any(part.startswith("_") for part in parts[:-1]):
            continue
        name = [import_name, *parts[:-1]]
        if parts[-1] != "__init__.py":
            if parts[-1].startswith("_"):
                continue
            name.append(path.stem)
        found.append((".".join(name), path))
    return sorted(found)


# ---------- 소스 파싱(ast) ----------

_HasDocstring = ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef


def _summary_of(node: _HasDocstring) -> str:
    """docstring 첫 줄. 없으면 빈 문자열."""
    doc = ast.get_docstring(node)
    return doc.splitlines()[0].strip() if doc else ""


def _last_name(expr: ast.expr) -> str | None:
    """식의 마지막 이름(`property`, `dataclass`, `TypeVar`). 호출이면 그 함수의 이름."""
    target = expr.func if isinstance(expr, ast.Call) else expr
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def _annotated(name: str, annotation: ast.expr, value: ast.expr | None) -> str:
    """`이름: 어노테이션` 또는 `이름: 어노테이션=기본값`(기본값은 `ast.unparse` 그대로)."""
    signature = f"{name}: {ast.unparse(annotation)}"
    return signature if value is None else f"{signature}={ast.unparse(value)}"


def _function_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """`name(인자) -> 반환`. 반환 어노테이션이 없으면 `->`를 붙이지 않는다."""
    signature = f"{node.name}({ast.unparse(node.args)})"
    return signature if node.returns is None else f"{signature} -> {ast.unparse(node.returns)}"


def _class_signature(node: ast.ClassDef) -> str:
    """`class Name(Base1, Base2)`. 기반 클래스가 없으면 `class Name`."""
    if not node.bases:
        return f"class {node.name}"
    bases = ", ".join(ast.unparse(base) for base in node.bases)
    return f"class {node.name}({bases})"


def _method_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """`@property`는 `name: 반환 어노테이션`, 그 밖은 첫 인자(self·cls)를 그대로 둔 시그니처."""
    if any(_last_name(decorator) == "property" for decorator in node.decorator_list):
        return node.name if node.returns is None else f"{node.name}: {ast.unparse(node.returns)}"
    return _function_signature(node)


def _field_signature(node: ast.AnnAssign) -> str | None:
    """dataclass 필드 `이름: 어노테이션[=기본값]`. `_`로 시작하거나 단순 이름이 아니면 None."""
    if not isinstance(node.target, ast.Name) or node.target.id.startswith("_"):
        return None
    return _annotated(node.target.id, node.annotation, node.value)


def _class_members(node: ast.ClassDef) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(메서드 시그니처, dataclass 필드)를 소스 순서로. 메서드는 `__init__`과 `_` 없는 것만."""
    methods: list[str] = []
    fields: list[str] = []
    is_dataclass = any(_last_name(d) == "dataclass" for d in node.decorator_list)
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if item.name == "__init__" or not item.name.startswith("_"):
                methods.append(_method_signature(item))
        elif is_dataclass and isinstance(item, ast.AnnAssign):
            field_signature = _field_signature(item)
            if field_signature is not None:
                fields.append(field_signature)
    return tuple(methods), tuple(fields)


@dataclass(slots=True)
class _Bindings:
    """모듈 최상위가 바인딩하는 이름. 소스 순서이며 같은 이름은 나중 것이 남는다."""

    public: dict[str, PublicName] = field(default_factory=dict)
    imported: dict[str, str] = field(default_factory=dict)

    def define(self, entry: PublicName) -> None:
        """정의로 바인딩한다. `_`로 시작하는 정의는 공개 이름이 아니다."""
        self.imported.pop(entry.name, None)
        if entry.name.startswith("_"):
            self.public.pop(entry.name, None)
        else:
            self.public[entry.name] = entry

    def add_import(self, name: str, origin: str) -> None:
        """import로 바인딩한다(같은 이름의 이전 정의를 덮어쓴다)."""
        self.public.pop(name, None)
        self.imported[name] = origin


def _absolute_from(module: str, is_package: bool, level: int, from_module: str | None) -> str:
    """`from .x import y`의 모듈 경로를 절대 경로로 푼다. 패키지(`__init__`)는 자기 자신이 level 1 기준이다."""
    if level == 0:
        return from_module or ""
    parts = module.split(".")
    base = parts if is_package else parts[:-1]
    origin = ".".join(base[: max(len(base) - (level - 1), 0)])
    if from_module:
        origin = f"{origin}.{from_module}" if origin else from_module
    return origin


def _import_bindings(
    node: ast.Import | ast.ImportFrom, module: str, is_package: bool
) -> Iterator[tuple[str, str]]:
    """import문 하나가 바인딩하는 (이름, 원래 모듈의 점 경로)."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.asname:
                yield alias.asname, alias.name
            else:
                top = alias.name.partition(".")[0]  # `import a.b`는 이름 `a`를 바인딩한다
                yield top, top
        return
    origin = _absolute_from(module, is_package, node.level, node.module)
    for alias in node.names:
        if alias.name != "*":  # `from x import *`는 바인딩 이름을 알 수 없다
            yield alias.asname or alias.name, origin


def _is_constant_target(target: ast.expr) -> TypeGuard[ast.Name]:
    """대문자로 시작하고 `_`로 시작하지 않는 단순 이름(대문자 상수)."""
    return (
        isinstance(target, ast.Name) and not target.id.startswith("_") and target.id[:1].isupper()
    )


def _constant_targets(node: ast.Assign | ast.AnnAssign) -> Iterator[tuple[str, str]]:
    """대입문에서 대문자 상수 (이름, 시그니처). 소문자·`_`·TypeVar·튜플 대입은 제외한다."""
    if isinstance(node, ast.AnnAssign):
        if node.value is not None and _is_constant_target(node.target):
            yield node.target.id, _annotated(node.target.id, node.annotation, None)
        return
    if _last_name(node.value) == "TypeVar":
        return
    for target in node.targets:
        if _is_constant_target(target):
            yield target.id, target.id


def _collect_bindings(tree: ast.Module, module: str, is_package: bool) -> _Bindings:
    """최상위 문장을 소스 순서로 보고 정의·import를 모은다. 조건문 안은 보지 않는다."""
    bindings = _Bindings()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            entry = PublicName(node.name, "function", _function_signature(node), _summary_of(node))
            bindings.define(entry)
        elif isinstance(node, ast.ClassDef):
            methods, fields = _class_members(node)
            entry = PublicName(
                node.name, "class", _class_signature(node), _summary_of(node), methods, fields
            )
            bindings.define(entry)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for name, signature in _constant_targets(node):
                bindings.define(PublicName(name, "constant", signature))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for name, origin in _import_bindings(node, module, is_package):
                bindings.add_import(name, origin)
    return bindings


def _str_constant(expr: ast.expr) -> str | None:
    return expr.value if isinstance(expr, ast.Constant) and isinstance(expr.value, str) else None


def _string_elements(value: ast.expr | None) -> tuple[str, ...] | None:
    """str 상수만 든 list/tuple 리터럴이면 그 이름들, 아니면 None."""
    if not isinstance(value, (ast.List, ast.Tuple)):
        return None
    names = [_str_constant(element) for element in value.elts]
    if any(name is None for name in names):
        return None
    return tuple(name for name in names if name is not None)


def _literal_all(tree: ast.Module) -> tuple[str, ...] | None:
    """리터럴 `__all__`(str list/tuple). 소스에서 마지막 대입이 기준이고, 리터럴이 아니면 None."""
    exported: tuple[str, ...] | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(_is_all(target) for target in node.targets):
            exported = _string_elements(node.value)
        elif isinstance(node, ast.AnnAssign) and _is_all(node.target):
            exported = _string_elements(node.value) if node.value else None
    return exported


def _is_all(target: ast.expr) -> bool:
    return isinstance(target, ast.Name) and target.id == "__all__"


def _public_names(tree: ast.Module, module: str, is_package: bool) -> tuple[PublicName, ...]:
    """`__all__`이 있으면 그 순서대로(import는 reexport로), 없으면 정의한 공개 이름을 소스 순서로."""
    bindings = _collect_bindings(tree, module, is_package)
    exported = _literal_all(tree)
    if exported is None:
        return tuple(bindings.public.values())
    names: list[PublicName] = []
    for name in exported:
        if name in bindings.imported:
            names.append(PublicName(name, "reexport", reexport_of=bindings.imported[name]))
        elif name in bindings.public:
            names.append(bindings.public[name])
    return tuple(names)


def _parse_module(path: Path, module: str, root: Path) -> Module:
    """소스 파일 하나를 ast로 읽어 모듈 요약과 공개 이름을 뽑는다. 소스는 import하지 않는다."""
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError as exc:
        raise CatalogError(f"{path}: 저장소 루트 밖의 소스입니다") from exc
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        raise CatalogError(f"{relative}: {SYNTAX_ERROR}") from exc
    is_package = path.name == "__init__.py"
    return Module(module, relative, _summary_of(tree), _public_names(tree, module, is_package))


# ---------- 카탈로그 만들기 ----------


def build_catalog(root: Path) -> Catalog:
    """저장소 루트의 `packages/*/pyproject.toml`을 읽어 중간 모델을 만든다. 소스는 여기 한 번만 읽는다."""
    packages: list[Package] = []
    for pyproject in sorted((root / "packages").glob("*/pyproject.toml")):
        meta = _read_package_meta(pyproject)
        modules = tuple(
            _parse_module(path, module, root)
            for module, path in _discover_modules(meta.source_root, meta.source_root.name)
        )
        packages.append(
            Package(
                meta.name,
                meta.version,
                meta.source_root.name,
                meta.description,
                meta.keywords,
                meta.used_by,
                modules,
            )
        )
    return Catalog(tuple(sorted(packages, key=lambda package: package.name)))
