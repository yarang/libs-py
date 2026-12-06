"""provider 프리셋과 API 키 해결 (설계서 §4-3)."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from llm_adapters._base_urls import strip_trailing_slashes
from llm_adapters.errors import MissingCredentialError

# env 파일의 한 줄: 선택적 "export " 접두사, 변수 이름, "=", 값.
_ENV_LINE = re.compile(r"(?:export[ \t]+)?(?P<name>[^\s=]+)[ \t]*=[ \t]*(?P<value>.*)")

# 값 양끝을 감쌀 수 있는 따옴표.
_QUOTES = "\"'"


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """ChatClient.from_provider가 읽는 provider 접속 정보.

    name은 provider 이름이고 key_env는 API 키를 담는 환경변수 이름이다. base_url 끝의
    "/"는 생성 시 없앤다. default_model은 from_provider에 model을 넘기지 않았을 때 쓰는
    모델이며, 이것도 없으면 from_provider가 ValueError를 올린다. extra_body는 from_provider가
    그 provider로 보내는 요청 본문에 기본으로 넣는 값이다.
    """

    name: str
    base_url: str
    key_env: str  # 키를 담는 환경변수 "이름"
    default_model: str | None = None
    extra_body: Mapping[str, Any] = field(default_factory=dict)  # 요청 본문에 늘 넣을 값

    def __post_init__(self) -> None:
        # 끝의 "/"를 없앤다. 예: "https://x/v1/" -> "https://x/v1"
        if self.base_url.endswith("/"):
            object.__setattr__(self, "base_url", strip_trailing_slashes(self.base_url))


EXAONE = ProviderSpec(
    name="exaone",
    base_url="https://api.exaone.ai/v1",
    key_env="EXAONE_API_KEY",
    default_model="k-exaone_v2.5",
)
OPENAI = ProviderSpec(name="openai", base_url="https://api.openai.com/v1", key_env="OPENAI_API_KEY")
OLLAMA = ProviderSpec(name="ollama", base_url="http://localhost:11434/v1", key_env="OLLAMA_API_KEY")


def resolve_api_key(
    spec: ProviderSpec,
    *,
    environ: Mapping[str, str],
    env_file: Path | None = None,
    allow_empty: bool = False,
) -> str:
    """provider의 API 키를 찾는다. environ -> env 파일의 해당 줄 -> 없으면 예외(또는 "").

    environ을 인자로 받는 이유: os.environ 직접 접근을 막아 테스트에서 교체할 수 있게.
    """
    value = environ.get(spec.key_env, "")
    if value:
        return value
    if env_file is not None:
        value = _read_key_from_env_file(env_file, spec.key_env)
        if value:
            return value
    if allow_empty:
        return ""
    raise MissingCredentialError(f"API key not found: set the {spec.key_env} environment variable")


def _read_key_from_env_file(path: Path, key_env: str) -> str:
    """env 파일에서 key_env 줄 첫 개의 값을 돌려준다. 없거나 비었으면 "".

    파일이 없으면 읽지 않고 ""를 돌려준다(OSError를 올리지 않음).
    """
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    for line in content.splitlines():
        parsed = _parse_env_line(line)
        if parsed is not None and parsed[0] == key_env:
            return parsed[1]
    return ""


def _parse_env_line(line: str) -> tuple[str, str] | None:
    """env 파일의 "KEY=값" 또는 "export KEY=값" 줄을 (이름, 값)으로 나눈다. 그 밖의 줄은 None."""
    match = _ENV_LINE.fullmatch(line.strip())
    if match is None:
        return None
    return match.group("name"), _unquote(match.group("value").strip())


def _unquote(value: str) -> str:
    """값을 감싼 한 쌍의 따옴표(' 또는 ")를 벗긴다. 짝이 맞지 않으면 그대로 둔다."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in _QUOTES:
        return value[1:-1]
    return value
