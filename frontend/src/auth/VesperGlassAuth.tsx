import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties, FormEvent, InputHTMLAttributes, PropsWithChildren, ReactNode } from "react";

export type AuthMode = "signin" | "signup" | "reset" | "recover" | "demo";
export type AuthRequest =
  | { mode: "signin"; email: string; password: string }
  | { mode: "signup"; name: string; email: string; password: string }
  | { mode: "reset"; email: string }
  | { mode: "recover"; password: string }
  | { mode: "demo"; userId: string; displayName: string };

interface VesperGlassAuthProps {
  initialMode: AuthMode;
  checking: boolean;
  error: string | null;
  onSubmit: (request: AuthRequest) => Promise<void | string>;
  onCancelRecovery: () => Promise<void>;
}

const copy = {
  signin: {
    title: ["Welcome", "back"],
    subtitle: "Sign in to your workspace.",
    action: "Sign in",
  },
  signup: {
    title: ["Create", "account"],
    subtitle: "Enter your details to get started.",
    action: "Create account",
  },
  reset: {
    title: ["Reset", "password"],
    subtitle: "Enter your email to request a reset link.",
    action: "Send reset link",
  },
  recover: {
    title: ["New", "password"],
    subtitle: "Choose a new password for your account.",
    action: "Update password",
  },
  demo: {
    title: ["Demo", "workspace"],
    subtitle: "Investigate with clearly labeled fixture data.",
    action: "Sign in (Demo Mode)",
  },
};

type FieldProps = {
  label: string;
  icon: FieldIcon;
} & Pick<InputHTMLAttributes<HTMLInputElement>, "name" | "type" | "autoComplete" | "placeholder" |
  "required" | "minLength" | "maxLength" | "defaultValue" | "disabled">;

function Field({ label, icon, type = "text", ...input }: FieldProps) {
  const id = useId();
  const [visible, setVisible] = useState(false);
  const secret = type === "password";

  return (
    <div className="vg-field">
      <label className="vg-label" htmlFor={id}>{label}</label>
      <span className="vg-input-wrap">
        <AuthIcon name={icon}/>
        <input id={id} required {...input} type={secret && visible ? "text" : type}/>
        {secret && (
          <button type="button" className="vg-eye" aria-label={`${visible ? "Hide" : "Show"} ${label.toLowerCase()}`}
            aria-controls={id} disabled={input.disabled} onClick={() => setVisible(!visible)}>
            <AuthIcon name={visible ? "eyeOff" : "eye"}/>
          </button>
        )}
      </span>
    </div>
  );
}

type TransitionPhase = "idle" | "exit" | "enter";
type Notice = { text: string; isError: boolean } | null;
const swapAt = 490;
const finishAt = 1020;

