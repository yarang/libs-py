"""카탈로그 도구의 wiki 노트 (설계서 docs/designs/2026-12-05-catalog-tool.md §3-6, §3-8).

중간 모델에서 노트(패키지 개요 하나 + 공개 모듈마다 하나)를 만들고 노트 디렉터리를
이번 결과에 맞춘다. 날짜 줄만 다른 노트는 다시 쓰지 않고, 사람이 쓴 노트는 건드리지 않는다.
"""

import json
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from _catalog_io import read_optional, write_text
from _catalog_model import (
    BASE_TAGS,
    GENERATED_BY,
    ID_CONFLICT,
    MAX_NOTE_ID,
    NOTE_ID_CUT,
    NOTE_ID_PREFIX,
    REPOSITORY,
    Catalog,
    CatalogError,
    Module,
    Package,
)
from _catalog_render import names_table, package_lines, signatures_block

_GENERATED_LINE = f"generated_by: {GENERATED_BY}"
_DATE_LINE = re.compile(r"^(created_at|last_updated): .*$", re.MULTILINE)
_CREATED_AT = re.compile(r'^created_at: "(.*)"$', re.MULTILINE)

Outcome = Literal["created", "changed", "kept", "skipped"]


@dataclass(frozen=True, slots=True)
class WikiNote:
    """노트 하나. 프론트매터는 `render()`가 날짜를 넣어 완성한다."""

    note_id: str
    title: str
    source_url: str
    tags: tuple[str, ...]
    body: str

    def render(self, created_at: str, last_updated: str) -> str:
        """프론트매터(§3-6 형식)와 본문을 합친 파일 내용.

        태그는 하나하나 큰따옴표로 감싼다. 그래야 wiki 서버(YAML)가 `429`·`true`를 숫자·불리언으로
        읽지 않는다. `TAG_UNSAFE`가 막지 않는 역슬래시도 `json.dumps`가 이스케이프하는데, JSON
        문자열은 YAML 큰따옴표 문자열과 호환되고 한글은 그대로 둔다.
        """
        tags = ", ".join(json.dumps(tag, ensure_ascii=False) for tag in self.tags)
        head = [
            "---",
            f"id: {self.note_id}",
            f'title: "{self.title}"',
            f'source_url: "{self.source_url}"',
            f"tags: [{tags}]",
            f'created_at: "{created_at}"',
            f'last_updated: "{last_updated}"',
            _GENERATED_LINE,
            "---",
            "",
        ]
        return "\n".join(head) + self.body


@dataclass(slots=True)
class WikiStats:
    """wiki 명령의 집계(새로·바뀜·그대로·지움)."""

    created: int = 0
    changed: int = 0
    kept: int = 0
    deleted: int = 0

    def record(self, outcome: Outcome) -> None:
        """노트 하나의 결과를 해당 칸에 더한다. `skipped`(사람 노트)는 세지 않는다."""
        if outcome == "created":
            self.created += 1
        elif outcome == "changed":
            self.changed += 1
        elif outcome == "kept":
            self.kept += 1

    def summary(self) -> str:
        return f"wiki: 새로 {self.created}, 바뀜 {self.changed}, 그대로 {self.kept}, 지움 {self.deleted}"


# ---------- 노트 만들기 ----------


def _kebab(text: str) -> str:
    """소문자로 바꾸고 `.`·`_`를 `-`로."""
    return text.lower().replace(".", "-").replace("_", "-")


def _note_id(*parts: str) -> str:
    """`libs-py-<부분들>`. 80자를 넘으면 79자에서 자르고 끝의 `-`를 뗀다(§3-6)."""
    note_id = "-".join((NOTE_ID_PREFIX, *parts))
    if len(note_id) > MAX_NOTE_ID:
        return note_id[:NOTE_ID_CUT].rstrip("-")
    return note_id


def _overview_id(package: Package) -> str:
    return _note_id(_kebab(package.name))


def _module_note_id(package: Package, module: Module) -> str:
    """모듈 노트 id: 패키지 이름 + import 이름 뒤의 모듈 경로."""
    suffix = module.module.removeprefix(f"{package.import_name}.")
    return _note_id(_kebab(package.name), _kebab(suffix))


def _wiki_note(
    note_id: str, title: str, source_url: str, package: Package, body: list[str]
) -> WikiNote:
    """본문 줄을 합쳐 노트 하나로 만든다. 태그는 기본 태그·패키지 이름·keywords다."""
    tags = (*BASE_TAGS, package.name, *package.keywords)
    return WikiNote(note_id, title, source_url, tags, "\n".join(body) + "\n")


