import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const FT = 0.3048;
const IN = 0.0254;

// ------------------------------------------------------------ formatting
function ftIn(m) {
  const total = Math.round(m / IN);
  const ft = Math.floor(total / 12), inch = total % 12;
  if (ft === 0) return `${inch} in`;
  return inch ? `${ft} ft ${inch} in` : `${ft} ft`;
}
const inches = m => `${Math.round(m / IN)} in`;
const sqft = m2 => `${Math.round(m2 / (FT * FT))} sq ft`;
function inFrac(v) {
  const whole = Math.floor(v), eighths = Math.round((v - whole) * 8);
  if (eighths === 0) return `${whole}`;
  if (eighths === 8) return `${whole + 1}`;
  const g = [8, 4, 2, 1].find(d => eighths % d === 0);
  return `${whole} ${eighths / g}/${8 / g}`;
}
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

let toastTimer;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 4200);
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts.body && !(opts.body instanceof FormData)
    ? { ...opts, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(opts.body) }
    : opts);
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try { const j = await res.json(); if (typeof j.detail === 'string') detail = j.detail; } catch { /* not JSON */ }
    throw new Error(detail);
  }
  return res.json();
}

// ================================================================ 3D view
const LAYER_OF = {
  framing: 'framing', posts: 'framing', foundation: 'framing',
  decking: 'decking', rails: 'rails', walls: 'rails', access: 'rails', roof: 'roof',
};
const COLORS = {
  framing: 0xc79c62, posts: 0xb18a57, foundation: 0xa9aaa4, decking: 0xe0c08e, rails: 0xd8b582,
  walls: 0xc4b08e, access: 0xbf9762, roof: 0x5f6e76, hardware: 0x8a959c,
};
const LAYERS = [
  ['tree', 'Tree'], ['yard', 'Yard'], ['framing', 'Framing'], ['decking', 'Decking'],
  ['rails', 'Rails and walls'], ['roof', 'Roof'], ['hardware', 'Connectors'], ['conflicts', 'Limbs in the way'],
];

