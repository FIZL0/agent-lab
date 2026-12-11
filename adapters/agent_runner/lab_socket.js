<script>/* agent-lab: the socket a chat's terminal page talks to, answered here and not by a session. It speaks ttyd's words:
   the page's first message (its size) gets the title, the settings and the chat's screen; what the page types is
   dropped. LAB_SCREENS: each example chat's screen, as the terminal's bytes. Goes in ahead of the frame script, which
   takes window.WebSocket as it finds it. */
(function(){
var SCREENS=/*LAB_SCREENS*/{}, PREFS=/*LAB_PREFS*/{}, enc=new TextEncoder();
/* rows [first, rest, colour, words] (screen.py) as the terminal's bytes, the words wrapped to `cols` */
function wrap(words,room){var out=[], line='';words.split(' ').forEach(function(w){
  if(w.length>room){if(line)out.push(line);out.push(w);line='';return}  // a link stays whole: the terminal wraps it
  if(!line)line=w;else if(line.length+1+w.length<=room)line+=' '+w;else{out.push(line);line=w}});
  if(line||!out.length)out.push(line);return out}
var PAGE=location.origin+location.pathname.replace(/t\/[^/]*\/[^/]*\/?$/,'');  // the project's address, for its links
function draw(rows,cols){var out=[];rows.forEach(function(r){var first=r[0], rest=r[1], sgr=r[2], words=r[3].split('\0page/').join(PAGE);
  var on=sgr?'\x1b['+sgr+'m':'', off=sgr?'\x1b[0m':'';
  if(words==='\0rule'){out.push(on+'─'.repeat(Math.max(cols-1,6))+off);return}
  var room=Math.max(cols-1-Math.max(first.length,rest.length),10);
  wrap(words,room).forEach(function(l,i){out.push((i?rest:first)+on+l+off)})});
  return out.join('\r\n')}
function msg(kind,text){var b=enc.encode(text), o=new Uint8Array(b.length+1);o[0]=kind.charCodeAt(0);o.set(b,1);return o.buffer}
class LabSocket extends EventTarget{
  constructor(url){super();this.url=String(url);this.readyState=0;this.binaryType='blob';this.protocol='tty';this.sent=0;
    var m=this.url.match(/([^/]+)\/ws(?:[?]|$)/);this.chat=m?decodeURIComponent(m[1]):'';
    setTimeout(()=>{if(this.readyState!==0)return;this.readyState=1;this.fire(new Event('open'),'onopen')},30)}
  fire(e,on){this.dispatchEvent(e);if(typeof this[on]==='function')this[on](e)}
  send(d){if(this.readyState!==1||this.sent++)return;  // the first message is the page's size: the screen answers it
    var cols=80;try{cols=JSON.parse(new TextDecoder().decode(d)).columns||80}catch(e){}
    var rows=SCREENS[this.chat], screen=rows?draw(rows,cols):'\r\n  '+this.chat+': the lab has no screen for this chat.\r\n';
    [msg('1',this.chat+' (lab)'),msg('2',JSON.stringify(PREFS)),msg('0','\x1b[2J\x1b[H'+screen)].forEach((d,i)=>
      setTimeout(()=>{if(this.readyState===1)this.fire(new MessageEvent('message',{data:d}),'onmessage')},20*(i+1)))}
  close(){if(this.readyState>1)return;this.readyState=3;setTimeout(()=>this.fire(new CloseEvent('close',{code:1000}),'onclose'),0)}
}
LabSocket.CONNECTING=0;LabSocket.OPEN=1;LabSocket.CLOSING=2;LabSocket.CLOSED=3;
window.WebSocket=LabSocket;
})();</script>
