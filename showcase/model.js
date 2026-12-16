import * as T from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

// This is an illustrative diorama. No dimensions or design rules are imported
// from the reconstruction app. Each display layer is one static draw.
export function makeModel(scene) {
  let seed = 27;
  function rand(){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296}
  const up = new T.Vector3(0,1,0);
  const material = new T.MeshStandardMaterial({vertexColors:true,flatShading:true,roughness:1});
  const batches = new Map();
  function part(layer,geometry,color,position,rotation){
    if(rotation?.isQuaternion)geometry.applyQuaternion(rotation);
    else if(rotation)geometry.applyMatrix4(new T.Matrix4().makeRotationFromEuler(new T.Euler(...rotation)));
    geometry.translate(...position);
    let g=geometry;
    if(geometry.index){g=geometry.toNonIndexed();geometry.dispose()}
    g.deleteAttribute('uv');
    const rgb=new T.Color(color),colors=new Float32Array(g.attributes.position.count*3);
    for(let i=0;i<colors.length;i+=3)rgb.toArray(colors,i);
    g.setAttribute('color',new T.BufferAttribute(colors,3));
    if(!batches.has(layer))batches.set(layer,[]);
    batches.get(layer).push(g);
  }
  const box=(l,c,p,w,h,d,r)=>part(l,new T.BoxGeometry(w,h,d),c,p,r);
  const rock=(l,c,p,x,y,z,n=0)=>part(l,new T.DodecahedronGeometry(1,n).scale(x,y,z),c,p,[rand()*.26,rand()*6,rand()*.18]);
  function pole(l,c,a,b,w,tip=w,square=false){
    const start=new T.Vector3(...a),end=new T.Vector3(...b),dir=end.clone().sub(start);
    const g=square?new T.BoxGeometry(w,dir.length(),w):new T.CylinderGeometry(tip,w,dir.length(),9);
    part(l,g,c,start.lerp(end,.5).toArray(),new T.Quaternion().setFromUnitVectors(up,dir.normalize()));
  }
  const beam=(l,c,a,b,w)=>pole(l,c,a,b,w,w,true);
  const grass=['#91ad55','#517c42','#799b53','#acd464'];
  const bark=['#664637','#79513c','#956545'];
  const foliage=['#7eac44','#85b950','#99bc50','#498957','#599343','#37745c'];
  const pick=arr=>arr[Math.floor(rand()*arr.length)];
  const soil='ground',trunk='tree',leaves='leaves';
  for(const [y,r1,r2,h,c] of [[-.27,3.52,3.26,.37,'#956947'],[-.091,3.6,3.52,.14,'#577b43'],[-.04,3.57,3.61,.09,'#a6bf78']])
    part(soil,new T.CylinderGeometry(r1,r2,h,52),c,[0,y,0]);
  for(let i=0;i<130;i++){
    const angle=rand()*6.28,r=2.55+rand()*.91,x=Math.cos(angle)*r,z=Math.sin(angle)*r;
    if(z>1&&x>-.6&&x<1.95)continue;
    const size=.04+rand()*.12;
    rock(soil,pick(grass),[x,.01,z],size,.045,size*1.6);
    if(i%3===0)for(let j=0;j<4;j++)pole(soil,pick(grass),[x,.01,z],[x+(rand()-.5)*.22,.08+rand()*.2,z+(rand()-.5)*.25],.03,.001);
    if(i%10===0)rock(soil,pick(['#a69c86','#d2cbb9','#b8bba6']),[x,.08,z],.24,.18,.2);
    if(i%13===0)rock(soil,pick(foliage),[x,.13,z],.42,.32,.36,1);
  }
  for(let i=0;i<4;i++)rock(soil,'#e1c592',[.42-.16*i,.02,2.22+i*.33],.31,.035,.19,1);
  function limb(path){
    for(let i=1;i<path.length;i++){
      const a=path[i-1],b=path[i];
      pole(trunk,bark[Math.min(2,Math.floor(a[1]/2))],a,b,a[3],b[3]);
      rock(trunk,bark[Math.min(2,Math.floor(b[1]/2))],b.slice(0,3),b[3]*1.02,b[3]*1.1,b[3]*1.02);
    }
  }
  // Forks fan out behind the model so the house stays readable in front view.
  const fork=[-1.63,2.12,-.53,.32],crown=[-1.57,3.77,-.73,.22];
  limb([[-1.82,0,-.42,.53],[-1.74,.73,-.4,.39],fork,crown,[-1.28,5.6,-.87,.08]]);
  for(let i=0;i<9;i++){
    const theta=i*6.28/9;
    pole(trunk,bark[0],[-1.82,.48,-.42],[-1.82+Math.cos(theta)*1.03,0,-.42+Math.sin(theta)*1.03],.21,.05);
  }
  const tips=[
    [[-2.37,3.16,.08,.19],[-2.64,4.12,.5,.085]],
    [[-2.38,4.61,-1.1,.135],[-2.61,5.14,-1.44,.06]],
    [[-1.64,4.84,-.42,.112],[-1.45,5.44,.25,.05]],
    [[-.61,4.78,-1.4,.13],[.21,5.38,-1.91,.055]],
    [[-.9,2.92,-1.71,.16],[.33,3.63,-2.32,.09],[1.6,4.2,-2.56,.04]],
    [[-1.97,3.02,-1.6,.16],[-1.83,4,-2.49,.05]]
  ];
  for(const [i,path] of tips.entries()){
    limb([i===0||i>3?fork:crown,...path]);
    const [x,y,z]=path.at(-1);
    for(let j=0;j<10;j++){
      const angle=rand()*Math.PI*2,r=rand()*.95,s=.4+rand()*.45;
      rock(leaves,pick(foliage),[x+r*Math.cos(angle),y+rand()*.75,z+r*Math.sin(angle)],s,s*.83,s*.94,1);
    }
  }
  const oak='#ce8749',gold='#e8ab67',shadow='#81452b',cream='#ffdaa0',timber='#ac663d',teal='#21575a';
  const wood=[oak,'#d89250','#de9b58','#c37a40'];
  const base=1.71;
  for(const x of [-.77,1.73])for(const z of [-.94,.94]){
    box('frame',shadow,[x,base/2,z],.16,base,.16);
    box('frame','#8f9481',[x,.12,z],.28,.24,.28);
    beam('frame',timber,[x,base-.72,z],[x+(x>0?-.56:.56),base-.15,z],.108);
    beam('frame',timber,[x,base-.72,z],[x,base-.15,z*.39],.108);
  }
  // The ladder and front entry stay centered when changing levels.
  for(const x of [.18,.78])beam('frame',timber,[x,0,2.02],[x,base+.26,1.05],.078);
  for(let i=0;i<8;i++)box('frame',gold,[.48,.17+i*.211,1.94-i*.104],.64,.059,.11);
  function level(index,y,w,d) {
    const frame=index?'upper':'frame',prefix=index?'upper-':'base-';
    const X=.48,h=1.62;
    for(const side of [-1,1])box(frame,shadow,[X,y-.145,side*(d-.11)],w*2+.21,.185,.14);
    // Leave a hatch in the upper deck for the second ladder.
    const pitch=(2*w+.2)/15;
    for(let i=0;i<=6;i++){
      const gap=index&&(i===1||i===2)?.98:0;
      box(frame,oak,[X-w+i*w/3,y-.07,gap/2],.095,.135,d*2+.24-gap);
    }
    if(index){
      box(frame,oak,[X-.68,y-.07,-.22],1.38,.135,.11);
      for(const x of [-.49,.01])beam(frame,timber,[x,base+.02,-.37],[x,y+.32,-.8],.056);
      for(let i=0;i<8;i++)box(frame,gold,[-.24,base+.18+i*.2,-.4-i*.043],.55,.048,.082);
    }
    for(let i=0;i<15;i++){
      const gap=index&&i>=2&&i<=5?.97:0;
      box(prefix+'floor',pick(wood),[X-w-.1+(i+.5)*pitch,y+.03,gap/2],pitch-.01,.064,d*2+.18-gap);
    }
    for(const s of [-1,1])for(const t of [-1,1]){
      const x=X+s*w,z=t*d;
      box(frame,timber,[x,y+h/2,z],.126,h,.126);
      box(frame,cream,[x,y+.79,z],.14,.05,.14);
      beam(frame,oak,[x,y+1.16,z],[x-.4*s,y+h-.04,z],.067);
    }
    for(const s of [-1,1]){
      box(frame,oak,[X,y+h,s*d],w*2+.15,.115,.13);
      box(frame,oak,[X+s*w,y+h,0],.134,.115,d*2+.18);
    }
    // Orient each run of wall boards in local space. The front has a door opening.
    function run(cx,cz,len,side){
      const panel=(kind,c,x,yy,width,height,thickness,offset=0)=>box(prefix+kind,c,[cx+(side?offset:x),y+yy,cz+(side?x:offset)],side?thickness:width,height,side?width:thickness);
      const n=Math.ceil(len/.22);
      for(let i=0;i<n;i++){
        const x=-len/2+(i+.5)*len/n;
        panel('rails',gold,x,.385,.052,.67,.052);
        panel('half',pick(wood),x,.39,len/n-.012,.69,.082);
        panel('full',pick(wood),x,.39,len/n-.012,.69,.082);
        if(Math.abs(x)>.35)panel('full',pick(wood),x,1.17,len/n-.012,.9,.082);
        else panel('full',pick(wood),x,1.49,len/n-.012,.19,.082);
      }
      for(const id of ['rails','half','full'])panel(id,cream,0,.759,len+.05,.079,.14);
      panel('full',shadow,0,1.405,len,.06,.1);
      panel('full',cream,0,1.09,.042,.63,.097);
      panel('full',cream,0,1.08,.68,.043,.098);
    }
    for(const s of [-1,1])run(X+w*s,0,d*2,true);
    run(X,-d,w*2,false);
    if(index)run(X,d,w*2,false);
    else for(const s of [-1,1]){
      run(X+s*(w+.36)/2,d,w-.36,false);
      box(frame,timber,[X+.36*s,y+.43,d],.086,.82,.095);
    }
    // A standing-seam shed roof with a contrasting fascia.
    const roof=prefix+'roof',slope=.13,rise=y+h+.2;
    for(const s of [-1,1])box(roof,shadow,[X,rise-.11-s*d*slope,d*s],2*w+.43,.14,.105);
    box(roof,teal,[X,rise,0],w*2+.56,.093,d*2+.53,[slope,0,0]);
    for(let i=-5;i<=5;i++)box(roof,'#417c78',[X+i*(w+.22)/5,rise+.06,0],.032,.033,d*2+.53,[slope,0,0]);
    for(const s of [-1,1])box(roof,'#194243',[X,rise-s*(d+.25)*slope,s*(d+.25)],w*2+.6,.139,.068);
    // Pennants suspended under the front beam.
    const cord=t=>[X+w*t,y+1.51-.11*(1-t*t),d+.112];
    for(let j=0;j<9;j++){
      const a=cord(j/4.5-1),b=cord((j+1)/4.5-1);
      pole(prefix+'floor','#523e31',a,b,.009);
      const [x,yy,z]=cord((j+.5)/4.5-1);
      part(prefix+'floor',new T.ConeGeometry(.113,.19,3),['#dd552d','#ffcd54','#fdf2d5','#278a81'][j%4],[x,yy-.089,z],[Math.PI,0,0]);
    }
  }
  level(0,base,1.37,1.09);
  level(1,base+1.69,1.37,1.09);
  const layers=new Map();
  for(const [name,parts] of batches){
    const mesh=new T.Mesh(mergeGeometries(parts),material);
    mesh.name=name;mesh.castShadow=true;mesh.receiveShadow=true;
    layers.set(name,mesh);scene.add(mesh);
    for(const g of parts)g.dispose();
  }
  batches.clear();
  return function configure({levels,walls,roof,tree,leaves,framing}){
    for(const [name,mesh] of layers){
      const [group,kind]=name.split('-');
      let visible=group!=='upper'||levels===2;
      if(name==='tree')visible=tree;
      if(name==='leaves')visible=tree&&leaves;
      if(kind)visible=visible&&!framing&&(kind==='floor'||(kind==='roof'?roof&&group===(levels===2?'upper':'base'):kind===(walls==='open'?'rails':walls)));
      mesh.visible=visible;
    }
  };
}
