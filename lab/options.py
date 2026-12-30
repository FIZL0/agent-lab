"""F45: the options bar. An adapter may declare options (lab.adapter.Option): the lab shows them as a row of switches
at the top of its frame, keeps the pick per lab (the server holds it, the browser keeps it across restarts), gives
the picked values to the adapter's example() and answer() (request.options), and to the page as window.LAB_OPTIONS
(and GET /lab/options). A change reloads the page. Project-neutral: the names and choices come from the adapter."""
from __future__ import annotations

import json


def owner(adapter):
    """The adapter whose options these are: a wrapping adapter (the chat's, which holds the project's as `inner`)
    passes them through to the one it wraps."""
    while not getattr(adapter, 'options', None) and getattr(adapter, 'inner', None) is not None:
        adapter = adapter.inner
    return adapter


def state(adapter) -> dict:
    """What GET /lab/options answers: the options as declared and the values picked."""
    return {'options': [o.as_json() for o in getattr(adapter, 'options', None) or []], 'picked': adapter.picked}


def inject(body: bytes, picked: dict) -> bytes:
    """The HTML page with window.LAB_OPTIONS set first, before the page's own scripts."""
    from lab.server import _put_first
    tag = ('<script>window.LAB_OPTIONS=' + json.dumps(picked).replace('<', '\\u003c') + '</script>').encode('utf-8')
    return _put_first(body, tag)


# The bar, in the frame's nav: empty for an adapter with no options.
FRAME_BAR = """<span id="opts" class="grp" role="group" aria-label="Options"></span><script>(function(){
const U=u=>(window.labUrl||(x=>x))(u),bar=document.getElementById('opts'),key='labOptions:'+location.host+':'+document.title;
function post(v){return fetch(U('/lab/options'),{method:'POST',body:JSON.stringify(v)}).then(r=>r.json())}
function reload(){const f=document.getElementById('f');if(f)try{f.contentWindow.location.reload()}catch(e){f.src=f.src}}
function draw(s){bar.textContent='';if(!s.options.length){bar.hidden=true;return}
 for(const o of s.options){const l=document.createElement('label');l.className='opt';l.append(o.label+' ');
  let i;if(o.onoff){i=document.createElement('input');i.type='checkbox';i.checked=!!s.picked[o.name];
   i.onchange=()=>pick(o.name,i.checked)}
  else{i=document.createElement('select');o.choices.forEach((c,n)=>{const e=new Option(String(c),n,c===s.picked[o.name],c===s.picked[o.name]);
    i.add(e)});i.onchange=()=>pick(o.name,o.choices[i.value])}
  i.dataset.opt=o.name;l.append(i);bar.append(l)}}
function pick(n,v){post({[n]:v}).then(s=>{localStorage[key]=JSON.stringify(s.picked);draw(s);reload()})}
fetch(U('/lab/options')).then(r=>r.json()).then(s=>{let kept={};try{kept=JSON.parse(localStorage[key]||'{}')}catch(e){}
 if(Object.keys(kept).some(k=>k in s.picked&&JSON.stringify(kept[k])!==JSON.stringify(s.picked[k])))
  post(kept).then(t=>{draw(t);reload()});else draw(s)});
})()</script><style>#opts{display:inline-flex;gap:10px;flex-wrap:wrap}#opts .opt{display:inline-flex;gap:4px;align-items:center}
#opts select{font:inherit;color:inherit;background:var(--bar);border:1px solid var(--line);border-radius:6px;padding:2px 4px}</style>"""
