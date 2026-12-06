"""카탈로그 도구의 렌더링 (설계서 docs/designs/2026-12-05-catalog-tool.md §3-4, §3-5).

중간 모델에서 `catalog.json`과 `CATALOG.md` 본문을 만든다. 표·시그니처 코드 블록 같은
조각은 wiki 노트(`_catalog_wiki.py`)도 함께 쓴다. 같은 모델이면 바이트 단위로 같은 출력이다.
"""

import json
from collections.abc import Iterable

from _catalog_model import (
    MD_NOTICE,
    MD_TITLE,
    TABLE_HEADER,
    Catalog,
    Module,
    Package,
    PublicName,
)

# ---------- 공유 렌더링 조각(MD·wiki가 함께 쓴다) ----------


def label_line(label: str, values: Iterable[str]) -> str:
    """`키워드: a, b` 줄. 값이 없으면 `키워드:`(뒤 공백 없음)."""
    joined = ", ".join(values)
    return f"{label}: {joined}" if joined else f"{label}:"


def _cell(text: str) -> str:
    """표 셀에서 `|`를 이스케이프한다."""
    return text.replace("|", "\\|")


def names_table(names: Iterable[PublicName]) -> list[str]:
    """표 `| 이름 | 종류 | 설명 |`. 다시 내보낸 이름은 설명 칸에 `→ <reexport_of>`."""
    lines = list(TABLE_HEADER)
    for entry in names:
        description = f"→ {entry.reexport_of}" if entry.kind == "reexport" else entry.summary
        lines.append(f"| {entry.name} | {entry.kind} | {_cell(description)} |")
    return lines


def signatures_block(names: Iterable[PublicName]) -> list[str]:
    """표 뒤에 오는 시그니처 python 코드 블록(JSON `signature` 그대로)과 그 앞의 빈 줄.

    클래스 멤버는 4칸 들여 쓰고 reexport는 뺀다. 넣을 이름이 하나도 없으면(다시 내보내기만이거나
    이름이 없을 때) 빈 목록을 돌려준다. 블록 앞의 빈 줄도 함께 빠져 빈 줄이 두 줄 남지 않는다.
    """
    lines: list[str] = []
    for entry in names:
        if entry.kind == "reexport":
            continue
        lines.append(entry.signature)
        lines.extend(f"    {member}" for member in (*entry.methods, *entry.fields))
    if not lines:
        return []
    return ["", "```python", *lines, "```"]


def package_lines(package: Package, install_heading: str = "") -> list[str]:
    """패키지 소개 줄(설명·키워드·사용처·설치 블록). CATALOG.md의 패키지 절과 개요 노트가 함께 쓴다."""
    lines = [
        package.description,
        "",
        label_line("키워드", package.keywords),
        label_line("사용처", package.used_by),
        "",
    ]
    if install_heading:
        lines += [install_heading, ""]
    return [*lines, "```toml", package.install, "```"]


# ---------- catalog.json·CATALOG.md ----------


def catalog_to_json(catalog: Catalog) -> str:
    """catalog.json 본문: 들여쓰기 2, 비ASCII 그대로, 끝 줄바꿈(§3-4). 날짜·절대 경로 없음."""
    return json.dumps(catalog.to_json(), ensure_ascii=False, indent=2) + "\n"


def render_markdown(catalog: Catalog) -> str:
    """CATALOG.md 본문(§3-5). 같은 모델이면 바이트 단위로 같은 문자열."""
    lines = [MD_TITLE, MD_NOTICE]
    for package in catalog.packages:
        lines += _package_markdown(package)
    return "\n".join(lines) + "\n"


def _package_markdown(package: Package) -> list[str]:
    """패키지 절: 머리말·소개 줄 뒤에 모듈 절들."""
    lines = ["", f"## {package.name} {package.version}", "", *package_lines(package)]
    for module in package.modules:
        lines += _module_markdown(module)
    return lines


def _module_markdown(module: Module) -> list[str]:
    """모듈 절: 머리말·요약·표, 그 아래 시그니처 코드 블록(넣을 이름이 없으면 없음)."""
    return [
        "",
        f"### {module.module}",
        "",
        module.summary,
        "",
        *names_table(module.names),
        *signatures_block(module.names),
    ]
