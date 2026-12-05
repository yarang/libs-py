"""행 R1의 계약 보완 항목(설계서 §4에서 "보완"으로 표시한 줄) (행 R1).

`test_errors.py`·`test_providers.py`·`test_testing.py`·`test_transport.py`가 놓친
보완 동작만 다룬다. 표시가 없는 항목은 프리셋 `name`처럼 §4-3 계약 표에 있는 값이다.
"""

from pathlib import Path

import httpx
import pytest

from llm_adapters.errors import (
    ContextOverflowError,
    HTTPStatusError,
    LLMError,
    MissingCredentialError,
    RateLimitError,
)
from llm_adapters.providers import EXAONE, OLLAMA, OPENAI, ProviderSpec, resolve_api_key
from llm_adapters.testing import FakeTransport
from llm_adapters.transport import RetryPolicy

SPEC = ProviderSpec(name="test", base_url="https://llm.test/v1", key_env="TEST_API_KEY")
URL = "https://llm.test/v1/chat/completions"

# ---------- §4-3 보완: ProviderSpec.base_url 정규화 ----------


def test_provider_spec_strips_trailing_slash_from_base_url() -> None:
    """§4-3: base_url 끝의 "/"는 생성 시 없앤다. "https://x/v1/" → "https://x/v1"."""
    assert ProviderSpec(name="x", base_url="https://x/v1/", key_env="X_KEY").base_url == (
        "https://x/v1"
    )


def test_provider_spec_keeps_base_url_without_trailing_slash() -> None:
    """§4-3(경계): 끝에 "/"가 없는 base_url은 그대로다."""
    assert ProviderSpec(name="x", base_url="https://x/v1", key_env="X_KEY").base_url == (
        "https://x/v1"
    )


# ---------- §4-3: 프리셋 name과 default_model ----------


@pytest.mark.parametrize(
    ("spec", "name"),
    [(EXAONE, "exaone"), (OPENAI, "openai"), (OLLAMA, "ollama")],
    ids=["exaone", "openai", "ollama"],
)
def test_preset_names_match_the_contract(spec: ProviderSpec, name: str) -> None:
    """§4-3: EXAONE·OPENAI·OLLAMA 프리셋의 name은 각각 "exaone"·"openai"·"ollama"다."""
    assert spec.name == name


@pytest.mark.parametrize("spec", [OPENAI, OLLAMA], ids=["openai", "ollama"])
def test_presets_without_default_model_have_none(spec: ProviderSpec) -> None:
    """§4-3: OPENAI와 OLLAMA 프리셋의 default_model은 None이다."""
    assert spec.default_model is None


# ---------- §4-2 보완: delay_for의 소수·음수 Retry-After ----------


def test_delay_for_accepts_fractional_retry_after() -> None:
    """§4-2 보완: "2.5" 같은 소수 초도 숫자로 봐서 2.5를 돌려준다."""
    assert RetryPolicy().delay_for(1, "2.5") == 2.5


def test_delay_for_clamps_negative_retry_after_to_zero() -> None:
    """§4-2 보완: 음수 Retry-After는 0으로 자른다."""
    assert RetryPolicy().delay_for(1, "-3") == 0.0


# ---------- §4-3 보완: resolve_api_key의 env_file 경계 ----------


def test_resolve_api_key_missing_env_file_raises_missing_credential(tmp_path: Path) -> None:
    """§4-3 보완: env_file이 존재하지 않으면 읽지 않고 3)으로 간다.

    OSError를 올리지 않고 MissingCredentialError(메시지에 변수 이름만)를 올린다.
    """
    missing = tmp_path / "does-not-exist.env"
    with pytest.raises(MissingCredentialError) as exc_info:
        resolve_api_key(SPEC, environ={}, env_file=missing)
    assert not isinstance(exc_info.value, OSError)
    assert "TEST_API_KEY" in str(exc_info.value)


def test_resolve_api_key_missing_env_file_does_not_raise_oserror(tmp_path: Path) -> None:
    """§4-3 보완: env_file이 없는 경로여도 OSError 계열 예외가 아닌 라이브러리 예외가 난다."""
    missing = tmp_path / "does-not-exist.env"
    with pytest.raises(LLMError):
        resolve_api_key(SPEC, environ={}, env_file=missing)


