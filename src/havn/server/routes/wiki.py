from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException

from havn import wiki

router = APIRouter(prefix="/api/wiki", tags=["wiki"])


@router.get("")
async def list_pages():
    return wiki.list_pages()


@router.get("/search/{query}")
async def search_pages(query: str):
    """Search wiki pages by keyword. Returns matching excerpts."""
    query_lower = query.lower()
    results = []
    for page in wiki.list_pages():
        content = wiki.read_page(page["slug"]) or ""
        if query_lower not in content.lower():
            continue
        # Extract matching lines with surrounding context
        lines = content.splitlines()
        excerpts = []
        for i, line in enumerate(lines):
            if query_lower in line.lower():
                start = max(0, i - 1)
                end = min(len(lines), i + 2)
                excerpts.append("\n".join(lines[start:end]))
                if len(excerpts) >= 3:
                    break
        results.append({"slug": page["slug"], "title": page["title"], "excerpts": excerpts})
    return results


@router.get("/{slug}")
async def get_page(slug: str):
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", slug)
    content = wiki.read_page(safe)
    if content is None:
        raise HTTPException(status_code=404, detail=f"Page '{slug}' not found")
    page = next((p for p in wiki.list_pages() if p["slug"] == safe), None)
    return {
        "slug": safe,
        "title": page["title"] if page else safe,
        "content": content,
        "category": page["category"] if page else "Other",
    }
