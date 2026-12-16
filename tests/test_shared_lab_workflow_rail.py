"""LCF-01: actual host adapter consumes the packaged rail without owning its DOM."""
from pathlib import Path
import json
import shutil

import pytest

from pah.labs.workflows import CODE_ANALYSIS_WORKFLOW

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'pah/web'


def test_shared_rail_assets_are_allowlisted(tmp_path):
    pytest.importorskip('flask')
    shared = pytest.importorskip('pah_shared')
    from pah import create_app
    app = create_app(state_dir=tmp_path / 'state')
    with app.test_client() as client:
        for asset in ('lab_workflow_rail.mjs', 'lab_workflow_rail.css'):
            result = client.get('/pah-shared/' + asset)
            assert result.status_code == 200
            assert result.data == shared.static_asset(asset).read_bytes()
        assert client.get('/pah-shared/unknown.js').status_code == 404
        def missing(name):
            raise ValueError('Old shared installation')
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(shared, 'static_asset', missing)
            assert client.get('/pah-shared/lab_workflow_rail.mjs').status_code == 503


@pytest.mark.parametrize('available', [True, False])
def test_actual_host_rail_adapter_offline(available):
    shared = pytest.importorskip('pah_shared')
    pw = pytest.importorskip('playwright.sync_api')
    executable = shutil.which('chromium') or shutil.which('chromium-browser')
    if not executable:
        pytest.skip('Installed Chromium required; no download attempted')
    js = (WEB / 'static/pah.js').read_text()
    # Execute the adapter source from pah.js, substituting only its module URL.
    # Stub only owner-side scientific rendering/network; this is not full-host acceptance.
    pieces = [js[js.index('  const labStateLabels ='):js.index('  function renderCodeAnalysisModuleHealth')],
              js[js.index('  function renderCodeAnalysisWorkflowRail()'):js.index('  function appendLabContractRow(')],
              js[js.index('  function renderCodeAnalysisLab()'):js.index('  async function refreshMlLabStatus()')]]
    steps = [{'step_id':step.step_id,'label':step.label,'provider_module':step.provider_module,
              'capability':step.capability,'state':state} for step,state in zip(CODE_ANALYSIS_WORKFLOW.steps,
                 ['complete','ready','blocked','missing_provider'])]
    steps[1]['resolution']={'provider':{'display_name':'pyPIQUE'}}
    snapshot = {'workflow':{'steps':steps},'recommended_step':'quality_modeling'}
    script = '''const $=id=>document.getElementById(id);
    const state={codeAnalysisLab:{snapshot:null,selectedStep:null,railCollapsed:false}};
    window.events=[];
    const snapshot='''+json.dumps(snapshot)+''';
    const workspaceModeSelected=()=>true,closeServiceMenus=()=>{};
    const setMode=async mode=>events.push(['mode',mode]);
    const api=async url=>{events.push(['api',url]);return snapshot;};
    const toast=(message)=>events.push(['error',message]);
    const renderCodeAnalysisModuleHealth=()=>{};
    const renderCodeAnalysisStepDetail=id=>events.push(['detail',id]);
    '''+'\n'.join(pieces)+'''
    window.openLab=()=>openCodeAnalysisLab();
    window.refreshLab=()=>refreshCodeAnalysisLab();
    window.labState=()=>state.codeAnalysisLab;
    '''
    template = (WEB / 'templates/index.html').read_text()
    root = template[template.index('<aside id="codeAnalysisLabRail"'):template.index('</aside>',template.index('<aside id="codeAnalysisLabRail"'))+len('</aside>')]
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=executable, headless=True,
                                             args=['--no-sandbox', '--disable-background-networking'])
        try:
            page = browser.new_page(viewport={'width':1400,'height':850})
            page.route('**/*', lambda route: route.abort())
            page.set_content('<main class="lab-mode">'+root+'<section>Native content</section></main>')
            # Inline module URL is the only adapter substitution. Browser networking
            # is prohibited in this test; the Flask route has its own test above.
            module_source = (shared.static_asset('lab_workflow_rail.mjs').read_text()
                             if available else 'throw new Error("Missing shared asset")')
            url = page.evaluate('source => URL.createObjectURL(new Blob([source], {type:"text/javascript"}))', module_source)
            if available:
                page.add_style_tag(content=shared.static_asset('lab_workflow_rail.css').read_text())
            page.add_script_tag(content=script.replace("'/pah-shared/lab_workflow_rail.mjs'", json.dumps(url)))
            if not available:
                with pytest.raises(pw.Error,match='Shared Lab Workflow Rail unavailable'):
                    page.evaluate('openLab()')
                assert page.evaluate('events') == []
                assert '0.4.2' in page.get_by_role('alert').inner_text()
                return
            page.evaluate('openLab()')
            rail=page.locator('#codeAnalysisLabRail')
            assert rail.locator('.lab-step-button').count()==4
            assert rail.locator('#codeAnalysisWorkflowSummary').inner_text()=='1/4 complete · Next: Quality evidence and model'
            assert rail.locator('[aria-current=step]').get_attribute('data-step-id')=='quality_modeling'
            fourth=rail.locator('[data-step-id=mi_informed_analysis]')
            assert fourth.locator('.lab-step-state').text_content()=='Select model'
            assert fourth.locator('.lab-step-led').get_attribute('class')=='lab-step-led'
            assert fourth.locator('.lab-step-copy span').inner_text()=='PAH · verified pyPIQUE package'
            assert 'Read-only concluded-model inspector' in fourth.get_attribute('title')
            for step in steps:
                rail.locator('[data-step-id="'+step['step_id']+'"]').click()
                assert page.evaluate('labState().selectedStep')==step['step_id']
                assert page.evaluate('events.at(-1)')==['detail',step['step_id']]
            rail.locator('#codeAnalysisRailToggle').click()
            assert page.evaluate('labState().railCollapsed') is True
            page.evaluate('refreshLab()')
            assert rail.locator('#codeAnalysisRailToggle').get_attribute('aria-expanded')=='false'
            assert page.evaluate('labState().selectedStep')=='mi_informed_analysis'
            rail.locator('#codeAnalysisRailToggle').click()
            rail.locator('#refreshCodeAnalysisLab').click()
            page.wait_for_function("events.filter(e=>e[0]==='api').length===3")
            assert rail.locator('.lab-step-button').count()==4
            assert page.evaluate("events.filter(e=>e[0]==='api').every(e=>e[1]==='/api/orchestration/code-analysis')")
        finally:
            browser.close()
