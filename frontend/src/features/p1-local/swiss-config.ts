export type SwissStoryAngle =
  | "product-showreel"
  | "tech-deepdive"
  | "problem-system"
  | "launch-metrics";
export type SwissFormatLength = "fast" | "standard" | "full";
export type SwissLanguage = "en" | "vi";
export type SwissPalettePresetId =
  | "vermilion-carbon"
  | "cobalt-paper"
  | "emerald-noir"
  | "amber-studio"
  | "magenta-slate"
  | "acid-graphite"
  | "brand-lab";
export type SwissTempo = 116 | 120 | 128;

export type SwissSceneItem = {
  id: string;
  type: string;
  duration_s: number;
  data: Record<string, unknown>;
  enabled?: boolean;
};

export const SWISS_LANGUAGES: ReadonlyArray<{ id: SwissLanguage; label: string; desc: string }> = [
  { id: "en", label: "English (Chuẩn Showreel)", desc: "Tối giản sắc nét kiểu Swiss Editorial gốc" },
  { id: "vi", label: "Tiếng Việt", desc: "Dịch nhãn ngắn gọn sang tiếng Việt từ PKB" },
];

export const SWISS_STORY_ANGLES: ReadonlyArray<{ id: SwissStoryAngle; label: string; desc: string }> = [
  { id: "product-showreel", label: "Product Showreel", desc: "Đủ 9 cảnh chuẩn: Radar → 4 Verbs → 3D Cards → Bento → Outro" },
  { id: "tech-deepdive", label: "Tech Deep-Dive", desc: "Xoáy sâu kiến trúc, tính năng, tốc độ & đồng bộ hệ thống" },
  { id: "problem-system", label: "Problem → System", desc: "Cắt bỏ thao tác rối sang luồng vận hành mượt mà" },
  { id: "launch-metrics", label: "Launch & Metrics", desc: "Đẩy mạnh chỉ số, giá gói thật & điểm chuyển đổi" },
];

export const SWISS_FORMAT_LENGTHS: ReadonlyArray<{ id: SwissFormatLength; label: string; desc: string }> = [
  { id: "fast", label: "Nhanh · 6 cảnh", desc: "~10.5 giây · cực gọn cho Reels" },
  { id: "standard", label: "Chuẩn · 9 cảnh", desc: "15.0 giây · đúng nhịp 120 BPM gốc" },
  { id: "full", label: "Đầy đủ · 10 cảnh", desc: "~19.0 giây · thêm nhịp trình diễn" },
];

export const SWISS_PALETTE_PRESETS: ReadonlyArray<{
  id: SwissPalettePresetId;
  name: string;
  desc: string;
  dark: string;
  accent: string;
  paper: string;
  inkDark: string;
  inkAccent: string;
  inkPaper: string;
  swatches: [string, string, string];
}> = [
  {
    id: "vermilion-carbon",
    name: "Vermilion Carbon",
    desc: "Đen carbon · Đỏ cam · Giấy kem (Chuẩn video gốc)",
    dark: "#111111",
    accent: "#E53E22",
    paper: "#EAE8E1",
    inkDark: "#F3F1EC",
    inkAccent: "#111111",
    inkPaper: "#111111",
    swatches: ["#111111", "#E53E22", "#EAE8E1"],
  },
  {
    id: "cobalt-paper",
    name: "Cobalt Paper",
    desc: "Xanh đêm · Xanh Cobalt · Giấy sáng (Tech SaaS)",
    dark: "#0E1320",
    accent: "#2563EB",
    paper: "#EFEFE9",
    inkDark: "#F4F6FB",
    inkAccent: "#FFFFFF",
    inkPaper: "#0E1320",
    swatches: ["#0E1320", "#2563EB", "#EFEFE9"],
  },
  {
    id: "emerald-noir",
    name: "Emerald Noir",
    desc: "Đen lục · Ngọc bích · Giấy xám (AI / Devtool)",
    dark: "#0C110E",
    accent: "#10B981",
    paper: "#EAECE7",
    inkDark: "#F2F7F4",
    inkAccent: "#0C110E",
    inkPaper: "#0C110E",
    swatches: ["#0C110E", "#10B981", "#EAECE7"],
  },
  {
    id: "amber-studio",
    name: "Amber Studio",
    desc: "Đen ấm · Hổ phách · Giấy kem (Design Studio)",
    dark: "#12100E",
    accent: "#F59E0B",
    paper: "#F0ECE3",
    inkDark: "#FAF6EE",
    inkAccent: "#12100E",
    inkPaper: "#12100E",
    swatches: ["#12100E", "#F59E0B", "#F0ECE3"],
  },
  {
    id: "magenta-slate",
    name: "Magenta Slate",
    desc: "Đen mận · Hồng đỏ · Giấy sáng (Creative Agency)",
    dark: "#120C14",
    accent: "#E11D84",
    paper: "#F3EDF1",
    inkDark: "#FAF2F7",
    inkAccent: "#FFFFFF",
    inkPaper: "#120C14",
    swatches: ["#120C14", "#E11D84", "#F3EDF1"],
  },
  {
    id: "acid-graphite",
    name: "Acid Graphite",
    desc: "Than chì · Xanh chanh · Giấy xám (Tech Launch)",
    dark: "#0E110C",
    accent: "#84CC16",
    paper: "#EEF1E8",
    inkDark: "#F4F7EE",
    inkAccent: "#0E110C",
    inkPaper: "#0E110C",
    swatches: ["#0E110C", "#84CC16", "#EEF1E8"],
  },
  {
    id: "brand-lab",
    name: "Brand Lab",
    desc: "Tự lấy màu thương hiệu web + Đen + Giấy kem",
    dark: "#111111",
    accent: "#E53E22",
    paper: "#EAE8E1",
    inkDark: "#F3F1EC",
    inkAccent: "#111111",
    inkPaper: "#111111",
    swatches: ["#111111", "#E53E22", "#EAE8E1"],
  },
];