export function VesperGlassAuth({ initialMode, checking, error, onSubmit, onCancelRecovery }: VesperGlassAuthProps) {
  const [mode, setMode] = useState(initialMode);
  const [phase, setPhase] = useState<TransitionPhase>("idle");
  const [height, setHeight] = useState<number>();
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);
  const [secretVersion, clearSecrets] = useState(0);
  const drafts = useRef({ name: "", email: "" });
  const timers = useRef<number[]>([]);
  const locked = useRef(false);
  const mounted = useRef(true);
  const restoreFocus = useRef(false);
  const content = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const titleId = useId();
  const text = copy[mode];
  const switching = phase !== "idle";
  const disabled = busy || checking;
  const displayedNotice = notice ?? (error ? { text: error, isError: true } : null);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      timers.current.forEach(window.clearTimeout);
    };
  }, []);

  useLayoutEffect(() => {
    const node = content.current;
    if (!node) return;
    const measure = () => setHeight(node.offsetHeight);
    measure();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", measure);
      return () => window.removeEventListener("resize", measure);
    }
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [mode, notice, error]);

  useLayoutEffect(() => { content.current?.toggleAttribute("inert", switching); }, [switching]);

  useLayoutEffect(() => {
    if (switching || !restoreFocus.current) return;
    restoreFocus.current = false;
    if (document.activeElement === document.body || content.current?.contains(document.activeElement)) {
      heading.current?.focus({ preventScroll: true });
    }
  }, [mode, switching]);

  function switchMode(next: AuthMode) {
    if (locked.current || disabled || switching || next === mode) return;
    if (form.current) {
      const values = new FormData(form.current);
      drafts.current.email = String(values.get("email") ?? "");
      if (values.has("name")) drafts.current.name = String(values.get("name"));
    }
    restoreFocus.current = true;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setNotice(null);
      setMode(next);
      return;
    }
    locked.current = true;
    setPhase("exit");
    timers.current = [
      window.setTimeout(() => {
        setNotice(null);
        setMode(next);
        setPhase("enter");
      }, swapAt),
      window.setTimeout(() => {
        locked.current = false;
        timers.current = [];
        setPhase("idle");
      }, finishAt),
    ];
  }

  async function runAction(task: () => Promise<void | string>) {
    if (locked.current || disabled || switching) return;
    locked.current = true;
    setBusy(true);
    setNotice(null);
    try {
      const message = await task();
      if (mounted.current) {
        clearSecrets(version => version + 1);
        setNotice(message ? { text: message, isError: false } : null);
      }
    } catch (failure) {
      if (mounted.current) {
        const message = failure instanceof Error && failure.message ? failure.message : "Something went wrong. Please try again.";
        setNotice({ text: message, isError: true });
      }
    } finally {
      locked.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (locked.current || disabled || switching) return;
    const values = new FormData(event.currentTarget);
    const email = String(values.get("email") ?? "").trim();
    const password = String(values.get("password") ?? "");

    if (mode === "signup" || mode === "recover") {
      const confirmation = event.currentTarget.elements.namedItem("confirmation") as HTMLInputElement;
      if (confirmation.value !== password) {
        confirmation.setCustomValidity("Enter the same password in both fields.");
        confirmation.reportValidity();
        setNotice({ text: "Enter the same password in both fields.", isError: true });
        return;
      }
    }

    void runAction(() => {
      switch (mode) {
        case "signup": return onSubmit({ mode, email, password, name: String(values.get("name") ?? "").trim() });
        case "signin": return onSubmit({ mode, email, password });
        case "reset": return onSubmit({ mode, email });
        case "recover": return onSubmit({ mode, password });
        case "demo": return onSubmit({
          mode,
          userId: String(values.get("userId") ?? "").trim(),
          displayName: String(values.get("displayName") ?? "").trim(),
        });
      }
    });
  }

  return (
    <TiltStage>
      <section className="vg-card" aria-labelledby={titleId} data-phase={phase} data-mode={mode} data-switching={switching}>
        <GlassOptics/>
        <div className="vg-viewport" style={{ height }}>
          <div ref={content} className="vg-content">
            <header className="vg-head">
              <div className="vg-emblem"><img src="/favicon.svg" alt="" width="24" height="24"/><span>VeriLens AI</span></div>
              <h1 ref={heading} className="vg-title" id={titleId} tabIndex={-1}>{text.title[0]} <em>{text.title[1]}</em></h1>
              <p className="vg-subtitle">{text.subtitle}</p>
            </header>
            <form ref={form} key={mode} className="vg-form" aria-label={text.action} aria-busy={disabled}
              onSubmit={submit} onInput={event => {
                const confirmation = event.currentTarget.elements.namedItem("confirmation") as HTMLInputElement | null;
                confirmation?.setCustomValidity("");
                if (notice) setNotice(null);
              }}>
              {mode === "signup" && (
                <Field label="Full name (optional)" icon="person" name="name" autoComplete="name"
                  placeholder="Your full name" defaultValue={drafts.current.name} required={false} disabled={disabled}/>
              )}
              {mode !== "recover" && mode !== "demo" && (
                <Field label="Email address" icon="mail" name="email" type="email" autoComplete={mode === "signin" ? "username" : "email"}
                  placeholder="you@example.com" defaultValue={drafts.current.email} disabled={disabled}/>
              )}
              {mode === "demo" && <>
                <Field label="Demo User ID" icon="person" name="userId" defaultValue="demo-analyst-1" minLength={3} maxLength={64} disabled={disabled}/>
                <Field label="Display Name" icon="person" name="displayName" defaultValue="Demo Analyst" maxLength={100} disabled={disabled}/>
              </>}
              {mode === "signin" && (
                <Field key={secretVersion} label="Password" icon="lock" name="password" type="password"
                  autoComplete="current-password" placeholder="Enter your password" disabled={disabled}/>
              )}
              {(mode === "signup" || mode === "recover") && (
                <div className="vg-pair" key={secretVersion}>
                  <Field label={mode === "recover" ? "New password" : "Password"} icon="lock" name="password"
                    type="password" autoComplete="new-password" placeholder="Password" minLength={6} disabled={disabled}/>
                  <Field label="Confirm password" icon="lock" name="confirmation" type="password"
                    autoComplete="new-password" placeholder="Confirm" minLength={6} disabled={disabled}/>
                </div>
              )}
              {mode === "signin" && (
                <div className="vg-options">
                  <button type="button" className="vg-text-button" onClick={() => switchMode("reset")} disabled={disabled}>Forgot password?</button>
                </div>
              )}
              <button type="submit" className="vg-submit" disabled={disabled}>
                <span>{busy ? "Please wait…" : checking ? "Checking session…" : text.action}</span><AuthIcon name="arrow"/>
              </button>
            </form>
            {displayedNotice && (
              <div className="vg-status" role={displayedNotice.isError ? "alert" : "status"} data-error={displayedNotice.isError}>
                {displayedNotice.text}
              </div>
            )}
            {mode === "recover" && (
              <p className="vg-switch">
                <button className="vg-text-button" type="button" disabled={disabled}
                  onClick={() => void runAction(onCancelRecovery)}>Cancel recovery</button>
              </p>
            )}
            {mode !== "demo" && mode !== "recover" && (
              <p className="vg-switch">
                {mode === "signin" ? "New to VeriLens AI?" : mode === "signup" ? "Already have an account?" : "Remember your password?"}{" "}
                <button className="vg-text-button" type="button" disabled={disabled}
                  onClick={() => switchMode(mode === "signin" ? "signup" : "signin")}>
                  {mode === "signin" ? "Sign up" : "Sign in"}
                </button>
              </p>
            )}
          </div>
        </div>
      </section>
    </TiltStage>
  );
}

