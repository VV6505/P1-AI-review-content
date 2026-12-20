export type TemplateDurationOption = {
  seconds: number;
  labelVi: string;
  labelEn: string;
  formatLength?: string;
};

export type TemplateCapability = {
  usesGenericColors: boolean;
  usesRatioPicker: boolean;
  lockedRatio?: "16:9" | "9:16";
  defaultRatio?: "16:9" | "9:16";
  usesTransition: boolean;
  usesCaptionStyle: boolean;
  usesTtsVoice: boolean;
  audioModeToggle?: boolean;
  supportsLanguage?: boolean;
  audioBadge?: string;
  defaultDuration: number;
  durationOptions: readonly TemplateDurationOption[];
  usesSharedScript: boolean;
  usesSceneEditor: boolean;
  defaultIncludeProductDemo?: boolean;
};

const CLASSIC_DURATION_OPTIONS: readonly TemplateDurationOption[] = [
  { seconds: 35, labelVi: "~35s · Gọn", labelEn: "~35s · Concise" },
  { seconds: 42, labelVi: "~42s · Chuẩn", labelEn: "~42s · Standard" },
  { seconds: 50, labelVi: "~50s · Chi tiết", labelEn: "~50s · Detailed" },
];

const CLASSIC_CAPABILITY: TemplateCapability = {
  usesGenericColors: true,
  usesRatioPicker: true,
  usesTransition: true,
  usesCaptionStyle: true,
  usesTtsVoice: true,
  defaultDuration: 42,
  durationOptions: CLASSIC_DURATION_OPTIONS,
  usesSharedScript: true,
  usesSceneEditor: true,
  defaultIncludeProductDemo: true,
};

