export type SceneDraft = {
  id: string;
  headline: string;
  badge: string;
  highlights: string[];
  subtitle: string;
  assetId: string;
  motion: string;
  layout?: string;
  statValue?: string;
};

export function hexLuminance(hex: string): number {
  const clean = hex.replace(/^#/, "");
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return 0;
  const [r, g, b] = [0, 2, 4].map(i => {
    const c = parseInt(clean.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrastOn(hex: string): string {
  return hexLuminance(hex) > 0.42 ? "#111827" : "#FFFFFF";
}

function mixHex(hexA: string, hexB: string, weight: number): string {
  const parse = (h: string): [number, number, number] => {
    const c = h.replace(/^#/, "");
    if (!/^[0-9a-fA-F]{6}$/.test(c)) return [17, 24, 39];
    return [parseInt(c.slice(0, 2), 16), parseInt(c.slice(2, 4), 16), parseInt(c.slice(4, 6), 16)];
  };
  const [r1, g1, b1] = parse(hexA);
  const [r2, g2, b2] = parse(hexB);
  const toH = (v: number) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0");
  return `#${toH(r1 * (1 - weight) + r2 * weight)}${toH(g1 * (1 - weight) + g2 * weight)}${toH(b1 * (1 - weight) + b2 * weight)}`.toUpperCase();
}

const VALID_PV_LAYOUTS = new Set(["hero-hook", "browser-focus", "split-checklist", "stat-callout", "compare-pricing", "cta-closer"]);
const PV_STAT_RE = /(\$\s*\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?\s*(?:M|K|B)\+|\d+(?:[.,]\d+)?\s*(?:triệu|nghìn|tỷ)\+?|\d+(?:[.,]\d+)?\s*%|\d+\+|24\/7)/i;
const PV_COMPARE_RE = /\b(vs|versus|so sánh|trước|sau|miễn phí|gói pro|bảng giá|chi phí|pricing|free)\b/i;
export const LAYOUT_SHORT_LABELS: Record<string, string> = {
  "hero-hook": "Hero",
  "browser-focus": "Demo lớn",
  "split-checklist": "Checklist",
  "stat-callout": "Số liệu",
  "compare-pricing": "2 cột",
  "cta-closer": "CTA",
};

function hexDistance(hexA: string, hexB: string): number {
  const parse = (h: string): [number, number, number] => {
    const c = h.replace(/^#/, "");
    if (!/^[0-9a-fA-F]{6}$/.test(c)) return [17, 24, 39];
    return [parseInt(c.slice(0, 2), 16), parseInt(c.slice(2, 4), 16), parseInt(c.slice(4, 6), 16)];
  };
  const [r1, g1, b1] = parse(hexA);
  const [r2, g2, b2] = parse(hexB);
  return Math.hypot(r1 - r2, g1 - g2, b1 - b2);
}

export function contrastRatioHex(hexA: string, hexB: string): number {
  const la = hexLuminance(hexA);
  const lb = hexLuminance(hexB);
  const hi = Math.max(la, lb);
  const lo = Math.min(la, lb);
  return (hi + 0.05) / (lo + 0.05);
}

type PreviewSurface = "base" | "swap" | "tinted" | "inverted";

export function resolvePreviewScenePlans(drafts: SceneDraft[]): Array<{ layout: string; surface: PreviewSurface; statValue: string | null }> {
  let prevLayout = "";
  let prevSurface: PreviewSurface = "base";
  const cycle = ["browser-focus", "split-checklist", "compare-pricing", "stat-callout"];
  return drafts.map((scene, idx) => {
    const textPool = `${scene.headline} ${scene.highlights.join(" ")} ${scene.subtitle}`;
    const explicitStat = (scene.statValue || "").trim();
    const statMatch = explicitStat || (PV_STAT_RE.exec(textPool)?.[1]?.replace(/triệu/i, "M").replace(/nghìn/i, "K") ?? "");
    const explicit = (scene.layout || "").trim().toLowerCase();
    const isLast = drafts.length > 1 && idx === drafts.length - 1;
    let layout = "hero-hook";
    if (explicit && explicit !== "auto" && VALID_PV_LAYOUTS.has(explicit)) {
      layout = explicit;
    } else if (idx === 0) {
      layout = scene.assetId ? "hero-hook" : "stat-callout";
    } else if (isLast) {
      layout = "cta-closer";
    } else if (PV_COMPARE_RE.test(textPool) && prevLayout !== "compare-pricing") {
      layout = "compare-pricing";
    } else if (statMatch && prevLayout !== "stat-callout") {
      layout = "stat-callout";
    } else {
      const pref = cycle[(idx - 1) % cycle.length];
      layout = pref !== prevLayout ? pref : cycle[idx % cycle.length];
    }
    let surface: PreviewSurface = "base";
    if (layout === "cta-closer") surface = "inverted";
    else if (layout === "stat-callout") surface = prevSurface !== "inverted" ? "inverted" : "tinted";
    else if (layout === "hero-hook") surface = "base";
    else if (layout === "compare-pricing") surface = prevSurface !== "swap" ? "swap" : "tinted";
    else if (layout === "split-checklist") surface = prevSurface !== "tinted" ? "tinted" : "swap";
    else surface = prevSurface === "base" ? "swap" : prevSurface === "swap" ? "tinted" : "base";
    prevLayout = layout;
    prevSurface = surface;
    return { layout, surface, statValue: statMatch || null };
  });
}

export function resolvePreviewSurface(bg: string, accent: string, card: string, surface: PreviewSurface) {
  if (surface === "base") return { bg, accent, card };
  const isLightCard = hexLuminance(card) > 0.42;
  const bgCardDistinct = hexDistance(bg, card) >= 20;
  if (surface === "tinted") {
    return { bg, accent, card: mixHex(card, accent, isLightCard ? 0.16 : 0.24) };
  }
  if (surface === "swap") {
    if (bgCardDistinct) return { bg: card, accent, card: bg };
    return { bg, accent, card: mixHex(card, accent, isLightCard ? 0.25 : 0.32) };
  }
  let chosenBg = bg;
  if (hexDistance(bg, accent) < 55 && hexDistance(card, accent) > hexDistance(bg, accent)) {
    chosenBg = card;
  } else if (bgCardDistinct && hexDistance(card, accent) >= 55) {
    chosenBg = card;
  }
  if (hexDistance(chosenBg, accent) < 40) {
    return { bg: chosenBg, accent, card: chosenBg === card ? bg : card };
  }
  return { bg: chosenBg, accent, card: accent };
}

