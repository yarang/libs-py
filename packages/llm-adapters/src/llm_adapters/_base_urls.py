"""base_url 끝의 "/" 정규화 (§4-3, §4-4). providers와 chat.openai_compat이 함께 쓴다."""


def strip_trailing_slashes(base_url: str) -> str:
    """base_url 끝의 "/"를 없앤다. 예: "https://x/v1/" -> "https://x/v1"."""
    return base_url.rstrip("/")
