// node render.js JOBS.json: {page, timeline, workers, jobs:[{frames:[from,to],out}|{at:seconds,out}]}
const {spawn}=require('child_process'),fs=require('fs'),path=require('path'),os=require('os');
if(typeof WebSocket=='undefined'){console.error('Node.js 22 or newer is needed');process.exit(1)}
const J=JSON.parse(fs.readFileSync(process.argv[2])),FPS=30,open=new Set();
async function page(){const dir=fs.mkdtempSync(path.join(os.tmpdir(),'story-'));
 const p=spawn(J.browser,['--headless=new','--no-first-run','--hide-scrollbars','--force-device-scale-factor=1','--allow-file-access-from-files','--window-size=1920,1080','--remote-debugging-port=0','--user-data-dir='+dir,'about:blank'],{stdio:['ignore','ignore','pipe']});
 const close=()=>{open.delete(close);p.kill();setTimeout(()=>fs.rmSync(dir,{recursive:true,force:true,maxRetries:5,retryDelay:200}),500)};open.add(close);
 const port=await new Promise((r,j)=>{let b='';p.on('error',j);p.on('exit',()=>j(Error('the browser stopped: '+b.slice(-300))));p.stderr.on('data',d=>{b+=d;const m=b.match(/127\.0\.0\.1:(\d+)/);m&&r(m[1])})});
 const t=(await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(x=>x.type=='page');
 const ws=new WebSocket(t.webSocketDebuggerUrl);await new Promise(r=>ws.onopen=r);let n=0;const w={};let loaded;const L=new Promise(r=>loaded=r),errs=[];
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.method=='Page.loadEventFired')loaded();if(m.method=='Runtime.exceptionThrown'){const x=m.params.exceptionDetails;errs.push(`${path.basename(x.url||'')}:${x.lineNumber+1} ${x.exception?.description||x.text}`)}if(w[m.id]){w[m.id](m);delete w[m.id]}};
 const send=(method,params={})=>new Promise((r,j)=>{w[++n]=m=>m.error?j(Error(JSON.stringify(m.error))):r(m.result);ws.send(JSON.stringify({id:n,method,params}))});
 const ev=async x=>{const r=await send('Runtime.evaluate',{expression:x,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error((r.exceptionDetails.exception?.description||r.exceptionDetails.text).split('\n').slice(0,3).join(' '));return r.result.value};
 await send('Runtime.enable');await send('Page.enable');await send('Emulation.setDeviceMetricsOverride',{width:1920,height:1080,deviceScaleFactor:1,mobile:false});
 await send('Page.navigate',{url:require('url').pathToFileURL(J.page).href});await L;
 if(errs.length)throw Error(errs.join('\n'));
 await ev(`init(${fs.readFileSync(J.timeline,'utf8')})`);
 return {ev,shot:async t=>{await ev(`render(${t})`);return Buffer.from((await send('Page.captureScreenshot',{format:'jpeg',quality:95})).data,'base64')},close}}
(async()=>{const jobs=[...J.jobs],total=jobs.reduce((s,j)=>s+(j.frames?j.frames[1]-j.frames[0]:1),0);let done=0,said=0;const t0=Date.now(),found={};
 await Promise.all([...Array(Math.min(J.workers,jobs.length)).keys()].map(async()=>{const p=await page();let j;while(j=jobs.shift()){
  if(j.at!=null){fs.writeFileSync(j.out,await p.shot(j.at));const w=await p.ev('problems()');if(w.length)found[j.at]=w;done++;continue}
  const tmp=j.out+'.part.mp4';
  const ff=spawn('ffmpeg',['-y','-v','error','-f','image2pipe','-c:v','mjpeg','-r',''+FPS,'-i','-','-vf','scale=in_color_matrix=bt601:in_range=pc:out_color_matrix=bt709:out_range=tv:flags=bicubic+accurate_rnd+full_chroma_int,format=yuv420p','-c:v','libx264','-preset','medium','-crf','16','-g','30','-bf','0','-threads','2','-video_track_timescale','15360','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709',tmp],{stdio:['pipe','inherit','inherit']});
  const end=new Promise((r,x)=>ff.on('close',c=>c?x(Error('ffmpeg stopped with '+c)):r()));
  for(let i=j.frames[0];i<j.frames[1];i++){if(!ff.stdin.write(await p.shot(i/FPS)))await new Promise(r=>ff.stdin.once('drain',r));if(++done-said>=1500){said=done;console.log(`  ${done} of ${total} frames, ${(Date.now()-t0)/1000|0} s`)}}
  ff.stdin.end();await end;fs.renameSync(tmp,j.out)}p.close()}));
 if(J.found)fs.writeFileSync(J.found,JSON.stringify(found));
})().then(()=>setTimeout(()=>process.exit(0),900)).catch(e=>{for(const c of [...open])c();console.error(e.message);setTimeout(()=>process.exit(1),900)});
