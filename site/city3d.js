// Close-up city in three.js, on top of a flat MapLibre map (a custom layer sharing its WebGL context).
// MapLibre draws only the flat map: ground, water, roads, labels. three.js draws every building and
// its shadows, so nothing is drawn twice and nothing fights for depth. The moon is an infinite light
// from the upper right; wherever its shadow falls, or a face looks away from it, the colour is 40%
// darker. Flat, two-tone, graphic: no shading gradients.
import * as THREE from "./vendor/three/three-dp.min.js";

function hash(n) {
  n = (n ^ 61) ^ (n >>> 16); n = Math.imul(n, 9); n ^= n >>> 4; n = Math.imul(n, 0x27d4eb2d); n ^= n >>> 15;
  return (n >>> 0) / 4294967296;
}

export function addCity3D(map, {
  source, beforeId, exaggerate = 2.25, moon = { az: 70, el: 35 }, shade = 0.6,
  roofs, street, strength, night = "#2a2140", litTop = 0.96, minZoom = 13, onReady,
} = {}) {
  let renderer, scene, camera, ground, sun, mesh = null, origin = null, built = "";
  const ROOFS = roofs.map((c) => new THREE.Color(c));
  const STREET = street.map((c) => new THREE.Color(c));
  const az = moon.az * Math.PI / 180, el = moon.el * Math.PI / 180;
  const moonDir = new THREE.Vector3(Math.sin(az) * Math.cos(el), Math.cos(az) * Math.cos(el), Math.sin(el));

  const toLocal = (lng, lat) => {
    const p = maplibregl.MercatorCoordinate.fromLngLat([lng, lat], 0);
    return [(p.x - origin.mc.x) / origin.s, -(p.y - origin.mc.y) / origin.s];
  };

  // Tile bounds in the local frame (x east, y north).
  function tileRect(x, y, z) {
    const n = 2 ** z;
    const lng = (i) => i / n * 360 - 180;
    const lat = (j) => Math.atan(Math.sinh(Math.PI * (1 - 2 * j / n))) * 180 / Math.PI;
    const [x0, y0] = toLocal(lng(x), lat(y + 1)), [x1, y1] = toLocal(lng(x + 1), lat(y));
    return { x0, y0, x1, y1 };
  }
  // Sutherland–Hodgman against the tile rectangle: each tile contributes only its own part of a
  // building, so pieces from neighbouring tiles meet edge to edge instead of overlapping.
  function clip(ring, r) {
    let pts = ring.slice(0, -1);
    const edges = [
      [(p) => p[0] >= r.x0, (a, b) => [r.x0, a[1] + (b[1] - a[1]) * (r.x0 - a[0]) / (b[0] - a[0])]],
      [(p) => p[0] <= r.x1, (a, b) => [r.x1, a[1] + (b[1] - a[1]) * (r.x1 - a[0]) / (b[0] - a[0])]],
      [(p) => p[1] >= r.y0, (a, b) => [a[0] + (b[0] - a[0]) * (r.y0 - a[1]) / (b[1] - a[1]), r.y0]],
      [(p) => p[1] <= r.y1, (a, b) => [a[0] + (b[0] - a[0]) * (r.y1 - a[1]) / (b[1] - a[1]), r.y1]],
    ];
    for (const [inside, cut] of edges) {
      if (!pts.length) break;
      const out = [];
      for (let i = 0; i < pts.length; i++) {
        const a = pts[i], b = pts[(i + 1) % pts.length];
        if (inside(b)) { if (!inside(a)) out.push(cut(a, b)); out.push(b); }
        else if (inside(a)) out.push(cut(a, b));
      }
      pts = out;
    }
    // drop repeated points, close the ring
    pts = pts.filter((p, i) => { const q = pts[(i + pts.length - 1) % pts.length]; return Math.abs(p[0] - q[0]) > 0.01 || Math.abs(p[1] - q[1]) > 0.01; });
    return pts.length >= 3 ? [...pts, pts[0]] : null;
  }
  const onEdge = (a, b, r) => (Math.abs(a[0] - b[0]) < 0.01 && (Math.abs(a[0] - r.x0) < 0.01 || Math.abs(a[0] - r.x1) < 0.01))
    || (Math.abs(a[1] - b[1]) < 0.01 && (Math.abs(a[1] - r.y0) < 0.01 || Math.abs(a[1] - r.y1) < 0.01));

  function build() {
    if (map.getZoom() < minZoom) return;
    let feats;
    try { feats = map.querySourceFeatures(source, { sourceLayer: "building" }); } catch (e) { return; }
    const c = map.getCenter();
    const sig = `${feats.length}|${c.lng.toFixed(3)}|${c.lat.toFixed(3)}`;
    if (sig === built) return;
    built = sig;
    const mc = maplibregl.MercatorCoordinate.fromLngLat([c.lng, c.lat], 0);
    origin = { mc, s: mc.meterInMercatorCoordinateUnits() };

    const pos = [], nrm = [], col = [], warm = [], hb = [];
    const seen = new Set();
    // Only the most detailed tiles: while tiles load, parents and children overlap.
    const zmax = Math.max(...feats.map((f) => f._z ?? 0));
    const rects = new Map();
    for (const f of feats) {
      if ((f._z ?? 0) !== zmax) continue;
      const tk = `${f._z}/${f._x}/${f._y}`;
      if (!rects.has(tk)) rects.set(tk, f._z != null ? tileRect(f._x, f._y, f._z) : null);
      const rect = rects.get(tk);
      const g = f.geometry;
      const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
      const p = f.properties || {};
      const h = (p.render_height ?? 6) * exaggerate, b = (p.render_min_height ?? 0) * exaggerate;
      if (h <= b) continue;
      const key = Math.floor((p.render_height ?? 6) * 37 + (typeof f.id === "number" ? f.id : 0));
      const roof = ROOFS[key % 997 % ROOFS.length];
      const w = STREET[(key % 997 + 2) % STREET.length];
      const st = strength[Math.floor(hash(key) * strength.length)];
      for (const rings of polys) {
        let local = rings.map((r) => r.map(([x, y]) => toLocal(x, y)));
        if (rect) local = local.map((r) => clip(r, rect));
        if (!local[0]) continue;
        local = [local[0], ...local.slice(1).filter(Boolean)];
        const outer = local[0];
        if (Math.hypot(outer[0][0], outer[0][1]) > 6000) continue;
        const k = outer.map((q) => q[0].toFixed(1) + "," + q[1].toFixed(1)).join(";");
        if (seen.has(k)) continue;
        seen.add(k);
        const v = (x, y, z, nx, ny, nz) => {
          pos.push(x, y, z); nrm.push(nx, ny, nz); col.push(roof.r, roof.g, roof.b);
          warm.push(w.r, w.g, w.b, st); hb.push(b, h);
        };
        for (const ring of local) {
          // Walls face outward whatever the ring's winding: work out which side is outside.
          let area = 0;
          for (let i = 0; i < ring.length - 1; i++) area += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1];
          const ccw = area > 0;
          const out = ring === outer ? ccw : !ccw;   // holes run the other way
          for (let i = 0; i < ring.length - 1; i++) {
            if (rect && onEdge(ring[i], ring[i + 1], rect)) continue;   // a tile seam, not a real wall
            let [x1, y1] = ring[i], [x2, y2] = ring[i + 1];
            if (!out) [x1, y1, x2, y2] = [x2, y2, x1, y1];
            const dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy) || 1;
            const nx = dy / len, ny = -dx / len;
            v(x1, y1, b, nx, ny, 0); v(x2, y2, b, nx, ny, 0); v(x2, y2, h, nx, ny, 0);
            v(x1, y1, b, nx, ny, 0); v(x2, y2, h, nx, ny, 0); v(x1, y1, h, nx, ny, 0);
          }
        }
        const contour = outer.slice(0, -1).map(([x, y]) => new THREE.Vector2(x, y));
        const holes = local.slice(1).map((r) => r.slice(0, -1).map(([x, y]) => new THREE.Vector2(x, y)));
        const all = contour.concat(...holes);
        for (const [a, bb, cc] of THREE.ShapeUtils.triangulateShape(contour, holes)) {
          const A = all[a], B = all[bb], C = all[cc];
          const up = (B.x - A.x) * (C.y - A.y) - (B.y - A.y) * (C.x - A.x) > 0;   // roof faces up
          for (const q of up ? [A, B, C] : [A, C, B]) v(q.x, q.y, h, 0, 0, 1);
        }
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute("normal", new THREE.Float32BufferAttribute(nrm, 3));
    geo.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
    geo.setAttribute("aWarm", new THREE.Float32BufferAttribute(warm, 4));
    geo.setAttribute("aHB", new THREE.Float32BufferAttribute(hb, 2));
    if (mesh) { mesh.geometry.dispose(); mesh.geometry = geo; }
    else {
      const mat = new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide });   // the map matrix mirrors winding
      mat.onBeforeCompile = (sh) => {
        sh.uniforms.uNight = { value: new THREE.Color(night) };
        sh.uniforms.uMoon = { value: moonDir };
        sh.uniforms.uShade = { value: shade };
        sh.uniforms.uLitTop = { value: litTop };
        sh.vertexShader = sh.vertexShader
          .replace("#include <common>", "#include <common>\nattribute vec4 aWarm;\nattribute vec2 aHB;\nvarying vec4 vWarm;\nvarying vec2 vHB;\nvarying vec3 vN;\nvarying float vZ;")
          .replace("#include <begin_vertex>", "#include <begin_vertex>\nvWarm = aWarm; vHB = aHB; vN = normal; vZ = position.z;");
        sh.fragmentShader = sh.fragmentShader
          .replace("#include <common>", "#include <common>\nuniform vec3 uNight;\nuniform vec3 uMoon;\nuniform float uShade;\nuniform float uLitTop;\nvarying vec4 vWarm;\nvarying vec2 vHB;\nvarying vec3 vN;\nvarying float vZ;")
          .replace("#include <shadowmap_pars_fragment>", "#include <shadowmap_pars_fragment>\n#include <shadowmask_pars_fragment>")
          .replace("#include <opaque_fragment>", `
            vec3 base = diffuseColor.rgb;                      // roof: its own blue
            if (vN.z < 0.5) {                                  // wall: street light fading upward
              float f = clamp((vZ - vHB.x) / max((vHB.y - vHB.x) * uLitTop, 0.01), 0.0, 1.0);
              float fall = 0.25 + 0.75 * pow(1.0 - f, 1.3);
              base = pow(mix(pow(uNight, vec3(1.0 / 2.2)), pow(vWarm.rgb, vec3(1.0 / 2.2)), fall * vWarm.a), vec3(2.2));   // mix as MapLibre does, in sRGB
            }
            float facing = step(0.0, dot(normalize(vN), uMoon));
            float lit = facing > 0.0 ? getShadowMask() : 0.0;
            outgoingLight = base * mix(uShade, 1.0, lit);
            #include <opaque_fragment>`);
      };
      mesh = new THREE.Mesh(geo, mat);
      mesh.castShadow = mesh.receiveShadow = true;
      mesh.frustumCulled = false;
      scene.add(mesh);
      if (onReady) onReady();
    }
    map.triggerRepaint();
  }

  const layer = {
    id: "dp-city3d", type: "custom", renderingMode: "3d",
    onAdd(m, gl) {
      camera = new THREE.Camera();
      scene = new THREE.Scene();
      sun = new THREE.DirectionalLight("#ffffff", 1);
      sun.castShadow = true;
      sun.shadow.mapSize.set(4096, 4096);
      sun.shadow.bias = -0.0006;
      sun.shadow.normalBias = 0.4;
      scene.add(sun, sun.target);
      // The flat map: 40% darker where a building's shadow falls.
      ground = new THREE.Mesh(new THREE.PlaneGeometry(30000, 30000),
        new THREE.ShadowMaterial({ color: "#000000", opacity: 1 - shade, depthWrite: false }));
      ground.receiveShadow = true;
      scene.add(ground);
      renderer = new THREE.WebGLRenderer({ canvas: m.getCanvas(), context: gl, antialias: true });
      renderer.autoClear = false;
      renderer.shadowMap.enabled = true;
      renderer.shadowMap.type = THREE.BasicShadowMap;   // hard edges: infinite light
      build();
      map.on("idle", build);
    },
    render(gl, args) {
      if (!mesh || !origin) return;
      const z = map.getZoom();
      mesh.visible = ground.visible = z >= minZoom;
      if (!mesh.visible) return;
      const c = map.getCenter();
      const [cx, cy] = toLocal(c.lng, c.lat);
      const span = Math.min(6000, 40075016 * Math.cos(c.lat * Math.PI / 180) / 2 ** (z + 9) * map.getCanvas().clientWidth * 0.8);
      sun.target.position.set(cx, cy, 0);
      sun.position.set(cx + moonDir.x * 3000, cy + moonDir.y * 3000, moonDir.z * 3000);
      const sc = sun.shadow.camera;
      sc.left = sc.bottom = -span; sc.right = sc.top = span; sc.near = 10; sc.far = 8000;
      sc.updateProjectionMatrix();
      sun.target.updateMatrixWorld();
      ground.position.set(cx, cy, -0.05);
      ground.updateMatrixWorld();

      const mm = args.defaultProjectionData ? args.defaultProjectionData.mainMatrix : args.modelViewProjectionMatrix;
      const model = new THREE.Matrix4().makeTranslation(origin.mc.x, origin.mc.y, 0)
        .scale(new THREE.Vector3(origin.s, -origin.s, origin.s));
      camera.projectionMatrix = new THREE.Matrix4().fromArray(mm).multiply(model);
      camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
      renderer.resetState();
      renderer.render(scene, camera);
    },
  };
  map.addLayer(layer, beforeId);
  return layer;
}
