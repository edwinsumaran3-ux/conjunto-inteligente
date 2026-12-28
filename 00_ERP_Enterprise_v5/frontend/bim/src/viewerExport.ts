/** Visor HTML autónomo (WebGL2, sin dependencias ni red) a partir de las mallas cargadas en el visor. */
export interface ExportMesh {
  ifcType: string;
  /** Coordenadas de mundo, x y z por vértice. */
  positions: ArrayLike<number>;
  indices: ArrayLike<number>;
  /** 0..1 */
  color: [number, number, number, number];
}

function base64(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

const escapeHtml = (value: string) => value.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export function buildViewerHtml(meshes: ExportMesh[], title: string): string {
  if (!meshes.length) throw new Error("El modelo no tiene geometría para exportar.");
  let vertexCount = 0, indexCount = 0;
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (const mesh of meshes) {
    vertexCount += mesh.positions.length / 3; indexCount += mesh.indices.length;
    for (let i = 0; i < mesh.positions.length; i++) {
      min[i % 3] = Math.min(min[i % 3], mesh.positions[i]); max[i % 3] = Math.max(max[i % 3], mesh.positions[i]);
    }
  }
  const center = min.map((v, i) => (v + max[i]) / 2);
  const radius = Math.hypot(...max.map((v, i) => v - min[i])) / 2 || 1;
  const positions = new Float32Array(vertexCount * 3), colors = new Uint8Array(vertexCount * 4), indices = new Uint32Array(indexCount);

  // Los opacos van primero para que las piezas translúcidas se mezclen sobre ellos.
  const ordered = [...meshes].sort((a, b) => Number(a.color[3] < 1) - Number(b.color[3] < 1) || a.ifcType.localeCompare(b.ifcType));
  const groups: { type: string; start: number; count: number; alpha: boolean }[] = [];
  let vertex = 0, index = 0;
  for (const mesh of ordered) {
    const count = mesh.positions.length / 3, alpha = mesh.color[3] < 1;
    for (let i = 0; i < count; i++) {
      for (let k = 0; k < 3; k++) positions[(vertex + i) * 3 + k] = mesh.positions[i * 3 + k] - center[k];
      for (let k = 0; k < 4; k++) colors[(vertex + i) * 4 + k] = Math.round(mesh.color[k] * 255);
    }
    const last = groups[groups.length - 1];
    if (last && last.type === mesh.ifcType && last.alpha === alpha) last.count += mesh.indices.length;
    else groups.push({ type: mesh.ifcType, start: index, count: mesh.indices.length, alpha });
    for (let i = 0; i < mesh.indices.length; i++) indices[index++] = mesh.indices[i] + vertex;
    vertex += count;
  }

  const data = JSON.stringify({
    radius, groups,
    positions: base64(new Uint8Array(positions.buffer)),
    colors: base64(colors),
    indices: base64(new Uint8Array(indices.buffer)),
  }).replace(/</g, "\\u003c");

  return `<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${escapeHtml(title)}</title>
<style>
html,body{margin:0;height:100%;overflow:hidden;font:14px system-ui,sans-serif;background:#9fb8cf;color:#e8efec}
canvas{display:block;width:100%;height:100%;touch-action:none;cursor:grab}
.panel{position:fixed;top:12px;left:12px;max-height:80vh;overflow:auto;background:#111716e6;border-radius:8px;padding:12px;max-width:260px}
.panel label{display:block;margin-top:6px}
h1{font-size:15px;margin:0 0 4px}
p{margin:0;color:#a9b8b2;font-size:12px}
button{margin-top:8px}
</style>
</head>
<body>
<canvas tabindex="0" aria-label="Modelo 3D. Flechas para girar, más y menos para acercar."></canvas>
<div class="panel"><h1>${escapeHtml(title)}</h1><p>Arrastra para girar, rueda para acercar, clic derecho para mover.</p><div id="layers"></div><button id="home" type="button">Vista inicial</button></div>
<script>
(function(){
var D=${data};
var cv=document.querySelector("canvas"),gl=cv.getContext("webgl2",{antialias:true});
if(!gl){document.getElementById("layers").textContent="Este navegador no admite WebGL2.";return}
function bytes(s){var b=atob(s),a=new Uint8Array(b.length);for(var i=0;i<b.length;i++)a[i]=b.charCodeAt(i);return a}
function shader(type,src){var s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);return s}
var prog=gl.createProgram();
gl.attachShader(prog,shader(gl.VERTEX_SHADER,"#version 300 es\\nin vec3 p;in vec4 c;uniform mat4 view,proj;out vec4 vc;out vec3 vp;void main(){vec4 v=view*vec4(p,1.);vp=v.xyz;vc=c;gl_Position=proj*v;}"));
gl.attachShader(prog,shader(gl.FRAGMENT_SHADER,"#version 300 es\\nprecision highp float;in vec4 vc;in vec3 vp;out vec4 o;void main(){vec3 n=normalize(cross(dFdx(vp),dFdy(vp)));float l=.45+.55*abs(dot(n,normalize(vec3(.3,.5,.8))));o=vec4(vc.rgb*l,vc.a);}"));
gl.linkProgram(prog);gl.useProgram(prog);
function buffer(target,data){var b=gl.createBuffer();gl.bindBuffer(target,b);gl.bufferData(target,data,gl.STATIC_DRAW)}
function attr(name,size,type,norm){var l=gl.getAttribLocation(prog,name);gl.enableVertexAttribArray(l);gl.vertexAttribPointer(l,size,type,norm,0,0)}
buffer(gl.ARRAY_BUFFER,bytes(D.positions));attr("p",3,gl.FLOAT,false);
buffer(gl.ARRAY_BUFFER,bytes(D.colors));attr("c",4,gl.UNSIGNED_BYTE,true);
buffer(gl.ELEMENT_ARRAY_BUFFER,bytes(D.indices));
var uView=gl.getUniformLocation(prog,"view"),uProj=gl.getUniformLocation(prog,"proj");
var hidden={},yaw,pitch,dist,pan;
function home(){yaw=.8;pitch=.45;dist=D.radius*2.8;pan=[0,0];draw()}
function draw(){
  var dpr=Math.min(devicePixelRatio||1,2),w=cv.clientWidth*dpr|0,h=cv.clientHeight*dpr|0;
  if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h}
  gl.viewport(0,0,w,h);gl.clearColor(.62,.72,.81,1);gl.enable(gl.DEPTH_TEST);gl.depthMask(true);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  var cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
  gl.uniformMatrix4fv(uView,false,[cy,sy*sp,-sy*cp,0, 0,cp,sp,0, sy,-cy*sp,cy*cp,0, pan[0],pan[1],-dist,1]);
  var f=1/Math.tan(.4),n=Math.max(D.radius/200,dist-D.radius*3),far=dist+D.radius*3;
  gl.uniformMatrix4fv(uProj,false,[f*h/w,0,0,0, 0,f,0,0, 0,0,(far+n)/(n-far),-1, 0,0,2*far*n/(n-far),0]);
  D.groups.forEach(function(g){
    if(hidden[g.type])return;
    if(g.alpha){gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false)}else{gl.disable(gl.BLEND);gl.depthMask(true)}
    gl.drawElements(gl.TRIANGLES,g.count,gl.UNSIGNED_INT,g.start*4);
  });
}
var seen={};
D.groups.forEach(function(g){
  if(seen[g.type])return;seen[g.type]=1;
  var label=document.createElement("label"),box=document.createElement("input");
  box.type="checkbox";box.checked=true;box.onchange=function(){hidden[g.type]=!box.checked;draw()};
  label.append(box," "+g.type);document.getElementById("layers").append(label);
});
var pointers=new Map();
cv.oncontextmenu=function(e){e.preventDefault()};
cv.onpointerdown=function(e){cv.setPointerCapture(e.pointerId);pointers.set(e.pointerId,[e.clientX,e.clientY])};
cv.onpointerup=cv.onpointercancel=function(e){pointers.delete(e.pointerId)};
cv.onpointermove=function(e){
  var prev=pointers.get(e.pointerId);if(!prev)return;
  var dx=e.clientX-prev[0],dy=e.clientY-prev[1];
  if(pointers.size===2){var other;pointers.forEach(function(v,k){if(k!==e.pointerId)other=v});
    dist*=Math.hypot(prev[0]-other[0],prev[1]-other[1])/(Math.hypot(e.clientX-other[0],e.clientY-other[1])||1)}
  else if(e.buttons===2||e.shiftKey){var s=dist*.0009;pan[0]+=dx*s;pan[1]-=dy*s}
  else{yaw+=dx*.008;pitch=Math.max(-1.5,Math.min(1.5,pitch+dy*.008))}
  pointers.set(e.pointerId,[e.clientX,e.clientY]);draw();
};
cv.addEventListener("wheel",function(e){e.preventDefault();dist*=Math.exp(e.deltaY*.001);draw()},{passive:false});
cv.onkeydown=function(e){
  if(e.key==="ArrowLeft")yaw-=.1;else if(e.key==="ArrowRight")yaw+=.1;else if(e.key==="ArrowUp")pitch+=.1;else if(e.key==="ArrowDown")pitch-=.1;
  else if(e.key==="+")dist*=.9;else if(e.key==="-")dist*=1.1;else return;
  e.preventDefault();draw();
};
document.getElementById("home").onclick=home;
window.onresize=draw;
home();
})();
</script>
</body>
</html>`;
}
