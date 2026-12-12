import ToyPrediction from "./ToyPrediction";
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const geometries = {
  G01: [0.20, 0.50, 0.15],
  G02: [0.23, 0.52, 0.16],
  G03: [0.17, 0.57, 0.13],
  G04: [0.25, 0.45, 0.19],
  G05: [0.18, 0.64, 0.17],
  G06: [0.22, 0.58, 0.14],
  G07: [0.25, 0.60, 0.18],
  G08: [0.16, 0.68, 0.12],
};

function EllipsoidViewer({ axes, wireframe }) {
  const mountRef = useRef(null);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#111820");

    const width = mount.clientWidth || 800;
    const height = mount.clientHeight || 500;

    const camera = new THREE.PerspectiveCamera(
      40,
      width / height,
      0.01,
      100
    );

    camera.position.set(1.4, 1.8, 1.3);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    mount.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;

    scene.add(new THREE.AmbientLight(0xffffff, 1.6));

    const light = new THREE.DirectionalLight(0xffffff, 3);
    light.position.set(2, 3, 4);
    scene.add(light);

    const geometry = new THREE.SphereGeometry(1, 64, 48);

    const material = new THREE.MeshStandardMaterial({
      color: "#4ba6e8",
      metalness: 0.35,
      roughness: 0.35,
      wireframe,
      side: THREE.DoubleSide,
    });

    const ellipsoid = new THREE.Mesh(geometry, material);
    ellipsoid.scale.set(axes[0], axes[1], axes[2]);
    scene.add(ellipsoid);

    const grid = new THREE.GridHelper(2, 20, "#56616d", "#29323d");
    grid.position.y = -0.8;
    scene.add(grid);

    const axesHelper = new THREE.AxesHelper(0.8);
    scene.add(axesHelper);

    let frame;
    let disposed = false;

    const animate = () => {
      if (disposed) return;
      frame = requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };

    const resize = () => {
      const w = mount.clientWidth;
      const h = mount.clientHeight;

      if (!w || !h) return;

      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };

    const observer = new ResizeObserver(resize);
    observer.observe(mount);
    animate();

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      observer.disconnect();
      controls.dispose();
      geometry.dispose();
      material.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [axes, wireframe]);

  return (
    <div
      ref={mountRef}
      style={{ width: "100%", height: "100%", minHeight: 450 }}
    />
  );
}

export default function ToyDataset() {
  const [selectedGeometry, setSelectedGeometry] = useState("G01");
  const [wireframe, setWireframe] = useState(false);

  const axes = geometries[selectedGeometry];

  return (
    <div className="toy-layout">
      <aside className="toy-sidebar">
        <h2>Toy Dataset</h2>
        <p className="toy-muted">
          Mesh-independent CFD flow reconstruction around ellipsoids.
        </p>

        <label>Ellipsoid Geometry</label>
        <select
          value={selectedGeometry}
          onChange={(e) => setSelectedGeometry(e.target.value)}
        >
          {Object.keys(geometries).map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>

        <div className="toy-details">
          <strong>Semi-axes (meters)</strong>
          <p>X: {axes[0].toFixed(2)}</p>
          <p>Y: {axes[1].toFixed(2)}</p>
          <p>Z: {axes[2].toFixed(2)}</p>
        </div>

        <label className="toy-check">
          <input
            type="checkbox"
            checked={wireframe}
            onChange={(e) => setWireframe(e.target.checked)}
          />
          Show geometry wireframe
        </label>

        <div className="toy-details">
          <strong>Neural Network</strong>
          <p>Point-cloud encoder + SIREN decoder</p>
          <p>Input: (x, y, z, u, v, w, p)</p>
          <p>Latent dimension: 128</p>
          <p className="toy-muted">
            Prediction integration is the next step.
          </p>
        </div>
      </aside>

      <main className="toy-main">
        <div className="toy-header">
          <div>
            <h2>{selectedGeometry} — Ellipsoid Viewer</h2>
            <p>Drag to rotate · Scroll to zoom · Right-drag to pan</p>
          </div>
        </div>

        <div className="toy-viewport">
          <EllipsoidViewer axes={axes} wireframe={wireframe} />
        </div>
        <ToyPrediction geometry={selectedGeometry} />
      </main>
    </div>
  );
}
