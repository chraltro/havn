"""Everything in havn that is for more than one person.

Nothing outside this package imports it. havn finds it through :mod:`havn.parts`
and works without it, for one person.
"""
from havn.parts import Part

_ROUTES = "havn.together.routes"

PART = Part(
    name="havn.together",
    people="havn.together.accounts:accounts",
    log="havn.together.log:log",
    links="havn.together.links:links",
    routes=tuple(f"{_ROUTES}.{name}:router" for name in (
        "auth", "people", "governance", "audit", "nightly_backup", "bi", "odata",
        "sharing", "report_links", "links", "shared", "pr")),
    commands=tuple(f"havn.together.cli.{name}" for name in ("serve", "users", "rls", "pr", "flight")),
    busy=("havn.together.pr.build:busy",),
    interrupted=("havn.together.pr.build:close_interrupted",),
    services=("havn.together.nightly_backup:Service",),
    nightly_backup="havn.together.nightly_backup:status",
    on_front_page=(f"{_ROUTES}.auth:on_front_page", f"{_ROUTES}.bi:on_front_page"),
)
