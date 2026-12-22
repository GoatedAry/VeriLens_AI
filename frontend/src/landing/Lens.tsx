import { Component, useEffect, useMemo, useRef, type PropsWithChildren } from 'react';
import { Canvas, useFrame, useThree, type RootState } from '@react-three/fiber';
import { OrthographicCamera } from '@react-three/drei/core/OrthographicCamera.js';
import { LatheGeometry, Vector2, MathUtils, type Mesh } from 'three';
import fragmentShader from './glass.glsl?raw';

// Revolve two shallow spherical caps and a round-over around the optical axis.
function polishedLens() {
  const profile = []
  for (let i = 0; i <= 72; i++) {
    const r = .973 * i / 72
    profile.push(new Vector2(r, -.077 - .165 * (.973 ** 2 - r * r)))
  }
  const back = profile.slice()
  for (const direction of [-1, 1]) {
    for (let i = 0; i <= 16; i++) {
      const a = (direction === -1 ? i - 16 : i) * Math.PI / 32
      profile.push(new Vector2(.973 + .027 * Math.cos(a), direction * .05 + .027 * Math.sin(a)))
    }
  }
  profile.push(...back.reverse().map(({ x, y }) => new Vector2(x, -y)))
  return new LatheGeometry(profile, 256).rotateX(Math.PI / 2)
}

const vertexShader = `
  varying vec3 local;
  varying vec3 eyeNormal;
  varying vec2 screen;
  void main() {
    local = position;
    eyeNormal = normalMatrix * normal;
    vec4 p = modelViewMatrix * vec4(position, 1.);
    screen = p.xy;
    gl_Position = projectionMatrix * p;
  }
`

interface LensProps {
  onReady: (ready: boolean) => void;
  onFail: (failed: boolean) => void;
}

function Glass({ onReady, onFail }: LensProps) {
  const glass = useRef<Mesh>(null)
  const gl = useThree(state => state.gl)
  const geometry = useMemo(() => polishedLens(), [])
  const pointer = useRef([0, 0])
  const timer = useRef(0)
  const drawn = useRef(false)
  useEffect(() => () => geometry.dispose(), [geometry])
  useEffect(() => {
    const canvas = gl.domElement
    const lost = () => onFail(true)
    const move = (e: PointerEvent) => {
      if (e.pointerType === 'mouse') pointer.current = [e.clientX / innerWidth - .5, e.clientY / innerHeight - .5]
    }
    window.addEventListener('pointermove', move, { passive: true })
    canvas.addEventListener('webglcontextlost', lost)
    return () => {
      drawn.current = false
      onReady(false)
      window.removeEventListener('pointermove', move)
      canvas.removeEventListener('webglcontextlost', lost)
    }
  }, [gl, onFail, onReady])
  useFrame((_, delta) => {
    const mesh = glass.current
    if (!mesh) return
    const dt = Math.min(delta, .05)
    if (!drawn.current) {
      drawn.current = true
      onReady(true)
    }
    const t = timer.current += dt
    const [x, y] = pointer.current
    mesh.rotation.y = MathUtils.damp(mesh.rotation.y, -.94 + .105 * Math.sin(t * .32) + x * .15, 3, dt)
    mesh.rotation.x = MathUtils.damp(mesh.rotation.x, .055 * Math.sin(t * .46) + y * .13, 3, dt)
    mesh.rotation.z = -.43 + .04 * Math.sin(t * .26)
    mesh.position.y = .024 * Math.sin(t * .71)
  })
  return <>
    <OrthographicCamera manual makeDefault position={[0,0,5]} left={-1.22} right={1.22} top={1.22} bottom={-1.22} />
    <mesh ref={glass} rotation={[0, -.94, -.43, 'ZXY']} geometry={geometry}>
      <shaderMaterial vertexShader={vertexShader} fragmentShader={fragmentShader} transparent />
    </mesh>
  </>
}

class WebGLBoundary extends Component<PropsWithChildren<Pick<LensProps, 'onFail'>>> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch() { this.props.onFail(true) }
  render() { return this.state.failed ? null : this.props.children }
}

export default function Lens(props: LensProps) {
  const viewport = useRef<HTMLDivElement>(null)
  const canvas = useRef<RootState | null>(null)
  const visible = useRef(true)
  useEffect(() => {
    const element = viewport.current
    if (!element || !window.IntersectionObserver) return
    const observer = new IntersectionObserver(([entry]) => {
      visible.current = entry.isIntersecting
      canvas.current?.setFrameloop(entry.isIntersecting ? 'always' : 'never')
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return <div className="webgl" ref={viewport}>
    <WebGLBoundary onFail={props.onFail}>
      <Canvas dpr={[1, 1.5]} gl={{ alpha: true, antialias: true, powerPreference: 'low-power' }}
        onCreated={state => {
          canvas.current = state
          if (!visible.current) state.setFrameloop('never')
        }}>
        <Glass {...props} />
      </Canvas>
    </WebGLBoundary>
  </div>
}
