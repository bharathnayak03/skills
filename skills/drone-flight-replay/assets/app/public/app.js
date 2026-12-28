import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';

const $ = id => document.getElementById(id);
const V = (...a) => new THREE.Vector3(...a);
const getJSON = async u => { const r = await fetch(u); if (!r.ok) throw Error(`${u}: ${r.status}`); return r.json(); };

let city, flights;
try { [city, flights] = await Promise.all([getJSON('data/city.json'), getJSON('data/flights.json')]); }
catch (e) { $('loading').textContent = `Couldn't load the flight data (${e.message})`; throw e; }

const renderer = new THREE.WebGLRenderer({ canvas: $('gl'), antialias: true, logarithmicDepthBuffer: false });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(50, 1, 2, 12000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true; controls.maxPolarAngle = 1.54; controls.minDistance = 15; controls.maxDistance = 4000;

// ---------- looks: chosen per clip in replay.json ("look"), sun direction computed from time and place
const LOOK = {
  golden: { fog: 0xc79a86, top: 0x8f9dbd, hor: 0xf2a468, sun: 0xffa25c, sunI: 2.6, hemi: 1.5, disc: 1 },
  day: { fog: 0xbccbd8, top: 0x4f86c6, hor: 0xc9dcea, sun: 0xfff1da, sunI: 2.6, hemi: 1.8, disc: 1 },
  overcast: { fog: 0xb4bcc4, top: 0x8c99a6, hor: 0xcdd2d6, sun: 0xffffff, sunI: 1.1, hemi: 2.3, disc: 0 },
  night: { fog: 0x1d2333, top: 0x0b0f1c, hor: 0x2a3146, sun: 0x9fb4e0, sunI: .5, hemi: .8, disc: 0 },
};
const sun = new THREE.DirectionalLight(); const hemi = new THREE.HemisphereLight(0xdfe6ff, 0x6b4f45, 1);
scene.add(sun, hemi); scene.fog = new THREE.Fog(0, 700, 5200);

// ---------- video projector: a virtual camera at the drone that throws the footage onto the city
const vid = $('vid');
const vtex = new THREE.VideoTexture(vid); vtex.colorSpace = THREE.NoColorSpace; vtex.generateMipmaps = false;
const projector = new THREE.PerspectiveCamera(50, 1, 0.5, 9000);
const depthRT = new THREE.WebGLRenderTarget(1280, 1280, { type: THREE.FloatType, format: THREE.RedFormat, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
const P = { uVid: { value: vtex }, uDepth: { value: depthRT.texture }, uPM: { value: new THREE.Matrix4() }, uPV: { value: new THREE.Matrix4() }, uMix: { value: 0 }, uSkyMix: { value: 0 } };
const PROJ_GLSL = `
uniform sampler2D uVid,uDepth; uniform mat4 uPM,uPV; uniform float uMix,uSkyMix;
vec3 toLin(vec3 c){return mix(c/12.92,pow((c+.055)/1.055,vec3(2.4)),step(.04045,c));}
vec4 projected(vec3 w,bool sky){
  vec4 v=uPV*vec4(w,1.),c=uPM*v; if(c.w<=0.)return vec4(0.);
  vec2 n=c.xy/c.w; if(max(abs(n.x),abs(n.y))>=1.)return vec4(0.);
  vec2 uv=n*.5+.5; float a=sky?uSkyMix:uMix;
  if(!sky){float d=texture2D(uDepth,uv).r; if(-v.z>d*1.012+1.5)return vec4(0.);}
  return vec4(toLin(texture2D(uVid,uv).rgb),a);
}`;
const depthMat = new THREE.ShaderMaterial({
  vertexShader: 'varying float d;void main(){vec4 v=modelViewMatrix*vec4(position,1.);d=-v.z;gl_Position=projectionMatrix*v;}',
  fragmentShader: 'varying float d;void main(){gl_FragColor=vec4(d,0.,0.,1.);}', side: THREE.DoubleSide,
});
function receiveVideo(mat, walls) {
  mat.onBeforeCompile = s => {
    Object.assign(s.uniforms, P);
    s.vertexShader = s.vertexShader.replace('#include <common>', `#include <common>
      varying vec3 vW; ${walls ? 'attribute float aBase; varying float vB; varying float vUp;' : ''}`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
      vW=(modelMatrix*vec4(position,1.)).xyz; ${walls ? 'vB=position.y-aBase; vUp=normal.y;' : ''}`);
    s.fragmentShader = s.fragmentShader.replace('#include <common>', `#include <common>
      varying vec3 vW; ${walls ? 'varying float vB; varying float vUp;' : ''} ${PROJ_GLSL}`)
      .replace('#include <opaque_fragment>', `${walls ? `
        float fw=fwidth(vB); float band=smoothstep(.34,.4,abs(fract(vB/3.1)-.5));
        if(vUp<.5) outgoingLight*=mix(1.,mix(.72,1.,band),clamp(1.-fw*.9,0.,1.));` : ''}
        #include <opaque_fragment>`)
      // after fog, so footage keeps its own haze
      .replace('#include <fog_fragment>', `#include <fog_fragment>
        vec4 pv=projected(vW,false); vec3 lin=pv.rgb; gl_FragColor.rgb=mix(gl_FragColor.rgb,${'linearToOutputTexel(vec4(lin,1.)).rgb'},pv.a);`);
  };
  return mat;
}

// ---------- terrain
const T = city.terrain;
function groundAt(x, z) {
  const u = THREE.MathUtils.clamp((x - T.x0) / (T.x1 - T.x0) * T.nx, 0, T.nx - 1e-3), v = THREE.MathUtils.clamp((z - T.z0) / (T.z1 - T.z0) * T.ny, 0, T.ny - 1e-3);
  const i = u | 0, j = v | 0, a = u - i, b = v - j, w = T.nx + 1, h = T.h;
  return (h[j * w + i] * (1 - a) + h[j * w + i + 1] * a) * (1 - b) + (h[(j + 1) * w + i] * (1 - a) + h[(j + 1) * w + i + 1] * a) * b;
}
function paintGround() {
  const W = Math.min(6144, renderer.capabilities.maxTextureSize), c = document.createElement('canvas'); c.width = c.height = W;
  const g = c.getContext('2d'); g.fillStyle = '#8d8074'; g.fillRect(0, 0, W, W);
  const sx = W / (T.x1 - T.x0), sz = W / (T.z1 - T.z0);
  const path = r => { g.beginPath(); for (let i = 0; i < r.length; i += 2) g[i ? 'lineTo' : 'moveTo']((r[i] - T.x0) * sx, (r[i + 1] - T.z0) * sz); };
  for (const [k, r] of city.green) { path(r); g.fillStyle = k === 'pitch' || k === 'playground' || k === 'recreation_ground' ? '#a8694a' : '#5c7049'; g.fill(); }
  for (const r of city.water) { path(r); g.fillStyle = '#5f7f93'; g.fill(); }
  g.lineJoin = g.lineCap = 'round';
  for (const [w, r] of [...city.roads].sort((a, b) => a[0] - b[0])) { path(r); g.lineWidth = Math.max(2, w * sx); g.strokeStyle = w > 8 ? '#57545a' : '#6d6866'; g.stroke(); }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
}
const solid = new THREE.Group(); scene.add(solid);
{
  const g = new THREE.PlaneGeometry(1, 1, T.nx, T.ny), p = g.attributes.position;
  for (let i = 0; i < p.count; i++) p.setXYZ(i, T.x0 + (T.x1 - T.x0) * (p.getX(i) + .5), T.h[i], T.z0 + (T.z1 - T.z0) * (.5 - p.getY(i)));
  g.computeVertexNormals();
  const m = new THREE.Mesh(g, receiveVideo(new THREE.MeshLambertMaterial({ map: paintGround() }), false)); m.frustumCulled = false; solid.add(m);
}

// ---------- buildings, one merged mesh per map cell so off-screen ones are skipped
{
  const PAL = ['#d9d0c3', '#cfc6bb', '#e2dbd0', '#c8b9a6', '#bfc3c4', '#d8c3a5', '#c9a78f', '#b9c4b4', '#d6b9ae'].map(c => new THREE.Color(c));
  const ROOF = new THREE.Color('#a59b90'), cells = new Map();
  city.buildings.forEach((b, n) => { const k = `${Math.floor(b[2][0] / 700)},${Math.floor(b[2][1] / 700)}`; (cells.get(k) ?? cells.set(k, []).get(k)).push([b, n]); });
  const mat = receiveVideo(new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide }), true);
  for (const list of cells.values()) {
    const pos = [], nor = [], col = [], base = [];
    const put = (x, y, z, nx, ny, nz, c, b) => { pos.push(x, y, z); nor.push(nx, ny, nz); col.push(c.r, c.g, c.b); base.push(b); };
    for (const [[h, e, r], n] of list) {
      const pts = []; for (let i = 0; i < r.length; i += 2) pts.push(new THREE.Vector2(r[i], r[i + 1]));
      if (THREE.ShapeUtils.isClockWise(pts)) pts.reverse();
      const c = PAL[n * 7919 % PAL.length], y0 = e - 2, y1 = e + h;
      for (let i = 0; i < pts.length; i++) {
        const a = pts[i], b = pts[(i + 1) % pts.length], dx = b.x - a.x, dz = b.y - a.y, l = Math.hypot(dx, dz) || 1, nx = dz / l, nz = -dx / l;
        for (const [q, y] of [[a, y0], [b, y1], [b, y0], [a, y0], [a, y1], [b, y1]]) put(q.x, y, q.y, nx, 0, nz, c, e);
      }
      for (const f of THREE.ShapeUtils.triangulateShape(pts, [])) for (const i of [f[0], f[2], f[1]]) put(pts[i].x, y1, pts[i].y, 0, 1, 0, ROOF, e);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3)); g.setAttribute('aBase', new THREE.Float32BufferAttribute(base, 1));
    solid.add(new THREE.Mesh(g, mat));
  }
}

// ---------- sky (also receives footage in drone's-eye view)
const sky = new THREE.Mesh(new THREE.SphereGeometry(9000, 48, 32), new THREE.ShaderMaterial({
  side: THREE.BackSide, depthWrite: false, fog: false,
  uniforms: { ...P, top: { value: new THREE.Color() }, hor: { value: new THREE.Color() }, fogc: { value: new THREE.Color() }, sunD: { value: V() }, sunC: { value: new THREE.Color() } },
  vertexShader: 'varying vec3 vW,vD;void main(){vD=position;vW=(modelMatrix*vec4(position,1.)).xyz;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
  fragmentShader: `varying vec3 vW,vD;uniform vec3 top,hor,fogc,sunD,sunC;${PROJ_GLSL}
    void main(){vec3 d=normalize(vD);float s=max(dot(d,sunD),0.);
    float w=smoothstep(-.5,.9,dot(normalize(d.xz),normalize(sunD.xz)));vec3 hz=mix(mix(top,fogc,.35),hor,w);vec3 c=mix(fogc,hz,smoothstep(-.01,.06,d.y));c=mix(c,top,smoothstep(.05,.5,d.y));c+=sunC*(pow(s,24.)*.25+smoothstep(.99985,.9999,s));
    vec4 p=projected(vW,true);gl_FragColor=vec4(mix(c,p.rgb,p.a),1.);
    #include <colorspace_fragment>
    }`,
}));
sky.renderOrder = -1; sky.frustumCulled = false; scene.add(sky);

// ---------- paths
const ramp = [new THREE.Color('#58c4ff'), new THREE.Color('#ffe08a'), new THREE.Color('#ff6a3d')];
const altColor = f => f < .5 ? ramp[0].clone().lerp(ramp[1], f * 2) : ramp[1].clone().lerp(ramp[2], f * 2 - 1);
const maxAlt = Math.max(10, ...flights.map(f => f.stats.alt));
flights.forEach(F => {
  F.dur = (F.s.length - 1) * F.dt;
  const pos = [], col = [], cur = [];
  F.s.forEach(s => { const y = s[1] + F.ground, c = altColor(THREE.MathUtils.clamp(s[1] / maxAlt, 0, 1)); pos.push(s[0], y, s[2]); col.push(c.r, c.g, c.b); });
  const mk = (o, w) => { const g = new LineGeometry(); g.setPositions(pos); g.setColors(col); const l = new Line2(g, new LineMaterial({ vertexColors: true, linewidth: w, transparent: true, opacity: o, fog: false })); l.frustumCulled = false; scene.add(l); return l; };
  F.ghost = mk(.35, 2); F.trail = mk(1, 5);
  for (let i = 0; i < F.s.length - 1; i++) { const a = F.s[i], b = F.s[i + 1], ya = a[1] + F.ground, yb = b[1] + F.ground, ga = groundAt(a[0], a[2]), gb = groundAt(b[0], b[2]); cur.push(a[0], ga, a[2], b[0], yb, b[2], b[0], gb, b[2], a[0], ga, a[2], a[0], ya, a[2], b[0], yb, b[2]); }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(cur, 3));
  F.curtain = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: 0xffc98a, transparent: true, opacity: .13, side: THREE.DoubleSide, depthWrite: false, fog: false })); F.curtain.frustumCulled = false; scene.add(F.curtain);
});

