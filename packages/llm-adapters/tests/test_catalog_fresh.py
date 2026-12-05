"""§4 카탈로그 최신성: 저장소 루트의 `tools/catalog.py check`가 0이어야 한다 (행 T1)."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CATALOG_TOOL = ROOT / "tools" / "catalog.py"


def test_catalog_is_fresh() -> None:
    """§4: 공개 API를 바꾸고 generate를 잊으면 check가 0이 아니다. 도구가 없으면 건너뛴다."""
    if not CATALOG_TOOL.exists():
        pytest.skip("tools/catalog.py가 없습니다 (패키지만 따로 받은 경우)")
    result = subprocess.run(
        [sys.executable, str(CATALOG_TOOL), "check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
