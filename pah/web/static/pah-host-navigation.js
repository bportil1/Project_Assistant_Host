(() => {
  'use strict';
  const nav = document.querySelector('[data-pah-host-navigation]');
  if (!nav) return;
  const indicator = nav.querySelector('[data-pah-policy-indicator]');
  const summary = nav.querySelector('[data-pah-policy-summary]');
  let sequence = 0, pending = false, controller = null;
  const show = (state, text) => {
    indicator.dataset.policyState = state;
    if (summary.textContent !== text) summary.textContent = text;
  };
  function observe(data) {
    if (data?.ok !== true || data.schema !== 'pah-external-policy@1' || data.scope !== 'host_installation' || typeof data.valid !== 'boolean' || typeof data.base_external_permitted !== 'boolean') throw new Error('Unrecognized policy observation');
    if (!data.valid && data.base_external_permitted === false) show('invalid', 'Local only — invalid policy');
    else if (data.valid && data.configured_allow_external === true && data.base_external_permitted === true) show('allowed', 'External enabled — subject to restrictions');
    else if (data.valid && data.configured_allow_external === true && data.base_external_permitted === false) show('override', 'Local only — allow configured, offline override');
    else if (data.valid && data.configured_allow_external === false && data.base_external_permitted === false) show('denied', 'Local only');
    else throw new Error('Inconsistent policy observation');
  }
  async function refresh() {
    if (document.hidden || pending) return;
    const request = ++sequence;
    pending = true;
    controller = new AbortController();
    const controllerForRequest = controller;
    const timeout = setTimeout(() => controllerForRequest.abort(), 5000);
    try {
      const response = await fetch('/api/external-policy', {cache: 'no-store', credentials: 'same-origin', redirect: 'error', signal: controllerForRequest.signal});
      if (!response.ok) throw new Error('Policy unavailable');
      const data = await response.json();
      if (request === sequence) observe(data);
    } catch (_) {
      if (request === sequence) show('unknown', 'Not confirmed');
    } finally {
      clearTimeout(timeout);
      if (request === sequence) { pending = false; controller = null; }
    }
  }
  // A policy save/read in the existing dialog takes precedence over an older
  // in-flight observation. Never write policy or cache authorization in storage.
  document.addEventListener('pah:external-policy-observed', event => {
    sequence++;
    controller?.abort(); controller = null; pending = false;
    try { observe(event.detail); } catch (_) { show('unknown', 'Not confirmed'); }
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      sequence++; controller?.abort(); controller = null; pending = false;
      show('unknown', 'Not confirmed');
    } else refresh();
  });
  window.addEventListener('focus', refresh);
  window.addEventListener('pageshow', refresh);
  window.setInterval(refresh, 15000);
  refresh();
})();