interface TiltStageProps extends PropsWithChildren {
  tiltStrength?: number;
  glareStrength?: number;
}

const poseProperties = ["--vg-pitch", "--vg-yaw", "--vg-light-x", "--vg-light-y", "--vg-light-pitch", "--vg-light-yaw"];

function normalizedStrength(value: number) {
  return Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : 0;
}

function TiltStage({ children, tiltStrength = 0.7, glareStrength = 0.75 }: TiltStageProps) {
  const ref = useRef<HTMLDivElement>(null);
  const lastPoint = useRef<{ x: number; y: number } | null>(null);
  const tilt = normalizedStrength(tiltStrength);
  const glare = normalizedStrength(glareStrength);

  useLayoutEffect(() => {
    const stage = ref.current!;
    let frame = 0;

    function reset() {
      cancelAnimationFrame(frame);
      frame = 0;
      lastPoint.current = null;
      for (const name of poseProperties) stage.style.removeProperty(name);
    }

    if (tilt === 0 && glare === 0) {
      reset();
      return;
    }

    const canFollow = window.matchMedia?.("(any-hover: hover) and (any-pointer: fine) and (prefers-reduced-motion: no-preference)");

    function draw() {
      frame = 0;
      const point = lastPoint.current;
      if (!point) return;
      // Measure the stationary stage. The projected edges move under the pointer.
      const rect = stage.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const u = Math.max(0, Math.min(1, (point.x - rect.left) / rect.width));
      const v = Math.max(0, Math.min(1, (point.y - rect.top) / rect.height));
      const pitch = (.5 - v) * 18;
      const yaw = (u - .5) * 26;
      stage.style.setProperty("--vg-pitch", (pitch * tilt).toFixed(2) + "deg");
      stage.style.setProperty("--vg-yaw", (yaw * tilt).toFixed(2) + "deg");
      stage.style.setProperty("--vg-light-pitch", (pitch * glare).toFixed(2) + "deg");
      stage.style.setProperty("--vg-light-yaw", (yaw * glare).toFixed(2) + "deg");
      stage.style.setProperty("--vg-light-x", (27 + (u * 100 - 27) * glare).toFixed(1) + "%");
      stage.style.setProperty("--vg-light-y", (33 + (v * 100 - 33) * glare).toFixed(1) + "%");
    }

    function move(event: PointerEvent) {
      if (event.pointerType === "touch" || !canFollow?.matches) {
        reset();
        return;
      }
      lastPoint.current = { x: event.clientX, y: event.clientY };
      if (!frame) frame = requestAnimationFrame(draw);
    }

    // Keep a hovered card in sync when the host adjusts either strength live.
    if (canFollow?.matches) draw();
    else reset();
    stage.addEventListener("pointermove", move);
    stage.addEventListener("pointerleave", reset);
    stage.addEventListener("pointercancel", reset);
    window.addEventListener("blur", reset);
    canFollow?.addEventListener("change", reset);
    return () => {
      cancelAnimationFrame(frame);
      stage.removeEventListener("pointermove", move);
      stage.removeEventListener("pointerleave", reset);
      stage.removeEventListener("pointercancel", reset);
      window.removeEventListener("blur", reset);
      canFollow?.removeEventListener("change", reset);
    };
  }, [tilt, glare]);

  return <div className="vg-stage" ref={ref} style={{ "--vg-glare-strength": glare } as CSSProperties}>{children}</div>;
}

