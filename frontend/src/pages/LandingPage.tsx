import { lazy, Suspense, useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { BrandCrest, HeroWordmark } from '../landing/BrandMark';
import { BriefingModal, LightboxModal } from '../landing/Modals';
import {
  ARCHIVE_PLATES,
  CHAPTER_INDEX,
  EVIDENCE_TABS,
  EXAMINATION_PILLARS,
  HERO_UNIT_SCAN,
  LANDING_ASSETS,
  ROBOT_HOTSPOTS,
  TRANSMISSION_FRAMES,
  type ArchivePlate,
  type EvidenceTab,
} from '../landing/verilensContent';
import '../landing/verilens.css';

const clamp = (v: number, min = 0, max = 1) => Math.min(max, Math.max(min, v));
const between = (v: number, start: number, end: number) =>
  clamp((v - start) / (end - start));

const INVESTIGATION_PATH = '/investigations/new';

function hasWebGLSupport(): boolean {
  if (typeof window === 'undefined') return false;
  if (!window.WebGLRenderingContext && !window.WebGL2RenderingContext) return false;
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
    if (!gl) return false;
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    return true;
  } catch {
    return false;
  }
}

// Keep Three.js lazy-loaded and isolated to the landing route.
const LazyForensicFieldCanvas = lazy<typeof import('../landing/ForensicFieldCanvas').default>(async () => {
  if (!hasWebGLSupport()) {
    return { default: () => <></> };
  }
  try {
    return await import('../landing/ForensicFieldCanvas');
  } catch {
    return { default: () => <></> };
  }
});

const LazyEvidenceOrbCanvas = lazy<typeof import('../landing/EvidenceOrbCanvas').default>(async () => {
  if (!hasWebGLSupport()) {
    return { default: () => <></> };
  }
  try {
    return await import('../landing/EvidenceOrbCanvas');
  } catch {
    return { default: () => <></> };
  }
});

