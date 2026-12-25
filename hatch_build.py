"""Build hook: put the built frontend and the documentation in the wheel.

frontend/dist becomes havn/static, docs/ becomes havn/wiki/pages, and
mkdocs.yml, whose nav orders the wiki, becomes havn/wiki/mkdocs.yml.

Only the standard (installed) wheel gets them. An editable install must NOT
materialize a top-level ``havn/static`` directory in site-packages: that
directory has no ``__init__.py`` (the real package is served from ``src/havn``
via the editable .pth), so it turns ``havn`` into a namespace-package portion.
Under parallel test workers on Linux that breaks import resolution of
``havn.server.app`` (routers end up empty; see the ``/api/resources/stream``
nightly failure). Editable installs read ``frontend/dist`` and ``docs`` from
the checkout at runtime, so they need no force-include.
"""
from __future__ import annotations

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

INCLUDES = {
    "frontend/dist": "havn/static",
    "docs": "havn/wiki/pages",
    "mkdocs.yml": "havn/wiki/mkdocs.yml",
}


class IncludeHook(BuildHookInterface):
    PLUGIN_NAME = "havn-includes"

    def initialize(self, version, build_data):
        # ``standard`` = the real wheel; ``editable`` = pip install -e.
        if self.build_config.builder.PLUGIN_NAME == "wheel" and version != "editable":
            build_data.setdefault("force_include", {}).update(INCLUDES)
