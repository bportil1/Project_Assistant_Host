"""Presentation-only workspace Home inventory; no implicit context or launches."""
from urllib.parse import urlsplit

from .module_catalog import is_shared_infrastructure_module, module_category


def workspace_application_entries(workspace, manifests):
    """One catalog projection for the directory and the workspace Home."""
    entries = []
    for module_id in dict.fromkeys(workspace.get("enabled_modules", ())):
        if is_shared_infrastructure_module(module_id):
            continue
        manifest = manifests.get(module_id)
        if manifest is None:
            entries.append({"module_id": module_id, "display_name": module_id,
                            "installed": False, "category": "unavailable", "category_label": "Unavailable"})
            continue
        category, label = module_category(manifest)
        entries.append({"module_id": module_id, "display_name": manifest.display_name,
                        "installed": True, "category": category, "category_label": label,
                        "description": manifest.description, "version": manifest.version,
                        "capabilities": list(manifest.capabilities)})
    return entries


def scoped_instance(route, workspace_id, host_id):
    return (route.get("workspace_id") == workspace_id
            and route.get("owner_instance_id") == host_id
            and bool(route.get("module_instance_id")))


def local_instance_url(route):
    """Only explicit loopback browser targets; do not turn arbitrary URLs into links."""
    if not route.get("managed_process") or route.get("lifecycle") != "running":
        return None
    value = route.get("url")
    if not isinstance(value, str) or any(ord(ch) < 33 for ch in value) or "\\" in value:
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                or parsed.username is not None or parsed.password is not None
                or parsed.port is None or parsed.port != route.get("port")):
            return None
    except ValueError:
        return None
    return value


def workspace_home_inventory(workspace, manifests, routes, *, host_id, adapter_ids):
    entries = workspace_application_entries(workspace, manifests)
    scoped = [r for r in routes if scoped_instance(r, workspace["id"], host_id)
              and not is_shared_infrastructure_module(r.get("module_id"))]
    applications = []
    missing = []
    for entry in entries:
        if not entry["installed"]:
            missing.append(entry)
            continue
        instances = [{"id": r["module_instance_id"], "lifecycle": r.get("lifecycle") or "unreported",
                      "project_id": r.get("workspace_project_id"), "project_path": r.get("host_project_id"), "openable": local_instance_url(r) is not None}
                     for r in scoped if r.get("module_id") == entry["module_id"]]
        applications.append({**entry, "adapter_registered": entry["module_id"] in adapter_ids,
                             "instances": instances})
    return {"applications": applications, "missing": missing, "instance_count": len(scoped),
            "legacy_shared": any(is_shared_infrastructure_module(m) for m in workspace.get("enabled_modules", ())),
            "unavailable_projects": [p for p in workspace.get("projects", ()) if not p.get("available")],
            "unavailable_resources": [role for role, r in workspace.get("resources", {}).items() if not r.get("available")]}