class Viewer {
  constructor(canvas, container) {
    this.canvas = canvas;
    this.container = container;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xdfe7e6);
    this.camera = new THREE.PerspectiveCamera(50, 1, 0.05, 200);
    this.camera.position.set(6, 4, 6);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.maxPolarAngle = Math.PI * 0.52;
    this.controls.minDistance = 1.2;
    this.controls.maxDistance = 30;
    this.controls.addEventListener('change', () => this.requestRender());

    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f86, 2.0));
    const sun = new THREE.DirectionalLight(0xfff4e0, 1.6);
    sun.position.set(4, 9, 3);
    this.scene.add(sun);
    const lawn = new THREE.Mesh(new THREE.CircleGeometry(20 * FT, 64), new THREE.MeshBasicMaterial({ color: 0xd3dcd6 }));
    lawn.rotation.x = -Math.PI / 2;
    lawn.position.y = -0.04;           // hides what is below grade (pier shafts)
    this.scene.add(lawn);
    const grid = new THREE.GridHelper(40 * FT, 40, 0x9fb0ad, 0xbfcac6);   // one square = 1 ft
    grid.position.y = -0.02;
    this.scene.add(grid);

    this.groups = {};
    for (const [key] of LAYERS) {
      this.groups[key] = new THREE.Group();
      this.scene.add(this.groups[key]);
    }
    this.unitBox = new THREE.BoxGeometry(1, 1, 1);
    this.unitEdges = new THREE.EdgesGeometry(this.unitBox);
    this.unitCyl = new THREE.CylinderGeometry(1, 1, 1, 24);
    this.edgeMat = new THREE.LineBasicMaterial({ color: 0x1e2a24, transparent: true, opacity: 0.32 });
    this.mats = {};
    for (const [k, c] of Object.entries(COLORS)) {
      this.mats[k] = new THREE.MeshStandardMaterial({
        color: c, roughness: k === 'hardware' ? 0.45 : 0.9, metalness: k === 'hardware' ? 0.7 : 0,
      });
    }
    this.pickMat = new THREE.MeshStandardMaterial({ color: 0x1f5fa8, roughness: 0.6 });
    this.pickables = [];
    this.picked = null;
    this.loader = new GLTFLoader();
    this.loadedScan = null;

    new ResizeObserver(() => this.resize()).observe(container);
    this.resize();
    this.bindPicking();
  }

  resize() {
    const w = this.container.clientWidth, h = this.container.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.requestRender();
  }

  requestRender() {
    if (this.pending) return;
    this.pending = true;
    requestAnimationFrame(() => {
      this.pending = false;
      const moving = this.controls.update();
      this.renderer.render(this.scene, this.camera);
      if (moving) this.requestRender();
    });
  }

  clear(group) {
    for (const child of [...group.children]) {
      group.remove(child);
      child.traverse?.(o => {
        if (o.geometry && ![this.unitBox, this.unitEdges, this.unitCyl].includes(o.geometry)) o.geometry.dispose();
        if (o.material?.map) { o.material.map.dispose(); o.material.dispose(); }
      });
    }
  }

  async loadScan(id) {
    if (this.loadedScan === id) return;
    this.loadedScan = id;
    this.clear(this.groups.tree);
    this.clear(this.groups.yard);
    const load = async (name, group) => {
      try {
        const gltf = await this.loader.loadAsync(`/files/${id}/${name}?t=${Date.now()}`);
        if (this.loadedScan !== id) return;
        gltf.scene.traverse(o => {
          if (o.isMesh) {   // the scan carries baked lighting, so show it unlit
            o.material = new THREE.MeshBasicMaterial({ map: o.material.map, side: THREE.DoubleSide });
          }
        });
        group.add(gltf.scene);
        this.requestRender();
      } catch (e) {
        console.warn('could not load', name, e);
      }
    };
    await Promise.all([load('tree.glb', this.groups.tree), load('yard.glb', this.groups.yard)]);
  }

  setDesign(design, refocus) {
    for (const k of ['framing', 'decking', 'rails', 'roof', 'hardware', 'conflicts']) this.clear(this.groups[k]);
    this.pickables = [];
    this.picked = null;
    const m4 = new THREE.Matrix4(), scale = new THREE.Matrix4();
    const place = (obj, m, dims) => {
      m4.set(...m);
      scale.makeScale(dims[0], dims[1], dims[2]);
      obj.matrixAutoUpdate = false;
      obj.matrix.multiplyMatrices(m4, scale);
    };
    for (const p of design.parts) {
      const layer = LAYER_OF[p.layer] || 'framing';
      const cyl = p.shape === 'cyl';
      const mesh = new THREE.Mesh(cyl ? this.unitCyl : this.unitBox, this.mats[p.layer] || this.mats.framing);
      place(mesh, p.m, cyl ? [p.dims[0], p.dims[1], p.dims[0]] : p.dims);
      mesh.userData = { title: p.stock && p.stock !== 'concrete' && p.shape === 'box' && /\dx\d/.test(p.stock) ? `${p.stock} ${p.label.toLowerCase()}` : p.label,
        detail: cyl ? '12 in. diameter, 36 in. deep' : `${ftIn(p.dims[0])} long` };
      this.groups[layer].add(mesh);
      this.pickables.push(mesh);
      if (!cyl && p.kind !== 'baluster') {
        const edges = new THREE.LineSegments(this.unitEdges, this.edgeMat);
        place(edges, p.m, p.dims);
        this.groups[layer].add(edges);
      }
    }
    const descs = Object.fromEntries(design.bom.hardware.map(h => [h.model, h]));
    for (const c of design.connectors) {
      const mesh = new THREE.Mesh(this.unitBox, this.mats.hardware);
      place(mesh, c.m, c.dims);
      const h = descs[c.model] || {};
      mesh.userData = { title: c.model === 'TAB' ? 'Tree attachment bolt' : `${c.model}`, detail: `${h.desc || ''}${h.maker ? ` (${h.maker})` : ''}` };
      this.groups.hardware.add(mesh);
      this.pickables.push(mesh);
    }
    const flagMat = new THREE.MeshBasicMaterial({ color: 0xe8590c, transparent: true, opacity: 0.38, depthWrite: false });
    const flagEdge = new THREE.LineBasicMaterial({ color: 0xe8590c });
    for (const lvl of design.levels) {
      for (const c of lvl.conflicts) {
        const box = new THREE.Mesh(this.unitBox, flagMat);
        box.position.set(...c.center);
        box.scale.set(...c.size.map(v => v + 0.08));
        const outline = new THREE.LineSegments(this.unitEdges, flagEdge);
        outline.position.copy(box.position);
        outline.scale.copy(box.scale);
        this.groups.conflicts.add(box, outline);
      }
    }
    if (refocus) this.focus(design);
    this.requestRender();
  }

  focus(design) {
    const lvl = design.levels[0];
    const cx = lvl.footprint.reduce((s, p) => s + p[0], 0) / 4, cz = lvl.footprint.reduce((s, p) => s + p[1], 0) / 4;
    const target = new THREE.Vector3(cx * 0.5, lvl.height * 0.85, cz * 0.5);
    const out = new THREE.Vector3(cx, 0, cz).normalize();
    const side = new THREE.Vector3(-out.z, 0, out.x);
    const dist = this.camera.aspect < 1 ? 11 : 8.5;
    this.camera.position.copy(target).addScaledVector(out, dist * 0.8).addScaledVector(side, dist * 0.5).add(new THREE.Vector3(0, 2.6, 0));
    const cam = new URLSearchParams(location.search).get('cam');
    if (cam) {
      const [az, el, dist2] = cam.split(',').map(Number);
      const a = (az * Math.PI) / 180, e = ((el || 20) * Math.PI) / 180, r = dist2 || 9;
      target.set(0, lvl.height * 0.8, 0);
      this.camera.position.set(target.x + r * Math.cos(e) * Math.cos(a), target.y + r * Math.sin(e), target.z + r * Math.cos(e) * Math.sin(a));
    }
    this.controls.target.copy(target);
    this.controls.update();
  }

  setLayer(key, on) {
    this.groups[key].visible = on;
    this.requestRender();
  }

  bindPicking() {
    let down = null;
    const ray = new THREE.Raycaster();
    this.canvas.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
    this.canvas.addEventListener('pointerup', e => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 6) return;
      const r = this.canvas.getBoundingClientRect();
      const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ndc, this.camera);
      const hit = ray.intersectObjects(this.pickables.filter(m => m.parent.visible), false)[0];
      if (this.picked) { this.picked.material = this.picked.userData.mat; this.picked = null; }
      const box = $('#pick');
      if (hit) {
        this.picked = hit.object;
        this.picked.userData.mat = this.picked.material;
        this.picked.material = this.pickMat;
        box.innerHTML = `<strong>${esc(this.picked.userData.title)}</strong>${esc(this.picked.userData.detail)}`;
        box.hidden = false;
      } else {
        box.hidden = true;
      }
      this.requestRender();
    });
  }
}