// ---------- drone + view cone
const drone = new THREE.Group(); const rotors = [];
{
  const body = new THREE.MeshLambertMaterial({ color: 0xf2f2f0 }), dark = new THREE.MeshLambertMaterial({ color: 0x33343a }), blur = new THREE.MeshBasicMaterial({ color: 0x222228, transparent: true, opacity: .35, side: THREE.DoubleSide });
  const add = (g, m, x, y, z) => { const o = new THREE.Mesh(g, m); o.position.set(x, y, z); drone.add(o); return o; };
  add(new THREE.BoxGeometry(.5, .28, 1.1), body, 0, 0, 0); add(new THREE.SphereGeometry(.17, 16, 12), dark, 0, -.02, -.6);
  for (const x of [-.62, .62]) for (const z of [-.5, .5]) {
    add(new THREE.TorusGeometry(.43, .045, 8, 32), dark, x, .05, z).rotation.x = Math.PI / 2;
    const r = add(new THREE.PlaneGeometry(.8, .1), blur, x, .07, z); r.rotation.x = -Math.PI / 2; rotors.push(r);
  }
  scene.add(drone);
}
const cone = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0xffd9a8, transparent: true, opacity: .8, fog: false })); cone.frustumCulled = false; scene.add(cone);

// ---------- state
let cur = 0, view = 'orbit', tNow = 0, F = flights[0], pendingSeek = null, chasePos = null, lastDrone = V(), wantPlay = false;
const S = { p: V(), f: V(), u: V(), spd: 0, vs: 0, alt: 0, raw: null };
function sample(t) {
  const k = THREE.MathUtils.clamp(t / F.dt, 0, F.s.length - 1.001), i = k | 0, a = k - i, A = F.s[i], B = F.s[i + 1], L = n => A[n] + (B[n] - A[n]) * a;
  S.alt = L(1); S.p.set(L(0), S.alt + F.ground, L(2)); S.f.set(L(3), L(4), L(5)).normalize(); S.u.set(L(6), L(7), L(8)).normalize(); S.spd = L(9); S.vs = L(10); S.raw = A; S.k = k;
}
const fmt = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
flights.forEach((f, i) => { const b = document.createElement('button'); b.textContent = f.label; b.onclick = () => load(i, true); $('clips').append(b); });

