import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../../frontend/app-browser.js', import.meta.url), 'utf8');

function session() {
  const messages = [];
  const ctx = vm.createContext({
    window: { addEventListener() {} }, pages: [{ url: 'browser' }], NATIVE_BROWSER: true,
    nb: msg => messages.push(msg.action), setInterval() {}, setTimeout() { return 1; }, clearTimeout() {},
  });
  vm.runInContext(source, ctx);
  vm.runInContext(`browserTabs.push({id:'kept', native:true}); browserActiveId='kept';
    browserControlState.set('kept', {status:'paused'});`, ctx);
  return { ctx, messages, value: code => vm.runInContext(code, ctx) };
}

test('100 agent tab cycles release all closed controls without touching the existing tab', () => {
  const { ctx, messages, value } = session();
  for (let i = 0; i < 100; ++i) {
    const id = 'agent-' + i;
    assert.ok(ctx.window.__browserAgentOpen({ id, url: 'https://fixture.test/', isolated: true }));
    assert.ok(ctx.window.__browserAgentCommand({ id, action: 'close' }));
  }
  assert.equal(messages.filter(v => v === 'open').length, 100);
  assert.equal(messages.filter(v => v === 'close').length, 100);
  assert.equal(value('browserTabs.length'), 1);
  assert.equal(value('browserControlState.size'), 1);
  assert.equal(value('browserActiveId'), 'kept');
  assert.equal(value("browserControlState.get('kept').status"), 'paused');
});

test('late native delegation, pause or error cannot restore a closed tab', () => {
  const { ctx, value } = session();
  const id = 'agent-gone';
  assert.ok(ctx.window.__browserAgentOpen({ id, url: 'https://fixture.test/', isolated: true }));
  assert.ok(ctx.window.__browserAgentCommand({ id, action: 'close' }));
  for (const type of ['delegated', 'paused', 'error']) {
    ctx.window.__browserControlEvent({ id, type });
    assert.equal(value('browserControlState.size'), 1);
  }
});