// ================================================================== state
const state = { scanId: null, scan: null, design: null, options: null, poll: null, layers: {} };
let viewer;

// ================================================================== home
function statusPill(s) {
  const label = { ready: 'Ready', working: 'Working', failed: 'Needs a new video' }[s.state] || s.state;
  return `<span class="pill ${esc(s.state)}">${label}</span>`;
}

async function loadScans() {
  const list = $('#scan-list');
  let scans = [];
  try { scans = await api('/api/scans'); } catch (e) { toast(e.message); }
  if (!scans.length) {
    list.innerHTML = '<li class="empty">No scans yet. Your first one will show up here.</li>';
    return;
  }
  list.innerHTML = scans.map(s => `
    <li><button class="scan-item" data-id="${esc(s.id)}">
      <strong>${esc(s.name)}</strong>${statusPill(s)}
      <small>${esc(s.state === 'ready' ? new Date(s.created * 1000).toLocaleDateString() : s.message || '')}</small>
      ${s.state === 'working' ? `<div class="progress"><div style="width:${Math.round((s.progress || 0) * 100)}%"></div></div>` : ''}
    </button></li>`).join('');
  $$('.scan-item', list).forEach(b => b.addEventListener('click', () => { location.hash = `#/scan/${b.dataset.id}`; }));
  if (scans.some(s => s.state === 'working') && !state.scanId) setTimeout(() => { if (!state.scanId) loadScans(); }, 3000);
}

