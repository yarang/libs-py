"""카탈로그 생성 도구 진입점 (설계서 docs/designs/2026-12-05-catalog-tool.md §2~§4).

`packages/*`의 소스를 import하지 않고 ast로만 읽어 공개 API 목록을 뽑아
`CATALOG.md`, `catalog.json`, wiki 노트를 만든다. 표준 라이브러리만 쓴다.

여기는 명령과 인자만 담는다. 구현은 같은 디렉터리의 비공개 모듈에 있다(§3-8).
명령(`_catalog_commands`)이 소스(`_catalog_source`)·렌더링(`_catalog_render`)·
wiki(`_catalog_wiki`)를 쓰고, 셋은 중간 모델(`_catalog_model`)과 파일 입출력(`_catalog_io`)에만 의존한다.
"""

import argparse
import sys
from datetime import date
from pathlib import Path

# `python -I`로 실행하면 스크립트 디렉터리가 sys.path에 없어 형제 모듈을 못 찾는다(§3-8).
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _catalog_commands import cmd_check, cmd_generate, cmd_wiki
from _catalog_model import DEFAULT_ROOT, CatalogError


def build_parser() -> argparse.ArgumentParser:
    """명령(`generate`·`check`·`wiki`)과 공통 옵션(`--root`·`--today`, 하위 명령 뒤)을 받는 파서."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--root", type=Path, default=DEFAULT_ROOT, help="저장소 루트(기본: 도구 파일 기준)"
    )
    common.add_argument(
        "--today",
        type=date.fromisoformat,
        default=None,
        metavar="YYYY-MM-DD",
        help="노트 날짜(기본: 오늘)",
    )
    parser = argparse.ArgumentParser(prog="catalog.py", description="공개 API 카탈로그를 만든다")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("generate", parents=[common], help="CATALOG.md·catalog.json을 쓴다")
    commands.add_parser("check", parents=[common], help="카탈로그가 최신인지 검사한다")
    wiki = commands.add_parser("wiki", parents=[common], help="wiki 노트를 디렉터리에 맞춘다")
    wiki.add_argument("directory", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    """인자를 파싱해 명령을 실행한다. 읽을 수 없는 소스는 메시지를 stderr에 적고 2로 끝낸다."""
    args = build_parser().parse_args(argv)
    command: str = args.command
    root: Path = args.root
    today: date = args.today or date.today()
    try:
        if command == "generate":
            return cmd_generate(root.resolve())
        if command == "check":
            return cmd_check(root.resolve())
        directory: Path = args.directory
        return cmd_wiki(root.resolve(), directory, today)
    except (CatalogError, OSError, UnicodeDecodeError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
