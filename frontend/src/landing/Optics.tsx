import type { CSSProperties } from 'react';

export function LightField() {
  return <svg className="light-field" viewBox="-1000 -500 2000 1000" fill="none">
    <defs>
      <linearGradient id="ray">
        <stop stopColor="#74aeff" stopOpacity="0" />
        <stop offset=".28" stopColor="#a2ceff" stopOpacity=".4" />
        <stop offset=".47" stopColor="#f6fcff" />
        <stop offset=".68" stopColor="#e4f6ff" stopOpacity=".95" />
        <stop offset="1" stopColor="#609ced" stopOpacity=".04" />
      </linearGradient>
      <filter id="haze" x="-20%" width="140%" y="-150%" height="400%"><feGaussianBlur stdDeviation="18" /></filter>
      <filter id="bloom" x="-20%" width="140%" y="-150%" height="400%"><feGaussianBlur stdDeviation="4" /></filter>
      <path id="axis" d="M-720 120 0 0 980 -163"/>
    </defs>
    <g stroke="url(#ray)">
      <use href="#axis" strokeWidth="42" filter="url(#haze)" opacity=".3" />
      <use href="#axis" strokeWidth="7" filter="url(#bloom)" opacity=".65" />
      <use href="#axis" strokeWidth="1.7" />
    </g>
    <path d="M0 0 920 -378 940 -60Z" fill="url(#ray)" opacity=".12" filter="url(#haze)" />
    {Array.from({ length: 19 }, (_, i) => <path key={i}
      d={'M0 0 950 ' + (-154 + Math.sin(i * 7) * (i * 9))} stroke="url(#ray)"
      opacity={.32 - i * .015} strokeWidth={i % 3 ? 1 : 4} />)}
  </svg>
}

export function Layers() {
  return <div className="stack">
    {[-1, 0, 1].map(layer => <div key={layer} className="pane" style={{ '--layer': layer } as CSSProperties}>
      <div className="etch" />
    </div>)}
  </div>
}

export function Agents() {
  return <div className="constellation">
    <svg viewBox="-200 -200 400 400" fill="none">
      {[0, 120, 240].map(angle => <ellipse cx="0" cy="13" key={angle} rx="160" ry="100"
        transform={'rotate(' + angle + ')'} stroke="#a7d3ff" strokeWidth=".6" opacity=".45"/>)}
    </svg>
    {[0, 120, 240].map(angle => <i key={angle} style={{ transform: 'rotate(' + angle + 'deg)' }} />)}
  </div>
}

function ridge(index: number) {
  const scale = (index + 1) / 36
  return Array.from({ length: 151 }, (_, n) => {
    const a = n * Math.PI / 75
    const wave = 1 + .052 * Math.sin(a * 3 + scale * 4) + .055 * Math.cos(a * 2 - scale * 7)
    const x = scale * 157 * Math.cos(a) * wave + 22 * Math.sin(a * 2) * scale
    const y = scale * 187 * Math.sin(a) * wave + 28 * (1 - scale)
    return (n ? 'L' : 'M') + x.toFixed(2) + ' ' + y.toFixed(2)
  }).join('') + 'Z'
}
const ridges = Array.from({ length: 36 }, (_, i) => ridge(i)).join('')

export function Scan() {
  return <div className="scan">
    <svg viewBox="-220 -220 440 440" fill="none" strokeWidth="1.5">
      <defs>
        <linearGradient id="trace" x2=".72" y2="1">
          <stop stopColor="#c0dfff" /><stop offset=".52" stopColor="#436084"/><stop offset="1" stopColor="#acd3ff"/>
        </linearGradient>
        <clipPath id="slice"><rect className="slice" x="-220" y="-11" width="440" height="22"/></clipPath>
        <path id="print" d={ridges} transform="rotate(24)" />
      </defs>
      <use href="#print" stroke="url(#trace)" opacity=".68" />
      <use href="#print" stroke="white" clipPath="url(#slice)"/>
    </svg>
    <i className="slice" />
  </div>
}