function bindUpload() {
  const form = $('#upload-form'), file = form.elements.video, drop = $('#file-drop');
  file.addEventListener('change', () => {
    const f = file.files[0];
    drop.classList.toggle('has-file', !!f);
    $('#file-label').textContent = f ? f.name : 'Choose or record a video';
    $('#file-hint').textContent = f ? `${(f.size / 1e6).toFixed(0)} MB` : 'MOV or MP4, about a minute';
  });
  form.addEventListener('submit', e => {
    e.preventDefault();
    if (!file.files[0]) { toast('Choose a video of the tree first.'); return; }
    const data = new FormData();
    data.append('video', file.files[0]);
    data.append('name', form.elements.name.value || 'My tree');
    if (form.elements.circumference_in.value) data.append('circumference_in', form.elements.circumference_in.value);
    const bar = $('#upload-progress'), btn = $('#upload-btn');
    bar.hidden = false;
    btn.disabled = true;
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/scans');
    xhr.upload.onprogress = ev => {
      const pct = ev.lengthComputable ? Math.round((ev.loaded / ev.total) * 100) : 0;
      bar.firstElementChild.style.width = `${pct}%`;
      bar.lastElementChild.textContent = `Uploading ${pct}%`;
    };
    const finish = () => { bar.hidden = true; btn.disabled = false; bar.firstElementChild.style.width = '0'; };
    xhr.onload = () => {
      finish();
      if (xhr.status >= 200 && xhr.status < 300) {
        form.reset();
        file.dispatchEvent(new Event('change'));
        location.hash = `#/scan/${JSON.parse(xhr.responseText).id}`;
      } else {
        toast('Upload failed. Check the connection to the server and try again.');
      }
    };
    xhr.onerror = () => { finish(); toast('Upload failed. Check the connection to the server and try again.'); };
    xhr.send(data);
  });
}

// ============================================================== scan view
function showBusy(s) {
  $('#busy').hidden = false;
  $('#busy-msg').textContent = s.message || 'Working';
  $('#busy-bar').style.width = `${Math.round((s.progress || 0) * 100)}%`;
}

async function openScan(id) {
  clearTimeout(state.poll);
  state.scanId = id;
  state.design = null;
  $('#home').hidden = true;
  $('#scan').hidden = false;
  $('#verdict').hidden = true;
  $('#pick').hidden = true;
  if (!viewer) viewer = new Viewer($('#canvas3d'), $('#viewport'));
  viewer.resize();
  await refreshScan(true);
}

async function refreshScan(first) {
  const id = state.scanId;
  let s;
  try { s = await api(`/api/scans/${id}`); } catch (e) { toast(e.message); location.hash = '#/'; return; }
  if (state.scanId !== id) return;
  state.scan = s;
  $('#scan-name').textContent = s.name;
  if (s.state === 'working') {
    $('#scan-sub').textContent = 'Building your plan';
    showBusy(s);
    state.poll = setTimeout(() => refreshScan(false), 2000);
    return;
  }
  if (s.state === 'failed') {
    $('#scan-sub').textContent = 'This video could not be used';
    $('#busy').hidden = false;
    $('#busy-msg').textContent = s.message || 'Something went wrong';
    $('#busy-bar').style.width = '0';
    $('#busy .busy-box p').textContent = 'Go back and try another video.';
    return;
  }
  $('#busy').hidden = true;
  $('#scan-sub').textContent = `Trunk ${inches(s.tree.trunk.dbh)} across, first fork ${ftIn(s.tree.fork.height)} up`;
  renderTree(s);
  viewer.loadScan(id);
  if (first || !state.design) {
    const d = await api(`/api/scans/${id}/design`);
    state.options = { ...d.options };
    applyDesign(d, true);
  }
}

async function redesign(refocus = false) {
  try {
    const d = await api(`/api/scans/${state.scanId}/design`, { method: 'POST', body: state.options });
    applyDesign(d, refocus);
  } catch (e) {
    toast(e.message);
  }
}

function applyDesign(d, refocus) {
  state.design = d;
  viewer.setDesign(d, refocus);
  renderVerdict(d);
  renderOptions(d);
  renderLevels(d);
  renderMap(d);
  renderPrune(d);
  renderBom(d);
  const roofChip = $('.chip[data-layer="roof"]');
  if (roofChip) roofChip.hidden = !d.levels.some(l => l.roof);
  const flagChip = $('.chip[data-layer="conflicts"]');
  if (flagChip) flagChip.hidden = !d.prune.length;
}

