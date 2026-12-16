"""Read-only source observations, separate from acquisition and installation.

An identity match is a local metadata observation, not provenance, dependency
verification or permission to execute owner code. Bundle authorization is P2.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import subprocess

from .components import ECOSYSTEM


@dataclass(frozen=True)
class SourceObservation:
    component_id: str
    origin: str
    candidate: str | None
    resolved_path: str | None
    source_kind: str
    status: str
    diagnostic: str
    expected_distribution: str | None = None
    observed_distribution: str | None = None
    git_root: str | None = None
    standalone_eligible: bool = False

    def to_dict(self) -> dict:
        return {"schema": "pah-source-observation@1", **asdict(self),
                "installation_verified": False, "execution_authorized": False}


def _canonical_distribution(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _git_root(path: Path) -> tuple[str, Path | None, str]:
    # Do not let inherited repository/index variables redirect inspection.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(LC_ALL="C", GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0",
               GIT_OPTIONAL_LOCKS="0")
    try:
        result = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"],
                                env=env, capture_output=True, text=True, check=False)
    except (OSError, ValueError, UnicodeError) as exc:
        return "unknown", None, f"Git inspection unavailable: {exc}"
    if result.returncode == 0 and result.stdout.strip():
        return "git", Path(result.stdout.strip()).resolve(), ""
    if "not a git repository" in result.stderr.lower():
        # A damaged .git marker is not evidence of a static extracted source.
        for parent in (path, *path.parents):
            marker = parent / ".git"
            if marker.exists() or marker.is_symlink():
                return "unknown", None, "Git marker exists but checkout ownership could not be established."
        return "non_git", None, ""
    return "unknown", None, "Git could not establish checkout ownership: " + result.stderr.strip()


def _distribution(path: Path) -> tuple[str | None, str]:
    metadata = path / "pyproject.toml"
    if not metadata.is_file():
        return None, "Static project.name unavailable; setup.py is never executed by inspection."
    if not metadata.resolve().is_relative_to(path):
        return None, "Project metadata resolves outside the component source."
    try:
        try:
            import tomllib as parser
        except ImportError:
            import tomli as parser  # optional on Python 3.10; no implicit installation
    except ImportError:
        return None, "TOML parser unavailable; Python 3.10 requires a locally available tomli."
    try:
        with metadata.open("rb") as stream:
            document = parser.load(stream)
    except (OSError, ValueError, UnicodeError) as exc:
        return None, f"Cannot read static project metadata: {exc}"
    project = document.get("project", {})
    name = project.get("name") if isinstance(project, dict) else None
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?", name):
        return None, "Static project.name is absent or invalid."
    return name, ""


def managed_source_path(root: Path, key: str) -> Path:
    """Single installation location; independent repository ownership."""
    owner = ECOSYSTEM.component(key)
    if owner.role not in {"application", "infrastructure"} or not owner.repository_name:
        raise ValueError(f"{key}: no managed module directory")
    return root.resolve() / "modules" / owner.repository_name


def managed_directory_error(root: Path) -> str | None:
    """Reject redirects and tracked host contents; never retire gitlinks implicitly."""
    root = root.resolve()
    modules = root / "modules"
    if modules.is_symlink() or (modules.exists() and not modules.is_dir()):
        return "Managed modules/ must be a real directory, not a link or file."
    state, top, detail = _git_root(root)
    if state == "unknown" or (top is not None and top != root):
        return "Cannot verify host Git ownership: " + detail
    if state == "git":
        ignore = root / ".gitignore"
        if not ignore.is_file() or "/modules/" not in ignore.read_text(encoding="utf-8").splitlines():
            return "Host .gitignore must contain /modules/ before acquisition."
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_ALLOW_PROTOCOL="file", GIT_OPTIONAL_LOCKS="0")
        tracked = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", "modules/"],
                                 env=env, capture_output=True, check=False)
        if tracked.returncode or tracked.stdout:
            return "Host index contains modules/ entries or cannot be checked. Retire tracked legacy entries explicitly before acquisition."
        ignored = subprocess.run(["git", "-C", str(root), "check-ignore", "--no-index", "--", "modules/.pah-ignore-probe"],
                                 env=env, capture_output=True, check=False)
        if ignored.returncode != 0:
            return "Host modules/ must be excluded by .gitignore before acquisition."
    return None


def inspect_source(host_root: Path, component_id: str, candidate: str | Path | None,
                   *, origin: str = "explicit", bundle_root: Path | None = None, managed_staging: bool = False) -> SourceObservation:
    """Classify one candidate without mutating files or running project code.

    bundle_root is an explicit proposed distribution context, not a verified
    bundle manifest. Nested bundle sources remain ineligible for standalone use.
    """
    try:
        component = ECOSYSTEM.component(component_id)
    except KeyError as exc:
        raise ValueError(f"Unknown component: {component_id!r}") from exc
    expected = component.package.distribution if component.package else None
    raw = str(candidate) if candidate is not None else None
    resolved = None
    git_top = None
    observed = None

    def record(kind: str, status: str, detail: str, eligible: bool = False) -> SourceObservation:
        return SourceObservation(component.key, origin, raw, str(resolved) if resolved is not None else None,
                                 kind, status, detail, expected, observed,
                                 str(git_top) if git_top is not None else None, eligible)

    if expected is None:
        return record("unresolved", "unverified", "Component has no established source/package identity.")
    if candidate is None:
        return record("missing", "missing", "No source candidate selected.")
    try:
        lexical = Path(candidate).expanduser()
        if not lexical.is_absolute():
            return record("invalid", "invalid", "Source candidate must be an absolute path.")
        resolved = lexical.resolve()
        host = host_root.resolve()
        if bundle_root is not None and not bundle_root.expanduser().is_absolute():
            return record("invalid", "invalid", "Proposed bundle root must be absolute.")
        bundle = bundle_root.expanduser().resolve() if bundle_root is not None else None
        managed = False
        if component.role in {"application", "infrastructure"}:
            canonical = managed_source_path(host, component.key)
            managed = lexical == canonical or (managed_staging and lexical.parent.parent == canonical.parent
                and lexical.name == "source" and lexical.parent.name.startswith((".pah-clone-", ".pah-acquire-")))
        if managed:
            problem = managed_directory_error(host)
            if problem:
                return record("prohibited", "invalid", problem)
            if resolved != lexical or lexical.is_symlink():
                return record("prohibited", "invalid", "Managed source must not be a symbolic link.")
            marker = lexical / ".git"
            if marker.is_symlink() or marker.is_file():
                return record("prohibited", "invalid", "Managed Git sources must be independent clones, not gitlinks or linked worktrees.")
        in_bundle = bundle is not None and (resolved == bundle or bundle in resolved.parents)
        if bundle is not None and not in_bundle:
            return record("invalid", "invalid", "Candidate is outside the proposed bundle root.")
        if component.role != "host" and not managed and (resolved == host or host in resolved.parents
                                         or lexical == host or host in lexical.parents
                                         or lexical == host_root.absolute() or host_root.absolute() in lexical.parents) and not in_bundle:
            return record("prohibited", "invalid", "Use the canonical managed modules/ directory.")
        if not resolved.exists():
            if lexical.is_symlink():
                return record("invalid", "invalid", "Source symbolic link has no target.")
            return record("missing", "missing", "Source path does not exist.")
        if resolved.is_file() and resolved.suffix.lower() == ".zip":
            return record("archive", "pending_extraction", "ZIP candidate; archive contents and identity not validated.")
        if not resolved.is_dir():
            return record("invalid", "invalid", "Source is not a directory or ZIP candidate.")
        if not ((resolved / "pyproject.toml").is_file() or (resolved / "setup.py").is_file()):
            return record("invalid", "invalid", "No installable Python project metadata at source root.")
        git_state, git_top, git_detail = _git_root(resolved)
        if git_state == "unknown":
            return record("unknown", "unverified", git_detail)
        if git_top is not None and git_top != resolved and not (in_bundle and git_top == bundle) and not (managed and git_top == host and not (resolved / ".git").exists()):
            return record("nested", "invalid", "Candidate is inside another Git checkout; select the independent root.")
        kind = "bundled" if in_bundle else "git" if git_top == resolved else "extracted"
        if kind not in component.source_kinds:
            return record(kind, "invalid", "Source kind is not declared for this component.")
        observed, detail = _distribution(resolved)
        if observed is None:
            return record(kind, "unverified", detail)
        if _canonical_distribution(observed) != _canonical_distribution(expected):
            return record(kind, "invalid", f"Source declares {observed!r}, not expected {expected!r}.")
        if in_bundle:
            return record(kind, "unverified", "Package identity matches; bundle ownership/provenance verification is pending P2.")
        return record(kind, "valid", "Static distribution identity matches; provenance and installation remain unverified.", True)
    except (OSError, RuntimeError, ValueError) as exc:
        return record("unknown", "unverified", f"Source inspection failed: {exc}")
