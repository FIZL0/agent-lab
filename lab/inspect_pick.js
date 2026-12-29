/* The inspect picker (lab/inspect_pick.py): the chat's Pick button. While it is on, the element under the pointer in
   the lab frame is outlined with its size; a click picks it (POST /lab/chat/pick) and the chat shows it as a chip.
   Esc, or Pick again, stops. */
(function(){
const fr=document.getElementById('f'),mic=document.getElementById('mic');
const pb=document.createElement('button');pb.type='button';pb.id='pickb';pb.className='ib';
/* the picker's icon: a dashed frame round an element, with the pointer on it */
pb.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path stroke-dasharray="3.2 2.6" d="M10 19H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v4"/><path d="M11.5 11.5l9 3.3-3.9 1.8-1.8 3.9z"/></svg>';
pb.title='Pick: then point at a part of the page and click it';pb.setAttribute('aria-label','Pick a part of the page');
mic.parentNode.insertBefore(pb,mic);
const css=document.createElement('style');
css.textContent='#chat #pickb.on{border-color:var(--accent);color:var(--accent)}'+
 '#lines .pick{align-self:flex-end;max-width:85%;margin:0;padding:2px var(--s3);border-radius:var(--r-full);'+
 'border:1px solid var(--accent);color:var(--accent);font:var(--fs-m) var(--sans);background:var(--surface)}';
document.head.appendChild(css);
let picking=false,box=null,tag=null,over=null;
const STYLES=['display','position','box-sizing','width','height','margin','padding','color','background-color',
 'background-image','font-family','font-size','font-weight','line-height','text-align','border','border-radius',
 'box-shadow','gap','opacity'];
function sel(e){const p=[];for(let n=e;n&&n.nodeType===1&&n.tagName!=='HTML';n=n.parentElement){
 let s=n.tagName.toLowerCase();
 if(n.id&&/^[A-Za-z][\w-]*$/.test(n.id)){p.unshift(s+'#'+n.id);break;}
 if(s==='body'){p.unshift(s);break;}
 const c=[...n.classList].filter(x=>/^[A-Za-z_-][\w-]*$/.test(x)).slice(0,2);if(c.length)s+='.'+c.join('.');
 const up=n.parentElement;if(up){const same=[...up.children].filter(k=>k.tagName===n.tagName);
  if(same.length>1)s+=':nth-of-type('+(same.indexOf(n)+1)+')';}
 p.unshift(s);}return p.join(' > ');}
function short(e){const c=[...e.classList].slice(0,2);return e.tagName.toLowerCase()+(e.id?'#'+e.id:'')+(c.length?'.'+c.join('.'):'');}
function label(e){const a=e.getAttribute('aria-label');if(a)return a;
 if(!/^(BUTTON|A|INPUT|TEXTAREA|SELECT|IMG|H[1-6]|LABEL)$/.test(e.tagName)){
  const h=e.querySelector('h1,h2,h3,h4,h5,h6,legend,[role=heading]');if(h&&h.innerText.trim())return h.innerText.trim();}
 const w=(e.getAttribute('title')||e.getAttribute('alt')||(e.innerText||'').trim()||e.getAttribute('placeholder')||
  e.value||'').replace(/\s+/g,' ').trim().split(' ');
 return w.length>5?w.slice(0,5).join(' ')+'…':w.join(' ');}
function styles(e){const cs=e.ownerDocument.defaultView.getComputedStyle(e),o={};
 for(const k of STYLES){const v=cs.getPropertyValue(k);if(v&&!/^(none|normal|auto|rgba\(0, 0, 0, 0\))$/.test(v))o[k]=v;}return o;}
function hide(){if(box)box.style.display=tag.style.display='none';over=null;}
function show(e){const d=e.ownerDocument;
 if(!box||box.ownerDocument!==d){box=d.createElement('div');tag=d.createElement('div');
  box.id='lab-pick-box';tag.id='lab-pick-size';
  box.style.cssText='position:fixed;pointer-events:none;z-index:2147483647;box-sizing:border-box;'+
   'outline:2px solid #d97757;background:rgba(217,119,87,.15)';
  tag.style.cssText='position:fixed;pointer-events:none;z-index:2147483647;font:12px/1.4 ui-monospace,monospace;'+
   'background:#1f1e1d;color:#f3f1ea;padding:1px 6px;border-radius:4px;white-space:nowrap';
  d.documentElement.append(box,tag);}
 const r=e.getBoundingClientRect();over=e;
 Object.assign(box.style,{display:'block',left:r.left+'px',top:r.top+'px',width:r.width+'px',height:r.height+'px'});
 tag.textContent=short(e)+'  '+Math.round(r.width)+' × '+Math.round(r.height);
 tag.style.display='block';const below=r.top<22;
 tag.style.left=Math.max(0,Math.min(r.left,d.defaultView.innerWidth-tag.offsetWidth))+'px';
 tag.style.top=(below?Math.min(r.bottom+2,d.defaultView.innerHeight-20):r.top-20)+'px';}
function mine(e){return e===box||e===tag;}
function set(on){picking=window.labPicking=on;pb.classList.toggle('on',on);if(on)sheetForPick();else hide();}  /* labPicking: chat.html's touch rests */
pb.onclick=()=>set(!picking);
fr.addEventListener('mouseleave',()=>{if(picking)hide();});
document.addEventListener('keydown',ev=>{if(picking&&ev.key==='Escape')set(false);});
function hook(){const d=fr.contentDocument;if(!d||d.labPick)return;d.labPick=true;box=null;
 d.addEventListener('mousemove',ev=>{if(!picking||mine(ev.target)||ev.target.nodeType!==1)return;
  if(ev.target!==over)show(ev.target);},true);
 d.addEventListener('scroll',()=>{if(picking&&over)show(over);},true);
 d.addEventListener('keydown',ev=>{if(picking&&ev.key==='Escape')set(false);});
 d.addEventListener('click',ev=>{if(!picking)return;ev.preventDefault();ev.stopPropagation();
  const e=ev.target,r=e.getBoundingClientRect(),w=fr.contentWindow,term=typing();set(false);  /* typing, termSay: chat.html */
  if(term)sayNote('Adding '+(label(e)||short(e))+'…');
  fetch('chat/pick',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
   selector:sel(e),tag:e.tagName.toLowerCase(),classes:[...e.classList],role:e.getAttribute('role')||'',
   label:label(e),text:(e.innerText||'').slice(0,200),styles:styles(e),
   rect:{x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)},
   scroll:{x:Math.round(w.scrollX),y:Math.round(w.scrollY)},width:w.innerWidth,
   scheme:w.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light',term})}).then(async a=>{if(!term)return;const j=await a.json();sayNote('');if(j.say)termSay(j.say);})
   .catch(()=>{if(term)sayNote('The pick did not reach the lab: try again.');});},true);}
fr.addEventListener('load',hook);hook();
})();
