/* The lab view's part in the lab chat page: it tells the lab what the person's frame shows (its layout and width,
   the page's address and scroll, light or dark, and what was clicked since the page loaded), so the chat's agent
   opens the same screen in its own headless browser (lab/view.py). */
(function () {
  const fr = document.getElementById('f');
  if (!fr) return;
  let last = '', clicks = [];
  function sel(e) {  /* a selector for this element: its id, else its place among its siblings */
    const p = [];
    for (let n = e; n && n.nodeType === 1 && n.tagName !== 'HTML'; n = n.parentElement) {
      if (n.id) { p.unshift('#' + CSS.escape(n.id)); break; }
      let s = n.tagName.toLowerCase();
      const same = n.parentElement ? [...n.parentElement.children].filter(c => c.tagName === n.tagName) : [];
      if (same.length > 1) s += ':nth-of-type(' + (same.indexOf(n) + 1) + ')';
      p.unshift(s);
    }
    return p.join(' > ');
  }
  function hook() {
    try {
      const d = fr.contentDocument;
      if (!d || d.labViewHooked) return;  /* once per page: the load can come after the first look */
      d.labViewHooked = true;
      clicks = [];
      d.addEventListener('click', ev => {
        if (ev.target && ev.target.nodeType === 1) clicks = clicks.concat(sel(ev.target)).slice(-20);
      }, true);
    } catch (e) {}
  }
  fr.addEventListener('load', hook);
  hook();
  function look() {
    try {
      const w = fr.contentWindow, l = w.location;
      const s = {layout: localStorage.labWidth || '', width: w.innerWidth, height: w.innerHeight,
        path: l.pathname + l.search + l.hash, scroll: [Math.round(w.scrollX), Math.round(w.scrollY)],
        dark: matchMedia('(prefers-color-scheme: dark)').matches, title: w.document.title, clicks: clicks};
      const j = JSON.stringify(s);
      if (j !== last) {
        last = j;
        fetch('/lab/view/screen', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: j})
          .catch(() => { last = ''; });
      }
    } catch (e) {}
    setTimeout(look, 500);
  }
  look();
})();
