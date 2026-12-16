"""Route the Code Analyzer workflow through its existing managed instance contract."""
from dataclasses import replace
from pathlib import Path
from http.client import HTTPConnection, HTTPException
import json

from .contracts import ModuleContext, RuntimeLaunch
from .runtime import RuntimeRegistryError
from .workspace_home import local_instance_url, scoped_instance


def launch_code_analyzer_step(registry, context: ModuleContext, workspace: dict, *, detached: bool) -> RuntimeLaunch:
    """Keep the selected repository; never accept launch paths from a browser.

    Legacy repository-resource workspaces remain supported. When the selected
    repository is a registered first-class project, attach its exact identity.
    """
    module = "code_analyzer"
    if context.module_id != module:
        raise RuntimeRegistryError("Code Analyzer launch requires its resolved provider context")
    if workspace.get("id") != context.workspace_id:
        raise RuntimeRegistryError("The selected workspace changed; refresh the analysis lab")
    root = context.resource("repository", context.project_root)
    if root is None or not root.is_dir():
        raise RuntimeRegistryError("Select an available repository before opening Code Analyzer")
    root = root.resolve(strict=True)
    if context.host_project_id and context.host_project_id != str(root):
        raise RuntimeRegistryError("Repository and host project identities disagree; refresh the analysis lab")
    matches = [p["id"] for p in workspace.get("projects", ())
               if p.get("available") and p.get("path") and Path(p["path"]).resolve() == root]
    if len(matches) > 1:
        raise RuntimeRegistryError("Several projects bind this repository; open the intended project from Workspace Home")
    project_id = matches[0] if matches else None
    if context.workspace_project_id is not None and context.workspace_project_id != project_id:
        raise RuntimeRegistryError("Repository and workspace project identities disagree")
    if not detached:
        return RuntimeLaunch(module, launched=True, presentation="host_surface", surface="analysis")
    if not registry.can_launch_instance(module):
        raise RuntimeRegistryError("No installed independent Code Analyzer runtime; check Environment / Applications")
    bound = replace(context, project_root=root, working_root=root, host_project_id=str(root),
                    workspace_project_id=project_id, resources={**context.resources, "repository": root})
    try:
        record = registry.launch_instance(module, context=bound)
    except RuntimeError as exc:
        raise RuntimeRegistryError(str(exc)) from exc
    identity = record["module_instance_id"]
    route = registry.route_instance(identity, module_id=module)
    target = local_instance_url(route)
    if (not target or not scoped_instance(route, bound.workspace_id, bound.runtime.get("instance_id"))
            or route.get("host_project_id") != str(root)
            or route.get("workspace_project_id") != project_id):
        # Never open a different instance or an unverified browser target.
        registry.stop_process(identity)
        raise RuntimeRegistryError("Code Analyzer instance has no valid repository-bound local browser target")
    return RuntimeLaunch(module, launched=True, presentation="module_process", url=target,
                         metadata={"module_instance_id": identity, "workspace_id": bound.workspace_id,
                                   "workspace_project_id": project_id})


def code_analyzer_readiness(registry, identity: str) -> dict:
    """Observe the registered local child, without a startup deadline or a scan limit.

    Each probe has a transport timeout; a slow repository scan may continue.
    Never follow redirects, use proxies, or accept a client-provided URL.
    """
    route = registry.route_instance(identity, module_id="code_analyzer")
    target = local_instance_url(route)
    context = registry.instance_context(identity)
    if (not target or not scoped_instance(route, context.workspace_id, context.runtime.get("instance_id"))
            or route.get("host_project_id") != context.host_project_id
            or route.get("workspace_project_id") != context.workspace_project_id):
        raise RuntimeRegistryError("Code Analyzer instance has no valid local browser target")
    connection = HTTPConnection("127.0.0.1", route["port"], timeout=1.0)
    try:
        connection.request("GET", "/api/repository/current")
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeRegistryError(f"Code Analyzer readiness endpoint returned HTTP {response.status}")
        try:
            status = json.loads(response.read())
        except (ValueError, UnicodeError) as exc:
            raise RuntimeRegistryError("Code Analyzer returned an invalid repository status") from exc
    except (OSError, HTTPException):
        return {"ready": False, "module_instance_id": identity}
    finally:
        connection.close()
    if not isinstance(status, dict) or status.get("project_root") != context.host_project_id:
        raise RuntimeRegistryError("Code Analyzer reported a different repository than its launch binding")
    # Do not navigate to a child that exited during the probe.
    current = registry.route_instance(identity, module_id="code_analyzer")
    if local_instance_url(current) != target:
        raise RuntimeRegistryError("Code Analyzer browser target changed during startup")
    return {"ready": True, "module_instance_id": identity, "url": target}
