"""Translation seam and the no-op provider for monolingual captions."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from subglass.contracts.models import SentinelStyle


@runtime_checkable
class TranslationProvider(Protocol):
    """Translates one phrase. `sentinel_style` says which stand-ins for terms it keeps best."""

    @property
    def provider_id(self) -> str: ...

    @property
    def sentinel_style(self) -> SentinelStyle: ...

    def translate(self, text: str, source_lang: str, target_lang: str) -> str: ...


class IdentityTranslationProvider:
    """Leaves the text as it was heard. It still gets its term cards."""

    provider_id = "identity:pass_through"
    sentinel_style: SentinelStyle = "nmt_token"

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        return text