function load(i, play, keepCamera) {
  cur = i; F = flights[i]; tNow = 0; wantPlay = play; chasePos = null;
  vid.src = `media/${F.video}`; vid.classList.toggle('tall', F.h > F.w); vid.playbackRate = vid.defaultPlaybackRate = +$('rate').value;
  if (play) vid.play().catch(() => {});
  projector.fov = F.vfov; projector.aspect = F.w / F.h; projector.updateProjectionMatrix();
  depthRT.setSize(F.w, F.h);
  [...$('clips').children].forEach((b, j) => b.setAttribute('aria-pressed', j === i));
  flights.forEach((f, j) => { const on = f.flight === F.flight; f.ghost.visible = f.curtain.visible = on; f.trail.visible = j === i; });
  const d = F.start && new Date(F.start.replace(' ', 'T'));
  $('when').textContent = (d ? `${d.toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}, ${d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}. ` : '') + `Peak ${F.stats.alt} m, top speed ${(F.stats.speed * 3.6).toFixed(0)} km/h, ${F.stats.dist} m travelled.`;
  const L = LOOK[F.look] ?? LOOK.day, a = F.sun[0] * Math.PI / 180, e = Math.max(7, F.sun[1]) * Math.PI / 180, dir = V(Math.sin(a) * Math.cos(e), Math.sin(e), -Math.cos(a) * Math.cos(e));
  sun.color.set(L.sun); sun.intensity = L.sunI; sun.position.copy(dir).multiplyScalar(1000); hemi.intensity = L.hemi; scene.fog.color.set(L.fog);
  const u = sky.material.uniforms; u.top.value.set(L.top); u.hor.value.set(L.hor); u.fogc.value.set(L.fog); u.sunC.value.set(L.disc ? L.sun : 0);
  const el = F.sun[1] * Math.PI / 180; u.sunD.value.set(Math.sin(a) * Math.cos(el), Math.sin(el), -Math.cos(a) * Math.cos(el));
  sample(0); lastDrone.copy(S.p); if (!keepCamera) frameOrbit(); drawProfile();
}
function frameOrbit() {
  if (view !== 'orbit' && view !== 'map') return;
  const box = new THREE.Box3(); F.s.forEach(s => box.expandByPoint(V(s[0], s[1] + F.ground, s[2]))); box.expandByPoint(S.p);
  const c = box.getCenter(V()), r = Math.max(110, box.getSize(V()).length() * .75);
  controls.target.copy(c);
  const m = F.s[F.s.length / 10 | 0], back = V(-m[3], 0, -m[5]).normalize();
  if (view === 'map') camera.position.set(c.x, c.y + r * 4, c.z + 1);
  else camera.position.copy(c).addScaledVector(back, r * 1.7).add(V(-back.z * r * .9, r * .75, back.x * r * .9));
  controls.update();
}
function setView(v) {
  view = v; document.body.classList.toggle('eye', v === 'eye'); [...$('views').children].forEach(b => b.setAttribute('aria-pressed', b.dataset.v === v));
  controls.enabled = v === 'orbit' || v === 'map'; camera.up.set(0, 1, 0); chasePos = null; lastDrone.copy(S.p); frameOrbit();
}
$('views').onclick = e => e.target.dataset.v && setView(e.target.dataset.v);
$('rate').onchange = e => vid.playbackRate = vid.defaultPlaybackRate = +e.target.value;
const toggle = () => { wantPlay = vid.paused; vid.paused ? vid.play().catch(() => {}) : vid.pause(); };
$('play').onclick = toggle;
vid.onplay = vid.onpause = () => { $('play').textContent = vid.paused ? '▶' : '❚❚'; $('play').setAttribute('aria-label', vid.paused ? 'Play' : 'Pause'); };
vid.onended = () => { if (flights[cur + 1]?.flight === F.flight) load(cur + 1, true, true); };
vid.onerror = () => { $('note').hidden = false; $('note').textContent = 'The video for this clip could not be loaded.'; };
// while a seek is in flight, remember only the newest target
function seek(t) { t = THREE.MathUtils.clamp(t, 0, F.dur - .05); if (vid.seeking || vid.readyState < 1) pendingSeek = t; else vid.currentTime = t; }
vid.onseeked = vid.onloadedmetadata = () => { if (pendingSeek !== null) { const t = pendingSeek; pendingSeek = null; vid.currentTime = t; } };
$('seek').oninput = e => seek(e.target.value * F.dur);
addEventListener('keydown', e => {
  if (/SELECT|INPUT/.test(e.target.tagName) && e.code !== 'Space') return;
  if (e.code === 'Space') { if (e.target.tagName === 'BUTTON') return; e.preventDefault(); toggle(); }
  else if (e.code === 'ArrowRight') seek(vid.currentTime + 5); else if (e.code === 'ArrowLeft') seek(vid.currentTime - 5);
  else if ('1234'.includes(e.key)) setView(['orbit', 'chase', 'eye', 'map'][e.key - 1]);
});
// the exact timestamp of the frame on screen keeps footage and pose locked together
let shown = 0; if (vid.requestVideoFrameCallback) { const cb = (_, m) => { shown = m.mediaTime; vid.requestVideoFrameCallback(cb); }; vid.requestVideoFrameCallback(cb); }

