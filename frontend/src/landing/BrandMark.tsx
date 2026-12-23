export function BrandCrest({ className = '' }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 40 40"
      aria-hidden="true"
      fill="none"
    >
      <circle cx="20" cy="20" r="15" stroke="currentColor" strokeWidth="0.8" />
      <ellipse
        cx="20"
        cy="20"
        rx="8.5"
        ry="15"
        stroke="#7fd4ec"
        strokeWidth="0.75"
      />
      <line x1="20" y1="2" x2="20" y2="38" stroke="currentColor" strokeWidth="0.7" />
      <line x1="12" y1="20" x2="28" y2="20" stroke="currentColor" strokeWidth="0.6" opacity="0.55" />
      <circle cx="20" cy="20" r="2.2" fill="#7fd4ec" />
    </svg>
  );
}

/**
 * Editorial SVG wordmark authored specifically for VeriLens AI.
 */
export function HeroWordmark() {
  return (
    <svg
      className="title-art"
      viewBox="0 0 560 198"
      role="img"
      aria-label="VeriLens AI"
    >
      <g className="title-top" fill="none" stroke="currentColor" strokeWidth="2.4">
        {/* Precision V E R I L E N S */}
        <path d="M4 12 L34 86 L64 12" />
        <path d="M84 12 H128 M84 49 H120 M84 86 H128 M84 12 V86" />
        <path d="M150 86 V12 H184 Q202 12 202 31 Q202 49 182 49 H150 M176 49 L204 86" />
        <path d="M226 12 V86" />
        <path d="M250 12 V86 H294" />
        <path d="M312 12 H356 M312 49 H348 M312 86 H356 M312 12 V86" />
        <path d="M378 86 V12 L430 86 V12" />
        <path d="M494 23 Q490 12 472 12 Q452 12 452 30 Q452 46 474 49 Q496 52 496 69 Q496 86 472 86 Q452 86 449 74" />
        {/* Hairline accent stroke along diagonals */}
        <path
          className="title-accent"
          stroke="#7fd4ec"
          strokeWidth="1.2"
          opacity="0.78"
          d="M4 12 L34 86 M150 12 V86 M378 12 L430 86"
        />
      </g>
      <g className="title-bottom" fill="currentColor">
        <path d="M14 176 L42 114 H48 L76 176 H66 L59 160 H31 L24 176 Z M35 151 H55 L45 127 Z" />
        <path d="M98 114 H107 V176 H98 Z" />
        <line x1="128" y1="145" x2="210" y2="145" stroke="#7fd4ec" strokeWidth="1" opacity="0.55" />
        <circle cx="222" cy="145" r="2.5" fill="#7fd4ec" />
      </g>
      <text
        x="236"
        y="149"
        fontSize="10"
        letterSpacing="3.4"
        fill="#9eb0ba"
        style={{ fontFamily: "'VeriLens V2 JetBrains Mono', 'JetBrains Mono', 'SFMono-Regular', Consolas, monospace" }}
      >
        FORENSIC INTELLIGENCE
      </text>
    </svg>
  );
}
