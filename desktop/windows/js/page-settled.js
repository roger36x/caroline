// WebView2 can expose the initial about:blank document as complete while the
// requested navigation is still pending. It is never a settled public page.
// Include the URL in the sample so equally sized documents cannot look stable
// across a navigation. This is only a read-only observation, not a retry.
(() => {
  if (!location.href || /^about:blank(?:[?#]|$)/i.test(location.href) || document.readyState !== 'complete') return null;
  // A clock reading can drift within one WebKit document. Keep the reference in
  // the isolated world and pass only its stable id to the host. getRandomValues
  // also works on non-secure origins, unlike randomUUID.
  let identity = globalThis.__deskSettleIdentity;
  if (identity?.doc !== document) {
    const id = crypto.getRandomValues(new Uint32Array(4)).join('-');
    identity = globalThis.__deskSettleIdentity = {doc: document, id};
  }
  return JSON.stringify([location.href, identity.id, document.getElementsByTagName('*').length]);
})()