// Fixed-radius corners and a 45-degree cut stay true as the form changes height.
function lensPath(w: number, h: number, cut: number, inset = 1) {
  const x = w - inset, y = h - inset;
  const radius = Math.max(4, 25 - inset);
  const bevel = 7;
  const notch = cut + inset * (Math.SQRT2 - 1);
  return [
    `M ${notch + bevel} ${inset}`, `H ${x - radius}`, `Q ${x} ${inset} ${x} ${inset + radius}`,
    `V ${h - notch - bevel}`, `Q ${x} ${h - notch} ${x - bevel} ${h - notch + bevel}`,
    `L ${w - notch + bevel} ${y - bevel}`, `Q ${w - notch} ${y} ${w - notch - bevel} ${y}`,
    `H ${inset + radius}`, `Q ${inset} ${y} ${inset} ${y - radius}`,
    `V ${notch + bevel}`, `Q ${inset} ${notch} ${inset + bevel} ${notch - bevel}`,
    `L ${notch - bevel} ${inset + bevel}`, `Q ${notch} ${inset} ${notch + bevel} ${inset} Z`,
  ].join(" ");
}

const fragment = "M 17 2 H 47 Q 56 2 49 9 L 10 48 Q 2 56 2 46 V 18 Q 2 2 17 2 Z";