export function LandingPage() {
  const { user, appMode } = useAuth();
  const signedIn = Boolean(user);
  const demo = appMode === 'demo';
  const startTo = signedIn ? INVESTIGATION_PATH : '/login';
  const startState = signedIn ? undefined : { from: INVESTIGATION_PATH };

  const rootRef = useRef<HTMLDivElement | null>(null);
  const heroJourneyRef = useRef<HTMLDivElement | null>(null);
  const heroRef = useRef<HTMLElement | null>(null);
  const phaseIndexRef = useRef<HTMLSpanElement | null>(null);
  const phaseLabelRef = useRef<HTMLSpanElement | null>(null);
  const heroScanTriggerRef = useRef<HTMLButtonElement | null>(null);
  const heroScanPanelRef = useRef<HTMLElement | null>(null);
  const scrollProgressRef = useRef(0);
  const pointerRef = useRef({ x: 0, y: 0 });

  const [menuOpen, setMenuOpen] = useState(false);
  const [headerScrolled, setHeaderScrolled] = useState(false);
  const [heroScanOpen, setHeroScanOpen] = useState(false);
  const [briefingOpen, setBriefingOpen] = useState(false);
  const [briefingFrame, setBriefingFrame] = useState(0);
  const [lightboxPlate, setLightboxPlate] = useState<ArchivePlate | null>(null);
  const [activeTabId, setActiveTabId] = useState<EvidenceTab['id']>('retrieve');
  const [selectedHotspotId, setSelectedHotspotId] = useState<string>(ROBOT_HOTSPOTS[0].id);
  const [zoomed, setZoomed] = useState(false);
  const [activeSection, setActiveSection] = useState<string>('examination');

  const activeTab = EVIDENCE_TABS.find((t) => t.id === activeTabId) ?? EVIDENCE_TABS[0];
  const activeHotspot =
    ROBOT_HOTSPOTS.find((h) => h.id === selectedHotspotId) ?? ROBOT_HOTSPOTS[0];

  // Restore document title when leaving `/` and respect incoming hash / top scroll.
  useEffect(() => {
    const previousTitle = document.title;
    document.title = 'VeriLens AI — Truth. Beyond the Surface.';
    const container = rootRef.current;
    if (container && window.location.hash) {
      const target = document.getElementById(window.location.hash.slice(1));
      if (target && container.contains(target)) {
        target.scrollIntoView();
      }
    } else if (window.scrollY !== 0) {
      window.scrollTo(0, 0);
    }
    return () => {
      document.title = previousTitle;
    };
  }, []);

  // Scroll choreography: pinned 250svh multi-plane hero descent + section parallax
  useEffect(() => {
    const container = rootRef.current;
    if (!container) return;

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const parallaxEls = Array.from(
      container.querySelectorAll<HTMLElement>('[data-parallax]'),
    );
    let ticking = false;
    let rafId = 0;

    const updateScroll = () => {
      const scrollY = window.scrollY;
      setHeaderScrolled(scrollY > 40);

      const journey = heroJourneyRef.current;
      const hero = heroRef.current;
      if (journey && hero) {
        const range = Math.max(1, journey.offsetHeight - window.innerHeight);
        const progress = reducedMotion ? 0 : clamp((scrollY - journey.offsetTop) / range);
        scrollProgressRef.current = progress;

        const departure = between(progress, 0.62, 0.96);
        const copyExit = between(progress, 0.42, 0.74);

        hero.classList.toggle('copy-gone', progress >= 0.74);
        hero.style.setProperty('--progress', progress.toFixed(4));
        hero.style.setProperty('--departure', departure.toFixed(4));
        hero.style.setProperty('--copy-exit', copyExit.toFixed(4));

        // 3 independent depth planes
        hero.style.setProperty('--bg-x', `${(window.innerWidth * 0.02 * progress).toFixed(2)}px`);
        hero.style.setProperty('--bg-y', `${(window.innerHeight * 0.03 * progress).toFixed(2)}px`);
        hero.style.setProperty(
          '--planet-x',
          `${(-window.innerWidth * 0.06 * progress).toFixed(2)}px`,
        );
        hero.style.setProperty(
          '--planet-y',
          `${(-window.innerHeight * 0.03 * progress).toFixed(2)}px`,
        );
        hero.style.setProperty('--planet-scale', (1 + 0.24 * progress).toFixed(4));
        hero.style.setProperty(
          '--robot-x',
          `${(-window.innerWidth * 0.16 * progress).toFixed(2)}px`,
        );
        hero.style.setProperty(
          '--robot-y',
          `${(window.innerHeight * 0.15 * progress).toFixed(2)}px`,
        );
        const baseScale = window.innerWidth <= 820 ? 0.94 : 0.96;
        hero.style.setProperty('--robot-scale', (baseScale - 0.1 * progress).toFixed(4));
        hero.style.setProperty('--robot-tilt', `${(-4.2 * progress).toFixed(2)}deg`);
        hero.style.setProperty('--robot-opacity', (1 - between(progress, 0.84, 1)).toFixed(3));
        hero.style.setProperty('--corona-opacity', (0.55 + 0.42 * progress).toFixed(3));

        const phase =
          progress < 0.34
            ? ['01 / 03', 'ACQUIRE']
            : progress < 0.72
              ? ['02 / 03', 'ANALYZE']
              : ['03 / 03', 'VERIFY'];
        if (phaseIndexRef.current && phaseIndexRef.current.textContent !== phase[0]) {
          phaseIndexRef.current.textContent = phase[0];
        }
        if (phaseLabelRef.current && phaseLabelRef.current.textContent !== phase[1]) {
          phaseLabelRef.current.textContent = phase[1];
        }
      }

      if (!reducedMotion) {
        parallaxEls.forEach((el) => {
          const section = el.closest('section');
          if (!section) return;
          const rect = section.getBoundingClientRect();
          if (rect.bottom > 0 && rect.top < window.innerHeight) {
            const speed = Number(el.dataset.parallax || 0);
            let offset = -rect.top * speed;
            if (el.parentElement?.classList.contains('world-view')) {
              const frameRect = el.parentElement.getBoundingClientRect();
              const max = frameRect.height * 0.065;
              offset = Math.max(
                -max,
                Math.min(max, (window.innerHeight / 2 - frameRect.top - frameRect.height / 2) * speed),
              );
            }
            el.style.transform = `translate3d(0, ${offset.toFixed(2)}px, 0)`;
          }
        });
      }

      ticking = false;
    };

    const onScroll = () => {
      if (!ticking) {
        ticking = true;
        rafId = requestAnimationFrame(updateScroll);
      }
    };

    updateScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll, { passive: true });
    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
    };
  }, []);

  // Mouse pointer parallax inside hero
  useEffect(() => {
    const hero = heroRef.current;
    if (!hero) return;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reducedMotion) return;

    let raf = 0;
    const onMove = (e: PointerEvent) => {
      if (e.pointerType !== 'mouse') return;
      const nx = e.clientX / window.innerWidth - 0.5;
      const ny = e.clientY / window.innerHeight - 0.5;
      pointerRef.current = { x: nx, y: ny };
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        hero.style.setProperty('--pointer-x', `${(nx * 14).toFixed(2)}px`);
        hero.style.setProperty('--pointer-y', `${(ny * 10).toFixed(2)}px`);
      });
    };
    const onLeave = () => {
      pointerRef.current = { x: 0, y: 0 };
      cancelAnimationFrame(raf);
      hero.style.setProperty('--pointer-x', '0px');
      hero.style.setProperty('--pointer-y', '0px');
    };

    hero.addEventListener('pointermove', onMove);
    hero.addEventListener('pointerleave', onLeave);
    return () => {
      cancelAnimationFrame(raf);
      hero.removeEventListener('pointermove', onMove);
      hero.removeEventListener('pointerleave', onLeave);
    };
  }, []);

  // Reveal, in-view & chapter tracking observers scoped strictly to landing container
  useEffect(() => {
    const container = rootRef.current;
    if (!container || !('IntersectionObserver' in window)) return;

    const secObs = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting && entry.target.id) {
            setActiveSection(entry.target.id);
          }
        });
      },
      { threshold: 0.35 },
    );
    container
      .querySelectorAll('#examination, #evidence, #technology, #archive')
      .forEach((el) => secObs.observe(el));

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reducedMotion) {
      return () => {
        secObs.disconnect();
      };
    }

    container.classList.add('motion-ready');

    const revealObs = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add('visible');
            revealObs.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.1 },
    );
    container.querySelectorAll('.reveal').forEach((el) => revealObs.observe(el));

    const viewObs = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          entry.target.classList.toggle('in-view', entry.isIntersecting);
        });
      },
      { threshold: 0.08 },
    );
    container
      .querySelectorAll('.world-view, .orbital-scene, .dispatch')
      .forEach((el) => viewObs.observe(el));

    return () => {
      container.classList.remove('motion-ready');
      revealObs.disconnect();
      viewObs.disconnect();
      secObs.disconnect();
    };
  }, []);

  const closeHeroScan = () => {
    const restoreFocus = Boolean(
      heroScanPanelRef.current?.contains(document.activeElement),
    );
    setHeroScanOpen(false);
    if (restoreFocus) {
      heroScanTriggerRef.current?.focus();
    }
  };

  // Escape key closes mobile menu or hero scan panel
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (heroScanOpen) closeHeroScan();
        if (menuOpen) setMenuOpen(false);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [heroScanOpen, menuOpen]);

  const handleTabKeyDown = (e: KeyboardEvent, idx: number) => {
    let nextIdx: number | undefined;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
      nextIdx = (idx + 1) % EVIDENCE_TABS.length;
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
      nextIdx = (idx + EVIDENCE_TABS.length - 1) % EVIDENCE_TABS.length;
    } else if (e.key === 'Home') {
      nextIdx = 0;
    } else if (e.key === 'End') {
      nextIdx = EVIDENCE_TABS.length - 1;
    }
    if (nextIdx !== undefined) {
      e.preventDefault();
      const target = EVIDENCE_TABS[nextIdx];
      setActiveTabId(target.id);
      document.getElementById(`tab-${target.id}`)?.focus();
    }
  };

  const handleSelectHotspot = (id: string) => {
    setSelectedHotspotId(id);
    setZoomed(true);
  };

  return (
    <div
      ref={rootRef}
      className={`vl-landing-v2${demo ? ' has-demo' : ''}`}
      data-verilens-route="landing"
    >
      <a className="skip" href="#examination">
        Skip to forensic examination
      </a>

      <div className="header-stack">
        {demo && (
          <div className="demo-banner" role="status">
            DEMO — fixture data mode active. Results use controlled demonstration fixtures, not live web claims.
          </div>
        )}
        <header className={`site-header${headerScrolled ? ' scrolled' : ''}`}>
          <a className="brand" href="#home" aria-label="VeriLens AI home">
            <BrandCrest className="brand-crest" />
            <span>
              VERILENS <em>AI</em>
            </span>
          </a>

          <nav className={menuOpen ? 'open' : undefined} aria-label="Main navigation">
            <a href="#examination" onClick={() => setMenuOpen(false)}>
              Examination
            </a>
            <a href="#evidence" onClick={() => setMenuOpen(false)}>
              Intelligence
            </a>
            <a href="#technology" onClick={() => setMenuOpen(false)}>
              Technology
            </a>
            <a href="#archive" onClick={() => setMenuOpen(false)}>
              Archive
            </a>
            <a href="#verdict" onClick={() => setMenuOpen(false)}>
              Verdict
            </a>
            <Link
              className="nav-mobile-cta"
              to={startTo}
              state={startState}
              onClick={() => setMenuOpen(false)}
            >
              Start Investigation ↗
            </Link>
          </nav>

          <Link className="pill" to={startTo} state={startState}>
            Start Investigation <span aria-hidden="true">↗</span>
          </Link>

          <button
            type="button"
            className="menu-toggle"
            aria-expanded={menuOpen}
            aria-label={menuOpen ? 'Close navigation' : 'Open navigation'}
            onClick={() => setMenuOpen((o) => !o)}
          >
            {menuOpen ? '×' : '☰'}
          </button>
        </header>
      </div>

      <main>
        {/* SECTION 01 — THE AI INVESTIGATOR (PINNED MULTI-PLANE HERO) */}
        <div className="hero-journey" ref={heroJourneyRef}>
          <section
            className={`hero${heroScanOpen ? ' scanning' : ''}`}
            id="home"
            ref={heroRef}
            aria-label="VeriLens AI Hero"
          >
            <div className="hero-scene">
              <img
                className="scene-chamber"
                src={LANDING_ASSETS.heroBgChamber}
                alt=""
                fetchPriority="high"
              />
              <div className="horizon-drift" aria-hidden="true">
                <img
                  className="scene-horizon"
                  src={LANDING_ASSETS.heroHorizonStructure}
                  alt=""
                />
              </div>
              <div className="horizon-corona" aria-hidden="true" />
              <Suspense fallback={null}>
                <LazyForensicFieldCanvas
                  scrollProgressRef={scrollProgressRef}
                  pointerRef={pointerRef}
                  className="forensic-field"
                />
              </Suspense>
              <div className="robot-drift">
                <img
                  className="scene-robot"
                  src={LANDING_ASSETS.heroRobot}
                  alt="Autonomous obsidian titanium AI forensic investigation robot with sapphire multi-element optical lens array"
                />
                <button
                  ref={heroScanTriggerRef}
                  type="button"
                  className="ship-hotspot"
                  aria-controls="hero-unit-scan"
                  aria-expanded={heroScanOpen}
                  aria-label="Inspect VeriLens Sentinel investigation unit"
                  onClick={() => setHeroScanOpen((open) => !open)}
                >
                  <span className="hotspot-core">+</span>
                  <span className="hotspot-label">Inspect VL-01</span>
                </button>
              </div>
            </div>

            <div className="hero-shade" aria-hidden="true" />

            <aside
              ref={heroScanPanelRef}
              id="hero-unit-scan"
              className="ship-scan"
              hidden={!heroScanOpen}
              aria-label="Investigation unit telemetry"
            >
              <button
                type="button"
                className="scan-close"
                aria-label="Close unit inspection"
                onClick={closeHeroScan}
              >
                ×
              </button>
              <p className="eyebrow">{HERO_UNIT_SCAN.eyebrow}</p>
              <h2>{HERO_UNIT_SCAN.name}</h2>
              <p>{HERO_UNIT_SCAN.description}</p>
              <dl>
                {HERO_UNIT_SCAN.specs.map((spec) => (
                  <div key={spec.label}>
                    <dt>{spec.label}</dt>
                    <dd>{spec.value}</dd>
                  </div>
                ))}
              </dl>
              <a
                href="#technology"
                className="scan-continue"
                onClick={() => setHeroScanOpen(false)}
              >
                Open full hardware deck <span aria-hidden="true">↗</span>
              </a>
            </aside>

            <div className="hero-copy">
              <p className="eyebrow line">Autonomous misinformation forensics</p>
              <h1 aria-label="VeriLens AI — Truth. Beyond the Surface.">
                <HeroWordmark />
              </h1>
              <p className="hero-tagline">Truth. Beyond the surface.</p>
              <div className="hero-actions">
                <Link
                  className="outline-button primary"
                  to={startTo}
                  state={startState}
                >
                  Start Investigation <span aria-hidden="true">↗</span>
                </Link>
                <button
                  type="button"
                  className="outline-button"
                  onClick={() => {
                    setBriefingFrame(0);
                    setBriefingOpen(true);
                  }}
                >
                  <span className="play-icon" aria-hidden="true">▶</span> Watch briefing
                </button>
                {signedIn && (
                  <Link className="workspace-link" to="/dashboard">
                    View Dashboard <span aria-hidden="true">↗</span>
                  </Link>
                )}
              </div>
            </div>

            <aside className="hero-index" aria-label="Explore chapters">
              {CHAPTER_INDEX.map((ch) => (
                <a
                  key={ch.id}
                  href={`#${ch.id}`}
                  className={activeSection === ch.id ? 'active' : undefined}
                >
                  <span>{ch.index}</span> {ch.label}
                </a>
              ))}
            </aside>

            <div className="coordinates">
              <span className="crosshair" aria-hidden="true" />
              <p>
                Forensic array VL-01
                <br />
                <span>CLAIMS · URLS · IMAGES</span>
              </p>
            </div>

            <div className="flight-phase" aria-hidden="true">
              <span ref={phaseIndexRef}>01 / 03</span>
              <span ref={phaseLabelRef}>ACQUIRE</span>
            </div>

            <a className="scroll-cue" href="#examination">
              <span aria-hidden="true">◇</span>
              <i aria-hidden="true" />
              Scroll to investigate
            </a>

            <div className="hero-progress" aria-hidden="true" />
          </section>
        </div>

        {/* SECTION 02 — FORENSIC EXAMINATION */}
        <section className="intro chapter" id="examination" tabIndex={-1}>
          <div className="section-top">
            <span>02 / Forensic examination</span>
            <span className="status">
              <i aria-hidden="true" /> Optical pipeline ready
            </span>
          </div>

          <div className="intro-layout">
            <p className="eyebrow reveal">Inspect beneath the headline</p>
            <div>
              <h2 className="reveal">
                Every claim
                <br />
                <em>leaves a trace.</em>
              </h2>
              <div className="intro-bottom reveal">
                <p className="body-copy">
                  Submit a statement, news article, URL, or image. VeriLens AI
                  breaks down what is asserted, extracts embedded visual text
                  through EasyOCR, checks image authenticity signals, and
                  retrieves grounded context before forming a verdict.
                </p>
                <a className="text-link" href="#evidence">
                  Explore evidence intelligence <span aria-hidden="true">↗</span>
                </a>
              </div>
            </div>
          </div>

          <div className="world-view">
            <img
              src={LANDING_ASSETS.section02Observatory}
              alt="Monumental obsidian subterranean forensic observatory with concentric scanning rings over dark reflective water"
              loading="lazy"
              data-parallax="0.12"
            />
            <div className="world-vignette" aria-hidden="true" />
            <div className="world-caption">
              <span className="eyebrow">Multi-modal analysis</span>
              <h3>
                Read the signal.
                <br />
                <em>Verify the source.</em>
              </h3>
              <p>CHAMBER 01 / EVIDENCE RECONSTRUCTION</p>
            </div>
            <span className="image-marker">
              OCR: EasyOCR engine
              <br />
              Mode: Text · URL · Image
            </span>
          </div>

          <div className="world-facts">
            {EXAMINATION_PILLARS.map((item) => (
              <div key={item.index}>
                <span>{item.index}</span>
                <p>{item.text}</p>
              </div>
            ))}
          </div>
        </section>

        {/* SECTION 03 — EVIDENCE INTELLIGENCE */}
        <section className="intelligence chapter" id="evidence" tabIndex={-1}>
          <div className="section-top">
            <span>03 / Evidence intelligence</span>
            <span>Semantic retrieval &amp; NLI pipeline</span>
          </div>

          <div className="intelligence-split">
            <div className="intelligence-copy">
              <p className="eyebrow reveal">Structured verification</p>
              <h2 className="reveal">
                Evidence over
                <br />
                <em>assumptions.</em>
              </h2>
              <p className="body-copy reveal">
                Instead of relying on single-prompt guesses, VeriLens AI embeds
                claims with SentenceTransformers, queries ChromaDB vector memory,
                runs MCP-powered external fact-checking, and compares stances
                using DeBERTa natural language inference.
              </p>
              <a className="text-link reveal" href="#technology">
                Inspect hardware subsystems <span aria-hidden="true">↗</span>
              </a>
            </div>

            <div className="intelligence-visual">
              <div className="orbital-scene" aria-hidden="true">
                <div className="orbit orbit-one" />
                <div className="orbit orbit-two" />
                <div className="orbit orbit-three" />
              </div>
              <img
                className="portrait-figure"
                src={LANDING_ASSETS.section03RobotPortrait}
                alt="Front studio portrait of the matte obsidian titanium autonomous investigation robot with sapphire lens eye and ice-blue prism core"
                loading="lazy"
                data-parallax="0.08"
              />
              <div className="figure-label">
                <span className="crosshair" aria-hidden="true" />
                <p>
                  VERILENS SENTINEL
                  <br />
                  <span>State: Evidence synthesis</span>
                </p>
              </div>
            </div>
            <span className="giant-number" aria-hidden="true">
              03
            </span>
          </div>

          <div className="systems-block">
            <div
              className="system-tabs"
              role="tablist"
              aria-label="Evidence intelligence pipeline stages"
            >
              {EVIDENCE_TABS.map((tab, idx) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  id={`tab-${tab.id}`}
                  aria-selected={activeTabId === tab.id}
                  aria-controls="system-panel"
                  tabIndex={activeTabId === tab.id ? 0 : -1}
                  onClick={() => setActiveTabId(tab.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                >
                  <span>{tab.index}</span> {tab.label} <b aria-hidden="true">↗</b>
                </button>
              ))}
            </div>

            <div
              className="system-panel"
              id="system-panel"
              role="tabpanel"
              aria-labelledby={`tab-${activeTab.id}`}
              tabIndex={0}
            >
              <div className="system-visual">
                <Suspense fallback={null}>
                  <LazyEvidenceOrbCanvas mode={activeTab.id} />
                </Suspense>
                <span className="holo-label">{activeTab.telemetryLabel}</span>
              </div>
              <div className="system-description">
                <span className="eyebrow">{activeTab.kicker}</span>
                <h3>{activeTab.title}</h3>
                <p>{activeTab.description}</p>
                <ul className="module-tags">
                  {activeTab.modules.map((mod) => (
                    <li key={mod}>{mod}</li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>

        {/* SECTION 04 — INVESTIGATION TECHNOLOGY (INTERACTIVE HOTSPOT DECK) */}
        <section className="technology chapter" id="technology" tabIndex={-1}>
          <div className="section-top">
            <span>04 / Investigation technology</span>
            <span>Interactive subsystem inspection</span>
          </div>

          <div className="technology-heading">
            <p className="eyebrow reveal">Examine the architecture</p>
            <div>
              <h2 className="reveal">
                Intelligence, engineered
                <br />
                <em>for truth.</em>
              </h2>
            </div>
          </div>

          <div className="inspection-deck">
            <div className="inspection-stage">
              <div className="stage-grid" aria-hidden="true" />
              <div className="inspection-offset">
                <div
                  className="inspection-camera"
                  style={{
                    transformOrigin: `${activeHotspot.focusOriginX}% ${activeHotspot.focusOriginY}%`,
                    transform: zoomed
                      ? `scale(${activeHotspot.focusScale})`
                      : 'scale(1)',
                  }}
                >
                  <img
                    className="inspection-robot"
                    src={LANDING_ASSETS.heroRobot}
                    alt="Interactive VeriLens investigation robot subsystem schematic"
                    loading="lazy"
                  />
                  {ROBOT_HOTSPOTS.map((spot) => (
                    <button
                      key={spot.id}
                      type="button"
                      className="hotspot-button"
                      style={{ left: `${spot.x}%`, top: `${spot.y}%` }}
                      aria-pressed={selectedHotspotId === spot.id}
                      aria-label={`Inspect ${spot.index} ${spot.title}`}
                      onClick={() => handleSelectHotspot(spot.id)}
                    >
                      <span className="hotspot-ring">{spot.index}</span>
                    </button>
                  ))}
                </div>
              </div>
              <div className="stage-telemetry">
                <span>
                  Focus // {activeHotspot.index} · {activeHotspot.shortLabel}
                </span>
                {zoomed && (
                  <button
                    type="button"
                    className="reset-focus"
                    onClick={() => setZoomed(false)}
                  >
                    Reset view
                  </button>
                )}
              </div>
            </div>

            <aside className="inspection-panel" aria-live="polite">
              <div>
                <p className="eyebrow">
                  Subsystem {activeHotspot.index} / 0{ROBOT_HOTSPOTS.length}
                </p>
                <h3>{activeHotspot.title}</h3>
                <p className="inspection-subsystem">{activeHotspot.subsystem}</p>
                <p className="inspection-summary">{activeHotspot.summary}</p>
                <dl className="inspect-meta">
                  <div>
                    <dt>Stack</dt>
                    <dd>{activeHotspot.technology}</dd>
                  </div>
                  <div>
                    <dt>Role</dt>
                    <dd>{activeHotspot.role}</dd>
                  </div>
                  <div>
                    <dt>Output</dt>
                    <dd>{activeHotspot.output}</dd>
                  </div>
                </dl>
              </div>

              <div
                className="component-selector"
                role="group"
                aria-label="Select investigation robot subsystem"
              >
                {ROBOT_HOTSPOTS.map((spot) => (
                  <button
                    key={spot.id}
                    type="button"
                    aria-pressed={selectedHotspotId === spot.id}
                    onClick={() => handleSelectHotspot(spot.id)}
                  >
                    <span>{spot.index}</span>
                    {spot.shortLabel}
                  </button>
                ))}
              </div>
            </aside>
          </div>
        </section>

        {/* FIELD ARCHIVE GALLERY */}
        <section className="archive chapter" id="archive" tabIndex={-1}>
          <div className="section-top">
            <span>04B / Visual dossier</span>
            <span>Forensic imaging studies</span>
          </div>

          <div className="archive-heading">
            <h2 className="reveal">
              Clarity under <em>scrutiny.</em>
            </h2>
            <span className="eyebrow">Inspect plates</span>
          </div>

          <div className="archive-grid">
            {ARCHIVE_PLATES.map((plate) => (
              <button
                key={plate.id}
                type="button"
                className="archive-card"
                aria-label={`View ${plate.caption}`}
                onClick={() => setLightboxPlate(plate)}
              >
                <div className="archive-image-wrap">
                  <img src={plate.src} alt={plate.alt} loading="lazy" />
                </div>
                <span>
                  {plate.cardLabel} <b aria-hidden="true">↗</b>
                </span>
              </button>
            ))}
          </div>
        </section>

        {/* SECTION 05 — THE VERDICT */}
        <section className="dispatch chapter" id="verdict" tabIndex={-1}>
          <p className="eyebrow reveal">Confidence-based verdicts. Traceable evidence.</p>
          <h2 className="reveal">
            Question everything.
            <br />
            <em>Verify intelligently.</em>
          </h2>
          <Link
            className="outline-button primary reveal"
            to={startTo}
            state={startState}
          >
            Start Investigation <span aria-hidden="true">↗</span>
          </Link>
          <p className="dispatch-note">
            LangGraph · DeBERTa NLI · ChromaDB · MCP · Groq Reasoning
          </p>
          <div className="dispatch-ring" aria-hidden="true" />
        </section>

        {/* PRESERVED PRIVACY DISCLOSURES & PRODUCT LIMITATIONS */}
        <section className="privacy-notice" aria-labelledby="landing-privacy">
          <div className="privacy-notice-inner">
            <h2 id="landing-privacy">Limitations &amp; Privacy Notice</h2>
            <p>
              VeriLens AI helps investigate claims. Conclusions are limited to retrieved evidence, and the
              earliest retrieved date does not establish a claim’s origin. Image metadata may be absent or
              altered, and perceptual hashing checks only the authorized local index.
            </p>
            <p>
              Investigations and uploads are private to your account. Configured external providers may
              process submissions in live mode. Do not submit confidential secrets or personal data
              you do not wish processed.
            </p>
          </div>
        </section>
      </main>

      <footer>
        <a className="brand" href="#home">
          VERILENS <em>AI</em>
        </a>
        <p>© 2026 VeriLens AI — Evidence-First Forensic Verification.</p>
        <a href="#home">Return to top ↑</a>
      </footer>

      <BriefingModal
        open={briefingOpen}
        frameIndex={briefingFrame}
        onClose={() => setBriefingOpen(false)}
        onNext={() => {
          if (briefingFrame < TRANSMISSION_FRAMES.length - 1) {
            setBriefingFrame((i) => i + 1);
          } else {
            setBriefingOpen(false);
            document
              .getElementById('examination')
              ?.scrollIntoView({ behavior: 'smooth' });
          }
        }}
      />

      <LightboxModal plate={lightboxPlate} onClose={() => setLightboxPlate(null)} />
    </div>
  );
}
