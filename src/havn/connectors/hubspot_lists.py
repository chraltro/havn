"""What an account has in HubSpot's CRM, its own object types included, and how it is read."""

from __future__ import annotations

import time
from typing import Any
from urllib.error import HTTPError

from havn.connectors.service_lists import ServiceList, ask, by_name, load_lists
from havn.engine.utils import plain_name

BASE = "https://api.hubapi.com"
PAGE_DELAY = 0.15  # seconds: about a hundred requests in ten seconds are allowed

_CRM, _SALES = ("Kunder og salg", "Customers and sales"), ("Tilbud og fakturering", "Quotes and billing")
_DONE, _SERVICE = ("Aktiviteter", "Activities"), ("Kundeservice og leveranser", "Service and delivery")
_OTHER, _OWN = ("Oppsett", "Setup"), ("Egne objekter", "Custom objects")


def _object(name: str, kind: str, nb: str, en: str, group: tuple[str, str]) -> ServiceList:
    return ServiceList(name, f"/crm/v3/objects/{kind}", nb, en, group)


LISTS = by_name(
    _object("contacts", "contacts", "Kontakter", "Contacts", _CRM),
    _object("companies", "companies", "Selskaper", "Companies", _CRM),
    _object("deals", "deals", "Salgsmuligheter", "Deals", _CRM),
    _object("tickets", "tickets", "Henvendelser", "Tickets", _SERVICE),
    _object("products", "products", "Varer", "Products", _SALES),
    _object("line_items", "line_items", "Varelinjer", "Line items", _SALES),
    _object("leads", "0-136", "Leads", "Leads", _CRM),
    _object("goals", "0-74", "Mål", "Goals", _CRM),
    _object("quotes", "0-14", "Tilbud", "Quotes", _SALES),
    _object("orders", "0-123", "Ordrer", "Orders", _SALES),
    _object("carts", "0-142", "Handlekurver", "Carts", _SALES),
    _object("invoices", "0-53", "Fakturaer", "Invoices", _SALES),
    _object("payments", "0-101", "Betalinger", "Payments", _SALES),
    _object("subscriptions", "0-69", "Abonnementer", "Subscriptions", _SALES),
    _object("discounts", "0-84", "Rabatter", "Discounts", _SALES),
    _object("fees", "0-85", "Gebyrer", "Fees", _SALES),
    _object("taxes", "0-86", "Mva", "Taxes", _SALES),
    _object("calls", "0-48", "Samtaler", "Calls", _DONE),
    _object("emails", "0-49", "E-poster", "Emails", _DONE),
    _object("meetings", "0-47", "Møter", "Meetings", _DONE),
    _object("notes", "0-46", "Notater", "Notes", _DONE),
    _object("tasks", "0-27", "Oppgaver", "Tasks", _DONE),
    _object("communications", "0-18", "Meldinger", "Messages", _DONE),
    _object("postal_mail", "0-116", "Brev", "Postal mail", _DONE),
    _object("feedback_submissions", "0-19", "Tilbakemeldinger", "Feedback submissions", _SERVICE),
    _object("appointments", "0-421", "Avtalte timer", "Appointments", _SERVICE),
    _object("courses", "0-410", "Kurs", "Courses", _SERVICE),
    _object("listings", "0-420", "Eiendommer", "Listings", _SERVICE),
    _object("services", "0-162", "Tjenester", "Services", _SERVICE),
    _object("projects", "0-970", "Prosjekter", "Projects", _SERVICE),
    _object("users", "0-115", "Brukere", "Users", _OTHER),
    ServiceList("owners", "/crm/v3/owners", "Ansvarlige", "Owners", _OTHER),
    ServiceList("deal_pipelines", "/crm/v3/pipelines/deals", "Salgsprosesser", "Deal pipelines", _OTHER),
    ServiceList("deal_stages", "", "Steg i salgsprosessene", "Deal stages", _OTHER, "deal_pipelines", "stages"),
    ServiceList("ticket_pipelines", "/crm/v3/pipelines/tickets", "Prosesser for henvendelser", "Ticket pipelines", _OTHER),
    ServiceList("ticket_stages", "", "Steg i prosessene for henvendelser", "Ticket stages", _OTHER, "ticket_pipelines", "stages"),
)


def own_objects(api_key: str) -> dict[str, ServiceList]:
    """The object types the account has made itself. None when the key may not see them."""
    try:
        found, _ = ask(f"{BASE}/crm/v3/schemas", {"Authorization": f"Bearer {api_key}"}, retries=1)
    except HTTPError as e:
        if e.code in (401, 429) or e.code >= 500:
            raise
        return {}
    out = {}
    for one in found.get("results") or []:
        said = (one.get("labels") or {}).get("plural") or one.get("name") or one["objectTypeId"]
        name = plain_name(str(one.get("name") or said))
        name = f"own_{name}" if name in LISTS else name
        out[name] = _object(name, one["objectTypeId"], said, said, _OWN)
    return out


def _value(value: Any, kind: str) -> Any:
    """HubSpot writes every value as text."""
    if value in (None, ""):
        return None
    if kind == "number":
        try:
            return float(value) if "." in value or "e" in value.lower() else int(value)
        except ValueError:
            return value
    return value == "true" if kind == "bool" and value in ("true", "false") else value


def load(db: Any, tables: list[str], schema: str, api_key: str) -> None:
    """Every row of ``tables``, with every property the account has for them."""
    headers = {"Authorization": f"Bearer {api_key}"}

    def pages(path: str) -> list[dict]:
        rows, url = [], f"{BASE}{path}?limit=100"
        while url:
            data, _ = ask(url, headers)
            rows += data.get("results") or []
            url = ((data.get("paging") or {}).get("next") or {}).get("link")
            if url:
                time.sleep(PAGE_DELAY)
        return rows

    def read(path: str, one: ServiceList) -> list[dict]:
        rows = pages(path)
        if "/objects/" not in path or not rows:
            return rows
        # A list gives a few properties only. All of them are asked for in the body, since the names do not fit in an address.
        kinds = {p["name"]: p.get("type") or "" for p in ask(f"{BASE}{path.replace('/objects/', '/properties/')}", headers)[0].get("results") or []}
        every = {}
        for i in range(0, len(rows), 100):
            asked = {"properties": list(kinds), "inputs": [{"id": r["id"]} for r in rows[i:i + 100]]}
            every.update({r["id"]: r for r in ask(f"{BASE}{path}/batch/read", headers, asked)[0].get("results") or []})
            time.sleep(PAGE_DELAY)
        out = []
        for row in rows:
            row = {**row, **every.get(row["id"], {})}
            values = {name: _value(value, kinds.get(name, "")) for name, value in (row.pop("properties", None) or {}).items()}
            out.append({**dict.fromkeys(kinds), **values, **row})
        return out

    unknown = [t for t in tables if t.removeprefix("hubspot_") not in LISTS]
    lists = {**own_objects(api_key), **LISTS} if unknown else LISTS
    gone = [t for t in unknown if t.removeprefix("hubspot_") not in lists]
    if gone:
        raise RuntimeError(f"HubSpot no longer has {', '.join(gone)}")
    load_lists(db, tables, schema, "hubspot_", lists, read)
