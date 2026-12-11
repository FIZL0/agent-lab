/* The lab's fake sleep, run first in the page (the lab puts it in when the page is opened from /lab).

Two ways to go to the background, as a browser does them:
- tab  (left the tab): visibilitychange (hidden); timers slowed to at most one a second; animation frames stop;
        live connections stay.
- lock (locked the phone, or left a Home Screen app, as iOS Safari does): visibilitychange (hidden), pagehide
        (persisted), freeze; timers and animation frames stop; live connections are cut; fetches wait for the wake.
Coming back: resume, pageshow (persisted), visibilitychange (visible); the clock (Date.now, performance.now) jumps by
the time slept; timers that came due fire once; waiting fetches go. A cut EventSource has had its error event and is
retrying by itself (readyState CONNECTING): the lab answers its retry at the wake, with the state as it is then. A cut
WebSocket is closed: reopening it is the page's own work, as on a phone.

The lab server holds the sleep (/lab/sleep); this script looks at it every half second. window.labSleep has
sleep(kind, seconds), wake() and state() for a browser driven by hand. */
(() => {
  if (window.labSleep) return;
  const W = window, D = document;
  const real = {
    setTimeout: W.setTimeout.bind(W), clearTimeout: W.clearTimeout.bind(W),
    raf: W.requestAnimationFrame ? W.requestAnimationFrame.bind(W) : null,
    fetch: W.fetch ? W.fetch.bind(W) : null, now: Date.now.bind(Date),
    pnow: W.performance ? W.performance.now.bind(W.performance) : null,
    WS: W.WebSocket,
    hidden: Object.getOwnPropertyDescriptor(Document.prototype, 'hidden'),
    state: Object.getOwnPropertyDescriptor(Document.prototype, 'visibilityState'),
  };
  const L = {asleep: false, kind: '', seconds: 0, since: 0, shift: 0, n: null,
             timers: new Map(), ids: 0, frames: [], held: [], sockets: new Set()};
  const frozen = () => L.asleep && L.kind === 'lock';

  // the clock: jumps forward by the time slept
  Date.now = () => real.now() + L.shift;
  if (real.pnow) W.performance.now = () => real.pnow() + L.shift;

  // visibility
  Object.defineProperty(D, 'hidden', {configurable: true, get: () => L.asleep || real.hidden.get.call(D)});
  Object.defineProperty(D, 'visibilityState', {configurable: true,
    get: () => L.asleep ? 'hidden' : real.state.get.call(D)});

  // timers: held while frozen, slowed while in a background tab
  function arm(t, ms = t.ms) {
    if (L.asleep && L.kind === 'tab') ms = Math.max(ms, 1000);
    t.at = real.now() + ms;
    t.handle = real.setTimeout(() => fire(t), ms);
  }
  function slow() {  // a left tab: the timers already set wait at least a second too
    for (const t of L.timers.values()) {
      if (t.due) continue;
      real.clearTimeout(t.handle);
      arm(t, Math.max(0, t.at - real.now()));
    }
  }
  function fire(t) {
    if (!L.timers.has(t.id)) return;
    if (frozen()) { t.due = true; return; }
    run(t);
  }
  function run(t) {
    t.due = false;
    if (t.repeat) arm(t); else L.timers.delete(t.id);
    if (typeof t.fn === 'function') t.fn.apply(W, t.args);
    else (0, eval)(String(t.fn));
  }
  function timer(repeat) {
    return (fn, ms, ...args) => {
      const t = {id: ++L.ids, fn, args, ms: Math.max(0, Number(ms) || 0), repeat, due: false};
      L.timers.set(t.id, t);
      arm(t);
      return t.id;
    };
  }
  function clear(id) {
    const t = L.timers.get(id);
    if (t) { real.clearTimeout(t.handle); L.timers.delete(id); }
  }
  W.setTimeout = timer(false);
  W.setInterval = timer(true);
  W.clearTimeout = W.clearInterval = clear;

  // animation frames stop in the background
  if (real.raf) W.requestAnimationFrame = fn => {
    if (L.asleep) { L.frames.push(fn); return 0; }
    return real.raf(fn);
  };

  // fetches wait for the wake while frozen
  if (real.fetch) W.fetch = (...a) => frozen()
    ? new Promise((ok, bad) => L.held.push(() => real.fetch(...a).then(ok, bad)))
    : real.fetch(...a);

  // live connections: an EventSource is cut by the lab server (its stream ends, the browser retries by itself and
  // the lab holds the retry until the wake); a WebSocket is closed here, and reopening it is the page's own work
  if (real.WS) {
    const WS = function WebSocket(url, protocols) {
      const ws = protocols === undefined ? new real.WS(url) : new real.WS(url, protocols);
      L.sockets.add(ws);
      return ws;
    };
    WS.prototype = real.WS.prototype;
    Object.assign(WS, {CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3});
    W.WebSocket = WS;
  }
  function cut() {
    for (const ws of L.sockets) if (ws.readyState < 2) ws.close();
    L.sockets.clear();
  }

  function transition(type, persisted) {
    try { return new PageTransitionEvent(type, {persisted}); }
    catch (e) { const ev = new Event(type); ev.persisted = persisted; return ev; }
  }

  function sleep(kind, seconds) {
    if (L.asleep) wake();
    L.asleep = true; L.kind = kind === 'tab' ? 'tab' : 'lock';
    L.seconds = Math.max(0, Number(seconds) || 0); L.since = real.now();
    D.dispatchEvent(new Event('visibilitychange'));
    if (L.kind === 'lock') {
      W.dispatchEvent(transition('pagehide', true));
      D.dispatchEvent(new Event('freeze'));
      cut();
    } else slow();
  }

  function wake() {
    if (!L.asleep) return;
    const kind = L.kind;
    L.shift += Math.max(0, L.seconds * 1000 - (real.now() - L.since));  // the rest of the time slept
    L.asleep = false; L.kind = '';
    if (kind === 'lock') {
      D.dispatchEvent(new Event('resume'));
      W.dispatchEvent(transition('pageshow', true));
    }
    D.dispatchEvent(new Event('visibilitychange'));
    for (const go of L.held.splice(0)) go();
    for (const t of [...L.timers.values()]) if (t.due) real.setTimeout(() => L.timers.has(t.id) && t.due && run(t), 0);
    for (const fn of L.frames.splice(0)) real.raf(fn);
  }

  // the lab server's sleep, looked at every half second
  async function look() {
    try {
      const r = await real.fetch('/lab/sleep', {cache: 'no-store'});
      if (r.ok) {
        const s = await r.json();
        if (s.n !== L.n) {  // only a change on the server: a sleep started by hand stays
          L.n = s.n;
          if (s.asleep) sleep(s.kind, s.seconds);
          else wake();
        }
      }
    } catch (e) {}
    real.setTimeout(look, 500);
  }
  if (real.fetch) look();

  W.labSleep = {sleep, wake, state: () => ({asleep: L.asleep, kind: L.kind, seconds: L.seconds, shift: L.shift})};
})();
