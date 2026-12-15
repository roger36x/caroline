"""Application artwork uses equal visible extents and no added shadow."""
from pathlib import Path
import json
import re
import subprocess
from xml.etree import ElementTree as ET

FRONT = Path(__file__).resolve().parents[2] / 'frontend'


def test_browser_tile_fills_its_slot_and_globe_is_bigger_without_shifting_center():
    source = (FRONT / 'app-assets-apps.js').read_text(encoding='utf-8')
    snippet = source[source.index('const _APP_COLORS'):source.index('const _APP_RECENT_MAX')]
    code = 'const escapeHtml=s=>String(s);\n' + snippet + '\nconsole.log(_appIconHTML("浏览器","custom","sm","",""));'
    html = subprocess.check_output(['node', '-e', code], text=True, encoding='utf-8')
    svg = ET.fromstring(html).find('svg')
    x, y, width, height = map(float, svg.attrib['viewBox'].split())
    tile = svg.find('rect')
    assert [float(tile.attrib[k]) for k in ('x', 'y', 'width', 'height')] == [x, y, width, height]
    assert tile.attrib['fill'] == '#2d6cdb'
    globe = svg.find('g')
    circle = globe.find('circle')
    assert [float(circle.attrib[k]) for k in ('cx', 'cy')] == [x + width/2, y + height/2]
    footprint = (2*float(circle.attrib['r']) + float(globe.attrib['stroke-width'])) / width
    assert .73 <= footprint <= .76  # V4 为 (2*9.4 + 1.55) / 30，约 .68。


def test_all_official_app_icon_wrappers_have_no_added_shadow():
    source = (FRONT / 'app-assets-apps.js').read_text(encoding='utf-8')
    snippet = source[source.index('const _APP_COLORS'):source.index('const _APP_RECENT_MAX')]
    apps = json.loads((FRONT / 'workbench.json').read_text(encoding='utf-8'))['desktopApps']
    code = 'const escapeHtml=s=>String(s);\n' + snippet + '\nconsole.log(JSON.stringify(' + json.dumps(apps, ensure_ascii=False) + '.map(a=>_appIconHTML(a.label,a.uid,"sm",a.desc,a.icon))));'
    htmls = json.loads(subprocess.check_output(['node', '-e', code], text=True, encoding='utf-8'))
    assert len(htmls) == 8  # includes the built-in reader
    for html in htmls:
        assert 'ap-ic tile sm' in html or 'ap-ic img sm' in html
    css = (FRONT / 'style.css').read_text(encoding='utf-8')
    for selector in ['.ap-ic.tile', '.ap-ic.img']:
        rule = re.search(re.escape(selector) + r'\s*\{([^}]+)\}', css).group(1)
        assert 'box-shadow: none' in rule
    for selector in ['.ap-ic.tile svg', '.ap-ic.img img']:
        rules = re.findall(re.escape(selector) + r'\s*\{([^}]+)\}', css)
        assert rules and all('filter: none' in rule for rule in rules)
