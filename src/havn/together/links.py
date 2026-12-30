"""The links of this workspace, for havn itself (:mod:`havn.engine.links`)."""

from __future__ import annotations

from havn.engine.links import NoLinks


def sharing_config():
    """What ``project.yml`` says of links; as it is when it says nothing where the file cannot be read."""
    from havn.server.deps import get_config

    try:
        return get_config().sharing
    except Exception:
        from havn.config import SharingConfig

        return SharingConfig()


class Links(NoLinks):
    def choices(self) -> dict:
        from havn.together.report_links import LINK_DAYS

        cfg = sharing_config()
        cap = cfg.max_public_link_days
        days = [d for d in LINK_DAYS if not cap or d <= cap] or ([cap] if cap else [])
        return {"enabled": bool(cfg.public_links and days), "days": days}

    def on(self) -> bool:
        return sharing_config().public_links

    def to_answer(self, conn, slug: str) -> list[dict]:
        from havn.together.sharing import list_shares

        return [s for s in list_shares(conn) if s["answer"] == slug and s["status"] == "active"]

    def to_report(self, conn, report_id: str) -> list[dict]:
        from havn.together.report_links import list_links

        return list_links(conn, report_id)

    def run_as(self, conn, dashboard_id: str) -> list[tuple[str | None, str]]:
        from havn.together.sharing import run_as

        return run_as(conn, dashboard_id)

    def stop(self, conn, slug: str, by: str) -> list[str]:
        from havn.together.sharing import stop_shares

        return stop_shares(conn, slug, by)

    def revive(self, conn, ids: list[str]) -> None:
        from havn.together.sharing import revive_shares

        revive_shares(conn, ids)

    def dashboard_deleted(self, conn, dashboard_id: str) -> None:
        from havn.together.sharing import delete_shares_for_dashboard

        delete_shares_for_dashboard(conn, dashboard_id)

    def report_deleted(self, conn, report_id: str) -> None:
        from havn.together.report_links import report_deleted

        report_deleted(conn, report_id)


links = Links()
