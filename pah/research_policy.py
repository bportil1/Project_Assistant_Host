"""PAH-owned Research Search launch boundary (not owner-side search enforcement)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import urllib.request
from urllib.parse import urlsplit

from .external_policy import ExternalPolicyError, require_external
from .runtime_policy import bind_runtime_policy


def research_child_environment(root: Path) -> dict[str, str]:
    """Bind a legacy hosted owner child without mutating the host environment."""
    try:
        require_external(root, "research_service")
        env = os.environ.copy()
        bind_runtime_policy(root, env, isolated=False)
        if env["PAH_EXTERNAL_POLICY_ALLOW"] != "1":
            raise PermissionError("Inherited or current restrictions block Research Search.")
        return env
    except ExternalPolicyError as exc:
        raise PermissionError(str(exc)) from exc


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ResearchLaunchGate:
    """Guard the known hosted companion launch route without changing owner state."""

    def __init__(self, application, root: Path):
        self.application = application
        self.root = root

    def __call__(self, environ, start_response):
        if environ.get("PATH_INFO", "").rstrip("/") == "/api/research-search/launch":
            try:
                require_external(self.root, "research_service")
            except ExternalPolicyError as exc:
                body = json.dumps({"ok": False, "error": f"Host external communication policy: {exc}"}).encode()
                start_response("403 Forbidden", [("Content-Type", "application/json"), ("Content-Length", str(len(body)))])
                return [body]
            # A private WSGI extension, never a client-provided HTTP header.
            environ = {**environ, "pah.research_policy.bind_child":
                       lambda: research_child_environment(self.root)}
        return self.application(environ, start_response)


def open_research_launch(root: Path, request: urllib.request.Request, *, timeout: float = 6.0):
    """Recheck the host policy and dispatch exclusively to a literal loopback endpoint."""
    target = urlsplit(request.full_url)
    if (target.scheme != "http" or target.hostname not in {"127.0.0.1", "::1"}
            or target.username is not None or target.password is not None
            or target.path != "/api/research-search/launch" or target.query or target.fragment
            or request.get_method() != "POST"):
        raise ExternalPolicyError("Research launch requires the known loopback control endpoint.")
    require_external(root, "research_service")
    # Never allow environment proxies or HTTP redirects to turn local IPC into
    # an outside request. The owner still controls its separate search process.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    return opener.open(request, timeout=timeout)
