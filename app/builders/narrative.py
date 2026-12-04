"""XHTML narrative for Composition.section.text (1..1 in LACCompositionIPS)."""

from __future__ import annotations

from html import escape
from typing import Iterable

XHTML_NS = "http://www.w3.org/1999/xhtml"


def concept_text(concept: dict | None) -> str:
    if not concept:
        return ""
    if concept.get("text"):
        return concept["text"]
    for c in concept.get("coding", []):
        if c.get("display"):
            return c["display"]
    codings = concept.get("coding", [])
    return codings[0].get("code", "") if codings else ""


def div(inner: str) -> dict:
    return {"status": "generated", "div": f'<div xmlns="{XHTML_NS}">{inner}</div>'}


def table(headers: Iterable[str], rows: Iterable[Iterable[str | None]]) -> dict:
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(c)) if c not in (None, '') else '-'}</td>" for c in row) + "</tr>"
        for row in rows
    )
    return div(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")


def paragraph(text: str) -> dict:
    return div(f"<p>{escape(text)}</p>")
