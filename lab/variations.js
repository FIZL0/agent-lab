/* the variations' toggles, above the chat's box: Original / A / B / C, then Compare, More, Keep this one */
(()=>{const say=document.getElementById('say'),fr=document.getElementById('f');
const bar=document.createElement('div');bar.id='vary';bar.hidden=true;say.parentNode.insertBefore(bar,say);
const css=document.createElement('style');css.textContent=
 '#vary{margin-top:var(--s2);padding:var(--s1) var(--s2) var(--s2);display:flex;flex-wrap:wrap;gap:var(--s1);align-items:center}'+
 '#chat #vary .ptitle{flex:1 0 100%;max-width:100%}#vary .what{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;font-weight:400}'+
 '#vary.min{padding:var(--s1) var(--s2)}#vary.min>:not(.ptitle){display:none}'+
 '#chat #vary button.on{background:var(--accent);color:var(--onaccent);border-color:var(--accent)}'+
 '#chat #vary button:disabled{opacity:.5;cursor:default}#vary .gap{flex:1}'+
 'iframe#f2{margin-left:8px;border:0;background:#fff;height:100%;max-width:100%}';
document.head.appendChild(css);
let st={showing:'original',items:[]},comparing=false,f2=null;
function vpost(u,b){return fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})});}
function button(text,title,on,go,off){const b=document.createElement('button');b.type='button';b.textContent=text;
 b.title=title;if(on)b.classList.add('on');b.disabled=!!off;b.onclick=go;return b;}
/* Compare: the original beside the variation shown (or the first ready one beside the original), at the frame's width */
function other(){if(st.showing!=='original')return 'original';const r=st.items.find(v=>v.state==='ready');return r?r.name:'';}
function compare(){const o=comparing&&other();if(!o){if(f2){f2.remove();f2=null;}return;}
 if(!f2){f2=document.createElement('iframe');f2.id='f2';fr.parentNode.appendChild(f2);}
 f2.style.width=fr.style.width;let at='';try{const l=fr.contentWindow.location;if(l.origin===location.origin&&!l.pathname.startsWith('/lab'))at=l.pathname.slice(1)+l.hash;}catch(e){}
 const src='chat/variation/'+o+'/'+at;if(f2.dataset.src!==src){f2.dataset.src=src;f2.src=src;}}
function draw(){const items=st.items||[];bar.hidden=!items.length;if(!items.length){comparing=false;compare();return;}
 /* its bar: the ask, and a press folds the toggles to this one line */
 const kids=[];const w=button('','Minimize or show the variations',false,()=>{const m=bar.classList.toggle('min');w.setAttribute('aria-expanded',m?'false':'true');});
 w.className='ptitle';w.setAttribute('aria-expanded',bar.classList.contains('min')?'false':'true');
 w.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 15l6-6 6 6"/></svg><span class="what"></span>';
 w.querySelector('.what').textContent='Variations of: '+st.ask;kids.push(w);
 kids.push(button('Original','The page without any variation',st.showing==='original',()=>show('original')));
 for(const v of items)kids.push(button(v.state==='making'?v.name+'…':v.name,v.said||'Being made',
  st.showing===v.name,()=>show(v.name),v.state!=='ready'));
 const g=document.createElement('span');g.className='gap';kids.push(g);
 kids.push(button('Compare','The original beside it',comparing,()=>{comparing=!comparing;draw();}));
 kids.push(button('More','A few more takes on the same ask',false,()=>vpost('chat/variations/more'),st.busy));
 const orig=st.showing==='original';
 kids.push(button(orig?'Keep the original':'Keep this one',orig?'Drop every variation; the page stays as it was':
  'Its edits become the chat\'s change; the other variations go',false,
  ()=>vpost('chat/variations/keep',{name:st.showing}).then(look),st.busy));
 bar.replaceChildren(...kids);compare();}
async function show(name){st.showing=name;draw();await vpost('chat/variations/show',{name});look();}
let seenState='';async function look(){try{const t=await (await fetch('chat/variations')).text();
 if(t!==seenState){seenState=t;st=JSON.parse(t);draw();}}catch(e){}}
document.querySelectorAll('nav button[data-w]').forEach(b=>b.addEventListener('click',()=>compare()));
(function poll(){look().finally(()=>setTimeout(poll,800));})();})();