let profImg = null;
function drawProfile() {
  const c = $('prof'), r = devicePixelRatio, w = c.width = c.clientWidth * r, h = c.height = c.clientHeight * r, g = c.getContext('2d', { willReadFrequently: true }); if (!w) return;
  const lo = -2, hi = maxAlt * 1.05, y = a => h - (a - lo) / (hi - lo) * h, n = F.s.length;
  g.beginPath(); g.moveTo(0, h); F.s.forEach((s, i) => g.lineTo(i / (n - 1) * w, y(s[1]))); g.lineTo(w, h); g.closePath();
  const gr = g.createLinearGradient(0, h, 0, 0); gr.addColorStop(0, '#58c4ff'); gr.addColorStop(.5, '#ffe08a'); gr.addColorStop(1, '#ff6a3d'); g.fillStyle = gr; g.fill();
  profImg = g.getImageData(0, 0, w, h);
}
function drawHead() {
  const c = $('prof'), g = c.getContext('2d'); if (!profImg) return; const x = tNow / F.dur * c.width;
  g.putImageData(profImg, 0, 0); g.save(); g.globalCompositeOperation = 'destination-out'; g.fillStyle = '#000a'; g.fillRect(x, 0, c.width, c.height); g.restore(); g.fillStyle = '#fff'; g.fillRect(x - devicePixelRatio, 0, 2 * devicePixelRatio, c.height);
}
function resize() { renderer.setSize(innerWidth, innerHeight, false); camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); drawProfile(); }
addEventListener('resize', resize);

