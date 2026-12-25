import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Union

from synapse.config import SynapseConfig
from synapse.llm.base import BaseLLMAdapter


@dataclass
class ModelSpec:
    """Config-driven model definition loaded from `SynapseConfig.models`."""

    alias: str
    provider: str  # "openai", "anthropic", "ollama", "mock"
    model: str
    base_url: Optional[str] = None
    api_key_env: Optional[str] = None
    reasoning_effort: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, alias: str, data: Dict[str, Any]) -> "ModelSpec":
        known = {"provider", "model", "base_url", "api_key_env", "reasoning_effort"}
        extra = {k: v for k, v in data.items() if k not in known}
        return cls(
            alias=alias,
            provider=str(data.get("provider", "openai")).lower(),
            model=str(data["model"]),
            base_url=data.get("base_url"),
            api_key_env=data.get("api_key_env"),
            reasoning_effort=data.get("reasoning_effort"),
            extra=extra,
        )


AdapterFactory = Union[BaseLLMAdapter, Callable[[ModelSpec], BaseLLMAdapter]]


class ModelCatalog:
    """
    Resolves named model aliases from `config.json -> synapse.models` and enforces
    `allowed_subagent_models` when a parent agent spawns subagents.
    """

    def __init__(self, config: SynapseConfig) -> None:
        self.config = config
        self.specs: Dict[str, ModelSpec] = {
            alias: ModelSpec.from_dict(alias, spec)
            for alias, spec in (config.models or {}).items()
        }
        self._custom_factories: Dict[str, AdapterFactory] = {}

    def register_model(
        self,
        alias: str,
        adapter_or_factory: AdapterFactory,
        spec: Optional[ModelSpec] = None,
    ) -> None:
        """Programmatically register a custom adapter or factory under a named alias."""
        self._custom_factories[alias] = adapter_or_factory
        if spec is not None:
            self.specs[alias] = spec
        elif alias not in self.specs:
            self.specs[alias] = ModelSpec(alias=alias, provider="custom", model=alias)

    def list_allowed_subagent_models(self) -> List[str]:
        all_aliases = sorted(set(self.specs.keys()) | set(self._custom_factories.keys()))
        if self.config.allowed_subagent_models:
            allowed_set = set(self.config.allowed_subagent_models)
            return [a for a in all_aliases if a in allowed_set]
        return all_aliases

    def is_allowed_for_subagent(self, alias: str) -> bool:
        if self.config.allowed_subagent_models:
            return alias in self.config.allowed_subagent_models
        return alias in self.specs or alias in self._custom_factories

    def resolve(self, alias: str, *, for_subagent: bool = True) -> BaseLLMAdapter:
        if for_subagent and not self.is_allowed_for_subagent(alias):
            allowed = self.list_allowed_subagent_models()
            raise PermissionError(
                f"Model alias '{alias}' is not allowed for subagents. Allowed models: {allowed}"
            )

        if alias in self._custom_factories:
            entry = self._custom_factories[alias]
            if isinstance(entry, BaseLLMAdapter):
                return entry
            return entry(self.specs[alias])

        if alias not in self.specs:
            raise ValueError(
                f"Unknown model alias '{alias}'. Configured models: {sorted(self.specs.keys())}"
            )

        spec = self.specs[alias]
        provider = spec.provider

        if provider == "openai":
            from synapse.llm.openai_adapter import OpenAIAdapter

            api_key = os.getenv(spec.api_key_env) if spec.api_key_env else None
            return OpenAIAdapter(
                model=spec.model,
                api_key=api_key,
                reasoning_effort=spec.reasoning_effort,
                config=self.config,
            )

        if provider == "anthropic":
            from synapse.llm.anthropic_adapter import AnthropicAdapter

            api_key = os.getenv(spec.api_key_env or "ANTHROPIC_API_KEY") or ""
            return AnthropicAdapter(
                api_key=api_key,
                model=spec.model,
                config=self.config,
            )

        if provider == "ollama":
            from synapse.llm.ollama_adapter import OllamaAdapter

            return OllamaAdapter(
                model=spec.model,
                base_url=spec.base_url or self.config.default_ollama_base_url,
                config=self.config,
            )

        if provider == "mock":
            from synapse.llm.mock_adapter import MockAdapter

            return MockAdapter(spec.extra.get("mock_response", f"mock:{spec.model}"))

        raise ValueError(f"Unsupported model provider '{provider}' for alias '{alias}'.")
