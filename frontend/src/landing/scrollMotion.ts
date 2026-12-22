import { gsap } from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import Lenis from 'lenis';
import 'lenis/dist/lenis.css';

gsap.registerPlugin(ScrollTrigger);
// A route can be left before its dynamic import settles.
ScrollTrigger.disable();

export function startScrollMotion(container: HTMLElement, setHash: (hash: string) => void) {
  ScrollTrigger.enable();
  // Only animate deliberate anchor jumps. Leave wheel and touch scrolling native.
  const lenis = new Lenis({ smoothWheel: false, autoRaf: true });
  const follow = (event: MouseEvent) => {
    if (!(event.target instanceof Element) || event.defaultPrevented || event.button !== 0 ||
        event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    const link = event.target.closest<HTMLAnchorElement>('a[href^="#"]');
    if (!link?.hash) return;
    const target = document.getElementById(link.hash.slice(1));
    if (!target || !container.contains(target)) return;
    event.preventDefault();
    if (window.location.hash !== link.hash) setHash(link.hash);
    lenis.scrollTo(target, {
      duration: 1.1,
      onComplete() {
        target.focus({ preventScroll: true });
      },
    });
  };

  const context = gsap.context(() => {
    container.querySelectorAll<HTMLElement>('.chapter, .closing').forEach((section) => {
      ScrollTrigger.create({
        trigger: section, start: 'top bottom', end: 'bottom top', toggleClass: 'in-view',
      });
      gsap.from(section.querySelector('.copy'), {
        opacity: 0, y: 36, duration: 1.1, ease: 'power2.out',
        scrollTrigger: { trigger: section, start: 'top 74%', once: true },
      });
      const art = section.querySelector('.art');
      if (art) {
        gsap.fromTo(art, { opacity: .1, y: 48 }, {
          opacity: 1, y: 0, ease: 'power1.out',
          scrollTrigger: { trigger: section, start: 'top bottom', end: 'top 25%', scrub: .45 },
        });
      }
    });
    gsap.to('.pane', {
      '--separation': 0, ease: 'sine.inOut',
      scrollTrigger: { trigger: '#investigation', start: 'top 90%', end: 'top 2%', scrub: .65 },
    });
  }, container);

  // Delegate above React's root so a mobile menu link can close before its default navigation is handled.
  document.addEventListener('click', follow);
  return () => {
    document.removeEventListener('click', follow);
    lenis.destroy();
    context.revert();
    ScrollTrigger.disable();
  };
}
