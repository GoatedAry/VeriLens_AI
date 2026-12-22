import { lazy, Suspense, useEffect, useRef, useState, type RefObject } from 'react';
import { ArrowDown, ArrowRight, ArrowUpRight, ArrowUp, Menu, X } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { useAmbience, useMedia, useSaveData } from '../landing/motion';
import { Agents, Layers, Scan, LightField } from '../landing/Optics';
import '../landing/landing.css';

// Keep the poster visible when the optional renderer cannot be loaded.
const Lens = lazy<typeof import('../landing/Lens').default>(async () => {
  const posterOnly = { default: () => <></> };
  if (!window.WebGL2RenderingContext) return posterOnly;
  try {
    const gl = document.createElement('canvas').getContext('webgl2');
    if (!gl) return posterOnly;
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    return await import('../landing/Lens');
  } catch {
    return posterOnly;
  }
});

const chapters = [
  {
    id: 'investigation', label: 'Investigation', title: 'Trace the claim', accent: 'through sources.',
    text: 'VeriLens extracts checkable claims and follows retrieved sources. The timeline shows publication dates when available.',
    Artwork: Layers,
  },
  {
    id: 'agents', label: 'AI Workflow', title: 'One question.', accent: 'Three steps.',
    text: 'VeriLens finds relevant sources, compares their passages with the claim, and checks that findings cite the retrieved evidence.',
    Artwork: Agents,
  },
  {
    id: 'verification', label: 'Verification', title: 'See what the', accent: 'evidence supports.',
    text: 'Follow findings to their sources. See where evidence agrees, where it conflicts, and where it is insufficient.',
    Artwork: Scan,
  },
];

const navigation = [{ id: 'overview', label: 'Overview' }, ...chapters];
const investigationPath = '/investigations/new';

function Brand() {
  return (
    <a className="brand" href="#overview" aria-label="VeriLens AI home">
      <img src="/favicon.svg" alt="" width="40" height="40" />
      <span>VeriLens <span>AI</span></span>
    </a>
  );
}

function Start({ small = false, signedIn }: { small?: boolean; signedIn: boolean }) {
  const Icon = small ? ArrowUpRight : ArrowRight;
  return (
    <Link
      className={small ? 'start small' : 'start'}
      to={signedIn ? investigationPath : '/login'}
      state={signedIn ? undefined : { from: investigationPath }}
    >
      Start Investigation <Icon size={small ? 16 : 19} strokeWidth={1.7} aria-hidden="true" />
    </Link>
  );
}

function Header({ root, signedIn, demo }: {
  root: RefObject<HTMLDivElement | null>;
  signedIn: boolean;
  demo: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [active, setActive] = useState('overview');
  const menu = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!root.current || !window.IntersectionObserver) return;
    const sections = root.current.querySelectorAll('main section[id]');
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) setActive(entry.target.id);
      }
    }, { rootMargin: '-40% 0px -49%' });
    sections.forEach((node) => observer.observe(node));
    return () => observer.disconnect();
  }, [root]);

  return (
    <header
      className={expanded ? 'expanded' : undefined}
      onKeyDown={(event) => {
        if (expanded && event.key === 'Escape') {
          setExpanded(false);
          menu.current?.focus();
        }
      }}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setExpanded(false);
      }}
    >
      <a className="skip-link" href="#overview">Skip to content</a>
      {demo && (
        <div className="landing-demo" role="status">
          DEMO — fixture data mode active. Results use controlled demonstration fixtures, not live web claims.
        </div>
      )}
      <div className="bar" onClick={(event) => {
        if (event.target instanceof Element && event.target.closest('a')) setExpanded(false);
      }}>
        <Brand />
        <button
          type="button"
          className="menu"
          aria-label={expanded ? 'Close navigation' : 'Open navigation'}
          ref={menu}
          aria-controls="landing-navigation"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
        </button>
        <nav id="landing-navigation" aria-label="Overview navigation">
          {navigation.map(({ label, id }) => (
            <a
              key={id}
              href={'#' + id}
              aria-current={id === active ? 'location' : undefined}
            >
              {label}
            </a>
          ))}
        </nav>
        <Start small signedIn={signedIn} />
      </div>
    </header>
  );
}

