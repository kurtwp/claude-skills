// Draws the page at any moment: init(timeline) once, then render(seconds). Loaded after scenes.js.
const HIGH={presenter:650,helper:210,buddy:270};
document.body.insertAdjacentHTML('afterbegin',S.map((d,i)=>`<section class="s" id="s${i}">${d.html||''}<svg class="cast" width="1920" height="1080"></svg></section>`).join('')
 +`<svg width="0" height="0" style="position:absolute"><defs>${Object.entries(CAST).flatMap(([r,ps])=>Object.entries(ps).flatMap(([k,p])=>p.src.map((s,i)=>{const h=HIGH[r],w=h*p.w/p.h;return `<image id="c-${r}-${k}-${i}" href="${s}" x="${-w/2}" y="${-h}" width="${w}" height="${h}"/>`}))).join('')}</defs></svg>`);
let TL;const $=(q,r=document)=>[...r.querySelectorAll(q)];
const at=(c,s)=>{const m=/^(e?\d+)([+-][\d.]+)?$/.exec(s);if(!m)throw Error(`"${s}" is not a time such as "2", "2+.5" or "e2-.1"`);const v=c(m[1]);if(Number.isNaN(v))throw Error(`time "${s}": there is no sentence ${m[1].replace('e','')} in this scene`);return v-(+m[2]||0)};
const from=(sc,t)=>i=>(''+i)[0]=='e'?t-sc.ends[+(''+i).slice(1)]:t-sc.cues[+i];
window.init=async tl=>{TL=tl;
 if(S.length!=TL.scenes.length)throw Error(`scenes.js has ${S.length} scenes, story.toml has ${TL.scenes.length}`);
 const F=["800 50px 'Baloo 2'","700 42px 'Baloo 2'",'800 40px Nunito',"500 38px 'JetBrains Mono'"];
 const got=await Promise.all(F.map(f=>document.fonts.load(f).catch(()=>[])));if(got.some(g=>!g.length))throw Error('the fonts did not load: this needs an internet connection');
 const load=async s=>{const m=new Image();m.src=s;try{await m.decode()}catch{throw Error('cannot open picture '+decodeURI(s))}return m};
 for(const [k,l] of Object.entries(SEQS))IM[k]=await Promise.all(l.map(load));
 await Promise.all([...$('img').map(i=>load(i.getAttribute('src'))),...$('defs image').map(i=>load(i.getAttribute('href')))]);
 TL.scenes.forEach((sc,k)=>{for(const e of $('[data-on]',document.getElementById('s'+k)))for(const w of [e.dataset.on,e.dataset.off])if(w)try{at(from(sc,0),w)}catch(x){throw Error(`scene ${k} (${sc.title}): ${x.message}`)}
  for(const e of $('[data-type]',document.getElementById('s'+k)))if(!P[e.dataset.type])throw Error(`scene ${k} (${sc.title}): no prompt "${e.dataset.type}" in story.toml`)});
 return true};
const typed=(el,c,on)=>{const txt=P[el.dataset.type],q=at(c,on)-.3,n=Math.floor(cl(q/2.6)*txt.length),hl=JSON.parse(el.dataset.hl);let ops=[];for(const [w,s,col] of hl){const i=txt.lastIndexOf(w);if(i>=0&&at(c,s)>0&&n>=i+w.length)ops.push([i,i+w.length,col])}ops.sort((a,b)=>a[0]-b[0]);let o='',p=0;for(const [a,b,k] of ops){o+=esc(txt.slice(p,a))+`<em style="background:${k}">${esc(txt.slice(a,b))}</em>`;p=b}el.innerHTML=o+esc(txt.slice(p,Math.max(n,p)))+`<u>${esc(txt.slice(Math.max(n,p)))}</u>`};
window.render=t=>{TL.scenes.forEach((sc,k)=>{const el=document.getElementById('s'+k),last=k==TL.scenes.length-1,on=t>=sc.start-.001&&(last||t<sc.end+.5);el.style.visibility=on?'visible':'hidden';if(!on)return;
 const wp=io((t-sc.start)/.5);el.style.clipPath=k==0||wp>=1?'none':`circle(${wp*1150}px at 50% 55%)`;el.style.zIndex=k;
 const c=from(sc,t);
 for(const e of $('[data-on]',el)){const q=at(c,e.dataset.on)/.45,off=e.dataset.off?at(c,e.dataset.off)/.2:-1,v=back(q);const o=cl(q*3)*cl(1-off);e.style.opacity=o;e.style.display=o>0?(e.style.gap?'flex':'block'):'none';e.style.translate=`0 ${(1-v)*30}px`}
 for(const im of $('[data-kb]',el)){const [a,b,x,y,d]=JSON.parse(im.dataset.kb),k=cl(at(c,im.closest('[data-on]').dataset.on)/d);im.style.transformOrigin=`${x}% ${y}%`;im.style.transform=`scale(${a+(b-a)*k})`}
 for(const e of $('[data-type]',el))typed(e,c,e.parentNode.dataset.on);
 const u=t-sc.start;
 if(S[k].cv)S[k].cv(c,u);$('.cast',el)[0].innerHTML=S[k].cast?S[k].cast(c,u,TL.amp[Math.round(t*30)]||0):''})};
// What looks wrong right now: text cut off by its frame, or anything outside the picture.
window.problems=()=>{const out=[];for(const e of $('.s')){if(e.style.visibility!='visible'||e.style.clipPath!='none')continue;
 for(const d of $('[data-on]',e)){if(+d.style.opacity<.95)continue;const b=d.getBoundingClientRect(),name=(d.innerText||$('img',d).map(i=>i.getAttribute('src'))[0]||'picture').trim().replace(/\s+/g,' ').slice(0,50);
  if(b.width&&(b.left<-3||b.top<-3||b.right>1923||b.bottom>1083))out.push(`"${name}" runs off the picture`);
  const room=d.matches('.card')?26:3; // a card may use its own padding
  if(d.matches('.box:not(.ph),.card,.pc')&&(d.scrollWidth>d.clientWidth+3||d.scrollHeight>d.clientHeight+room))out.push(`"${name}" does not fit in its frame`)}}return out};
