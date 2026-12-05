"""Internal PDF links (GOTO, named destinations) carried through the translation as a private URI.

insert_htmlbox only makes URI links from <a href>. A span under an internal link gets the href
``x-doctranslate:<json>``; after the page is written, every such URI link is replaced by the internal link it
stands for, over the rect where the translated text landed.
"""

from __future__ import annotations

import json
from urllib.parse import quote, unquote

import pymupdf

SCHEME = "x-doctranslate:"
_KEEP = ("kind", "page", "to", "zoom", "nameddest", "name", "file")


def encode(link: dict) -> str | None:
    """Private URI for an internal link (GOTO, NAMED, GOTOR); None for kinds we do not carry."""
    if link.get("kind") not in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED, pymupdf.LINK_GOTOR):
        return None
    data = {}
    for k in _KEEP:
        v = link.get(k)
        if isinstance(v, pymupdf.Point):
            v = [v.x, v.y]
        if v not in (None, ""):
            data[k] = v
    return SCHEME + quote(json.dumps(data, separators=(",", ":")), safe="")


def decode(uri: str) -> dict:
    data = json.loads(unquote(uri[len(SCHEME):]))
    if "to" in data:
        data["to"] = pymupdf.Point(*data["to"])
    return data


def restore(page: pymupdf.Page) -> None:
    """Turn the private URI links insert_htmlbox made back into internal links, and join link pieces:
    insert_htmlbox makes one rect per word; touching rects on one line with the same target become one link."""
    merged: list[tuple[str, pymupdf.Rect]] = []
    for lk in page.get_links():
        uri = lk.get("uri") or ""
        if lk.get("kind") != pymupdf.LINK_URI or not uri:
            continue
        page.delete_link(lk)
        r = pymupdf.Rect(lk["from"])
        if merged and merged[-1][0] == uri:
            last = merged[-1][1]
            same_row = min(last.y1, r.y1) - max(last.y0, r.y0) > 0.5 * min(last.height, r.height)
            if same_row and r.x0 - last.x1 < 1.0:
                merged[-1] = (uri, last | r)
                continue
        merged.append((uri, r))
    for uri, r in merged:
        target = decode(uri) if uri.startswith(SCHEME) else {"kind": pymupdf.LINK_URI, "uri": uri}
        target["from"] = r
        page.insert_link(target)