function renderVerdict(d) {
  const v = $('#verdict');
  const head = { good: 'This layout fits', caution: 'Fits, with things to check', blocked: 'This spot is blocked' }[d.summary.status];
  const main = d.levels[0];
  v.className = `verdict ${d.summary.status}`;
  v.innerHTML = `<strong>${head}</strong><span>${d.levels.length === 2 ? 'Two levels' : 'One level'}, ${sqft(d.summary.total_area)} of deck, main deck ${ftIn(main.height)} off the ground</span>`;
  v.hidden = false;
}

function renderOptions(d) {
  const o = state.options;
  for (const seg of $$('.seg')) {
    const cur = String(o[seg.dataset.opt]);
    $$('button', seg).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === cur)));
  }
  $('#h-out').textContent = o.height_ft ? ftIn(o.height_ft * FT) : `Auto, ${ftIn(d.levels[0].height)}`;
  $('#disclaimer').textContent = d.disclaimer;
}

function renderLevels(d) {
  $('#level-cards').innerHTML = d.levels.map(l => `
    <article class="level ${esc(l.status)}">
      <div class="level-head"><strong>${esc(l.name)}</strong><span>${ftIn(l.width)} × ${ftIn(l.depth)}</span></div>
      <dl class="spec">
        <dt>Deck height</dt><dd>${ftIn(l.height)}</dd>
        <dt>Held up by</dt><dd>${esc(l.support_text)}</dd>
        <dt>Framing</dt><dd>${esc(l.sizing.joist)} joists at 16 in., ${esc(l.sizing.beam)} beams, ${esc(l.sizing.post)} posts</dd>
        ${l.roof ? '<dt>Roof</dt><dd>Shed roof, high side at the trunk</dd>' : ''}
      </dl>
      ${l.issues.length ? `<ul class="issues">${l.issues.map(i => `<li class="${esc(i.severity)}">${esc(i.text)}</li>`).join('')}</ul>` : ''}
    </article>`).join('')
    + d.warnings.map(w => `<p class="fine">${esc(w)}</p>`).join('');
}

function renderPrune(d) {
  $('#prune-list').innerHTML = d.prune.length
    ? d.prune.map(p => `<li><b>${esc(p.level)}${p.limb ? `, limb ${esc(p.limb)}` : ''}</b><br>${esc(p.text)}</li>`).join('')
    : '<li class="none">Nothing crosses the platform or its headroom.</li>';
}

