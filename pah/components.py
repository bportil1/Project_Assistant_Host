"""Standalone source-owner registry used by setup, update, and diagnostics.

The registry describes integration requirements without taking ownership away from
standalone modules. Each module still owns its own pyproject and vendor scripts;
PAH installs independent repositories under its ignored modules/ directory.
"""
from __future__ import annotations

from dataclasses import dataclass

from .ecosystem_manifest import load_manifest


@dataclass(frozen=True)
class PythonComponent:
    key: str
    label: str
    path: str
    install_spec: str
    imports: tuple[str, ...]
    required: bool = True
    compatibility_tests: tuple[str, ...] = ("tests",)
    pah_entry_points: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class GitComponent:
    """An independent managed source repository under PAH/modules/."""

    key: str
    label: str
    path: str
    repository_url: str | None = None
    remote: str = "origin"
    default_branch: str | None = "main"
    required: bool = True


@dataclass(frozen=True)
class BrowserAsset:
    key: str
    label: str
    owner: str
    script: str
    markers: tuple[str, ...]
    required: bool = True


@dataclass(frozen=True)
class SystemTool:
    key: str
    label: str
    command: str
    affects: str
    required: bool = False
    auto_install: bool = False
    installer: str | None = None
    package_name: str | None = None


# Canonical static identities. Legacy setup handles shared bootstrap separately;
# do not insert shared or the unresolved companion into its application loops.
ECOSYSTEM = load_manifest()


def _python_projection(component):
    package = component.package
    path = component.legacy_path
    return PythonComponent(
        key=component.key, label=component.label, path=path,
        install_spec=path + (f"[{package.default_extra}]" if package.default_extra else ""),
        imports=package.imports, required=component.required_in_all_profiles,
        compatibility_tests=package.compatibility_tests, pah_entry_points=package.entry_points,
    )


def _git_projection(component):
    hint = component.git_hint
    return GitComponent(
        key=component.key, label=component.label, path=component.legacy_path,
        repository_url=hint.repository_url, remote=hint.remote,
        default_branch=hint.default_branch, required=component.required_in_all_profiles,
    )


PYTHON_COMPONENTS = tuple(_python_projection(c) for c in ECOSYSTEM.components.values()
                          if c.role in {"host", "application"})
GIT_COMPONENTS = tuple(_git_projection(c) for c in ECOSYSTEM.components.values()
                       if c.role == "application")


BROWSER_ASSETS = (
    BrowserAsset(
        key="pah_ace",
        required=False,
        label="Ace editor",
        owner="PAH",
        script="scripts/vendor_ace.py",
        markers=("pah/web/static/vendor/ace/ace.js",),
    ),
    BrowserAsset(
        key="pah_xterm",
        required=False,
        label="xterm.js + fit addon",
        owner="PAH",
        script="scripts/vendor_xterm.py",
        markers=(
            "pah/web/static/vendor/xterm/xterm.js",
            "pah/web/static/vendor/xterm/xterm.css",
            "pah/web/static/vendor/xterm/addon-fit.js",
        ),
    ),
    BrowserAsset(
        key="workbench_ace",
        required=False,
        label="Ace notebook editor",
        owner="Document Workbench",
        script="modules/Research_Document_Workbench/scripts/vendor_ace.py",
        markers=("modules/Research_Document_Workbench/tech_documents/web/static/vendor/ace/ace.js",),
    ),
    BrowserAsset(
        key="workbench_reveal",
        required=False,
        label="Reveal.js",
        owner="Document Workbench",
        script="modules/Research_Document_Workbench/scripts/vendor_reveal.py",
        markers=(
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/reveal/dist/reveal.js",
        ),
    ),
    BrowserAsset(
        key="workbench_preview",
        required=False,
        label="Local Markdown, mathematics and diagram preview libraries",
        owner="Document Workbench",
        script="modules/Research_Document_Workbench/scripts/vendor_preview.py",
        markers=(
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/VERSIONS",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/marked/lib/marked.umd.js",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/dompurify/dist/purify.min.js",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/highlight/highlight.min.js",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/highlight/styles/github-dark.min.css",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/katex/dist/katex.min.css",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/katex/dist/katex.min.js",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/katex/dist/contrib/auto-render.min.js",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/mermaid/dist/mermaid.min.js",
            "modules/Research_Document_Workbench/tech_documents/web/static/vendor/preview/jspdf/dist/jspdf.umd.min.js",
        ),
    ),
)


SYSTEM_TOOLS = (
    SystemTool(
        key="git",
        required=False,
        label="Git",
        command="git",
        affects="optional repository lifecycle",
    ),
    SystemTool(
        key="graphviz",
        label="Graphviz",
        command="dot",
        affects="graph rendering/export workflows",
        auto_install=True,
        installer="package",
        package_name="graphviz",
    ),
    SystemTool(
        key="quarto",
        label="Quarto",
        command="quarto",
        affects="DOCX/PPTX and selected notebook exports",
        auto_install=True,
        installer="quarto_release",
    ),
    SystemTool(
        key="latex",
        label="LaTeX",
        command="pdflatex",
        affects="LaTeX, PDF, and Beamer builds",
    ),
)
