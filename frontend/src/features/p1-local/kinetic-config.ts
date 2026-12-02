export type KineticStoryAngle = "brand-impact" | "pain-relief" | "feature-punch" | "proof-boost";
export type KineticFormatLength = "fast" | "standard" | "full";
export type KineticThemePresetId =
  | "crimson-agency"
  | "brand-glow"
  | "electric-violet"
  | "emerald-pulse"
  | "amber-flame"
  | "cobalt-surge"
  | "rose-kinetic";
export type KineticAudioMode = "music-sfx" | "voiceover";

export type KineticSceneItem = {
  id: string;
  type: string;
  narration: string;
  min_duration_s: number;
  pad_after_s?: number;
  data: Record<string, unknown>;
  enabled?: boolean;
};

export const KINETIC_STORY_ANGLES: ReadonlyArray<{ id: KineticStoryAngle; label: string; desc: string }> = [
  { id: "brand-impact", label: "Chuẩn Agency gốc", desc: "Từ giấy trắng → Xóa nỗi đau → Bật thương hiệu" },
  { id: "pain-relief", label: "Xóa nỗi đau", desc: "Ném thẳng 3 điểm nghẽn vào thùng rác → Giải pháp" },
  { id: "feature-punch", label: "Bắn nhanh tính năng", desc: "Tập trung 4 từ khóa trụ cột siêu ngắn, sắc gọn" },
  { id: "proof-boost", label: "Con số bứt phá", desc: "Đẩy mạnh số liệu thật, gói miễn phí & chuyển đổi" },
];

export const KINETIC_FORMAT_LENGTHS: ReadonlyArray<{ id: KineticFormatLength; label: string; desc: string }> = [
  { id: "fast", label: "Nhanh · 7 beat", desc: "~19 giây · siêu dồn dập" },
  { id: "standard", label: "Tiêu chuẩn · 9 beat", desc: "~26 giây · cân bằng Đỏ/Trắng" },
  { id: "full", label: "Đầy đủ · 11 beat", desc: "~35 giây · có Demo & Sóng KPI" },
];

export const KINETIC_THEME_PRESETS: ReadonlyArray<{
  id: KineticThemePresetId;
  name: string;
  desc: string;
  primary: string;
  dark: string;
  swatches: [string, string, string];
}> = [
  {
    id: "crimson-agency",
    name: "Crimson Agency",
    desc: "Đỏ thẫm & Đen + Flash Trắng (đúng bản gốc)",
    primary: "#DC0A14",
    dark: "#6B0206",
    swatches: ["#070102", "#DC0A14", "#FFFFFF"],
  },
  {
    id: "brand-glow",
    name: "Brand Glow",
    desc: "Tự lấy màu thương hiệu từ ảnh chụp web",
    primary: "#E44332",
    dark: "#6E1D15",
    swatches: ["#0B0707", "#E44332", "#FFFFFF"],
  },
  {
    id: "electric-violet",
    name: "Electric Violet",
    desc: "Tím điện & Đen sâu + Flash Trắng",
    primary: "#7C3AED",
    dark: "#3B0764",
    swatches: ["#090212", "#7C3AED", "#FFFFFF"],
  },
  {
    id: "emerald-pulse",
    name: "Emerald Pulse",
    desc: "Xanh ngọc sâu & Đen + Flash Trắng",
    primary: "#059669",
    dark: "#064E3B",
    swatches: ["#020F0A", "#059669", "#FFFFFF"],
  },
  {
    id: "amber-flame",
    name: "Amber Flame",
    desc: "Cam lửa năng lượng cao + Flash Trắng",
    primary: "#EA580C",
    dark: "#7C2D12",
    swatches: ["#100501", "#EA580C", "#FFFFFF"],
  },
  {
    id: "cobalt-surge",
    name: "Cobalt Surge",
    desc: "Xanh Cobalt công nghệ mạnh + Flash Trắng",
    primary: "#2563EB",
    dark: "#1E3A8A",
    swatches: ["#030917", "#2563EB", "#FFFFFF"],
  },
  {
    id: "rose-kinetic",
    name: "Rose Kinetic",
    desc: "Đỏ hồng rực rỡ chuẩn Reels + Flash Trắng",
    primary: "#E11D48",
    dark: "#881337",
    swatches: ["#100208", "#E11D48", "#FFFFFF"],
  },
];

export const KINETIC_WHITE_BEAT_TYPES = new Set<string>([
  "blank_flash",
  "cursor_select_zoom",
  "kinetic_pan_trio",
  "outro_cursor",
]);

export const KINETIC_SCENE_LABELS: Record<string, string> = {
  cursor_pill_headline: "Mở đầu · Con trỏ bấm từ khóa",
  blank_flash: "Flash Trắng · 2 từ mở màn",
  trash_painpoints: "Thùng rác · 3 nỗi đau ngắn",
  cursor_select_zoom: "Flash Trắng · Bôi đỏ 1 từ đắt",
  eye_pillars: "Con mắt · 4 trụ cột 1–2 từ",
  kinetic_beats: "Chớp chữ · 1 từ khổng lồ",
  portfolio_flash: "Nhá nhanh ảnh sản phẩm",
  wave_metrics: "Dải sóng trắng · Chỉ số thật",
  kinetic_pan_trio: "Flash Trắng · 3 từ quét ngang",
  cta_move: "CTA · Chữ 2 tầng khổng lồ",
  outro_cursor: "Flash Trắng · Logo kết",
};

