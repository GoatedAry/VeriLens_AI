import { useEffect, useRef, type MutableRefObject } from 'react';
import * as THREE from 'three';

export interface ForensicFieldCanvasProps {
  /** Normalized hero scroll progress (0..1) */
  scrollProgressRef: MutableRefObject<number>;
  /** Normalized mouse pointer coordinates (-0.5..0.5) */
  pointerRef: MutableRefObject<{ x: number; y: number }>;
  className?: string;
}

const VERTEX_SHADER = `
  attribute float aSize;
  attribute float aPhase;
  attribute float aDepth;
  uniform float uTime;
  uniform float uScroll;
  uniform float uPixelRatio;
  uniform vec2 uPointer;
  varying float vAlpha;
  varying float vDepth;

  void main() {
    vec3 pos = position;
    // Slow forensic signal drift coupled to scroll descent
    pos.y += sin(uTime * 0.28 + aPhase) * 0.22 + uScroll * aDepth * 1.9;
    pos.x += cos(uTime * 0.22 + aPhase * 1.3) * 0.16 - uPointer.x * aDepth * 1.1;
    pos.y += uPointer.y * aDepth * 0.85;

    vec4 mvPosition = modelViewMatrix * vec4(pos, 1.0);
    gl_Position = projectionMatrix * mvPosition;
    float distScale = clamp(18.0 / max(1.0, -mvPosition.z), 0.4, 2.2);
    gl_PointSize = aSize * uPixelRatio * distScale;

    float pulse = 0.55 + 0.45 * sin(uTime * 0.9 + aPhase * 2.1);
    vAlpha = pulse * mix(0.24, 0.72, aDepth) * (1.0 - smoothstep(0.75, 1.0, uScroll));
    vDepth = aDepth;
  }
`;

const FRAGMENT_SHADER = `
  varying float vAlpha;
  varying float vDepth;

  void main() {
    vec2 uv = gl_PointCoord - 0.5;
    float dist = length(uv);
    if (dist > 0.5) discard;
    float core = smoothstep(0.5, 0.0, dist);
    float crisp = smoothstep(0.22, 0.0, dist);
    vec3 silver = vec3(0.86, 0.91, 0.95);
    vec3 iceBlue = vec3(0.49, 0.83, 0.93);
    vec3 color = mix(silver, iceBlue, vDepth * 0.85);
    float alpha = (core * 0.45 + crisp * 0.55) * vAlpha;
    gl_FragColor = vec4(color, alpha);
  }
`;

const BEAM_VERT = `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const BEAM_FRAG = `
  uniform float uTime;
  uniform float uScroll;
  varying vec2 vUv;

  void main() {
    // Diagonal volumetric optical scan plane sweeping softly across the hero chamber
    float sweep = fract(uTime * 0.065 + uScroll * 0.35);
    float band = smoothstep(0.08, 0.0, abs((vUv.y - 0.15) - sweep * 0.75));
    float fadeX = smoothstep(0.0, 0.38, vUv.x) * smoothstep(1.0, 0.65, vUv.x);
    float fadeY = smoothstep(0.0, 0.18, vUv.y) * smoothstep(1.0, 0.65, vUv.y);
    // Subtle horizon glow
    float horizon = exp(-pow((vUv.y - 0.28) * 4.5, 2.0)) * 0.09;
    float intensity = (band * 0.055 * fadeX * fadeY) + horizon * fadeX;
    intensity *= (1.0 - smoothstep(0.7, 1.0, uScroll));
    vec3 color = vec3(0.49, 0.83, 0.93);
    gl_FragColor = vec4(color, intensity);
  }
