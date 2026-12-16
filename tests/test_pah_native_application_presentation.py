"""Keep experimental unified workflows dormant during native-app acceptance."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "pah"


def test_unified_shell_is_preserved_but_not_loaded_or_reachable_from_navigation():
    template = (ROOT / "web/templates/index.html").read_text()
    script = (ROOT / "web/static/pah.js").read_text()
    assert 'id="ucaMode"' in template and 'id="codeAnalysisLabMode"' in template
    assert 'data-mode="uca"' not in template
    assert "filename='uca-layout.mjs'" not in template
    assert "filename='uca-provider-navigation.mjs'" not in template
    assert "mode: 'workspace'" in script
    assert "if (mode === 'uca') return false;" in script
    assert "if (mode === 'code_analysis_lab') return (state.moduleProfile.modules || []).some" in script
    assert 'data-mode="analysis"' not in template
    assert "if (codeButton) codeButton.hidden = !workspaceModeSelected('code_analysis_lab');" in script
    assert "setMode('uca')" not in script
    assert "app_focus') === 'code_analyzer'" in script
    assert "await setMode('analysis')" in script
    assert 'id="analysisToolFrame"' in template


def test_native_analyzer_starts_only_on_explicit_launch_and_refuses_wrong_scope():
    app = (ROOT / "app.py").read_text()
    startup = app.split('def start_enabled_full_tools()', 1)[1].split('def open_native_analyzer(', 1)[0]
    assert '"analysis": "code_analyzer"' not in startup
    native = app.split('def open_native_analyzer(', 1)[1].split('def full_tools_status_with_profile', 1)[0]
    assert 'workspaces.root != root' in native
    assert 'full_tools.start("analysis")' in native
    assert 'full_tools.analysis_bound_to(root)' in native
    assert 'full_tools.stop(' not in native
    assert 'installation_jobs.restart_pending()' in native
