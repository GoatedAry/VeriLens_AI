import { useEffect, useRef } from 'react';
import * as THREE from 'three';

export interface EvidenceOrbCanvasProps {
  mode: 'retrieve' | 'verify' | 'synthesize';
}

/**
 * Compact real-time Three.js forensic lattice orb for Section 03.
 * Renders crisp precision wireframe geometry, tilted optical rings, and
 * a sweeping scan plane reacting to the active Evidence Intelligence tab.
 */
export function EvidenceOrbCanvas({ mode }: EvidenceOrbCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const modeRef = useRef(mode);
  modeRef.current = mode;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let renderer: THREE.WebGLRenderer | null = null;
    try {
      renderer = new THREE.WebGLRenderer({
        alpha: true,
        antialias: true,
        powerPreference: 'low-power',
      });
    } catch {
      return;
    }

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    renderer.setPixelRatio(dpr);
    renderer.setClearColor(0x000000, 0);
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    renderer.domElement.style.display = 'block';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 50);
    camera.position.z = 5.4;

    const root = new THREE.Group();
    scene.add(root);

    // Core precision geodesic wireframe
    const icoGeo = new THREE.IcosahedronGeometry(1.12, 2);
    const wireGeo = new THREE.WireframeGeometry(icoGeo);
    const wireMat = new THREE.LineBasicMaterial({
      color: 0x7fd4ec,
      transparent: true,
      opacity: 0.34,
    });
    const lattice = new THREE.LineSegments(wireGeo, wireMat);
    root.add(lattice);

    // Inner obsidian core for depth contrast
    const coreGeo = new THREE.SphereGeometry(0.68, 24, 24);
    const coreMat = new THREE.MeshBasicMaterial({
      color: 0x050c13,
      transparent: true,
      opacity: 0.9,
    });
    const core = new THREE.Mesh(coreGeo, coreMat);
    root.add(core);

    // Evidence signal vertices
    const ptsMat = new THREE.PointsMaterial({
      color: 0xc8effa,
      size: 0.045,
      transparent: true,
      opacity: 0.85,
    });
    const pts = new THREE.Points(icoGeo, ptsMat);
    root.add(pts);

    // Three tilted precision orbital rings
    const ringGeo1 = new THREE.TorusGeometry(1.62, 0.008, 8, 96);
    const ringMat1 = new THREE.MeshBasicMaterial({
      color: 0x7fd4ec,
      transparent: true,
      opacity: 0.55,
    });
    const ring1 = new THREE.Mesh(ringGeo1, ringMat1);
    ring1.rotation.set(Math.PI * 0.38, Math.PI * 0.12, 0);
    root.add(ring1);

    const ringGeo2 = new THREE.TorusGeometry(1.92, 0.006, 8, 96);
    const ringMat2 = new THREE.MeshBasicMaterial({
      color: 0x9eb0ba,
      transparent: true,
      opacity: 0.32,
    });
    const ring2 = new THREE.Mesh(ringGeo2, ringMat2);
    ring2.rotation.set(-Math.PI * 0.25, Math.PI * 0.35, 0);
    root.add(ring2);

    // Horizontal optical scan ring
    const scanGeo = new THREE.TorusGeometry(1.28, 0.012, 8, 72);
    const scanMat = new THREE.MeshBasicMaterial({
      color: 0xb8ecfa,
      transparent: true,
      opacity: 0.72,
    });
    const scanRing = new THREE.Mesh(scanGeo, scanMat);
    scanRing.rotation.x = Math.PI / 2;
    root.add(scanRing);

    const resize = () => {
      const w = container.clientWidth || 320;
      const h = container.clientHeight || 320;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer?.setSize(w, h, false);
    };
    resize();

    let isVisible = true;
    const observer =
      typeof IntersectionObserver === 'function'
        ? new IntersectionObserver(
            (entries) => {
              isVisible = entries.some((e) => e.isIntersecting);
            },
            { threshold: 0.05 },
          )
        : null;
    observer?.observe(container);

    let rafId = 0;
    let disposed = false;
    const start = performance.now();

    const targetScale = () => {
      if (modeRef.current === 'verify') return 1.08;
      if (modeRef.current === 'synthesize') return 0.94;
      return 1.0;
    };

    const tick = (now: number) => {
      if (disposed || !renderer) return;
      const t = (now - start) * 0.001;

      const s = targetScale();
      root.scale.lerp(new THREE.Vector3(s, s, s), 0.06);

      if (modeRef.current === 'retrieve') {
        lattice.rotation.y = t * 0.22;
        lattice.rotation.x = t * 0.08;
        pts.rotation.copy(lattice.rotation);
        wireMat.color.setHex(0x7fd4ec);
        scanRing.position.y = Math.sin(t * 0.9) * 0.95;
        ring1.rotation.z = t * 0.24;
        ring2.rotation.z = -t * 0.16;
      } else if (modeRef.current === 'verify') {
        lattice.rotation.y = t * 0.14;
        lattice.rotation.x = Math.PI * 0.18 + Math.sin(t * 0.4) * 0.12;
        pts.rotation.copy(lattice.rotation);
        wireMat.color.setHex(0xa8dff2);
        scanRing.position.y = Math.sin(t * 1.45) * 1.05;
        ring1.rotation.z = -t * 0.34;
        ring2.rotation.z = t * 0.28;
      } else {
        lattice.rotation.y = t * 0.32;
        lattice.rotation.x = t * 0.16;
        pts.rotation.copy(lattice.rotation);
        wireMat.color.setHex(0xd6f1fb);
        scanRing.position.y = Math.cos(t * 0.7) * 0.65;
        ring1.rotation.z = t * 0.18;
        ring2.rotation.z = t * 0.18;
      }

      if (isVisible && document.visibilityState === 'visible') {
        renderer.render(scene, camera);
      }
      if (!reducedMotion) {
        rafId = requestAnimationFrame(tick);
      }
    };

    tick(start);
    window.addEventListener('resize', resize, { passive: true });

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      observer?.disconnect();
      window.removeEventListener('resize', resize);
      icoGeo.dispose();
      wireGeo.dispose();
      wireMat.dispose();
      coreGeo.dispose();
      coreMat.dispose();
      ptsMat.dispose();
      ringGeo1.dispose();
      ringMat1.dispose();
      ringGeo2.dispose();
      ringMat2.dispose();
      scanGeo.dispose();
      scanMat.dispose();
      renderer?.dispose();
      if (renderer?.domElement.parentElement === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, []);

  return (
    <div
      ref={containerRef}
      className="evidence-orb-canvas"
      aria-hidden="true"
    />
  );
}

export default EvidenceOrbCanvas;