`;

/**
 * Real-time Three.js GLSL atmospheric field overlay for the hero chamber.
 * Falls back gracefully to a static/2D canvas if WebGL is unavailable,
 * honors prefers-reduced-motion, caps DPR for mid-range GPUs, and disposes
 * all GPU resources on unmount.
 */
export function ForensicFieldCanvas({
  scrollProgressRef,
  pointerRef,
  className = '',
}: ForensicFieldCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const isSmallScreen = window.innerWidth < 768;

    let renderer: THREE.WebGLRenderer | null = null;
    try {
      renderer = new THREE.WebGLRenderer({
        alpha: true,
        antialias: false,
        powerPreference: 'low-power',
      });
    } catch {
      // Graceful WebGL fallback: minimal 2D evidence particle canvas
      const fallback = document.createElement('canvas');
      fallback.style.width = '100%';
      fallback.style.height = '100%';
      container.appendChild(fallback);
      const ctx = fallback.getContext('2d');
      if (ctx) {
        const w = (fallback.width = container.clientWidth || 1280);
        const h = (fallback.height = container.clientHeight || 720);
        ctx.clearRect(0, 0, w, h);
        for (let i = 0; i < 42; i++) {
          const x = (((i * 371.19) % 997) / 997) * w;
          const y = (((i * 193.57) % 991) / 991) * h;
          ctx.globalAlpha = i % 5 === 0 ? 0.42 : 0.18;
          ctx.fillStyle = i % 3 === 0 ? '#7fd4ec' : '#edf2f5';
          ctx.beginPath();
          ctx.arc(x, y, i % 9 === 0 ? 1.4 : 0.7, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      return () => {
        if (fallback.parentElement === container) {
          container.removeChild(fallback);
        }
      };
    }

    const dpr = Math.min(window.devicePixelRatio || 1, isSmallScreen ? 1.25 : 1.75);
    renderer.setPixelRatio(dpr);
    renderer.setClearColor(0x000000, 0);
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    renderer.domElement.style.display = 'block';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
    camera.position.z = 12;

    // Floating evidence signal particles
    const count = isSmallScreen ? 56 : 110;
    const positions = new Float32Array(count * 3);
    const sizes = new Float32Array(count);
    const phases = new Float32Array(count);
    const depths = new Float32Array(count);

    for (let i = 0; i < count; i++) {
      // Deterministic distribution avoids visual flicker on mount
      const s1 = Math.sin(i * 12.9898) * 43758.5453;
      const s2 = Math.sin(i * 78.233) * 24634.6345;
      const s3 = Math.sin(i * 39.425) * 19532.4231;
      const rx = s1 - Math.floor(s1);
      const ry = s2 - Math.floor(s2);
      const rz = s3 - Math.floor(s3);
      positions[i * 3] = (rx - 0.5) * 24;
      positions[i * 3 + 1] = (ry - 0.5) * 13;
      positions[i * 3 + 2] = (rz - 0.5) * 10 - 1.5;
      sizes[i] = i % 11 === 0 ? 4.4 : 1.8 + rz * 1.9;
      phases[i] = rx * Math.PI * 2;
      depths[i] = rz;
    }

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute('aSize', new THREE.BufferAttribute(sizes, 1));
    geometry.setAttribute('aPhase', new THREE.BufferAttribute(phases, 1));
    geometry.setAttribute('aDepth', new THREE.BufferAttribute(depths, 1));

    const particleMaterial = new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0 },
        uScroll: { value: 0 },
        uPixelRatio: { value: dpr },
        uPointer: { value: new THREE.Vector2(0, 0) },
      },
      vertexShader: VERTEX_SHADER,
      fragmentShader: FRAGMENT_SHADER,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });

    const particles = new THREE.Points(geometry, particleMaterial);
    scene.add(particles);

    // Subtle volumetric scan-beam shader plane
    const beamGeo = new THREE.PlaneGeometry(28, 16);
    const beamMat = new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0 },
        uScroll: { value: 0 },
      },
      vertexShader: BEAM_VERT,
      fragmentShader: BEAM_FRAG,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const beam = new THREE.Mesh(beamGeo, beamMat);
    beam.position.z = -3;
    scene.add(beam);

    const resize = () => {
      const width = container.clientWidth || window.innerWidth;
      const height = container.clientHeight || window.innerHeight;
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer?.setSize(width, height, false);
    };
    resize();

    let rafId = 0;
    let isDisposed = false;
    const startTime = performance.now();
    let smoothedPointerX = 0;
    let smoothedPointerY = 0;

    const renderFrame = (now: number) => {
      if (isDisposed || !renderer) return;
      const t = (now - startTime) * 0.001;
      const scroll = scrollProgressRef.current;

      smoothedPointerX += (pointerRef.current.x - smoothedPointerX) * 0.06;
      smoothedPointerY += (pointerRef.current.y - smoothedPointerY) * 0.06;

      particleMaterial.uniforms.uTime.value = t;
      particleMaterial.uniforms.uScroll.value = scroll;
      particleMaterial.uniforms.uPointer.value.set(smoothedPointerX, smoothedPointerY);
      beamMat.uniforms.uTime.value = t;
      beamMat.uniforms.uScroll.value = scroll;

      // Skip GPU render when scrolled well past hero or tab hidden
      if (document.visibilityState === 'visible' && scroll < 0.99) {
        renderer.render(scene, camera);
      }

      if (!reducedMotion) {
        rafId = requestAnimationFrame(renderFrame);
      }
    };

    renderFrame(startTime);

    window.addEventListener('resize', resize, { passive: true });
    return () => {
      isDisposed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      geometry.dispose();
      particleMaterial.dispose();
      beamGeo.dispose();
      beamMat.dispose();
      renderer?.dispose();
      if (renderer?.domElement.parentElement === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, [pointerRef, scrollProgressRef]);

  return (
    <div
      ref={containerRef}
      className={className}
      aria-hidden="true"
    />
  );
}

export default ForensicFieldCanvas;