export const TEMPLATE_CAPABILITIES: Record<string, TemplateCapability> = {
  "offset-shadow": CLASSIC_CAPABILITY,
  "offset-shadow-lite": CLASSIC_CAPABILITY,
  "social-media": {
    ...CLASSIC_CAPABILITY,
    defaultDuration: 40,
    durationOptions: [
      { seconds: 30, labelVi: "~30s · Nhanh", labelEn: "~30s · Fast" },
      { seconds: 40, labelVi: "~40s · Chuẩn", labelEn: "~40s · Standard" },
      { seconds: 48, labelVi: "~48s · Chi tiết", labelEn: "~48s · Detailed" },
    ],
  },
  "review-pro": {
    ...CLASSIC_CAPABILITY,
    defaultRatio: "9:16",
    defaultDuration: 45,
    durationOptions: [
      { seconds: 35, labelVi: "~35s · Gọn", labelEn: "~35s · Concise" },
      { seconds: 45, labelVi: "~45s · Chuẩn", labelEn: "~45s · Standard" },
      { seconds: 55, labelVi: "~55s · Đầy đủ", labelEn: "~55s · Full" },
    ],
  },
  "product-spotlight": {
    ...CLASSIC_CAPABILITY,
    defaultRatio: "9:16",
    usesGenericColors: false,
    usesCaptionStyle: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: undefined,
    defaultDuration: 30,
    durationOptions: [{ seconds: 30, labelVi: "~30s · Sản phẩm & 3 điểm nổi bật", labelEn: "~30s · Product & 3 highlights" }],
  },
  "kinetic-promo": {
    usesGenericColors: false,
    usesRatioPicker: true,
    usesTransition: false,
    usesCaptionStyle: false,
    usesTtsVoice: true,
    audioModeToggle: true,
    defaultDuration: 26,
    durationOptions: [
      { seconds: 19, labelVi: "~19s · 7 beat", labelEn: "~19s · 7 beats", formatLength: "fast" },
      { seconds: 26, labelVi: "~26s · 9 beat", labelEn: "~26s · 9 beats", formatLength: "standard" },
      { seconds: 35, labelVi: "~35s · 11 beat", labelEn: "~35s · 11 beats", formatLength: "full" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: false,
  },
  "modular-saas": {
    usesGenericColors: false,
    usesRatioPicker: false,
    lockedRatio: "16:9",
    defaultRatio: "16:9",
    usesTransition: false,
    usesCaptionStyle: false,
    usesTtsVoice: true,
    audioModeToggle: true,
    defaultDuration: 36,
    durationOptions: [
      { seconds: 26, labelVi: "~26s · 6 cảnh", labelEn: "~26s · 6 scenes", formatLength: "short" },
      { seconds: 36, labelVi: "~36s · 8 cảnh", labelEn: "~36s · 8 scenes", formatLength: "standard" },
      { seconds: 48, labelVi: "~48s · 11 cảnh", labelEn: "~48s · 11 scenes", formatLength: "full" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: true,
  },
  "stomp-typo": {
    usesGenericColors: false,
    usesRatioPicker: true,
    defaultRatio: "16:9",
    usesTransition: false,
    usesCaptionStyle: false,
    usesTtsVoice: true,
    audioModeToggle: true,
    supportsLanguage: true,
    defaultDuration: 16,
    durationOptions: [
      { seconds: 11, labelVi: "~11s · 7 beat", labelEn: "~11s · 7 beats", formatLength: "teaser" },
      { seconds: 16, labelVi: "~16s · 10 beat", labelEn: "~16s · 10 beats", formatLength: "ads" },
      { seconds: 22, labelVi: "~22s · 13 beat", labelEn: "~22s · 13 beats", formatLength: "showcase" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: false,
  },
  "swiss-lab": {
    usesGenericColors: false,
    usesRatioPicker: false,
    lockedRatio: "9:16",
    defaultRatio: "9:16",
    usesTransition: false,
    usesCaptionStyle: false,
    usesTtsVoice: true,
    audioModeToggle: true,
    supportsLanguage: true,
    defaultDuration: 15,
    durationOptions: [
      { seconds: 11, labelVi: "~11s · 6 cảnh", labelEn: "~11s · 6 scenes", formatLength: "fast" },
      { seconds: 15, labelVi: "~15s · 9 cảnh", labelEn: "~15s · 9 scenes", formatLength: "standard" },
      { seconds: 19, labelVi: "~19s · 10 cảnh", labelEn: "~19s · 10 scenes", formatLength: "full" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: false,
  },
  "modular-composer": {
    usesGenericColors: false,
    usesRatioPicker: true,
    defaultRatio: "9:16",
    usesTransition: true,
    usesCaptionStyle: false,
    usesTtsVoice: true,
    audioModeToggle: true,
    defaultDuration: 18,
    durationOptions: [
      { seconds: 14, labelVi: "~14s · 4 cảnh", labelEn: "~14s · 4 scenes", formatLength: "short" },
      { seconds: 18, labelVi: "~18s · 5 cảnh", labelEn: "~18s · 5 scenes", formatLength: "standard" },
      { seconds: 24, labelVi: "~24s · 6 cảnh", labelEn: "~24s · 6 scenes", formatLength: "full" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: true,
  },
  "music-mv": {
    usesGenericColors: false,
    usesRatioPicker: true,
    defaultRatio: "9:16",
    usesTransition: false,
    usesCaptionStyle: false,
    usesTtsVoice: false,
    supportsLanguage: true,
    audioBadge: "Bài hát AI có Vocal / Nhạc upload · Karaoke từng từ",
    defaultDuration: 30,
    durationOptions: [
      { seconds: 30, labelVi: "~30s · Nhanh (~480 credits)", labelEn: "~30s · Short (~480 credits)", formatLength: "short" },
      { seconds: 60, labelVi: "~60s · Đầy đủ (~900 credits)", labelEn: "~60s · Full (~900 credits)", formatLength: "full" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: false,
  },
  "explainer-host": {
    usesGenericColors: false,
    usesRatioPicker: true,
    defaultRatio: "9:16",
    usesTransition: false,
    usesCaptionStyle: false,
    usesTtsVoice: true,
    audioModeToggle: true,
    supportsLanguage: true,
    defaultDuration: 36,
    durationOptions: [
      { seconds: 26, labelVi: "~26s · 6 cảnh", labelEn: "~26s · 6 scenes", formatLength: "short" },
      { seconds: 36, labelVi: "~36s · 8 cảnh", labelEn: "~36s · 8 scenes", formatLength: "standard" },
      { seconds: 45, labelVi: "~45s · 9 cảnh", labelEn: "~45s · 9 scenes", formatLength: "full" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: true,
  },
  "brand-ribbon": {
    usesGenericColors: false,
    usesRatioPicker: true,
    defaultRatio: "16:9",
    usesTransition: false,
    usesCaptionStyle: false,
    usesTtsVoice: true,
    audioModeToggle: true,
    supportsLanguage: true,
    defaultDuration: 36,
    durationOptions: [
      { seconds: 22, labelVi: "~22s · 5 cảnh gọn", labelEn: "~22s · 5 scenes", formatLength: "short" },
      { seconds: 36, labelVi: "~36s · 8 cảnh chuẩn", labelEn: "~36s · 8 scenes", formatLength: "standard" },
      { seconds: 45, labelVi: "~45s · 8 cảnh sâu", labelEn: "~45s · 8 scenes full", formatLength: "full" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: false,
  },
  "light-grunge": {
    usesGenericColors: false,
    usesRatioPicker: true,
    defaultRatio: "9:16",
    usesTransition: false,
    usesCaptionStyle: false,
    usesTtsVoice: true,
    audioModeToggle: true,
    supportsLanguage: true,
    defaultDuration: 36,
    durationOptions: [
      { seconds: 22, labelVi: "~22s · 6 cảnh gọn", labelEn: "~22s · 6 scenes", formatLength: "short" },
      { seconds: 36, labelVi: "~36s · 8 cảnh chuẩn", labelEn: "~36s · 8 scenes", formatLength: "standard" },
      { seconds: 45, labelVi: "~45s · 10 cảnh đầy đủ", labelEn: "~45s · 10 scenes", formatLength: "full" },
    ],
    usesSharedScript: false,
    usesSceneEditor: false,
    defaultIncludeProductDemo: false,
  },
  "dem-nguoc": {
    ...CLASSIC_CAPABILITY,
    usesGenericColors: false,
    usesTransition: false,
    usesCaptionStyle: false,
    usesSceneEditor: false,
  },
  "ban-tin": {
    ...CLASSIC_CAPABILITY,
    usesGenericColors: false,
    usesTransition: false,
    usesCaptionStyle: false,
    usesSceneEditor: false,
  },
  "neon": {
    ...CLASSIC_CAPABILITY,
    usesGenericColors: false,
    usesTransition: false,
    usesCaptionStyle: false,
    usesSceneEditor: false,
  },
  "pixel": {
    ...CLASSIC_CAPABILITY,
    usesGenericColors: false,
    usesTransition: false,
    usesCaptionStyle: false,
    usesSceneEditor: false,
  },
  "chia-doi": {
    ...CLASSIC_CAPABILITY,
    usesGenericColors: false,
    usesTransition: false,
    usesCaptionStyle: false,
    usesSceneEditor: false,
  },
};

import { CREATIVE_TEMPLATES } from "../templates/catalog.ts";

for (const template of CREATIVE_TEMPLATES) {
  TEMPLATE_CAPABILITIES[template.id] = {
    usesGenericColors:false, usesRatioPicker:true, defaultRatio:"9:16",
    usesTransition:false, usesCaptionStyle:false, usesTtsVoice:true,
    audioModeToggle:true, usesSharedScript:true, usesSceneEditor:false,
    defaultDuration:template.default_duration,
    durationOptions:[15,22,30,35,45].map(seconds=>({seconds,labelVi:`~${seconds}s`,labelEn:`~${seconds}s`,formatLength:"standard"})),
  };
}

export function templateCapability(templateId: string): TemplateCapability {
  return TEMPLATE_CAPABILITIES[templateId] ?? CLASSIC_CAPABILITY;
}

export function defaultIncludeProductDemo(templateId: string): boolean {
  const cap = templateCapability(templateId);
  return cap.defaultIncludeProductDemo ?? false;
}

export function resolveTemplateDuration(templateId: string, currentSeconds: number): number {
  const cap = templateCapability(templateId);
  if (cap.durationOptions.some(opt => opt.seconds === currentSeconds)) return currentSeconds;
  return cap.defaultDuration;
}

export function resolveTemplateFormatLength(templateId: string, seconds: number): string | undefined {
  const cap = templateCapability(templateId);
  const exact = cap.durationOptions.find(opt => opt.seconds === seconds);
  if (exact?.formatLength) return exact.formatLength;
  const fallback = cap.durationOptions.find(opt => opt.seconds === cap.defaultDuration) ?? cap.durationOptions[0];
  return fallback?.formatLength;
}

export type ModularStoryAngle = "launch" | "pain-solution" | "feature-deepdive" | "proof-pricing";
export type ModularFormatLength = "short" | "standard" | "full";
export type ModularPalettePresetId =
  | "swiss-classic"
  | "brand-adaptive"
  | "midnight-neon"
  | "warm-editorial"
  | "minimal-mono"
  | "nordic-cobalt"
  | "terracotta-studio";
export type ModularGridTexture = "grid" | "dots" | "clean" | "blueprint";
export type ModularIntroStyle = "tunnel" | "mosaic-split" | "kinetic-stamp";
export type ModularOutroStyle = "skyline" | "logo-card";
export type ModularTempo = 105 | 120 | 128;

export type ModularSceneItem = {
  id: string;
  type: string;
  duration_s: number;
  data: Record<string, unknown>;
  enabled?: boolean;
};

export const MODULAR_STORY_ANGLES: ReadonlyArray<{ id: ModularStoryAngle; label: string; desc: string }> = [
  { id: "launch", label: "Ra mắt tổng quan", desc: "Giới thiệu thương hiệu → bộ tính năng → CTA" },
  { id: "pain-solution", label: "Nỗi đau → Giải pháp", desc: "Đánh thẳng điểm nghẽn rồi bật cách giải quyết" },
  { id: "feature-deepdive", label: "Xoáy sâu tính năng", desc: "Tập trung 3–4 tính năng đinh + ảnh giao diện" },
  { id: "proof-pricing", label: "Bằng chứng & Bảng giá", desc: "Đẩy mạnh số liệu, gói miễn phí & chuyển đổi" },
];

export const MODULAR_FORMAT_LENGTHS: ReadonlyArray<{ id: ModularFormatLength; label: string; desc: string }> = [
  { id: "short", label: "Nhanh · 6 cảnh", desc: "~26 giây · hợp ads / social" },
  { id: "standard", label: "Tiêu chuẩn · 8 cảnh", desc: "~36 giây · cân bằng nội dung" },
  { id: "full", label: "Đầy đủ · 11 cảnh", desc: "~48 giây · full launch film" },
];

export const MODULAR_PALETTE_PRESETS: ReadonlyArray<{
  id: ModularPalettePresetId;
  name: string;
  desc: string;
  dark: boolean;
  paper: string;
  ink: string;
  surface: string;
  swatches: [string, string, string, string];
}> = [
  {
    id: "swiss-classic",
    name: "Swiss Classic",
    desc: "Giấy sáng Bauhaus · xanh rừng, hồng, vàng, cyan",
    dark: false,
    paper: "#F3F4F4",
    ink: "#111315",
    surface: "#FFFFFF",
    swatches: ["#113523", "#16A85C", "#FF9EE2", "#1EB8F5"],
  },
  {
    id: "brand-adaptive",
    name: "Brand Adaptive",
    desc: "Tự lấy màu thương hiệu web & phối hòa sắc",
    dark: false,
    paper: "#F5F5F4",
    ink: "#111315",
    surface: "#FFFFFF",
    swatches: ["#16A85C", "#0EA5E9", "#F59E0B", "#EC4899"],
  },
  {
    id: "midnight-neon",
    name: "Midnight Neon",
    desc: "Nền tối sâu · tím điện, xanh neon, cyan",
    dark: true,
    paper: "#0C1017",
    ink: "#F8FAFC",
    surface: "#151C27",
    swatches: ["#0C1017", "#10B981", "#22D3EE", "#A78BFA"],
  },
  {
    id: "warm-editorial",
    name: "Warm Editorial",
    desc: "Giấy kem ấm · xanh navy, cam đất, đỏ gạch",
    dark: false,
    paper: "#F7F1E5",
    ink: "#1C1917",
    surface: "#FFFDF8",
    swatches: ["#1E3A5F", "#EA580C", "#DC2626", "#15803D"],
  },
  {
    id: "minimal-mono",
    name: "Minimal Mono",
    desc: "Đen trắng tối giản + 1 màu nhấn thương hiệu",
    dark: false,
    paper: "#FAFAFA",
    ink: "#09090B",
    surface: "#FFFFFF",
    swatches: ["#09090B", "#71717A", "#E4E4E7", "#16A85C"],
  },
  {
    id: "nordic-cobalt",
    name: "Nordic Cobalt",
    desc: "Giấy xanh lạnh Bắc Âu · cobalt, cyan, tím chàm",
    dark: false,
    paper: "#EEF3FB",
    ink: "#0F172A",
    surface: "#FFFFFF",
    swatches: ["#172554", "#2563EB", "#38BDF8", "#6366F1"],
  },
  {
    id: "terracotta-studio",
    name: "Terracotta Studio",
    desc: "Giấy ấm đất nung · cam gạch, ngọc lục, san hô",
    dark: false,
    paper: "#FBF3EC",
    ink: "#1F1612",
    surface: "#FFFCF9",
    swatches: ["#3F1D14", "#C2410C", "#0D9488", "#F59E0B"],
  },
];

export const MODULAR_TEXTURES: ReadonlyArray<{ id: ModularGridTexture; label: string }> = [
  { id: "grid", label: "Lưới kiến trúc" },
  { id: "dots", label: "Chấm bi (Dots)" },
  { id: "blueprint", label: "Lưới Blueprint kép" },
  { id: "clean", label: "Phẳng tối giản" },
];

export const MODULAR_INTRO_STYLES: ReadonlyArray<{ id: ModularIntroStyle; label: string }> = [
  { id: "tunnel", label: "12-Tier Tunnel (Zoom sâu)" },
  { id: "mosaic-split", label: "Mosaic Split (Tách cửa)" },
  { id: "kinetic-stamp", label: "Kinetic Stamp (Dập chữ)" },
];

export const MODULAR_OUTRO_STYLES: ReadonlyArray<{ id: ModularOutroStyle; label: string }> = [
  { id: "skyline", label: "Bauhaus Skyline (Sóng cột)" },
  { id: "logo-card", label: "Clean Logo Card (Thẻ tối giản)" },
];

export const MODULAR_TEMPOS: ReadonlyArray<{ id: ModularTempo; label: string }> = [
  { id: 105, label: "105 BPM · Chậm sang trọng" },
  { id: 120, label: "120 BPM · Chuẩn Studio" },
  { id: 128, label: "128 BPM · Nhanh sôi động" },
];

export const MODULAR_SCENE_LABELS: Record<string, string> = {
  minimal_story: "Mở đầu 3 dòng",
  brand_intro: "Giới thiệu thương hiệu",
  hero_modal: "Thông điệp chủ đạo",
  bento_showcase: "Bento Grid & Ảnh web",
  ai_prompt_modal: "Hộp tính năng trực quan",
  venn_chart_split: "Số liệu & Biểu đồ",
  ai_tree_builder: "Cây 3 điểm nổi bật",
  one_click_ripple: "Nút kích hoạt 1-Click",
  bauhaus_trio: "3 từ khóa nhấn mạnh",
  persona_roller: "Đối tượng phù hợp",
  skyline_outro: "Kết thương hiệu & CTA",
};

export function readModularSceneSummary(scene: ModularSceneItem): { primary: string; secondary: string } {
  const d = scene.data ?? {};
  switch (scene.type) {
    case "minimal_story": {
      const lines = Array.isArray(d.lines) ? d.lines.map(String) : [];
      return { primary: lines[0] ?? "", secondary: lines.slice(1).join(" · ") };
    }
    case "brand_intro":
      return { primary: String(d.brand ?? ""), secondary: String(d.kicker ?? "Giới thiệu") };
    case "hero_modal":
      return { primary: String(d.title ?? ""), secondary: "Khung Hero Modal" };
    case "bento_showcase":
      return {
        primary: String(d.center ?? ""),
        secondary: [d.top_left, d.bottom_right].filter(Boolean).map(String).join(" · "),
      };
    case "ai_prompt_modal":
      return { primary: String(d.phrase1 ?? ""), secondary: String(d.phrase2 ?? "") };
    case "venn_chart_split":
      return { primary: String(d.line1 ?? ""), secondary: String(d.line2 ?? "") };
    case "ai_tree_builder":
      return { primary: String(d.header ?? ""), secondary: String(d.prompt ?? "") };
    case "one_click_ripple":
      return { primary: String(d.pre ?? ""), secondary: `[${String(d.button ?? "click")}]` };
    case "bauhaus_trio": {
      const words = Array.isArray(d.words) ? d.words.map(String) : [];
      return { primary: words.join(" "), secondary: "3 màn Bauhaus liên hoàn" };
    }
    case "persona_roller": {
      const list = Array.isArray(d.personas) ? d.personas.map(String) : [];
      return { primary: list.join(" · "), secondary: String(d.prefix ?? "Phù hợp cho:") };
    }
    case "skyline_outro":
      return {
        primary: [d.skyline1, d.skyline2].filter(Boolean).map(String).join(" "),
        secondary: [d.tagline1, d.tagline2].filter(Boolean).map(String).join(" "),
      };
    default:
      return { primary: scene.id, secondary: scene.type };
  }
}

export function updateModularScenePrimaryText(scene: ModularSceneItem, value: string): ModularSceneItem {
  const d = { ...(scene.data ?? {}) };
  switch (scene.type) {
    case "minimal_story": {
      const prev = Array.isArray(d.lines) ? d.lines.map(String) : ["", "", ""];
      d.lines = [value, prev[1] ?? "", prev[2] ?? ""];
      break;
    }
    case "brand_intro":
      d.brand = value;
      break;
    case "hero_modal":
      d.title = value;
      break;
    case "bento_showcase":
      d.center = value;
      break;
    case "ai_prompt_modal":
      d.phrase1 = value;
      break;
    case "venn_chart_split":
      d.line1 = value;
      break;
    case "ai_tree_builder":
      d.header = value;
      break;
    case "one_click_ripple":
      d.pre = value;
      break;
    case "bauhaus_trio": {
      const parts = value.split(/[,|]+/).map(s => s.trim()).filter(Boolean);
      d.words = [
        (parts[0] || value).replace(/[,.]+$/, "") + ",",
        (parts[1] || "trực quan").replace(/[,.]+$/, "") + ",",
        (parts[2] || "hiệu quả").replace(/[,.]+$/, "") + ".",
      ];
      break;
    }
    case "persona_roller": {
      const parts = value.split(/[·,|]+/).map(s => s.trim()).filter(Boolean);
      if (parts.length) d.personas = parts.slice(0, 5);
      break;
    }
    case "skyline_outro":
      d.skyline1 = value;
      break;
    default:
      break;
  }
  return { ...scene, data: d };
}

export function updateModularSceneSecondaryText(scene: ModularSceneItem, value: string): ModularSceneItem {
  const d = { ...(scene.data ?? {}) };
  switch (scene.type) {
    case "minimal_story": {
      const prev = Array.isArray(d.lines) ? d.lines.map(String) : ["", "", ""];
      const parts = value.split("·").map(s => s.trim());
      d.lines = [prev[0] ?? "", parts[0] ?? value, parts[1] ?? prev[2] ?? ""];
      break;
    }
    case "brand_intro":
      d.kicker = value;
      break;
    case "bento_showcase": {
      const parts = value.split("·").map(s => s.trim());
      if (parts.length >= 2) {
        d.top_left = parts[0];
        d.bottom_right = parts[1];
      } else {
        d.bottom_right = value;
      }
      break;
    }
    case "ai_prompt_modal":
      d.phrase2 = value;
      break;
    case "venn_chart_split":
      d.line2 = value;
      break;
    case "ai_tree_builder":
      d.prompt = value;
      break;
    case "one_click_ripple":
      d.button = value.replace(/^\[|\]$/g, "");
      break;
    case "persona_roller":
      d.prefix = value;
      break;
    case "skyline_outro":
      d.tagline1 = value;
      break;
    default:
      break;
  }
  return { ...scene, data: d };
}