def _overview_note(package: Package, modules: list[Module]) -> WikiNote:
    """패키지 개요 노트: 소개 줄·모듈 링크, 그리고 패키지 `__init__`의 공개 이름 표."""
    body = ["", f"# {package.name}", "", *package_lines(package, "## 설치")]
    if modules:
        body += ["", "## 모듈", ""]
        body += [f"- [[{_module_note_id(package, m)}]] — `{m.module}`" for m in modules]
    root_module = package.root_module
    if root_module is not None and root_module.names:
        body += ["", f"## `{package.import_name}` 공개 이름", "", *names_table(root_module.names)]
    source_url = f"{REPOSITORY}/tree/{package.tag}/{package.directory}"
    title = f"{package.name} {package.version} (libs-py)"
    return _wiki_note(_overview_id(package), title, source_url, package, body)


def _module_note(package: Package, module: Module) -> WikiNote:
    """모듈 노트: import 줄 예, 표, 시그니처 코드 블록, `## 관련 노트`에 개요 링크."""
    body = ["", f"# {module.module}", "", module.summary, ""]
    if module.names:
        imported = ", ".join(entry.name for entry in module.names)
        body += ["```python", f"from {module.module} import {imported}", "```", ""]
    body += [
        *names_table(module.names),
        *signatures_block(module.names),
        "",
        "## 관련 노트",
        "",
        f"- [[{_overview_id(package)}]]",
    ]
    source_url = f"{REPOSITORY}/blob/{package.tag}/{module.path}"
    title = f"{package.name} · {module.module}"
    return _wiki_note(_module_note_id(package, module), title, source_url, package, body)


def build_wiki_notes(catalog: Catalog) -> dict[str, WikiNote]:
    """패키지마다 개요 노트 하나, 공개 모듈마다(패키지 `__init__` 제외) 노트 하나. id가 키다.

    잘린 노트 id가 다른 노트 id와 겹치면 덮어쓰지 않고 CatalogError(§3-8).
    """
    notes: dict[str, WikiNote] = {}
    for package in catalog.packages:
        modules = [m for m in package.modules if m.module != package.import_name]
        _add_note(notes, _overview_note(package, modules))
        for module in modules:
            _add_note(notes, _module_note(package, module))
    return notes


def _add_note(notes: dict[str, WikiNote], note: WikiNote) -> None:
    """노트를 id로 등록한다. 같은 id가 이미 있으면(잘린 id가 다른 노트와 겹침) CatalogError."""
    if note.note_id in notes:
        raise CatalogError(f"{ID_CONFLICT}: {note.note_id}")
    notes[note.note_id] = note


# ---------- 노트 디렉터리 맞추기 ----------


def _frontmatter(text: str) -> str:
    """파일 앞의 프론트매터 블록(`---` 사이). 없으면 빈 문자열."""
    if not text.startswith("---\n"):
        return ""
    return text[4:].partition("\n---\n")[0]


def _is_generated(text: str) -> bool:
    """이 도구가 만든 노트인가(프론트매터의 `generated_by` 줄)."""
    return _GENERATED_LINE in _frontmatter(text).splitlines()


def _created_at_of(text: str) -> str | None:
    """기존 노트의 `created_at` 값. 없으면 None."""
    match = _CREATED_AT.search(text)
    return match.group(1) if match else None


def _without_dates(text: str) -> str:
    """날짜 두 줄을 뺀 내용. 노트가 같은지 비교할 때 쓴다."""
    return _DATE_LINE.sub("", text)


def _sync_one_note(note: WikiNote, path: Path, today: str) -> Outcome:
    """노트 하나를 디렉터리에 맞춘다. 날짜 줄만 다르면 다시 쓰지 않는다(§3-6)."""
    previous = read_optional(path)
    if previous is None:
        write_text(path, note.render(today, today))
        return "created"
    if not _is_generated(previous):
        print(f"건너뜀: {path.name} (직접 쓴 노트를 덮어쓰지 않습니다)", file=sys.stderr)
        return "skipped"
    fresh = note.render(_created_at_of(previous) or today, today)
    if _without_dates(previous) == _without_dates(fresh):
        return "kept"
    write_text(path, fresh)
    return "changed"


def _delete_stale(directory: Path, keep: set[str]) -> int:
    """이번 결과에 없는 생성 노트만 지우고 그 수를 돌려준다.

    `*.bak*`는 읽지도 지우지도 않고, `generated_by`가 없는 파일(사람이 쓴 노트)은 건드리지 않는다.
    """
    deleted = 0
    for path in sorted(directory.glob("*.md")):
        if ".bak" in path.name or path.stem in keep:
            continue
        previous = read_optional(path)
        if previous is not None and _is_generated(previous):
            path.unlink()
            deleted += 1
    return deleted


def sync_notes(notes: dict[str, WikiNote], directory: Path, today: date) -> WikiStats:
    """노트 디렉터리를 이번 결과에 맞추고 집계를 돌려준다."""
    stats = WikiStats()
    today_text = today.isoformat()
    for note_id, note in notes.items():
        stats.record(_sync_one_note(note, directory / f"{note_id}.md", today_text))
    stats.deleted = _delete_stale(directory, set(notes))
    return stats
