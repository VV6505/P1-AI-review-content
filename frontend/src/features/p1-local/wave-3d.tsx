"use client";

import { useEffect, useRef } from "react";

type Wave3DCanvasProps = {
  paused?: boolean;
  theme?: "light" | "dark";
  className?: string;
};

/**
 * Lightweight 3D perspective rippling liquid-wave mesh for minimal video generation tiles.
 * Adapts to light/dark themes and respects `prefers-reduced-motion: reduce`.
 */
export function Wave3DCanvas({ paused = false, theme = "dark", className = "" }: Wave3DCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const isLight = theme === "light";

    const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    let reduceMotion = motionQuery.matches;
    const onMotionChange = (event: MediaQueryListEvent) => {
      reduceMotion = event.matches;
    };
    motionQuery.addEventListener("change", onMotionChange);

    let width = 0;
    let height = 0;
    let dpr = 1;

    function resize() {
      if (!canvas) return;
      const rect = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(1, Math.round(rect.width));
      height = Math.max(1, Math.round(rect.height));
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
    }

    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    const COLS = 44;
    const ROWS = 22;
    let rafId = 0;
    let startTs = performance.now();

    function draw(t: number) {
      if (!ctx || width <= 1 || height <= 1) return;
      ctx.save();
      ctx.scale(dpr, dpr);

      // Minimal studio backdrop (light pearlescent vs dark obsidian)
      const bg = ctx.createLinearGradient(0, 0, width, height);
      if (isLight) {
        bg.addColorStop(0, "#f7f8fd");
        bg.addColorStop(0.55, "#edf1fc");
        bg.addColorStop(1, "#f3f6fb");
      } else {
        bg.addColorStop(0, "#090b14");
        bg.addColorStop(0.55, "#0d1020");
        bg.addColorStop(1, "#070910");
      }
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, width, height);

      // Subtle atmospheric aura behind wave crest
      const aura = ctx.createRadialGradient(
        width * 0.5,
        height * 0.5,
        width * 0.04,
        width * 0.5,
        height * 0.5,
        Math.max(width, height) * 0.62,
      );
      if (isLight) {
        aura.addColorStop(0, "rgba(87, 89, 214, 0.16)");
        aura.addColorStop(0.5, "rgba(56, 189, 248, 0.09)");
        aura.addColorStop(1, "rgba(247, 248, 253, 0)");
      } else {
        aura.addColorStop(0, "rgba(104, 112, 255, 0.24)");
        aura.addColorStop(0.5, "rgba(56, 189, 248, 0.08)");
        aura.addColorStop(1, "rgba(7, 9, 16, 0)");
      }
      ctx.fillStyle = aura;
      ctx.fillRect(0, 0, width, height);

      const fov = Math.min(width, height) * 1.35;
      const camZ = 2.65;
      const camY = 0.92;
      const centerX = width * 0.5;
      const centerY = height * 0.52;

      // Render rows back-to-front for natural 3D depth layering
      for (let r = ROWS - 1; r >= 0; r -= 1) {
        const v = r / (ROWS - 1); // 0 = near, 1 = far
        const zWorld = -1.15 + v * 2.55;
        const depthFade = 1 - v * 0.78;
        const ptsX = new Float32Array(COLS);
        const ptsY = new Float32Array(COLS);
        let rowPeak = 0;

        for (let c = 0; c < COLS; c += 1) {
          const u = c / (COLS - 1);
          const xWorld = (u - 0.5) * 3.55;

          // Concentric 3D ripple + gentle travelling silk swell
          const dx = xWorld * 0.85;
          const dz = (zWorld - 0.1) * 1.05;
          const dist = Math.hypot(dx, dz);
          const ripple = Math.sin(dist * 6.2 - t * 2.1) * Math.exp(-dist * 0.72) * 0.22;
          const swellA = Math.sin(xWorld * 2.1 + t * 1.15 + v * 2.4) * 0.11;
          const swellB = Math.cos(zWorld * 2.6 - t * 0.85 - u * 1.8) * 0.08;
          const yWorld = ripple + swellA + swellB;
          if (yWorld > rowPeak) rowPeak = yWorld;

          const perspective = fov / (camZ + zWorld);
          ptsX[c] = centerX + xWorld * perspective;
          ptsY[c] = centerY + (camY - yWorld) * perspective * 0.52 - (1 - v) * height * 0.04;
        }

        // Translucent silk curtain under each ribbon for true 3D volume
        ctx.beginPath();
        ctx.moveTo(ptsX[0], ptsY[0]);
        for (let c = 1; c < COLS - 1; c += 1) {
          const xc = (ptsX[c] + ptsX[c + 1]) * 0.5;
          const yc = (ptsY[c] + ptsY[c + 1]) * 0.5;
          ctx.quadraticCurveTo(ptsX[c], ptsY[c], xc, yc);
        }
        ctx.lineTo(ptsX[COLS - 1], ptsY[COLS - 1]);
        ctx.lineTo(ptsX[COLS - 1], height + 10);
        ctx.lineTo(ptsX[0], height + 10);
        ctx.closePath();

        const fillAlpha = (isLight ? 0.055 : 0.045) * depthFade;
        ctx.fillStyle = isLight
          ? `rgba(87, 89, 214, ${fillAlpha.toFixed(3)})`
          : `rgba(99, 102, 241, ${fillAlpha.toFixed(3)})`;
        ctx.fill();

        // Luminous 3D wave ridge line
        ctx.beginPath();
        ctx.moveTo(ptsX[0], ptsY[0]);
        for (let c = 1; c < COLS - 1; c += 1) {
          const xc = (ptsX[c] + ptsX[c + 1]) * 0.5;
          const yc = (ptsY[c] + ptsY[c + 1]) * 0.5;
          ctx.quadraticCurveTo(ptsX[c], ptsY[c], xc, yc);
        }
        ctx.lineTo(ptsX[COLS - 1], ptsY[COLS - 1]);

        const hue = 232 - v * 34 + Math.min(22, Math.max(0, rowPeak * 52));
        const sat = isLight ? 76 : 88;
        const light = isLight
          ? 52 - Math.min(12, Math.max(0, rowPeak * 28))
          : 64 + Math.min(18, Math.max(0, rowPeak * 45));
        const baseAlpha = isLight ? (0.16 + 0.58 * depthFade) : (0.14 + 0.56 * depthFade);
        const strokeAlpha = baseAlpha * (0.72 + Math.min(0.28, Math.max(0, rowPeak * 0.9)));
        ctx.strokeStyle = `hsla(${hue.toFixed(1)}, ${sat}%, ${light.toFixed(1)}%, ${strokeAlpha.toFixed(3)})`;
        ctx.lineWidth = 0.75 + depthFade * 0.95;
        ctx.stroke();
      }

      // Soft bottom readability scrim
      const scrim = ctx.createLinearGradient(0, height * 0.62, 0, height);
      if (isLight) {
        scrim.addColorStop(0, "rgba(245, 247, 253, 0)");
        scrim.addColorStop(1, "rgba(245, 247, 253, 0.88)");
      } else {
        scrim.addColorStop(0, "rgba(7, 9, 16, 0)");
        scrim.addColorStop(1, "rgba(7, 9, 16, 0.72)");
      }
      ctx.fillStyle = scrim;
      ctx.fillRect(0, height * 0.62, width, height * 0.38);

      ctx.restore();
    }

    if (paused || reduceMotion) {
      draw(1.8);
    } else {
      startTs = performance.now();
      const loop = (now: number) => {
        if (reduceMotion) {
          draw(1.8);
          return;
        }
        draw((now - startTs) * 0.001);
        rafId = window.requestAnimationFrame(loop);
      };
      rafId = window.requestAnimationFrame(loop);
    }

    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      ro.disconnect();
      motionQuery.removeEventListener("change", onMotionChange);
    };
  }, [paused, theme]);

  return <canvas ref={canvasRef} className={className} aria-hidden="true" />;
}