// ---------------------------------------------------------------- map
function renderMap(d) {
  const cv = $('#map'), ctx = cv.getContext('2d');
  const plan = d.plan, S = cv.width / (2 * plan.half);
  const X = v => (v + plan.half) * S;
  const css = getComputedStyle(document.documentElement);
  const chalk = css.getPropertyValue('--chalk').trim(), flag = css.getPropertyValue('--flag').trim(), ink = css.getPropertyValue('--ink').trim();
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, cv.width, cv.height);
  const cell = plan.cell * S;
  const fills = { 1: '#5c8f6b', 2: '#4a524e', 3: '#e3e6e0' };
  plan.rows.forEach((row, i) => {
    for (let j = 0; j < row.length; j++) {
      const c = row[j];
      if (c === '0') continue;
      ctx.fillStyle = fills[c];
      ctx.fillRect(i * cell, j * cell, cell + 0.5, cell + 0.5);
    }
  });
  // 1 ft grid ticks every 5 ft from the trunk
  ctx.strokeStyle = 'rgba(30,42,36,.18)';
  ctx.fillStyle = 'rgba(30,42,36,.6)';
  ctx.font = '500 20px Barlow, sans-serif';
  ctx.lineWidth = 1;
  for (const ft of [5, 10, 15]) {
    ctx.beginPath();
    ctx.arc(X(0), X(0), ft * FT * S, 0, Math.PI * 2);
    ctx.stroke();
    const k = ft * FT * S * Math.SQRT1_2;       // label on the lower-right diagonal, clear of the decks
    ctx.fillText(`${ft} ft`, X(0) + k + 4, X(0) + k + 18);
  }
  // walk path
  ctx.setLineDash([8, 8]);
  ctx.strokeStyle = 'rgba(85,98,91,.9)';
  ctx.lineWidth = 2;
  ctx.beginPath();
  d.walk_path.forEach((p, k) => (k ? ctx.lineTo(X(p[0]), X(p[1])) : ctx.moveTo(X(p[0]), X(p[1]))));
  ctx.stroke();
  ctx.setLineDash([]);
  // how each direction scores for the main platform
  for (const a of d.alternatives) {
    const r = plan.half - 0.22, t = (a.azimuth_deg * Math.PI) / 180;
    ctx.fillStyle = a.status === 'good' ? '#2f7d4f' : a.status === 'caution' ? flag : '#9aa39d';
    ctx.beginPath();
    ctx.arc(X(r * Math.cos(t)), X(r * Math.sin(t)), a.status === 'good' ? 9 : 6, 0, Math.PI * 2);
    ctx.fill();
  }
  // trunk
  const base = d.trunk.sections.find(s => s.h >= 1.3) || d.trunk.sections[0];
  ctx.fillStyle = '#3d6a4b';
  ctx.beginPath();
  ctx.arc(X(base.x), X(base.z), (base.d / 2) * S, 0, Math.PI * 2);
  ctx.fill();
  // platforms
  for (const l of d.levels) {
    ctx.beginPath();
    l.footprint.forEach((p, k) => (k ? ctx.lineTo(X(p[0]), X(p[1])) : ctx.moveTo(X(p[0]), X(p[1]))));
    ctx.closePath();
    ctx.fillStyle = 'rgba(31,95,168,.16)';
    ctx.fill();
    ctx.lineWidth = 4;
    ctx.strokeStyle = chalk;
    ctx.stroke();
    ctx.fillStyle = ink;
    for (const p of l.posts) ctx.fillRect(X(p[0]) - 6, X(p[1]) - 6, 12, 12);
    const cx = l.footprint.reduce((s, p) => s + p[0], 0) / 4, cz = l.footprint.reduce((s, p) => s + p[1], 0) / 4;
    // labels get a white halo so they stay readable over limbs and other decks
    ctx.textAlign = 'center';
    ctx.lineJoin = 'round';
    ctx.lineWidth = 6;
    ctx.strokeStyle = 'rgba(255,255,255,.92)';
    ctx.fillStyle = chalk;
    ctx.font = '600 24px "Barlow Semi Condensed", sans-serif';
    ctx.strokeText(l.name, X(cx), X(cz) - 6);
    ctx.fillText(l.name, X(cx), X(cz) - 6);
    ctx.font = '500 19px Barlow, sans-serif';
    for (const [k, line] of [`${ftIn(l.width)} × ${ftIn(l.depth)}`, `${ftIn(l.height)} up`].entries()) {
      ctx.strokeText(line, X(cx), X(cz) + 16 + k * 21);
      ctx.fillText(line, X(cx), X(cz) + 16 + k * 21);
    }
    ctx.textAlign = 'left';
    for (const c of l.conflicts) {
      ctx.fillStyle = flag;
      ctx.beginPath();
      ctx.arc(X(c.center[0]), X(c.center[2]), 10, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  // ladders
  for (const a of d.access) {
    ctx.strokeStyle = ink;
    ctx.lineWidth = 3;
    ctx.strokeRect(X(a.foot[0]) - 10, X(a.foot[1]) - 10, 20, 20);
    ctx.beginPath();
    ctx.moveTo(X(a.foot[0]) - 10, X(a.foot[1]));
    ctx.lineTo(X(a.foot[0]) + 10, X(a.foot[1]));
    ctx.stroke();
  }
}

function bindMap() {
  $('#map').addEventListener('click', e => {
    if (!state.design) return;
    const cv = e.currentTarget, r = cv.getBoundingClientRect(), half = state.design.plan.half;
    const x = ((e.clientX - r.left) / r.width) * 2 * half - half, z = ((e.clientY - r.top) / r.height) * 2 * half - half;
    if (Math.hypot(x, z) < 0.4) return;
    state.options.azimuth = Math.round(((Math.atan2(z, x) * 180) / Math.PI + 360) % 360);
    redesign(true);
  });
  $('#auto-place').addEventListener('click', () => { state.options.azimuth = null; redesign(true); });
}

// ---------------------------------------------------------------- parts
function renderBom(d) {
  const b = d.bom;
  const rows = (items, fn) => `<table>${items.map(fn).join('')}</table>`;
  const maker = m => (m.startsWith('Other') ? `<small class="other">${esc(m)}</small>` : `<small>${esc(m)}</small>`);
  $('#bom').innerHTML = `
    <div class="bom-group"><h3>Lumber</h3><p>${esc(b.lumber_note)}</p>
      ${rows(b.lumber, l => `<tr><td class="qty">${l.qty}</td><td>${esc(l.item)}</td></tr>`)}</div>
    <div class="bom-group"><h3>Connectors</h3><p>Model numbers are a first pass. Check each against the current catalog.</p>
      ${rows(b.hardware, h => `<tr><td class="qty">${h.qty}</td><td>${esc(h.model)}<small>${esc(h.desc)}</small>${maker(h.maker)}</td></tr>`)}</div>
    <div class="bom-group"><h3>Fasteners</h3>
      ${rows(b.fasteners, h => `<tr><td class="qty">${h.qty}</td><td>${esc(h.desc)}${maker(h.maker)}</td></tr>`)}</div>
    ${b.other.length ? `<div class="bom-group"><h3>Concrete, siding and roofing</h3>
      ${rows(b.other, o => `<tr><td class="qty">${o.qty}</td><td>${esc(o.item)}${o.note ? `<small>${esc(o.note)}</small>` : ''}</td></tr>`)}</div>` : ''}
    <details><summary>Cut list, ${b.cut_list.reduce((s, c) => s + c.qty, 0)} pieces</summary>
      ${rows(b.cut_list, c => `<tr><td class="qty">${c.qty}</td><td>${esc(c.stock)} ${esc(c.use.toLowerCase())}<small>${inFrac(c.length_in)} in. (${ftIn(c.length_in * IN)})</small></td></tr>`)}</details>`;
}

function bomText(d) {
  const b = d.bom, out = [`Treehouse shopping list: ${state.scan?.name || ''}`, '', 'Lumber'];
  b.lumber.forEach(l => out.push(`  ${l.qty} x ${l.item}`));
  out.push('', 'Connectors');
  b.hardware.forEach(h => out.push(`  ${h.qty} x ${h.model} - ${h.desc}`));
  out.push('', 'Fasteners');
  b.fasteners.forEach(h => out.push(`  ${h.qty} x ${h.desc}`));
  if (b.other.length) { out.push('', 'Other'); b.other.forEach(o => out.push(`  ${o.qty} x ${o.item}`)); }
  out.push('', d.disclaimer);
  return out.join('\n');
}

// ----------------------------------------------------------------- tree
function renderTree(s) {
  const t = s.tree;
  const guess = t.scale.source !== 'circumference';
  $('#tree-facts').innerHTML = `
    <div><dt>Trunk diameter</dt><dd>${inches(t.trunk.dbh)}<small>${guess ? 'estimated' : 'from your tape measure'}</small></dd></div>
    <div><dt>Trunk circumference</dt><dd>${inches(t.trunk.circumference)}<small>at chest height</small></dd></div>
    <div><dt>First fork</dt><dd>${ftIn(t.fork.height)}<small>above the ground</small></dd></div>
    <div><dt>Scanned area</dt><dd>${ftIn(t.coverage.ground_radius)}<small>out from the trunk</small></dd></div>`;
  $('#limb-list').innerHTML = t.limbs.length
    ? t.limbs.map(l => `<li><b>Limb ${esc(l.id)}</b>, about ${inches(l.diameter)} thick, starts ${ftIn(l.start_height)} up</li>`).join('')
    : '<li class="none">No large limbs were traced in this scan.</li>';
  $('#scale-form').elements.circumference_in.value = s.circumference_in || '';
}

// ------------------------------------------------------------------- AR
async function openAR() {
  const slot = $('#ar-slot');
  if (!customElements.get('model-viewer')) {
    await import('/vendor/@google/model-viewer/dist/model-viewer.min.js');
  }
  slot.innerHTML = `<model-viewer src="/files/${state.scanId}/treehouse.glb?t=${Date.now()}" ar ar-modes="webxr scene-viewer quick-look"
      ar-scale="fixed" ar-placement="floor" camera-controls touch-action="pan-y" shadow-intensity="0.6"
      alt="3D model of the planned treehouse">
      <button slot="ar-button" class="ar-go">Open the camera</button>
    </model-viewer>`;
  $('#ar-dialog').showModal();
}

// ------------------------------------------------------------- bindings
function bindScanUI() {
  const chips = $('#layer-chips');
  chips.innerHTML = LAYERS.map(([k, label]) => `<button class="chip" data-layer="${k}" aria-pressed="true">${label}</button>`).join('');
  chips.addEventListener('click', e => {
    const b = e.target.closest('.chip');
    if (!b) return;
    const on = b.getAttribute('aria-pressed') !== 'true';
    b.setAttribute('aria-pressed', String(on));
    viewer.setLayer(b.dataset.layer, on);
  });
  $$('.tabs button').forEach(tab => tab.addEventListener('click', () => {
    showTab(tab.dataset.tab);
    history.replaceState(null, '', `#/scan/${state.scanId}/${tab.dataset.tab}`);
  }));
  $$('.seg').forEach(seg => seg.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b || !state.options) return;
    const key = seg.dataset.opt;
    let v = b.dataset.v;
    if (key === 'levels') v = Number(v);
    if (key === 'roof') v = v === 'true';
    state.options[key] = v;
    if (key === 'walls' && v === 'full' && !state.options.roof) {
      state.options.roof = true;
      toast('Enclosed walls need a roof, so a shed roof was added.');
    }
    if (key === 'roof' && v === false && state.options.walls === 'full') state.options.walls = 'half';
    redesign(key === 'levels');
  }));
  const step = dir => {
    if (!state.design) return;
    const cur = state.options.height_ft ?? Math.round((state.design.levels[0].height / FT) * 2) / 2;
    state.options.height_ft = Math.min(12, Math.max(3, cur + dir * 0.5));
    redesign();
  };
  $('#h-up').addEventListener('click', () => step(1));
  $('#h-down').addEventListener('click', () => step(-1));
  $('#h-auto').addEventListener('click', () => { state.options.height_ft = null; redesign(); });
  $('#back-btn').addEventListener('click', () => { location.hash = '#/'; });
  $('#ar-btn').addEventListener('click', () => { if (state.design) openAR(); else toast('The plan is not ready yet.'); });
  $('#ar-close').addEventListener('click', () => { $('#ar-dialog').close(); $('#ar-slot').innerHTML = ''; });
  $('#copy-bom').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(bomText(state.design)); toast('Shopping list copied.'); }
    catch { toast('Copying is blocked on this connection. Select the list and copy it by hand.'); }
  });
  $('#scale-form').addEventListener('submit', async e => {
    e.preventDefault();
    const v = parseFloat(e.target.elements.circumference_in.value);
    if (!v) { toast('Enter the circumference in inches.'); return; }
    showBusy({ message: 'Measuring the tree', progress: 0.9 });
    try {
      await api(`/api/scans/${state.scanId}/scale`, { method: 'POST', body: { circumference_in: v } });
      viewer.loadedScan = null;
      state.design = null;
      await refreshScan(true);
      toast('Scale set from your measurement.');
    } catch (err) {
      $('#busy').hidden = true;
      toast(err.message);
    }
  });
  $('#delete-scan').addEventListener('click', async () => {
    if (!confirm('Delete this scan and its plan? This cannot be undone.')) return;
    try { await api(`/api/scans/${state.scanId}`, { method: 'DELETE' }); location.hash = '#/'; }
    catch (err) { toast(err.message); }
  });
  bindMap();
}

function showTab(name) {
  if (!$(`#panel-${name}`)) name = 'plan';
  $$('.tabs button').forEach(t => t.setAttribute('aria-selected', String(t.dataset.tab === name)));
  $$('.panel').forEach(p => { p.hidden = p.id !== `panel-${name}`; });
}

function route() {
  const m = location.hash.match(/^#\/scan\/([a-z0-9-]+)(?:\/([a-z]+))?/);
  if (m) {
    showTab(m[2] || 'plan');
    if (state.scanId !== m[1]) openScan(m[1]);
  } else {
    clearTimeout(state.poll);
    state.scanId = null;
    $('#scan').hidden = true;
    $('#home').hidden = false;
    loadScans();
  }
}

bindUpload();
bindScanUI();
addEventListener('hashchange', route);
route();
