"""Format-neutral document model shared by every parser, the engine and every writer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal


class BlockKind(StrEnum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE_CELL = "table_cell"
    CAPTION = "caption"
    HEADER = "header"
    FOOTER = "footer"
    FOOTNOTE = "footnote"
    TEXTBOX = "textbox"
    COMMENT = "comment"


class BlockStatus(StrEnum):
    PENDING = "pending"
    TRANSLATED = "translated"
    SKIPPED = "skipped"  # nothing translatable (no letters)
    FAILED = "failed"  # kept original text; reported in QA


@dataclass
class Block:
    id: str
    kind: BlockKind
    source: str  # tagged text, see doctranslate.inline
    target: str | None = None
    status: BlockStatus = BlockStatus.PENDING
    level: int | None = None
    error: str | None = None


@dataclass
class Document:
    format: Literal["docx", "pdf"]
    source_lang: str
    target_lang: str
    blocks: list[Block] = field(default_factory=list)
