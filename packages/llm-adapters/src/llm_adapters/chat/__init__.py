"""§4-4 `chat`: OpenAI 호환 `/chat/completions` 클라이언트. 공개 이름은 설계서 §4-4를 따른다."""

from llm_adapters.chat.openai_compat import ChatClient, ChatResult, ToolCall, Usage

__all__ = ["ChatClient", "ChatResult", "ToolCall", "Usage"]
