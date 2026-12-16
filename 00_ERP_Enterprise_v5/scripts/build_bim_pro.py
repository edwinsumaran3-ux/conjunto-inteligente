import argparse
import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = Path(r"C:\Users\user\Downloads\Casa CS-05 · Visor BIM.html")
DEFAULT_OUTPUT = ROOT / "frontend" / "bim" / "public" / "casa-cs05-pro.html"


def build(source: Path, output: Path) -> dict:
    src = source.read_text(encoding="utf-8")
    marker = "const D="
    if marker not in src:
        raise ValueError("El archivo fuente no contiene el dataset D.")
    i = src.index(marker) + len(marker)
    data_rows, _ = json.JSONDecoder().raw_decode(src[i:])
    if not data_rows or len(data_rows[0]) != 6:
        raise ValueError("El dataset BIM tiene un formato inesperado.")
    data_rows = [row for row in data_rows if row[2] != "Automóvil"]
    data = json.dumps(data_rows, separators=(",", ":"))
    html = TEMPLATE.replace("__DATA__", data).replace("__ZONES__", json.dumps(ZONES, ensure_ascii=False))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    return {
        "elements": len(data_rows),
        "triangles": sum(len(base64.b64decode(row[5])) // 6 for row in data_rows),
        "output": str(output),
    }

ZONES = [
 ["Cochera",            "Planta Baja", [1.55,1.75,0.6],  [1.55,0.9,3.6]],
 ["Sala",               "Planta Baja", [0.6,1.75,3.7],   [-2.6,1.0,3.9]],
 ["Comedor",            "Planta Baja", [-2.35,1.75,1.9], [-2.35,0.8,-0.1]],
 ["Cocina",             "Planta Baja", [-1.4,1.75,-2.7], [-2.1,1.0,-4.6]],
 ["Baño · Lavandería",  "Planta Baja", [1.7,1.75,-0.3],  [1.8,0.9,-1.8]],
 ["Recámara principal", "Planta Alta", [0.3,4.75,4.5],   [1.9,3.9,4.85]],
 ["Recámaras",          "Planta Alta", [-0.8,4.75,-1.7], [-2.5,3.9,-1.8]],
 ["Baño PA",            "Planta Alta", [1.15,4.75,-0.1], [1.2,3.9,-0.9]],
 ["Estancia TV",        "Planta Alta", [0.7,4.75,1.7],   [-0.64,4.0,0.54]],
 ["Azotea",             "Azotea",      [0,7.6,-3],       [0,6.2,3]],
]

TEMPLATE = r'''<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Casa CS-05 · Visor BIM Pro</title>
<style>
html,body{margin:0;height:100%;overflow:hidden;background:linear-gradient(#18222f,#46566a);font:13px system-ui;color:#eef}
canvas{display:block;touch-action:none}
#p{position:fixed;left:10px;top:10px;background:#0d131bd9;padding:12px;border-radius:12px;width:216px;backdrop-filter:blur(6px)}
b{font-size:16px}label{display:block;margin:4px 0}h4{margin:8px 0 4px;color:#9fd}
#modes{display:flex;gap:6px;margin:8px 0}
#modes button{flex:1;padding:7px 0;border:0;border-radius:8px;background:#1d2a3a;color:#cfe;cursor:pointer}
#modes button.on{background:#2f6f52;color:#fff}
#amb button{display:block;width:100%;text-align:left;margin:3px 0;padding:5px 8px;border:0;border-radius:7px;background:#17222f;color:#cfe;cursor:pointer}
#amb button:hover{background:#22364a}#amb .lv{color:#6f8;margin:6px 0 2px;font-size:11px;text-transform:uppercase}
#i{margin-top:8px;color:#9fd;min-height:16px}
#mmw{position:fixed;right:10px;bottom:10px;background:#0d131bd9;border-radius:12px;padding:8px}
#mmtabs{display:flex;gap:4px;margin-bottom:6px}
#mmtabs button{flex:1;border:0;border-radius:6px;padding:4px;background:#17222f;color:#cfe;cursor:pointer}
#mmtabs button.on{background:#2f6f52;color:#fff}
#mm{border-radius:8px;cursor:crosshair}
#cross{position:fixed;left:50%;top:50%;transform:translate(-50%,-52%);color:#9fd;font:28px system-ui;display:none;text-shadow:0 0 4px #000;pointer-events:none}
#lockTip{position:fixed;left:50%;top:58%;transform:translateX(-50%);background:#0d131bd9;padding:8px 14px;border-radius:10px;display:none;pointer-events:none}
#help{position:fixed;inset:0;background:#000a;display:flex;align-items:center;justify-content:center;z-index:9}
#help div{background:#101a26;padding:22px 26px;border-radius:14px;max-width:430px;line-height:1.55}
</style></head><body>
<div id="p"><b>Casa CS-05 · Pro</b>
<div id="modes"><button id="bOrbit" class="on">🖱️ Orbitar</button><button id="bWalk">🚶 Recorrer</button></div>
<div id="c"></div>
<label>Corte <input id="s" type="range" min="0.3" max="6.4" step="0.05" value="6.4" style="width:150px"></label>
<h4>Ambientes</h4><div id="amb"></div>
<div id="i">Doble clic: bajar al recorrido · Clic: info</div></div>
<div id="mmw"><div id="mmtabs"><button data-l="Planta Baja" class="on">PB</button><button data-l="Planta Alta">PA</button><button data-l="Azotea">AZ</button></div>
<canvas id="mm" width="220" height="360"></canvas></div>
<div id="cross">·</div><div id="lockTip">Clic para mirar · WASD moverse · Shift correr · rueda agacharse · doble clic sube</div>
<div id="help"><div><h3 style="margin-top:0">Visor Pro — recorrido libre</h3>
🖱️ <b>Orbitar:</b> arrastra para girar, rueda acerca (se abre el FOV dentro de los cuartos), clic derecho panea, <b>doble clic baja a pie</b>.<br>
🚶 <b>Recorrer:</b> estilo Google Street View — clic para tomar el mouse, WASD/flechas para caminar, <b>sube las escaleras</b>, pasa por puertas.<br>
🗺️ <b>Mini-mapa:</b> toca los puntos o cualquier lugar del plano para teletransportarte.<br>
🏷️ Ambientes: salta a cualquier espacio con el vuelo suave.<br><br>
<button onclick="help.style.display='none'" style="padding:8px 16px;border:0;border-radius:8px;background:#2f6f52;color:#fff;cursor:pointer">Entrar</button></div></div>
<script src="./vendor/three-r128.min.js"></script>
<script>
const D=__DATA__, ZONES=__ZONES__, FLOORS={"Planta Baja":0.15,"Planta Alta":3.15,"Azotea":5.95};
const T=THREE, R=new T.WebGLRenderer({antialias:true,alpha:true});
R.setPixelRatio(Math.min(devicePixelRatio,2));R.setSize(innerWidth,innerHeight);
R.shadowMap.enabled=true;R.shadowMap.type=T.PCFSoftShadowMap;
R.outputEncoding=T.sRGBEncoding;R.toneMapping=T.ACESFilmicToneMapping;R.toneMappingExposure=1.05;
document.body.appendChild(R.domElement);
const S=new T.Scene(), cam=new T.PerspectiveCamera(40,innerWidth/innerHeight,0.05,300);
S.add(new T.HemisphereLight(0xbfd4e6,0x3a3f36,0.55));
const sun=new T.DirectionalLight(0xfff2e0,1.35);sun.position.set(14,22,10);sun.castShadow=true;
sun.shadow.mapSize.set(2048,2048);Object.assign(sun.shadow.camera,{left:-11,right:11,top:11,bottom:-11,near:1,far:60});
sun.shadow.bias=-0.0005;sun.shadow.normalBias=0.02;S.add(sun);
const cutPlane=new T.Plane(new T.Vector3(0,-1,0),6.4);R.clippingPlanes=[cutPlane];
const G=new T.Group();G.rotation.x=-Math.PI/2;G.position.set(-3.75,0,6.5);S.add(G);
const meshes=[],byCat={};
for(const e of D){const[cat,lv,nm,cl,c,q]=e;
 const bin=atob(q),u=new Uint8Array(bin.length);
 for(let i=0;i<bin.length;i++)u[i]=bin.charCodeAt(i);
 const ii=new Int16Array(u.buffer),pos=new Float32Array(ii.length);
 for(let i=0;i<ii.length;i++)pos[i]=ii[i]/1000;
 const g=new T.BufferGeometry();g.setAttribute('position',new T.BufferAttribute(pos,3));g.computeVertexNormals();
 const gl=cat==='Ventanas';
 const m=new T.Mesh(g,new T.MeshStandardMaterial({color:new T.Color(c[0],c[1],c[2]),
  transparent:c[3]>0,opacity:c[3]>0?Math.max(0.08,1-c[3]*0.92):1,
  roughness:gl?0.15:0.9,metalness:0.02,side:T.DoubleSide,clipShadows:true}));
 m.castShadow=m.receiveShadow=true;m.userData={cat,lv,nm,cl};G.add(m);meshes.push(m);
 (byCat[cat]=byCat[cat]||[]).push(m);}
const walls=meshes.filter(m=>['Muros','Puertas','Ventanas'].includes(m.userData.cat));
const floorsM=meshes.filter(m=>['Firme PB','Entrepiso 1','Entrepiso 2','Losa azotea','Piso exterior','Escalera (esquemática)','Oriente escalera'].includes(m.userData.nm));

/* ---- AUTO REALISTA ---- */
function buildCar(){
 const car=new T.Group(),L=4.45,W=1.9;
 const paint=new T.MeshPhysicalMaterial({color:0x7d1016,metalness:0.85,roughness:0.3,clearcoat:1,clearcoatRoughness:0.06});
 const dark=new T.MeshStandardMaterial({color:0x15171b,roughness:0.55,metalness:0.4});
 const chrome=new T.MeshStandardMaterial({color:0xd9dee4,metalness:1,roughness:0.18});
 const glassM=new T.MeshPhysicalMaterial({color:0x1c2833,metalness:0,roughness:0.06,transparent:true,opacity:0.5,clearcoat:1});
 const add=(geo,mat,x,y,z,rx=0,ry=0,rz=0)=>{const q=new T.Mesh(geo,mat);q.position.set(x,y,z);q.rotation.set(rx,ry,rz);q.castShadow=true;car.add(q);return q;};
 const prof=[[-2.2,0.32],[-2.24,0.62],[-2.12,0.98],[-1.55,1.08],[-0.78,1.4],[0.72,1.4],[1.6,1.06],[1.95,0.94],[2.24,0.88],[2.26,0.42],[2.1,0.3],[1.9,0.26],[-2.0,0.26]];
 const sh=new T.Shape();sh.moveTo(prof[0][0],prof[0][1]);for(let i=1;i<prof.length;i++)sh.lineTo(prof[i][0],prof[i][1]);sh.closePath();
 const bodyG=new T.ExtrudeGeometry(sh,{depth:W-0.22,bevelEnabled:true,bevelThickness:0.11,bevelSize:0.11,bevelSegments:4,steps:1});
 bodyG.rotateY(Math.PI/2);bodyG.translate(-(W-0.22)/2+0.02,0,0);
 add(bodyG,paint,0,0.16,0);
 const cab=new T.Shape();cab.moveTo(-1.62,1.0);cab.lineTo(-0.8,1.36);cab.lineTo(0.66,1.36);cab.lineTo(1.5,1.02);cab.lineTo(1.3,0.98);cab.lineTo(-1.5,0.96);cab.closePath();
 const cabG=new T.ExtrudeGeometry(cab,{depth:W-0.36,bevelEnabled:true,bevelThickness:0.05,bevelSize:0.05,bevelSegments:2,steps:1});
 cabG.rotateY(Math.PI/2);cabG.translate(-(W-0.36)/2+0.02,0.02,0);
 add(cabG,glassM,0,0.16,0);
 add(new T.BoxGeometry(W-0.42,0.06,1.5),dark,0,1.5,0);                       // techo
 for(const sx of[-1,1]){                                                       // pilares
  add(new T.BoxGeometry(0.07,0.5,0.1),paint,sx*(W/2-0.06),1.32,-0.72,0.35);
  add(new T.BoxGeometry(0.07,0.55,0.1),paint,sx*(W/2-0.06),1.3,0.35,-0.28);
  add(new T.BoxGeometry(0.06,0.16,0.22),paint,sx*(W/2+0.06),1.1,0.85);            // espejos
  add(new T.BoxGeometry(0.18,0.05,0.07),dark,sx*(W/2+0.02),1.02,0.85);
  add(new T.BoxGeometry(0.05,0.05,0.24),chrome,sx*(W/2+0.06),0.98,0.45);        // manijas
  add(new T.BoxGeometry(0.05,0.05,0.24),chrome,sx*(W/2+0.06),0.98,-0.55);
  add(new T.BoxGeometry(0.05,0.1,3.6),dark,sx*(W/2-0.06),0.28,0);               // estribos
 }
 const wheelG=new T.Group();
 for(const[sx,sz]of[[-1,1.38],[1,1.38],[-1,-1.42],[1,-1.42]]){
  const w=new T.Group();
  const tire=new T.Mesh(new T.TorusGeometry(0.33,0.115,12,26),new T.MeshStandardMaterial({color:0x0c0c0c,roughness:0.9}));
  tire.rotation.y=Math.PI/2;w.add(tire);
  const rim=new T.Mesh(new T.CylinderGeometry(0.2,0.2,0.15,20),chrome);rim.rotation.z=Math.PI/2;w.add(rim);
  const disc=new T.Mesh(new T.CylinderGeometry(0.14,0.14,0.16,16),dark);disc.rotation.z=Math.PI/2;w.add(disc);
  for(let k=0;k<5;k++){const sp=new T.Mesh(new T.BoxGeometry(0.17,0.05,0.05),chrome);
   sp.rotation.x=k/5*Math.PI*2;const a=k/5*Math.PI*2;sp.position.set(0,Math.cos(a)*0.1,Math.sin(a)*0.1);w.add(sp);}
  for(const q of w.children)q.castShadow=true;
  w.position.set(sx*(W/2-0.04),0.46,sz);car.add(w);
 }
 const hl=new T.MeshStandardMaterial({color:0xf5f2e6,emissive:0xfff6d8,emissiveIntensity:0.85,roughness:0.2});
 add(new T.BoxGeometry(0.46,0.15,0.07),hl,-0.58,0.9,L/2-0.09);add(new T.BoxGeometry(0.46,0.15,0.07),hl,0.58,0.9,L/2-0.09);
 const tl=new T.MeshStandardMaterial({color:0x5a0608,emissive:0xc00d10,emissiveIntensity:0.9,roughness:0.25});
 add(new T.BoxGeometry(0.5,0.13,0.06),tl,-0.6,0.92,-L/2+0.06);add(new T.BoxGeometry(0.5,0.13,0.06),tl,0.6,0.92,-L/2+0.06);
 add(new T.BoxGeometry(0.95,0.17,0.05),dark,0,0.66,L/2-0.06);                     // parrilla
 add(new T.BoxGeometry(W-0.2,0.2,0.2),paint,0,0.44,L/2-0.05);                    // defensas
 add(new T.BoxGeometry(W-0.2,0.2,0.2),paint,0,0.44,-L/2+0.05);
 add(new T.BoxGeometry(0.5,0.14,0.03),new T.MeshStandardMaterial({color:0xe8e8e8,roughness:0.4}),0,0.52,L/2+0.02);
 add(new T.BoxGeometry(0.5,0.14,0.03),new T.MeshStandardMaterial({color:0xe8e8e8,roughness:0.4}),0,0.52,-L/2-0.02);
 const exh=new T.Mesh(new T.CylinderGeometry(0.045,0.045,0.12,12),chrome);exh.rotation.x=Math.PI/2;exh.position.set(0.55,0.3,-L/2-0.02);car.add(exh);
 add(new T.BoxGeometry(W-0.55,0.45,2.3),new T.MeshStandardMaterial({color:0x1a1c20,roughness:0.9}),0,1.05,0); // cabina interior
 add(new T.BoxGeometry(1.5,0.14,0.4),new T.MeshStandardMaterial({color:0x2a2d33,roughness:0.85}),0,0.98,0.55);    // asientos
 add(new T.BoxGeometry(1.5,0.14,0.4),new T.MeshStandardMaterial({color:0x2a2d33,roughness:0.85}),0,0.98,-0.5);
 add(new T.BoxGeometry(W-0.7,0.14,0.35),dark,0,0.98,-1.15);
 add(new T.BoxGeometry(W-0.6,0.18,0.4),dark,0,1.18,1.05);                         // tablero
 const sw=new T.Mesh(new T.TorusGeometry(0.12,0.02,8,18),dark);sw.position.set(-0.45,1.18,0.92);sw.rotation.x=-0.9;car.add(sw);
 return{car,paint,glassM,chrome};}
const CAR=buildCar();CAR.car.position.set(1.575,0.161,3.6);S.add(CAR.car);

/* reflejos del entorno en la pintura */
const cubeRT=new T.WebGLCubeRenderTarget(128,{generateMipmaps:true,minFilter:T.LinearMipmapLinearFilter});
const cubeCam=new T.CubeCamera(0.1,100,cubeRT);cubeCam.position.set(1.575,1.3,3.6);
CAR.car.visible=false;cubeCam.update(R,S);CAR.car.visible=true;
for(const mt of[CAR.paint,CAR.glassM,CAR.chrome]){mt.envMap=cubeRT.texture;mt.needsUpdate=true;}

/* ---- MODOS: ORBITA / RECORRIDO ---- */
let mode='orbit',radius=16,theta=0.65,phi=1.05;const tgt=new T.Vector3(0,1.4,0.5);
const wpos=new T.Vector3(1.55,1.75,0.6);let yaw=Math.PI,pitch=0,eyeH=1.6;
const keys={},ray=new T.Raycaster();ray.far=0.5;
const $=id=>document.getElementById(id),cv=R.domElement,cross=$('cross'),lockTip=$('lockTip');
function updFov(){const k=Math.max(0,Math.min(1,(7-radius)/6.2)),s=k*k*(3-2*k),f=40+36*s;
 if(Math.abs(f-cam.fov)>0.05){cam.fov=f;cam.updateProjectionMatrix();}}
function setMode(m){mode=m;$('bOrbit').classList.toggle('on',m==='orbit');$('bWalk').classList.toggle('on',m==='walk');
 cross.style.display=m==='walk'?'block':'none';labels.forEach(s=>s.visible=m==='walk');
 if(m==='orbit'&&document.pointerLockElement)document.exitPointerLock();
 lockTip.style.display='none';drawMM();}
$('bOrbit').onclick=()=>setMode('orbit');
$('bWalk').onclick=()=>{setMode('walk');lockTip.style.display='block';};

/* orbit: mouse */
let drag=null;
cv.addEventListener('pointerdown',e=>{if(mode!=='orbit')return;
 if(e.pointerType==='touch'){drag={b:e.button,x:e.clientX,y:e.clientY,t:e.pointerId,tw:0};return;}
 drag={b:e.button,x:e.clientX,y:e.clientY};cv.setPointerCapture(e.pointerId);});
addEventListener('pointermove',e=>{if(!drag||mode!=='orbit')return;
 const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;
 if(drag.b===2||drag.b===1){const s=radius*0.0011;
  tgt.x-=dx*s*Math.cos(theta);tgt.z+=dx*s*Math.sin(theta);tgt.y+=dy*s;}
 else{theta-=dx*0.005;phi=Math.max(0.12,Math.min(1.52,phi-dy*0.005));}});
addEventListener('pointerup',()=>drag=null);
cv.addEventListener('wheel',e=>{if(mode!=='orbit')return;
 radius*=Math.exp(e.deltaY*0.0011);radius=Math.max(0.6,Math.min(45,radius));updFov();},{passive:true});

/* recorrido: pointer lock + look */
cv.addEventListener('click',()=>{if(mode==='walk'&&document.pointerLockElement!==cv)cv.requestPointerLock();});
document.addEventListener('pointerlockchange',()=>{lockTip.style.display=(mode==='walk'&&document.pointerLockElement!==cv)?'block':'none';});
document.addEventListener('mousemove',e=>{if(document.pointerLockElement===cv&&mode==='walk'){
 yaw-=e.movementX*0.0022;pitch=Math.max(-1.45,Math.min(1.45,pitch-e.movementY*0.0022));}});
addEventListener('keydown',e=>keys[e.key.toLowerCase()]=true);
addEventListener('keyup',e=>keys[e.key.toLowerCase()]=false);
cv.addEventListener('wheel',e=>{if(mode==='walk')eyeH=Math.max(1.15,Math.min(2,eyeH+e.deltaY*0.001));},{passive:true});

/* toque: joystick izq / mirar der */
const joy={a:false,id:0,x:0,y:0,ox:0,oy:0};const look={id:-1,x:0,y:0};
cv.addEventListener('touchstart',e=>{if(mode!=='walk')return;
 for(const t of e.changedTouches){if(t.clientX<innerWidth/2&&!joy.a){joy.a=true;joy.id=t.identifier;joy.ox=t.clientX;joy.oy=t.clientY;}
  else if(look.id<0){look.id=t.identifier;look.x=t.clientX;look.y=t.clientY;}}e.preventDefault();},{passive:false});
cv.addEventListener('touchmove',e=>{if(mode!=='walk')return;
 for(const t of e.changedTouches){if(t.identifier===joy.id){joy.x=Math.max(-1,Math.min(1,(t.clientX-joy.ox)/55));joy.y=Math.max(-1,Math.min(1,(t.clientY-joy.oy)/55));}
  else if(t.identifier===look.id){yaw-=(t.clientX-look.x)*0.005;pitch=Math.max(-1.45,Math.min(1.45,pitch-(t.clientY-look.y)*0.005));look.x=t.clientX;look.y=t.clientY;}}e.preventDefault();},{passive:false});
cv.addEventListener('touchend',e=>{for(const t of e.changedTouches){if(t.identifier===joy.id){joy.a=false;joy.x=joy.y=0;}if(t.identifier===look.id)look.id=-1;}});

/* doble clic = bajar a pie (pegman) */
cv.addEventListener('dblclick',e=>{const m=new T.Vector2(e.clientX/innerWidth*2-1,-(e.clientY/innerHeight)*2+1);
 ray.setFromCamera(m,cam);ray.far=60;const h=ray.intersectObjects(meshes,false);
 if(h.length){setMode('walk');wpos.set(h[0].point.x,h[0].point.y+1.65,h[0].point.z);}});

/* movimiento con colisiones */
function walkStep(dt){const sp=(keys['shift']?4.6:2.3)*dt;let mx=0,mz=0;
 if(keys['w']||keys['arrowup'])mz-=1;if(keys['s']||keys['arrowdown'])mz+=1;
 if(keys['a']||keys['arrowleft'])mx-=1;if(keys['d']||keys['arrowright'])mx+=1;
 if(joy.a){mx+=joy.x;mz+=joy.y;}
 const l=Math.hypot(mx,mz);if(l>1){mx/=l;mz/=l;}
 const vx=(mz*Math.sin(yaw)+mx*Math.cos(yaw))*sp,vz=(mz*Math.cos(yaw)-mx*Math.sin(yaw))*sp;
 const ox=wpos.x,oz=wpos.z,base=wpos.clone();base.y-=0.35;
 if(vx!==0){ray.set(base,new T.Vector3(Math.sign(vx),0,0));const h=ray.intersectObjects(walls,false);
  if(!(h.length&&h[0].distance<Math.abs(vx)+0.4))wpos.x+=vx;}
 if(vz!==0){base.x=wpos.x;ray.set(base,new T.Vector3(0,0,Math.sign(vz)));const h=ray.intersectObjects(walls,false);
  if(!(h.length&&h[0].distance<Math.abs(vz)+0.4))wpos.z+=vz;}
 base.set(wpos.x,wpos.y+2.4,wpos.z);ray.set(base,new T.Vector3(0,-1,0));ray.far=4.6;
 const hf=ray.intersectObjects(floorsM,false);ray.far=0.5;
 if(hf.length){const ty=hf[0].point.y+eyeH;wpos.y+=(ty-wpos.y)*Math.min(1,dt*12);}
 else{wpos.x=ox;wpos.z=oz;}}

/* teletransporte con vuelo suave */
let fly=null;
const angLerp=(a,b,t)=>{let d=(b-a+Math.PI*3)%(Math.PI*2)-Math.PI;return a+d*t;};
function goZone(z){const p=new T.Vector3(z[2][0],FLOORS[z[1]]+1.65,z[2][2]),lk=new T.Vector3(...z[3]);
 const dy=Math.atan2(-(lk.x-p.x),-(lk.z-p.z)),dp=Math.asin(Math.max(-1,Math.min(1,(lk.y-p.y)/p.distanceTo(lk))));
 if(mode==='walk')fly={p0:wpos.clone(),p1:p,y0:yaw,y1:dy,p0a:pitch,p1a:dp,t0:performance.now(),d:1100};
 else fly={o0:tgt.clone(),o1:p.clone().setY(FLOORS[z[1]]+1.1),lk,t0:performance.now(),d:1100};}
const amb=$('amb');let lastLv='';
for(const z of ZONES){if(z[1]!==lastLv){const d=document.createElement('div');d.className='lv';d.textContent=z[1];amb.appendChild(d);lastLv=z[1];}
 const b=document.createElement('button');b.textContent='➤ '+z[0];b.onclick=()=>goZone(z);amb.appendChild(b);}
const labels=[];
function makeLabel(txt){const c=document.createElement('canvas');c.width=256;c.height=64;const g=c.getContext('2d');
 g.fillStyle='rgba(10,18,26,.85)';g.beginPath();g.roundRect?g.roundRect(8,8,240,48,12):g.rect(8,8,240,48);g.fill();
 g.fillStyle='#9fd';g.font='bold 26px system-ui';g.textAlign='center';g.fillText(txt,128,42);
 const sp=new T.Sprite(new T.SpriteMaterial({map:new T.CanvasTexture(c),depthWrite:false}));sp.scale.set(2.3,0.58,1);return sp;}
for(const z of ZONES){const sp=makeLabel(z[0]);sp.position.set(z[2][0],FLOORS[z[1]]+2.45,z[2][2]);sp.visible=false;S.add(sp);labels.push(sp);}

/* mini-mapa */
const mm=$('mm'),mg=mm.getContext('2d');let mmLv='Planta Baja';
document.querySelectorAll('#mmtabs button').forEach(b=>b.onclick=()=>{mmLv=b.dataset.l;
 document.querySelectorAll('#mmtabs button').forEach(x=>x.classList.toggle('on',x===b));drawMM();});
const sx=x=>(x+4.3)/8.6*220,sz=z=>(z+7)/14*360;const v=new T.Vector3();
function drawMM(){const f=FLOORS[mmLv];mg.fillStyle='#0b1118';mg.fillRect(0,0,220,360);
 mg.fillStyle='rgba(150,190,220,.6)';
 for(const m of walls){if(m.userData.lv!==mmLv)continue;const g=m.geometry,p=g.attributes.position;
  mg.beginPath();let any=false;
  for(let i=0;i<p.count;i+=3){let y0=1e9,y1=-1e9;const px=[],pz=[];
   for(let j=0;j<3;j++){v.fromBufferAttribute(p,i+j).applyMatrix4(m.matrixWorld);
    y0=Math.min(y0,v.y);y1=Math.max(y1,v.y);px.push(v.x);pz.push(v.z);}
   if(y1<f+0.25||y0>f+2.0)continue;any=true;
   mg.moveTo(sx(px[0]),sz(pz[0]));mg.lineTo(sx(px[1]),sz(pz[1]));mg.lineTo(sx(px[2]),sz(pz[2]));}
  if(any)mg.fill();}
 for(const z of ZONES){if(z[1]!==mmLv)continue;mg.fillStyle='#7fd4a8';mg.beginPath();mg.arc(sx(z[2][0]),sz(z[2][2]),4,0,7);mg.fill();}
 if(mode==='walk'){mg.save();mg.translate(sx(wpos.x),sz(wpos.z));mg.rotate(-yaw+Math.PI);
  mg.fillStyle='#ffd166';mg.beginPath();mg.moveTo(0,-8);mg.lineTo(5,6);mg.lineTo(-5,6);mg.closePath();mg.fill();mg.restore();}}
mm.addEventListener('click',e=>{const r=mm.getBoundingClientRect();
 const x=(e.clientX-r.left)/220*8.6-4.3,zz=(e.clientY-r.top)/14*360/360*14-7;
 if(mode!=='walk')setMode('walk');wpos.set(x,FLOORS[mmLv]+1.65,zz);});

/* categorías y corte */
const catBox=$('c');for(const c of Object.keys(byCat)){const l=document.createElement('label');
 const n=byCat[c].length;l.innerHTML='<input type="checkbox" checked data-c="'+c+'"> '+c+' <span style="opacity:.5">('+n+')</span>';
 catBox.appendChild(l);}
catBox.addEventListener('change',e=>{if(e.target.dataset.c)byCat[e.target.dataset.c].forEach(m=>m.visible=e.target.checked);});
$('s').addEventListener('input',e=>{cutPlane.constant=parseFloat(e.target.value);});

/* info por clic / mira */
let lastInfo=0;
cv.addEventListener('click',e=>{if(mode!=='orbit')return;const m=new T.Vector2(e.clientX/innerWidth*2-1,-(e.clientY/innerHeight)*2+1);
 ray.setFromCamera(m,cam);ray.far=60;const h=ray.intersectObjects(meshes,false);ray.far=0.5;
 if(h.length){const u=h[0].object.userData;$('i').textContent=u.nm+' · '+u.cat+' · '+u.cl;}});

/* bucle */
const clock=new T.Clock();
function loop(){requestAnimationFrame(loop);const dt=Math.min(clock.getDelta(),0.05),now=performance.now();
 if(mode==='orbit'){updFov();
  if(fly){const k=Math.min(1,(now-fly.t0)/fly.d),s=k*k*(3-2*k);
   tgt.lerpVectors(fly.o0,fly.o1,s);
   if(k===1){const d=fly.lk.clone().sub(fly.o1);radius=Math.max(2.5,Math.min(10,d.length()*1.9));
    theta=Math.atan2(d.x,d.z);phi=Math.max(0.35,Math.min(1.35,Math.acos(d.y/d.length())));fly=null;updFov();}}
  cam.position.set(tgt.x+radius*Math.sin(phi)*Math.sin(theta),tgt.y+radius*Math.cos(phi),tgt.z+radius*Math.sin(phi)*Math.cos(theta));
  cam.lookAt(tgt);}
 else{ if(fly){const k=Math.min(1,(now-fly.t0)/fly.d),s=k*k*(3-2*k);
   wpos.lerpVectors(fly.p0,fly.p1,s);yaw=angLerp(fly.y0,fly.y1,s);pitch=fly.p0a+(fly.p1a-fly.p0a)*s;
   if(k===1)fly=null;}
  else walkStep(dt);
  cam.position.copy(wpos);cam.rotation.order='YXZ';cam.rotation.set(pitch,yaw,0);
  if(now-lastInfo>250){lastInfo=now;ray.setFromCamera(new T.Vector2(0,0),cam);ray.far=8;
   const h=ray.intersectObjects(meshes,false);ray.far=0.5;
   $('i').textContent=h.length?h[0].object.userData.nm+' · '+h[0].object.userData.cl:'';}
  if(now-(drawMM.t||0)>400){drawMM.t=now;drawMM();}}
 R.render(S,cam);}
addEventListener('resize',()=>{cam.aspect=innerWidth/innerHeight;cam.updateProjectionMatrix();R.setSize(innerWidth,innerHeight);});
drawMM();loop();
</script></body></html>'''

def main() -> None:
    parser = argparse.ArgumentParser(description="Genera el visor BIM Pro de Casa CS-05.")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = build(args.source.resolve(), args.output.resolve())
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
