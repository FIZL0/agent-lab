/* the variations' toggles, above the chat's box: Original / A / B / C, then Compare, More, Keep this one */
(()=>{const say=document.getElementById('say'),fr=document.getElementById('f');
const bar=document.createElement('div');bar.id='vary';bar.hidden=true;say.parentNode.insertBefore(bar,say);
const css=document.createElement('style');css.textContent=
 '#vary{margin:0 var(--s2);padding:var(--s2);display:flex;flex-wrap:wrap;gap:var(--s1);align-items:center;'+
 'border:1px solid var(--line2);border-radius:var(--r-xl);background:var(--surface)}'+
 '#vary .what{flex-basis:100%;color:var(--muted);font-size:var(--fs-m)}'+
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
 const kids=[];const w=document.createElement('span');w.className='what';w.textContent='Variations of: '+st.ask;kids.push(w);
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
