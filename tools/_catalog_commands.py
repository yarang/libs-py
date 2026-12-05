"""카탈로그 도구의 명령 (설계서 docs/designs/2026-12-05-catalog-tool.md §3-1).

`generate`·`check`·`wiki`의 동작과 종료 코드를 정한다. 읽을 수 없는 소스가 만든
`CatalogError`는 여기서 처리하지 않고 진입점(`catalog.py`)이 종료 코드 2로 바꾼다.
"""

import sys
from datetime import date
from pathlib import Path

from _catalog_io import read_optional, write_if_changed
from _catalog_model import CATALOG_JSON, CATALOG_MD, GUIDE, STALE, Catalog
from _catalog_render import catalog_to_json, render_markdown
from _catalog_source import build_catalog
from _catalog_wiki import build_wiki_notes, sync_notes


def _catalog_files(catalog: Catalog) -> dict[str, str]:
    """파일 이름 → 만들어야 할 내용. generate와 check가 함께 쓴다."""
    return {CATALOG_JSON: catalog_to_json(catalog), CATALOG_MD: render_markdown(catalog)}


def cmd_generate(root: Path) -> int:
    """`CATALOG.md`·`catalog.json`을 새로 쓴다. 내용이 같으면 파일을 건드리지 않는다."""
    for name, text in _catalog_files(build_catalog(root)).items():
        write_if_changed(root / name, text)
    return 0


def cmd_check(root: Path) -> int:
    """메모리에서 만든 결과와 두 파일을 비교한다. 다르거나 없으면 파일마다 한 줄씩 stderr에 적고 1."""
    expected = _catalog_files(build_catalog(root))
    stale = [name for name, text in expected.items() if read_optional(root / name) != text]
    for name in stale:
        print(f"{STALE}: {name}", file=sys.stderr)
    if stale:
        print(GUIDE, file=sys.stderr)
        return 1
    return 0


def cmd_wiki(root: Path, directory: Path, today: date) -> int:
    """노트를 디렉터리에 맞추고 집계를 stdout 한 줄로 알린다. 디렉터리가 없으면 2."""
    if not directory.is_dir():
        return 2
    stats = sync_notes(build_wiki_notes(build_catalog(root)), directory, today)
    print(stats.summary())
    return 0
