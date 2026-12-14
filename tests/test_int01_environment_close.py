"""INT-01-01: the light Environment heading must not inherit white text."""
from pathlib import Path
import re
import shutil

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'pah/web'


def contrast(first, second):
    def luminance(rgb):
        values = [int(x) / 255 for x in re.findall(r'\d+', rgb)[:3]]
        assert len(values) == 3
        linear = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in values]
        return sum(x * w for x, w in zip(linear, (.2126, .7152, .0722)))
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + .05) / (low + .05)


@pytest.mark.parametrize('scheme,width', [('light', 1000), ('dark', 480)])
def test_environment_close_contrast_and_interaction(scheme, width):
    playwright = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    html = (WEB / 'templates/index.html').read_text()
    dialog = '<dialog id="pahEnvironmentDialog"' + html.split('<dialog id="pahEnvironmentDialog"', 1)[1].split('</dialog>', 1)[0] + '</dialog>'
    # Preserve production stylesheet order (the optional vendor terminal CSS
    # does not style this dialog). Use the real close handler, not a replacement.
    styles = re.findall(r"url_for\('static', filename='([^']+\.css)'\)", html)
    js = (WEB / 'static/pah.js').read_text()
    handler = next(line for line in js.splitlines() if "$('pahEnvironmentClose').onclick =" in line)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
        try:
            page = browser.new_page(viewport={'width': width, 'height': 750}, color_scheme=scheme)
            page.set_content(dialog)
            for name in styles:
                path = WEB / 'static' / name
                if not name.startswith('vendor/'):
                    page.add_style_tag(content=path.read_text())
            page.add_script_tag(content='const $=id=>document.getElementById(id);\n' + handler)
            page.evaluate("document.getElementById('pahEnvironmentDialog').showModal()")
            close = page.get_by_role('button', name='Close Environment')
            heading = page.locator('#pahEnvironmentTitle')
            colors = close.evaluate('''el => {const s=getComputedStyle(el), h=getComputedStyle(el.parentElement); return [s.color,s.backgroundColor,s.borderTopColor,h.backgroundColor];}''')
            assert contrast(colors[0], colors[1] if colors[1] != 'rgba(0, 0, 0, 0)' else colors[3]) >= 4.5
            assert contrast(colors[2], colors[3]) >= 3
            assert contrast(heading.evaluate('el=>getComputedStyle(el).color'), colors[3]) >= 4.5
            assert close.bounding_box()['width'] >= 32
            assert close.bounding_box()['height'] >= 32
            close.hover()
            hovered = close.evaluate('el=>[getComputedStyle(el).color,getComputedStyle(el).backgroundColor]')
            assert contrast(*hovered) >= 4.5
            page.keyboard.press('Tab')
            close.focus()
            focus = close.evaluate('el=>[getComputedStyle(el).outlineStyle,getComputedStyle(el).outlineColor]')
            assert focus[0] == 'solid'
            assert contrast(focus[1], colors[3]) >= 3
            page.keyboard.press('Enter')
            assert not page.locator('#pahEnvironmentDialog').is_visible()
            page.evaluate("document.getElementById('pahEnvironmentDialog').showModal()")
            close.click()
            assert not page.locator('#pahEnvironmentDialog').is_visible()
        finally:
            browser.close()
