"""카탈로그 도구의 파일 읽기·쓰기 (설계서 docs/designs/2026-12-05-catalog-tool.md §3-1, §3-6).

UTF-8·LF로만 읽고 쓴다. 표준 라이브러리만 쓰며 다른 내부 모듈에 의존하지 않는다.
"""

from pathlib import Path


def read_optional(path: Path) -> str | None:
    """파일이 없으면 None, 있으면 UTF-8로 읽은 내용."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def write_text(path: Path, text: str) -> None:
    """UTF-8·LF로 쓴다(플랫폼 줄바꿈 변환 없음)."""
    path.write_text(text, encoding="utf-8", newline="\n")


def write_if_changed(path: Path, text: str) -> None:
    """내용이 같으면 건드리지 않는다(수정 시각 유지)."""
    if read_optional(path) != text:
        write_text(path, text)