const CARD = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'], m4 = new THREE.Matrix4();
let last = performance.now(), hudAt = 0;
function tick(now) {
  const dt = Math.min(.1, (now - last) / 1000); last = now;
  tNow = vid.readyState >= 2 ? (vid.requestVideoFrameCallback && Math.abs(shown - vid.currentTime) < .3 ? shown : vid.currentTime) : tNow;
  sample(tNow);
  // projector
  projector.position.copy(S.p); m4.lookAt(S.p, S.p.clone().add(S.f), S.u); projector.quaternion.setFromRotationMatrix(m4); projector.updateMatrixWorld();
  P.uPV.value.copy(projector.matrixWorldInverse); P.uPM.value.copy(projector.projectionMatrix);
  const mix = vid.readyState >= 2 ? +$('proj').value : 0, eye = view === 'eye'; P.uMix.value = mix; P.uSkyMix.value = eye ? mix : 0;
  // drone
  drone.position.copy(S.p); drone.quaternion.copy(projector.quaternion); rotors.forEach((r, i) => r.rotation.z += dt * (i % 2 ? 23 : -23) * (S.alt > .3 ? 1 : 0));
  drone.visible = cone.visible = !eye;
  // camera
  if (eye) {
    camera.position.copy(S.p); camera.quaternion.copy(projector.quaternion);
    const f = Math.max(F.vfov * 1.12, 58); if (camera.fov !== f) { camera.fov = f; camera.updateProjectionMatrix(); }
  } else {
    if (camera.fov !== 50) { camera.fov = 50; camera.updateProjectionMatrix(); }
    if (view === 'chase') {
      const flat = V(S.f.x, 0, S.f.z); if (flat.lengthSq() < .01) flat.set(0, 0, -1); flat.normalize();
      const want = S.p.clone().addScaledVector(flat, -26).add(V(0, 9, 0)); want.y = Math.max(want.y, groundAt(want.x, want.z) + 4);
      if (!chasePos || chasePos.distanceTo(want) > 150) chasePos = want.clone(); chasePos.lerp(want, 1 - Math.exp(-dt * 2.5));
      camera.position.copy(chasePos); camera.lookAt(S.p.clone().addScaledVector(flat, 14));
    } else {
      if (view === 'orbit') { const d = S.p.clone().sub(lastDrone).multiplyScalar(.6); if (d.length() < 20) { camera.position.add(d); controls.target.add(d); } }
      controls.update();
    }
    const d = camera.position.distanceTo(S.p); drone.scale.setScalar(Math.max(.6, d * .022));
    const fd = Math.min(60, d * .22), hh = Math.tan(F.vfov * Math.PI / 360) * fd, w = hh * projector.aspect, q = [[-w, hh], [w, hh], [w, -hh], [-w, -hh]].map(([x, y]) => projector.localToWorld(V(x, y, -fd)));
    cone.geometry.setFromPoints([S.p, q[0], S.p, q[1], S.p, q[2], S.p, q[3], q[0], q[1], q[1], q[2], q[2], q[3], q[3], q[0]]);
  }
  lastDrone.copy(S.p);
  F.trail.geometry.instanceCount = Math.max(1, Math.floor(S.k)); flights.forEach((f, j) => { if (eye) f.ghost.visible = f.curtain.visible = f.trail.visible = false; else { const on = f.flight === F.flight; f.ghost.visible = f.curtain.visible = on; f.trail.visible = j === cur; } });
  sky.position.copy(camera.position);
  // depth from the drone, so footage doesn't leak through buildings
  if (mix > 0) {
    const vis = scene.children.map(o => o.visible); scene.children.forEach(o => { o.visible = o === solid; });
    const bg = renderer.getClearColor(new THREE.Color()).clone(); scene.overrideMaterial = depthMat; renderer.setRenderTarget(depthRT); renderer.setClearColor(new THREE.Color(1e6, 0, 0), 1);
    renderer.clear(); renderer.render(scene, projector); renderer.setRenderTarget(null); scene.overrideMaterial = null; renderer.setClearColor(bg, 1); scene.children.forEach((o, i) => { o.visible = vis[i]; });
  }
  renderer.render(scene, camera);
  if (now - hudAt > 90) {
    hudAt = now; const az = (Math.atan2(S.f.x, -S.f.z) * 180 / Math.PI + 360) % 360, h0 = F.s[0];
    $('alt').textContent = S.alt.toFixed(1); $('spd').textContent = (S.spd * 3.6).toFixed(0); $('vs').textContent = (Math.abs(S.vs) < .05 ? 0 : S.vs).toFixed(1); $('hdg').textContent = `${Math.round(az) % 360}°`; $('card').textContent = `facing ${CARD[Math.round(az / 45) % 8]}`;
    $('home').textContent = Math.hypot(S.p.x - h0[0], S.p.z - h0[2]).toFixed(0); $('expo').textContent = `ISO ${S.raw[11]}, ${S.raw[12]} s, ${S.raw[13]} K`;
    const nofix = tNow < F.fix; if (!vid.error) { $('note').hidden = !nofix; if (nofix) $('note').textContent = 'No GPS lock yet. Position held at the first fix.'; }
    $('time').textContent = `${fmt(tNow)} / ${fmt(F.dur)}`; if (document.activeElement !== $('seek') || !vid.paused) $('seek').value = tNow / F.dur; drawHead();
  }
  requestAnimationFrame(tick);
}
resize(); setView('orbit'); load(0, false); $('loading').remove(); requestAnimationFrame(tick);
window.__replay = { tick, scene, renderer, camera, controls, seek, load, setView, get t() { return tNow; }, S };
