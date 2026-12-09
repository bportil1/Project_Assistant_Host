"""Explicit project launch context; never uses the mutable editor selection."""
from pathlib import Path
from pah.contracts import ModuleContext
from pah.core.workspace import WorkspaceError

# Source-audited adapters with independent process recipes that consume an
# explicit repository/project root. Other adapters require their own audit.
PROJECT_LAUNCH_MODULES = frozenset({'ml_lab', 'pypique', 'code_analyzer'})


def project_launch_context(workspace, project_id, module_id, *, runtime, launch_session_id=None):
    if not workspace or not workspace.get('id'):
        raise WorkspaceError('Unknown workspace')
    if module_id not in PROJECT_LAUNCH_MODULES or module_id not in workspace.get('enabled_modules', ()):
        raise WorkspaceError('Application is not enabled or has no audited project launch contract')
    project = next((p for p in workspace.get('projects', ()) if p['id'] == project_id), None)
    if not project or not project.get('available') or not project.get('path'):
        raise WorkspaceError('Selected project is not available in this workspace')
    root = Path(project['path']).resolve(strict=True)
    if not root.is_dir():
        raise WorkspaceError('Selected project is not a directory')
    # Do not inherit workspace-wide repository/output roles: they may refer
    # to another project. Module defaults remain relative to the chosen root.
    return ModuleContext(project_root=root, working_root=root,
                         workspace_id=workspace['id'], workspace_name=workspace.get('name'),
                         workspace_project_id=project['id'], launch_session_id=launch_session_id, resources={'repository': root},
                         runtime=runtime).for_module(module_id)