function GlassOptics() {
  const ref = useRef<HTMLDivElement>(null);
  const id = "vesper-" + useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const [[width, height], setSize] = useState([450, 540]);
  useLayoutEffect(() => {
    const element = ref.current!;
    const measure = () => {
      const w = element.clientWidth, h = element.clientHeight;
      if (!w || !h) return;
      setSize(previous => previous[0] === w && previous[1] === h ? previous : [w, h]);
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const cut = Math.min(69, width * 0.155);
  const perimeter = lensPath(width, height, cut);
  const bevel = Math.min(14, width * .029);
  const innerEdge = lensPath(width, height, cut, bevel);
  const lensEdge = perimeter + " " + innerEdge;
  return (
    <div className="vg-optics" ref={ref} aria-hidden="true" style={{ "--vg-shard-size": (cut - 6) + "px" } as CSSProperties}>
      <svg className="vg-defs" width="0" height="0" focusable="false">
        <defs>
          <clipPath id={id + "-shape"}><path d={perimeter} /></clipPath>
          <clipPath id={id + "-core"}><path d={innerEdge} /></clipPath>
          <clipPath id={id + "-edge"}><path d={lensEdge} clipRule="evenodd" /></clipPath>
          <filter id={id + "-bend"} x="-12%" y="-12%" width="124%" height="124%" colorInterpolationFilters="sRGB">
            <feTurbulence type="fractalNoise" baseFrequency=".011 .016" numOctaves="2" seed="7" result="surface" />
            <feDisplacementMap in="SourceGraphic" in2="surface" scale="46" xChannelSelector="R" yChannelSelector="G" />
          </filter>
          <linearGradient id={id + "-rim"} x1="0" y1="0" x2="1" y2="1" gradientUnits="objectBoundingBox">
            <stop stopColor="#e2f3ff" stopOpacity=".95" /><stop offset=".15" stopColor="#c1d6ee" stopOpacity=".64" />
            <stop offset=".37" stopColor="#8598b0" stopOpacity=".24" /><stop offset=".52" stopColor="#d4ebff" stopOpacity=".74" />
            <stop offset=".68" stopColor="#556984" stopOpacity=".14" /><stop offset=".87" stopColor="#abc7eb" stopOpacity=".65" />
            <stop offset="1" stopColor="#ddf0ff" stopOpacity=".95" />
          </linearGradient>
          <linearGradient id={id + "-gem"} x1=".08" y1="0" x2=".86" y2="1" gradientUnits="objectBoundingBox">
            <stop stopColor="#e1f2ff" stopOpacity=".42" /><stop offset=".17" stopColor="#b6d4f9" stopOpacity=".29" />
            <stop offset=".41" stopColor="#334e79" stopOpacity=".45" /><stop offset=".70" stopColor="#779bd1" stopOpacity=".22" />
            <stop offset=".84" stopColor="#d1e1f6" stopOpacity=".80" /><stop offset="1" stopColor="#d9eeff" stopOpacity=".36" />
          </linearGradient>
        </defs>
      </svg>
      <svg className="vg-back-rim" width="100%" height="100%" focusable="false">
        <path d={perimeter} fill="none" stroke="#091831" strokeWidth="3.2" />
        <path d={perimeter} fill="none" stroke={`url(#${id}-rim)`} strokeWidth="1" opacity=".65" />
      </svg>
      <div className="vg-shell" style={{ clipPath: `url(#${id}-core)` }} />
      <div className="vg-bent-light" style={{ clipPath: `url(#${id}-edge)`, backdropFilter: `url(#${id}-bend)` }} />
      <svg className="vg-glaze" width="100%" height="100%" focusable="false">
        <path d={perimeter} fill={`url(#${id}-gem)`} opacity=".21" />
        <path d={lensEdge} fillRule="evenodd" fill={`url(#${id}-gem)`} opacity=".48" />
        <path className="vg-bevel-glint" d={lensPath(width, height, cut, bevel * .34)} fill="none"
          stroke={`url(#${id}-rim)`} strokeWidth={bevel * .28} opacity=".48" />
      </svg>
      <div className="vg-face" style={{ clipPath: `url(#${id}-shape)` }}>
        <div className="vg-reflections" />
      </div>
      <div className="vg-refraction" style={{ clipPath: `url(#${id}-edge)` }} />
      <svg className="vg-rim" width="100%" height="100%" focusable="false">
        <path d={perimeter} fill="none" stroke={`url(#${id}-rim)`} strokeWidth="1.45" />
        <path d={innerEdge} fill="none" stroke={`url(#${id}-rim)`} strokeOpacity=".34" strokeWidth=".8" />
      </svg>
      {(["tl", "br"] as const).map(corner => (
        <div key={corner} className={`vg-shard vg-shard--${corner}`}>
          <svg viewBox="0 0 56 56" focusable="false">
            <path d={fragment} fill={`url(#${id}-gem)`} stroke={`url(#${id}-rim)`} strokeWidth="1.25" />
            <path d="M 6 35 V 18 Q 6 6 18 6 H 34" fill="none" stroke="#e5f5ff" strokeOpacity=".37" strokeWidth=".75" />
          </svg>
        </div>
      ))}
      <div className="vg-ripple-mask" style={{ clipPath: `url(#${id}-shape)` }}><div className="vg-ripple" /></div>
    </div>
  );
}

const strokeIcons = {
  mail: <><rect x="3" y="5" width="18" height="14" rx="3"/><path d="m4.5 7 6.4 5a1.8 1.8 0 0 0 2.2 0l6.4-5"/></>,
  lock: <><rect x="4.5" y="10" width="15" height="11" rx="3"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/></>,
  person: <><circle cx="12" cy="8" r="3.5"/><path d="M4.5 20v-1.3c0-3 3.4-5.4 7.5-5.4s7.5 2.4 7.5 5.4V20"/></>,
  eye: <><path d="M2 12s3.4-6.4 10-6.4S22 12 22 12s-3.4 6.4-10 6.4S2 12 2 12Z"/><circle cx="12" cy="12" r="2.5"/></>,
  eyeOff: <><path d="m3 3 18 18M9.6 5.9A12 12 0 0 1 12 5.6c6.6 0 10 6.4 10 6.4a16 16 0 0 1-3.1 3.8M6.1 7A17.4 17.4 0 0 0 2 12s3.4 6.4 10 6.4a11.6 11.6 0 0 0 5.1-1.3"/></>,
  arrow: <><path d="M4 12h15m-6-6 6 6-6 6"/></>,
} satisfies Record<string, ReactNode>;

type FieldIcon = "mail" | "lock" | "person";

function AuthIcon({ name }: { name: keyof typeof strokeIcons }) {
  return <svg aria-hidden="true" focusable="false" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">{strokeIcons[name]}</svg>;
}
