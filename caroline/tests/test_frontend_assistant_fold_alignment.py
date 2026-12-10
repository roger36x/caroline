"""Assistant arrow: stable hit area and optical alignment in native snapshots."""
import json
import subprocess

import pytest

from frontend_context_webkit import CSS, ROOT, function, pytestmark as native_webkit, webkit  # noqa: F401
from frontend_i18n_js import BROWSER_SCRIPT

BODY = '<aside id="asst-list" style="width:240px"></aside>'
SCRIPT = '\n'.join([
    'const domains = [{id:"as-main", kind:"assistant", name:"Caroline", session:"adp_main"}];',
    'const hiddenDomains = [], _asstChildFolded = new Set();',
    'const wbState = {}, _hsViews = new Map(); let _asstActive = "", activeTermId = "";',
    'const _termsList = [{id:"adp_child", assistant_parent:"as-main", assistant_child_name:"UI"}];',
    'const escapeHtml = s => String(s); const termById = () => null;',
    *[function('app-assistants.js', name) for name in (
        'assistantList', 'assistantAvatarHtml', 'assistantChildOrderKey', 'orderAssistantChildren',
        'bindAssistantChildReorder', 'assistantChildRows', 'assistantSessionWorking',
        'paintAssistantActivity', 'paintAssistantSelection', 'renderAssistants')],
])


def test_fold_optical_offset_does_not_replace_rotation():
    assert 'stroke-linejoin: round; translate: 0 1px;' in CSS
    assert '.asst-child-fold[aria-expanded="false"] > svg { transform: rotate(-90deg); }' in CSS


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('expanded', [True, False])
def test_fold_arrow_keeps_hit_area_and_interaction(webkit, theme, expanded):
    webkit(BODY, SCRIPT + f'\nconst expanded = {str(expanded).lower()};' + r'''
function run() {
  if (!expanded) _asstChildFolded.add('as-main');
  renderAssistants();
  const button = document.querySelector('.asst-child-fold');
  const path = button.querySelector('path'), ink = path.getBBox();
  const center = new DOMPoint(ink.x + ink.width / 2, ink.y + ink.height / 2)
    .matrixTransform(path.getScreenCTM());
  const box = button.getBoundingClientRect();
  if (box.width !== 24 || box.height !== 24) throw Error('fold hit area changed');
  if (Math.abs(center.x - (box.left + box.width / 2)) > .25) throw Error('arrow horizontally shifted');
  if (Math.abs(center.y - (box.top + box.height / 2 + 1)) > .25) throw Error('optical offset changed');
  button.click();
  if (document.querySelector('.asst-children').hidden !== expanded) throw Error('fold interaction broken');
  const name = document.querySelector('.asst-item .asst-name');
  name.textContent = 'Caroline '.repeat(30);
  const nameBox = name.getBoundingClientRect();
  if (name.scrollWidth <= name.clientWidth || getComputedStyle(name).textOverflow !== 'ellipsis')
    throw Error('long name no longer ellipsizes');
  if (nameBox.right > box.left) throw Error('long name overlaps fold button');
}
''', 1100, 800, theme)


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('expanded', [True, False])
def test_native_snapshot_matches_lettering_pixels(tmp_path, theme, expanded):
    from PIL import Image

    binary = tmp_path / 'snapshot'
    subprocess.run(['swiftc', str(ROOT / 'caroline/tests/fixtures/assistant_fold_snapshot.swift'),
                    '-o', str(binary)], capture_output=True, text=True, check=True, timeout=120)
    page, png = tmp_path / 'fixture.html', tmp_path / 'snapshot.png'
    script = BROWSER_SCRIPT + SCRIPT + ('\n_asstChildFolded.add("as-main");' if not expanded else '') + r'''
renderAssistants();
const main = document.querySelector('.asst-item'); main.classList.add('active');
const rect = selector => { const r = document.querySelector(selector).getBoundingClientRect();
  return {x:r.x,y:r.y,width:r.width,height:r.height}; };
window.foldEvidence = {name:rect('.asst-item .asst-name'), arrow:rect('.asst-child-fold svg')};
'''
    page.write_text(f'<!doctype html><meta charset="utf-8"><html data-theme="{theme}">'
                    f'<style>{CSS}body{{display:block}}*,*::before,*::after{{transition:none!important}}</style>'
                    + BODY + '<script>' + script + '</script>', encoding='utf-8')
    result = subprocess.run([str(binary), str(page), str(png)], capture_output=True,
                            text=True, check=True, timeout=30)
    boxes = json.loads(result.stdout)
    image = Image.open(png).convert('RGB')
    scale = image.width / 260

    def center(box):
        left, top = round(box['x'] * scale), round(box['y'] * scale)
        right, bottom = round((box['x'] + box['width']) * scale), round((box['y'] + box['height']) * scale)
        background = image.getpixel((left, top))
        mass = weighted_y = 0
        for y in range(top, bottom):
            for x in range(left, right):
                pixel = image.getpixel((x, y))
                weight = max(abs(pixel[i] - background[i]) for i in range(3))
                mass += weight
                weighted_y += (y + .5) * weight
        assert mass > 0, 'snapshot region has no visible ink'
        return weighted_y / mass / scale

    # Both regions use the same native screenshot and the same ink-mass metric.
    text_y, arrow_y = center(boxes['name']), center(boxes['arrow'])
    assert abs(text_y - arrow_y) <= .5, (text_y, arrow_y, theme, expanded)
