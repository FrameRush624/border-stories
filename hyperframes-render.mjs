import { readFile, mkdir, rm, writeFile } from "node:fs/promises";
import { resolve, dirname } from "node:path";
import { spawnSync } from "node:child_process";
const args=process.argv.slice(2);
function arg(name,fallback=null){const i=args.indexOf(name);return i>=0?args[i+1]:fallback;}
const scenePath=resolve(arg("--scene")),geoPath=resolve(arg("--geojson")),outputPath=resolve(arg("--output"));
const duration=Number(arg("--duration","5")),width=Number(arg("--width","1920")),height=Number(arg("--height","1080"));
if(![scenePath,geoPath,outputPath].every(Boolean)||!Number.isFinite(duration)||duration<=0)throw new Error("Missing HyperFrames renderer arguments.");
const scene=JSON.parse(await readFile(scenePath,"utf8")),geo=JSON.parse(await readFile(geoPath,"utf8"));
if(!Array.isArray(geo.features))throw new Error("Natural Earth GeoJSON has no features array.");
const names=(scene.countries??[]).map(x=>String(x).trim()).filter(Boolean).slice(0,4);
if(!names.length)throw new Error("HyperFrames map scene has no country names.");
const aliases={"united states":"united states of america","usa":"united states of america","uk":"united kingdom","czech republic":"czechia","gambia":"the gambia","east timor":"east timor","timor-leste":"east timor","drc":"democratic republic of the congo"};
const lookup=new Map();
for(const f of geo.features){const p=f.properties??{};for(const k of ["ADMIN","NAME","NAME_LONG"]){const v=String(p[k]??"").toLowerCase();if(v)lookup.set(v,f);}}
const selected=names.map(n=>{const f=lookup.get(aliases[n.toLowerCase()]??n.toLowerCase());if(!f)throw new Error("Natural Earth country not found: "+n);return f;});
const focus=scene.focus??{},lon=Number(focus.lon??0),lat=Math.max(-70,Math.min(75,Number(focus.lat??30))),span=Math.max(.15,Math.min(150,Number(focus.span??25)));
const halfX=span/2,halfY=span*height/width/2*Math.cos(lat*Math.PI/180);
const bounds={west:lon-halfX,east:lon+halfX,south:lat-halfY*1.3,north:lat+halfY*1.3};
function project(x,y){const k=width/span,ky=k/Math.cos(lat*Math.PI/180);return{x:(x-lon)*k+width/2,y:height/2-(y-lat)*ky};}
function polygons(f){const g=f.geometry;if(!g)return[];if(g.type==="Polygon")return[g.coordinates];if(g.type==="MultiPolygon")return g.coordinates;return[];}
function pathFor(r){if(!r||r.length<4)return"";return"M"+r.map(([x,y])=>{const p=project(x,y);return p.x.toFixed(2)+","+p.y.toFixed(2);}).join("L")+"Z";}
function featurePath(f){return polygons(f).map(p=>pathFor(p[0])).filter(Boolean).join("");}
function segments(f){const out=new Map();for(const poly of polygons(f)){const r=poly[0]??[];for(let i=0;i<r.length-1;i++){const a=r[i],b=r[i+1],pt=p=>[Number(p[0].toFixed(5)),Number(p[1].toFixed(5))],pa=pt(a),pb=pt(b),ka=pa.join(","),kb=pb.join(","),key=ka<kb?ka+"|"+kb:kb+"|"+ka;out.set(key,[a,b]);}}return out;}
const land=geo.features.filter(f=>{const b=f.bbox;if(Array.isArray(b)&&b.length>=4)return b[2]>=bounds.west&&b[0]<=bounds.east&&b[3]>=bounds.south&&b[1]<=bounds.north;return selected.includes(f);}).map(featurePath).filter(Boolean);
if(!land.length)throw new Error("Natural Earth viewport contains no land polygons.");
const borderParts=[];
if(selected.length>=2){const seen=new Map();selected.forEach((f,idx)=>{for(const[key,pair]of segments(f)){if(seen.has(key)&&seen.get(key)!==idx){const a=pair[0],b=pair[1],p=project(a[0],a[1]),q=project(b[0],b[1]);borderParts.push("M"+p.x.toFixed(2)+","+p.y.toFixed(2)+"L"+q.x.toFixed(2)+","+q.y.toFixed(2));}else if(!seen.has(key))seen.set(key,idx);}});}
if(!borderParts.length)for(const f of selected)for(const poly of polygons(f)){const p=pathFor(poly[0]);if(p)borderParts.push(p);}
const labels=(scene.labels??[]).slice(0,5).map(item=>{const p=project(Number(item.lon),Number(item.lat));return{name:String(item.name??"").slice(0,28),x:p.x,y:p.y};}).filter(x=>x.name&&Number.isFinite(x.x)&&Number.isFinite(x.y));
const borderPath=borderParts.join("");
const labelMarkup=labels.map((item,i)=>{const x=Math.max(80,Math.min(width-360,item.x+22)),y=Math.max(90,Math.min(height-70,item.y-28)),safe=item.name.replace(/[&<>"]/g,"");const labelDelay=Math.min(3.2,duration*.72)+i*.12;
  return'<circle class="marker" cx="'+item.x.toFixed(2)+'" cy="'+item.y.toFixed(2)+'" r="10" data-delay="'+labelDelay.toFixed(2)+'"/><text class="place-label" x="'+x.toFixed(2)+'" y="'+y.toFixed(2)+'" data-delay="'+(labelDelay+.12).toFixed(2)+'">'+safe+'</text>';}).join("\n");
const gsap=await readFile(resolve("node_modules/gsap/dist/gsap.min.js"),"utf8"),cid="strange-borders-hyperframes";
const countryLabels=selected.map((f,i)=>'<text class="country-label" x="'+(width*.07).toFixed(1)+'" y="'+(height*(.12+i*.045)).toFixed(1)+'">'+String(f.properties?.ADMIN??names[i]).toUpperCase().replace(/[&<>"]/g,"")+'</text>').join("");
const html=[
'<!doctype html><html><head><meta charset="utf-8"><style>',
'*{box-sizing:border-box}html,body{margin:0;width:'+width+'px;height:'+height+'px;overflow:hidden;background:#0D1B30}',
'#root{width:'+width+'px;height:'+height+'px;background:#0D1B30;overflow:hidden}svg{display:block;width:'+width+'px;height:'+height+'px}',
'.land{fill:#364458;stroke:#0D1B30;stroke-width:1.1;stroke-linejoin:round}',
'#border{fill:none;stroke:#FFDE28;stroke-width:4.5;stroke-linecap:round;stroke-linejoin:round;filter:drop-shadow(0 0 6px rgba(255,222,40,.42))}',
'.marker{fill:#FFDE28;stroke:#0D1B30;stroke-width:4;opacity:0}',
'.place-label{font:700 42px Arial,sans-serif;letter-spacing:2px;fill:#fff;paint-order:stroke;stroke:#0D1B30;stroke-width:8px;stroke-linejoin:round;opacity:0}',
'.country-label{font:700 27px Arial,sans-serif;letter-spacing:4px;fill:rgba(255,255,255,.62)}',
'</style></head><body>',
'<div id="root" data-composition-id="'+cid+'" data-start="0" data-duration="'+duration+'" data-width="'+width+'" data-height="'+height+'">',
'<svg viewBox="0 0 '+width+' '+height+'" xmlns="http://www.w3.org/2000/svg"><rect width="'+width+'" height="'+height+'" fill="#0D1B30"/>',
'<g class="land">'+land.map(d=>'<path d="'+d+'"/>').join("")+'</g><g>'+countryLabels+'</g><path id="border" d="'+borderPath+'"/>',
labelMarkup,'</svg></div><script>'+gsap+'</script><script>',
'window.__timelines=window.__timelines||{};const path=document.querySelector("#border");const length=path.getTotalLength();path.style.strokeDasharray=String(length);path.style.strokeDashoffset=String(length);',
'const tl=gsap.timeline({paused:true});tl.to(path,{strokeDashoffset:0,duration:'+Math.max(.35,duration*.65)+',ease:"none"},'+Math.min(.45,duration*.08)+');',
'document.querySelectorAll(".marker").forEach(n=>tl.to(n,{opacity:1,scale:1,duration:.35,transformOrigin:"center center",ease:"back.out(1.8)"},Number(n.dataset.delay)));',
'document.querySelectorAll(".place-label").forEach(n=>tl.to(n,{opacity:1,duration:.45,ease:"power2.out"},Number(n.dataset.delay)));',
'window.__timelines["'+cid+'"]=tl;</script></body></html>'
].join("\n");
const workDir=resolve(dirname(outputPath),"hf_"+Date.now());await rm(workDir,{recursive:true,force:true});await mkdir(workDir,{recursive:true});await writeFile(resolve(workDir,"index.html"),html,"utf8");
const result=spawnSync(resolve("node_modules/.bin/hyperframes"),["render",workDir,"--output",outputPath],{encoding:"utf8",stdio:"inherit"});
if(result.error)throw result.error;if(result.status!==0)throw new Error("HyperFrames render failed with exit code "+result.status);
console.log("HyperFrames rendered "+outputPath);
