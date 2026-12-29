"""Who else sees a saved answer: the dashboards and reports it is on, and the links to it.

It is said before the answer is deleted or another one takes its place.
"""

from __future__ import annotations


def places(conn, slug: str, user: dict) -> dict:
    """``{"dashboards": names, "reports": titles, "links": how many work, "views": how often they were opened}``.

    A dashboard the user may not open is not named. A report that is prepared keeps its numbers, so only drafts count.
    """
    from havn.engine import meeting_store
    from havn.engine.dashboards import store
    from havn.engine.sharing import list_shares
    from havn.engine.wizard.access import may_open_dashboard

    boards = [d for d in store.list_dashboards(conn)
              if any(store.source_of(w) == "answer" and w["source_ref"] == slug for w in d["widgets"])]
    links = [s for s in list_shares(conn) if s["answer"] == slug and s["status"] == "active"]
    return {"dashboards": [d["name"] for d in boards if may_open_dashboard(d, user)],
            "reports": list(dict.fromkeys(r["title"] for r in meeting_store.list_reports(conn)
                                          if slug in (r["answers"] or []) and r["state"] == meeting_store.DRAFT)),
            "links": len(links), "views": sum(s["view_count"] for s in links)}


def said(found: dict, locale: str) -> str:
    """:func:`places` in a sentence or two; empty when nobody else sees the answer."""
    from havn.engine.wizard.copy import t

    names = [f"«{n}»" if locale == "nb" else f"“{n}”" for n in (*found["dashboards"], *found["reports"])]
    out = []
    if names:
        out.append(t("shown.on", locale, names=names[0] if len(names) == 1 else t("names.two", locale, first=", ".join(names[:-1]), last=names[-1])))
    if found["links"]:
        out.append(t("shown.links" if found["views"] else "shown.links_unopened", locale, links=found["links"], views=found["views"]))
    return " ".join(out)
