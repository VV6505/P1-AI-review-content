"use client";

import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";

/** One-shot entrance. No hidden SSR content and no work for reduced-motion users. */
export function Reveal({ children, className = "", delay = 0 }: {
  children: ReactNode;
  className?: string;
  delay?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = ref.current;
    if (!node || !window.IntersectionObserver) return;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let observer: IntersectionObserver | undefined;
    const sync = () => {
      observer?.disconnect();
      node.dataset.reveal = "visible";
      if (motion.matches) return;
      // Already-visible content should never flash out while hydration finishes.
      const rect = node.getBoundingClientRect();
      if (rect.top < window.innerHeight && rect.bottom > 0) return;
      node.dataset.reveal = "pending";
      observer = new IntersectionObserver(entries => {
        if (entries.some(entry => entry.isIntersecting)) {
          node.dataset.reveal = "visible";
          observer?.disconnect();
        }
      }, { threshold: 0, rootMargin: "0px 0px -32px 0px" });
      observer.observe(node);
    };
    sync();
    motion.addEventListener("change", sync);
    return () => { observer?.disconnect(); motion.removeEventListener("change", sync); };
  }, []);

  return <div ref={ref} className={`rl-reveal ${className}`.trim()}
    style={{ "--rl-delay": `${Math.max(0, Math.min(delay, 600))}ms` } as CSSProperties}>
    {children}
  </div>;
}
