/* 3DPPM local WebGL2 viewer. Geometry is identical to the export mesh. */
(() => {
  const canvas=document.getElementById('plate3d'), status=document.getElementById('viewStatus');
  const gl=canvas.getContext('webgl2',{antialias:true,alpha:false});
  let model=null,program=null,buffers=[],yaw=-0.55,elev=0.67,zoom=1,pan=[0,0],drag=null,highlight=document.getElementById('viewInk').checked;
  const fail=msg=>{status.textContent=msg;throw Error(msg)};
  if(!gl){status.textContent='WebGL2 niedostępny w tej przeglądarce.';return}
  function shader(type,src){
    const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);
    if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))fail(gl.getShaderInfoLog(s));
    return s;
  }
  const vs=shader(gl.VERTEX_SHADER,`#version 300 es
    precision highp float;
    layout(location=0) in vec3 p;
    uniform vec3 centre;
    uniform vec4 view;
    uniform vec2 pan;
    uniform vec2 extent;
    uniform float radius;
    out vec3 world;
    void main(){
      world=p;
      vec3 v=p-centre;
      float c=cos(view.x),s=sin(view.x),a=cos(view.y),b=sin(view.y);
      float x=c*v.x-s*v.y,y=s*v.x+c*v.y;
      float vertical=b*y+a*v.z;
      float depth=-a*y+b*v.z;
      gl_Position=vec4(x/extent.x*view.z+pan.x,vertical/extent.y*view.z+pan.y,-depth/radius,1.);
    }`);
  const fs=shader(gl.FRAGMENT_SHADER,`#version 300 es
    precision highp float;
    in vec3 world;
    uniform float top;
    uniform bool highlight;
    out vec4 colour;
    void main(){
      vec3 n=normalize(cross(dFdx(world),dFdy(world)));
      float lit=.32+.68*max(0.,dot(n,normalize(vec3(-.4,-.5,1.))));
      vec3 material=vec3(.62,.79,.70);
      if(highlight && abs(world.z-top)<.00001 && n.z>.999)material=vec3(1.,.28,.22);
      colour=vec4(material*lit,1.);
    }`);
  program=gl.createProgram();gl.attachShader(program,vs);gl.attachShader(program,fs);gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))fail(gl.getProgramInfoLog(program));
  gl.deleteShader(vs);gl.deleteShader(fs);
  const u={};for(const k of ['centre','view','pan','extent','radius','top','highlight'])u[k]=gl.getUniformLocation(program,k);
  function draw(){
    const dpr=Math.min(2,window.devicePixelRatio||1),w=Math.max(1,Math.round(canvas.clientWidth*dpr)),h=Math.max(1,Math.round(canvas.clientHeight*dpr));
    if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h}
    gl.viewport(0,0,w,h);gl.clearColor(.075,.09,.10,1);gl.clearDepth(1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    if(!model)return;
    const r=Math.hypot(model.w,model.h,model.z)*.55,aspect=w/h,ey=r*Math.max(1,1/aspect);
    gl.enable(gl.DEPTH_TEST);gl.disable(gl.CULL_FACE);gl.useProgram(program);
    gl.uniform3f(u.centre,model.w/2,model.h/2,model.z/2);gl.uniform4f(u.view,yaw,elev,zoom,0);
    gl.uniform2f(u.pan,...pan);gl.uniform2f(u.extent,ey*aspect,ey);gl.uniform1f(u.radius,r);
    gl.uniform1f(u.top,model.z);gl.uniform1i(u.highlight,highlight?1:0);
    gl.bindVertexArray(model.vao);gl.drawElements(gl.TRIANGLES,model.count,gl.UNSIGNED_INT,0);gl.bindVertexArray(null);
  }
  let pending=false;
  function schedule(){if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;draw()})}}
  function reset(){yaw=-.55;elev=.67;zoom=1;pan=[0,0];schedule()}
  window.plateViewer={load(data){
    if(data.byteLength<20)fail('Nieprawidłowy nagłówek modelu.');
    const d=new DataView(data),nv=d.getUint32(0,true),nf=d.getUint32(4,true),w=d.getFloat32(8,true),h=d.getFloat32(12,true),z=d.getFloat32(16,true);
    if(!nv||!nf||![w,h,z].every(v=>Number.isFinite(v)&&v>0)||data.byteLength!==20+12*(nv+nf))fail('Nieprawidłowy rozmiar siatki.');
    if(model)gl.deleteVertexArray(model.vao);
    for(const b of buffers)gl.deleteBuffer(b);
    model=null;buffers=[];
    const vao=gl.createVertexArray();gl.bindVertexArray(vao);
    const vb=gl.createBuffer();buffers.push(vb);gl.bindBuffer(gl.ARRAY_BUFFER,vb);
    gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(data,20,nv*3),gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,3,gl.FLOAT,false,0,0);
    const ib=gl.createBuffer();buffers.push(ib);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint32Array(data,20+nv*12,nf*3),gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    if(gl.getError()!==gl.NO_ERROR){gl.deleteVertexArray(vao);for(const b of buffers)gl.deleteBuffer(b);buffers=[];fail('GPU nie może wczytać tej siatki. Spróbuj zwiększyć krok XY.')}
    model={vao,count:nf*3,w,h,z};reset();
    status.textContent=nv.toLocaleString('pl-PL')+' wierzchołków / '+nf.toLocaleString('pl-PL')+' trójkątów • rzeczywista skala XYZ • Z '+z.toFixed(3)+' mm';
  }};
  canvas.style.touchAction='none';
  canvas.onpointerdown=e=>{drag={x:e.clientX,y:e.clientY,pan:e.shiftKey||e.button===1||e.button===2};canvas.setPointerCapture(e.pointerId)};
  canvas.onpointermove=e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;if(drag.pan){pan[0]+=2*dx/canvas.clientWidth;pan[1]-=2*dy/canvas.clientHeight}else{yaw+=dx*.008;elev=Math.max(-Math.PI/2,Math.min(Math.PI/2,elev+dy*.008))}schedule()};
  canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>drag=null;
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.2,Math.min(150,zoom*Math.exp(-e.deltaY*.0015)));schedule()},{passive:false});
  document.getElementById('viewReset').onclick=reset;
  document.getElementById('viewTop').onclick=()=>{yaw=0;elev=Math.PI/2;pan=[0,0];schedule()};
  document.getElementById('viewSide').onclick=()=>{yaw=0;elev=0;pan=[0,0];schedule()};
  const bottomButton=document.getElementById('viewBottom');
  if(bottomButton)bottomButton.onclick=()=>{yaw=0;elev=-Math.PI/2;pan=[0,0];schedule()};
  document.getElementById('viewInk').onchange=e=>{highlight=e.target.checked;schedule()};
  canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();status.textContent='Utracono kontekst GPU. Odśwież stronę.'});
  new ResizeObserver(schedule).observe(canvas);schedule();
})();
