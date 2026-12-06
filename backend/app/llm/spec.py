"""What is needed to call one model: provider, model id, key and (for some providers) an endpoint."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Provider = Literal["gemini", "openai", "anthropic", "azure_openai", "openai_compatible"]
Location = Literal["cloud", "self_hosted"]

PROVIDERS: dict[str, dict] = {
    "gemini": {"label": "Google Gemini", "location": "cloud", "needs_key": True, "needs_url": False},
    "openai": {"label": "OpenAI", "location": "cloud", "needs_key": True, "needs_url": False},
    "anthropic": {"label": "Anthropic", "location": "cloud", "needs_key": True, "needs_url": False},
    "azure_openai": {"label": "Azure OpenAI", "location": "cloud", "needs_key": True, "needs_url": True},
    # vLLM, Ollama, LM Studio, TGI, LiteLLM ... anything that speaks the OpenAI chat-completions API.
    "openai_compatible": {"label": "OpenAI-compatible server", "location": "self_hosted", "needs_key": False,
                          "needs_url": True},
}
OPENAI_URL = "https://api.openai.com/v1"
AZURE_DEFAULT_API_VERSION = "2024-10-21"


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    api_version: str = ""

    @property
    def location(self) -> str:
        return PROVIDERS.get(self.provider, {}).get("location", "cloud")
