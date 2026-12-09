"""Pure, declaration-level installation planning; never an installer.

Profiles select component IDs, not workspace modules, paths, versions or
interpreters. Owner dependencies outside the manifest remain unresolved.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable

from .ecosystem_manifest import EcosystemManifest, load_manifest


class ProfileError(ValueError):
    """Invalid installation selection."""


@dataclass(frozen=True)
class InstallationProfile:
    key: str
    label: str
    applications: tuple[str, ...]


def installation_profiles(manifest: EcosystemManifest | None = None) -> tuple[InstallationProfile, ...]:
    manifest = manifest if manifest is not None else load_manifest()
    return (
        InstallationProfile('core', 'Core', ()),
        InstallationProfile('software_quality_lab', 'Software Quality Lab', ('pypique', 'hsqa_dbn')),
        InstallationProfile('code_data_lab', 'Code & Data Lab', ('code_analyzer', 'ml_lab')),
        InstallationProfile('research_workbench', 'Research Workbench', ('tech_documents', 'reference_manager')),
        InstallationProfile('full', 'Full ecosystem', tuple(sorted(c.key for c in manifest.components.values() if c.role == 'application'))),
    )


def plan_installation(profile: str = 'core', *, components: Iterable[str] = (),
                      manifest: EcosystemManifest | None = None) -> dict:
    """Resolve declared edges and default extras in dependency-first order.

    No version solver, source discovery, runtime probes or persistence occurs.
    A successful selection is not permission to execute installation.
    """
    manifest = manifest if manifest is not None else load_manifest()
    if isinstance(components, (str, bytes)):
        raise ProfileError('components must be a sequence of component IDs')
    requested = tuple(components)
    profiles = {p.key: p for p in installation_profiles(manifest)}
    if profile != 'custom':
        if profile not in profiles:
            raise ProfileError(f'Unknown installation profile: {profile!r}')
        if requested:
            raise ProfileError('Explicit components require the custom profile')
        requested = profiles[profile].applications
    selected = set()
    for key in requested:
        if not isinstance(key, str) or not key:
            raise ProfileError('Component IDs must be nonempty strings')
        try:
            selected.add(manifest.component(key).key)
        except KeyError as exc:
            raise ProfileError(f'Unknown component: {key!r}') from exc
    required = {c.key for c in manifest.components.values() if c.required_in_all_profiles}
    roots = required | selected
    order: list[str] = []
    visited: set[str] = set()
    edges: list[dict] = []

    def visit(key: str) -> None:
        if key in visited:
            return
        c = manifest.components[key]
        extra = c.package.default_extra if c.package else None
        for dep in sorted(c.dependencies, key=lambda d: (d.component, d.when_extra or '')):
            if dep.when_extra is not None and dep.when_extra != extra:
                continue
            visit(dep.component)
            edges.append({'consumer': key, **asdict(dep)})
        visited.add(key)
        order.append(key)

    # Put host infrastructure first where independent; dependencies always win.
    for key in sorted(required):
        visit(key)
    for key in sorted(selected):
        visit(key)

    entries = []
    diagnostics = []
    for key in order:
        c = manifest.components[key]
        package = c.package
        reasons = []
        if key in required:
            reasons.append('required_in_all_profiles')
        if key in selected:
            reasons.append('selected')
        if any(edge['component'] == key for edge in edges):
            reasons.append('declared_dependency')
        entries.append({
            'component_id': key, 'label': c.label, 'role': c.role,
            'selection_reasons': reasons,
            'distribution': package.distribution if package else None,
            'default_extra': package.default_extra if package else None,
            'repository_name': c.repository_name,
            'owner_contract': c.owner_contract,
        })
        if package is None or c.repository_name is None:
            diagnostics.append({'component_id': key, 'code': 'unresolved_source_package_contract',
                                'severity': 'blocker', 'message': 'Owner source/package identity is unresolved.'})
        elif c.owner_contract != 'archive_metadata' or package.identity_evidence != 'archive_metadata':
            diagnostics.append({'component_id': key, 'code': 'unverified_owner_contract',
                                'severity': 'blocker', 'message': 'Current owner metadata must be verified before installation.'})
    if 'reference_manager' in visited:
        diagnostics.append({'component_id': 'reference_manager', 'code': 'research_search_relationship_unverified',
                            'severity': 'warning', 'message': 'Research Search companion relationship is unresolved; no required dependency edge is inferred.'})
    return {
        'schema': 'pah-installation-plan@1',
        'manifest_schema_version': manifest.schema_version,
        'profile': profile,
        'selected_component_ids': sorted(selected),
        'required_component_ids': sorted(required),
        'dependency_added_component_ids': sorted(visited - roots),
        'component_order': order,
        'components': entries,
        'declared_dependency_edges': edges,
        'diagnostics': diagnostics,
        'declaration_status': 'blocked' if any(d['severity'] == 'blocker' for d in diagnostics) else 'resolved',
        'execution_authorized': False,
        'installation_verified': False,
        'verification_pending': ['source_identity', 'owner_dependency_resolution', 'environment_selection',
                                 'package_version_compatibility', 'installed_package_and_asset_verification'],
    }
