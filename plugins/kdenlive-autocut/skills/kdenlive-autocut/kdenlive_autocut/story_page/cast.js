// The characters, from the PNG pictures in the settings' characters folder (none set: nobody shows up).
// A cast.js of your own (setting `cast`, or in the story folder) replaces this file and defines the same three.
// All stand with their feet at (0,0); the presenter is 650 high, the helper 210, the buddy 270.
const pic=(role,pose,mouth=0)=>{const p=CAST[role];if(!p)return '';const k=p[pose]?pose:p.idle?'idle':p.plain?'plain':Object.keys(p)[0];return `<use href="#c-${role}-${k}-${Math.min(mouth,p[k].src.length-1)}"/>`};
const sway=(s,t)=>`<ellipse cx="0" cy="2" rx="90" ry="10" fill="${INK}" opacity=".13"/><g transform="translate(0,${Math.sin(t*2.4)*3}) rotate(${Math.sin(t*1.7)*.8})">${s}</g>`;
// pose: idle, wave, point, thumb, shrug (shown as idle when there is no such picture)
function presenter(t,amp,pose='idle',o={}){const s=pic('presenter',pose,amp<=.12?0:amp<.55?1:2);return s&&sway(s,t)}
function buddy(t,o={}){const s=pic('buddy','idle');return s&&sway(s,t)}
// up, wave: poses; mood 'dizzy': confused
function helper(t,o={}){const s=pic('helper',o.wave?'wave':o.up?'up':'plain');return s&&`<g transform="translate(0,${-Math.abs(Math.sin(t*3.2))*7}) rotate(${o.mood=='dizzy'?Math.sin(t*12)*6:0})">${s}</g>`}
