"""Customer glossary: fixed term translations and do-not-translate terms, loaded from CSV."""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class GlossaryEntry:
    source: str
    target: str | None  # None = do not translate; keep the source term as is


@dataclass
class Glossary:
    entries: list[GlossaryEntry] = field(default_factory=list)

    def dnt_terms(self) -> list[str]:
        return [e.source for e in self.entries if e.target is None]

    def for_text(self, text: str) -> list[GlossaryEntry]:
        lowered = text.lower()
        return [e for e in self.entries if e.target is not None and e.source.lower() in lowered]

    def fingerprint(self) -> str:
        h = hashlib.sha256()
        for e in self.entries:
            h.update(f"{e.source}\x1f{e.target or ''}\x1e".encode())
        return h.hexdigest()


def load_glossary(path: Path) -> Glossary:
    """CSV, UTF-8 (BOM allowed), header `source,target`; an empty target means do-not-translate."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or {"source", "target"} - {h.strip().lower() for h in reader.fieldnames}:
            raise ValueError(f"{path}: glossary CSV needs a header row 'source,target'")
        entries = []
        try:
            for row in reader:
                if None in row:  # more fields than the header has columns
                    raise ValueError(f"{path}: line {reader.line_num} has more fields than the header")
                row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
                if row.get("source"):
                    entries.append(GlossaryEntry(row["source"], row.get("target") or None))
        except csv.Error as e:  # a field over the csv module's size limit, a stray NUL
            raise ValueError(f"{path}: glossary CSV could not be read ({e})") from None
    return Glossary(entries)
