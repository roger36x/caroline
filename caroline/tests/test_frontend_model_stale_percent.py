"""过期模型指标只将百分比置灰；保留目录事实、菜单节点和普通菜单标签。"""
from pathlib import Path
import re
import subprocess
import unittest

from frontend_i18n_js import NODE_PRELUDE

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "frontend/app-panel-terms.js").read_text(encoding="utf-8")
LABEL = re.search(r"  const labelHtml = .*?\n  };", SOURCE, re.S).group()
UPDATE = re.search(r"    setLabels: \(labels\) => \{.*?\n    },", SOURCE, re.S).group()


class StaleModelPercent(unittest.TestCase):
    def run_node(self, body):
        script = NODE_PRELUDE + r'''
const assert = require('node:assert/strict');
function escapeHtml(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}
''' + LABEL + "\n" + body
        result = subprocess.run(["node", "-e", script], capture_output=True,
                                text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_only_expired_percentages_are_dimmed(self):
        self.run_node(r'''
const raw='GPT · Standard · 负载 133% · 额度 0% · 状态待刷新';
const html=labelHtml(raw,true);
assert.equal(html,'GPT · Standard · 负载 <span class="rp-model-percent-stale">133%</span>'
  + ' · 额度 <span class="rp-model-percent-stale">0%</span>');
assert(!html.includes('状态待刷新'));
assert.equal(labelHtml('GPT · 负载 82.5%',true),'GPT · 负载 82.5%');
assert.equal(labelHtml('GPT · 状态待刷新',true),'GPT');
assert.equal(labelHtml('100% Model · 负载 82% · 状态待刷新',true),
  '100% Model · 负载 <span class="rp-model-percent-stale">82%</span>');
assert(raw.endsWith('状态待刷新'),'rendering must not mutate catalog metadata');
''')

    def test_translated_labels_and_plain_menu_are_preserved(self):
        self.run_node(r'''
DeskI18n.setLocale('en');
assert.equal(labelHtml('GPT · Load 82% · Quota 20% · Status not refreshed',true),
  'GPT · Load <span class="rp-model-percent-stale">82%</span>'
  + ' · Quota <span class="rp-model-percent-stale">20%</span>');
assert.equal(labelHtml('GPT · 负载 82% · 状态待刷新',true),
  'GPT · 负载 <span class="rp-model-percent-stale">82%</span>');
assert.equal(labelHtml('Status not refreshed',false),'Status not refreshed');
''')

    def test_model_metadata_is_escaped(self):
        self.run_node(r'''
const html=labelHtml('<img src=x onerror=alert(1)> · 负载 82% · 状态待刷新',true);
assert(html.startsWith('&lt;img src=x onerror=alert(1)&gt;'));
assert(!html.includes('<img'));
assert.equal((html.match(/<span/g)||[]).length,1);
assert.equal(labelHtml('<b>Fresh</b>',true),'&lt;b&gt;Fresh&lt;/b&gt;');
''')

    def test_async_labels_change_style_without_replacing_row_or_scroll(self):
        self.run_node(r'''
const m={isConnected:true,scrollTop:150};
let calls=0;
const reflow=()=>calls++;
const old='GPT · 负载 82% · 状态待刷新';
const node={innerHTML:labelHtml(old,true)};
const entry={node,modelRow:true,label:old};
const labelNodes=new Map([['model',entry]]);
const menu={
''' + UPDATE + r'''
};
menu.setLabels(new Map([['model','GPT · 负载 82%']]));
assert.equal(node.innerHTML,'GPT · 负载 82%');
assert.equal(entry.node,node);
assert.equal(m.scrollTop,150);
assert.equal(calls,1);
menu.setLabels(new Map([['model','GPT · 负载 82%']]));
assert.equal(calls,1);
menu.setLabels(new Map([['model',old]]));
assert(node.innerHTML.includes('rp-model-percent-stale'));
assert.equal(calls,2);
m.isConnected=false;
menu.setLabels(new Map([['model','Closed']]));
assert.equal(entry.label,old);
assert.equal(calls,2);
''')

    def test_initial_and_async_renderers_use_same_safe_path(self):
        self.assertIn('labelHtml(it.label, it.modelRow)', SOURCE)
        self.assertIn('labelHtml(label, entry.modelRow)', SOURCE)
        css = (ROOT / 'frontend/style.css').read_text(encoding='utf-8')
        self.assertIn('.rp-ctx .rp-model-percent-stale { color: var(--text-weaker); }', css)


if __name__ == '__main__':
    unittest.main()
