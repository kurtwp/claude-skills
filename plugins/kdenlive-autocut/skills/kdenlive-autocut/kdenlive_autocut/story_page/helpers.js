// Building blocks for scenes.js. A time such as "3+1.2" is 1.2 s after sentence 3 begins; "e3+.3" is .3 s after it ends.
const INK='#1C2838',LW=7,RED='#C8553D',GOLD='#E3AE3B',BLUE='#5B94C4',GREEN='#2F7D5B';
const cl=(x,a=0,b=1)=>Math.min(b,Math.max(a,x)),io=x=>{x=cl(x);return x*x*(3-2*x)},mix=(a,b,k)=>a+(b-a)*k;
const back=x=>{x=cl(x);return x===0?0:1+2.70158*Math.pow(x-1,3)+1.70158*Math.pow(x-1,2)};
const rnd=i=>{const x=Math.sin(i*127.1+3.7)*43758.5453;return x-Math.floor(x)};
const st=`stroke="${INK}" stroke-width="${LW}" stroke-linejoin="round" stroke-linecap="round"`;
const blink=(t,o=0)=>((t+o)%3.7)<.13?.1:1;
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
// anything on screen: shown from `on` until `off`
const E=(on,style,html='',cls='',off='')=>`<div class="a ${cls}" data-on="${on}" ${off?`data-off="${off}"`:''} style="${style}">${html}</div>`;
// a prompt from story.toml that types itself out
const PR=(id,on,style,off='',label='My prompt',hl=[])=>E(on,style,`<i>${label}</i><p data-type="${id}" data-hl='${JSON.stringify(hl)}'></p>`,'pc',off);
// a photo in a frame, pics/<src>, slowly zooming; kb = [zoom from, zoom to, focus x %, focus y %, seconds]
const PH=(on,pos,w,h,src,off='',kb=[1,1.12,50,50,8],extra='',more='')=>E(on,`${pos};width:${w}px;height:${h}px;${more}`,`<img src="pics/${src.includes('.')?src:src+'.jpg'}" data-kb='${JSON.stringify(kb)}'>${extra}`,'box ph',off);
// a table: cols = which entries of each row to show; f = letter size, p = padding
const TB=(id,cols,head,rows,f=35,p=13)=>`<table class="sh" id="${id}" style="--f:${f}px;--p:${p}px"><tr>${head.map(h=>`<th>${esc(h)}</th>`).join('')}</tr>${rows.map(r=>`<tr>${cols.map(k=>`<td>${esc(r[k])}</td>`).join('')}</tr>`).join('')}</table>`;
const rowsIn=(id,q,d)=>[...document.getElementById(id).rows].forEach((r,i)=>r.style.opacity=i?cl((q-(i-1)*d)/.25):1);
// a frame around part of a photo (in %), given to PH as `extra`; show it with op(id, 0..1)
const HL=(id,x,y,w,h,col='#FF5A4A')=>`<div id="${id}" style="position:absolute;left:${x}%;top:${y}%;width:${w}%;height:${h}%;border:9px solid ${col};border-radius:14px;opacity:0"></div>`;
const op=(id,v)=>{document.getElementById(id).style.opacity=cl(v)};
const CV=(id,w,h)=>`<canvas id="${id}" width="${w}" height="${h}"></canvas>`;
const ctx=id=>{const c=document.getElementById(id),x=c.getContext('2d');x.clearRect(0,0,c.width,c.height);return [x,c.width,c.height]};
const SVG=(w,h,s)=>`<svg width="${w}" height="${h}" style="display:block;overflow:visible">${s}</svg>`;
const rr=(x,a,b,w,h,r,f,s=6)=>{x.beginPath();x.roundRect(a,b,Math.max(w,.1),h,Math.min(r,w/2));if(f){x.fillStyle=f;x.fill()}if(s){x.lineWidth=s;x.strokeStyle=INK;x.stroke()}};
const mmss=s=>`${Math.floor(s/60)}:${String(Math.floor(s%60)).padStart(2,'0')}`;
// numbered pictures pics/<name>/000.jpg ... are loaded into IM.<name>; seq plays them into a canvas at 15 a second
const IM={};
const seq=(id,name,u,o={})=>{const [x,W]=ctx(id),n=IM[name].length;if(u<0&&!o.hold)return;let k=Math.max(0,Math.floor(u*15));if(o.loop)k%=n;else if(k>=n){if(o.once)return;k=n-1}const i=IM[name][k];x.drawImage(i,0,0,W,W*i.height/i.width)};
// characters: put(drawing, x, y of the feet, size, how far it has popped in 0..1); bub(x, y, text, in, out, width, tail)
const put=(s,x,y,k,e,o={})=>e<=0||!s?'':`<g transform="translate(${x},${y}) rotate(${o.r||0}) scale(${k*back(e)*(o.flip?-1:1)},${k*back(e)})">${s}</g>`;
const bubble=(x,y,w,txt,e,tx=0)=>e<=0?'':`<g transform="translate(${x},${y}) scale(${back(e)})"><path d="M${-w/2+26} -96H${w/2-26}q26 0 26 26v34q0 26 -26 26H${tx+26}L${tx} 24L${tx-10} -10H${-w/2+26}q-26 0 -26 -26v-34q0 -26 26 -26z" fill="#fff" ${st}/><text y="-39" text-anchor="middle" font-family="Baloo 2" font-weight="700" font-size="42" fill="${INK}">${esc(txt)}</text></g>`;
const bub=(x,y,txt,on,off=1,w=360,tx=0)=>off<=0?'':bubble(x,y,w,txt,on/.35,tx);
const S=[]; // the scenes, in order
const scene=d=>S.push(d);
