import * as T from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { makeModel } from './model.js';

const canvas=document.querySelector('#scene');
const form=document.querySelector('#options');
const notice=document.querySelector('#notice');
const error=message=>{notice.textContent=message;notice.hidden=false};
function start(){
  const renderer=new T.WebGLRenderer({canvas,alpha:true,antialias:true});
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=T.PCFShadowMap;
  renderer.shadowMap.autoUpdate=false;
  const scene=new T.Scene();
  const camera=new T.OrthographicCamera(-5,5,5,-5,.1,80);
  const controls=new OrbitControls(camera,canvas);
  controls.enablePan=false;
  controls.minZoom=.58;controls.maxZoom=3.8;
  controls.minPolarAngle=.002;
  controls.maxPolarAngle=Math.PI*.479;
  controls.rotateSpeed=.72;
  controls.zoomSpeed=.86;
  const light=new T.DirectionalLight(0xfff1db,2.3);
  light.position.set(4,10,6);
  light.castShadow=true;
  Object.assign(light.shadow.camera,{left:-6,right:6,top:7,bottom:-6,near:.1,far:35});
  light.shadow.camera.updateProjectionMatrix();
  light.shadow.mapSize.set(1536,1536);
  light.shadow.bias=-.00035;
  light.shadow.normalBias=.018;
  light.shadow.radius=3;
  const rim=new T.DirectionalLight(0xffefc3,1.05);
  rim.position.set(-5,5,-5);
  scene.add(new T.HemisphereLight(0xe5f3ff,0xfff5d9,1.78),light,rim);
  const shadow=new T.Mesh(new T.PlaneGeometry(50,50),new T.ShadowMaterial({opacity:.11}));
  shadow.position.y=-.47;shadow.rotation.x=-Math.PI/2;
  shadow.receiveShadow=true;
  scene.add(shadow);
  const configure=makeModel(scene);
  const fields=form.elements;
  const views=document.querySelectorAll('[data-view]');
  let request=0,view='orbit',height=0,width=0,framing=9.8;
  function draw(){
    if(!request)request=requestAnimationFrame(()=>{
      request=0;
      if(width&&height)renderer.render(scene,camera);
    });
  }
  function fit(){
    const ratio=width/height;
    const extent=framing/2*Math.max(1,1/ratio)*(height<450?1.13:1);
    camera.left=-extent*ratio;camera.right=extent*ratio;
    camera.top=extent;camera.bottom=-extent;
    camera.updateProjectionMatrix();draw();
  }
  new ResizeObserver(([entry])=>{
    ({width,height}=entry.contentRect);
    if(!width||!height)return;
    renderer.setPixelRatio(Math.min(devicePixelRatio,2,Math.sqrt(2400000/(width*height))));
    renderer.setSize(width,height,false);fit();
  }).observe(canvas.parentElement);
  function markView(name){
    view=name;
    for(const button of views)button.setAttribute('aria-pressed',String(button.dataset.view===view));
  }
  function cameraView(name){
    markView(name);
    camera.position.copy(controls.target).add(name==='top'?new T.Vector3(0,19,.055):name==='front'?new T.Vector3(0,1.4,19):new T.Vector3(8.8,6.5,15.8));
    camera.zoom=1;
    if(width)fit();
    controls.update();
  }
  function zoom(factor){
    camera.zoom=T.MathUtils.clamp(camera.zoom*factor,controls.minZoom,controls.maxZoom);
    camera.updateProjectionMatrix();draw();
  }
  controls.addEventListener('change',draw);
  controls.addEventListener('start',()=>markView('orbit'));
  for(const button of views)button.onclick=()=>cameraView(button.dataset.view);
  document.querySelector('#home').onclick=()=>cameraView('orbit');
  document.querySelector('#closer').onclick=()=>zoom(1.22);
  document.querySelector('#farther').onclick=()=>zoom(1/1.22);
  canvas.onkeydown=event=>{
    if(event.ctrlKey||event.metaKey||event.altKey)return;
    const key=event.key;
    if(key==='Home')cameraView('orbit');
    else if(key==='+'||key==='=')zoom(1.22);
    else if(key==='-')zoom(1/1.22);
    else if(['ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(key)){
      const offset=camera.position.clone().sub(controls.target);
      const spherical=new T.Spherical().setFromVector3(offset);
      spherical.theta+=key==='ArrowLeft'?-.15:key==='ArrowRight'?.15:0;
      spherical.phi+=key==='ArrowUp'?-.12:key==='ArrowDown'?.12:0;
      camera.position.setFromSpherical(spherical).add(controls.target);
      markView('orbit');controls.update();
    }else return;
    event.preventDefault();
  };
  function update(){
    const levels=Number(fields.levels.value),walls=fields.walls.value;
    const tree=fields.tree.checked,leaves=fields.leaves.checked,roof=fields.roof.checked,frame=fields.framing.checked;
    fields.leaves.disabled=!tree;
    fields.roof.disabled=frame;
    for(const choice of fields.walls)choice.disabled=frame;
    const height=tree?(leaves?2.85:2.45):(levels===2?2.1:1.44);
    const delta=new T.Vector3(tree?-.19:.24,height,0).sub(controls.target);
    controls.target.add(delta);camera.position.add(delta);
    framing=tree&&leaves?9.8:9;
    configure({levels,walls,tree,leaves,roof,framing:frame});
    renderer.shadowMap.needsUpdate=true;
    controls.update();
    if(width)fit();
    document.querySelector('#description').textContent=[
      levels===2?'Two levels':'One level',
      frame?'Exposed framing':({open:'Open rails',half:'Half walls',full:'Enclosed walls'})[walls],
      roof&&!frame?'Shed roof':'Roof hidden',
      !tree?'Tree hidden':leaves?'Tree with foliage':'Bare branches'
    ].join('. ')+'.';
  }
  form.onchange=update;
  form.onreset=()=>requestAnimationFrame(update);
  form.onsubmit=event=>event.preventDefault();
  canvas.addEventListener('webglcontextlost',event=>{event.preventDefault();error('Graphics paused. Waiting for the 3D view to reconnect.')});
  canvas.addEventListener('webglcontextrestored',()=>{notice.hidden=true;update()});
  update();cameraView('orbit');
}
try{start()}catch(e){
  console.error(e);
  error('The 3D viewer needs WebGL 2. Try a different browser or read the project story above.');
  for(const el of document.querySelectorAll('input,button'))el.disabled=true;
}