export const SWISS_TEMPOS: ReadonlyArray<{ id: SwissTempo; label: string }> = [
  { id: 116, label: "116 BPM · Đĩnh đạc" },
  { id: 120, label: "120 BPM · Chuẩn Showreel gốc" },
  { id: 128, label: "128 BPM · Tăng tốc" },
];

export const SWISS_SCENE_LABELS: Record<string, string> = {
  init_radar: "00 · Radar Khởi Động",
  type_verbs: "01 · 4 Động Từ (Cap/Baseline)",
  form_geometry: "02 · Hình Học Bauhaus",
  particle_system: "03 · Quả Cầu Hạt 3D",
  depth_carousel: "04 · Băng Chuyền Thẻ 3D (Ảnh Web)",
  bento_interface: "05 · Bento KPI Dashboard",
  fluid_metaball: "06 · Giọt Lỏng Gooey",
  rhythm_marquee: "07 · 7 Dải Chữ Ngược Chiều",
  editorial_outro: "Outro · Thương Hiệu & CTA",
};

export function readSwissSceneSummary(scene: SwissSceneItem): { primary: string; secondary: string } {
  const d = scene.data ?? {};
  switch (scene.type) {
    case "init_radar":
      return { primary: String(d.command ?? ""), secondary: String(d.spec_line ?? "") };
    case "type_verbs":
      return {
        primary: Array.isArray(d.verbs) ? d.verbs.map(String).join(" · ") : "PLAN · BUILD · SHIP",
        secondary: String(d.caption ?? ""),
      };
    case "form_geometry":
      return { primary: String(d.word ?? ""), secondary: String(d.caption ?? "") };
    case "particle_system":
      return { primary: String(d.word ?? ""), secondary: "3D Fibonacci Particle Sphere" };
    case "depth_carousel":
      return { primary: String(d.marquee ?? ""), secondary: "Băng chuyền 8 thẻ xoay 3D" };
    case "bento_interface":
      return { primary: `${String(d.big_value ?? "")} · ${String(d.big_label ?? "")}`, secondary: String(d.status_pill ?? "") };
    case "fluid_metaball":
      return { primary: String(d.word ?? ""), secondary: "Gooey Metaball SVG Filter" };
    case "rhythm_marquee":
      return { primary: `${String(d.word ?? "")} / ${String(d.word_alt ?? "")}`, secondary: "7 dải chữ chạy ngược chiều" };
    case "editorial_outro":
      return { primary: String(d.brand ?? ""), secondary: String(d.subtitle ?? "") };
    default:
      return { primary: scene.id, secondary: scene.type };
  }
}

export function updateSwissScenePrimary(scene: SwissSceneItem, value: string): SwissSceneItem {
  const d = { ...(scene.data ?? {}) };
  switch (scene.type) {
    case "init_radar":
      d.command = value.toUpperCase();
      break;
    case "type_verbs": {
      const parts = value.split(/[·,/|]+/).map(s => s.trim()).filter(Boolean).slice(0, 4);
      if (parts.length) d.verbs = parts;
      break;
    }
    case "form_geometry":
    case "particle_system":
    case "fluid_metaball":
      d.word = value.toLowerCase();
      break;
    case "depth_carousel":
      d.marquee = value.toUpperCase();
      break;
    case "bento_interface": {
      const parts = value.split("·").map(s => s.trim());
      if (parts.length >= 2) {
        d.big_value = parts[0].toUpperCase();
        d.big_label = parts[1].toUpperCase();
      } else {
        d.big_value = value.toUpperCase();
      }
      break;
    }
    case "rhythm_marquee": {
      const parts = value.split("/").map(s => s.trim());
      if (parts.length >= 2) {
        d.word = parts[0].toUpperCase();
        d.word_alt = parts[1].toLowerCase();
      } else {
        d.word = value.toUpperCase();
      }
      break;
    }
    case "editorial_outro":
      d.brand = value.toUpperCase();
      break;
    default:
      break;
  }
  return { ...scene, data: d };
}