export function readKineticBeatSummary(scene: KineticSceneItem): { primary: string; secondary: string } {
  const d = scene.data ?? {};
  switch (scene.type) {
    case "cursor_pill_headline":
      return { primary: String(d.highlight ?? ""), secondary: String(d.prefix ?? "") };
    case "blank_flash":
      return { primary: String(d.line1 ?? ""), secondary: String(d.line2 ?? "") };
    case "trash_painpoints": {
      const items = Array.isArray(d.items) ? d.items.map(String) : [];
      return { primary: items.join(" · "), secondary: "3 nỗi đau ném vào thùng rác" };
    }
    case "cursor_select_zoom":
      return {
        primary: String(d.selected ?? ""),
        secondary: `${String(d.before ?? "")} … ${String(d.after ?? "")}`.trim(),
      };
    case "eye_pillars": {
      const list = Array.isArray(d.pillars)
        ? d.pillars.map(p => String((p as Record<string, unknown>)?.label ?? "")).filter(Boolean)
        : [];
      return { primary: list.join(" · "), secondary: "4 trụ cột xung quanh con mắt" };
    }
    case "kinetic_beats": {
      const beats = Array.isArray(d.beats)
        ? d.beats.map(b => String((b as Record<string, unknown>)?.text ?? "")).filter(Boolean)
        : [];
      return { primary: beats[1] ?? beats[0] ?? "", secondary: [beats[0], beats[2]].filter(Boolean).join(" → ") };
    }
    case "portfolio_flash":
      return { primary: "Ảnh chụp sản phẩm", secondary: "Nhá nhanh ảnh đã chọn" };
    case "wave_metrics": {
      const metrics = Array.isArray(d.metrics)
        ? d.metrics.map(m => `${String((m as Record<string, unknown>)?.value ?? "")} ${String((m as Record<string, unknown>)?.label ?? "")}`.trim())
        : [];
      return { primary: metrics.join(" · "), secondary: "Chỉ số chạy trên dải sóng trắng" };
    }
    case "kinetic_pan_trio": {
      const words = Array.isArray(d.words) ? d.words.map(String) : [];
      return { primary: words.join(" · "), secondary: String(d.prefix ?? "Thêm") };
    }
    case "cta_move":
      return {
        primary: `${String(d.giant_top ?? "BỨT")} / ${String(d.giant_bottom ?? "PHÁ")}`,
        secondary: `${String(d.line1_pre ?? "")} ${String(d.line1_bold ?? "")} ${String(d.line2 ?? "")}`.trim(),
      };
    case "outro_cursor":
      return {
        primary: `${String(d.word1 ?? "")} ${String(d.word2 ?? "")}`.trim(),
        secondary: String(d.tagline ?? ""),
      };
    default:
      return { primary: scene.id, secondary: scene.type };
  }
}

export function updateKineticBeatPrimary(scene: KineticSceneItem, value: string): KineticSceneItem {
  const d = { ...(scene.data ?? {}) };
  switch (scene.type) {
    case "cursor_pill_headline":
      d.highlight = value;
      break;
    case "blank_flash":
      d.line1 = value;
      break;
    case "trash_painpoints": {
      const parts = value.split(/[·,|]+/).map(s => s.trim()).filter(Boolean);
      if (parts.length) d.items = parts.slice(0, 3);
      break;
    }
    case "cursor_select_zoom":
      d.selected = value;
      break;
    case "eye_pillars": {
      const parts = value.split(/[·,|]+/).map(s => s.trim()).filter(Boolean);
      const prev = Array.isArray(d.pillars) ? (d.pillars as Array<Record<string, unknown>>) : [];
      const icons = ["fingerprint", "move", "book", "award"];
      const positions = ["tr", "tl", "bl", "br"];
      d.pillars = [0, 1, 2, 3].map(i => ({
        label: parts[i] ?? String(prev[i]?.label ?? ""),
        icon: String(prev[i]?.icon ?? icons[i]),
        pos: String(prev[i]?.pos ?? positions[i]),
      }));
      break;
    }
    case "kinetic_beats": {
      const prev = Array.isArray(d.beats) ? (d.beats as Array<Record<string, unknown>>) : [];
      d.beats = [
        prev[0] ?? { text: "Đây là lúc", style: "sub" },
        { text: value.toUpperCase(), style: "mega" },
        prev[2] ?? { text: "Tỏa Sáng", style: "sub" },
      ];
      break;
    }
    case "kinetic_pan_trio": {
      const parts = value.split(/[·,|]+/).map(s => s.trim()).filter(Boolean);
      if (parts.length) d.words = parts.slice(0, 3);
      break;
    }
    case "cta_move": {
      const parts = value.split(/[\/|\s]+/).map(s => s.trim()).filter(Boolean);
      d.giant_top = (parts[0] ?? value).toUpperCase().slice(0, 6);
      d.giant_bottom = (parts[1] ?? "NGAY").toUpperCase().slice(0, 6);
      break;
    }
    case "outro_cursor": {
      const parts = value.trim().split(/\s+/);
      d.word1 = (parts[0] ?? value).toUpperCase().slice(0, 10);
      d.word2 = (parts[1] ?? "").toUpperCase().slice(0, 10);
      break;
    }
    default:
      break;
  }
  return { ...scene, data: d };
}