function Hero({ reduced, signedIn }: { reduced: boolean; signedIn: boolean }) {
  const mobile = useMedia('(max-width: 760px), (pointer: coarse) and (max-height: 600px)');
  const saveData = useSaveData();
  const [fallback, setFallback] = useState(false);
  const [ready, setReady] = useState(false);
  const { playing, toggle } = useAmbience();
  const live = !mobile && !reduced && !saveData && !fallback;
  return (
    <section className="hero" id="overview" aria-labelledby="headline" tabIndex={-1}>
      <div className="scene" aria-hidden="true">
        <LightField />
        <div className={'optic' + (ready && live ? ' live' : '')}>
          <img fetchPriority="high" src="/lens.webp" alt="" />
          {live && (
            <Suspense fallback={null}>
              <Lens onReady={setReady} onFail={setFallback} />
            </Suspense>
          )}
        </div>
      </div>
      <div className="intro">
        <h1 id="headline">Truth is not given.<br /><em>It&apos;s investigated.</em></h1>
        <p>VeriLens AI investigates claims, compares sources, and shows what the evidence supports.</p>
        <div className="landing-actions">
          <Start signedIn={signedIn} />
          {signedIn && <Link to="/dashboard" className="workspace-link">View Dashboard</Link>}
        </div>
      </div>
      <div className="hero-base">
        <a href="#investigation">
          <span><ArrowDown size={16} strokeWidth={1.4} aria-hidden="true" /></span>Scroll to explore
        </a>
        <button type="button" onClick={() => void toggle()} className="sound" aria-pressed={playing}>
          <span aria-hidden="true">
            {[6, 13, 20, 11, 16, 7].map((height, index) => (
              <i key={index} style={{ height, animationDelay: -(index * .37) + 's' }} />
            ))}
          </span>
          Sound {playing ? 'on' : 'off'}
        </button>
      </div>
    </section>
  );
}

export function LandingPage() {
  const { user, appMode } = useAuth();
  const root = useRef<HTMLDivElement>(null);
  const reduced = useMedia('(prefers-reduced-motion: reduce)');
  const navigate = useNavigate();
  const signedIn = Boolean(user);

  useEffect(() => {
    const container = root.current;
    if (!container) return;
    if (window.location.hash) {
      const target = document.getElementById(window.location.hash.slice(1));
      if (target && container.contains(target)) target.scrollIntoView();
    } else if (window.scrollY !== 0) {
      window.scrollTo(0, 0);
    }
  }, []);

  useEffect(() => {
    const container = root.current;
    if (reduced || !container) return;
    let active = true;
    let cleanup: (() => void) | undefined;
    void import('../landing/scrollMotion').then(({ startScrollMotion }) => {
      if (active) {
        cleanup = startScrollMotion(container, (hash) => {
          const { pathname, search } = window.location;
          void navigate({ pathname, search, hash }, { preventScrollReset: true });
        });
      }
    }).catch(() => {
      // Native anchors and unanimated content remain available if motion cannot load.
    });
    return () => {
      active = false;
      cleanup?.();
    };
  }, [navigate, reduced]);

  return (
    <div ref={root} className="cinematic-landing" data-verilens-route="landing">
      <Header root={root} signedIn={signedIn} demo={appMode === 'demo'} />
      <main>
        <Hero reduced={reduced} signedIn={signedIn} />
        {chapters.map(({ id, label, title, accent, text, Artwork }) => (
          <section className="chapter" key={id} id={id} aria-labelledby={id + '-title'} tabIndex={-1}>
            <div className="copy">
              <span className="kicker">{label}</span>
              <h2 id={id + '-title'}>{title}<br /><em>{accent}</em></h2>
              <p>{text}</p>
            </div>
            <div className="art" aria-hidden="true"><Artwork /></div>
          </section>
        ))}
        <section className="closing" id="start" aria-labelledby="landing-start" tabIndex={-1}>
          <div className="ripple" aria-hidden="true">
            {[0, 1, 2, 3].map((index) => <i key={index} style={{ animationDelay: -index * 2 + 's' }} />)}
          </div>
          <div className="copy">
            <h2 id="landing-start">Start with <em>a claim.</em></h2>
            <Start signedIn={signedIn} />
          </div>
        </section>
        <section className="privacy" aria-labelledby="landing-privacy">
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
        </section>
      </main>
      <footer><Brand /><a href="#overview">Back to top <ArrowUp size={16} aria-hidden="true" /></a></footer>
    </div>
  );
}
