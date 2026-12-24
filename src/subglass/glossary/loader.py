"""JSON glossary packs: validation, merging and hot reload."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

from subglass.contracts.models import LockMode

LOGGER = logging.getLogger("subglass.glossary")


class GlossaryEntry(BaseModel):
    """One IT term. `docs/glossary_authoring.md` explains every field."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    term_id: str
    canonical_term: str = Field(min_length=1)
    aliases: list[str] = []
    category: str
    definition_short: str = ""
    uk_gloss: str = ""
    definition_ru: str = ""
    ru_gloss: str = ""
    definition_en: str = ""
    # None follows the `[glossary] lock_mode` setting.
    lock_mode: LockMode | None = None
    target_aliases: list[str] = []
    negative_context: list[str] = []
    required_context: list[str] = []
    it_talk_is_enough: bool = False

    @field_validator("negative_context", "required_context")
    @classmethod
    def _compiles(cls, patterns: list[str]) -> list[str]:
        """A broken pattern must fail while loading, not in the middle of a talk."""
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"bad regex {pattern!r}: {error}") from error
        return patterns


class GlossaryPack(BaseModel):
    """One JSON file with terms."""

    model_config = ConfigDict(extra="forbid")

    pack_id: str
    version: str
    entries: list[GlossaryEntry]


@runtime_checkable
class GlossaryRepository(Protocol):
    def entries(self) -> dict[str, GlossaryEntry]:
        """Entries by term_id. Returns the same object until the content changes."""
        ...


class LocalJsonGlossaryRepository:
    """Merges packs in order; a later pack overrides entries with the same term_id."""

    def __init__(self, paths: list[Path], hot_reload: bool = True) -> None:
        self._paths = paths
        self._hot_reload = hot_reload
        self._stamps = self._read_stamps()
        self._entries = self._load()

    def entries(self) -> dict[str, GlossaryEntry]:
        """The terms. A file that has changed is read again first."""
        if self._hot_reload and (stamps := self._read_stamps()) != self._stamps:
            self._stamps = stamps
            try:
                self._entries = self._load()
            except (OSError, ValueError) as error:  # e.g. the user is halfway through an edit
                LOGGER.warning("Glossary reload failed, keeping the previous version: %s", error)
        return self._entries

    def _read_stamps(self) -> list[int]:
        return [path.stat().st_mtime_ns if path.exists() else 0 for path in self._paths]

    def _load(self) -> dict[str, GlossaryEntry]:
        merged: dict[str, GlossaryEntry] = {}
        for path in self._paths:
            pack = GlossaryPack.model_validate_json(path.read_text(encoding="utf-8-sig"))
            merged.update((entry.term_id, entry) for entry in pack.entries)
        return merged