def test_resolve_api_key_uses_environ_when_env_file_is_missing(tmp_path: Path) -> None:
    """§4-3 보완: environ에 값이 있으면 env_file이 없는 경로여도 그 값을 돌려준다."""
    missing = tmp_path / "does-not-exist.env"
    key = resolve_api_key(SPEC, environ={"TEST_API_KEY": "from-environ"}, env_file=missing)
    assert key == "from-environ"


def test_resolve_api_key_missing_env_file_allow_empty_returns_empty_string(
    tmp_path: Path,
) -> None:
    """§4-3 보완: env_file이 없고 allow_empty=True면 ""를 돌려준다."""
    missing = tmp_path / "does-not-exist.env"
    assert resolve_api_key(SPEC, environ={}, env_file=missing, allow_empty=True) == ""


def write_env_file(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def test_resolve_api_key_treats_empty_value_as_missing(tmp_path: Path) -> None:
    """§4-3 보완: 해당 줄의 값이 비었으면("KEY=") 없는 것으로 본다."""
    env_file = write_env_file(tmp_path / ".env", "TEST_API_KEY=\n")
    with pytest.raises(MissingCredentialError):
        resolve_api_key(SPEC, environ={}, env_file=env_file)


def test_resolve_api_key_empty_value_allow_empty_returns_empty_string(tmp_path: Path) -> None:
    """§4-3 보완: "KEY=" 줄만 있고 allow_empty=True면 ""를 돌려준다."""
    env_file = write_env_file(tmp_path / ".env", "TEST_API_KEY=\n")
    assert resolve_api_key(SPEC, environ={}, env_file=env_file, allow_empty=True) == ""


def test_resolve_api_key_uses_first_line_when_key_is_repeated(tmp_path: Path) -> None:
    """§4-3 보완: 같은 키가 여러 줄이면 첫 줄을 쓴다."""
    env_file = write_env_file(tmp_path / ".env", "TEST_API_KEY=first\nTEST_API_KEY=second\n")
    assert resolve_api_key(SPEC, environ={}, env_file=env_file) == "first"


# ---------- §4-5: RecordedRequest.json과 script 소진 ----------


def test_recorded_request_json_is_none_for_request_without_body() -> None:
    """§4-5: 본문이 없는 요청은 RecordedRequest.json이 None이다."""
    fake = FakeTransport([httpx.Response(200), httpx.Response(200)])
    with fake.client() as client:
        client.get(URL)
        client.post(URL)
    assert [recorded.json for recorded in fake.requests] == [None, None]


def test_recorded_request_json_is_none_for_non_json_body() -> None:
    """§4-5: JSON이 아닌 본문은 RecordedRequest.json이 None이다."""
    fake = FakeTransport([httpx.Response(200)])
    with fake.client() as client:
        client.post(URL, content=b"not json")
    assert fake.requests[0].json is None


def test_exhausted_script_records_the_request_before_assertion_error() -> None:
    """§4-5 보완: script를 다 쓴 뒤의 호출도 requests에 기록한 뒤 AssertionError를 올린다."""
    fake = FakeTransport([])
    with fake.client() as client, pytest.raises(AssertionError):
        client.get(URL)
    assert len(fake.requests) == 1
    assert fake.requests[0].method == "GET"
    assert fake.requests[0].url == URL


def test_exhausted_script_records_only_the_calls_made() -> None:
    """§4-5 보완(경계): 정상 처리된 호출과 소진된 호출이 모두 순서대로 기록된다."""
    fake = FakeTransport([httpx.Response(200)])
    with fake.client() as client:
        client.get("https://llm.test/a")
        with pytest.raises(AssertionError):
            client.get("https://llm.test/b")
    assert [recorded.url for recorded in fake.requests] == [
        "https://llm.test/a",
        "https://llm.test/b",
    ]


# ---------- §4-1 보완: HTTPStatusError.detail의 500자 상한 ----------


@pytest.mark.parametrize(
    ("length", "expected_length"),
    [(0, 0), (499, 499), (500, 500), (501, 500), (600, 500)],
)
@pytest.mark.parametrize("error_cls", [HTTPStatusError, RateLimitError, ContextOverflowError])
def test_http_status_error_truncates_detail_to_500_characters(
    error_cls: type[HTTPStatusError], length: int, expected_length: int
) -> None:
    """§4-1 보완: detail은 생성자에서 앞 500자로 자른다. 하위 예외도 같다."""
    detail = "x" * length
    err = error_cls("error", status=400, detail=detail)
    assert len(err.detail) == expected_length
    assert err.detail == detail[:expected_length]
