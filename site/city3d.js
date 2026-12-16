// Buildings drawn by three.js inside the MapLibre map (a custom layer in the same WebGL context).
// MapLibre keeps the tiles, panning and labels; three.js adds what MapLibre can't: real moon shadows
// from a shadow map, and street light that rises up the walls as a smooth gradient.
import * as THREE from "./vendor/three/three-dp.min.js";

const STREET = ["#ffb347", "#ff9a3c", "#ffd27a", "#ff8550", "#ffc061", "#f7a35c", "#ffe09a"];
const ROOFS = ["#4a5cc0", "#5a66cc", "#4262b8", "#6258c4", "#4c6ad0", "#6a5ab8", "#4456aa", "#7a6cc8"];
const STRENGTH = [0, 0.5, 0.75, 1, 0.65, 0.9];   // 0: a dark building

function hash(n) {
  n = (n ^ 61) ^ (n >>> 16); n = Math.imul(n, 9); n ^= n >>> 4; n = Math.imul(n, 0x27d4eb2d); n ^= n >>> 15;
  return (n >>> 0) / 4294967296;
}

// shadowOnly: draw nothing but the moon's shadows, on top of MapLibre's own extruded buildings (same
// footprints and heights), so the map keeps its look and gains real cast shadows on roofs and walls.
export function addCity3D(map, { source, beforeId, exaggerate = 3, moon = { az: 70, el: 40 }, onReady, shadowOnly = false,
                                 shadowColor = "#03061a", shadowOpacity = 0.65, minZoom = 13.5 } = {}) {
  let renderer, scene, camera, ground, sun, mesh = null, lines = null, walls = null, origin = null, built = "";
  const tmp = new THREE.Matrix4();

  // Local frame around `origin`: x east, y north, z up, in metres.
  function frame(lng, lat) {
    const mc = maplibregl.MercatorCoordinate.fromLngLat([lng, lat], 0);
    return { mc, s: mc.meterInMercatorCoordinateUnits() };
  }
  function toLocal(lng, lat) {
    const p = maplibregl.MercatorCoordinate.fromLngLat([lng, lat], 0);
    return [(p.x - origin.mc.x) / origin.s, -(p.y - origin.mc.y) / origin.s];
  }

  function build() {
    if (map.getZoom() < minZoom) {
      if (mesh) mesh.visible = false;
      return;
    }
    const c = map.getCenter();
    let feats;
    try { feats = map.querySourceFeatures(source, { sourceLayer: "building" }); } catch (e) { return; }
    const sig = `${feats.length}|${c.lng.toFixed(3)}|${c.lat.toFixed(3)}`;
    if (sig === built) { if (mesh) mesh.visible = true; return; }
    built = sig;
    origin = frame(c.lng, c.lat);

    const pos = [], nrm = [], col = [], lit = [], ink = [], wallPos = [];
    const seen = new Set();
    const maxR = 4500;
    for (const f of feats) {
      const g = f.geometry;
      const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
      const p = f.properties || {};
      const h = (p.render_height ?? p.height ?? 6) * exaggerate;
      const b = (p.render_min_height ?? p.min_height ?? 0) * exaggerate;
      if (h <= b) continue;
      const id = typeof f.id === "number" ? f.id : Math.round((p.render_height || 6) * 1000 + polys.length);
      const r1 = hash(id), r2 = hash(id * 7 + 3), r3 = hash(id * 13 + 5);
      const roof = new THREE.Color(ROOFS[Math.floor(r1 * ROOFS.length)]);
      const warm = new THREE.Color(STREET[Math.floor(r2 * STREET.length)]);
      const strength = STRENGTH[Math.floor(r3 * STRENGTH.length)];
      const litTop = Math.max(6, Math.min(h * 0.6, 20 * exaggerate * 0.5));
      for (const rings of polys) {
        const outer = rings[0].map(([x, y]) => toLocal(x, y));
        if (Math.hypot(outer[0][0], outer[0][1]) > maxR) continue;
        const k = outer.map((q) => q[0].toFixed(1) + "," + q[1].toFixed(1)).join(";");
        if (seen.has(k)) continue;          // the same building comes back from neighbouring tiles
        seen.add(k);
        const holes = rings.slice(1).map((r) => r.map(([x, y]) => toLocal(x, y)));
        const push = (x, y, z, nx, ny, nz) => {
          pos.push(x, y, z); nrm.push(nx, ny, nz); col.push(roof.r, roof.g, roof.b);
          lit.push(warm.r * strength, warm.g * strength, warm.b * strength, litTop);
        };
        // Walls, plus ink lines along the roof edge and down the corners (the comic outline)
        for (const ring of [outer, ...holes]) {
          for (let i = 0; i < ring.length - 1; i++) {
            const [x1, y1] = ring[i], [x2, y2] = ring[i + 1];
            ink.push(x1, y1, h + 0.05, x2, y2, h + 0.05, x1, y1, b, x1, y1, h);
            const dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy) || 1;
            const nx = dy / len, ny = -dx / len;
            if (shadowOnly) {   // walls only cast: the street light on them beats the moon shadow
              wallPos.push(x1, y1, b, x2, y2, b, x2, y2, h, x1, y1, b, x2, y2, h, x1, y1, h);
            } else {
              push(x1, y1, b, nx, ny, 0); push(x2, y2, b, nx, ny, 0); push(x2, y2, h, nx, ny, 0);
              push(x1, y1, b, nx, ny, 0); push(x2, y2, h, nx, ny, 0); push(x1, y1, h, nx, ny, 0);
            }
          }
        }
        // Roof
        const contour = outer.slice(0, -1).map(([x, y]) => new THREE.Vector2(x, y));
        const hs = holes.map((r) => r.slice(0, -1).map(([x, y]) => new THREE.Vector2(x, y)));
        const all = contour.concat(...hs);
        for (const [a, bb, cc] of THREE.ShapeUtils.triangulateShape(contour, hs)) {
          for (const v of [a, bb, cc]) push(all[v].x, all[v].y, h, 0, 0, 1);
        }
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute("normal", new THREE.Float32BufferAttribute(nrm, 3));
    geo.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
    geo.setAttribute("aLit", new THREE.Float32BufferAttribute(lit, 4));
    const lg = new THREE.BufferGeometry();
    lg.setAttribute("position", new THREE.Float32BufferAttribute(ink, 3));
    if (shadowOnly) { /* no ink lines: MapLibre draws the buildings */ }
    else if (lines) { lines.geometry.dispose(); lines.geometry = lg; }
    else { lines = new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: "#05061a", transparent: true, opacity: 0.85 })); scene.add(lines); }
    if (shadowOnly) {
      const wg = new THREE.BufferGeometry();
      wg.setAttribute("position", new THREE.Float32BufferAttribute(wallPos, 3));
      if (walls) { walls.geometry.dispose(); walls.geometry = wg; }
      else {
        walls = new THREE.Mesh(wg, new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false, side: THREE.DoubleSide }));
        walls.castShadow = true; walls.receiveShadow = false;
        scene.add(walls);
      }
    }
    if (mesh) { mesh.geometry.dispose(); mesh.geometry = geo; mesh.visible = true; }
    else {
      const mat = shadowOnly
        ? new THREE.ShadowMaterial({ color: shadowColor, opacity: shadowOpacity, side: THREE.DoubleSide,
            polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4 })   // sit just in front of MapLibre's walls
        : new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide });
      if (!shadowOnly) mat.onBeforeCompile = (sh) => {
        sh.vertexShader = sh.vertexShader
          .replace("#include <common>", "#include <common>\nattribute vec4 aLit;\nvarying vec4 vLit;\nvarying float vZ;")
          .replace("#include <begin_vertex>", "#include <begin_vertex>\nvLit = aLit; vZ = position.z;");
        sh.fragmentShader = sh.fragmentShader
          // The map's y-flip mirrors the winding, so don't let three.js flip normals on "back" faces.
          .replace("#include <normal_fragment_begin>", "#undef DOUBLE_SIDED\n#include <normal_fragment_begin>\n#define DOUBLE_SIDED")
          .replace("#include <common>", "#include <common>\nvarying vec4 vLit;\nvarying float vZ;")
          .replace("#include <emissivemap_fragment>",
            "#include <emissivemap_fragment>\nfloat sl = pow(clamp(1.0 - vZ / vLit.w, 0.0, 1.0), 1.8);\ntotalEmissiveRadiance += vLit.rgb * sl * 0.85;");
      };
      mesh = new THREE.Mesh(geo, mat);
      mesh.castShadow = mesh.receiveShadow = true;
      scene.add(mesh);
    }
    map.triggerRepaint();
  }

  const layer = {
    id: "dp-city3d", type: "custom", renderingMode: "3d",
    onAdd(m, gl) {
      camera = new THREE.Camera();
      scene = new THREE.Scene();
      scene.add(new THREE.AmbientLight("#26307a", 0.7));
      sun = new THREE.DirectionalLight("#d4e0ff", 4.5);
      sun.castShadow = true;
      sun.shadow.mapSize.set(4096, 4096);
      sun.shadow.bias = -0.0025;
      sun.shadow.normalBias = 1.5;
      scene.add(sun, sun.target);
      ground = new THREE.Mesh(new THREE.PlaneGeometry(20000, 20000),
        new THREE.ShadowMaterial({ color: shadowColor, opacity: shadowOpacity }));
      ground.receiveShadow = true;
      scene.add(ground);
      renderer = new THREE.WebGLRenderer({ canvas: m.getCanvas(), context: gl, antialias: true });
      renderer.autoClear = false;
      renderer.shadowMap.enabled = true;
      renderer.shadowMap.type = THREE.BasicShadowMap;     // hard edges: the moon is a point source
      build();
      map.on("idle", build);
      if (onReady) onReady();
    },
    render(gl, args) {
      if (!mesh || !mesh.visible || !origin) return;
      if (lines) lines.visible = map.getZoom() > 14.3;
      // Shadow camera follows the view, sized to what is on screen.
      const c = map.getCenter();
      const [cx, cy] = toLocal(c.lng, c.lat);
      const span = Math.min(6000, 40075016 * Math.cos(c.lat * Math.PI / 180) / 2 ** (map.getZoom() + 9) * map.getCanvas().clientWidth * 0.9);
      const az = moon.az * Math.PI / 180, el = moon.el * Math.PI / 180;
      const d = new THREE.Vector3(Math.sin(az) * Math.cos(el), Math.cos(az) * Math.cos(el), Math.sin(el));
      sun.target.position.set(cx, cy, 0);
      sun.position.set(cx + d.x * 3000, cy + d.y * 3000, d.z * 3000);
      const sc = sun.shadow.camera;
      sc.left = sc.bottom = -span; sc.right = sc.top = span; sc.near = 10; sc.far = 8000;
      sc.updateProjectionMatrix();
      sun.target.updateMatrixWorld();
      ground.position.set(cx, cy, -0.2);

      const m = args.defaultProjectionData ? args.defaultProjectionData.mainMatrix : args.modelViewProjectionMatrix;
      tmp.makeTranslation(origin.mc.x, origin.mc.y, 0).scale(new THREE.Vector3(origin.s, -origin.s, origin.s));
      camera.projectionMatrix = new THREE.Matrix4().fromArray(m).multiply(tmp);
      camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
      renderer.resetState();
      renderer.render(scene, camera);
    },
  };
  map.addLayer(layer, beforeId);
  return layer;
}
