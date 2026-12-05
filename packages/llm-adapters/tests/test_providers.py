"""§4-3 `providers`: ProviderSpec과 프리셋, resolve_api_key(AC-13) (행 R1)."""

import dataclasses
from pathlib import Path

import pytest

from llm_adapters.errors import LLMError, MissingCredentialError
from llm_adapters.providers import EXAONE, OLLAMA, OPENAI, ProviderSpec, resolve_api_key

SPEC = ProviderSpec(name="test", base_url="https://llm.test/v1", key_env="TEST_API_KEY")
OTHER_SECRET = "other-line-secret-value"


def write_env_file(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


# ---------- ProviderSpec (§4-3) ----------


def test_provider_spec_is_frozen() -> None:
    """§4-3: ProviderSpec은 frozen dataclass다."""
    with pytest.raises(dataclasses.FrozenInstanceError):
        SPEC.base_url = "https://other.test/v1"  # type: ignore[misc]


def test_provider_spec_extra_body_defaults_are_independent() -> None:
    """§4-3: extra_body는 default_factory로 인스턴스마다 빈 매핑을 따로 만든다."""
    a = ProviderSpec(name="a", base_url="https://a.test/v1", key_env="A_KEY")
    b = ProviderSpec(name="b", base_url="https://b.test/v1", key_env="B_KEY")
    assert a.extra_body == {}
    assert b.extra_body == {}
    assert a.extra_body is not b.extra_body


@pytest.mark.parametrize(
    ("spec", "base_url", "key_env"),
    [
        (EXAONE, "https://api.exaone.ai/v1", "EXAONE_API_KEY"),
        (OPENAI, "https://api.openai.com/v1", "OPENAI_API_KEY"),
        (OLLAMA, "http://localhost:11434/v1", "OLLAMA_API_KEY"),
    ],
)
def test_presets_match_the_contract(spec: ProviderSpec, base_url: str, key_env: str) -> None:
    """§4-3: EXAONE, OPENAI, OLLAMA 프리셋의 base_url(끝의 "/" 없음)과 key_env."""
    assert spec.base_url == base_url
    assert not spec.base_url.endswith("/")
    assert spec.key_env == key_env


def test_exaone_preset_default_model() -> None:
    """§4-3: EXAONE 프리셋의 default_model은 "k-exaone_v2.5"다."""
    assert EXAONE.default_model == "k-exaone_v2.5"


# ---------- AC-13: resolve_api_key ----------


@pytest.mark.parametrize("with_env_file", [True, False], ids=["env-file-present", "no-env-file"])
def test_resolve_api_key_prefers_environ_value(tmp_path: Path, with_env_file: bool) -> None:
    """AC-13: environ에 비어 있지 않은 값이 있으면 env 파일보다 그 값을 우선한다."""
    env_file: Path | None = None
    if with_env_file:
        env_file = write_env_file(tmp_path / ".env", "TEST_API_KEY=from-file\n")
    key = resolve_api_key(SPEC, environ={"TEST_API_KEY": "from-environ"}, env_file=env_file)
    assert key == "from-environ"


@pytest.mark.parametrize("environ", [{}, {"TEST_API_KEY": ""}], ids=["absent", "empty"])
def test_resolve_api_key_reads_matching_line_from_env_file(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    """AC-13: environ에 값이 없거나 비어 있으면 env 파일의 해당 줄에서 읽는다."""
    env_file = write_env_file(tmp_path / ".env", "OTHER=zzz\nTEST_API_KEY=from-file\n")
    assert resolve_api_key(SPEC, environ=environ, env_file=env_file) == "from-file"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("TEST_API_KEY=plain", "plain"),
        ("export TEST_API_KEY=exported", "exported"),
        ("TEST_API_KEY='single-quoted'", "single-quoted"),
        ('TEST_API_KEY="double-quoted"', "double-quoted"),
        ('export TEST_API_KEY="both"', "both"),
    ],
)
def test_resolve_api_key_handles_export_prefix_and_quotes(
    tmp_path: Path, line: str, expected: str
) -> None:
    """AC-13: "KEY=값", "export KEY=값" 형식을 읽고 값 양끝의 따옴표(' 또는 ")는 벗긴다."""
    env_file = write_env_file(tmp_path / ".env", f"OTHER=zzz\n{line}\nANOTHER=yyy\n")
    assert resolve_api_key(SPEC, environ={}, env_file=env_file) == expected


def test_resolve_api_key_uses_only_the_line_of_the_named_key(tmp_path: Path) -> None:
    """AC-13: 변수 이름이 뒷부분만 같은 다른 줄은 쓰지 않고 spec.key_env 줄 하나만 쓴다."""
    content = (
        f"OTHER_TEST_API_KEY={OTHER_SECRET}\n"
        "export ANOTHER_TEST_API_KEY=another\n"
        "TEST_API_KEY=mine\n"
    )
    env_file = write_env_file(tmp_path / ".env", content)
    assert resolve_api_key(SPEC, environ={}, env_file=env_file) == "mine"


NO_KEY_CASES = [
    pytest.param({}, None, id="no-file"),
    pytest.param({"TEST_API_KEY": ""}, None, id="empty-environ-no-file"),
    pytest.param({}, f"OTHER={OTHER_SECRET}\n", id="file-without-key"),
    pytest.param({}, "", id="empty-file"),
]


def make_env_file(tmp_path: Path, content: str | None) -> Path | None:
    if content is None:
        return None
    return write_env_file(tmp_path / ".env", content)


@pytest.mark.parametrize(("environ", "env_file_content"), NO_KEY_CASES)
def test_resolve_api_key_raises_missing_credential_without_key(
    tmp_path: Path, environ: dict[str, str], env_file_content: str | None
) -> None:
    """AC-13: 어디에도 키가 없으면 MissingCredentialError.

    메시지에 변수 이름은 있고, env 파일의 다른 줄 값은 없다.
    """
    env_file = make_env_file(tmp_path, env_file_content)
    with pytest.raises(MissingCredentialError) as exc_info:
        resolve_api_key(SPEC, environ=environ, env_file=env_file)
    assert isinstance(exc_info.value, LLMError)
    assert "TEST_API_KEY" in str(exc_info.value)
    assert OTHER_SECRET not in str(exc_info.value)
    assert OTHER_SECRET not in repr(exc_info.value)


@pytest.mark.parametrize(("environ", "env_file_content"), NO_KEY_CASES)
def test_resolve_api_key_returns_empty_string_when_allow_empty(
    tmp_path: Path, environ: dict[str, str], env_file_content: str | None
) -> None:
    """AC-13: 키가 없어도 allow_empty=True면 ""를 돌려준다."""
    env_file = make_env_file(tmp_path, env_file_content)
    assert resolve_api_key(SPEC, environ=environ, env_file=env_file, allow_empty=True) == ""


def test_resolve_api_key_allow_empty_still_returns_a_real_key(tmp_path: Path) -> None:
    """AC-13: allow_empty=True여도 키가 있으면 그 값을 돌려준다."""
    env_file = write_env_file(tmp_path / ".env", "TEST_API_KEY=from-file\n")
    assert resolve_api_key(SPEC, environ={}, env_file=env_file, allow_empty=True) == "from-file"
    assert resolve_api_key(SPEC, environ={"TEST_API_KEY": "from-environ"}, allow_empty=True) == (
        "from-environ"
    )
