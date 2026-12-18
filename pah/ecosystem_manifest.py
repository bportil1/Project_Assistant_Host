"""Versioned installation declarations, not local state or readiness evidence.

The packaged resource is read using only the standard library, including during
bootstrap on Python 3.10. No source lookup, Git, package import or installation
is performed by the parser. Owner metadata remains authoritative for installing
third-party dependencies; the inter-component edges here record policy/evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files
import json
import re
from types import MappingProxyType
from typing import Mapping
from urllib.parse import urlsplit


class ManifestError(ValueError):
    """Invalid or unsupported ecosystem declaration."""


@dataclass(frozen=True)
class PackageDeclaration:
    distribution: str
    identity_evidence: str
    default_extra: str | None
    imports: tuple[str, ...]
    compatibility_tests: tuple[str, ...]
    entry_points: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class GitHint:
    remote: str
    default_branch: str | None
    repository_url: str | None
    provenance: str


@dataclass(frozen=True)
class Dependency:
    component: str
    constraint: str
    when_extra: str | None
    evidence: str
    basis: str


@dataclass(frozen=True)
class ComponentDeclaration:
    key: str
    role: str
    label: str
    repository_name: str | None
    aliases: tuple[str, ...]
    required_in_all_profiles: bool
    source_kinds: tuple[str, ...]
    git_hint: GitHint | None
    package: PackageDeclaration | None
    dependencies: tuple[Dependency, ...]
    owner_contract: str

    @property
    def acquisition_repository(self) -> GitHint | None:
        """Only release-owned declarations, never old hints, authorize a target."""
        return self.git_hint if self.git_hint and self.git_hint.provenance == "release_registry" else None

    @property
    def legacy_path(self) -> str:
        if self.role == "host":
            return "."
        if self.repository_name is None:
            raise ManifestError(f"{self.key} has no verified source mapping")
        return "modules/" + self.repository_name


@dataclass(frozen=True)
class EcosystemManifest:
    schema_version: int
    components: Mapping[str, ComponentDeclaration]
    aliases: Mapping[str, str]
    required_shared_assets: tuple[str, ...] = ()

    def component(self, key: str) -> ComponentDeclaration:
        return self.components[self.aliases.get(key, key)]


def _fail(where: str, detail: str) -> None:
    raise ManifestError(f"{where}: {detail}")


def _object(value, keys: set[str], where: str) -> dict:
    if not isinstance(value, dict) or set(value) != keys:
        _fail(where, f"expected object with fields {', '.join(sorted(keys))}")
    return value


def _string(value, where: str, *, pattern: str | None = None) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip() or any(ord(c) < 32 for c in value):
        _fail(where, "expected nonempty string without surrounding whitespace or control characters")
    if pattern is not None and not re.fullmatch(pattern, value):
        _fail(where, "invalid identifier or syntax")
    return value


def _optional(value, where: str, *, pattern: str | None = None) -> str | None:
    return None if value is None else _string(value, where, pattern=pattern)


def _strings(value, where: str, *, pattern: str | None = None) -> tuple[str, ...]:
    if not isinstance(value, list):
        _fail(where, "expected array")
    result = tuple(_string(item, where, pattern=pattern) for item in value)
    if len(result) != len(set(result)):
        _fail(where, "duplicate values")
    return result


def _choice(value, choices: set[str], where: str) -> str:
    result = _string(value, where)
    if result not in choices:
        _fail(where, f"expected one of {', '.join(sorted(choices))}")
    return result


_ID = r"[a-z][a-z0-9_]*"
_NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
_CONSTRAINT = r"(?:>=|<=|==|!=|>|<)\d+(?:\.\d+)*(?:,(?:>=|<=|==|!=|>|<)\d+(?:\.\d+)*)*"
_EVIDENCE = {"archive_metadata", "host_declaration_unverified", "pending_owner_verification"}


def _package(raw, where: str) -> PackageDeclaration | None:
    if raw is None:
        return None
    data = _object(raw, set(PackageDeclaration.__dataclass_fields__), where)
    pairs = data["entry_points"]
    if not isinstance(pairs, list) or any(not isinstance(p, list) or len(p) != 2 for p in pairs):
        _fail(where, "invalid entry-point pairs")
    entries = tuple((_string(p[0], where, pattern=_NAME), _string(p[1], where, pattern=_NAME)) for p in pairs)
    if len(entries) != len(set(entries)):
        _fail(where, "duplicate entry points")
    tests = _strings(data["compatibility_tests"], where)
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", p) or any(part in {".", ".."} for part in p.split("/")) for p in tests):
        _fail(where, "compatibility tests must be source-relative paths")
    return PackageDeclaration(
        _string(data["distribution"], where, pattern=_NAME),
        _choice(data["identity_evidence"], _EVIDENCE, where),
        _optional(data["default_extra"], where, pattern=_NAME),
        _strings(data["imports"], where, pattern=r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"),
        tests, entries,
    )


def _git(raw, where: str, schema: int) -> GitHint | None:
    if raw is None:
        return None
    data = _object(raw, set(GitHint.__dataclass_fields__), where)
    branch = (_optional(data["default_branch"], where, pattern=r"[A-Za-z0-9][A-Za-z0-9_./-]*")
              if schema == 2 else _string(data["default_branch"], where, pattern=r"[A-Za-z0-9][A-Za-z0-9_./-]*"))
    remote = _string(data["remote"], where, pattern=_NAME)
    address = _optional(data["repository_url"], where)
    provenance = _choice(data["provenance"],
                         {"release_registry"} if schema == 2 else {"legacy_host_declaration_unverified"}, where)
    if schema == 2:
        # Release registry URLs are literal credential-free SSH/HTTPS addresses.
        # Local mirrors and archive imports belong to per-installation overrides.
        if remote != "origin" or address is None:
            _fail(where, "release repository requires an exact origin address")
        if not re.fullmatch(r"(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9][A-Za-z0-9.-]*:[A-Za-z0-9_./~+-]+", address):
            try:
                url = urlsplit(address)
                valid = (url.scheme in {"https", "ssh"} and bool(url.hostname and url.path)
                         and url.password is None and not url.query and not url.fragment
                         and (url.scheme != "https" or url.username is None)
                         and not any(c.isspace() for c in address))
                _ = url.port
            except ValueError:
                valid = False
            if not valid:
                _fail(where, "invalid release repository address")
    return GitHint(remote, branch, address, provenance)


def _dependency(raw, where: str) -> Dependency:
    data = _object(raw, set(Dependency.__dataclass_fields__), where)
    return Dependency(_string(data["component"], where, pattern=_ID),
                      _string(data["constraint"], where, pattern=_CONSTRAINT),
                      _optional(data["when_extra"], where, pattern=_NAME),
                      _string(data["evidence"], where),
                      _choice(data["basis"], {"archive_metadata", "required_infrastructure_policy"}, where))


def parse_manifest(raw: str) -> EcosystemManifest:
    """Validate release registry v2 and read legacy v1 declarations strictly."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                _fail("manifest", f"duplicate JSON key {key!r}")
            result[key] = value
        return result

    try:
        data = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, TypeError) as exc:
        raise ManifestError(f"Invalid ecosystem JSON: {exc}") from exc
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] not in {1, 2}:
        _fail("manifest", "unsupported schema version")
    schema = data["schema_version"]
    data = _object(data, {"schema_version", "components"} | ({"required_shared_assets"} if schema == 2 else set()), "manifest")
    assets = (_strings(data["required_shared_assets"], "shared asset contract", pattern=r"[A-Za-z0-9_.-]+\.(?:css|mjs)")
              if schema == 2 else ("interactive_graph_view.mjs", "interactive_graph_view.css"))
    if schema == 2 and not assets:
        _fail("manifest", "required shared asset contract is empty")
    if not isinstance(data["components"], dict) or not data["components"]:
        _fail("manifest", "expected nonempty components object")
    schema = data["schema_version"]
    components = {}
    aliases = {}
    distributions = set()
    repositories = set()
    roles = {"host", "infrastructure", "application", "companion"}
    for key, raw_component in data["components"].items():
        _string(key, "component ID", pattern=_ID)
        c = _object(raw_component, set(ComponentDeclaration.__dataclass_fields__) - {"key"}, key)
        role = _choice(c["role"], roles, key)
        if type(c["required_in_all_profiles"]) is not bool or c["required_in_all_profiles"] != (role in {"host", "infrastructure"}):
            _fail(key, "requiredness does not match role")
        repository = _optional(c["repository_name"], key, pattern=_NAME)
        kinds = _strings(c["source_kinds"], key)
        if set(kinds) - {"git", "extracted", "bundled"}:
            _fail(key, "unsupported source kind")
        package = _package(c["package"], key)
        git = _git(c["git_hint"], key, schema)
        if role == "companion":
            if repository is not None or kinds or package is not None or git is not None:
                _fail(key, "companion source/package contract is not established in schema v1")
        elif repository is None or package is None or not kinds:
            _fail(key, "missing source/package declaration")
        if schema == 1 and (role == "application") != (git is not None):
            _fail(key, "legacy Git projection must be defined only for applications")
        if schema == 2 and role != "companion" and git is None:
            _fail(key, "managed release repository declaration required")
        if repository is not None:
            normalized = repository.casefold()
            if normalized in repositories:
                _fail(key, "duplicate repository name")
            repositories.add(normalized)
        if package is not None:
            normalized = re.sub(r"[-_.]+", "-", package.distribution).lower()
            if normalized in distributions:
                _fail(key, "duplicate package identity")
            distributions.add(normalized)
        names = _strings(c["aliases"], key, pattern=_ID)
        for alias in names:
            if alias in data["components"] or alias in aliases:
                _fail(key, f"ambiguous alias {alias!r}")
            aliases[alias] = key
        if not isinstance(c["dependencies"], list):
            _fail(key, "expected dependency array")
        deps = tuple(_dependency(dep, key) for dep in c["dependencies"])
        if len({(d.component, d.when_extra) for d in deps}) != len(deps):
            _fail(key, "duplicate dependency edges")
        if any(d.when_extra is not None and (package is None or d.when_extra != package.default_extra) for d in deps):
            _fail(key, "dependency extra does not match declared default extra")
        components[key] = ComponentDeclaration(key, role, _string(c["label"], key), repository, names,
                                                c["required_in_all_profiles"], kinds, git, package, deps,
                                                _choice(c["owner_contract"], _EVIDENCE, key))
    if {c.key for c in components.values() if c.role == "host"} != {"pah"} or not ("pah_shared" in components and components["pah_shared"].role == "infrastructure"):
        _fail("manifest", "required PAH host and PAH_Shared identities missing")
    if not any(d.component == "pah_shared" and d.when_extra is None for d in components["pah"].dependencies):
        _fail("pah", "required shared infrastructure edge missing")
    # Include conditional edges in conservative cycle validation; planning must
    # not accidentally introduce cyclic execution when a default extra is used.
    visiting, visited = set(), set()
    def visit(key):
        if key in visiting:
            _fail(key, "dependency cycle")
        if key in visited:
            return
        visiting.add(key)
        for dep in components[key].dependencies:
            if dep.component not in components:
                _fail(key, f"unknown dependency {dep.component!r}")
            visit(dep.component)
        visiting.remove(key)
        visited.add(key)
    for key in components:
        visit(key)
    return EcosystemManifest(schema, MappingProxyType(components), MappingProxyType(aliases), assets)


def load_manifest() -> EcosystemManifest:
    """Read the versioned, package-owned resource (no user config lookup)."""
    try:
        raw = files("pah").joinpath("ecosystem_manifest.json").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ManifestError(f"Cannot read packaged ecosystem manifest: {exc}") from exc
    return parse_manifest(raw)
