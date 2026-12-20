"use client";
import { useWorkspaceStorage } from "@/features/p1-local/workspace-storage";

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Globe, Lock, RotateCcw, Sparkles, Zap, Check, ArrowRight, Pause, Play, Square, Search, Layers } from "lucide-react";
import "./local-p1.css";
import { CREATIVE_TEMPLATES, isCreativeTemplate } from "../templates/catalog";
import "../templates/gallery.css";
import { Wave3DCanvas } from "./wave-3d";
import { useCloudMedia } from "./cloud-media";
import { getP1AccessToken, p1MediaUrl } from "./auth";
import { api, post, waitForJob, RunCancelledError, ensureRenderTemplate } from "./api";
import { useRenderCatalog } from "./use-render-catalog";
import { TEMPLATE_CATALOG, resolveP1Template } from "./template-catalog";
import { AutomationVideoTile } from "./automation/video-tile";
import { AUTO_PHASE_META, formatClock, useAutomationState } from "./automation/state";
import { ManualStepper, type Stage } from "./manual/stepper";
import { ManualVideoResult } from "./manual/video-result";
import { LAYOUT_SHORT_LABELS, contrastOn, contrastRatioHex, hexLuminance, resolvePreviewScenePlans, resolvePreviewSurface, type SceneDraft } from "./manual/preview-layout";
import { getSupabase } from "@/lib/supabase/client";
import { ensureMerchant } from "@/lib/api/pipeline-data";
import { useAuth } from "@/features/auth/provider";
import { P1_OPEN_EVENT, P1_PENDING_OPEN_KEY, P1_SESSIONS_EVENT, P1_SESSION_HISTORY_KEY, P1_SESSION_KEY, P1_TITLE_EVENT, readP1Sessions, type P1Session } from "./sessions";
import { bgmPresets, captionStylePresets, estimateP1VideoTokens, normalizeSource, p1AspectRatios, sceneLayoutOptions, sfxPresets, transitionPresets, videoVoices } from "@/features/studio/model";
import { usePreferences } from "@/features/studio/preferences";
import { AudioConfigPopover } from "@/features/studio/audio-config-popover";
import { getTemplatePreview } from "@/features/studio/template-previews";
import { TemplatePickerTray, TemplatePickerTrigger } from "@/features/studio/template-picker-modal";
import { UI_LANGUAGES, type UiLanguage } from "@/features/studio/i18n";
import { useStudio } from "@/features/studio/provider";
import {
  MODULAR_FORMAT_LENGTHS,
  MODULAR_INTRO_STYLES,
  MODULAR_OUTRO_STYLES,
  MODULAR_PALETTE_PRESETS,
  MODULAR_SCENE_LABELS,
  MODULAR_STORY_ANGLES,
  MODULAR_TEMPOS,
  MODULAR_TEXTURES,
  readModularSceneSummary,
  resolveTemplateDuration,
  resolveTemplateFormatLength,
  templateCapability,
  updateModularScenePrimaryText,
  updateModularSceneSecondaryText,
  type ModularFormatLength,
  type ModularGridTexture,
  type ModularIntroStyle,
  type ModularOutroStyle,
  type ModularPalettePresetId,
  type ModularSceneItem,
  type ModularStoryAngle,
  type ModularTempo,
} from "./modular-config";
import {
  KINETIC_FORMAT_LENGTHS,
  KINETIC_SCENE_LABELS,
  KINETIC_STORY_ANGLES,
  KINETIC_THEME_PRESETS,
  KINETIC_WHITE_BEAT_TYPES,
  readKineticBeatSummary,
  updateKineticBeatPrimary,
  type KineticAudioMode,
  type KineticFormatLength,
  type KineticSceneItem,
  type KineticStoryAngle,
  type KineticThemePresetId,
} from "./kinetic-config";
import {
  STOMP_FORMAT_LENGTHS,
  STOMP_LANGUAGES,
  STOMP_PALETTE_PRESETS,
  STOMP_SCENE_LABELS,
  STOMP_STORY_ANGLES,
  STOMP_TEMPOS,
  STOMP_VISUAL_STYLE_LABELS,
  readStompBeatSummary,
  updateStompBeatPrimary,
  type StompFormatLength,
  type StompLanguage,
  type StompPalettePresetId,
  type StompSceneItem,
  type StompStoryAngle,
  type StompTempo,
  type StompVariationMeta,
} from "./stomp-config";
import {
  SWISS_FORMAT_LENGTHS,
  SWISS_LANGUAGES,
  SWISS_PALETTE_PRESETS,
  SWISS_SCENE_LABELS,
  SWISS_STORY_ANGLES,
  SWISS_TEMPOS,
  readSwissSceneSummary,
  updateSwissScenePrimary,
  type SwissFormatLength,
  type SwissLanguage,
  type SwissPalettePresetId,
  type SwissSceneItem,
  type SwissStoryAngle,
  type SwissTempo,
} from "./swiss-config";

type Json = Record<string, unknown>;
type DesignPalette = {
  id: string;
  name: string;
  reason: string;
  bg_color: string;
  accent_color: string;
  card_color: string;
  text_color: string;
};
type SfxSourceMode = "elevenlabs-fresh" | "default";

type VideoPreferences = {
  template: string;
  ratio: string;
  resolution: string;
  transition: string;
  captionStyle?: string;
  voice?: string;
  sfxPreset?: string;
  bgmPreset?: string;
  bgColor?: string;
  accentColor?: string;
  cardColor?: string;
};
type Session = P1Session;

const EDITORIAL_PALETTES = {
  "brand-ribbon": ["doordash-plum", "studio-indigo", "editorial-emerald", "warm-burgundy", "cobalt-pop", "terracotta-noir"],
  "light-grunge": ["vermilion-paper", "cream-cobalt", "newsprint-emerald", "sand-terracotta", "blush-plum", "ink-noir"],
} as const;

const EDITORIAL_SCRIPT_OPTIONS = {
  "explainer-host": "explainer_script",
  "brand-ribbon": "brand_ribbon_script",
  "light-grunge": "light_grunge_script",
} as const;

function isEditorialTemplate(template: string): template is keyof typeof EDITORIAL_SCRIPT_OPTIONS {
  return Object.hasOwn(EDITORIAL_SCRIPT_OPTIONS, template);
}

const STORAGE_KEY = P1_SESSION_KEY;
const SESSION_HISTORY_KEY = P1_SESSION_HISTORY_KEY;
const VIDEO_PREFS_KEY = "reviewlab.p1-local.video-preferences.v1";
const INTAKE_KEY = "reviewlab.p1-local.intake.v1";
const TEMPLATE_DEFAULT_COLORS: Record<string, { bg: string; accent: string; card: string }> = {
  "offset-shadow": { bg: "#FAF3EC", accent: "#E44332", card: "#FFFFFF" },
  "offset-shadow-lite": { bg: "#0F766E", accent: "#FACC15", card: "#FFFFFF" },
  "social-media": { bg: "#FFFFFF", accent: "#E1306C", card: "#FFFFFF" },
  "kinetic-promo": { bg: "#DC0A14", accent: "#6B0206", card: "#FFFFFF" },
  "modular-saas": { bg: "#F3F4F4", accent: "#16A85C", card: "#FFFFFF" },
  "stomp-typo": { bg: "#1D0E4B", accent: "#3AE873", card: "#FFFFFF" },
  "swiss-lab": { bg: "#111111", accent: "#E53E22", card: "#EAE8E1" },
  "modular-composer": { bg: "#F4F6FA", accent: "#16A85C", card: "#FFFFFF" },
  "music-mv": { bg: "#141722", accent: "#E85848", card: "#FFFFFF" },
  "short-countdown": { bg: "#FACC15", accent: "#111827", card: "#FFFFFF" },
  "reels-aurora": { bg: "#160D35", accent: "#FF9A3D", card: "#30205F" },
  "reels-editorial": { bg: "#EFE9DF", accent: "#E6372F", card: "#FFFFFF" },
  "reels-neon": { bg: "#070912", accent: "#22D3EE", card: "#171B2D" },
  "reels-comparison": { bg: "#071918", accent: "#34E0C0", card: "#123432" },
  "review-pro": { bg: "#07110D", accent: "#8EE8BC", card: "#15231D" },
  animation: { bg: "#180D2B", accent: "#E879F9", card: "#2C1B46" },
  cinematic: { bg: "#111827", accent: "#8EE8BC", card: "#1F2937" },
  vintage: { bg: "#3F2D20", accent: "#E8D5B7", card: "#2C1E14" },
};
const TEMPLATE_DEFAULT_EFFECTS: Record<string, { transition: string; captionStyle: string; bgmPreset: string; sfxPreset?: string }> = {
  "offset-shadow": { transition: "slide", captionStyle: "highlight-box", bgmPreset: "lofi-tech" },
  "offset-shadow-lite": { transition: "wipeup", captionStyle: "highlight-box", bgmPreset: "lofi-tech" },
  "social-media": { transition: "smoothup", captionStyle: "karaoke-pop", bgmPreset: "upbeat-social" },
  "review-pro": { transition: "zoomin", captionStyle: "clean-minimal", bgmPreset: "corporate-clean" },
  "kinetic-promo": { transition: "fadewhite", captionStyle: "karaoke-pop", bgmPreset: "kinetic-funk", sfxPreset: "dramatic" },
  "modular-saas": { transition: "none", captionStyle: "clean-minimal", bgmPreset: "minimal-tech", sfxPreset: "ui-minimal" },
  "stomp-typo": { transition: "none", captionStyle: "clean-minimal", bgmPreset: "stomp-percussion", sfxPreset: "dramatic" },
  "swiss-lab": { transition: "none", captionStyle: "clean-minimal", bgmPreset: "minimal-tech", sfxPreset: "dramatic" },
  "modular-composer": { transition: "none", captionStyle: "clean-minimal", bgmPreset: "upbeat-social", sfxPreset: "ui-minimal" },
  "music-mv": { transition: "none", captionStyle: "karaoke-pop", bgmPreset: "stomp-percussion", sfxPreset: "dramatic" },
};
const DEFAULT_VIDEO_PREFS: VideoPreferences = {
  template: "offset-shadow",
  ratio: "9:16",
  resolution: "1080p",
  transition: "slide",
  captionStyle: "highlight-box",
  voice: "auto",
  sfxPreset: "subtle",
  bgmPreset: "lofi-tech",
  bgColor: "#FAF3EC",
  accentColor: "#E44332",
  cardColor: "#FFFFFF",
};
const MUSIC_MV_GENRE_OPTIONS = [
  { id: "street-pop-rap", label: "Street Pop Rap (120 BPM)" },
  { id: "lofi-chill-rap", label: "Lo-fi Chill Rap (96 BPM)" },
  { id: "edm-hype", label: "EDM Electro-Pop (126 BPM)" },
  { id: "acoustic-jingle", label: "Acoustic Pop Jingle (114 BPM)" },
  { id: "kpop-bounce", label: "K-Pop Synth Bounce (124 BPM)" },
] as const;
const MUSIC_MV_LANG_OPTIONS = [
  { id: "bilingual", label: "Song ngữ Anh–Việt" },
  { id: "en", label: "100% Tiếng Anh" },
  { id: "vi", label: "100% Tiếng Việt" },
  { id: "zh", label: "中文" },
  { id: "hi", label: "हिन्दी" },
  { id: "es", label: "Español" },
] as const;
const MUSIC_MV_LEN_OPTIONS = [
  { id: "short", label: "Nhanh 30s (~480 credits)" },
  { id: "full", label: "Đầy đủ 60s (~900 credits)" },
] as const;

type MusicMvSectionDraft = {
  id: string;
  section_name: string;
  duration_ms: number;
  bg_scene: string;
  character_mode: string;
  lines: string[];
  flashcard: { title: string; subtitle: string; highlight: string; show_product_image?: boolean };
  speech_bubbles: Array<{ speaker: string; text: string }>;
};
type MusicMvScriptDraft = {
  song_title: string;
  summary: string;
  music_genre: string;
  custom_music_prompt: string;
  bpm: number;
  format_length: string;
  language: string;
  detected_brand_color?: string;
  sections: MusicMvSectionDraft[];
  recap_items: Array<{ label: string; detail: string }>;
};

function buildSampleModularScriptJson(brandName: string, websiteUrl: string): string {
  const brand = (brandName || "Reviewlab").trim();
  let host = "reviewlab.app";
  try { if (websiteUrl) host = new URL(websiteUrl).hostname.replace(/^www\./, ""); } catch {}
  return JSON.stringify({
    scenes: [
      { id: "m01", type: "minimal_story", duration_s: 5.0, data: { lines: ["Là người xây sản phẩm, bạn luôn có ý tưởng.", "Nhưng để biến ý tưởng thành tăng trưởng...", "Bạn cần một hệ thống."] } },
      { id: "m02", type: "brand_intro", duration_s: 4.0, data: { kicker: "Giới thiệu", brand } },
      { id: "m03", type: "hero_modal", duration_s: 3.0, data: { title: "Nền tảng tự động hóa bằng AI" } },
      { id: "m04", type: "bento_showcase", duration_s: 4.5, data: { top_left: "Đưa quy trình", center: "sản xuất nội dung", bottom_right: "trong tầm tay." } },
      { id: "m05", type: "ai_prompt_modal", duration_s: 4.5, data: { label: `Tùy biến bằng AI · ${brand}`, phrase1: "Dùng ngôn ngữ tự nhiên để", phrase2: "biến ý tưởng thành video AI." } },
      { id: "m06", type: "venn_chart_split", duration_s: 4.5, data: { line1: "Kiểm chứng hiệu quả", line2: "bằng dữ liệu thực tế." } },
      { id: "m07", type: "ai_tree_builder", duration_s: 5.5, data: { header: "Trợ lý AI giúp tinh chỉnh dễ dàng (và đầy hứng thú).", prompt: `Tạo quy trình tăng trưởng tự động cho ${brand}.`, tag1: "PHÂN TÍCH TỰ ĐỘNG", tag2: "TỐI ƯU 90 NGÀY", nodes: [{ code: "AI 01", title: "Phân tích dữ liệu sản phẩm" }, { code: "AI 02", title: "Dựng bố cục & hiệu ứng theo nhịp" }, { code: "AI 03", title: "Xuất bản đồng bộ đa nền tảng" }] } },
      { id: "m08", type: "one_click_ripple", duration_s: 3.5, data: { pre: "Kích hoạt chiến dịch chỉ với một", button: "click" } },
      { id: "m09", type: "bauhaus_trio", duration_s: 4.5, data: { words: ["Chia sẻ,", "tùy biến,", "và bứt phá."] } },
      { id: "m10", type: "persona_roller", duration_s: 4.0, data: { prefix: "Dù bạn là:", personas: ["Founder", "Marketer", "Designer", "Agency", "Creator"] } },
      { id: "m11", type: "skyline_outro", duration_s: 5.0, data: { skyline1: "Sức mạnh sản xuất chuẩn Studio", skyline2: "nay nằm trong tay bạn.", brand, domain: host, tagline1: "Chiến lược bài bản.", tagline2: "Đơn giản hóa bằng AI." } },
    ],
  }, null, 2);
}

function buildSampleKineticScriptJson(brandName: string, websiteUrl: string): string {
  const brand = (brandName || "NOVA STUDIO").trim();
  let host = "nova-studio.app";
  try { if (websiteUrl) host = new URL(websiteUrl).hostname.replace(/^www\./, ""); } catch {}
  const parts = brand.split(/\s+/).filter(Boolean);
  const word1 = (parts[0] || "NOVA").toUpperCase().slice(0, 10);
  const word2 = (parts[1] || "STUDIO").toUpperCase().slice(0, 10);
  return JSON.stringify({
    theme: { primary: "#DC0A14", primary_dark: "#6B0206", dark: "#070102", light: "#FFFFFF" },
    scenes: [
      { id: "k01", type: "cursor_pill_headline", narration: "Mỗi thương hiệu lớn đều bắt đầu", min_duration_s: 2.4, data: { prefix: "Mỗi thương hiệu", highlight: "Bắt Đầu" } },
      { id: "k02", type: "blank_flash", narration: "từ một trang giấy trắng.", min_duration_s: 1.6, data: { line1: "Trang Giấy", line2: "Trắng" } },
      { id: "k03", type: "trash_painpoints", narration: "Thông điệp mờ nhạt. Hình ảnh rời rạc. Tương tác tụt dốc.", min_duration_s: 4.2, data: { items: ["Thông điệp mờ nhạt", "Hình ảnh thiếu đồng nhất", "Tương tác tụt dốc"] } },
      { id: "k04", type: "cursor_select_zoom", narration: "Rồi bản sắc thật sự xuất hiện.", min_duration_s: 2.3, data: { before: "Khi", selected: "Bản Sắc", after: "lên tiếng" } },
      { id: "k05", type: "eye_pillars", narration: "Nhận diện rõ nét. Chuyển động cuốn hút. Câu chuyện chạm cảm xúc. Và dấu ấn khó quên.", min_duration_s: 5.4, data: { pillars: [{ label: "Nhận diện", icon: "fingerprint", pos: "tr" }, { label: "Chuyển động", icon: "move", pos: "tl" }, { label: "Câu chuyện", icon: "book", pos: "bl" }, { label: "Dấu ấn", icon: "award", pos: "br" }] } },
      { id: "k06", type: "kinetic_beats", narration: `Đó là lúc ${brand} thực sự bừng sáng.`, min_duration_s: 2.8, data: { beats: [{ text: "Đó là lúc", style: "sub" }, { text: brand.toUpperCase(), style: "mega" }, { text: "Bừng sáng", style: "sub" }] } },
      { id: "k07", type: "wave_metrics", narration: "Hơn hai nghìn năm trăm khách hàng mới, tỷ lệ nhấp tăng ba phẩy ba lần và bốn trăm phần trăm tương tác.", min_duration_s: 5.8, data: { metrics: [{ value: "+2500", label: "Followers mới", icon: "users" }, { value: "3.3x", label: "CTR tăng vọt", icon: "percent" }, { value: "+400%", label: "Tương tác thật", icon: "sync" }] } },
      { id: "k08", type: "kinetic_pan_trio", narration: "Thêm tiếp cận. Thêm giữ chân. Thêm tin tưởng.", min_duration_s: 3.0, data: { prefix: "Thêm", words: ["Tiếp Cận", "Giữ Chân", "Tin Tưởng"] } },
      { id: "k09", type: "cta_move", narration: "Muốn bứt phá năm 2026, hãy để thương hiệu chuyển động.", min_duration_s: 4.0, data: { line1_pre: "Muốn", line1_bold: "Bứt Phá", line2: "trong năm 2026", prompt_pre: "Hãy để thương hiệu", prompt_bold: "Của Bạn", giant_top: "MO", giant_bottom: "VE" } },
      { id: "k10", type: "outro_cursor", narration: brand, min_duration_s: 2.4, data: { word1, word2, tagline: host } },
    ],
  }, null, 2);
}


function defaultBadgeForRole(role: string): string {
  const map: Record<string, string> = {
    hook: "MỞ ĐẦU",
    problem: "VẤN ĐỀ",
    demo: "THAO TÁC",
    feature: "TÍNH NĂNG",
    result: "HIỆU QUẢ",
    cta: "TRẢI NGHIỆM",
  };
  return map[role.toLowerCase()] ?? "ĐIỂM NỔI BẬT";
}

function fallbackSceneHeadline(scene: Json, scriptContent: Json): string {
  const role = text(scene.role).toLowerCase();
  const conceptTitle = text(record(scriptContent.concept).title);
  const hookText = text(record(scriptContent.hook).text);
  const ctaText = text(record(scriptContent.cta).text);
  const firstClaim = text(list(scene.claims)[0]?.text);
  const narration = list(scene.narration_segments).map(segment => text(segment.text)).join(" ");
  const raw =
    (role === "hook" ? conceptTitle || hookText : "") ||
    (role === "cta" ? ctaText : "") ||
    firstClaim ||
    text(scene.subtitle_text) ||
    narration ||
    "Khám phá sản phẩm";
  const words = raw.trim().split(/\s+/u).filter(Boolean);
  return words.slice(0, 8).join(" ").slice(0, 56);
}


const P1_DURATION_INSTRUCTION =
  "Độ dài lời đọc phải phù hợp lượng thông tin sản phẩm đã xác minh, khoảng 80–150 từ tiếng Việt và tuyệt đối để TTS/video hoàn chỉnh dưới 60 giây. Không kéo dài cho đủ thời gian, ưu tiên đủ ý, câu ngắn, không lặp và không thêm claim ngoài PKB.";
const P1_DURATION_REVISION_FEEDBACK =
  "Rút lời đọc vừa đủ giới thiệu sản phẩm và bảo đảm TTS/video hoàn chỉnh dưới 60 giây. Giữ đủ ý chính, claim có nguồn và tối thiểu hai tư liệu sản phẩm; bỏ câu lặp hoặc từ đệm.";
const VIDEO_DESCRIPTION_LIMIT = 1900;

function record(value: unknown): Json {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Json : {};
}

function list(value: unknown): Json[] {
  return Array.isArray(value) ? value.map(record) : [];
}

function text(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function factValue(value: unknown): string {
  if (typeof value === "string") return value;
  const item = record(value);
  return text(item.value);
}

function suggestedProductDescription(data: Json): string {
  const identity = record(data.identity);
  const productName = factValue(identity.name) || "Sản phẩm";
  const featureSummaries = list(data.features).map(feature => (
    text(feature.description) || text(feature.name)
  )).map(value => value.trim()).filter(Boolean).slice(0, 3);
  if (!featureSummaries.length) return "";
  const joined = featureSummaries.join(" ").replace(/\s+/gu, " ").trim();
  return `${productName} cung cấp ${joined.charAt(0).toLocaleLowerCase("vi")}${joined.slice(1)}`.slice(0, 900);
}

function defaultProductCta(productName: string, websiteUrl: string): { text: string; destination: string | null } | undefined {
  const cleanName = productName.trim();
  let domain = "";
  let cleanUrl = "";
  try {
    if (websiteUrl.trim()) {
      const parsed = new URL(websiteUrl.trim());
      domain = parsed.hostname.replace(/^www\./i, "");
      cleanUrl = parsed.origin + (parsed.pathname === "/" ? "" : parsed.pathname);
    }
  } catch {}
  if (cleanName && domain && cleanName.toLowerCase() !== domain.toLowerCase()) {
    return { text: `Xem thêm thông tin về ${cleanName} tại ${domain}.`, destination: cleanUrl || null };
  }
  if (domain) {
    return { text: `Xem thêm thông tin tại ${domain}.`, destination: cleanUrl || null };
  }
  if (cleanName) {
    return { text: `Xem thêm thông tin về ${cleanName}.`, destination: null };
  }
  return undefined;
}

function isVideoAsset(asset: Json | undefined): boolean {
  return text(asset?.kind) === "screen_recording" || /\.(webm|mp4|mov)$/iu.test(text(asset?.path));
}

function narrationWordCount(script: Json): number {
  return list(record(script.content).scenes).reduce((total, scene) => (
    total + list(scene.narration_segments).reduce((sceneTotal, segment) => (
      sceneTotal + text(segment.text).trim().split(/\s+/u).filter(Boolean).length
    ), 0)
  ), 0);
}

function boundedVideoDescription(parts: string[]): string {
  const normalized = parts.filter(Boolean).join("\n").replace(/\s+/gu, " ").trim();
  if (normalized.length <= VIDEO_DESCRIPTION_LIMIT) return normalized;
  const clipped = normalized.slice(0, VIDEO_DESCRIPTION_LIMIT - 1);
  const boundary = Math.max(clipped.lastIndexOf(". "), clipped.lastIndexOf("; "), clipped.lastIndexOf(" "));
  return `${clipped.slice(0, boundary > 1200 ? boundary : clipped.length).trim()}…`;
}

function scriptIntent(goal: string): string {
  if (goal === "education") return "education";
  if (goal === "sales") return "conversion";
  if (goal === "traffic" || goal === "follow") return "consideration";
  return "awareness";
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : "Có lỗi không xác định.";
}


function idempotency(prefix: string): string {
  return `${prefix}-${crypto.randomUUID()}`;
}


export function LocalP1Flow({ onReset }: { onReset?: () => void }) {
  const renderCatalog = useRenderCatalog();
  void onReset;
  const { account } = useAuth();
  const workspaceStorage = useWorkspaceStorage(account?.id);
  const { workflowMode, setWorkflowMode, theme, t, language } = usePreferences();
  const { users: studioUsers, ready: studioReady, commit: commitStudio, syncAction: syncStudioAction } = useStudio();
  const studioUser = studioUsers.find(item => item.id === "demo");
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [stage, setStage] = useState<Stage>("intake");
  const { autoRunning, setAutoRunning, autoPhase, setAutoPhase, autoElapsedSec, setAutoElapsedSec, autoMotionPaused, setAutoMotionPaused, autoSubmittedUrl, setAutoSubmittedUrl, autoCompletedVideos, setAutoCompletedVideos, autoScrollRef, autoRunStartedRef } = useAutomationState();
  const [session, setSession] = useState<Session>({});
  const sessionRef = useRef<Session>({});
  const [savedSessions, setSavedSessions] = useState<Session[]>([]);
  const [url, setUrl] = useState("");
  const [ownerContext, setOwnerContext] = useState("");
  const [preferences, setPreferences] = useState("");
  const [audience, setAudience] = useState("");
  const [videoGoal, setVideoGoal] = useState("brand");
  const [manualLogin, setManualLogin] = useState(false);
  const [discoveryMode, setDiscoveryMode] = useState<"public" | "authenticated">("public");
  const [enableResearch, setEnableResearch] = useState(true);
  const [researchFocus, setResearchFocus] = useState("");
  const [researchUrlsText, setResearchUrlsText] = useState("");
  const [researchLoading, setResearchLoading] = useState(false);
  const [researchReport, setResearchReport] = useState<Json | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [crawlJob, setCrawlJob] = useState<Json | null>(null);
  const [pkb, setPkb] = useState<Json | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [descriptionSuggested, setDescriptionSuggested] = useState(false);
  const [script, setScript] = useState<Json | null>(null);
  const [feedback, setFeedback] = useState("");
  const [template, setTemplate] = useState(DEFAULT_VIDEO_PREFS.template);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [outputLanguage, setOutputLanguage] = useState<UiLanguage>(language);
  const [productDemo, setProductDemo] = useState<Record<string, boolean>>({});
  const [hostGender, setHostGender] = useState<"auto" | "female" | "male">("auto");
  const [editorialPalettes, setEditorialPalettes] = useState<Record<string, string>>({});
  const [editorialDraft, setEditorialDraft] = useState({ key: "", json: "" });
  const [editorialBusy, setEditorialBusy] = useState(false);
  const [ratio, setRatio] = useState(DEFAULT_VIDEO_PREFS.ratio);
  const [resolution, setResolution] = useState(DEFAULT_VIDEO_PREFS.resolution);
  const [transition, setTransition] = useState(DEFAULT_VIDEO_PREFS.transition);
  const [captionStyle, setCaptionStyle] = useState(DEFAULT_VIDEO_PREFS.captionStyle ?? "highlight-box");
  const [voice, setVoice] = useState(DEFAULT_VIDEO_PREFS.voice ?? "auto");
  const [sfxPreset, setSfxPreset] = useState(DEFAULT_VIDEO_PREFS.sfxPreset ?? "subtle");
  const [sfxSource, setSfxSource] = useState<SfxSourceMode>("elevenlabs-fresh");
  const [bgmPreset, setBgmPreset] = useState(DEFAULT_VIDEO_PREFS.bgmPreset ?? "lofi-tech");
  const [bgColor, setBgColor] = useState(DEFAULT_VIDEO_PREFS.bgColor ?? "#FAF3EC");
  const [accentColor, setAccentColor] = useState(DEFAULT_VIDEO_PREFS.accentColor ?? "#E44332");
  const [cardColor, setCardColor] = useState(DEFAULT_VIDEO_PREFS.cardColor ?? "#FFFFFF");
  const [designPalettes, setDesignPalettes] = useState<DesignPalette[]>([]);
  const [designSummary, setDesignSummary] = useState("");
  const [detectedColors, setDetectedColors] = useState<string[]>([]);
  const [designLoading, setDesignLoading] = useState(false);
  const [previewSceneIndex, setPreviewSceneIndex] = useState(0);
  const designSuggestedForRef = useRef<string>("");
  const [requestedDuration, setRequestedDuration] = useState(42);
  const [entryUrl, setEntryUrl] = useState(false);
  const [sceneDrafts, setSceneDrafts] = useState<SceneDraft[]>([]);
  const [kineticScriptJson, setKineticScriptJson] = useState("");
  const [modularAngle, setModularAngle] = useState<ModularStoryAngle>("launch");
  const [modularLength, setModularLength] = useState<ModularFormatLength>("standard");
  const [modularSeed, setModularSeed] = useState(1);
  const [modularPalette, setModularPalette] = useState<ModularPalettePresetId>("swiss-classic");
  const [modularTexture, setModularTexture] = useState<ModularGridTexture>("grid");
  const [modularIntro, setModularIntro] = useState<ModularIntroStyle>("tunnel");
  const [modularOutro, setModularOutro] = useState<ModularOutroStyle>("skyline");
  const [modularTempo, setModularTempo] = useState<ModularTempo>(120);
  const [modularAllowPortrait, setModularAllowPortrait] = useState(false);
  const [modularMediaIds, setModularMediaIds] = useState<string[]>([]);
  const [modularScenes, setModularScenes] = useState<ModularSceneItem[]>([]);
  const [modularSummary, setModularSummary] = useState("");
  const [modularSource, setModularSource] = useState("");
  const [modularBrandColor, setModularBrandColor] = useState("");
  const [modularLoading, setModularLoading] = useState(false);
  const [modularPreviewIdx, setModularPreviewIdx] = useState(0);
  const modularAutoKeyRef = useRef<string>("");
  const [kineticAngle, setKineticAngle] = useState<KineticStoryAngle>("brand-impact");
  const [kineticLength, setKineticLength] = useState<KineticFormatLength>("standard");
  const [kineticSeed, setKineticSeed] = useState(1);
  const [kineticTheme, setKineticTheme] = useState<KineticThemePresetId>("crimson-agency");
  const [kineticAudioMode, setKineticAudioMode] = useState<KineticAudioMode>("music-sfx");
  const [kineticMediaIds, setKineticMediaIds] = useState<string[]>([]);
  const [kineticScenes, setKineticScenes] = useState<KineticSceneItem[]>([]);
  const [kineticSummary, setKineticSummary] = useState("");
  const [kineticSource, setKineticSource] = useState("");
  const [kineticBrandColor, setKineticBrandColor] = useState("");
  const [kineticLoading, setKineticLoading] = useState(false);
  const [kineticPreviewIdx, setKineticPreviewIdx] = useState(0);
  const kineticAutoKeyRef = useRef<string>("");
  const [stompAngle, setStompAngle] = useState<StompStoryAngle>("launch-punch");
  const [stompLength, setStompLength] = useState<StompFormatLength>("ads");
  const [stompLanguage, setStompLanguage] = useState<StompLanguage>("en");
  const [stompVocalTag, setStompVocalTag] = useState(true);
  const [stompSeed, setStompSeed] = useState(1);
  const [stompPalette, setStompPalette] = useState<StompPalettePresetId>("cyber-mint");
  const [stompTempo, setStompTempo] = useState<StompTempo>(128);
  const [stompMediaIds, setStompMediaIds] = useState<string[]>([]);
  const [stompScenes, setStompScenes] = useState<StompSceneItem[]>([]);
  const [stompVariation, setStompVariation] = useState<StompVariationMeta | null>(null);
  const [stompSeenFingerprints, setStompSeenFingerprints] = useState<string[]>([]);
  const [stompSummary, setStompSummary] = useState("");
  const [stompSource, setStompSource] = useState("");
  const [stompBrandColor, setStompBrandColor] = useState("");
  const [stompLoading, setStompLoading] = useState(false);
  const [stompPreviewIdx, setStompPreviewIdx] = useState(0);
  const stompAutoKeyRef = useRef<string>("");
  const [swissAngle, setSwissAngle] = useState<SwissStoryAngle>("product-showreel");
  const [swissLength, setSwissLength] = useState<SwissFormatLength>("standard");
  const [swissLanguage, setSwissLanguage] = useState<SwissLanguage>("en");
  const [swissVocalTag, setSwissVocalTag] = useState(false);
  const [swissSeed, setSwissSeed] = useState(1);
  const [swissPalette, setSwissPalette] = useState<SwissPalettePresetId>("vermilion-carbon");
  const [swissTempo, setSwissTempo] = useState<SwissTempo>(120);
  const [swissMediaIds, setSwissMediaIds] = useState<string[]>([]);
  const [swissScenes, setSwissScenes] = useState<SwissSceneItem[]>([]);
  const [swissSummary, setSwissSummary] = useState("");
  const [swissSource, setSwissSource] = useState("");
  const [swissBrandColor, setSwissBrandColor] = useState("");
  const [swissLoading, setSwissLoading] = useState(false);
  const [swissPreviewIdx, setSwissPreviewIdx] = useState(0);
  const swissAutoKeyRef = useRef<string>("");
  const [musicMvSource, setMusicMvSource] = useState<"elevenlabs" | "upload">("elevenlabs");
  const [musicMvGenre, setMusicMvGenre] = useState<string>("street-pop-rap");
  const [musicMvCustomPrompt, setMusicMvCustomPrompt] = useState<string>("");
  const [musicMvLanguage, setMusicMvLanguage] = useState<"bilingual" | UiLanguage>("bilingual");
  const [musicMvLength, setMusicMvLength] = useState<"short" | "full">("short");
  const [musicMvSeed, setMusicMvSeed] = useState<number>(1);
  const [musicMvScript, setMusicMvScript] = useState<MusicMvScriptDraft | null>(null);
  const [musicMvBrandColor, setMusicMvBrandColor] = useState<string>("");
  const [musicMvLoading, setMusicMvLoading] = useState<boolean>(false);
  const [musicMvAudioPath, setMusicMvAudioPath] = useState<string>("");
  const [musicMvAudioName, setMusicMvAudioName] = useState<string>("");
  const [musicMvAudioDur, setMusicMvAudioDur] = useState<number | null>(null);
  const [musicMvAudioUploading, setMusicMvAudioUploading] = useState<boolean>(false);
  const [musicMvPreferAudioLyrics, setMusicMvPreferAudioLyrics] = useState<boolean>(false);
  const [videoJob, setVideoJob] = useState<Json | null>(null);
  const [stoppingRun, setStoppingRun] = useState(false);
  const activeRunAbortRef = useRef<AbortController | null>(null);
  const activeJobIdRef = useRef<string>("");

  function beginAbortableRun(): AbortSignal {
    activeRunAbortRef.current?.abort();
    const controller = new AbortController();
    activeRunAbortRef.current = controller;
    return controller.signal;
  }

  async function stopActiveRun() {
    if (stoppingRun) return;
    setStoppingRun(true);
    try {
      activeRunAbortRef.current?.abort();
      activeRunAbortRef.current = null;
      const targetJobId =
        activeJobIdRef.current
        || sessionRef.current.videoJobId
        || sessionRef.current.crawlJobId
        || "";
      activeJobIdRef.current = "";
      if (targetJobId) {
        await post<Json>(`jobs/${targetJobId}/cancel`, {}).catch(() => undefined);
      }
      save({
        crawlJobId: sessionRef.current.pkbVersion ? sessionRef.current.crawlJobId : undefined,
        videoJobId: undefined,
      });
      setAutoRunning(false);
      setBusy(false);
      setError("");
      setStatus("Đã dừng dự án theo yêu cầu.");
    } finally {
      setStoppingRun(false);
    }
  }

  const parsedKineticScript = useMemo(() => {
    const raw = kineticScriptJson.trim();
    if (!raw) return { ok: true as const, value: null as Json | null, count: 0, error: "" };
    try {
      const obj = JSON.parse(raw) as Json;
      const sc = Array.isArray(obj?.scenes) ? obj.scenes : [];
      if (!sc.length) return { ok: false as const, value: null, count: 0, error: "JSON cần có mảng scenes (ít nhất 1 cảnh)." };
      return { ok: true as const, value: obj, count: sc.length, error: "" };
    } catch {
      return { ok: false as const, value: null, count: 0, error: "JSON không hợp lệ — kiểm tra lại dấu phẩy hoặc ngoặc." };
    }
  }, [kineticScriptJson]);
  const stepHeadingRef = useRef<HTMLHeadingElement>(null);
  const didMountStageRef = useRef(false);

  useEffect(() => {
    let alive = true;
    void getP1AccessToken().then(token => { if (alive) setAccessToken(token); });
    const supabase = getSupabase();
    if (!supabase) return () => { alive = false; };
    const { data: sub } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      if (alive) setAccessToken(nextSession?.access_token ?? null);
    });
    return () => { alive = false; sub.subscription.unsubscribe(); };
  }, []);

  useEffect(() => {
    if (!didMountStageRef.current) {
      didMountStageRef.current = true;
      return;
    }
    stepHeadingRef.current?.focus({ preventScroll: false });
  }, [stage]);

  useEffect(() => {
    queueMicrotask(() => {
      try {
        const saved = JSON.parse(workspaceStorage.getItem(STORAGE_KEY) ?? "{}") as Session;
        const history = JSON.parse(workspaceStorage.getItem(SESSION_HISTORY_KEY) ?? "[]") as Session[];
        const validHistory = Array.isArray(history) ? history.filter(item => Boolean(item.productId)) : [];
        const sessions = saved.productId
          ? [saved, ...validHistory.filter(item => item.productId !== saved.productId)]
          : validHistory;
        setSavedSessions(sessions);
        if (sessions.length) workspaceStorage.setItem(SESSION_HISTORY_KEY, JSON.stringify(sessions));
        window.dispatchEvent(new Event(P1_SESSIONS_EVENT));
        sessionRef.current = saved;
        setSession(saved);
        setUrl(saved.url ?? "");
        if (!saved.productId) {
          const intake = JSON.parse(workspaceStorage.getItem(INTAKE_KEY) ?? "null") as {
            url?: string;
            template?: string;
            ratio?: string;
            resolution?: string;
            duration?: number;
            voice?: string;
            audioMode?: KineticAudioMode;
            scriptLanguage?: "en" | "vi";
            includeProductDemo?: boolean;
            sfxSource?: SfxSourceMode;
            autoRun?: boolean;
          } | null;
          if (intake?.url) {
            setUrl(intake.url);
            setEntryUrl(true);
            setRequestedDuration(intake.duration || 42);
            const resolvedTpl = resolveP1Template(intake.template ?? "");
            const resolvedCap = templateCapability(resolvedTpl);
            const resolvedRatio = resolvedCap.lockedRatio ?? intake.ratio ?? resolvedCap.defaultRatio ?? DEFAULT_VIDEO_PREFS.ratio;
            const resolvedRes = intake.resolution || DEFAULT_VIDEO_PREFS.resolution;
            const resolvedVoice = intake.voice || DEFAULT_VIDEO_PREFS.voice || "vi-VN-HoaiMyNeural";
            if (intake.audioMode) setKineticAudioMode(intake.audioMode);
            if (intake.sfxSource) setSfxSource(intake.sfxSource);
            if (typeof intake.includeProductDemo === "boolean") {
              const include = intake.includeProductDemo;
              setProductDemo(current => ({ ...current, [resolvedTpl]: include }));
            }
            if (intake.scriptLanguage) {
              setOutputLanguage(intake.scriptLanguage);
              if (resolvedTpl === "swiss-lab") setSwissLanguage(intake.scriptLanguage);
              else if (resolvedTpl === "stomp-typo") setStompLanguage(intake.scriptLanguage);
            }
            workspaceStorage.setItem(VIDEO_PREFS_KEY, JSON.stringify({ template: resolvedTpl, ratio: resolvedRatio, resolution: resolvedRes, transition: DEFAULT_VIDEO_PREFS.transition, voice: resolvedVoice }));
            if (intake.autoRun && !autoRunStartedRef.current) {
              autoRunStartedRef.current = true;
              workspaceStorage.setItem(INTAKE_KEY, JSON.stringify({ ...intake, autoRun: false }));
              void runAutomationPipeline({
                targetUrl: intake.url,
                targetTemplate: resolvedTpl,
                targetRatio: resolvedRatio,
                targetResolution: resolvedRes,
                targetDuration: intake.duration || 42,
                targetVoice: resolvedVoice,
                targetAudioMode: intake.audioMode,
                targetScriptLanguage: intake.scriptLanguage,
                targetOutputLanguage: intake.scriptLanguage,
                targetIncludeProductDemo: intake.includeProductDemo,
                targetSfxSource: intake.sfxSource,
              });
            }
          }
        }
        setOwnerContext(saved.ownerContext ?? "");
        setPreferences(saved.preferences ?? "");
        setAudience(saved.audience ?? "");
        setVideoGoal(saved.videoGoal ?? "brand");
        setManualLogin(saved.manualLogin ?? false);
        setDiscoveryMode(saved.discoveryMode ?? (saved.manualLogin ? "authenticated" : "public"));
        setEnableResearch(saved.enableResearch ?? true);
        setResearchFocus(saved.researchFocus ?? "");
        setResearchUrlsText(saved.researchUrlsText ?? "");
        setFeedback(saved.revisionFeedback ?? "");
        const videoPreferences = JSON.parse(
          workspaceStorage.getItem(VIDEO_PREFS_KEY) ?? JSON.stringify(DEFAULT_VIDEO_PREFS),
        ) as VideoPreferences;
        const rawTpl = videoPreferences.template || DEFAULT_VIDEO_PREFS.template;
        const tpl = resolveP1Template(rawTpl);
        const tplColors = TEMPLATE_DEFAULT_COLORS[tpl] ?? TEMPLATE_DEFAULT_COLORS["offset-shadow"];
        const tplFx = TEMPLATE_DEFAULT_EFFECTS[tpl] ?? TEMPLATE_DEFAULT_EFFECTS["offset-shadow"];
        setTemplate(tpl);
        setRatio(videoPreferences.ratio || DEFAULT_VIDEO_PREFS.ratio);
        setResolution(videoPreferences.resolution || DEFAULT_VIDEO_PREFS.resolution);
        setTransition(videoPreferences.transition || tplFx.transition);
        setCaptionStyle(videoPreferences.captionStyle || tplFx.captionStyle);
        setVoice(videoPreferences.voice || DEFAULT_VIDEO_PREFS.voice || "auto");
        setSfxPreset(videoPreferences.sfxPreset || DEFAULT_VIDEO_PREFS.sfxPreset || "subtle");
        setBgmPreset(videoPreferences.bgmPreset || tplFx.bgmPreset);
        setBgColor(videoPreferences.bgColor || tplColors.bg);
        setAccentColor(videoPreferences.accentColor || tplColors.accent);
        setCardColor(videoPreferences.cardColor || tplColors.card);
        if (saved.videoJobId || saved.scriptApproved) setStage("production");
        else if (saved.scriptRevision) setStage("script");
        else if (saved.pkbVersion) setStage("pkb");
        else if (saved.crawlJobId || saved.loginRequired) setStage("crawl");
        const pendingId = workspaceStorage.getItem(P1_PENDING_OPEN_KEY);
        if (pendingId) {
          const target = sessions.find(item => item.productId === pendingId) ?? readP1Sessions(workspaceStorage).find(item => item.productId === pendingId);
          workspaceStorage.removeItem(P1_PENDING_OPEN_KEY);
          if (target) openSavedProject(target);
        } else if (saved.productId) {
          void resume(saved);
        }
      } catch { workspaceStorage.removeItem(STORAGE_KEY); }
    });
  }, [autoRunStartedRef]);

  useEffect(() => {
    const handleOpen = (event: Event) => {
      const target = (event as CustomEvent<Session>).detail;
      if (target?.productId) openSavedProject(target);
    };
    window.addEventListener(P1_OPEN_EVENT, handleOpen);
    return () => window.removeEventListener(P1_OPEN_EVENT, handleOpen);
  }, []);

  const pkbData = record(pkb?.data);
  const features = list(pkbData.features);
  const pricingPlans = list(record(pkbData.pricing).plans);
  const useCases = list(pkbData.use_cases);
  const audiencesList = list(pkbData.audiences);
  const usps = list(pkbData.usp);
  const sources = list(pkb?.sources);
  const sourceTypeById = useMemo(() => {
    const map = new Map<string, string>();
    for (const src of sources) {
      const id = text(src.id);
      if (id) map.set(id, text(src.page_type, "other"));
    }
    return map;
  }, [sources]);
  const directSourceCount = useMemo(
    () => sources.filter(src => !text(src.page_type).startsWith("research")).length,
    [sources],
  );
  const researchSourceCount = useMemo(
    () => sources.filter(src => text(src.page_type).startsWith("research")).length,
    [sources],
  );
  function isResearchOrigin(item: Json) {
    const sid = text(item.source_id);
    if (!sid) return false;
    return (sourceTypeById.get(sid) ?? "").startsWith("research");
  }
  function parseResearchUrls(raw: string): string[] {
    return raw
      .split(/[\r\n,]+/)
      .map(item => item.trim())
      .filter(item => /^https?:\/\/.+/i.test(item))
      .slice(0, 5);
  }
  const scriptContent = record(script?.content);
  const scenes = list(scriptContent.scenes);
  const scriptNarrationWords = script ? narrationWordCount(script) : 0;
  const manifest = record(videoJob?.result_manifest);
  const qa = record(manifest.qa);
  const assets = useMemo(() => list(record(crawlJob?.result_manifest).assets), [crawlJob]);
  const cloudMedia = useCloudMedia([
    ...(assets.length && session.crawlJobId ? [session.crawlJobId] : []),
    ...(qa.passed && session.videoJobId ? [session.videoJobId] : []),
    ...autoCompletedVideos.map(item => item.jobId),
  ], account?.id);
  function mediaUrl(path: string) {
    return cloudMedia.cloud ? cloudMedia.urls[path] : p1MediaUrl(path, accessToken);
  }
  const [creativeInputs, setCreativeInputs] = useState<Record<string,string>>({});
  const [creativeSuggestions, setCreativeSuggestions] = useState<{id:string;reason:string}[]>([]);
  const [creativeSuggestionSource, setCreativeSuggestionSource] = useState("");
  const [creativeSuggestBusy, setCreativeSuggestBusy] = useState(false);
  const chosenTemplate = TEMPLATE_CATALOG.find(item => item.id === template);
  const chosenTemplatePreview = getTemplatePreview(template);
  const useRecordedPreview = chosenTemplatePreview &&
    (isEditorialTemplate(template) || chosenTemplate?.badge === "PRESET");
  const creativeSpec = CREATIVE_TEMPLATES.find(t=>t.id===template);

  function save(patch: Partial<Session>) {
    const current = sessionRef.current;
    const next = { ...current, ...patch, ...(current.productId || patch.productId ? { savedAt: new Date().toISOString() } : {}) };
    sessionRef.current = next;
    setSession(next);
    workspaceStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    if (next.productId) {
      const history = [next, ...savedSessions.filter(item => item.productId !== next.productId)].slice(0, 50);
      workspaceStorage.setItem(SESSION_HISTORY_KEY, JSON.stringify(history));
      setSavedSessions(history);
      window.dispatchEvent(new Event(P1_SESSIONS_EVENT));
    }
    if ("projectName" in patch || "url" in patch || "productId" in patch) {
      window.dispatchEvent(new Event(P1_TITLE_EVENT));
    }
  }

  function clearError() { setError(""); }

  async function loadPkb(productId: string, version: number) {
    const value = await api<Json>(`products/${productId}/pkb/${version}`);
    setPkb(value);
    const data = record(value.data);
    const item = record(data.identity);
    const pkbName = factValue(item.name);
    setName(pkbName);
    if (pkbName && sessionRef.current.projectName !== pkbName) {
      save({ projectName: pkbName });
    }
    const verifiedDescription = factValue(item.description);
    const suggestion = verifiedDescription || suggestedProductDescription(data);
    setDescription(suggestion);
    setDescriptionSuggested(!verifiedDescription && Boolean(suggestion));
    setStage("pkb");
  }

  async function loadScript(productId: string, revision: number) {
    const value = await api<Json>(`products/${productId}/scripts/${revision}`);
    setScript(value);
    const content = record(value.content);
    setSceneDrafts(list(content.scenes).map((scene, index) => ({
      id: text(scene.scene_id, `s${String(index + 1).padStart(2, "0")}`),
      headline: fallbackSceneHeadline(scene, content),
      badge: defaultBadgeForRole(text(scene.role, "feature")),
      highlights: list(scene.claims).map(c => text(c.text).trim().slice(0, 64)).filter(Boolean).slice(0, 2),
      subtitle: text(scene.subtitle_text) || list(scene.narration_segments).map(segment => text(segment.text)).join(" "),
      assetId: text(record(scene.visual_plan).asset_id),
      motion: ["zoom_in", "pan_right", "zoom_out", "pan_left"][index % 4],
    })));
    setPreviewSceneIndex(0);
    if (narrationWordCount(value) > 150) {
      setFeedback(current => current.trim() ? current : P1_DURATION_REVISION_FEEDBACK);
    }
    setStage("script");
  }

  async function runDesignSuggest(
    productId: string | undefined = session.productId,
    revision: number | undefined = session.scriptRevision,
    crawlJobId: string | undefined = session.crawlJobId,
    targetTemplate: string = template,
  ) {
    if (!productId || !revision) return;
    setDesignLoading(true);
    try {
      const result = await post<Json>(`products/${productId}/scripts/${revision}/design-suggest`, {
        template: targetTemplate,
        crawl_job_id: crawlJobId ?? null,
      });
      const aiScenes = list(result.scenes);
      const byId = new Map(aiScenes.map(item => [text(item.scene_id), item]));
      if (byId.size > 0) {
        setSceneDrafts(current => current.map(scene => {
          const suggested = byId.get(scene.id);
          if (!suggested) return scene;
          const aiHighlights = Array.isArray(suggested.highlights)
            ? suggested.highlights.filter((h): h is string => typeof h === "string" && Boolean(h.trim())).slice(0, 2)
            : [];
          return {
            ...scene,
            headline: text(suggested.headline, scene.headline),
            badge: text(suggested.badge, scene.badge),
            highlights: aiHighlights.length ? aiHighlights : scene.highlights,
            layout: text(suggested.layout, scene.layout ?? "auto") || "auto",
            motion: text(suggested.motion, scene.motion) || scene.motion,
            statValue: text(suggested.stat_value, scene.statValue ?? ""),
          };
        }));
      }
      const palettes = list(result.palettes).map(item => ({
        id: text(item.id),
        name: text(item.name),
        reason: text(item.reason),
        bg_color: text(item.bg_color, "#FAF3EC"),
        accent_color: text(item.accent_color, "#E44332"),
        card_color: text(item.card_color, "#FFFFFF"),
        text_color: text(item.text_color, "#111827"),
      })).filter(item => Boolean(item.id));
      setDesignPalettes(palettes);
      setDesignSummary(text(result.site_summary));
      const detected = record(result.detected_colors);
      const accents = Array.isArray(detected.detected_accents)
        ? detected.detected_accents.filter((c): c is string => typeof c === "string")
        : [];
      setDetectedColors(accents);
      const recId = text(result.recommended_palette_id);
      const recommended = palettes.find(item => item.id === recId) ?? palettes[0];
      if (recommended) {
        applyColors(recommended.bg_color, recommended.accent_color, recommended.card_color, targetTemplate);
      }
      designSuggestedForRef.current = `${productId}:${revision}`;
    } catch (cause) {
      setError(message(cause));
    } finally {
      setDesignLoading(false);
    }
  }

  useEffect(() => {
    if (autoRunning || stage !== "production" || session.videoJobId) return;
    if (!session.productId || !session.scriptRevision || !sceneDrafts.length) return;
    const key = `${session.productId}:${session.scriptRevision}`;
    if (designSuggestedForRef.current === key || designLoading) return;
    designSuggestedForRef.current = key;
    void runDesignSuggest(session.productId, session.scriptRevision, session.crawlJobId, template);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRunning, stage, session.productId, session.scriptRevision, session.videoJobId, sceneDrafts.length]);

  function chargeTokens(cost: number, reason: string): boolean {
    if (!studioReady || !studioUser) return true;
    if (!studioUser.active) {
      setError("Tài khoản đang tạm dừng, không thể tạo video.");
      return false;
    }
    if (studioUser.tokens < cost) {
      setError(`Không đủ token (cần ${cost.toLocaleString("vi-VN")} token, hiện còn ${studioUser.tokens.toLocaleString("vi-VN")} token).`);
      return false;
    }
    try {
      commitStudio(s => {
        const current = s.users.find(item => item.id === "demo");
        if (!current || !current.active || current.tokens < cost) throw new Error("balance");
        return {
          ...s,
          users: s.users.map(item => item.id === "demo" ? { ...item, tokens: item.tokens - cost } : item),
          transactions: [
            { id: crypto.randomUUID(), userId: "demo", amount: -cost, reason, createdAt: new Date().toISOString() },
            ...s.transactions,
          ],
        };
      });
      void syncStudioAction({ action: "consume_tokens", amount: cost, reason }).catch(() => undefined);
      return true;
    } catch {
      setError("Không đủ token hoặc chưa thể trừ số dư token. Hãy thử lại.");
      return false;
    }
  }

  async function runAutomationPipeline(opts: {
    targetUrl: string;
    targetTemplate: string;
    targetRatio: string;
    targetResolution: string;
    targetDuration: number;
    targetVoice: string;
    targetAudioMode?: KineticAudioMode;
    targetSfxSource?: SfxSourceMode;
    targetScriptLanguage?: "en" | "vi";
    targetOutputLanguage?: UiLanguage;
    targetIncludeProductDemo?: boolean;
    targetGoal?: string;
    targetAudience?: string;
    targetOwnerContext?: string;
  }) {
    const cleanUrl = opts.targetUrl.trim();
    if (!cleanUrl) return;
    const tpl = resolveP1Template(opts.targetTemplate);
    try { await ensureRenderTemplate(tpl); }
    catch (cause) { setError(message(cause)); return; }
    const tplCap = templateCapability(tpl);
    const resolvedTargetRatio = tplCap.lockedRatio ?? opts.targetRatio;
    const resolvedDuration = resolveTemplateDuration(tpl, opts.targetDuration);
    const resolvedFmtLen = resolveTemplateFormatLength(tpl, resolvedDuration);
    const resolvedKineticLen: KineticFormatLength =
      tpl === "kinetic-promo" && (resolvedFmtLen === "fast" || resolvedFmtLen === "standard" || resolvedFmtLen === "full")
        ? resolvedFmtLen
        : kineticLength;
    const resolvedModularLen: ModularFormatLength =
      tpl === "modular-saas" && (resolvedFmtLen === "short" || resolvedFmtLen === "standard" || resolvedFmtLen === "full")
        ? resolvedFmtLen
        : modularLength;
    const resolvedStompLen: StompFormatLength =
      tpl === "stomp-typo" && (resolvedFmtLen === "teaser" || resolvedFmtLen === "ads" || resolvedFmtLen === "showcase")
        ? resolvedFmtLen
        : stompLength;
    const resolvedSwissLen: SwissFormatLength =
      tpl === "swiss-lab" && (resolvedFmtLen === "fast" || resolvedFmtLen === "standard" || resolvedFmtLen === "full")
        ? resolvedFmtLen
        : swissLength;
    const resolvedAudioMode: KineticAudioMode = opts.targetAudioMode ?? kineticAudioMode;
    const resolvedSfxSource: SfxSourceMode = opts.targetSfxSource ?? sfxSource;
    const resolvedLanguage = opts.targetOutputLanguage ?? outputLanguage;
    const renderLanguage = isEditorialTemplate(tpl) && resolvedLanguage !== "en" ? "vi" : resolvedLanguage;
    const resolvedStompLang: StompLanguage = opts.targetScriptLanguage ?? stompLanguage;
    const resolvedSwissLang: SwissLanguage = opts.targetScriptLanguage ?? swissLanguage;
    const tplDefaults = TEMPLATE_DEFAULT_COLORS[tpl] ?? TEMPLATE_DEFAULT_COLORS["offset-shadow"];
    const goal = opts.targetGoal ?? videoGoal;
    const aud = (opts.targetAudience ?? audience).trim();
    const ownerNote = (opts.targetOwnerContext ?? ownerContext).trim();
    const tplLabel = TEMPLATE_CATALOG.find(item => item.id === tpl)?.name ?? tpl;
    const autoCost = estimateP1VideoTokens({
      template: tpl,
      duration: resolvedDuration,
      resolution: opts.targetResolution,
    });

    clearError();
    const requiredCreative = CREATIVE_TEMPLATES.find(t=>t.id===tpl);
    if (requiredCreative && "required_inputs" in requiredCreative && requiredCreative.required_inputs.some(key=>!creativeInputs[key]?.trim())) {
      setError("Mẫu này cần chọn tư liệu ở chế độ Thủ công, bước 5."); return;
    }
    if (!chargeTokens(autoCost, `Tạo video tự động · ${tplLabel} (${resolvedDuration}s · ${opts.targetResolution})`)) return;
    setBusy(true);
    setAutoRunning(true);
    setAutoPhase("product");
    setAutoElapsedSec(0);
    setAutoSubmittedUrl(cleanUrl);
    const runSignal = beginAbortableRun();
    activeJobIdRef.current = "";
    setStage("crawl");
    setUrl(cleanUrl);
    setTemplate(tpl);
    setRatio(resolvedTargetRatio);
    setResolution(opts.targetResolution);
    setRequestedDuration(resolvedDuration);
    setVoice(opts.targetVoice);
    if (tpl === "kinetic-promo") setKineticLength(resolvedKineticLen);
    if (tpl === "modular-saas") setModularLength(resolvedModularLen);
    if (tpl === "stomp-typo") setStompLength(resolvedStompLen);
    if (tpl === "swiss-lab") setSwissLength(resolvedSwissLen);
    if (opts.targetAudioMode) setKineticAudioMode(opts.targetAudioMode);
    if (opts.targetScriptLanguage) {
      if (tpl === "swiss-lab") setSwissLanguage(opts.targetScriptLanguage);
      else if (tpl === "stomp-typo") setStompLanguage(opts.targetScriptLanguage);
    }
    setBgColor(tplDefaults.bg);
    setAccentColor(tplDefaults.accent);
    setCardColor(tplDefaults.card);

    try {
      // 1. Tạo hoặc tái sử dụng Product + kiểm tra preflight
      setStatus("Automation: Đang khởi tạo sản phẩm và kiểm tra quyền truy cập…");
      if (cloudMedia.cloud) await ensureMerchant(account?.name || "Creator");
      else await ensureMerchant(account?.name || "Creator").catch(() => undefined);
      let product: Json;
      try {
        product = await post<Json>("products", { website_url: cleanUrl });
      } catch (cause) {
        if (!message(cause).includes("website_url đã tồn tại")) throw cause;
        product = await api<Json>(`products/by-url?website_url=${encodeURIComponent(cleanUrl)}`);
      }
      const productId = text(product.id);
      let crawlJobId = "";
      let version = 0;
      let captured: Json[] = [];

      // Luôn kiểm tra trên DB/Supabase để tái sử dụng kết quả crawl + PKB + ảnh/clip đã có của cùng sản phẩm
      // (kể cả khi bấm "Tạo dự án mới" rồi dán lại cùng link hoặc đổi máy/trình duyệt).
      try {
        const hist = await api<Json>(`products/${productId}/history`);
        const histJobs = list(hist.jobs);
        const histPkbs = list(hist.pkb_versions);
        const completedCrawl = histJobs.find(
          j => text(j.job_type) === "crawl" && text(j.status) === "completed" && list(record(j.result_manifest).assets).length > 0,
        );
        const bestPkb = histPkbs.find(p => text(p.status) === "approved") ?? histPkbs[0];
        const existingVersion = Number(completedCrawl?.pkb_version || bestPkb?.version || 0);
        if (completedCrawl && Number.isInteger(existingVersion) && existingVersion >= 1) {
          crawlJobId = text(completedCrawl.id);
          version = existingVersion;
          captured = list(record(completedCrawl.result_manifest).assets);
          setCrawlJob(completedCrawl);
        }
        const existingVideos = histJobs
          .filter(j => text(j.job_type) === "video" && text(j.status) === "completed" && Boolean(record(record(j.result_manifest).qa).passed))
          .reverse()
          .map(j => {
            const m = record(j.result_manifest);
            const tplId = text(m.template, text(j.render_profile, "offset-shadow"));
            return {
              jobId: text(j.id),
              templateName: TEMPLATE_CATALOG.find(item => item.id === tplId)?.name ?? tplId,
              ratio: text(m.aspect_ratio, text(m.ratio, "16:9")),
              resolution: text(m.resolution, "1080p"),
              duration: String(m.duration_s ?? "—"),
            };
          })
          .filter(item => Boolean(item.jobId));
        if (existingVideos.length) {
          setAutoCompletedVideos(existingVideos);
        }
      } catch {
        // Chưa có lịch sử trên server thì chạy crawl mới bên dưới
      }

      if (!crawlJobId) {
        save({
          productId,
          url: cleanUrl,
          ownerContext: ownerNote,
          audience: aud,
          videoGoal: goal,
          manualLogin: false,
          discoveryMode: "public",
          crawlJobId: undefined,
          pkbVersion: undefined,
          scriptRevision: undefined,
          scriptApproved: false,
          videoJobId: undefined,
          loginRequired: false,
        });

        // Automation luôn cào trực tiếp (Crawl4AI + tự động fallback Firecrawl nếu bị chặn/trắng),
        // KHÔNG tự ý nhảy sang màn hình đăng nhập thủ công.
        // 2. Crawl & thu tư liệu thật (M1 — hỗ trợ cào 2 lần: trực tiếp từ máy + AI Research)
        setAutoPhase("crawl");
        setStatus(
          enableResearch
            ? "Automation: Đang cào 2 lần (Lần 1 trực tiếp từ máy → Lần 2 AI Research bổ sung)…"
            : "Automation: Đang thu thập nội dung website và chụp ảnh sản phẩm…",
        );
        const createdCrawl = await post<Json>(`products/${productId}/crawl`, {
          idempotency_key: idempotency("crawl"),
          owner_context: [
            aud ? `Đối tượng khán giả chủ sở hữu xác định: ${aud}` : "",
            ownerNote,
          ].filter(Boolean).join("\n") || null,
          creative_preferences: `Mục tiêu video: ${goal}`,
          auth_session_id: null,
          enable_research: enableResearch,
          research_focus: researchFocus.trim() || null,
          research_urls: parseResearchUrls(researchUrlsText),
        });
        crawlJobId = text(createdCrawl.job_id);
        activeJobIdRef.current = crawlJobId;
        save({ crawlJobId, loginRequired: false, enableResearch, researchFocus, researchUrlsText });
        const finishedCrawl = await waitForJob(crawlJobId, value => {
          setCrawlJob(value);
          setStatus(
            value.status === "running"
              ? enableResearch
                ? "Automation: Đang cào trực tiếp từ máy, chạy AI Research bổ sung và chụp màn hình…"
                : "Automation: Đang đọc nội dung, trích xuất tính năng và chụp màn hình…"
              : "Automation: Đang chờ runner bắt đầu thu thập…",
          );
        }, runSignal);
        activeJobIdRef.current = "";
        setCrawlJob(finishedCrawl);
        const finishedResearch = record(record(finishedCrawl.result_manifest).research);
        if (Object.keys(finishedResearch).length) setResearchReport(finishedResearch);
        version = Number(finishedCrawl.pkb_version);
        if (!Number.isInteger(version) || version < 1) {
          throw new Error("M1 hoàn tất nhưng chưa tạo PKB.");
        }
        captured = list(record(finishedCrawl.result_manifest).assets);
        if (!captured.length) {
          throw new Error("M1 chưa thu được ảnh sản phẩm hợp lệ; không thể dựng video.");
        }
        save({ pkbVersion: version });
      } else {
        save({
          productId,
          url: cleanUrl,
          ownerContext: ownerNote,
          audience: aud,
          videoGoal: goal,
          crawlJobId,
          pkbVersion: version,
          videoJobId: undefined,
          loginRequired: false,
        });
      }

      // 3. Tự động chuẩn hóa & duyệt PKB
      setAutoPhase("pkb");
      setStatus("Automation: Đang chuẩn hóa & duyệt hồ sơ sản phẩm (PKB)…");
      const currentPkb = await api<Json>(`products/${productId}/pkb/${version}`);
      setPkb(currentPkb);
      const pkbDataObj = record(currentPkb.data);
      const identity = record(pkbDataObj.identity);
      const pkbName = factValue(identity.name);
      const verifiedDesc = factValue(identity.description);
      setName(pkbName);
      setDescription(verifiedDesc || suggestedProductDescription(pkbDataObj));
      if (pkbName) save({ projectName: pkbName });

      if (currentPkb.status === "draft") {
        await post(`products/${productId}/pkb/${version}/review`, { decision: "submit", note: null });
        await post(`products/${productId}/pkb/${version}/review`, { decision: "approve", note: "Tự động duyệt ở chế độ Automation." });
      } else if (currentPkb.status === "in_review") {
        await post(`products/${productId}/pkb/${version}/review`, { decision: "approve", note: "Tự động duyệt ở chế độ Automation." });
      } else if (currentPkb.status !== "approved") {
        throw new Error(`PKB đang ở trạng thái ${String(currentPkb.status)}.`);
      }

      // 4. Tạo kịch bản, tự động duyệt & gợi ý giao diện
      setAutoPhase("script");
      setStatus("Automation: AI đang viết kịch bản tiếng Việt từ dữ kiện sản phẩm…");
      const permitted = captured.map(asset => ({
        asset_id: asset.asset_id,
        product_id: productId,
        kind: asset.kind,
        allowed_use: asset.allowed_use,
        rights_basis: asset.rights_basis,
      }));
      const ctaContext = defaultProductCta(pkbName, cleanUrl);
      const generated = await post<Json>(`products/${productId}/scripts/generate`, {
        language: renderLanguage,
        knowledge_version: version,
        idempotency_key: idempotency("script"),
        parent_revision: null,
        permitted_assets: permitted,
        content_context: {
          platform: "shorts",
          intent: scriptIntent(goal),
          audience: aud || null,
          ...(ctaContext ? { cta: ctaContext } : {}),
          video_description: boundedVideoDescription([
            ownerNote ? `Thông tin chủ sở hữu cung cấp để định hướng, không tự xem là fact: ${ownerNote}` : "",
            captured.length >= 2 ? "Dùng tối thiểu hai permitted_assets khác nhau ở các cảnh để video thật sự giới thiệu sản phẩm; không lặp một ảnh cho toàn video." : "",
            "Dù website và tư liệu gốc viết bằng tiếng Anh hay ngôn ngữ khác, concept, hook, headline, phụ đề, CTA và toàn bộ narration_segments gửi TTS phải bằng tiếng Việt tự nhiên có dấu để người xem Việt hiểu cách dùng sản phẩm. Giữ nguyên tên thương hiệu, nhãn nút thật và thuật ngữ không nên dịch; diễn đạt lại đúng nghĩa, không thêm claim ngoài PKB.",
            P1_DURATION_INSTRUCTION,
            `Thời lượng người dùng chọn lúc bắt đầu: khoảng ${opts.targetDuration} giây; đây là mục tiêu biên tập, video hoàn chỉnh vẫn phải dưới 60 giây và không được thêm claim để kéo dài.`,
          ]) || "Tạo video giới thiệu sản phẩm trung thực, dễ hiểu.",
        },
      });
      const revision = Number(generated.revision);
      save({ pkbVersion: version, scriptRevision: revision });

      const scriptVal = await api<Json>(`products/${productId}/scripts/${revision}`);
      setScript(scriptVal);
      const content = record(scriptVal.content);
      let drafts: SceneDraft[] = list(content.scenes).map((scene, index) => ({
        id: text(scene.scene_id, `s${String(index + 1).padStart(2, "0")}`),
        headline: fallbackSceneHeadline(scene, content),
        badge: defaultBadgeForRole(text(scene.role, "feature")),
        highlights: list(scene.claims).map(c => text(c.text).trim().slice(0, 64)).filter(Boolean).slice(0, 2),
        subtitle: text(scene.subtitle_text) || list(scene.narration_segments).map(segment => text(segment.text)).join(" "),
        assetId: text(record(scene.visual_plan).asset_id),
        motion: ["zoom_in", "pan_right", "zoom_out", "pan_left"][index % 4],
      }));
      setSceneDrafts(drafts);

      if (scriptVal.status === "draft") {
        await post(`products/${productId}/scripts/${revision}/review`, { decision: "submit", note: null });
        await post(`products/${productId}/scripts/${revision}/review`, { decision: "approve", note: "Tự động duyệt kịch bản ở chế độ Automation." });
      } else if (scriptVal.status === "in_review") {
        await post(`products/${productId}/scripts/${revision}/review`, { decision: "approve", note: "Tự động duyệt kịch bản ở chế độ Automation." });
      } else if (scriptVal.status !== "approved") {
        throw new Error(`Kịch bản đang ở trạng thái ${String(scriptVal.status)}.`);
      }
      save({ scriptApproved: true });

      let finalBg = tplDefaults.bg;
      let finalAccent = tplDefaults.accent;
      let finalCard = tplDefaults.card;
      const cap = templateCapability(tpl);

      const capturedImageIds = captured
        .filter(asset => !isVideoAsset(asset) && Boolean(text(asset.asset_id)))
        .map(asset => text(asset.asset_id));
      const autoMediaIds = (limit: number) => {
        const picked = (capturedImageIds.length ? capturedImageIds : captured.map(a => text(a.asset_id)).filter(Boolean)).slice(0, limit);
        return picked.length ? picked : undefined;
      };

      let autoKineticPayload: Json | undefined;
      let autoModularPayload: Json | undefined;
      let autoStompPayload: Json | undefined;
      let autoSwissPayload: Json | undefined;
      let autoComposerPayload: Json | undefined;
      let autoMusicMvPayload: Json | undefined;
      let autoKineticTheme: KineticThemePresetId = kineticTheme;
      let autoModularPalette: ModularPalettePresetId = modularPalette;
      let autoModularTexture: ModularGridTexture = modularTexture;
      let autoModularIntro: ModularIntroStyle = modularIntro;
      let autoModularOutro: ModularOutroStyle = modularOutro;
      let autoStompPalette: StompPalettePresetId = stompPalette;
      let autoSwissPalette: SwissPalettePresetId = swissPalette;
      let autoBrandAccent = detectedColors[0] || "";

      if (tpl === "kinetic-promo") {
        try {
          setStatus("Automation: Đang tạo kịch bản beat Kinetic Promo từ dữ liệu sản phẩm…");
          const res = await post<Json>(`products/${productId}/kinetic-script`, {
            pkb_version: version,
            story_angle: kineticAngle,
            format_length: resolvedKineticLen,
            variation_seed: kineticSeed,
            previous_summary: null,
            crawl_job_id: crawlJobId,
          });
          const rawScenes = Array.isArray(res.scenes) ? (res.scenes as Json[]) : [];
          const mapped: KineticSceneItem[] = rawScenes.map((item, idx) => ({
            id: text(item.id, `k${String(idx + 1).padStart(2, "0")}`),
            type: text(item.type, "kinetic_beats"),
            narration: text(item.narration),
            min_duration_s: Number(item.min_duration_s) || 2.2,
            pad_after_s: Number(item.pad_after_s) || 0.12,
            data: record(item.data),
            enabled: true,
          }));
          const rawKineticVar = record(res.variation);
          if (mapped.length) {
            setKineticScenes(mapped);
            setKineticSummary(text(res.summary));
            setKineticSource(text(res.source, "ai"));
            autoKineticPayload = {
              scenes: mapped.map(({ id, type, narration, min_duration_s, pad_after_s, data }) => ({
                id, type, narration, min_duration_s, pad_after_s, data,
              })),
              ...(text(rawKineticVar.fingerprint) ? { variation: rawKineticVar } : {}),
            };
          }
          const hasWebBrand = Boolean(res.has_detected_brand_color) && Boolean(text(res.detected_brand_color));
          const recTheme = text(res.recommended_theme_preset) as KineticThemePresetId;
          if (KINETIC_THEME_PRESETS.some(t => t.id === recTheme)) {
            autoKineticTheme = recTheme;
            setKineticTheme(recTheme);
          } else if (hasWebBrand) {
            autoKineticTheme = "brand-glow";
            setKineticTheme("brand-glow");
          }
          if (text(res.detected_brand_color)) {
            autoBrandAccent = text(res.detected_brand_color);
            setKineticBrandColor(autoBrandAccent);
          }
          kineticAutoKeyRef.current = `${productId}:${version}`;
        } catch {
          // Non-fatal: backend vẫn có thể tự dựng từ script M2
        }
      } else if (tpl === "modular-saas") {
        try {
          setStatus("Automation: Đang tạo kịch bản Modular SaaS từ dữ liệu sản phẩm…");
          const res = await post<Json>(`products/${productId}/modular-script`, {
            pkb_version: version,
            story_angle: modularAngle,
            format_length: resolvedModularLen,
            variation_seed: modularSeed,
            previous_summary: null,
            crawl_job_id: crawlJobId,
          });
          const rawScenes = Array.isArray(res.scenes) ? (res.scenes as Json[]) : [];
          const mapped: ModularSceneItem[] = rawScenes.map((item, idx) => ({
            id: text(item.id, `m${String(idx + 1).padStart(2, "0")}`),
            type: text(item.type, "hero_modal"),
            duration_s: Number(item.duration_s) || 4.0,
            data: record(item.data),
            enabled: true,
          }));
          const rawModVar = record(res.variation);
          if (mapped.length) {
            setModularScenes(mapped);
            setModularSummary(text(res.summary));
            setModularSource(text(res.source, "ai"));
            autoModularPayload = {
              scenes: mapped.map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })),
              ...(text(rawModVar.fingerprint) ? { variation: rawModVar } : {}),
            };
          }
          const hasWebBrand = Boolean(res.has_detected_brand_color) && Boolean(text(res.detected_brand_color));
          const recPal = text(res.recommended_palette_preset) as ModularPalettePresetId;
          const recIntro = text(res.recommended_intro_style) as ModularIntroStyle;
          const recOutro = text(res.recommended_outro_style) as ModularOutroStyle;
          const recTex = text(res.recommended_grid_texture) as ModularGridTexture;
          if (MODULAR_PALETTE_PRESETS.some(p => p.id === recPal)) {
            autoModularPalette = recPal;
            setModularPalette(recPal);
          } else if (hasWebBrand) {
            autoModularPalette = "brand-adaptive";
            setModularPalette("brand-adaptive");
          }
          if (MODULAR_TEXTURES.some(t => t.id === recTex)) { autoModularTexture = recTex; setModularTexture(recTex); }
          if (MODULAR_INTRO_STYLES.some(i => i.id === recIntro)) { autoModularIntro = recIntro; setModularIntro(recIntro); }
          if (MODULAR_OUTRO_STYLES.some(o => o.id === recOutro)) { autoModularOutro = recOutro; setModularOutro(recOutro); }
          if (text(res.detected_brand_color)) {
            autoBrandAccent = text(res.detected_brand_color);
            setModularBrandColor(autoBrandAccent);
          }
          modularAutoKeyRef.current = `${productId}:${version}`;
        } catch {
          // Non-fatal: backend vẫn có thể tự dựng fallback
        }
      } else if (tpl === "stomp-typo") {
        try {
          setStatus("Automation: Đang tạo kịch bản nhịp Stomp Typo từ dữ liệu sản phẩm…");
          const res = await post<Json>(`products/${productId}/stomp-script`, {
            pkb_version: version,
            story_angle: stompAngle,
            format_length: resolvedStompLen,
            language: resolvedStompLang,
            variation_seed: stompSeed,
            previous_summary: null,
            exclude_fingerprints: stompSeenFingerprints,
            crawl_job_id: crawlJobId,
          });
          const rawScenes = Array.isArray(res.scenes) ? (res.scenes as Json[]) : [];
          const mapped: StompSceneItem[] = rawScenes.map((item, idx) => ({
            id: text(item.id, `st${String(idx + 1).padStart(2, "0")}`),
            type: text(item.type, "curtain_word"),
            duration_s: Number(item.duration_s) || 1.2,
            data: record(item.data),
            enabled: true,
          }));
          const rawVar = record(res.variation);
          const parsedVar: StompVariationMeta | null = text(rawVar.fingerprint)
            ? {
              fingerprint: text(rawVar.fingerprint),
              archetype: text(rawVar.archetype, "classic-stomp"),
              archetype_label: text(rawVar.archetype_label) || undefined,
              visual_style: text(rawVar.visual_style, "clean-flat"),
              groove_pattern: text(rawVar.groove_pattern, "classic-stomp"),
              lockup_variant: text(rawVar.lockup_variant, "flash"),
              color_polarity: text(rawVar.color_polarity, "light-first"),
              palette_preset: text(rawVar.palette_preset) || undefined,
              avoided_history_count: typeof rawVar.avoided_history_count === "number" ? rawVar.avoided_history_count : undefined,
            }
            : null;
          if (mapped.length) {
            setStompScenes(mapped);
            setStompVariation(parsedVar);
            if (parsedVar?.fingerprint) {
              setStompSeenFingerprints(prev => Array.from(new Set([parsedVar.fingerprint, ...prev])).slice(0, 24));
            }
            setStompSummary(text(res.summary));
            setStompSource(text(res.source, "ai"));
            autoStompPayload = {
              scenes: mapped.map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })),
              ...(parsedVar ? { variation: parsedVar } : {}),
            };
          }
          const hasWebBrand = Boolean(res.has_detected_brand_color) && Boolean(text(res.detected_brand_color));
          const recPal = (parsedVar?.palette_preset || text(res.recommended_palette_preset)) as StompPalettePresetId;
          if (STOMP_PALETTE_PRESETS.some(p => p.id === recPal)) {
            autoStompPalette = recPal;
            setStompPalette(recPal);
          } else if (hasWebBrand) {
            autoStompPalette = "brand-stomp";
            setStompPalette("brand-stomp");
          }
          if (text(res.detected_brand_color)) {
            autoBrandAccent = text(res.detected_brand_color);
            setStompBrandColor(autoBrandAccent);
          }
          stompAutoKeyRef.current = `${productId}:${version}`;
        } catch {
          // Non-fatal: backend vẫn có thể tự dựng fallback
        }
      } else if (tpl === "swiss-lab") {
        try {
          setStatus("Automation: Đang tạo kịch bản Swiss Motion Lab từ dữ liệu sản phẩm…");
          const res = await post<Json>(`products/${productId}/swiss-script`, {
            pkb_version: version,
            story_angle: swissAngle,
            format_length: resolvedSwissLen,
            language: resolvedSwissLang,
            variation_seed: swissSeed,
            previous_summary: null,
            crawl_job_id: crawlJobId,
          });
          const rawScenes = Array.isArray(res.scenes) ? (res.scenes as Json[]) : [];
          const mapped: SwissSceneItem[] = rawScenes.map((item, idx) => ({
            id: text(item.id, `sw${String(idx + 1).padStart(2, "0")}`),
            type: text(item.type, "init_radar"),
            duration_s: Number(item.duration_s) || 1.5,
            data: record(item.data),
            enabled: true,
          }));
          const rawSwissVar = record(res.variation);
          if (mapped.length) {
            setSwissScenes(mapped);
            setSwissSummary(text(res.summary));
            setSwissSource(text(res.source, "ai"));
            autoSwissPayload = {
              scenes: mapped.map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })),
              ...(text(rawSwissVar.fingerprint) ? { variation: rawSwissVar } : {}),
            };
          }
          const hasWebBrand = Boolean(res.has_detected_brand_color) && Boolean(text(res.detected_brand_color));
          const recPal = text(res.recommended_palette_preset) as SwissPalettePresetId;
          if (SWISS_PALETTE_PRESETS.some(p => p.id === recPal)) {
            autoSwissPalette = recPal;
            setSwissPalette(recPal);
          } else if (hasWebBrand) {
            autoSwissPalette = "brand-lab";
            setSwissPalette("brand-lab");
          }
          if (text(res.detected_brand_color)) {
            autoBrandAccent = text(res.detected_brand_color);
            setSwissBrandColor(autoBrandAccent);
          }
          swissAutoKeyRef.current = `${productId}:${version}`;
        } catch {
          // Non-fatal: backend vẫn có thể tự dựng fallback
        }
      } else if (tpl === "modular-composer") {
        try {
          setStatus("Automation: Đang chọn tổ hợp cảnh chống lặp & sinh kịch bản Modular Composer…");
          const compFmt = resolvedFmtLen === "short" || resolvedFmtLen === "full" ? resolvedFmtLen : "standard";
          const res = await post<Json>(`products/${productId}/composer-script`, {
            pkb_version: version,
            format_length: compFmt,
            aspect_ratio: resolvedTargetRatio,
            variation_seed: Math.max(1, (Date.now() % 97) + 1),
            previous_summary: null,
            crawl_job_id: crawlJobId,
          });
          if (Array.isArray(res.scenes) && res.scenes.length > 0) {
            autoComposerPayload = res;
          }
          const th = record(res.theme);
          if (text(th.accent_color)) {
            autoBrandAccent = text(th.accent_color);
          }
        } catch {
          // Non-fatal: backend tự fallback từ PKB + xoay vòng cảnh
        }
      } else if (tpl === "music-mv") {
        try {
          setStatus("Automation: Đang viết lời bài hát & storyboard Music MV từ dữ liệu sản phẩm…");
          const mvFmt = resolvedFmtLen === "full" ? "full" : "short";
          const res = await post<Json>(`products/${productId}/music-mv-script`, {
            pkb_version: version,
            music_genre: musicMvGenre,
            custom_music_prompt: musicMvCustomPrompt.trim() || null,
            format_length: mvFmt,
            language: musicMvLanguage,
            variation_seed: Math.max(1, (Date.now() % 97) + 1),
            previous_summary: null,
            crawl_job_id: crawlJobId,
          });
          if (Array.isArray(res.sections) && res.sections.length > 0) {
            autoMusicMvPayload = res;
            setMusicMvScript(res as unknown as MusicMvScriptDraft);
          }
          if (text(res.detected_brand_color)) {
            autoBrandAccent = text(res.detected_brand_color);
            setMusicMvBrandColor(autoBrandAccent);
          }
        } catch {
          // Non-fatal: backend tự fallback từ PKB
        }
      } else {
        try {
          setStatus("Automation: Đang tự phối màu và tối ưu tiêu đề các cảnh…");
          const design = await post<Json>(`products/${productId}/scripts/${revision}/design-suggest`, {
            template: tpl,
            crawl_job_id: crawlJobId,
          });
          const aiScenes = list(design.scenes);
          const byId = new Map(aiScenes.map(item => [text(item.scene_id), item]));
          if (byId.size > 0) {
            drafts = drafts.map(scene => {
              const suggested = byId.get(scene.id);
              if (!suggested) return scene;
              const aiHighlights = Array.isArray(suggested.highlights)
                ? suggested.highlights.filter((h): h is string => typeof h === "string" && Boolean(h.trim())).slice(0, 2)
                : [];
              return {
                ...scene,
                headline: text(suggested.headline, scene.headline),
                badge: text(suggested.badge, scene.badge),
                highlights: aiHighlights.length ? aiHighlights : scene.highlights,
                layout: text(suggested.layout, scene.layout ?? "auto") || "auto",
                motion: text(suggested.motion, scene.motion) || scene.motion,
                statValue: text(suggested.stat_value, scene.statValue ?? ""),
              };
            });
            setSceneDrafts(drafts);
          }
          const palettes = list(design.palettes).map(item => ({
            id: text(item.id),
            name: text(item.name),
            reason: text(item.reason),
            bg_color: text(item.bg_color, tplDefaults.bg),
            accent_color: text(item.accent_color, tplDefaults.accent),
            card_color: text(item.card_color, tplDefaults.card),
            text_color: text(item.text_color, "#111827"),
          })).filter(item => Boolean(item.id));
          setDesignPalettes(palettes);
          setDesignSummary(text(design.site_summary));
          const detectedObj = record(design.detected_colors);
          const webAccents = Array.isArray(detectedObj.detected_accents)
            ? detectedObj.detected_accents.filter((c): c is string => typeof c === "string" && Boolean(c.trim()))
            : [];
          if (webAccents.length) setDetectedColors(webAccents);
          const recId = text(design.recommended_palette_id);
          const recommended = palettes.find(item => item.id === recId) ?? palettes[0];
          if (recommended) {
            finalBg = recommended.bg_color;
            finalAccent = recommended.accent_color;
            finalCard = tpl === "offset-shadow" || tpl === "offset-shadow-lite" || tpl === "social-media"
              ? "#FFFFFF"
              : recommended.card_color;
          } else if (tpl === "review-pro") {
            finalBg = tplDefaults.bg;
            finalAccent = webAccents[0] || tplDefaults.accent;
            finalCard = tplDefaults.card;
          }
          setBgColor(finalBg);
          setAccentColor(finalAccent);
          setCardColor(finalCard);
          designSuggestedForRef.current = `${productId}:${revision}`;
        } catch {
          // Non-fatal: tiếp tục dựng với bảng màu mặc định của template
        }
      }

      // 5. Dựng video MP4 & chạy QA
      setAutoPhase("render");
      setStatus("Automation: Đang tạo âm thanh và kết xuất video MP4…");
      const assetPaths = Object.fromEntries(
        captured.filter(asset => text(asset.asset_id) && text(asset.path)).map(asset => [text(asset.asset_id), text(asset.path)]),
      );
      const tplFx = TEMPLATE_DEFAULT_EFFECTS[tpl] ?? TEMPLATE_DEFAULT_EFFECTS["offset-shadow"];
      const effectiveAutoRatio = cap.lockedRatio ?? (tpl === "modular-saas" && !modularAllowPortrait ? "16:9" : resolvedTargetRatio);
      const autoMedia3 = autoMediaIds(3);
      const autoMedia4 = autoMediaIds(4);
      if (tpl === "kinetic-promo" && autoMedia3) setKineticMediaIds(autoMedia3);
      if (tpl === "modular-saas" && autoMedia3) setModularMediaIds(autoMedia3);
      if (tpl === "stomp-typo" && autoMedia3) setStompMediaIds(autoMedia3);
      if (tpl === "swiss-lab" && autoMedia4) setSwissMediaIds(autoMedia4);

      let editorialScript: Json | undefined;
      if (isEditorialTemplate(tpl)) {
        try {
          editorialScript = await loadEditorialScript(
            tpl, productId, version, crawlJobId, effectiveAutoRatio,
            resolvedDuration, resolvedLanguage, resolvedAudioMode, runSignal,
          );
        } catch (cause) {
          if (runSignal.aborted) throw cause;
          // Renderer can build scenes from the approved script and PKB when AI is unavailable.
        }
      }
      const usesVoiceoverNow = cap.usesTtsVoice && (!cap.audioModeToggle || resolvedAudioMode === "voiceover");
      const createdVideo = await post<Json>(`products/${productId}/videos`, {
        pkb_version: version,
        script_revision: revision,
        idempotency_key: idempotency("video"),
        render_profile: tpl,
        n8n_execution_id: "local-direct-runner",
        options: {
          template: tpl,
          include_product_demo: opts.targetIncludeProductDemo ?? contentMode(tpl),
          language: renderLanguage,
          audio_mode: cap.audioModeToggle ? resolvedAudioMode : undefined,
          ...(isEditorialTemplate(tpl) ? {
            ...editorialSettings(tpl, resolvedDuration, resolvedLanguage, resolvedAudioMode),
            [EDITORIAL_SCRIPT_OPTIONS[tpl]]: editorialScript,
          } : {}),
          ...(isCreativeTemplate(tpl) ? {audio_mode:resolvedAudioMode,target_duration_s:resolvedDuration,creative_inputs:creativeInputs} : {}),
          transition: cap.usesTransition ? tplFx.transition : "none",
          caption_style: cap.usesCaptionStyle ? tplFx.captionStyle : "clean-minimal",
          aspect_ratio: effectiveAutoRatio,
          resolution: opts.targetResolution,
          tts_voice: usesVoiceoverNow && opts.targetVoice && opts.targetVoice !== "auto" ? opts.targetVoice : undefined,
          sfx_preset: tplFx.sfxPreset || (tpl === "modular-saas" ? "ui-minimal" : (tpl === "kinetic-promo" || tpl === "stomp-typo" || tpl === "swiss-lab") ? "dramatic" : sfxPreset || "subtle"),
          bgm_preset: tplFx.bgmPreset,
          use_elevenlabs_audio: (tpl === "modular-saas" || tpl === "stomp-typo" || tpl === "swiss-lab" || (tpl === "kinetic-promo" && resolvedAudioMode === "music-sfx")) ? true : undefined,
          sfx_source: resolvedSfxSource,
          template_effects: true,
          bg_color: cap.usesGenericColors ? finalBg : undefined,
          accent_color: cap.usesGenericColors ? finalAccent : undefined,
          card_color: cap.usesGenericColors ? finalCard : undefined,
          product_name: pkbName || undefined,
          website_url: cleanUrl,
          asset_paths: assetPaths,
          kinetic_script: autoKineticPayload,
          modular_script: autoModularPayload,
          stomp_script: autoStompPayload,
          swiss_script: autoSwissPayload,
          composer_script: autoComposerPayload,
          music_mv_script: autoMusicMvPayload,
          ...(tpl === "music-mv" ? {
            music_source: musicMvSource,
            music_genre: musicMvGenre,
            custom_music_prompt: musicMvCustomPrompt.trim() || undefined,
            format_length: resolvedFmtLen === "full" ? "full" : "short",
            language: musicMvLanguage,
            custom_audio_path: musicMvAudioPath || undefined,
            prefer_uploaded_lyrics_from_audio: musicMvPreferAudioLyrics,
            use_elevenlabs_audio: musicMvSource === "elevenlabs",
            brand_accent: autoBrandAccent || undefined,
          } : {}),
          ...(tpl === "modular-composer" ? {
            audio_mode: resolvedAudioMode,
            format_length: resolvedFmtLen === "short" || resolvedFmtLen === "full" ? resolvedFmtLen : "standard",
            brand_accent: autoBrandAccent || undefined,
          } : {}),
          ...(tpl === "swiss-lab" ? {
            palette_preset: autoSwissPalette,
            tempo: swissTempo,
            format_length: resolvedSwissLen,
            language: resolvedSwissLang,
            vocal_tag: swissVocalTag,
            media_asset_ids: autoMedia4,
            brand_accent: autoBrandAccent || undefined,
          } : {}),
          ...(tpl === "stomp-typo" ? {
            palette_preset: autoStompPalette,
            tempo: stompTempo,
            format_length: resolvedStompLen,
            language: resolvedStompLang,
            vocal_tag: stompVocalTag,
            media_asset_ids: autoMedia3,
            brand_accent: autoBrandAccent || undefined,
          } : {}),
          ...(tpl === "kinetic-promo" ? {
            theme_preset: autoKineticTheme,
            audio_mode: resolvedAudioMode,
            format_length: resolvedKineticLen,
            media_asset_ids: autoMedia3,
            brand_accent: autoBrandAccent || undefined,
          } : {}),
          ...(tpl === "modular-saas" ? {
            palette_preset: autoModularPalette,
            grid_texture: autoModularTexture,
            intro_style: autoModularIntro,
            outro_style: autoModularOutro,
            tempo: modularTempo,
            format_length: resolvedModularLen,
            media_asset_ids: autoMedia3,
            brand_accent: autoBrandAccent || undefined,
          } : {}),
          scene_order: drafts.map(scene => scene.id),
          scene_overrides: Object.fromEntries(drafts.map(scene => [scene.id, {
            headline: scene.headline,
            badge: scene.badge,
            highlights: scene.highlights,
            subtitle: scene.subtitle,
            asset_id: scene.assetId,
            motion: scene.motion,
            layout: scene.layout && scene.layout !== "auto" ? scene.layout : undefined,
            stat_value: scene.statValue || undefined,
          }])),
        },
      });
      const videoJobId = text(createdVideo.job_id);
      activeJobIdRef.current = videoJobId;
      save({ videoJobId });
      const finishedVideo = await waitForJob(videoJobId, value => {
        setVideoJob(value);
        setStatus(
          value.status === "running"
            ? (usesVoiceoverNow
              ? "Automation: Đang đọc thuyết minh, dựng từng cảnh FFmpeg và kiểm tra QA…"
              : "Automation: Đang phối nhạc, hiệu ứng âm thanh, dựng từng cảnh FFmpeg và kiểm tra QA…")
            : "Automation: Đang chờ runner nhận tác vụ dựng video…",
        );
      }, runSignal);
      activeJobIdRef.current = "";
      setVideoJob(finishedVideo);
      const doneManifest = record(finishedVideo.result_manifest);
      const doneQa = record(doneManifest.qa);
      if (doneQa.passed) {
        const tplName = TEMPLATE_CATALOG.find(item => item.id === tpl)?.name ?? tpl;
        setAutoCompletedVideos(prev => [
          ...prev.filter(item => item.jobId !== videoJobId),
          {
            jobId: videoJobId,
            templateName: tplName,
            ratio: text(doneManifest.aspect_ratio, text(doneManifest.ratio, effectiveAutoRatio)),
            resolution: text(doneManifest.resolution, opts.targetResolution),
            duration: String(doneManifest.duration_s ?? opts.targetDuration),
          },
        ]);
      }
      setAutoPhase("done");
      setAutoRunning(false);
      setStage("done");
      setStatus("Automation hoàn tất! Video đã dựng xong và đã chạy QA.");
    } catch (cause) {
      setAutoRunning(false);
      if (cause instanceof RunCancelledError) {
        setError("");
        setStatus("Đã dừng dự án theo yêu cầu.");
      } else {
        setError(message(cause));
        setStatus("Automation tạm dừng do lỗi. Bạn có thể chỉnh tiếp ở chế độ thủ công.");
      }
    } finally {
      activeJobIdRef.current = "";
      setBusy(false);
    }
  }

  async function runCrawl(productId: string, authSessionId?: string) {
    setStage("crawl");
    setResearchReport(null);
    setStatus(
      enableResearch
        ? "M1 đang cào 2 lần: Lần 1 cào trực tiếp từ máy (ưu tiên) → Lần 2 AI Research bổ sung…"
        : "M1 đang nhận phiên truy cập, crawl dữ kiện và chụp tư liệu thật…",
    );
    const created = await post<Json>(`products/${productId}/crawl`, {
      idempotency_key: idempotency("crawl"),
      owner_context: [
        audience.trim() ? `Đối tượng khán giả chủ sở hữu xác định: ${audience.trim()}` : "",
        ownerContext.trim(),
      ].filter(Boolean).join("\n") || null,
      creative_preferences: [
        `Mục tiêu video: ${videoGoal}`,
        preferences.trim(),
      ].filter(Boolean).join("\n") || null,
      auth_session_id: authSessionId ?? null,
      enable_research: enableResearch,
      research_focus: researchFocus.trim() || null,
      research_urls: parseResearchUrls(researchUrlsText),
    });
    const crawlJobId = text(created.job_id);
    const runSignal = beginAbortableRun();
    activeJobIdRef.current = crawlJobId;
    save({ crawlJobId, loginRequired: false, authSessionId, enableResearch, researchFocus, researchUrlsText });
    const job = await waitForJob(crawlJobId, value => {
      setCrawlJob(value);
      setStatus(
        value.status === "running"
          ? enableResearch
            ? "M1 đang cào trực tiếp từ máy, chạy AI Research bổ sung (ưu tiên dữ liệu máy) và chụp màn hình…"
            : "M1 đang crawl, trích xuất dữ kiện, chụp ảnh và quay clip thao tác đọc-only…"
          : "M1 đang chờ runner…",
      );
    }, runSignal);
    activeJobIdRef.current = "";
    setCrawlJob(job);
    const manifestResearch = record(record(job.result_manifest).research);
    if (Object.keys(manifestResearch).length) setResearchReport(manifestResearch);
    const version = Number(job.pkb_version);
    if (!Number.isInteger(version) || version < 1) throw new Error("M1 hoàn tất nhưng chưa tạo PKB.");
    const captured = list(record(job.result_manifest).assets);
    if (!captured.length) throw new Error("M1 chưa thu được ảnh sản phẩm hợp lệ; không cho tạo video chỉ có nền trắng.");
    save({ pkbVersion: version });
    await loadPkb(productId, version);
    const addedCount = Number(manifestResearch.total_added_items || 0);
    setStatus(
      enableResearch && addedCount > 0
        ? `Hoàn tất cào 2 lần: giữ nguyên dữ liệu cào trực tiếp từ máy + AI Research bổ sung ${addedCount} dữ kiện mới (${captured.length} tư liệu).`
        : `M1 đã tạo PKB và thu ${captured.length} tư liệu. Chủ sản phẩm cần kiểm tra trước khi tạo kịch bản.`,
    );
  }

  async function runPkbResearch() {
    if (!session.productId || !session.pkbVersion) return;
    clearError();
    setResearchLoading(true);
    setBusy(true);
    try {
      setStatus("Đang chạy Research Lần 2 (ưu tiên giữ nguyên dữ liệu đã cào trực tiếp từ máy)…");
      const res = await post<Json>(`products/${session.productId}/pkb/${session.pkbVersion}/research`, {
        research_focus: researchFocus.trim() || null,
        research_urls: parseResearchUrls(researchUrlsText),
        crawl_job_id: session.crawlJobId ?? null,
      });
      const nextVersion = Number(res.version);
      const rep = record(res.report);
      setResearchReport(rep);
      if (Number.isInteger(nextVersion) && nextVersion >= 1) {
        save({ pkbVersion: nextVersion, researchFocus, researchUrlsText });
        await loadPkb(session.productId, nextVersion);
      }
      const addedTotal = Number(rep.total_added_items || 0);
      const resSources = Number(rep.research_sources_count || 0);
      setStatus(
        addedTotal > 0
          ? `Research Lần 2 hoàn tất (bản v${nextVersion}): giữ nguyên dữ liệu cào từ máy và bổ sung thêm ${addedTotal} dữ kiện từ ${resSources} nguồn Research.`
          : `Research Lần 2 đã quét ${resSources} nguồn bổ sung — toàn bộ dữ kiện chính đã đầy đủ từ bản cào trực tiếp trên máy (bản v${nextVersion}).`,
      );
    } catch (cause) {
      setError(message(cause));
    } finally {
      setResearchLoading(false);
      setBusy(false);
    }
  }

  async function openLogin() {
    if (!session.productId || !session.loginUrl) return;
    clearError(); setBusy(true);
    try {
      await post(`products/${session.productId}/login/browser`, { login_url: session.loginUrl });
      setStatus("Cửa sổ Chromium đã mở. Hãy đăng nhập trực tiếp trên website thật, rồi quay lại đây xác nhận.");
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  async function finishLogin() {
    if (!session.productId) return;
    clearError(); setBusy(true);
    try {
      const result = await post<Json>(`products/${session.productId}/login/finish`, {});
      if (!result.authenticated) throw new Error("Trang vẫn đang ở màn hình đăng nhập. Hãy đăng nhập xong rồi xác nhận lại.");
      const authSessionId = text(result.auth_session_id);
      save({ authSessionId, loginRequired: false });
      await runCrawl(session.productId, authSessionId);
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  async function restartDiscovery() {
    if (!session.productId) return;
    clearError(); setBusy(true);
    try {
      setCrawlJob(null); setPkb(null); setScript(null); setVideoJob(null); setStage("crawl");
      save({
        crawlJobId: undefined, pkbVersion: undefined, scriptRevision: undefined,
        scriptApproved: false, videoJobId: undefined, loginRequired: false,
      });
      setStatus("Đang kiểm tra lại quyền truy cập trước khi thu tư liệu mới…");
      const preflight = await post<Json>(`products/${session.productId}/discovery/preflight`, {});
      if (preflight.requires_login) {
        save({
          loginRequired: true,
          loginUrl: text(preflight.login_url, session.url),
          loginReason: text(preflight.reason),
        });
        setStatus("M1 cần chủ sản phẩm đăng nhập trước khi khám phá lại.");
        return;
      }
      await runCrawl(session.productId, session.authSessionId);
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  async function resume(target: Session = session) {
    clearError(); setBusy(true);
    try {
      if (target.loginRequired) {
        setStage("crawl");
        setStatus("Website cần đăng nhập. Hệ thống đang chờ chủ sản phẩm mở phiên truy cập.");
        return;
      }
      let hydratedTarget: Session = target;
      if (target.productId) {
        try {
          const history = await api<Json>(`products/${target.productId}/history`);
          const histJobs = list(history.jobs);
          const histPkbs = list(history.pkb_versions);
          const histScripts = list(history.script_revisions);
          const crawlJobs = histJobs.filter(j => text(j.job_type) === "crawl");
          const videoJobs = histJobs.filter(j => text(j.job_type) === "video");
          const completedVideos = videoJobs
            .filter(j => text(j.status) === "completed" && Boolean(record(record(j.result_manifest).qa).passed))
            .reverse()
            .map(j => {
              const m = record(j.result_manifest);
              const tplId = text(m.template, text(j.render_profile, "offset-shadow"));
              return {
                jobId: text(j.id),
                templateName: TEMPLATE_CATALOG.find(item => item.id === tplId)?.name ?? tplId,
                ratio: text(m.aspect_ratio, text(m.ratio, "16:9")),
                resolution: text(m.resolution, "1080p"),
                duration: String(m.duration_s ?? "—"),
              };
            })
            .filter(item => Boolean(item.jobId));
          setAutoCompletedVideos(completedVideos);
          const latestCrawl = crawlJobs.find(j => text(j.status) === "completed") ?? crawlJobs[0];
          const latestVideo = videoJobs[0];
          const latestPkb = histPkbs[0];
          const latestScript = histScripts[0];
          hydratedTarget = {
            ...target,
            crawlJobId: target.crawlJobId || (latestCrawl ? text(latestCrawl.id) : undefined),
            pkbVersion: target.pkbVersion || (latestPkb ? Number(latestPkb.version) : undefined),
            scriptRevision: target.scriptRevision || (latestScript ? Number(latestScript.revision) : undefined),
            scriptApproved: target.scriptApproved ?? Boolean(latestScript && text(latestScript.status) === "approved"),
            videoJobId: target.videoJobId || (completedVideos[completedVideos.length - 1]?.jobId ?? (latestVideo && text(latestVideo.status) !== "failed" ? text(latestVideo.id) : undefined)),
          };
          save(hydratedTarget);
        } catch {
          // Tiếp tục resume theo target cục bộ nếu endpoint history chưa sẵn sàng
        }
      }
      if (hydratedTarget.crawlJobId) {
        const sourceJob = await api<Json>(`jobs/${hydratedTarget.crawlJobId}`);
        setCrawlJob(sourceJob);
      }
      if (hydratedTarget.videoJobId) {
        if (hydratedTarget.scriptRevision && hydratedTarget.productId) await loadScript(hydratedTarget.productId, hydratedTarget.scriptRevision);
        setStage("production"); setStatus("Đang kiểm tra tác vụ dựng video…");
        const job = await waitForJob(hydratedTarget.videoJobId, setVideoJob);
        setVideoJob(job); setStage("done"); setStatus("Video đã dựng xong và đã chạy QA.");
      } else if (hydratedTarget.scriptApproved) {
        if (hydratedTarget.scriptRevision && hydratedTarget.productId) await loadScript(hydratedTarget.productId, hydratedTarget.scriptRevision);
        setStage("production");
        setStatus("Kịch bản đã duyệt. Có thể tiếp tục chọn cấu hình dựng video.");
      } else if (hydratedTarget.scriptRevision && hydratedTarget.productId) {
        await loadScript(hydratedTarget.productId, hydratedTarget.scriptRevision);
      } else if (hydratedTarget.pkbVersion && hydratedTarget.productId) {
        await loadPkb(hydratedTarget.productId, hydratedTarget.pkbVersion);
      } else if (hydratedTarget.crawlJobId && hydratedTarget.productId) {
        setStage("crawl"); setStatus("Đang tiếp tục theo dõi M1…");
        const job = await waitForJob(hydratedTarget.crawlJobId, setCrawlJob);
        const version = Number(job.pkb_version);
        if (!Number.isInteger(version) || version < 1) throw new Error("M1 hoàn tất nhưng chưa tạo PKB.");
        save({ pkbVersion: version });
        await loadPkb(hydratedTarget.productId, version);
      }
    } catch (cause) {
      setError(message(cause));
      if (target.videoJobId) {
        save({ videoJobId: undefined });
        setVideoJob(null); setStage("production");
        setStatus("Video job đã dừng. Bạn có thể dựng lại mà không làm lại PKB/kịch bản.");
      } else {
        setStage("crawl");
        setStatus("M1 chưa hoàn tất. Có thể tải lại trạng thái sau khi xử lý lỗi truy cập.");
      }
    }
    finally { setBusy(false); }
  }

  async function start(event: FormEvent) {
    event.preventDefault();
    if (workflowMode === "automation" && discoveryMode === "public" && !manualLogin) {
      await runAutomationPipeline({
        targetUrl: url,
        targetTemplate: template,
        targetRatio: ratio,
        targetResolution: resolution,
        targetDuration: requestedDuration,
        targetVoice: voice,
        targetGoal: videoGoal,
        targetAudience: audience,
        targetOwnerContext: ownerContext,
      });
      return;
    }
    clearError(); setBusy(true); setStage("crawl");
    try {
      setStatus("Đang tạo Product và kiểm tra website có yêu cầu đăng nhập hay không…");
      if (cloudMedia.cloud) await ensureMerchant(account?.name || "Creator");
      else await ensureMerchant(account?.name || "Creator").catch(() => undefined);
      let product: Json;
      try {
        product = await post<Json>("products", { website_url: url.trim() });
      } catch (cause) {
        if (!message(cause).includes("website_url đã tồn tại")) throw cause;
        product = await api<Json>(`products/by-url?website_url=${encodeURIComponent(url.trim())}`);
        setStatus("URL đã có trong dữ liệu local. Hệ thống đang tiếp tục Product cũ…");
      }
      const productId = text(product.id);
      const needsLogin = discoveryMode === "authenticated" || manualLogin;
      save({ productId, url: url.trim(), ownerContext, preferences, audience, videoGoal, manualLogin: needsLogin, discoveryMode, enableResearch, researchFocus, researchUrlsText, crawlJobId: undefined, loginRequired: needsLogin });
      if (needsLogin) {
        save({ loginRequired: true, loginUrl: url.trim(), loginReason: "owner_requested" });
        setStatus("Chủ sản phẩm yêu cầu đăng nhập trước. M1 đang chờ bạn mở phiên truy cập.");
        return;
      }
      // Chỉ mở đăng nhập khi người dùng chủ động chọn Thủ công + Cần đăng nhập;
      // chế độ Trang công khai đi thẳng vào crawl (Crawl4AI + fallback Firecrawl).
      await runCrawl(productId);
    } catch (cause) {
      setStage("crawl");
      setStatus("Chưa thể bắt đầu khám phá sản phẩm.");
      setError(message(cause));
    }
    finally { setBusy(false); }
  }

  async function approvePkb() {
    if (!session.productId || !session.pkbVersion || !pkb) return;
    clearError(); setBusy(true);
    try {
      let version = session.pkbVersion;
      const original = record(record(pkb.data).identity);
      if (name.trim() !== factValue(original.name) || description.trim() !== factValue(original.description)) {
        setStatus("Đang lưu chỉnh sửa của chủ sản phẩm thành PKB version mới…");
        const revised = await post<Json>(`products/${session.productId}/pkb/${version}/revise`, { name: name.trim(), description: description.trim() });
        version = Number(revised.version);
        save({ pkbVersion: version });
        await loadPkb(session.productId, version);
      }
      const currentPkb = await api<Json>(`products/${session.productId}/pkb/${version}`);
      if (currentPkb.status === "draft") {
        await post(`products/${session.productId}/pkb/${version}/review`, { decision: "submit", note: null });
        await post(`products/${session.productId}/pkb/${version}/review`, { decision: "approve", note: "Chủ sản phẩm đã xác nhận PKB trên FE local." });
      } else if (currentPkb.status === "in_review") {
        await post(`products/${session.productId}/pkb/${version}/review`, { decision: "approve", note: "Chủ sản phẩm đã xác nhận PKB trên FE local." });
      } else if (currentPkb.status !== "approved") {
        throw new Error(`PKB đang ở trạng thái ${String(currentPkb.status)}; cần tạo version mới trước khi tiếp tục.`);
      }
      setStatus("PKB đã duyệt. AI đang tạo concept và kịch bản chỉ từ dữ kiện đã xác nhận…");
      const permitted = assets.map(asset => ({
        asset_id: asset.asset_id,
        product_id: session.productId,
        kind: asset.kind,
        allowed_use: asset.allowed_use,
        rights_basis: asset.rights_basis,
      }));
      const ctaContext = defaultProductCta(name, url || session.url || "");
      const generated = await post<Json>(`products/${session.productId}/scripts/generate`, {
        language: outputLanguage,
        knowledge_version: version,
        idempotency_key: idempotency("script"),
        parent_revision: null,
        permitted_assets: permitted,
        content_context: {
          platform: "shorts",
          intent: scriptIntent(videoGoal),
          audience: audience.trim() || null,
          ...(ctaContext ? { cta: ctaContext } : {}),
          video_description: boundedVideoDescription([
            ownerContext.trim() ? `Thông tin chủ sở hữu cung cấp để định hướng, không tự xem là fact: ${ownerContext.trim()}` : "",
            preferences.trim() ? `Mong muốn sáng tạo: ${preferences.trim()}` : "",
            assets.length >= 2 ? "Dùng tối thiểu hai permitted_assets khác nhau ở các cảnh để video thật sự giới thiệu sản phẩm; không lặp một ảnh cho toàn video." : "",
            template === "short-countdown" ? "Phong cách short đếm ngược: mở bằng vấn đề thật của sản phẩm, chọn tối đa ba điểm nổi bật có nguồn trong PKB, mỗi cảnh một ý và một thao tác/tư liệu phù hợp. Lời đọc tiếng Việt ngắn, tự nhiên, giàu nhịp, không thêm tính năng hay con số chưa xác minh; kết bằng lời mời hành động. Không đưa số thứ tự vào lời đọc." : "",
            "Dù website và tư liệu gốc viết bằng tiếng Anh hay ngôn ngữ khác, concept, hook, headline, phụ đề, CTA và toàn bộ narration_segments gửi TTS phải bằng tiếng Việt tự nhiên có dấu để người xem Việt hiểu cách dùng sản phẩm. Giữ nguyên tên thương hiệu, nhãn nút thật và thuật ngữ không nên dịch; diễn đạt lại đúng nghĩa, không thêm claim ngoài PKB.",
            P1_DURATION_INSTRUCTION,
            `Thời lượng người dùng chọn lúc bắt đầu: khoảng ${requestedDuration} giây; đây là mục tiêu biên tập, video hoàn chỉnh vẫn phải dưới 60 giây và không được thêm claim để kéo dài.`,
          ]) || "Tạo video giới thiệu sản phẩm trung thực, dễ hiểu.",
        },
      });
      const revision = Number(generated.revision);
      save({ pkbVersion: version, scriptRevision: revision });
      await loadScript(session.productId, revision);
      setStatus("Concept và kịch bản đã sẵn sàng để chủ sản phẩm duyệt.");
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  async function reviseScript() {
    if (!session.productId || !session.pkbVersion || !session.scriptRevision || !feedback.trim()) return;
    clearError(); setBusy(true);
    try {
      setStatus("AI đang tạo revision mới theo phản hồi; bản cũ vẫn được giữ nguyên…");
      const ctaContext = defaultProductCta(name, url || session.url || "");
      const generated = await post<Json>(`products/${session.productId}/scripts/generate`, {
        language: outputLanguage,
        knowledge_version: session.pkbVersion,
        idempotency_key: idempotency("script-revision"),
        parent_revision: session.scriptRevision,
        permitted_assets: assets.map(asset => ({
          asset_id: asset.asset_id,
          product_id: session.productId,
          kind: asset.kind,
          allowed_use: asset.allowed_use,
          rights_basis: asset.rights_basis,
        })),
        content_context: {
          platform: "shorts",
          intent: scriptIntent(videoGoal),
          audience: audience.trim() || null,
          ...(ctaContext ? { cta: ctaContext } : {}),
          video_description: boundedVideoDescription([`Phản hồi bắt buộc cho revision tiếp theo: ${feedback.trim()}`, P1_DURATION_INSTRUCTION, "Nếu có từ hai permitted_assets, phải dùng tối thiểu hai tư liệu khác nhau."]),
        },
      });
      const revision = Number(generated.revision);
      save({ scriptRevision: revision, revisionFeedback: undefined }); setFeedback("");
      await loadScript(session.productId, revision);
      setStatus(`Đã tạo kịch bản revision ${revision}.`);
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  async function approveScript() {
    if (!session.productId || !session.scriptRevision) return;
    clearError(); setBusy(true);
    try {
      const current = await api<Json>(`products/${session.productId}/scripts/${session.scriptRevision}`);
      if (current.status === "draft") {
        await post(`products/${session.productId}/scripts/${session.scriptRevision}/review`, { decision: "submit", note: null });
        await post(`products/${session.productId}/scripts/${session.scriptRevision}/review`, { decision: "approve", note: "Chủ sản phẩm đã duyệt concept và kịch bản trên FE local." });
      } else if (current.status === "in_review") {
        await post(`products/${session.productId}/scripts/${session.scriptRevision}/review`, { decision: "approve", note: "Chủ sản phẩm đã duyệt concept và kịch bản trên FE local." });
      } else if (current.status !== "approved") {
        throw new Error(`Kịch bản đang ở trạng thái ${String(current.status)}; hãy tạo revision mới trước khi tiếp tục.`);
      }
      save({ scriptApproved: true });
      setStage("production"); setStatus("Kịch bản đã khóa. Hãy chọn cấu hình dựng nhẹ cho máy local.");
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  async function generateModularAiScript(opts?: {
    angle?: ModularStoryAngle;
    length?: ModularFormatLength;
    nextVariation?: boolean;
  }) {
    if (!session.productId || !session.pkbVersion) return;
    const nextAngle = opts?.angle ?? modularAngle;
    const nextLength = opts?.length ?? modularLength;
    const nextSeed = opts?.nextVariation ? modularSeed + 1 : modularSeed;
    clearError();
    setModularLoading(true);
    try {
      const res = await post<Json>(`products/${session.productId}/modular-script`, {
        pkb_version: session.pkbVersion,
        story_angle: nextAngle,
        format_length: nextLength,
        variation_seed: nextSeed,
        previous_summary: opts?.nextVariation && modularSummary ? modularSummary : null,
        crawl_job_id: session.crawlJobId || null,
      });
      const rawScenes = Array.isArray(res.scenes) ? (res.scenes as Json[]) : [];
      const mapped: ModularSceneItem[] = rawScenes.map((item, idx) => ({
        id: text(item.id, `m${String(idx + 1).padStart(2, "0")}`),
        type: text(item.type, "hero_modal"),
        duration_s: Number(item.duration_s) || 4.0,
        data: record(item.data),
        enabled: true,
      }));
      setModularAngle(nextAngle);
      setModularLength(nextLength);
      setModularSeed(nextSeed);
      setModularScenes(mapped);
      setModularSummary(text(res.summary));
      setModularSource(text(res.source, "ai"));
      if (text(res.detected_brand_color)) setModularBrandColor(text(res.detected_brand_color));
      if (opts?.nextVariation) {
        const recPal = text(res.recommended_palette_preset) as ModularPalettePresetId;
        const recIntro = text(res.recommended_intro_style) as ModularIntroStyle;
        const recOutro = text(res.recommended_outro_style) as ModularOutroStyle;
        if (MODULAR_PALETTE_PRESETS.some(p => p.id === recPal)) setModularPalette(recPal);
        if (MODULAR_INTRO_STYLES.some(i => i.id === recIntro)) setModularIntro(recIntro);
        if (MODULAR_OUTRO_STYLES.some(o => o.id === recOutro)) setModularOutro(recOutro);
      }
      setModularPreviewIdx(0);
      setStatus(`Đã tạo kịch bản Modular SaaS phiên bản #${nextSeed} (${mapped.length} cảnh) từ dữ liệu PKB.`);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setModularLoading(false);
    }
  }

  function toggleModularMedia(assetId: string) {
    setModularMediaIds(prev => {
      if (prev.includes(assetId)) return prev.filter(id => id !== assetId);
      if (prev.length >= 3) return [...prev.slice(1), assetId];
      return [...prev, assetId];
    });
  }

  async function generateKineticAiScript(opts?: {
    angle?: KineticStoryAngle;
    length?: KineticFormatLength;
    nextVariation?: boolean;
  }) {
    if (!session.productId || !session.pkbVersion) return;
    const nextAngle = opts?.angle ?? kineticAngle;
    const nextLength = opts?.length ?? kineticLength;
    const nextSeed = opts?.nextVariation ? kineticSeed + 1 : kineticSeed;
    clearError();
    setKineticLoading(true);
    try {
      const res = await post<Json>(`products/${session.productId}/kinetic-script`, {
        pkb_version: session.pkbVersion,
        story_angle: nextAngle,
        format_length: nextLength,
        variation_seed: nextSeed,
        previous_summary: opts?.nextVariation && kineticSummary ? kineticSummary : null,
        crawl_job_id: session.crawlJobId || null,
      });
      const rawScenes = Array.isArray(res.scenes) ? (res.scenes as Json[]) : [];
      const mapped: KineticSceneItem[] = rawScenes.map((item, idx) => ({
        id: text(item.id, `k${String(idx + 1).padStart(2, "0")}`),
        type: text(item.type, "kinetic_beats"),
        narration: text(item.narration),
        min_duration_s: Number(item.min_duration_s) || 2.2,
        pad_after_s: Number(item.pad_after_s) || 0.12,
        data: record(item.data),
        enabled: true,
      }));
      setKineticAngle(nextAngle);
      setKineticLength(nextLength);
      setKineticSeed(nextSeed);
      setKineticScenes(mapped);
      setKineticSummary(text(res.summary));
      setKineticSource(text(res.source, "ai"));
      if (text(res.detected_brand_color)) setKineticBrandColor(text(res.detected_brand_color));
      if (opts?.nextVariation) {
        const recTheme = text(res.recommended_theme_preset) as KineticThemePresetId;
        if (KINETIC_THEME_PRESETS.some(t => t.id === recTheme)) setKineticTheme(recTheme);
      }
      setKineticPreviewIdx(0);
      setStatus(`Đã tạo kịch bản từ ngắn Kinetic Promo #${nextSeed} (${mapped.length} beat) từ dữ liệu PKB.`);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setKineticLoading(false);
    }
  }

  function toggleKineticMedia(assetId: string) {
    setKineticMediaIds(prev => {
      if (prev.includes(assetId)) return prev.filter(id => id !== assetId);
      if (prev.length >= 3) return [...prev.slice(1), assetId];
      return [...prev, assetId];
    });
  }

  useEffect(() => {
    if (stage !== "production" || session.videoJobId || template !== "kinetic-promo") return;
    if (!session.productId || !session.pkbVersion) return;
    const key = `${session.productId}:${session.pkbVersion}`;
    if (kineticAutoKeyRef.current === key) return;
    kineticAutoKeyRef.current = key;
    if (!kineticLoading) {
      queueMicrotask(() => {
        void generateKineticAiScript({ angle: kineticAngle, length: kineticLength, nextVariation: false });
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage, session.videoJobId, template, session.productId, session.pkbVersion]);

  useEffect(() => {
    if (stage !== "production" || session.videoJobId || template !== "modular-saas") return;
    if (!session.productId || !session.pkbVersion) return;
    const key = `${session.productId}:${session.pkbVersion}`;
    if (modularAutoKeyRef.current === key) return;
    modularAutoKeyRef.current = key;
    if (!modularLoading) {
      queueMicrotask(() => {
        void generateModularAiScript({ angle: modularAngle, length: modularLength, nextVariation: false });
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage, session.videoJobId, template, session.productId, session.pkbVersion]);

  async function generateStompAiScript(opts?: {
    angle?: StompStoryAngle;
    length?: StompFormatLength;
    language?: StompLanguage;
    nextVariation?: boolean;
  }) {
    if (!session.productId || !session.pkbVersion) return;
    const nextAngle = opts?.angle ?? stompAngle;
    const nextLength = opts?.length ?? stompLength;
    const nextLang = opts?.language ?? stompLanguage;
    const nextSeed = opts?.nextVariation ? stompSeed + 1 : stompSeed;
    clearError();
    setStompLoading(true);
    try {
      const res = await post<Json>(`products/${session.productId}/stomp-script`, {
        pkb_version: session.pkbVersion,
        story_angle: nextAngle,
        format_length: nextLength,
        language: nextLang,
        variation_seed: nextSeed,
        previous_summary: opts?.nextVariation && stompSummary ? stompSummary : null,
        exclude_fingerprints: opts?.nextVariation ? stompSeenFingerprints : [],
        crawl_job_id: session.crawlJobId || null,
      });
      const rawScenes = Array.isArray(res.scenes) ? (res.scenes as Json[]) : [];
      const mapped: StompSceneItem[] = rawScenes.map((item, idx) => ({
        id: text(item.id, `st${String(idx + 1).padStart(2, "0")}`),
        type: text(item.type, "curtain_word"),
        duration_s: Number(item.duration_s) || 1.2,
        data: record(item.data),
        enabled: true,
      }));
      const rawVar = record(res.variation);
      const parsedVar: StompVariationMeta | null = text(rawVar.fingerprint)
        ? {
          fingerprint: text(rawVar.fingerprint),
          archetype: text(rawVar.archetype, "classic-stomp"),
          archetype_label: text(rawVar.archetype_label) || undefined,
          visual_style: text(rawVar.visual_style, "clean-flat"),
          groove_pattern: text(rawVar.groove_pattern, "classic-stomp"),
          lockup_variant: text(rawVar.lockup_variant, "flash"),
          color_polarity: text(rawVar.color_polarity, "light-first"),
          palette_preset: text(rawVar.palette_preset) || undefined,
          avoided_history_count: typeof rawVar.avoided_history_count === "number" ? rawVar.avoided_history_count : undefined,
        }
        : null;
      setStompAngle(nextAngle);
      setStompLength(nextLength);
      setStompLanguage(nextLang);
      setStompSeed(nextSeed);
      setStompScenes(mapped);
      setStompVariation(parsedVar);
      if (parsedVar?.fingerprint) {
        setStompSeenFingerprints(prev => Array.from(new Set([parsedVar.fingerprint, ...prev])).slice(0, 24));
      }
      setStompSummary(text(res.summary));
      setStompSource(text(res.source, "ai"));
      if (text(res.detected_brand_color)) setStompBrandColor(text(res.detected_brand_color));
      if (opts?.nextVariation) {
        const recPal = text(res.recommended_palette_preset) as StompPalettePresetId;
        if (STOMP_PALETTE_PRESETS.some(p => p.id === recPal)) setStompPalette(recPal);
      }
      setStompPreviewIdx(0);
      setStatus(`Đã tạo kịch bản Stomp Typo #${nextSeed} (${mapped.length} beat) từ dữ liệu PKB.`);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setStompLoading(false);
    }
  }

  function toggleStompMedia(assetId: string) {
    setStompMediaIds(prev => {
      if (prev.includes(assetId)) return prev.filter(id => id !== assetId);
      if (prev.length >= 3) return [...prev.slice(1), assetId];
      return [...prev, assetId];
    });
  }

  useEffect(() => {
    if (stage !== "production" || session.videoJobId || template !== "stomp-typo") return;
    if (!session.productId || !session.pkbVersion) return;
    const key = `${session.productId}:${session.pkbVersion}`;
    if (stompAutoKeyRef.current === key) return;
    stompAutoKeyRef.current = key;
    if (!stompLoading) {
      queueMicrotask(() => {
        void generateStompAiScript({ angle: stompAngle, length: stompLength, nextVariation: false });
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage, session.videoJobId, template, session.productId, session.pkbVersion]);

  async function generateSwissAiScript(opts?: {
    angle?: SwissStoryAngle;
    length?: SwissFormatLength;
    language?: SwissLanguage;
    nextVariation?: boolean;
  }) {
    if (!session.productId || !session.pkbVersion) return;
    const nextAngle = opts?.angle ?? swissAngle;
    const nextLength = opts?.length ?? swissLength;
    const nextLang = opts?.language ?? swissLanguage;
    const nextSeed = opts?.nextVariation ? swissSeed + 1 : swissSeed;
    clearError();
    setSwissLoading(true);
    try {
      const res = await post<Json>(`products/${session.productId}/swiss-script`, {
        pkb_version: session.pkbVersion,
        story_angle: nextAngle,
        format_length: nextLength,
        language: nextLang,
        variation_seed: nextSeed,
        previous_summary: opts?.nextVariation && swissSummary ? swissSummary : null,
        crawl_job_id: session.crawlJobId || null,
      });
      const rawScenes = Array.isArray(res.scenes) ? (res.scenes as Json[]) : [];
      const mapped: SwissSceneItem[] = rawScenes.map((item, idx) => ({
        id: text(item.id, `sw${String(idx).padStart(2, "0")}`),
        type: text(item.type, "init_radar"),
        duration_s: Number(item.duration_s) || 1.5,
        data: record(item.data),
        enabled: true,
      }));
      setSwissAngle(nextAngle);
      setSwissLength(nextLength);
      setSwissLanguage(nextLang);
      setSwissSeed(nextSeed);
      setSwissScenes(mapped);
      setSwissSummary(text(res.summary));
      setSwissSource(text(res.source, "ai"));
      if (text(res.detected_brand_color)) setSwissBrandColor(text(res.detected_brand_color));
      if (opts?.nextVariation) {
        const recPal = text(res.recommended_palette_preset) as SwissPalettePresetId;
        if (SWISS_PALETTE_PRESETS.some(p => p.id === recPal)) setSwissPalette(recPal);
      }
      setSwissPreviewIdx(0);
      setStatus(`Đã tạo kịch bản Swiss Motion Lab #${nextSeed} (${mapped.length} cảnh) từ dữ liệu PKB.`);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setSwissLoading(false);
    }
  }

  function toggleSwissMedia(assetId: string) {
    setSwissMediaIds(prev => {
      if (prev.includes(assetId)) return prev.filter(id => id !== assetId);
      if (prev.length >= 4) return [...prev.slice(1), assetId];
      return [...prev, assetId];
    });
  }

  async function generateMusicMvAiScript(opts?: {
    genre?: string;
    customPrompt?: string;
    length?: "short" | "full";
    language?: "bilingual" | UiLanguage;
    nextVariation?: boolean;
  }) {
    if (!session.productId || !session.pkbVersion) return;
    const genre = opts?.genre ?? musicMvGenre;
    const customPrompt = opts?.customPrompt ?? musicMvCustomPrompt;
    const length = opts?.length ?? musicMvLength;
    const language = opts?.language ?? musicMvLanguage;
    const nextSeed = opts?.nextVariation ? musicMvSeed + 1 : musicMvSeed;
    setMusicMvGenre(genre);
    setMusicMvLength(length);
    setMusicMvLanguage(language);
    setMusicMvSeed(nextSeed);
    setMusicMvLoading(true);
    clearError();
    try {
      const res = await post<Json>(`products/${session.productId}/music-mv-script`, {
        pkb_version: session.pkbVersion,
        music_genre: genre,
        custom_music_prompt: customPrompt.trim() || null,
        format_length: length,
        language,
        variation_seed: nextSeed,
        previous_summary: opts?.nextVariation && musicMvScript?.summary ? musicMvScript.summary : null,
        crawl_job_id: session.crawlJobId ?? null,
      });
      if (Array.isArray(res.sections) && res.sections.length > 0) {
        setMusicMvScript(res as unknown as MusicMvScriptDraft);
      }
      if (text(res.detected_brand_color)) {
        setMusicMvBrandColor(text(res.detected_brand_color));
      }
      setStatus(`Đã viết lời bài hát Music MV #${nextSeed} (${length === "full" ? "60s" : "30s"}) từ PKB.`);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setMusicMvLoading(false);
    }
  }

  async function uploadMusicMvAudioFile(file: File | null) {
    if (!file || !session.productId) return;
    setMusicMvAudioUploading(true);
    clearError();
    try {
      const data = await api<Json>(
        `products/${session.productId}/music-mv-audio?filename=${encodeURIComponent(file.name)}`,
        { method: "POST", headers: { "Content-Type": file.type || "application/octet-stream" }, body: file },
      );
      setMusicMvAudioPath(text(data.audio_path));
      setMusicMvAudioName(text(data.filename, file.name));
      setMusicMvAudioDur(typeof data.duration_s === "number" ? data.duration_s : null);
      setMusicMvSource("upload");
      setStatus(`Đã tải lên file nhạc "${file.name}"${typeof data.duration_s === "number" ? ` (${data.duration_s}s)` : ""}.`);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setMusicMvAudioUploading(false);
    }
  }

  useEffect(() => {
    if (stage !== "production" || session.videoJobId || template !== "swiss-lab") return;
    if (!session.productId || !session.pkbVersion) return;
    const key = `${session.productId}:${session.pkbVersion}`;
    if (swissAutoKeyRef.current === key) return;
    swissAutoKeyRef.current = key;
    if (!swissLoading) {
      queueMicrotask(() => {
        void generateSwissAiScript({ angle: swissAngle, length: swissLength, language: swissLanguage, nextVariation: false });
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage, session.videoJobId, template, session.productId, session.pkbVersion]);

  function contentMode(id: string) {
    const defaultValue = templateCapability(id).defaultIncludeProductDemo;
    return defaultValue === undefined ? undefined : (productDemo[id] ?? defaultValue);
  }

  function editorialSettings(id: string, seconds: number, lang: UiLanguage, audioMode: KineticAudioMode) {
    return {
      format_length: resolveTemplateFormatLength(id, seconds) ?? "standard",
      language: lang === "en" ? "en" : "vi",
      audio_mode: audioMode,
      host_gender: id === "explainer-host" ? hostGender : "auto",
      palette_preset: editorialPalettes[id] ?? "auto",
    };
  }

  function loadEditorialScript(
    id: keyof typeof EDITORIAL_SCRIPT_OPTIONS,
    productId: string,
    pkbVersion: number,
    crawlJobId: string | undefined,
    frame: string,
    seconds: number,
    lang: UiLanguage,
    audioMode: KineticAudioMode,
    signal?: AbortSignal,
  ) {
    return post<Json>(`products/${productId}/editorial-script/${id}`, {
      ...editorialSettings(id, seconds, lang, audioMode),
      pkb_version: pkbVersion,
      crawl_job_id: crawlJobId || undefined,
      aspect_ratio: frame,
    }, signal);
  }

  const editorialKey = JSON.stringify([
    template, session.productId, session.pkbVersion, ratio, requestedDuration,
    outputLanguage, kineticAudioMode, hostGender, editorialPalettes[template],
  ]);
  const editorialJson = editorialDraft.key === editorialKey ? editorialDraft.json : "";

  async function generateEditorialDraft() {
    if (!isEditorialTemplate(template) || !session.productId || !session.pkbVersion) return;
    setEditorialBusy(true);
    clearError();
    try {
      const draft = await loadEditorialScript(
        template, session.productId, session.pkbVersion, session.crawlJobId, ratio,
        requestedDuration, outputLanguage, kineticAudioMode,
      );
      setEditorialDraft({ key: editorialKey, json: JSON.stringify(draft, null, 2) });
    } catch (cause) {
      setError(message(cause));
    } finally {
      setEditorialBusy(false);
    }
  }

  async function render() {
    if (!session.productId || !session.pkbVersion || !session.scriptRevision) return;
    try { await ensureRenderTemplate(template); }
    catch (cause) { setError(message(cause)); return; }
    const cap = templateCapability(template);
    if ((template === "kinetic-promo" || template === "modular-saas" || template === "stomp-typo" || template === "swiss-lab") && kineticScriptJson.trim() && !parsedKineticScript.ok) {
      setError(`Kịch bản riêng JSON lỗi: ${parsedKineticScript.error}`);
      return;
    }
    const enabledModular = modularScenes.filter(sc => sc.enabled !== false);
    if (template === "modular-saas" && modularScenes.length > 0 && enabledModular.length === 0) {
      setError("Cần bật ít nhất 1 cảnh Modular SaaS trước khi xuất video.");
      return;
    }
    const enabledKinetic = kineticScenes.filter(sc => sc.enabled !== false);
    if (template === "kinetic-promo" && kineticScenes.length > 0 && enabledKinetic.length === 0) {
      setError("Cần bật ít nhất 1 beat Kinetic Promo trước khi xuất video.");
      return;
    }
    const enabledStomp = stompScenes.filter(sc => sc.enabled !== false);
    if (template === "stomp-typo" && stompScenes.length > 0 && enabledStomp.length === 0) {
      setError("Cần bật ít nhất 1 beat Stomp Typo trước khi xuất video.");
      return;
    }
    const enabledSwiss = swissScenes.filter(sc => sc.enabled !== false);
    if (template === "swiss-lab" && swissScenes.length > 0 && enabledSwiss.length === 0) {
      setError("Cần bật ít nhất 1 cảnh Swiss Motion Lab trước khi xuất video.");
      return;
    }
    const manualDuration = resolveTemplateDuration(template, requestedDuration);
    let editorialScript: Json | undefined;
    if (isEditorialTemplate(template) && editorialJson.trim()) {
      try {
        editorialScript = JSON.parse(editorialJson) as Json;
        if (!Array.isArray(editorialScript.scenes) || !editorialScript.scenes.length) {
          throw new Error("scenes");
        }
      } catch {
        setError(t("Kịch bản cần là JSON có danh sách scenes.", "The script must be valid JSON with a scenes list."));
        return;
      }
    }
    const manualCost = estimateP1VideoTokens({ template, duration: manualDuration, resolution });
    const manualTplLabel = TEMPLATE_CATALOG.find(item => item.id === template)?.name ?? template;
    clearError();
    if (creativeSpec && "required_inputs" in creativeSpec && creativeSpec.required_inputs.some(key=>!creativeInputs[key]?.trim())) {
      setError("Hãy chọn đầy đủ tư liệu bắt buộc của mẫu trước khi dựng."); return;
    }
    if (!chargeTokens(manualCost, `Tạo video thủ công · ${manualTplLabel} (${manualDuration}s · ${resolution})`)) return;
    setBusy(true); setStage("production");
    try {
      const assetPaths = Object.fromEntries(assets.filter(asset => text(asset.asset_id) && text(asset.path)).map(asset => [text(asset.asset_id), text(asset.path)]));
      const effectiveRatio = template === "modular-saas" && !modularAllowPortrait ? "16:9" : ratio;
      const modularPayload = template === "modular-saas"
        ? (parsedKineticScript.value
          ? parsedKineticScript.value
          : (enabledModular.length
            ? { scenes: enabledModular.map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })) }
            : undefined))
        : undefined;
      const kineticPayload = template === "kinetic-promo"
        ? (parsedKineticScript.value
          ? parsedKineticScript.value
          : (enabledKinetic.length
            ? { scenes: enabledKinetic.map(({ id, type, narration, min_duration_s, pad_after_s, data }) => ({ id, type, narration, min_duration_s, pad_after_s, data })) }
            : undefined))
        : undefined;
      const stompPayload = template === "stomp-typo"
        ? (parsedKineticScript.value
          ? parsedKineticScript.value
          : (enabledStomp.length
            ? {
              scenes: enabledStomp.map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })),
              ...(stompVariation ? { variation: stompVariation } : {}),
            }
            : undefined))
        : undefined;
      const swissPayload = template === "swiss-lab"
        ? (parsedKineticScript.value
          ? parsedKineticScript.value
          : (enabledSwiss.length
            ? { scenes: enabledSwiss.map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })) }
            : undefined))
        : undefined;
      const created = await post<Json>(`products/${session.productId}/videos`, {
        pkb_version: session.pkbVersion,
        script_revision: session.scriptRevision,
        idempotency_key: idempotency("video"),
        render_profile: template,
        n8n_execution_id: "local-direct-runner",
        options: {
          template,
          include_product_demo: contentMode(template),
          audio_mode: cap.audioModeToggle ? kineticAudioMode : undefined,
          ...(isEditorialTemplate(template) ? {
            ...editorialSettings(template, manualDuration, outputLanguage, kineticAudioMode),
            [EDITORIAL_SCRIPT_OPTIONS[template]]: editorialScript,
          } : {}),
          ...(isCreativeTemplate(template) ? {audio_mode:kineticAudioMode,target_duration_s:manualDuration,creative_inputs:creativeInputs} : {}),
          transition: cap.usesTransition ? transition : "none",
          caption_style: cap.usesCaptionStyle ? captionStyle : "clean-minimal",
          aspect_ratio: effectiveRatio,
          resolution,
          tts_voice: cap.usesTtsVoice && (!cap.audioModeToggle || kineticAudioMode === "voiceover") && voice && voice !== "auto" ? voice : undefined,
          sfx_preset: sfxPreset || (template === "modular-saas" ? "ui-minimal" : (template === "kinetic-promo" || template === "stomp-typo" || template === "swiss-lab") ? "dramatic" : "subtle"),
          bgm_preset: bgmPreset || "none",
          use_elevenlabs_audio: (template === "modular-saas" || template === "stomp-typo" || template === "swiss-lab" || (template === "kinetic-promo" && kineticAudioMode === "music-sfx")) ? true : undefined,
          sfx_source: sfxSource,
          template_effects: true,
          bg_color: cap.usesGenericColors ? bgColor : undefined,
          accent_color: cap.usesGenericColors ? accentColor : undefined,
          card_color: cap.usesGenericColors ? cardColor : undefined,
          product_name: name || undefined,
          website_url: url || undefined,
          asset_paths: assetPaths,
          kinetic_script: kineticPayload,
          modular_script: modularPayload,
          stomp_script: stompPayload,
          swiss_script: swissPayload,
          music_mv_script: template === "music-mv" && musicMvScript ? musicMvScript : undefined,
          ...(template === "music-mv" ? {
            music_source: musicMvSource,
            music_genre: musicMvGenre,
            custom_music_prompt: musicMvCustomPrompt.trim() || undefined,
            format_length: musicMvLength,
            language: musicMvLanguage,
            custom_audio_path: musicMvAudioPath || undefined,
            prefer_uploaded_lyrics_from_audio: musicMvPreferAudioLyrics,
            use_elevenlabs_audio: musicMvSource === "elevenlabs",
            brand_accent: musicMvBrandColor || detectedColors[0] || undefined,
          } : {}),
          ...(template === "swiss-lab" ? {
            palette_preset: swissPalette,
            tempo: swissTempo,
            format_length: swissLength,
            language: swissLanguage,
            vocal_tag: swissVocalTag,
            media_asset_ids: swissMediaIds.length ? swissMediaIds : undefined,
            brand_accent: swissBrandColor || detectedColors[0] || undefined,
          } : {}),
          ...(template === "stomp-typo" ? {
            palette_preset: stompPalette,
            tempo: stompTempo,
            format_length: stompLength,
            language: stompLanguage,
            vocal_tag: stompVocalTag,
            media_asset_ids: stompMediaIds.length ? stompMediaIds : undefined,
            brand_accent: stompBrandColor || detectedColors[0] || undefined,
          } : {}),
          ...(template === "kinetic-promo" ? {
            theme_preset: kineticTheme,
            audio_mode: kineticAudioMode,
            media_asset_ids: kineticMediaIds.length ? kineticMediaIds : undefined,
            brand_accent: kineticBrandColor || detectedColors[0] || undefined,
          } : {}),
          ...(template === "modular-composer" ? {
            audio_mode: kineticAudioMode,
            format_length: modularLength,
            brand_accent: detectedColors[0] || undefined,
          } : {}),
          ...(template === "modular-saas" ? {
            palette_preset: modularPalette,
            grid_texture: modularTexture,
            intro_style: modularIntro,
            outro_style: modularOutro,
            tempo: modularTempo,
            format_length: modularLength,
            media_asset_ids: modularMediaIds.length ? modularMediaIds : undefined,
            brand_accent: modularBrandColor || detectedColors[0] || undefined,
          } : {}),
          scene_order: cap.usesSceneEditor ? sceneDrafts.map(scene => scene.id) : undefined,
          scene_overrides: cap.usesSceneEditor ? Object.fromEntries(sceneDrafts.map(scene => [scene.id, {
            headline: scene.headline,
            badge: scene.badge,
            highlights: scene.highlights,
            subtitle: scene.subtitle,
            asset_id: scene.assetId,
            motion: scene.motion,
            layout: scene.layout && scene.layout !== "auto" ? scene.layout : undefined,
            stat_value: scene.statValue || undefined,
          }])) : undefined,
        },
      });
      const videoJobId = text(created.job_id);
      save({ videoJobId }); setStatus("Đã xếp hàng dựng. Runner dùng TTS + FFmpeg, tối đa 2 luồng CPU mỗi cảnh…");
      const job = await waitForJob(videoJobId, value => {
        setVideoJob(value);
        setStatus(value.status === "running" ? "Đang tạo giọng, dựng từng cảnh và chạy ffprobe QA…" : "Đang chờ runner nhận tác vụ video…");
      });
      setVideoJob(job); setStage("done"); setStatus("Video đã dựng xong và đã chạy QA.");
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  function openSavedProject(target: Session) {
    workspaceStorage.removeItem(P1_PENDING_OPEN_KEY);
    workspaceStorage.setItem(STORAGE_KEY, JSON.stringify(target));
    sessionRef.current = target;
    designSuggestedForRef.current = "";
    setAutoRunning(false);
    setSession(target);
    window.dispatchEvent(new Event(P1_SESSIONS_EVENT));
    window.dispatchEvent(new Event(P1_TITLE_EVENT));
    setUrl(target.url ?? ""); setOwnerContext(target.ownerContext ?? ""); setPreferences(target.preferences ?? "");
    setAudience(target.audience ?? ""); setVideoGoal(target.videoGoal ?? "brand");
    setManualLogin(target.manualLogin ?? false);
    setDiscoveryMode(target.discoveryMode ?? (target.manualLogin ? "authenticated" : "public"));
    setFeedback(target.revisionFeedback ?? ""); setDesignPalettes([]); setDesignSummary(""); setDetectedColors([]); setPreviewSceneIndex(0);
    setCrawlJob(null); setPkb(null); setScript(null); setVideoJob(null);
    void resume(target);
  }

  async function returnToScript() {
    if (!session.productId || !session.scriptRevision) return;
    const durationFailed = error.includes("TTS dài") || text(videoJob?.error).includes("TTS dài");
    save({ videoJobId: undefined, scriptApproved: false });
    setVideoJob(null);
    await loadScript(session.productId, session.scriptRevision);
    if (durationFailed) {
      setFeedback(P1_DURATION_REVISION_FEEDBACK);
      save({ videoJobId: undefined, scriptApproved: false, revisionFeedback: P1_DURATION_REVISION_FEEDBACK });
      setStatus("Đã điền sẵn yêu cầu rút kịch bản theo thời lượng TTS. Hãy bấm “Tạo revision mới”.");
    } else {
      setStatus("Bản đã duyệt được giữ nguyên. Hãy nhập phản hồi để AI tạo revision mới.");
    }
    setError("");
  }

  function retryProduction() {
    save({ videoJobId: undefined });
    setVideoJob(null); setStage("production");
    setStatus("Có thể đổi template, tỷ lệ hoặc độ phân giải rồi tạo một video job mới.");
  }

  function fillDurationFeedback() {
    setFeedback(P1_DURATION_REVISION_FEEDBACK);
    save({ revisionFeedback: P1_DURATION_REVISION_FEEDBACK });
  }

  function updateScene(id: string, patch: Partial<SceneDraft>) {
    setSceneDrafts(current => current.map(scene => scene.id === id ? { ...scene, ...patch } : scene));
  }

  function applyColors(nextBg: string, nextAccent: string, nextCard: string, nextTemplate: string = template) {
    setBgColor(nextBg);
    setAccentColor(nextAccent);
    setCardColor(nextCard);
    const next: VideoPreferences = {
      template: nextTemplate,
      ratio,
      resolution,
      transition,
      captionStyle,
      voice,
      sfxPreset,
      bgmPreset,
      bgColor: nextBg,
      accentColor: nextAccent,
      cardColor: nextCard,
    };
    workspaceStorage.setItem(VIDEO_PREFS_KEY, JSON.stringify(next));
  }

  function changeTemplate(value: string) {
    const isPro = value === "offset-shadow" || value === "offset-shadow-lite" || value === "social-media" || value === "review-pro" || value === "kinetic-promo" || value === "modular-saas" || value === "stomp-typo" || value === "swiss-lab" || value === "short-countdown" || value.startsWith("reels-");
    const defaults = TEMPLATE_DEFAULT_COLORS[value] ?? TEMPLATE_DEFAULT_COLORS["offset-shadow"];
    const fxDefaults = TEMPLATE_DEFAULT_EFFECTS[value] ?? TEMPLATE_DEFAULT_EFFECTS["offset-shadow"];
    const useTemplateDefaults = value === "social-media" || value === "offset-shadow-lite" || value === "review-pro" || value === "kinetic-promo" || value === "modular-saas" || value === "stomp-typo" || value === "swiss-lab";
    const nextBg = useTemplateDefaults ? defaults.bg : (designPalettes.length ? bgColor : defaults.bg);
    const nextAccent = useTemplateDefaults ? defaults.accent : (designPalettes.length ? accentColor : defaults.accent);
    const nextCard = (value === "offset-shadow" || value === "social-media" || value === "offset-shadow-lite" || value === "kinetic-promo" || value === "modular-saas" || value === "stomp-typo" || value === "swiss-lab") ? "#FFFFFF" : (useTemplateDefaults ? defaults.card : (designPalettes.length ? cardColor : defaults.card));
    const nextSfx = fxDefaults.sfxPreset ?? sfxPreset;
    const cap = templateCapability(value);
    const nextRatio = cap.lockedRatio ?? cap.defaultRatio ?? (isPro ? "9:16" : ratio);
    const next: VideoPreferences = {
      template: value,
      ratio: nextRatio,
      resolution: isPro ? "1080p" : resolution,
      transition: fxDefaults.transition,
      captionStyle: fxDefaults.captionStyle,
      voice,
      sfxPreset: nextSfx,
      bgmPreset: fxDefaults.bgmPreset,
      bgColor: nextBg,
      accentColor: nextAccent,
      cardColor: nextCard,
    };
    setTemplate(next.template); setRatio(next.ratio); setResolution(next.resolution);
    setTransition(next.transition); setCaptionStyle(fxDefaults.captionStyle); setSfxPreset(nextSfx); setBgmPreset(fxDefaults.bgmPreset);
    setBgColor(nextBg); setAccentColor(nextAccent); setCardColor(nextCard);
    workspaceStorage.setItem(VIDEO_PREFS_KEY, JSON.stringify(next));
  }

  function changeVideoPreference(patch: Partial<VideoPreferences>) {
    const next: VideoPreferences = { template, ratio, resolution, transition, captionStyle, voice, sfxPreset, bgmPreset, bgColor, accentColor, cardColor, ...patch };
    setTemplate(next.template); setRatio(next.ratio); setResolution(next.resolution); setTransition(next.transition);
    if (next.captionStyle) setCaptionStyle(next.captionStyle);
    if (next.voice) setVoice(next.voice);
    if (next.sfxPreset) setSfxPreset(next.sfxPreset);
    if (next.bgmPreset) setBgmPreset(next.bgmPreset);
    if (next.bgColor) setBgColor(next.bgColor);
    if (next.accentColor) setAccentColor(next.accentColor);
    if (next.cardColor) setCardColor(next.cardColor);
    workspaceStorage.setItem(VIDEO_PREFS_KEY, JSON.stringify(next));
  }

  function moveScene(index: number, direction: -1 | 1) {
    setSceneDrafts(current => {
      const target = index + direction;
      if (target < 0 || target >= current.length) return current;
      const next = [...current];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  }

  const selectedTemplateName = TEMPLATE_CATALOG.find(item => item.id === template)?.name ?? template;
  const selectedVoiceName = videoVoices.find(item => item.id === voice)?.vi ?? "Tự động";
  const phaseMeta = AUTO_PHASE_META[autoPhase];
  const [minPct, maxPct] = phaseMeta.range;
  const autoProgressPct = autoPhase === "done"
    ? 100
    : Math.min(maxPct, Math.round(minPct + (maxPct - minPct) * (1 - Math.exp(-autoElapsedSec / 26))));
  const useAutoChatWorkspace = autoRunning || (workflowMode === "automation" && !session.loginRequired && stage !== "intake");
  const displayAutoUrl = autoSubmittedUrl || session.url || url;
  const autoLiveCaption = (status ? status.replace(/^Automation:\s*/i, "") : "") || phaseMeta.caption;
  const validAutoUrl = (() => {
    try {
      normalizeSource(url);
      return true;
    } catch {
      return false;
    }
  })();

  function submitAutoChat(event: FormEvent) {
    event.preventDefault();
    if (autoRunning || busy) return;
    let normalized: string;
    try {
      normalized = normalizeSource(url);
    } catch {
      setError("Nhập đường dẫn website hợp lệ (http:// hoặc https://) để tự động tạo video.");
      return;
    }
    const cap = templateCapability(template);
    void runAutomationPipeline({
      targetUrl: normalized,
      targetTemplate: template,
      targetRatio: cap.lockedRatio ?? ratio,
      targetResolution: resolution,
      targetDuration: resolveTemplateDuration(template, requestedDuration),
      targetVoice: voice,
      targetAudioMode: cap.audioModeToggle ? kineticAudioMode : undefined,
      targetSfxSource: (!cap.usesTtsVoice || (cap.audioModeToggle && kineticAudioMode === "music-sfx")) ? sfxSource : undefined,
      targetScriptLanguage: template === "swiss-lab" ? swissLanguage : template === "stomp-typo" ? stompLanguage : undefined,
      targetOutputLanguage: outputLanguage,
      targetGoal: videoGoal,
      targetAudience: audience,
      targetOwnerContext: ownerContext,
    });
  }

  function openManualStudio() {
    setWorkflowMode("manual");
    if (stage === "done" && session.scriptRevision) {
      retryProduction();
    }
  }

  if (useAutoChatWorkspace) {
    const autoCap = templateCapability(template);
    const effectiveAutoUiRatio = autoCap.lockedRatio ?? ratio;
    const effectiveAutoDuration = resolveTemplateDuration(template, requestedDuration);
    const autoTokenCost = estimateP1VideoTokens({
      template,
      duration: effectiveAutoDuration,
      resolution,
    });
    const insufficientAutoTokens = Boolean(studioUser && autoTokenCost > studioUser.tokens);
    const accountPaused = Boolean(studioUser && !studioUser.active);
    const hasActiveBackendJob =
      crawlJob?.status === "queued" || crawlJob?.status === "running" ||
      videoJob?.status === "queued" || videoJob?.status === "running";
    const showCompletedVideo = !autoRunning && stage === "done" && Boolean(videoJob) && Boolean(qa.passed) && Boolean(session.videoJobId);
    const showAutoError = !autoRunning && (Boolean(error) || (stage === "done" && Boolean(videoJob) && !qa.passed));
    const showGeneratingFrame = autoRunning || busy || hasActiveBackendJob;
    const showAutoPaused = !showGeneratingFrame && !showCompletedVideo && !showAutoError && autoCompletedVideos.length === 0;
    const isActiveTileVertical = effectiveAutoUiRatio === "9:16";

    const galleryVideos = (() => {
      const items = [...autoCompletedVideos];
      if (showCompletedVideo && session.videoJobId && !items.some(item => item.jobId === session.videoJobId)) {
        items.push({
          jobId: session.videoJobId,
          templateName: selectedTemplateName,
          ratio: text(manifest.aspect_ratio, text(manifest.ratio, effectiveAutoUiRatio)),
          resolution: text(manifest.resolution, resolution),
          duration: String(manifest.duration_s ?? requestedDuration),
        });
      }
      return items;
    })();

    const allVertical =
      galleryVideos.every(item => item.ratio === "9:16") &&
      (!showGeneratingFrame || isActiveTileVertical) &&
      (galleryVideos.length > 0 || isActiveTileVertical);

    function handleAutoTemplateChange(nextTpl: string) {
      setTemplate(nextTpl);
      const nextCap = templateCapability(nextTpl);
      const nextRatio = nextCap.lockedRatio ?? nextCap.defaultRatio;
      if (nextRatio) setRatio(nextRatio);
      setRequestedDuration(nextCap.defaultDuration);
      const nextLen = resolveTemplateFormatLength(nextTpl, nextCap.defaultDuration);
      if (nextTpl === "kinetic-promo" && (nextLen === "fast" || nextLen === "standard" || nextLen === "full")) setKineticLength(nextLen);
      if (nextTpl === "modular-saas" && (nextLen === "short" || nextLen === "standard" || nextLen === "full")) setModularLength(nextLen);
      if (nextTpl === "stomp-typo" && (nextLen === "teaser" || nextLen === "ads" || nextLen === "showcase")) setStompLength(nextLen);
      if (nextTpl === "swiss-lab" && (nextLen === "fast" || nextLen === "standard" || nextLen === "full")) setSwissLength(nextLen);
    }

    function handleAutoDurationChange(nextSeconds: number) {
      setRequestedDuration(nextSeconds);
      const nextLen = resolveTemplateFormatLength(template, nextSeconds);
      if (template === "kinetic-promo" && (nextLen === "fast" || nextLen === "standard" || nextLen === "full")) setKineticLength(nextLen);
      if (template === "modular-saas" && (nextLen === "short" || nextLen === "standard" || nextLen === "full")) setModularLength(nextLen);
      if (template === "stomp-typo" && (nextLen === "teaser" || nextLen === "ads" || nextLen === "showcase")) setStompLength(nextLen);
      if (template === "swiss-lab" && (nextLen === "fast" || nextLen === "standard" || nextLen === "full")) setSwissLength(nextLen);
    }

    return <div className="chat-workspace local-p1-auto-workspace" ref={autoScrollRef}>
      <div className="chat-conversation" aria-label="Không gian tạo video tự động">
        <div className="conversation-content local-p1-auto-canvas">
          {displayAutoUrl && (
            <div className="local-p1-auto-prompt-row">
              <div className="user-message local-p1-auto-user-bubble">
                <a href={displayAutoUrl} target="_blank" rel="noreferrer">{displayAutoUrl}</a>
                {ownerContext.trim() && <p>{ownerContext.trim()}</p>}
                <div className="local-p1-meta-chips local-p1-auto-chips">
                  <span>{selectedTemplateName}</span>
                  <span>{effectiveAutoUiRatio}</span>
                  <span>~{effectiveAutoDuration}s</span>
                  {autoCap.supportsLanguage && (
                    <span>{(template === "swiss-lab" ? swissLanguage : stompLanguage) === "en" ? "English" : "Tiếng Việt"}</span>
                  )}
                  {!autoCap.usesTtsVoice && autoCap.audioBadge && <span>{autoCap.audioBadge}</span>}
                  {autoCap.audioModeToggle && <span>{kineticAudioMode === "voiceover" ? "Giọng đọc + Nhạc" : "Nhạc + SFX"}</span>}
                </div>
              </div>
            </div>
          )}

          <section className="local-p1-auto-stage-wrap" aria-label="Danh sách video tự động">
            {manifest.template === "music-mv" && manifest.audio_source === "local_fallback" && <p role="alert" className="studio-error">Video cũ chỉ có nhạc nền, chưa có giọng hát AI. Kiểm tra ElevenLabs Music hoặc upload bài hát và dựng lại.</p>}
            <div className={`local-p1-auto-tile-grid ${allVertical ? "is-vertical-grid" : "is-landscape-grid"}`}>
              {cloudMedia.error && <p role="alert">{cloudMedia.error}</p>}{galleryVideos.map(item => <AutomationVideoTile key={item.jobId} item={item} accessToken={cloudMedia.cloud ? null : accessToken} resolveMedia={cloudMedia.cloud ? mediaUrl : undefined} onEdit={openManualStudio} />)}

              {showGeneratingFrame && (
                <article className="local-p1-auto-tile" aria-live="polite">
                  <div className={`local-p1-auto-frame ${isActiveTileVertical ? "is-vertical" : "is-landscape"} is-generating`}>
                    <Wave3DCanvas paused={autoMotionPaused} theme={theme} className="local-p1-auto-wave" />

                    <button
                      type="button"
                      className="local-p1-auto-motion-btn"
                      onClick={() => setAutoMotionPaused(prev => !prev)}
                      aria-label={autoMotionPaused ? "Phát hiệu ứng sóng" : "Tạm dừng hiệu ứng sóng"}
                      title={autoMotionPaused ? "Phát hiệu ứng" : "Tạm dừng hiệu ứng"}
                    >
                      {autoMotionPaused ? <Play size={11} aria-hidden="true" /> : <Pause size={11} aria-hidden="true" />}
                    </button>

                    <div className="local-p1-auto-minimal-foot" role="status">
                      <span className="local-p1-auto-minimal-label">
                        Đang tạo…
                      </span>
                      <span className="local-p1-auto-minimal-pct">{autoProgressPct}%</span>
                    </div>

                    <progress
                      className="local-p1-auto-progress"
                      value={autoProgressPct}
                      max={100}
                      aria-label="Tiến độ tạo video"
                    />
                  </div>
                  <div className="local-p1-auto-tile-meta">
                    <span className="local-p1-auto-tile-caption" title={autoLiveCaption}>{autoLiveCaption}</span>
                    <div className="local-p1-auto-tile-right">
                      <span className="local-p1-auto-tile-time">{formatClock(autoElapsedSec)}</span>
                      <button
                        type="button"
                        className="local-p1-stop-btn"
                        onClick={() => void stopActiveRun()}
                        disabled={stoppingRun}
                        title="Dừng dự án đang chạy ngay lập tức"
                      >
                        <Square size={10} fill="currentColor" aria-hidden="true" />
                        <span>{stoppingRun ? "Đang dừng…" : "Dừng"}</span>
                      </button>
                    </div>
                  </div>
                </article>
              )}

              {showAutoPaused && (
                <article className="local-p1-auto-tile">
                  <div className={`local-p1-auto-frame ${isActiveTileVertical ? "is-vertical" : "is-landscape"}`}>
                    <Wave3DCanvas paused theme={theme} className="local-p1-auto-wave is-dim" />
                    <div className="local-p1-auto-state-overlay" role="status" aria-live="polite">
                      <p>{session.pkbVersion ? "Đã có dữ liệu sản phẩm. Tiếp tục dựng video ngay?" : "Phiên đã tạm dừng."}</p>
                      <div className="local-p1-auto-frame-actions">
                        <button
                          type="button"
                          className="primary-button local-p1-auto-mini-btn"
                          disabled={busy || !validAutoUrl}
                          onClick={() => void runAutomationPipeline({
                            targetUrl: normalizeSource(url),
                            targetTemplate: template,
                            targetRatio: effectiveAutoUiRatio,
                            targetResolution: resolution,
                            targetDuration: requestedDuration,
                            targetVoice: voice,
                            targetGoal: videoGoal,
                            targetAudience: audience,
                            targetOwnerContext: ownerContext,
                          })}
                        >
                          Tiếp tục
                        </button>
                        <button type="button" className="secondary-button local-p1-auto-mini-btn" onClick={openManualStudio} disabled={busy}>
                          Thủ công
                        </button>
                      </div>
                    </div>
                  </div>
                </article>
              )}

              {showAutoError && (
                <article className="local-p1-auto-tile">
                  <div className={`local-p1-auto-frame ${isActiveTileVertical ? "is-vertical" : "is-landscape"}`}>
                    <div className="local-p1-auto-state-overlay is-error" role="alert">
                      <strong>Chưa thể tạo video</strong>
                      <p>{error || "Video chưa đạt kiểm tra đầu ra."}</p>
                      <div className="local-p1-auto-frame-actions">
                        <button
                          type="button"
                          className="primary-button local-p1-auto-mini-btn"
                          disabled={busy || !validAutoUrl}
                          onClick={() => void runAutomationPipeline({
                            targetUrl: normalizeSource(url),
                            targetTemplate: template,
                            targetRatio: effectiveAutoUiRatio,
                            targetResolution: resolution,
                            targetDuration: requestedDuration,
                            targetVoice: voice,
                            targetGoal: videoGoal,
                            targetAudience: audience,
                            targetOwnerContext: ownerContext,
                          })}
                        >
                          Thử lại
                        </button>
                        <button type="button" className="secondary-button local-p1-auto-mini-btn" onClick={openManualStudio} disabled={busy}>
                          Thủ công
                        </button>
                      </div>
                    </div>
                  </div>
                </article>
              )}
            </div>
          </section>
        </div>
      </div>

      <div className="chat-dock">
        <TemplatePickerTray open={pickerOpen} value={template} options={renderCatalog.templates}
          onSelect={handleAutoTemplateChange} onClose={() => setPickerOpen(false)} />
        <form onSubmit={submitAutoChat} className="chat-composer local-p1-quick-intake" aria-label="Tạo video tự động">
          <fieldset disabled={autoRunning || busy}>
            <div className="composer-top-strip">
              <label className="composer-strip-control">
                <span>Khung hình</span>
                <select
                  aria-label="Tỷ lệ khung hình"
                  value={effectiveAutoUiRatio}
                  disabled={Boolean(autoCap.lockedRatio)}
                  onChange={event => setRatio(event.target.value)}
                >
                  {p1AspectRatios.map(item => (
                    <option key={item} value={item}>
                      {autoCap.lockedRatio === item ? `${item} (cố định)` : item}
                    </option>
                  ))}
                </select>
              </label>

              {autoCap.usesTtsVoice ? <AudioConfigPopover
                voice={voice}
                onVoiceChange={setVoice}
                supportsMusicSfxToggle={Boolean(autoCap.audioModeToggle)}
                audioMode={kineticAudioMode}
                onAudioModeChange={setKineticAudioMode}
                sfxSource={sfxSource}
                onSfxSourceChange={setSfxSource}
                t={t}
              /> : template !== "music-mv" && (
                <label className="composer-strip-control">
                  <span>{t("Nguồn SFX", "SFX source")}</span>
                  <select value={sfxSource} onChange={event => setSfxSource(event.target.value as SfxSourceMode)}>
                    <option value="elevenlabs-fresh">ElevenLabs</option>
                    <option value="default">{t("Mặc định", "Default")}</option>
                  </select>
                </label>
              )}

              {contentMode(template) !== undefined && (
                <label className="composer-strip-control">
                  <span>{t("Nội dung video", "Video content")}</span>
                  <select value={contentMode(template) ? "demo" : "ad"} onChange={event => {
                    const include = event.target.value === "demo";
                    setProductDemo(current => ({ ...current, [template]: include }));
                  }}>
                    <option value="demo">{t("Có thao tác sản phẩm", "With product demo")}</option>
                    <option value="ad">{t("Thuần quảng cáo", "Pure ad")}</option>
                  </select>
                </label>
              )}
              {autoCap.supportsLanguage && (
                <label className="composer-strip-control">
                  <span>Ngôn ngữ</span>
                  <select
                    aria-label="Ngôn ngữ kịch bản"
                    value={template === "swiss-lab" ? swissLanguage : template === "stomp-typo" ? stompLanguage : outputLanguage}
                    onChange={event => {
                      const nextLang = event.target.value as SwissLanguage;
                      if (template === "swiss-lab") setSwissLanguage(nextLang);
                      else if (template === "stomp-typo") setStompLanguage(nextLang);
                      else setOutputLanguage(nextLang);
                    }}
                  >
                    <option value="en">English (chuẩn gốc)</option>
                    <option value="vi">Tiếng Việt</option>
                  </select>
                </label>
              )}

              <span className="composer-strip-cost local-p1-auto-dock-state" aria-live="polite" title={`Chi phí dự kiến: ${autoTokenCost.toLocaleString("vi-VN")} token`}>
                {autoTokenCost.toLocaleString("vi-VN")} <span>token</span>
              </span>
            </div>

            <div className="composer-input-surface">
              <div className="chat-input-area">
                <label className="sr-only" htmlFor="auto-source-url">Link sản phẩm</label>
                <input
                  id="auto-source-url"
                  type="text"
                  inputMode="url"
                  value={url}
                  onChange={event => setUrl(event.target.value)}
                  placeholder="Dán link sản phẩm để AI tự động tạo video…"
                  required
                />
                <label className="sr-only" htmlFor="auto-note">Ghi chú thêm cho AI</label>
                <input
                  id="auto-note"
                  type="text"
                  className="local-p1-auto-note-input"
                  value={ownerContext}
                  maxLength={500}
                  onChange={event => setOwnerContext(event.target.value)}
                  placeholder="Ghi chú thêm cho AI (tùy chọn): điểm nhấn, phong cách, khán giả…"
                />
              </div>

              <div className="compact-composer-actions">
                <div className="attachment-action">
                  <button type="button" className="composer-custom-button" onClick={openManualStudio} disabled={autoRunning}>
                    Chỉnh thủ công ↗
                  </button>
                </div>
                <div className="compact-build-controls">
                  <span className="composer-auto-badge">Automation</span>
                  <button
                    type="submit"
                    className="compact-send-button"
                    aria-label={autoRunning ? "Đang tạo video" : `Tự động tạo video (${autoTokenCost.toLocaleString("vi-VN")} token)`}
                    title={`Tự động tạo video · ${autoTokenCost.toLocaleString("vi-VN")} token`}
                    disabled={autoRunning || busy || !validAutoUrl || insufficientAutoTokens || accountPaused}
                  >
                    {autoRunning ? <span className="local-p1-spinner" aria-hidden="true" /> : <Zap size={13} fill="currentColor" aria-hidden="true" />}
                    <span>{autoRunning ? "Đang tạo…" : "Tự động"}</span>
                  </button>
                </div>
              </div>
            </div>

            <div className="composer-bottom-strip">
              <TemplatePickerTrigger templateName={TEMPLATE_CATALOG.find(item => item.id === template)?.name ?? template}
                open={pickerOpen} onClick={() => setPickerOpen(open => !open)} />
              <label className="composer-strip-control">
                <span>Thời gian</span>
                <select aria-label="Thời gian" value={effectiveAutoDuration} onChange={event => handleAutoDurationChange(Number(event.target.value))}>
                  {autoCap.durationOptions.map(opt => (
                    <option key={opt.seconds} value={opt.seconds}>{opt.labelVi}</option>
                  ))}
                </select>
              </label>
              <label className="composer-strip-control">
                <span>Chất lượng</span>
                <select aria-label="Chất lượng" value={resolution} onChange={event => setResolution(event.target.value)}>
                  <option value="1080p">1080p</option>
                  <option value="720p">720p</option>
                </select>
              </label>
            </div>
          </fieldset>
        </form>
        {insufficientAutoTokens && studioUser && (
          <p role="alert" className="studio-error">
            Không đủ token (cần {autoTokenCost.toLocaleString("vi-VN")} token, hiện còn {studioUser.tokens.toLocaleString("vi-VN")} token).
          </p>
        )}
        {accountPaused && (
          <p role="alert" className="studio-error">
            Tài khoản đang tạm dừng, không thể tạo video.
          </p>
        )}
      </div>
    </div>;
  }

  return <div className="local-p1">
    {session.productId && stage !== "intake" && (
      <div className="local-p1-topbar">
        <button
          type="button"
          className="secondary-button local-p1-icon-btn local-p1-reload-btn"
          onClick={() => void resume()}
          disabled={busy}
          title={`Đồng bộ phiên ${session.productId.slice(0, 8)}`}
        >
          <RotateCcw size={13} strokeWidth={2} aria-hidden="true" />
          Tải lại trạng thái
        </button>
      </div>
    )}

    <ManualStepper stage={stage} />
    {renderCatalog.error && <p role="alert" className="studio-error">{renderCatalog.error}</p>}

    {status && <p className="local-p1-status" role="status" aria-live="polite">{busy && <span className="local-p1-spinner" aria-hidden="true" />} {status}</p>}
    {error && <div className="local-p1-error" role="alert">
      <strong>Chưa thể tiếp tục</strong><p>{error}</p>
      <div className="local-p1-error-actions">
        {workflowMode === "automation" && url.trim() && stage !== "done" && (
          <button
            type="button"
            className="secondary-button"
            onClick={() => void runAutomationPipeline({
              targetUrl: url,
              targetTemplate: template,
              targetRatio: ratio,
              targetResolution: resolution,
              targetDuration: requestedDuration,
              targetVoice: voice,
              targetGoal: videoGoal,
              targetAudience: audience,
              targetOwnerContext: ownerContext,
            })}
            disabled={busy}
          >
            Thử chạy Automation lại
          </button>
        )}
        {stage === "production" && session.videoJobId && error.includes("icon Lucide") && <button type="button" className="secondary-button" onClick={retryProduction} disabled={busy}>Thử dựng lại video</button>}
        {stage === "production" && session.scriptRevision && <button type="button" className="secondary-button" onClick={() => void returnToScript()} disabled={busy}>Quay lại sửa kịch bản</button>}
      </div>
    </div>}

    {stage === "intake" && <section className="local-p1-card local-p1-intake-card">
      <div className="local-p1-card-title">
        <span aria-hidden="true">1</span>
        <div>
          <h2 ref={stepHeadingRef} tabIndex={-1}>Cấu hình thu thập sản phẩm</h2>
          <p>Xác nhận quyền truy cập và định hướng nội dung để AI tạo kịch bản chính xác nhất.</p>
        </div>
      </div>
      <form className="local-p1-form" onSubmit={start}>
        {entryUrl ? (
          <div className="local-p1-url-banner">
            <span className="local-p1-url-icon" aria-hidden="true"><Globe size={15} strokeWidth={2} /></span>
            <strong className="local-p1-url-value">{url}</strong>
            <div className="local-p1-meta-chips">
              <span>{selectedTemplateName}</span>
              <span>{templateCapability(template).lockedRatio ?? ratio}</span>
              <span>~{requestedDuration}s</span>
              <span>
                {!templateCapability(template).usesTtsVoice
                  ? (templateCapability(template).audioBadge || "Chỉ nhạc + SFX")
                  : templateCapability(template).audioModeToggle && kineticAudioMode === "music-sfx"
                    ? "Nhạc + SFX"
                    : selectedVoiceName}
              </span>
            </div>
          </div>
        ) : (
          <label className="local-p1-field">
            <span>Link website sản phẩm <b aria-hidden="true">*</b></span>
            <input
              type="url"
              name="website_url"
              required
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              enterKeyHint="next"
              value={url}
              onChange={event => setUrl(event.target.value)}
              placeholder="https://san-pham-cua-ban.com"
            />
          </label>
        )}

        <fieldset className="local-p1-discovery-modes">
          <legend>Quyền truy cập website</legend>
          <button type="button" className={discoveryMode === "public" ? "active" : ""} aria-pressed={discoveryMode === "public"} onClick={() => { setDiscoveryMode("public"); setManualLogin(false); }}>
            <span className="local-p1-mode-ico" aria-hidden="true"><Globe size={15} strokeWidth={2} /></span>
            <div className="local-p1-mode-copy">
              <strong>Website công khai</strong>
              <span>Tự động đọc nội dung và chụp màn hình các trang công khai.</span>
            </div>
            <i className="local-p1-radio-dot" aria-hidden="true" />
          </button>
          <button type="button" className={discoveryMode === "authenticated" ? "active" : ""} aria-pressed={discoveryMode === "authenticated"} onClick={() => { setDiscoveryMode("authenticated"); setManualLogin(true); }}>
            <span className="local-p1-mode-ico" aria-hidden="true"><Lock size={15} strokeWidth={2} /></span>
            <div className="local-p1-mode-copy">
              <strong>Cần đăng nhập</strong>
              <span>Mở trình duyệt để bạn tự đăng nhập/OTP trước khi thu thập.</span>
            </div>
            <i className="local-p1-radio-dot" aria-hidden="true" />
          </button>
        </fieldset>

        <fieldset className="local-p1-discovery-modes">
          <legend>Chế độ cào dữ liệu đầu vào (Research 2 lần)</legend>
          <button type="button" className={enableResearch ? "active" : ""} aria-pressed={enableResearch} onClick={() => setEnableResearch(true)}>
            <span className="local-p1-mode-ico" aria-hidden="true"><Layers size={15} strokeWidth={2} /></span>
            <div className="local-p1-mode-copy">
              <strong>Cào 2 lần: Máy + AI Research (Khuyên dùng)</strong>
              <span>Lần 1 cào trực tiếp từ máy (ưu tiên giữ nguyên) + Lần 2 Research web & trang phụ bổ sung phần thiếu.</span>
            </div>
            <i className="local-p1-radio-dot" aria-hidden="true" />
          </button>
          <button type="button" className={!enableResearch ? "active" : ""} aria-pressed={!enableResearch} onClick={() => setEnableResearch(false)}>
            <span className="local-p1-mode-ico" aria-hidden="true"><Globe size={15} strokeWidth={2} /></span>
            <div className="local-p1-mode-copy">
              <strong>Cào 1 lần (Chỉ trực tiếp từ máy)</strong>
              <span>Chỉ lấy dữ liệu Crawl4AI trực tiếp trên website, không chạy lượt Research bổ sung.</span>
            </div>
            <i className="local-p1-radio-dot" aria-hidden="true" />
          </button>
        </fieldset>

        {enableResearch && (
          <div className="local-p1-research-intake">
            <div className="local-p1-grid">
              <label className="local-p1-field">
                <span>Trọng tâm Research thêm <small>(tùy chọn)</small></span>
                <input
                  name="research_focus"
                  maxLength={1000}
                  value={researchFocus}
                  onChange={event => setResearchFocus(event.target.value)}
                  placeholder="VD: so sánh gói giá, điểm mạnh nổi bật, hạn chế, đối tượng dùng…"
                />
              </label>
              <label className="local-p1-field">
                <span>Link tham khảo bổ sung <small>(tùy chọn, tối đa 5 URL, cách nhau bằng xuống dòng)</small></span>
                <textarea
                  name="research_urls"
                  rows={2}
                  value={researchUrlsText}
                  onChange={event => setResearchUrlsText(event.target.value)}
                  placeholder={"https://docs.sanpham.com/pricing\nhttps://www.producthunt.com/posts/..."}
                />
              </label>
            </div>
            <p className="local-p1-research-rule">
              <Check size={13} strokeWidth={2.4} aria-hidden="true" />
              <span>Quy tắc hợp nhất: dữ liệu <strong>cào trực tiếp từ máy (Lần 1)</strong> luôn được ưu tiên tuyệt đối; Research (Lần 2) chỉ bổ sung thông tin còn thiếu và không bao giờ ghi đè giá/mô tả trực tiếp.</span>
            </p>
          </div>
        )}

        <div className="local-p1-grid">
          <label className="local-p1-field">
            <span>Mục tiêu video</span>
            <select name="video_goal" value={videoGoal} onChange={event => setVideoGoal(event.target.value)}>
              <option value="brand">Nhận diện thương hiệu</option>
              <option value="sales">Thúc đẩy mua hàng</option>
              <option value="traffic">Đưa người xem về website</option>
              <option value="education">Giải thích sản phẩm</option>
              <option value="follow">Tăng theo dõi</option>
            </select>
          </label>
          <label className="local-p1-field">
            <span>Khán giả hướng tới <small>(tùy chọn)</small></span>
            <input name="audience" value={audience} maxLength={500} onChange={event => setAudience(event.target.value)} placeholder="VD: chủ shop online, sinh viên, nhân viên văn phòng…" />
          </label>
        </div>

        <label className="local-p1-field">
          <span>Ghi chú thêm cho AI <small>(tùy chọn)</small></span>
          <textarea name="owner_context" rows={2} maxLength={4000} value={ownerContext} onChange={event => setOwnerContext(event.target.value)} placeholder="Tính năng muốn nhấn mạnh, điểm khác biệt hoặc giọng điệu mong muốn…" />
        </label>

        {discoveryMode === "authenticated" && (
          <p className="local-p1-hint-box">Mật khẩu và OTP được bạn tự nhập trực tiếp trên website thật, không lưu trong Reviewlab.</p>
        )}

        <div className="local-p1-footer-bar">
          <details className="local-p1-disclosure local-p1-disclosure-inline">
            <summary>Chi tiết an toàn & cấu hình mặc định</summary>
            <p>Cấu hình khởi tạo: <strong>{selectedTemplateName}</strong> · {ratio} · ~{requestedDuration}s · {selectedVoiceName} (có thể đổi tự do ở bước Giao diện). AI chỉ đọc trang công khai và không thực hiện hành động thay đổi dữ liệu.</p>
          </details>
          <button type="submit" className="primary-button local-p1-cta-btn" enterKeyHint="next" disabled={busy}>
            {workflowMode === "automation" && discoveryMode === "public" ? (
              <>
                <Zap size={14} strokeWidth={2.2} aria-hidden="true" />
                Chạy tự động ra video
              </>
            ) : (
              <>
                Bắt đầu phân tích
                <ArrowRight size={14} strokeWidth={2.2} aria-hidden="true" />
              </>
            )}
          </button>
        </div>
      </form>
    </section>}

    {!autoRunning && stage === "crawl" && session.loginRequired && <section className="local-p1-card">
      <div className="local-p1-card-title">
        <span aria-hidden="true">2</span>
        <div>
          <h2 ref={stepHeadingRef} tabIndex={-1}>Đăng nhập website sản phẩm</h2>
          <p>Bạn tự đăng nhập trực tiếp trên website thật; thông tin đăng nhập không được lưu lại.</p>
        </div>
      </div>
      <div className="local-p1-url-banner">
        <span className="local-p1-url-tag">Trang đăng nhập</span>
        <strong className="local-p1-url-value">{session.loginUrl}</strong>
      </div>
      <ol className="local-p1-checklist">
        <li>Bấm <strong>Mở cửa sổ đăng nhập</strong> và đăng nhập trực tiếp vào website.</li>
        <li>Hoàn tất OTP hoặc xác minh nếu trang yêu cầu.</li>
        <li>Quay lại đây và bấm <strong>Tôi đã đăng nhập xong</strong> để tiếp tục.</li>
      </ol>
      <div className="local-p1-actions">
        <button type="button" className="secondary-button" onClick={openLogin} disabled={busy}>Mở cửa sổ đăng nhập</button>
        <button type="button" className="primary-button" onClick={finishLogin} disabled={busy}>Tôi đã đăng nhập xong →</button>
      </div>
    </section>}

    {!autoRunning && stage === "crawl" && !session.loginRequired && <section className="local-p1-card local-p1-wait">
      <div className="local-p1-card-title">
        <span aria-hidden="true">2</span>
        <div>
          <h2 ref={stepHeadingRef} tabIndex={-1}>Đang thu thập thông tin sản phẩm…</h2>
          <p>Hệ thống đang đọc nội dung website, trích xuất điểm nổi bật và chụp ảnh giao diện thực tế.</p>
        </div>
      </div>
      <div className="local-p1-pipeline">
        {enableResearch ? (
          <>
            <span>1. Cào trực tiếp (Ưu tiên)</span><i>→</i><span>2. AI Research bổ sung</span><i>→</i><span>Gộp PKB hoàn chỉnh</span><i>→</i><span>Chụp ảnh & clip</span><i>→</i><span>Sẵn sàng duyệt</span>
          </>
        ) : (
          <>
            <span>Đọc website</span><i>→</i><span>Tóm tắt tính năng</span><i>→</i><span>Chụp ảnh & clip</span><i>→</i><span>Sẵn sàng duyệt</span>
          </>
        )}
      </div>
      <div className="local-p1-actions">
        <button
          type="button"
          className="local-p1-stop-btn"
          onClick={() => void stopActiveRun()}
          disabled={stoppingRun}
        >
          <Square size={10} fill="currentColor" aria-hidden="true" />
          <span>{stoppingRun ? "Đang dừng…" : "Dừng thu thập"}</span>
        </button>
      </div>
    </section>}

    {!autoRunning && stage === "pkb" && pkb && <section className="local-p1-card">
      <div className="local-p1-card-title">
        <span aria-hidden="true">3</span>
        <div>
          <h2 ref={stepHeadingRef} tabIndex={-1}>Kiểm tra thông tin sản phẩm</h2>
          <p>Kiểm tra nhanh tên, mô tả và hình ảnh trước khi AI viết kịch bản (bản v{session.pkbVersion}).</p>
        </div>
      </div>

      <div className="local-p1-grid">
        <label className="local-p1-field">
          <span>Tên sản phẩm</span>
          <input value={name} onChange={event => setName(event.target.value)} />
        </label>
        <label className="local-p1-field wide">
          <span>{descriptionSuggested ? "Mô tả gợi ý bởi AI (bạn có thể chỉnh lại)" : "Mô tả sản phẩm"}</span>
          <textarea rows={3} value={description} onChange={event => { setDescription(event.target.value); setDescriptionSuggested(true); }} />
          {descriptionSuggested && <small className="local-p1-field-note">Gợi ý tổng hợp từ nội dung website — hãy sửa nhanh nếu muốn sát ý hơn.</small>}
        </label>
      </div>

      <div className="local-p1-research-panel">
        <div className="local-p1-research-head">
          <div>
            <strong><Search size={14} strokeWidth={2.2} aria-hidden="true" /> Nghiên cứu 2 lần (Ưu tiên dữ liệu cào trực tiếp từ máy)</strong>
            <p>Dữ liệu cào trực tiếp từ website luôn được giữ làm gốc; Research Lần 2 chỉ lấp đầy phần thiếu (tính năng, bảng giá phụ, USP, use case, khán giả).</p>
          </div>
          <div className="local-p1-research-badges">
            <span className="local-p1-origin-badge direct">Trực tiếp từ máy: {directSourceCount} nguồn</span>
            <span className="local-p1-origin-badge research">AI Research: {researchSourceCount} nguồn</span>
          </div>
        </div>
        {researchReport && Number(researchReport.total_added_items || 0) > 0 && (
          <p className="local-p1-research-summary">
            Đã bổ sung thêm <strong>{Number(researchReport.total_added_items)}</strong> dữ kiện mới từ Research (tính năng +{Number(record(researchReport.added_counts).features || 0)}, gói giá +{Number(record(researchReport.added_counts).plans || 0)}, use case +{Number(record(researchReport.added_counts).use_cases || 0)}, USP +{Number(record(researchReport.added_counts).usp || 0)}, khán giả +{Number(record(researchReport.added_counts).audiences || 0)}) và bảo toàn 100% dữ liệu trực tiếp từ máy.
          </p>
        )}
        <div className="local-p1-grid">
          <label className="local-p1-field">
            <span>Trọng tâm Research bổ sung <small>(tùy chọn)</small></span>
            <input
              value={researchFocus}
              maxLength={1000}
              onChange={event => setResearchFocus(event.target.value)}
              placeholder="VD: ưu nhược điểm, trường hợp sử dụng thực tế, gói doanh nghiệp…"
            />
          </label>
          <label className="local-p1-field">
            <span>Thêm URL nguồn Research <small>(tùy chọn, tối đa 5 link)</small></span>
            <input
              value={researchUrlsText}
              onChange={event => setResearchUrlsText(event.target.value)}
              placeholder="https://docs.example.com/features, https://..."
            />
          </label>
        </div>
        <div className="local-p1-research-actions">
          <button type="button" className="secondary-button" onClick={runPkbResearch} disabled={busy || researchLoading}>
            <Search size={14} strokeWidth={2.1} aria-hidden="true" />
            {researchLoading ? "Đang chạy Research lần 2…" : researchSourceCount > 0 ? "Chạy Research bổ sung thêm" : "Chạy Research lần 2 (bổ sung & giữ dữ liệu máy)"}
          </button>
        </div>
      </div>

      <h3 className="local-p1-section-title">Tính năng nổi bật ({features.length})</h3>
      <div className="local-p1-facts">
        {features.length ? features.map((feature, index) => {
          const fromResearch = isResearchOrigin(feature);
          return (
            <article key={text(feature.id, String(index))}>
              <div className="local-p1-fact-head">
                <strong>{text(feature.name, "Tính năng")}</strong>
                <span className={`local-p1-origin-pill ${fromResearch ? "research" : "direct"}`}>
                  {fromResearch ? "Research bổ sung" : "Trực tiếp từ máy"}
                </span>
              </div>
              <p>{text(feature.description, "Chưa có mô tả chi tiết.")}</p>
              {text(feature.evidence) && <small>“{text(feature.evidence)}”</small>}
            </article>
          );
        }) : <p className="local-p1-muted">Chưa trích xuất được danh sách tính năng riêng — AI sẽ bám theo mô tả ở trên.</p>}
      </div>

      {!!pricingPlans.length && <>
        <h3 className="local-p1-section-title">Bảng giá & gói dịch vụ ({pricingPlans.length})</h3>
        <div className="local-p1-facts">
          {pricingPlans.map((plan, index) => {
            const fromResearch = isResearchOrigin(plan);
            return (
              <article key={`${text(plan.name, "plan")}-${index}`}>
                <div className="local-p1-fact-head">
                  <strong>{text(plan.name, "Gói")} — {text(plan.price_text, "Liên hệ")}</strong>
                  <span className={`local-p1-origin-pill ${fromResearch ? "research" : "direct"}`}>
                    {fromResearch ? "Research bổ sung" : "Trực tiếp từ máy"}
                  </span>
                </div>
                {text(plan.evidence) && <small>“{text(plan.evidence)}”</small>}
              </article>
            );
          })}
        </div>
      </>}

      {(useCases.length > 0 || usps.length > 0 || audiencesList.length > 0) && <>
        <h3 className="local-p1-section-title">Use cases, USP & Khán giả ({useCases.length + usps.length + audiencesList.length})</h3>
        <div className="local-p1-facts">
          {useCases.map((item, index) => {
            const fromResearch = isResearchOrigin(item);
            return (
              <article key={`uc-${index}`}>
                <div className="local-p1-fact-head">
                  <strong>Use case: {text(item.title)}</strong>
                  <span className={`local-p1-origin-pill ${fromResearch ? "research" : "direct"}`}>
                    {fromResearch ? "Research bổ sung" : "Trực tiếp từ máy"}
                  </span>
                </div>
                {text(item.evidence) && <small>“{text(item.evidence)}”</small>}
              </article>
            );
          })}
          {usps.map((item, index) => {
            const fromResearch = isResearchOrigin(item);
            return (
              <article key={`usp-${index}`}>
                <div className="local-p1-fact-head">
                  <strong>USP: {text(item.text)}</strong>
                  <span className={`local-p1-origin-pill ${fromResearch ? "research" : "direct"}`}>
                    {fromResearch ? "Research bổ sung" : "Trực tiếp từ máy"}
                  </span>
                </div>
                {text(item.evidence) && <small>“{text(item.evidence)}”</small>}
              </article>
            );
          })}
          {audiencesList.map((item, index) => {
            const fromResearch = isResearchOrigin(item);
            return (
              <article key={`aud-${index}`}>
                <div className="local-p1-fact-head">
                  <strong>Khán giả: {text(item.segment)}</strong>
                  <span className={`local-p1-origin-pill ${fromResearch ? "research" : "direct"}`}>
                    {fromResearch ? "Research bổ sung" : "Trực tiếp từ máy"}
                  </span>
                </div>
                {text(item.jtbd) && <p>{text(item.jtbd)}</p>}
                {text(item.evidence) && <small>“{text(item.evidence)}”</small>}
              </article>
            );
          })}
        </div>
      </>}

      {!!assets.length && session.crawlJobId && <>
        <h3 className="local-p1-section-title">Ảnh & clip thu được ({assets.length})</h3>
        <div className="local-p1-media-review">
          {assets.map((asset, index) => (
            <figure key={text(asset.asset_id, String(index))}>
              {isVideoAsset(asset) ? <video controls muted playsInline preload="metadata" src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${index}`)} /> : (<img width={1280} height={720} src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${index}`)} alt={`Tư liệu sản phẩm ${index + 1}`} />)}
              <figcaption>{text(asset.label) || (isVideoAsset(asset) ? "Clip thao tác" : "Ảnh giao diện")} · {text(asset.asset_id)}</figcaption>
            </figure>
          ))}
        </div>
      </>}

      <details className="local-p1-disclosure">
        <summary>Xem {sources.length} trang đã đọc & ghi chú an toàn</summary>
        <div className="local-p1-discovery-map">
          {sources.length ? sources.map((source, index) => {
            const isRes = text(source.page_type).startsWith("research");
            return (
              <article key={text(source.id, String(index))}>
                <span>{String(index + 1).padStart(2, "0")}</span>
                <div>
                  <strong>{text(source.page_type, "Trang sản phẩm").replaceAll("_", " ")}</strong>
                  <a href={text(source.url)} target="_blank" rel="noreferrer">{text(source.url)}</a>
                </div>
                <i className={isRes ? "local-p1-src-research" : "local-p1-src-direct"}>
                  {isRes ? "Research bổ sung" : "Trực tiếp từ máy"}
                </i>
              </article>
            );
          }) : <p>Chưa có trang nào được lập bản đồ.</p>}
        </div>
        <p className="local-p1-disclosure-note">Trình duyệt tự động chỉ đọc nội dung và cuộn trang — không bấm thanh toán, đăng xuất hay gửi biểu mẫu.</p>
      </details>

      <div className="local-p1-actions">
        <button type="button" className="primary-button" onClick={approvePkb} disabled={busy || !name.trim() || !description.trim()}>Xác nhận & viết kịch bản →</button>
      </div>
    </section>}

    {!autoRunning && stage === "script" && script && <section className="local-p1-card">
      <div className="local-p1-card-title">
        <span aria-hidden="true">4</span>
        <div>
          <h2 ref={stepHeadingRef} tabIndex={-1}>Duyệt kịch bản video</h2>
          <p>Đọc nhanh nội dung từng cảnh (bản #{session.scriptRevision} · ~{scriptNarrationWords} từ). Bạn có thể yêu cầu AI sửa hoặc duyệt ngay.</p>
        </div>
      </div>

      <div className="local-p1-concept">
        <span>Ý TƯỞNG CHÍNH</span>
        <h3>{text(record(scriptContent.concept).title, "Chưa đặt tiêu đề")}</h3>
        <p>{text(record(scriptContent.concept).angle)}</p>
        {text(record(scriptContent.hook).text) && <blockquote>“{text(record(scriptContent.hook).text)}”</blockquote>}
      </div>

      <div className="local-p1-scenes">
        {scenes.map((scene, index) => (
          <article key={text(scene.scene_id, String(index))}>
            <div className="local-p1-scene-head">
              <b>Cảnh {index + 1}</b>
              <span className="local-p1-role-chip">{defaultBadgeForRole(text(scene.role))}</span>
            </div>
            <p>{list(scene.narration_segments).map(segment => text(segment.text)).join(" ")}</p>
            <div className="local-p1-scene-foot">
              <small>Hình ảnh: {(() => { const aid = text(record(scene.visual_plan).asset_id); if (!aid) return "Thẻ chữ / CTA"; const matched = assets.find(a => text(a.asset_id) === aid); const lbl = matched ? text(matched.label) : ""; return lbl ? `${lbl} (${aid})` : aid; })()}</small>
              {!!list(scene.claims).length && (
                <details>
                  <summary>{list(scene.claims).length} thông tin dẫn nguồn</summary>
                  {list(scene.claims).map((claim, claimIndex) => (
                    <div key={claimIndex} className="local-p1-claim-item">
                      <span>{text(claim.text)}</span>
                      {list(claim.fact_refs).map((ref, refIndex) => <code key={refIndex}>{text(ref.field_path)} · {text(ref.source_id, "từ chủ sở hữu")}</code>)}
                    </div>
                  ))}
                </details>
              )}
            </div>
          </article>
        ))}
      </div>

      <label className="local-p1-field">
        <span>{t("Ngôn ngữ kịch bản mới", "Language for a new revision")}</span>
        <select value={outputLanguage} onChange={event => setOutputLanguage(event.target.value as UiLanguage)}>
          {UI_LANGUAGES.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
      </label>
      <div className="local-p1-revise-box">
        <label className="local-p1-field">
          <span>Muốn AI viết lại? <small>(không bắt buộc)</small></span>
          <textarea rows={2} maxLength={1500} value={feedback} onChange={event => { setFeedback(event.target.value); save({ revisionFeedback: event.target.value || undefined }); }} placeholder="VD: Mở đầu cuốn hút hơn, rút gọn còn 35 giây, giọng gần gũi hơn…" />
        </label>
        <div className="local-p1-revise-actions">
          <button type="button" className="text-button" onClick={fillDurationFeedback} disabled={busy}>+ Rút gọn dưới 60 giây</button>
          <button type="button" className="secondary-button" onClick={reviseScript} disabled={busy || !feedback.trim()}>Viết lại bản mới</button>
        </div>
      </div>

      <div className="local-p1-actions">
        <button type="button" className="primary-button" onClick={approveScript} disabled={busy}>Duyệt kịch bản & chọn giao diện →</button>
      </div>
    </section>}

    {!autoRunning && stage === "production" && !session.videoJobId && <section className="local-p1-card local-p1-studio-card">
      <div className="local-p1-card-title">
        <span aria-hidden="true">5</span>
        <div>
          <h2 ref={stepHeadingRef} tabIndex={-1}>Chọn giao diện & dựng video</h2>
          <p>Chọn mẫu video, chỉnh bảng màu rồi xem trước trực tiếp ở khung bên phải trước khi xuất MP4.</p>
        </div>
      </div>

      <div className="local-p1-studio-split">
        <div className="local-p1-studio-controls">
          <div className="local-p1-control-block">
            <h3 className="local-p1-section-title">1. Mẫu giao diện</h3>
            {session.productId && session.pkbVersion && <button type="button" className="secondary-button" disabled={creativeSuggestBusy} onClick={async()=>{
              setCreativeSuggestBusy(true);
              try { const result = await post<{source:string;recommendations:{id:string;reason:string}[]}>(`products/${session.productId}/template-recommendations`,{pkb_version:session.pkbVersion}); setCreativeSuggestions(result.recommendations); setCreativeSuggestionSource(result.source); }
              catch (cause) { setError(message(cause)); } finally { setCreativeSuggestBusy(false); }
            }}><Sparkles size={14} /> {creativeSuggestBusy ? "Đang gợi ý…" : "Gợi ý mẫu phù hợp"}</button>}
            {creativeSuggestionSource && <p className="local-p1-help">{creativeSuggestionSource === "ai" ? "AI gợi ý dựa trên thông tin sản phẩm." : "Gợi ý theo quy tắc vì AI chưa phản hồi."}</p>}
            {templateCapability(template).audioModeToggle && template !== "kinetic-promo" && !isEditorialTemplate(template) &&
              <AudioConfigPopover voice={voice} onVoiceChange={value => changeVideoPreference({ voice: value })}
                supportsMusicSfxToggle audioMode={kineticAudioMode} onAudioModeChange={setKineticAudioMode}
                sfxSource={sfxSource} onSfxSourceChange={setSfxSource} t={t} />}
            {creativeSpec && "required_inputs" in creativeSpec && <div className="creative-inputs">
              <p>Chọn tư liệu phản ánh đúng sản phẩm và xác nhận quan hệ giữa các ảnh.</p>
              {creativeSpec.required_inputs.map(key=><label key={key}>{key === "creative_prompt" ? "Prompt gốc" : key === "before_asset_id" ? "Ảnh trước" : key === "after_asset_id" ? "Ảnh sau" : "Ảnh kết quả"}
                {key === "creative_prompt" ? <textarea maxLength={240} value={creativeInputs[key]||""} onChange={e=>setCreativeInputs(v=>({...v,[key]:e.target.value}))}/> : <select value={creativeInputs[key]||""} onChange={e=>setCreativeInputs(v=>({...v,[key]:e.target.value}))}><option value="">Chọn ảnh đã thu thập</option>{assets.filter(a=>/\.(png|jpe?g|webp)$/i.test(text(a.path))).map(a=><option key={text(a.asset_id)} value={text(a.asset_id)}>{text(a.asset_id)}</option>)}</select>}
              </label>)}
            </div>}
            <TemplatePickerTrigger
              templateName={TEMPLATE_CATALOG.find(item => item.id === template)?.name ?? template}
              open={pickerOpen}
              onClick={() => setPickerOpen(open => !open)}
            />
            <TemplatePickerTray open={pickerOpen} value={template} options={renderCatalog.templates}
              variant="inline" onSelect={changeTemplate} onClose={() => setPickerOpen(false)} />
            {contentMode(template) !== undefined && (
              <label className="composer-strip-control">
                <span>{t("Nội dung video", "Video content")}</span>
                <select value={contentMode(template) ? "demo" : "ad"} onChange={event => {
                  const include = event.target.value === "demo";
                  setProductDemo(current => ({ ...current, [template]: include }));
                }}>
                  <option value="demo">{t("Có thao tác sản phẩm", "With product demo")}</option>
                  <option value="ad">{t("Thuần quảng cáo", "Pure ad")}</option>
                </select>
              </label>
            )}
            {isEditorialTemplate(template) && (
              <div className="creative-inputs">
                <label>{t("Thời lượng", "Duration")}
                  <select value={resolveTemplateDuration(template, requestedDuration)} onChange={event => setRequestedDuration(Number(event.target.value))}>
                    {templateCapability(template).durationOptions.map(item => <option key={item.seconds} value={item.seconds}>{t(item.labelVi, item.labelEn)}</option>)}
                  </select>
                </label>
                <label>{t("Ngôn ngữ", "Language")}
                  <select value={outputLanguage === "en" ? "en" : "vi"} onChange={event => setOutputLanguage(event.target.value as UiLanguage)}>
                    <option value="vi">Tiếng Việt</option>
                    <option value="en">English</option>
                  </select>
                </label>
                {template === "explainer-host" && <label>{t("Nhân vật dẫn", "Host")}
                  <select value={hostGender} onChange={event => setHostGender(event.target.value as typeof hostGender)}>
                    <option value="auto">{t("Tự động", "Automatic")}</option>
                    <option value="female">{t("Nữ", "Female")}</option>
                    <option value="male">{t("Nam", "Male")}</option>
                  </select>
                </label>}
                {template !== "explainer-host" && <label>{t("Bảng màu", "Palette")}
                  <select value={editorialPalettes[template] ?? "auto"} onChange={event => {
                    const palette = event.target.value;
                    setEditorialPalettes(current => ({ ...current, [template]: palette }));
                  }}>
                    <option value="auto">{t("Theo thương hiệu", "Brand colors")}</option>
                    {EDITORIAL_PALETTES[template].map(palette => <option key={palette} value={palette}>{palette.replaceAll("-", " ")}</option>)}
                  </select>
                </label>}
                <AudioConfigPopover voice={voice} onVoiceChange={setVoice}
                  supportsMusicSfxToggle audioMode={kineticAudioMode} onAudioModeChange={setKineticAudioMode}
                  sfxSource={sfxSource} onSfxSourceChange={setSfxSource} t={t} />
                <button type="button" className="secondary-button" disabled={busy || editorialBusy} onClick={() => void generateEditorialDraft()}>
                  {editorialBusy ? t("Đang tạo…", "Generating…") : t("Tạo kịch bản theo mẫu", "Generate template script")}
                </button>
                {editorialJson && <label>{t("Kịch bản từng cảnh (JSON)", "Scene script (JSON)")}
                  <textarea rows={10} spellCheck={false} value={editorialJson}
                    onChange={event => setEditorialDraft({ key: editorialKey, json: event.target.value })} />
                </label>}
              </div>
            )}
            <div className="local-p1-template-catalog">
              {renderCatalog.templates.map(item => (
                <button type="button" key={item.id} className={template === item.id ? "active" : ""} aria-pressed={template === item.id} onClick={() => changeTemplate(item.id)}>
                  <i>{item.badge}</i>
                  <strong>{item.name}</strong>
                  <span>{item.use}</span>
                  {creativeSuggestions.find(s=>s.id===item.id) && <span>✦ {creativeSuggestions.find(s=>s.id===item.id)?.reason}</span>}
                </button>
              ))}
            </div>
          </div>

          {templateCapability(template).usesGenericColors && (
          <div className="local-p1-control-block">
            <div className="local-p1-palette-head">
              <div>
                <h3 className="local-p1-section-title">2. Bảng màu & tiêu đề</h3>
                <p className="local-p1-help">
                  {designLoading
                    ? "AI đang đọc website để gợi ý màu sắc và tiêu đề đẹp hơn…"
                    : (designSummary || "Tùy chọn màu theo ý bạn hoặc để AI tự phối theo thương hiệu website.")}
                </p>
              </div>
              <button type="button" className="secondary-button local-p1-icon-btn" disabled={busy || designLoading} onClick={() => void runDesignSuggest(session.productId, session.scriptRevision, session.crawlJobId, template)}>
                <Sparkles size={13.5} strokeWidth={2} aria-hidden="true" />
                {designLoading ? "Đang gợi ý…" : "AI gợi ý màu & tiêu đề"}
              </button>
            </div>
            {!!detectedColors.length && (
              <div className="local-p1-detected-colors">
                <span>Màu từ website:</span>
                {detectedColors.map(hex => <button key={hex} type="button" title={`Dùng ${hex} làm màu nhấn`} onClick={() => applyColors(bgColor, hex, cardColor)}><i style={{ background: hex }} /><code>{hex}</code></button>)}
              </div>
            )}
            {!!designPalettes.length && (
              <div className="local-p1-palettes">
                {designPalettes.map(item => {
                  const active = bgColor.toUpperCase() === item.bg_color.toUpperCase() && accentColor.toUpperCase() === item.accent_color.toUpperCase();
                  return <button key={item.id} type="button" className={active ? "active" : ""} onClick={() => applyColors(item.bg_color, item.accent_color, item.card_color)}>
                    <span className="local-p1-swatches"><i style={{ background: item.bg_color }} /><i style={{ background: item.accent_color }} /><i style={{ background: item.card_color }} /></span>
                    <strong>{item.name}</strong>
                    <small>{item.reason}</small>
                  </button>;
                })}
              </div>
            )}
            <div className="local-p1-color-pickers">
              <label><span>Màu nền</span><div><input type="color" value={bgColor} onChange={event => applyColors(event.target.value.toUpperCase(), accentColor, cardColor)} /><code>{bgColor}</code></div></label>
              <label><span>Màu nhấn</span><div><input type="color" value={accentColor} onChange={event => applyColors(bgColor, event.target.value.toUpperCase(), cardColor)} /><code>{accentColor}</code></div></label>
              <label><span>Màu thẻ</span><div><input type="color" value={cardColor} onChange={event => applyColors(bgColor, accentColor, event.target.value.toUpperCase())} /><code>{cardColor}</code></div></label>
            </div>
          </div>
          )}

          {template === "modular-saas" ? (
            <>
              <div className="local-p1-control-block local-p1-kinetic-box">
                <div className="local-p1-palette-head">
                  <div>
                    <h3 className="local-p1-section-title">2. Kịch bản AI riêng cho Modular SaaS</h3>
                    <p className="local-p1-help">
                      Không dùng kịch bản giọng đọc chung ở Bước 4. AI viết mới bộ cảnh ngắn gọn theo nhịp nhạc từ dữ liệu PKB đã cào.
                    </p>
                  </div>
                  <button
                    type="button"
                    className="secondary-button local-p1-icon-btn"
                    disabled={busy || modularLoading}
                    onClick={() => void generateModularAiScript({ nextVariation: modularScenes.length > 0 })}
                  >
                    <Sparkles size={13.5} strokeWidth={2} aria-hidden="true" />
                    {modularLoading
                      ? "AI đang sáng tạo…"
                      : modularScenes.length > 0
                        ? `Đổi phiên bản khác (#${modularSeed + 1})`
                        : "AI tạo kịch bản mới"}
                  </button>
                </div>

                <div className="local-p1-ms-banner">
                  <strong>Chế độ chuyên biệt:</strong> Đã tự ẩn <em>Bảng màu 3 ô chung</em>, <em>Giọng đọc TTS</em>, <em>Phụ đề</em> và <em>Chuyển cảnh</em> (không áp dụng cho Modular SaaS).
                </div>

                <div>
                  <span className="local-p1-help">Góc kể chuyện</span>
                  <div className="local-p1-ms-pills">
                    {MODULAR_STORY_ANGLES.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${modularAngle === item.id ? "active" : ""}`}
                        disabled={modularLoading}
                        onClick={() => void generateModularAiScript({ angle: item.id, length: modularLength, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <span className="local-p1-help">Độ dài & số cảnh</span>
                  <div className="local-p1-ms-pills cols-3">
                    {MODULAR_FORMAT_LENGTHS.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${modularLength === item.id ? "active" : ""}`}
                        disabled={modularLoading}
                        onClick={() => void generateModularAiScript({ angle: modularAngle, length: item.id, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                {modularSummary && (
                  <p className="local-p1-ms-summary">
                    <strong>Phiên bản #{modularSeed} ({modularSource === "ai" ? "AI sinh từ PKB" : "PKB"}):</strong> {modularSummary}
                  </p>
                )}

                {!!modularScenes.length && (
                  <div className="local-p1-ms-scene-list">
                    {modularScenes.map((sc, idx) => {
                      const sum = readModularSceneSummary(sc);
                      const enabled = sc.enabled !== false;
                      return (
                        <div
                          key={sc.id}
                          className={`local-p1-ms-scene-row ${modularPreviewIdx === idx ? "active" : ""} ${enabled ? "" : "disabled"}`}
                          onClick={() => setModularPreviewIdx(idx)}
                        >
                          <div className="local-p1-ms-scene-head">
                            <label onClick={e => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                checked={enabled}
                                onChange={e => setModularScenes(prev => prev.map((it, i) => i === idx ? { ...it, enabled: e.target.checked } : it))}
                              />
                              <span>Cảnh {idx + 1} · {MODULAR_SCENE_LABELS[sc.type] ?? sc.type}</span>
                            </label>
                            <small>{(sc.duration_s * (120 / modularTempo)).toFixed(1)}s</small>
                          </div>
                          <div className="local-p1-ms-scene-inputs">
                            <input
                              value={sum.primary}
                              aria-label={`Nội dung chính cảnh ${idx + 1}`}
                              onChange={e => setModularScenes(prev => prev.map((it, i) => i === idx ? updateModularScenePrimaryText(it, e.target.value) : it))}
                            />
                            {sc.type !== "hero_modal" && sc.type !== "bauhaus_trio" && (
                              <input
                                value={sum.secondary}
                                aria-label={`Nội dung phụ cảnh ${idx + 1}`}
                                onChange={e => setModularScenes(prev => prev.map((it, i) => i === idx ? updateModularSceneSecondaryText(it, e.target.value) : it))}
                              />
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="local-p1-control-block local-p1-kinetic-box">
                <h3 className="local-p1-section-title">3. Biến thể hình ảnh & phong cách Bauhaus</h3>
                <div>
                  <span className="local-p1-help">Bộ màu Bauhaus (đồng bộ độ tương phản)</span>
                  <div className="local-p1-ms-palettes">
                    {MODULAR_PALETTE_PRESETS.map(pal => (
                      <button
                        key={pal.id}
                        type="button"
                        className={`local-p1-ms-pal-card ${modularPalette === pal.id ? "active" : ""}`}
                        onClick={() => setModularPalette(pal.id)}
                      >
                        <span className="local-p1-ms-swatches">
                          {pal.swatches.map((hex, i) => (
                            <i
                              key={i}
                              style={{ background: (pal.id === "brand-adaptive" && i === 0 && modularBrandColor) ? modularBrandColor : hex }}
                            />
                          ))}
                        </span>
                        <strong>{pal.name}</strong>
                        <small>{pal.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="local-p1-config">
                  <label>Chất liệu nền
                    <select value={modularTexture} onChange={e => setModularTexture(e.target.value as ModularGridTexture)}>
                      {MODULAR_TEXTURES.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
                    </select>
                  </label>
                  <label>Kiểu mở đầu
                    <select value={modularIntro} onChange={e => setModularIntro(e.target.value as ModularIntroStyle)}>
                      {MODULAR_INTRO_STYLES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
                    </select>
                  </label>
                  <label className="wide">Kiểu kết video
                    <select value={modularOutro} onChange={e => setModularOutro(e.target.value as ModularOutroStyle)}>
                      {MODULAR_OUTRO_STYLES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
                    </select>
                  </label>
                </div>

                {!!assets.filter(a => !isVideoAsset(a)).length && session.crawlJobId && (
                  <div>
                    <span className="local-p1-help">
                      Ảnh chụp web gài vào cảnh (chọn tối đa 3 ảnh: Bento · Hero Modal · AI Tree · đã chọn {modularMediaIds.length}/3)
                    </span>
                    <div className="local-p1-ms-media-grid">
                      {assets.map((asset, aIdx) => {
                        if (isVideoAsset(asset)) return null;
                        const aid = text(asset.asset_id);
                        const selPos = modularMediaIds.indexOf(aid);
                        return (
                          <button
                            key={aid}
                            type="button"
                            className={`local-p1-ms-media-item ${selPos >= 0 ? "active" : ""}`}
                            title={text(asset.label, aid)}
                            onClick={() => toggleModularMedia(aid)}
                          >
                            (<img width={240} height={150} src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${aIdx}`)} alt={text(asset.label, aid)} />)
                            {selPos >= 0 && <b>#{selPos + 1}</b>}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>

              <div className="local-p1-control-block local-p1-kinetic-box">
                <h3 className="local-p1-section-title">4. Nhịp độ, âm thanh & xuất bản</h3>
                <div className="local-p1-ms-lock-row">
                  <span><strong>Khung hình:</strong> {modularAllowPortrait ? ratio : "Khóa 16:9 (chuẩn SaaS Launch)"}</span>
                  <label>
                    <input
                      type="checkbox"
                      checked={modularAllowPortrait}
                      onChange={e => {
                        setModularAllowPortrait(e.target.checked);
                        if (!e.target.checked) changeVideoPreference({ ratio: "16:9" });
                      }}
                    />
                    Cho phép đổi tỷ lệ 9:16
                  </label>
                </div>
                <div className="local-p1-config">
                  {modularAllowPortrait && (
                    <label>Tỷ lệ<select value={ratio} onChange={event => changeVideoPreference({ ratio: event.target.value })}><option>16:9</option><option>9:16</option></select></label>
                  )}
                  <label>Độ phân giải<select value={resolution} onChange={event => changeVideoPreference({ resolution: event.target.value })}><option>1080p</option><option>720p</option></select></label>
                  <label>Nhịp độ (BPM)
                    <select value={String(modularTempo)} onChange={e => setModularTempo(Number(e.target.value) as ModularTempo)}>
                      {MODULAR_TEMPOS.map(tp => <option key={tp.id} value={tp.id}>{tp.label}</option>)}
                    </select>
                  </label>
                  <label>Âm thanh SFX<select value={sfxPreset} onChange={event => changeVideoPreference({ sfxPreset: event.target.value })}>{sfxPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  <label>Nguồn SFX
                    <select value={sfxSource} onChange={event => setSfxSource(event.target.value as SfxSourceMode)}>
                      <option value="elevenlabs-fresh">Tạo mới (ElevenLabs)</option>
                      <option value="default">Âm thanh mặc định</option>
                    </select>
                  </label>
                  <label className="wide">Nhạc nền không lời (BGM)<select value={bgmPreset} onChange={event => changeVideoPreference({ bgmPreset: event.target.value })}>{bgmPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                </div>

                <details className="local-p1-disclosure">
                  <summary>Nâng cao: ghi đè bằng JSON tùy chỉnh (tùy chọn)</summary>
                  <div className="local-p1-kinetic-actions" style={{ marginTop: 8 }}>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => setKineticScriptJson(
                        modularScenes.length
                          ? JSON.stringify({ scenes: modularScenes.filter(s => s.enabled !== false).map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })) }, null, 2)
                          : buildSampleModularScriptJson(name, url),
                      )}
                    >
                      Xuất JSON hiện tại ra ô sửa
                    </button>
                    {kineticScriptJson.trim() && (
                      <button type="button" className="text-button" onClick={() => setKineticScriptJson("")}>Xóa JSON ghi đè</button>
                    )}
                  </div>
                  <textarea
                    className="local-p1-kinetic-editor"
                    rows={6}
                    spellCheck={false}
                    value={kineticScriptJson}
                    onChange={event => setKineticScriptJson(event.target.value)}
                    placeholder="Để trống để dùng trực tiếp kịch bản AI & form ở mục 2..."
                  />
                  {kineticScriptJson.trim() && (
                    <p className={`local-p1-kinetic-status ${parsedKineticScript.ok ? "ok" : "err"}`}>
                      {parsedKineticScript.ok ? `✓ JSON hợp lệ · ${parsedKineticScript.count} cảnh (ưu tiên ghi đè)` : `✕ ${parsedKineticScript.error}`}
                    </p>
                  )}
                </details>
              </div>
            </>
          ) : template === "kinetic-promo" ? (
            <>
              <div className="local-p1-control-block local-p1-kinetic-box">
                <div className="local-p1-palette-head">
                  <div>
                    <h3 className="local-p1-section-title">2. Kịch bản từ ngắn AI — Kinetic Promo</h3>
                    <p className="local-p1-help">
                      Nhấn mạnh <strong>1–3 từ ngắn cực đắt mỗi beat</strong>, luân phiên Đỏ Mesh ↔ Flash Trắng như bản gốc (không nhồi câu dài từ kịch bản chung).
                    </p>
                  </div>
                  <button
                    type="button"
                    className="secondary-button local-p1-icon-btn"
                    disabled={busy || kineticLoading}
                    onClick={() => void generateKineticAiScript({ nextVariation: kineticScenes.length > 0 })}
                  >
                    <Sparkles size={13.5} strokeWidth={2} aria-hidden="true" />
                    {kineticLoading
                      ? "AI đang chắt từ…"
                      : kineticScenes.length > 0
                        ? `Đổi phiên bản khác (#${kineticSeed + 1})`
                        : "AI tạo kịch bản từ ngắn"}
                  </button>
                </div>

                <div>
                  <span className="local-p1-help">Góc đánh từ khóa</span>
                  <div className="local-p1-ms-pills">
                    {KINETIC_STORY_ANGLES.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${kineticAngle === item.id ? "active" : ""}`}
                        disabled={kineticLoading}
                        onClick={() => void generateKineticAiScript({ angle: item.id, length: kineticLength, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <span className="local-p1-help">Độ dài & số beat</span>
                  <div className="local-p1-ms-pills cols-3">
                    {KINETIC_FORMAT_LENGTHS.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${kineticLength === item.id ? "active" : ""}`}
                        disabled={kineticLoading}
                        onClick={() => void generateKineticAiScript({ angle: kineticAngle, length: item.id, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                {kineticSummary && (
                  <p className="local-p1-ms-summary">
                    <strong>Phiên bản #{kineticSeed} ({kineticSource === "ai" ? "AI sinh từ PKB" : "PKB"}):</strong> {kineticSummary}
                  </p>
                )}

                {!!kineticScenes.length && (
                  <div className="local-p1-ms-scene-list">
                    {kineticScenes.map((sc, idx) => {
                      const sum = readKineticBeatSummary(sc);
                      const enabled = sc.enabled !== false;
                      const isWhite = KINETIC_WHITE_BEAT_TYPES.has(sc.type);
                      return (
                        <div
                          key={sc.id}
                          className={`local-p1-ms-scene-row ${kineticPreviewIdx === idx ? "active" : ""} ${enabled ? "" : "disabled"}`}
                          onClick={() => setKineticPreviewIdx(idx)}
                        >
                          <div className="local-p1-ms-scene-head">
                            <label onClick={e => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                checked={enabled}
                                onChange={e => setKineticScenes(prev => prev.map((it, i) => i === idx ? { ...it, enabled: e.target.checked } : it))}
                              />
                              <span>Beat {idx + 1} · {KINETIC_SCENE_LABELS[sc.type] ?? sc.type}</span>
                            </label>
                            <small>{isWhite ? "TRẮNG FLASH" : "MESH TỐI"} · {sc.min_duration_s.toFixed(1)}s</small>
                          </div>
                          {sc.type !== "portfolio_flash" && sc.type !== "wave_metrics" && (
                            <div className="local-p1-ms-scene-inputs">
                              <input
                                value={sum.primary}
                                aria-label={`Từ khóa beat ${idx + 1}`}
                                onChange={e => setKineticScenes(prev => prev.map((it, i) => i === idx ? updateKineticBeatPrimary(it, e.target.value) : it))}
                              />
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="local-p1-control-block local-p1-kinetic-box">
                <h3 className="local-p1-section-title">3. Bộ màu Mesh Glow & Ảnh Demo</h3>
                <div className="local-p1-ms-palettes">
                  {KINETIC_THEME_PRESETS.map(th => (
                    <button
                      key={th.id}
                      type="button"
                      className={`local-p1-ms-pal-card ${kineticTheme === th.id ? "active" : ""}`}
                      onClick={() => setKineticTheme(th.id)}
                    >
                      <span className="local-p1-ms-swatches">
                        {th.swatches.map((hex, i) => (
                          <i key={i} style={{ background: (th.id === "brand-glow" && i === 1 && kineticBrandColor) ? kineticBrandColor : hex }} />
                        ))}
                      </span>
                      <strong>{th.name}</strong>
                      <small>{th.desc}</small>
                    </button>
                  ))}
                </div>

                {!!assets.filter(a => !isVideoAsset(a)).length && session.crawlJobId && (
                  <div>
                    <span className="local-p1-help">
                      Ảnh chụp web cho beat Portfolio Flash (chọn tối đa 3 ảnh · đã chọn {kineticMediaIds.length}/3)
                    </span>
                    <div className="local-p1-ms-media-grid">
                      {assets.map((asset, aIdx) => {
                        if (isVideoAsset(asset)) return null;
                        const aid = text(asset.asset_id);
                        const selPos = kineticMediaIds.indexOf(aid);
                        return (
                          <button
                            key={aid}
                            type="button"
                            className={`local-p1-ms-media-item ${selPos >= 0 ? "active" : ""}`}
                            title={text(asset.label, aid)}
                            onClick={() => toggleKineticMedia(aid)}
                          >
                            (<img width={240} height={150} src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${aIdx}`)} alt={text(asset.label, aid)} />)
                            {selPos >= 0 && <b>#{selPos + 1}</b>}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>

              <div className="local-p1-control-block local-p1-kinetic-box">
                <h3 className="local-p1-section-title">4. Âm thanh & Định dạng xuất</h3>
                <div className="local-p1-ms-pills">
                  <button
                    type="button"
                    className={`local-p1-ms-pill ${kineticAudioMode === "music-sfx" ? "active" : ""}`}
                    onClick={() => setKineticAudioMode("music-sfx")}
                  >
                    <strong>Thuần nhạc + SFX (Chuẩn gốc)</strong>
                    <small>Chớp nhanh 1.5–3.5s/beat, không bị lời đọc kéo chậm</small>
                  </button>
                  <button
                    type="button"
                    className={`local-p1-ms-pill ${kineticAudioMode === "voiceover" ? "active" : ""}`}
                    onClick={() => setKineticAudioMode("voiceover")}
                  >
                    <strong>Giọng đọc TTS ngắn + Nhạc</strong>
                    <small>Đọc câu siêu ngắn khớp đúng từ khóa từng beat</small>
                  </button>
                </div>
                <div className="local-p1-config">
                  <label>Tỷ lệ<select value={ratio} onChange={event => changeVideoPreference({ ratio: event.target.value })}><option>9:16</option><option>16:9</option></select></label>
                  <label>Độ phân giải<select value={resolution} onChange={event => changeVideoPreference({ resolution: event.target.value })}><option>1080p</option><option>720p</option></select></label>
                  {kineticAudioMode === "voiceover" && (
                    <label>Giọng đọc<select value={voice} onChange={event => changeVideoPreference({ voice: event.target.value })}>{videoVoices.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  )}
                  <label>Âm thanh SFX<select value={sfxPreset} onChange={event => changeVideoPreference({ sfxPreset: event.target.value })}>{sfxPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  {kineticAudioMode === "music-sfx" && (
                    <label>Nguồn SFX
                      <select value={sfxSource} onChange={event => setSfxSource(event.target.value as SfxSourceMode)}>
                        <option value="elevenlabs-fresh">Tạo mới (ElevenLabs)</option>
                        <option value="default">Âm thanh mặc định</option>
                      </select>
                    </label>
                  )}
                  <label className="wide">Nhạc nền (BGM)<select value={bgmPreset} onChange={event => changeVideoPreference({ bgmPreset: event.target.value })}>{bgmPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                </div>

                <details className="local-p1-disclosure">
                  <summary>Nâng cao: ghi đè bằng JSON tùy chỉnh (tùy chọn)</summary>
                  <div className="local-p1-kinetic-actions" style={{ marginTop: 8 }}>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => setKineticScriptJson(
                        kineticScenes.length
                          ? JSON.stringify({ scenes: kineticScenes.filter(s => s.enabled !== false).map(({ id, type, narration, min_duration_s, data }) => ({ id, type, narration, min_duration_s, data })) }, null, 2)
                          : buildSampleKineticScriptJson(name, url),
                      )}
                    >
                      Xuất JSON hiện tại ra ô sửa
                    </button>
                    {kineticScriptJson.trim() && (
                      <button type="button" className="text-button" onClick={() => setKineticScriptJson("")}>Xóa JSON ghi đè</button>
                    )}
                  </div>
                  <textarea
                    className="local-p1-kinetic-editor"
                    rows={6}
                    spellCheck={false}
                    value={kineticScriptJson}
                    onChange={event => setKineticScriptJson(event.target.value)}
                    placeholder="Để trống để dùng trực tiếp kịch bản từ ngắn ở mục 2..."
                  />
                  {kineticScriptJson.trim() && (
                    <p className={`local-p1-kinetic-status ${parsedKineticScript.ok ? "ok" : "err"}`}>
                      {parsedKineticScript.ok ? `✓ JSON hợp lệ · ${parsedKineticScript.count} beat (ưu tiên ghi đè)` : `✕ ${parsedKineticScript.error}`}
                    </p>
                  )}
                </details>
              </div>
            </>
          ) : template === "stomp-typo" ? (
            <>
              <div className="local-p1-control-block local-p1-kinetic-box">
                <div className="local-p1-palette-head">
                  <div>
                    <h3 className="local-p1-section-title">2. Kịch bản Stomp Typo AI</h3>
                    <p className="local-p1-help">
                      Thuần chữ ngắn IN HOA giật mạnh theo nhịp trống dậm — <strong>quét màn 3 màu phẳng</strong>, thanh chéo <code>/</code> đổi từ nghiêng, 6 hàng viền rỗng bật đặc và <strong>âm thanh SFX + Music từ ElevenLabs</strong>.
                    </p>
                  </div>
                  <button
                    type="button"
                    className="secondary-button local-p1-icon-btn"
                    disabled={busy || stompLoading}
                    onClick={() => void generateStompAiScript({ nextVariation: stompScenes.length > 0 })}
                  >
                    <Sparkles size={13.5} strokeWidth={2} aria-hidden="true" />
                    {stompLoading
                      ? "AI đang dậm nhịp…"
                      : stompScenes.length > 0
                        ? `Đổi phiên bản khác (#${stompSeed + 1})`
                        : "AI tạo kịch bản Stomp"}
                  </button>
                </div>

                <div>
                  <span className="local-p1-help">Ngôn ngữ kịch bản Stomp</span>
                  <div className="local-p1-ms-pills">
                    {STOMP_LANGUAGES.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${stompLanguage === item.id ? "active" : ""}`}
                        disabled={stompLoading}
                        onClick={() => void generateStompAiScript({ angle: stompAngle, length: stompLength, language: item.id, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <span className="local-p1-help">Góc đánh nhịp</span>
                  <div className="local-p1-ms-pills">
                    {STOMP_STORY_ANGLES.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${stompAngle === item.id ? "active" : ""}`}
                        disabled={stompLoading}
                        onClick={() => void generateStompAiScript({ angle: item.id, length: stompLength, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <span className="local-p1-help">Độ dài & số beat</span>
                  <div className="local-p1-ms-pills cols-3">
                    {STOMP_FORMAT_LENGTHS.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${stompLength === item.id ? "active" : ""}`}
                        disabled={stompLoading}
                        onClick={() => void generateStompAiScript({ angle: stompAngle, length: item.id, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                {stompSummary && (
                  <p className="local-p1-ms-summary">
                    <strong>
                      Phiên bản #{stompSeed}
                      {stompVariation ? ` · ${stompVariation.archetype_label || stompVariation.archetype} (${STOMP_VISUAL_STYLE_LABELS[stompVariation.visual_style] ?? stompVariation.visual_style})` : ""}
                      {" "}({stompSource === "ai" ? "AI sinh từ PKB" : "PKB"}):
                    </strong>{" "}
                    {stompSummary}
                    {stompVariation?.avoided_history_count ? ` · Đã né ${stompVariation.avoided_history_count} biến thể trước` : ""}
                  </p>
                )}

                {!!stompScenes.length && (
                  <div className="local-p1-ms-scene-list">
                    {stompScenes.map((sc, idx) => {
                      const sum = readStompBeatSummary(sc);
                      const enabled = sc.enabled !== false;
                      const slot = String(sc.data?.color_slot ?? (sc.type === "black_flash_lockup" ? "black" : "light")).toUpperCase();
                      const scaledDur = (sc.duration_s * (128 / stompTempo)).toFixed(1);
                      return (
                        <div
                          key={sc.id}
                          className={`local-p1-ms-scene-row ${stompPreviewIdx === idx ? "active" : ""} ${enabled ? "" : "disabled"}`}
                          onClick={() => setStompPreviewIdx(idx)}
                        >
                          <div className="local-p1-ms-scene-head">
                            <label onClick={e => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                checked={enabled}
                                onChange={e => setStompScenes(prev => prev.map((it, i) => i === idx ? { ...it, enabled: e.target.checked } : it))}
                              />
                              <span>Beat {idx + 1} · {STOMP_SCENE_LABELS[sc.type] ?? sc.type}</span>
                            </label>
                            <small>{slot} · {scaledDur}s</small>
                          </div>
                          <div className="local-p1-ms-scene-inputs">
                            <input
                              value={sum.primary}
                              aria-label={`Từ khóa beat ${idx + 1}`}
                              placeholder={sc.type === "slash_swap" ? "TỪ TRƯỚC / TỪ SAU" : "TỪ KHÓA IN HOA"}
                              onChange={e => setStompScenes(prev => prev.map((it, i) => i === idx ? updateStompBeatPrimary(it, e.target.value) : it))}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="local-p1-control-block local-p1-kinetic-box">
                <h3 className="local-p1-section-title">3. Bộ màu 3-Block Phẳng & Ảnh Demo</h3>
                <div className="local-p1-ms-palettes">
                  {STOMP_PALETTE_PRESETS.map(pal => (
                    <button
                      key={pal.id}
                      type="button"
                      className={`local-p1-ms-pal-card ${stompPalette === pal.id ? "active" : ""}`}
                      onClick={() => setStompPalette(pal.id)}
                    >
                      <span className="local-p1-ms-swatches">
                        {pal.swatches.map((hex, i) => (
                          <i key={i} style={{ background: (pal.id === "brand-stomp" && i === 1 && stompBrandColor) ? stompBrandColor : hex }} />
                        ))}
                      </span>
                      <strong>{pal.name}</strong>
                      <small>{pal.desc}</small>
                    </button>
                  ))}
                </div>

                {!!assets.filter(a => !isVideoAsset(a)).length && session.crawlJobId && (
                  <div>
                    <span className="local-p1-help">
                      Ảnh sản phẩm cho beat Media Stomp (chọn tối đa 3 ảnh · đã chọn {stompMediaIds.length}/3)
                    </span>
                    <div className="local-p1-ms-media-grid">
                      {assets.map((asset, aIdx) => {
                        if (isVideoAsset(asset)) return null;
                        const aid = text(asset.asset_id);
                        const selPos = stompMediaIds.indexOf(aid);
                        return (
                          <button
                            key={aid}
                            type="button"
                            className={`local-p1-ms-media-item ${selPos >= 0 ? "active" : ""}`}
                            title={text(asset.label, aid)}
                            onClick={() => toggleStompMedia(aid)}
                          >
                            (<img width={240} height={150} src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${aIdx}`)} alt={text(asset.label, aid)} />)
                            {selPos >= 0 && <b>#{selPos + 1}</b>}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>

              <div className="local-p1-control-block local-p1-kinetic-box">
                <h3 className="local-p1-section-title">4. Nhịp BPM, Âm thanh ElevenLabs & Xuất bản</h3>
                <p className="local-p1-ms-banner">
                  <strong>ElevenLabs Beat Sequencer (6 lớp âm thanh chuẩn Stomp):</strong> Khóa nhịp từng nốt 16th-note đúng <strong>{stompTempo} BPM</strong> từ bộ one-shot ElevenLabs — <em>Whoosh · Bass Hit · Percussion Hit · Digital Click/Tick · Impact · Reverb Tail</em> (kèm vocal drop thương hiệu).
                </p>
                <div className="local-p1-ms-lock-row">
                  <span><strong>Giọng đọc tên thương hiệu kiểu AudioJungle:</strong> {stompVocalTag ? `Bật (“${name || "Brand"}”)` : "Tắt"}</span>
                  <label>
                    <input
                      type="checkbox"
                      checked={stompVocalTag}
                      onChange={e => setStompVocalTag(e.target.checked)}
                    />
                    Bật vocal drop ElevenLabs
                  </label>
                </div>
                <div className="local-p1-config">
                  <label>Tỷ lệ<select value={ratio} onChange={event => changeVideoPreference({ ratio: event.target.value })}><option>16:9</option><option>9:16</option></select></label>
                  <label>Độ phân giải<select value={resolution} onChange={event => changeVideoPreference({ resolution: event.target.value })}><option>1080p</option><option>720p</option></select></label>
                  <label>Nhịp độ (BPM)
                    <select value={String(stompTempo)} onChange={e => setStompTempo(Number(e.target.value) as StompTempo)}>
                      {STOMP_TEMPOS.map(tp => <option key={tp.id} value={tp.id}>{tp.label}</option>)}
                    </select>
                  </label>
                  <label>Âm thanh SFX<select value={sfxPreset} onChange={event => changeVideoPreference({ sfxPreset: event.target.value })}>{sfxPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  <label>Nguồn SFX
                    <select value={sfxSource} onChange={event => setSfxSource(event.target.value as SfxSourceMode)}>
                      <option value="elevenlabs-fresh">Tạo mới (ElevenLabs)</option>
                      <option value="default">Âm thanh mặc định</option>
                    </select>
                  </label>
                  <label className="wide">Nhạc nền trống Stomp (BGM)<select value={bgmPreset} onChange={event => changeVideoPreference({ bgmPreset: event.target.value })}>{bgmPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                </div>

                <details className="local-p1-disclosure">
                  <summary>Nâng cao: ghi đè bằng JSON tùy chỉnh (tùy chọn)</summary>
                  <div className="local-p1-kinetic-actions" style={{ marginTop: 8 }}>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => setKineticScriptJson(
                        stompScenes.length
                          ? JSON.stringify({ scenes: stompScenes.filter(s => s.enabled !== false).map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })) }, null, 2)
                          : JSON.stringify({ scenes: [{ id: "st01", type: "curtain_word", duration_s: 1.0, data: { word: (name || "STOMP").toUpperCase(), color_slot: "light" } }] }, null, 2),
                      )}
                    >
                      Xuất JSON hiện tại ra ô sửa
                    </button>
                    {kineticScriptJson.trim() && (
                      <button type="button" className="text-button" onClick={() => setKineticScriptJson("")}>Xóa JSON ghi đè</button>
                    )}
                  </div>
                  <textarea
                    className="local-p1-kinetic-editor"
                    rows={6}
                    spellCheck={false}
                    value={kineticScriptJson}
                    onChange={event => setKineticScriptJson(event.target.value)}
                    placeholder="Để trống để dùng trực tiếp kịch bản Stomp Typo ở mục 2..."
                  />
                  {kineticScriptJson.trim() && (
                    <p className={`local-p1-kinetic-status ${parsedKineticScript.ok ? "ok" : "err"}`}>
                      {parsedKineticScript.ok ? `✓ JSON hợp lệ · ${parsedKineticScript.count} beat (ưu tiên ghi đè)` : `✕ ${parsedKineticScript.error}`}
                    </p>
                  )}
                </details>
              </div>
            </>
          ) : template === "swiss-lab" ? (
            <>
              <div className="local-p1-control-block local-p1-kinetic-box">
                <div className="local-p1-palette-head">
                  <div>
                    <h3 className="local-p1-section-title">2. Kịch bản Swiss Motion Lab AI</h3>
                    <p className="local-p1-help">
                      Showreel kỹ thuật chuẩn Thụy Sĩ (<strong>9:16 · 120 BPM · 9 cảnh</strong>): Khung ngắm timecode, 4 động từ, quả cầu hạt 3D, <strong>băng chuyền thẻ 3D ảnh web</strong>, Bento KPI & giọt lỏng Gooey.
                    </p>
                  </div>
                  <button
                    type="button"
                    className="secondary-button local-p1-icon-btn"
                    disabled={busy || swissLoading}
                    onClick={() => void generateSwissAiScript({ nextVariation: swissScenes.length > 0 })}
                  >
                    <Sparkles size={13.5} strokeWidth={2} aria-hidden="true" />
                    {swissLoading
                      ? "AI đang dàn Showreel…"
                      : swissScenes.length > 0
                        ? `Đổi phiên bản khác (#${swissSeed + 1})`
                        : "AI tạo kịch bản Swiss Lab"}
                  </button>
                </div>

                <div>
                  <span className="local-p1-help">Ngôn ngữ kịch bản</span>
                  <div className="local-p1-ms-pills">
                    {SWISS_LANGUAGES.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${swissLanguage === item.id ? "active" : ""}`}
                        disabled={swissLoading}
                        onClick={() => void generateSwissAiScript({ angle: swissAngle, length: swissLength, language: item.id, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <span className="local-p1-help">Góc trình diễn Showreel</span>
                  <div className="local-p1-ms-pills">
                    {SWISS_STORY_ANGLES.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${swissAngle === item.id ? "active" : ""}`}
                        disabled={swissLoading}
                        onClick={() => void generateSwissAiScript({ angle: item.id, length: swissLength, language: swissLanguage, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <span className="local-p1-help">Độ dài & cấu trúc cảnh</span>
                  <div className="local-p1-ms-pills cols-3">
                    {SWISS_FORMAT_LENGTHS.map(item => (
                      <button
                        key={item.id}
                        type="button"
                        className={`local-p1-ms-pill ${swissLength === item.id ? "active" : ""}`}
                        disabled={swissLoading}
                        onClick={() => void generateSwissAiScript({ angle: swissAngle, length: item.id, language: swissLanguage, nextVariation: false })}
                      >
                        <strong>{item.label}</strong>
                        <small>{item.desc}</small>
                      </button>
                    ))}
                  </div>
                </div>

                {swissSummary && (
                  <p className="local-p1-ms-summary">
                    <strong>Phiên bản #{swissSeed} ({swissSource === "ai" ? "AI sinh từ PKB" : "PKB"}):</strong> {swissSummary}
                  </p>
                )}

                {!!swissScenes.length && (
                  <div className="local-p1-ms-scene-list">
                    {swissScenes.map((sc, idx) => {
                      const sum = readSwissSceneSummary(sc);
                      const enabled = sc.enabled !== false;
                      const surface = String(sc.data?.surface ?? "dark").toUpperCase();
                      const scaledDur = (sc.duration_s * (120 / swissTempo)).toFixed(1);
                      return (
                        <div
                          key={sc.id}
                          className={`local-p1-ms-scene-row ${swissPreviewIdx === idx ? "active" : ""} ${enabled ? "" : "disabled"}`}
                          onClick={() => setSwissPreviewIdx(idx)}
                        >
                          <div className="local-p1-ms-scene-head">
                            <label onClick={e => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                checked={enabled}
                                onChange={e => setSwissScenes(prev => prev.map((it, i) => i === idx ? { ...it, enabled: e.target.checked } : it))}
                              />
                              <span>{SWISS_SCENE_LABELS[sc.type] ?? sc.type}</span>
                            </label>
                            <small>{surface} · {scaledDur}s</small>
                          </div>
                          <div className="local-p1-ms-scene-inputs">
                            <input
                              value={sum.primary}
                              aria-label={`Nội dung cảnh ${idx + 1}`}
                              onChange={e => setSwissScenes(prev => prev.map((it, i) => i === idx ? updateSwissScenePrimary(it, e.target.value) : it))}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="local-p1-control-block local-p1-kinetic-box">
                <h3 className="local-p1-section-title">3. Bảng màu Swiss Editorial & Ảnh cho Thẻ 3D</h3>
                <div className="local-p1-ms-palettes">
                  {SWISS_PALETTE_PRESETS.map(pal => (
                    <button
                      key={pal.id}
                      type="button"
                      className={`local-p1-ms-pal-card ${swissPalette === pal.id ? "active" : ""}`}
                      onClick={() => setSwissPalette(pal.id)}
                    >
                      <span className="local-p1-ms-swatches">
                        {pal.swatches.map((hex, i) => (
                          <i key={i} style={{ background: (pal.id === "brand-lab" && i === 1 && swissBrandColor) ? swissBrandColor : hex }} />
                        ))}
                      </span>
                      <strong>{pal.name}</strong>
                      <small>{pal.desc}</small>
                    </button>
                  ))}
                </div>

                {!!assets.filter(a => !isVideoAsset(a)).length && session.crawlJobId && (
                  <div>
                    <span className="local-p1-help">
                      Ảnh chụp web gắn lên băng chuyền thẻ 3D (chọn tối đa 4 ảnh · đã chọn {swissMediaIds.length}/4)
                    </span>
                    <div className="local-p1-ms-media-grid">
                      {assets.map((asset, aIdx) => {
                        if (isVideoAsset(asset)) return null;
                        const aid = text(asset.asset_id);
                        const selPos = swissMediaIds.indexOf(aid);
                        return (
                          <button
                            key={aid}
                            type="button"
                            className={`local-p1-ms-media-item ${selPos >= 0 ? "active" : ""}`}
                            title={text(asset.label, aid)}
                            onClick={() => toggleSwissMedia(aid)}
                          >
                            (<img width={240} height={150} src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${aIdx}`)} alt={text(asset.label, aid)} />)
                            {selPos >= 0 && <b>#{selPos + 1}</b>}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>

              <div className="local-p1-control-block local-p1-kinetic-box">
                <h3 className="local-p1-section-title">4. Nhịp 120 BPM, Âm thanh ElevenLabs Tech-Beat & Xuất bản</h3>
                <p className="local-p1-ms-banner">
                  <strong>ElevenLabs Tech-Beat Sequencer:</strong> Khóa nhịp Glitch-House <strong>{swissTempo} BPM</strong> từ bộ one-shot điện tử ElevenLabs — <em>Tech Kick · Tech Clap · Glitch Blip · Digital Tick · Whoosh · Synth Chord Outro</em>.
                </p>
                <div className="local-p1-ms-lock-row">
                  <span><strong>Giọng đọc tên thương hiệu cuối video:</strong> {swissVocalTag ? `Bật (“${name || "Brand"}”)` : "Tắt (Thuần điện tử chuẩn gốc)"}</span>
                  <label>
                    <input
                      type="checkbox"
                      checked={swissVocalTag}
                      onChange={e => setSwissVocalTag(e.target.checked)}
                    />
                    Bật vocal drop Outro
                  </label>
                </div>
                <div className="local-p1-config">
                  <label>Tỷ lệ<select value={ratio} onChange={event => changeVideoPreference({ ratio: event.target.value })}><option>9:16</option><option>16:9</option></select></label>
                  <label>Độ phân giải<select value={resolution} onChange={event => changeVideoPreference({ resolution: event.target.value })}><option>1080p</option><option>720p</option></select></label>
                  <label>Nhịp độ (BPM)
                    <select value={String(swissTempo)} onChange={e => setSwissTempo(Number(e.target.value) as SwissTempo)}>
                      {SWISS_TEMPOS.map(tp => <option key={tp.id} value={tp.id}>{tp.label}</option>)}
                    </select>
                  </label>
                  <label>Âm thanh SFX<select value={sfxPreset} onChange={event => changeVideoPreference({ sfxPreset: event.target.value })}>{sfxPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  <label>Nguồn SFX
                    <select value={sfxSource} onChange={event => setSfxSource(event.target.value as SfxSourceMode)}>
                      <option value="elevenlabs-fresh">Tạo mới (ElevenLabs)</option>
                      <option value="default">Âm thanh mặc định</option>
                    </select>
                  </label>
                  <label className="wide">Lớp nhịp nền (BGM)<select value={bgmPreset} onChange={event => changeVideoPreference({ bgmPreset: event.target.value })}>{bgmPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                </div>

                <details className="local-p1-disclosure">
                  <summary>Nâng cao: ghi đè bằng JSON tùy chỉnh (tùy chọn)</summary>
                  <div className="local-p1-kinetic-actions" style={{ marginTop: 8 }}>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => setKineticScriptJson(
                        swissScenes.length
                          ? JSON.stringify({ scenes: swissScenes.filter(s => s.enabled !== false).map(({ id, type, duration_s, data }) => ({ id, type, duration_s, data })) }, null, 2)
                          : JSON.stringify({ scenes: [{ id: "sw00", type: "init_radar", duration_s: 1.5, data: { surface: "dark", command: `LOADING ${(name || "BRAND").toUpperCase()}` } }] }, null, 2),
                      )}
                    >
                      Xuất JSON hiện tại ra ô sửa
                    </button>
                    {kineticScriptJson.trim() && (
                      <button type="button" className="text-button" onClick={() => setKineticScriptJson("")}>Xóa JSON ghi đè</button>
                    )}
                  </div>
                  <textarea
                    className="local-p1-kinetic-editor"
                    rows={6}
                    spellCheck={false}
                    value={kineticScriptJson}
                    onChange={event => setKineticScriptJson(event.target.value)}
                    placeholder="Để trống để dùng trực tiếp kịch bản Swiss Motion Lab ở mục 2..."
                  />
                  {kineticScriptJson.trim() && (
                    <p className={`local-p1-kinetic-status ${parsedKineticScript.ok ? "ok" : "err"}`}>
                      {parsedKineticScript.ok ? `✓ JSON hợp lệ · ${parsedKineticScript.count} cảnh (ưu tiên ghi đè)` : `✕ ${parsedKineticScript.error}`}
                    </p>
                  )}
                </details>
              </div>
            </>
          ) : template === "product-spotlight" ? (
            <div className="local-p1-control-block">
              <h3 className="local-p1-section-title">Product Spotlight · Sản phẩm → Điểm nổi bật → Tìm hiểu thêm</h3>
              <p className="local-p1-help">Video dùng ảnh hoặc clip đã thu thập, tối đa 3 tính năng trong PKB đã duyệt và giọng đọc. Sửa nội dung tại bước Thông tin; không thêm giá hay đánh giá khi chưa có dữ liệu.</p>
              <p className="local-p1-help">Các cảnh được tự bố trí từ thành phần dùng chung; bản dựng cuối hiển thị ở bước Tải video. Thời lượng thực tế phụ thuộc lời đọc.</p>
            </div>
          ) : template === "music-mv" ? (
            <>
              <div className="local-p1-control-block local-p1-kinetic-box">
                <div className="local-p1-palette-head">
                  <div>
                    <h3 className="local-p1-section-title">2. Music MV · Rap Review (ElevenLabs Music / Nhạc upload)</h3>
                    <p className="local-p1-help">
                      Biến dữ liệu sản phẩm thành <strong>bài hát rap/pop có vocal</strong> (hoặc đồng bộ file nhạc của bạn), tự tách timestamp Karaoke từng từ bằng <strong>ElevenLabs Scribe</strong>, hoạt hình nhân vật 2D nhép nhịp &amp; chèn ảnh UI sản phẩm vào flashcard.
                    </p>
                  </div>
                  <button
                    type="button"
                    className="secondary-button local-p1-icon-btn"
                    disabled={busy || musicMvLoading}
                    onClick={() => void generateMusicMvAiScript({ nextVariation: Boolean(musicMvScript) })}
                  >
                    <Sparkles size={13.5} strokeWidth={2} aria-hidden="true" />
                    {musicMvLoading
                      ? "AI đang sáng tác…"
                      : musicMvScript
                        ? `Đổi lời khác (#${musicMvSeed + 1})`
                        : "AI viết lời bài hát"}
                  </button>
                </div>

                <div>
                  <span className="local-p1-help">Nguồn âm nhạc</span>
                  <div className="local-p1-ms-pills">
                    <button
                      type="button"
                      className={`local-p1-ms-pill ${musicMvSource === "elevenlabs" ? "active" : ""}`}
                      onClick={() => setMusicMvSource("elevenlabs")}
                    >
                      ElevenLabs Music AI (tự hát có lời)
                    </button>
                    <button
                      type="button"
                      className={`local-p1-ms-pill ${musicMvSource === "upload" ? "active" : ""}`}
                      onClick={() => setMusicMvSource("upload")}
                    >
                      Upload file nhạc có giọng hát (.mp3/.wav)
                    </button>
                  </div>
                </div>

                {musicMvSource === "upload" ? (
                  <div className="local-p1-config">
                    <label className="wide">
                      Chọn file nhạc (.mp3, .wav, .m4a, .ogg · tối đa 25MB)
                      <input
                        type="file"
                        accept="audio/*,.mp3,.wav,.m4a,.ogg"
                        disabled={musicMvAudioUploading}
                        onChange={event => void uploadMusicMvAudioFile(event.target.files?.[0] ?? null)}
                      />
                    </label>
                    {musicMvAudioName && (
                      <p className="local-p1-help wide">
                        ✓ Đã chọn: <strong>{musicMvAudioName}</strong>{musicMvAudioDur ? ` (${musicMvAudioDur}s)` : ""}
                      </p>
                    )}
                    <label className="wide" style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 8 }}>
                      <input
                        type="checkbox"
                        checked={musicMvPreferAudioLyrics}
                        onChange={event => setMusicMvPreferAudioLyrics(event.target.checked)}
                      />
                      <span>Tự lấy lời Karaoke trực tiếp từ bài hát upload (bằng Scribe STT) thay vì dùng lời viết bên dưới</span>
                    </label>
                  </div>
                ) : (
                  <div className="local-p1-config">
                    <label>
                      Thể loại nhạc
                      <select value={musicMvGenre} onChange={event => setMusicMvGenre(event.target.value)}>
                        {MUSIC_MV_GENRE_OPTIONS.map(item => (
                          <option key={item.id} value={item.id}>{item.label}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Thời lượng bài hát
                      <select
                        value={musicMvLength}
                        onChange={event => setMusicMvLength(event.target.value === "full" ? "full" : "short")}
                      >
                        {MUSIC_MV_LEN_OPTIONS.map(item => (
                          <option key={item.id} value={item.id}>{item.label}</option>
                        ))}
                      </select>
                    </label>
                    <label className="wide">
                      Gợi ý phong cách nhạc riêng (tùy chọn)
                      <input
                        type="text"
                        value={musicMvCustomPrompt}
                        onChange={event => setMusicMvCustomPrompt(event.target.value)}
                        placeholder="VD: upbeat Vietnamese pop rap, bright plucked string hook, energetic female vocals"
                      />
                    </label>
                  </div>
                )}

                <div className="local-p1-config">
                  <label>
                    Ngôn ngữ lời bài hát
                    <select
                      value={musicMvLanguage}
                      onChange={event => {
                        const v = event.target.value;
                        setMusicMvLanguage(v === "en" || v === "vi" ? v : "bilingual");
                      }}
                    >
                      {MUSIC_MV_LANG_OPTIONS.map(item => (
                        <option key={item.id} value={item.id}>{item.label}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Tỷ lệ khung hình
                    <select value={ratio} onChange={event => changeVideoPreference({ ratio: event.target.value })}>
                      <option>9:16</option>
                      <option>16:9</option>
                    </select>
                  </label>
                  <label>
                    Độ phân giải
                    <select value={resolution} onChange={event => changeVideoPreference({ resolution: event.target.value })}>
                      <option>720p</option>
                      <option>1080p</option>
                    </select>
                  </label>
                </div>

                {musicMvScript && musicMvScript.sections.length > 0 && (
                  <div style={{ display: "grid", gap: 10, marginTop: 8 }}>
                    <span className="local-p1-help">
                      <strong>Lời bài hát ({musicMvScript.song_title})</strong> — sửa trực tiếp từng dòng (1 dòng/câu):
                    </span>
                    {musicMvScript.sections.map((sec, sIdx) => (
                      <label key={sec.id} style={{ display: "grid", gap: 4 }}>
                        <span className="local-p1-help">
                          <strong>{sec.section_name}</strong> ({Math.round(sec.duration_ms / 1000)}s · cảnh <code>{sec.bg_scene}</code>)
                        </span>
                        <textarea
                          rows={Math.max(2, Math.min(4, sec.lines.length))}
                          value={sec.lines.join("\n")}
                          onChange={event => {
                            const nextLines = event.target.value.split("\n");
                            setMusicMvScript(prev => {
                              if (!prev) return prev;
                              const nextSecs = prev.sections.map((item, idx) =>
                                idx === sIdx ? { ...item, lines: nextLines } : item
                              );
                              return { ...prev, sections: nextSecs };
                            });
                          }}
                        />
                      </label>
                    ))}
                  </div>
                )}
              </div>
            </>
          ) : (
            <>
              <div className="local-p1-control-block">
                <h3 className="local-p1-section-title">3. Định dạng xuất & hiệu ứng</h3>
                <div className="local-p1-config">
                  {templateCapability(template).usesRatioPicker && (
                    <label>Tỷ lệ<select value={ratio} onChange={event => changeVideoPreference({ ratio: event.target.value })}><option>9:16</option><option>16:9</option></select></label>
                  )}
                  <label>Độ phân giải<select value={resolution} onChange={event => changeVideoPreference({ resolution: event.target.value })}><option>720p</option><option>1080p</option></select></label>
                  {templateCapability(template).usesTransition && (
                    <label>Chuyển cảnh<select value={transition} onChange={event => changeVideoPreference({ transition: event.target.value })}>{transitionPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  )}
                  {templateCapability(template).usesCaptionStyle && (
                    <label>Kiểu phụ đề<select value={captionStyle} onChange={event => changeVideoPreference({ captionStyle: event.target.value })}>{captionStylePresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  )}
                  {templateCapability(template).usesTtsVoice && (
                    <label>Giọng đọc<select value={voice} onChange={event => changeVideoPreference({ voice: event.target.value })}>{videoVoices.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  )}
                  <label>Âm thanh SFX<select value={sfxPreset} onChange={event => changeVideoPreference({ sfxPreset: event.target.value })}>{sfxPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                  <label className="wide">Nhạc nền tự giảm âm (BGM)<select value={bgmPreset} onChange={event => changeVideoPreference({ bgmPreset: event.target.value })}>{bgmPresets.map(item => <option key={item.id} value={item.id}>{item.vi}</option>)}</select></label>
                </div>
              </div>
            </>
          )}
        </div>

        <aside className="local-p1-studio-preview" aria-label="Xem trước khung hình">
          {(() => {
            const pvPlans = resolvePreviewScenePlans(sceneDrafts);
            const activePlan = pvPlans[previewSceneIndex] ?? pvPlans[0] ?? { layout: "hero-hook", surface: "base" as const, statValue: null };
            const pvLayout = activePlan.layout;
            const pvSurface = activePlan.surface;
            const pvStat = activePlan.statValue;
            const surf = resolvePreviewSurface(bgColor, accentColor, cardColor, pvSurface);
            const pvBg = surf.bg;
            const pvAccent = surf.accent;
            const pvCard = surf.card;
            const activeScene = sceneDrafts[previewSceneIndex] ?? sceneDrafts[0];
            const selectedAssetIndex = activeScene?.assetId ? assets.findIndex(asset => text(asset.asset_id) === activeScene.assetId) : -1;
            const previewAsset = selectedAssetIndex >= 0 ? assets[selectedAssetIndex] : undefined;
            const isLightBg = hexLuminance(pvBg) > 0.42;
            const isOffset = template === "offset-shadow";
            const isOffsetLite = template === "offset-shadow-lite";
            const isSocial = template === "social-media";
            const isReviewPro = template === "review-pro";
            const isKinetic = template === "kinetic-promo";
            const isModular = template === "modular-saas";
            const isStomp = template === "stomp-typo";
            const isSwiss = template === "swiss-lab";
            const textColor = contrastOn(pvBg);
            const cardText = contrastOn(pvCard);
            const cardMatchesAccent = contrastRatioHex(pvCard, pvAccent) < 2.2;
            const pvCardAccent = cardMatchesAccent ? cardText : pvAccent;
            const rawBadgeBg = hexLuminance(pvAccent) < 0.65 ? pvAccent : (isSocial ? "#5B5CE6" : "#111827");
            const badgeBg = cardMatchesAccent ? cardText : rawBadgeBg;
            const badgeFg = cardMatchesAccent ? pvCard : contrastOn(rawBadgeBg);
            const borderColor = (isOffset || isOffsetLite) ? (isLightBg ? "#111827" : "#0B0E11") : pvAccent;
            const shadowColor = isLightBg ? "#111827" : "#05070D";
            const sampleCaption = (activeScene?.subtitle || description || "Lời giới thiệu sản phẩm.").split(/\s+/).slice(0, 6).join(" ");
            const captionWords = sampleCaption.split(/\s+/).filter(Boolean);
            const activeWordIndex = Math.max(0, Math.min(captionWords.length - 1, Math.floor(captionWords.length / 2)));
            const hlBoxColor = isOffsetLite ? "#FACC15" : pvAccent;
            const hlBoxFg = contrastOn(hlBoxColor);
            let host = name || "reviewlab";
            try { if (url) host = new URL(url).hostname.replace(/^www\./, ""); } catch {}
            const stepCount = Math.max(1, sceneDrafts.length);
            const stepNum = Math.min(stepCount, previewSceneIndex + 1);
            const badgeTilt = stepNum % 2 === 1 ? "-3deg" : "3deg";
            const pvHighlights = activeScene?.highlights?.length ? activeScene.highlights.slice(0, 2) : [activeScene?.headline || description || "Tính năng nổi bật của sản phẩm"];
            const mediaEl = previewAsset && session.crawlJobId ? (
              isVideoAsset(previewAsset)
                ? <video muted autoPlay loop playsInline preload="metadata" src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${selectedAssetIndex}`)} />
                : <img width={1280} height={720} src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${selectedAssetIndex}`)} alt="Tư liệu sản phẩm trong template" />
            ) : null;
            const pvCardStyle = isOffset || isOffsetLite
              ? { background: pvCard, color: cardText, border: `2.5px solid ${borderColor}`, boxShadow: `5px 5px 0 ${shadowColor}`, borderRadius: isOffsetLite ? "10px" : "6px" }
              : isSocial
                ? { background: pvCard, color: cardText, border: "1px solid rgba(15,23,42,0.12)", boxShadow: "0 12px 26px rgba(15,18,28,0.16)", borderRadius: "13px" }
                : { background: pvCard, color: cardText, border: `1px solid ${isLightBg ? "rgba(15,23,42,0.14)" : "rgba(255,255,255,0.16)"}`, boxShadow: "0 12px 26px rgb(0 0 0 / .32)", borderRadius: "9px" };
            const activeModPal = MODULAR_PALETTE_PRESETS.find(p => p.id === modularPalette) ?? MODULAR_PALETTE_PRESETS[0];
            const activeModScene = modularScenes[modularPreviewIdx] ?? modularScenes[0];
            const activeModSum = activeModScene ? readModularSceneSummary(activeModScene) : null;
            const activeKinTheme = KINETIC_THEME_PRESETS.find(t => t.id === kineticTheme) ?? KINETIC_THEME_PRESETS[0];
            const kinPrimary = (kineticTheme === "brand-glow" && kineticBrandColor) ? kineticBrandColor : activeKinTheme.primary;
            const activeKinBeat = kineticScenes[kineticPreviewIdx] ?? kineticScenes[0];
            const activeKinSum = activeKinBeat ? readKineticBeatSummary(activeKinBeat) : null;
            const isKinWhiteBeat = activeKinBeat ? KINETIC_WHITE_BEAT_TYPES.has(activeKinBeat.type) : false;
            const activeStompPal = STOMP_PALETTE_PRESETS.find(p => p.id === stompPalette) ?? STOMP_PALETTE_PRESETS[0];
            const stompAccentHex = (stompPalette === "brand-stomp" && stompBrandColor) ? stompBrandColor : activeStompPal.accent;
            const activeStompBeat = stompScenes[stompPreviewIdx] ?? stompScenes[0];
            const activeStompSum = activeStompBeat ? readStompBeatSummary(activeStompBeat) : null;
            const stompSlot = String(activeStompBeat?.data?.color_slot ?? (activeStompBeat?.type === "black_flash_lockup" ? "black" : "light"));
            const stompBgHex = activeStompBeat?.type === "black_flash_lockup"
              ? "#000000"
              : stompSlot === "dark"
                ? activeStompPal.dark
                : stompSlot === "accent"
                  ? stompAccentHex
                  : activeStompPal.light;
            const stompInkHex = activeStompBeat?.type === "black_flash_lockup"
              ? "#FFFFFF"
              : stompSlot === "dark"
                ? (stompPalette === "brand-stomp" ? "#FFFFFF" : activeStompPal.inkDark)
                : stompSlot === "accent"
                  ? (stompPalette === "brand-stomp" ? contrastOn(stompAccentHex) : activeStompPal.inkAccent)
                  : (stompPalette === "brand-stomp" ? stompAccentHex : activeStompPal.inkLight);
            const stompSlashWords = (activeStompBeat?.type === "slash_swap" || activeStompBeat?.type === "split_clap")
              ? {
                before: String(activeStompBeat.data?.word_before ?? activeStompBeat.data?.word ?? "CŨ"),
                after: String(activeStompBeat.data?.word_after ?? activeStompBeat.data?.sub ?? "MỚI"),
              }
              : null;
            const activeSwissPal = SWISS_PALETTE_PRESETS.find(p => p.id === swissPalette) ?? SWISS_PALETTE_PRESETS[0];
            const swissAccentHex = (swissPalette === "brand-lab" && swissBrandColor) ? swissBrandColor : activeSwissPal.accent;
            const activeSwissScene = swissScenes[swissPreviewIdx] ?? swissScenes[0];
            const activeSwissSum = activeSwissScene ? readSwissSceneSummary(activeSwissScene) : null;
            const swissSurface = String(activeSwissScene?.data?.surface ?? "dark");
            const swissBgHex = swissSurface === "accent"
              ? swissAccentHex
              : swissSurface === "paper"
                ? activeSwissPal.paper
                : activeSwissPal.dark;
            const swissInkHex = swissSurface === "accent"
              ? (swissPalette === "brand-lab" ? contrastOn(swissAccentHex) : activeSwissPal.inkAccent)
              : swissSurface === "paper"
                ? activeSwissPal.inkPaper
                : activeSwissPal.inkDark;
            const effectivePreviewRatio = isModular && !modularAllowPortrait ? "16:9" : ratio;
            const creativePreview = creativeSpec && getTemplatePreview(
              creativeSpec.id,
              effectivePreviewRatio === "16:9" ? "16:9" : "9:16",
            );
            const modBgImage = modularTexture === "clean"
              ? "none"
              : modularTexture === "dots"
                ? `radial-gradient(${activeModPal.dark ? "rgba(248,250,252,0.22)" : "rgba(17,19,21,0.18)"} 1.5px, transparent 1.5px)`
                : `linear-gradient(to right, ${activeModPal.dark ? "rgba(248,250,252,0.08)" : "rgba(17,19,21,0.06)"} 1px, transparent 1px), linear-gradient(to bottom, ${activeModPal.dark ? "rgba(248,250,252,0.08)" : "rgba(17,19,21,0.06)"} 1px, transparent 1px)`;
            return <>
          <div className="local-p1-preview-bar">
            <strong>Xem trước</strong>
            <span>
              {TEMPLATE_CATALOG.find(item => item.id === template)?.name ?? template} · {effectivePreviewRatio} ·{" "}
              <b className="local-p1-pv-layout-chip">
                {creativeSpec || useRecordedPreview ? t("Video mẫu", "Template demo") : isModular
                  ? (activeModScene ? (MODULAR_SCENE_LABELS[activeModScene.type] ?? activeModScene.type) : activeModPal.name)
                  : isKinetic
                    ? (activeKinBeat ? (KINETIC_SCENE_LABELS[activeKinBeat.type] ?? activeKinBeat.type) : activeKinTheme.name)
                    : isStomp
                      ? (activeStompBeat ? (STOMP_SCENE_LABELS[activeStompBeat.type] ?? activeStompBeat.type) : activeStompPal.name)
                      : isSwiss
                        ? (activeSwissScene ? (SWISS_SCENE_LABELS[activeSwissScene.type] ?? activeSwissScene.type) : activeSwissPal.name)
                        : (LAYOUT_SHORT_LABELS[pvLayout] ?? pvLayout)}
              </b>
            </span>
          </div>
          {!creativeSpec && !useRecordedPreview && (isModular ? (
            !!modularScenes.length && (
              <div className="local-p1-preview-tabs">
                {modularScenes.map((sc, idx) => (
                  <button key={sc.id} type="button" className={modularPreviewIdx === idx ? "active" : ""} onClick={() => setModularPreviewIdx(idx)}>
                    Cảnh {idx + 1}
                  </button>
                ))}
              </div>
            )
          ) : isKinetic ? (
            !!kineticScenes.length && (
              <div className="local-p1-preview-tabs">
                {kineticScenes.map((sc, idx) => (
                  <button key={sc.id} type="button" className={kineticPreviewIdx === idx ? "active" : ""} onClick={() => setKineticPreviewIdx(idx)}>
                    Beat {idx + 1}
                  </button>
                ))}
              </div>
            )
          ) : isStomp ? (
            !!stompScenes.length && (
              <div className="local-p1-preview-tabs">
                {stompScenes.map((sc, idx) => (
                  <button key={sc.id} type="button" className={stompPreviewIdx === idx ? "active" : ""} onClick={() => setStompPreviewIdx(idx)}>
                    Beat {idx + 1}
                  </button>
                ))}
              </div>
            )
          ) : isSwiss ? (
            !!swissScenes.length && (
              <div className="local-p1-preview-tabs">
                {swissScenes.map((sc, idx) => (
                  <button key={sc.id} type="button" className={swissPreviewIdx === idx ? "active" : ""} onClick={() => setSwissPreviewIdx(idx)}>
                    {String(idx).padStart(2, "0")}
                  </button>
                ))}
              </div>
            )
          ) : (
            !!sceneDrafts.length && (
              <div className="local-p1-preview-tabs">
                {sceneDrafts.map((scene, idx) => <button key={scene.id} type="button" className={previewSceneIndex === idx ? "active" : ""} onClick={() => setPreviewSceneIndex(idx)}>Cảnh {idx + 1}</button>)}
              </div>
            )
          ))}

          {creativeSpec && creativePreview ? (
            <div className={`local-p1-creative-preview ${creativePreview.previewOrientation}`}>
              <video key={creativePreview.videoUrl} src={creativePreview.videoUrl} poster={creativePreview.posterUrl}
                width={creativePreview.previewWidth} height={creativePreview.previewHeight} controls muted playsInline preload="metadata"
                aria-label={t(`Video mẫu ${creativeSpec.name}`, `${creativeSpec.name} sample video`)} />
              <p>{t("Video mẫu minh họa. Video xuất sẽ dùng thông tin và tư liệu sản phẩm của bạn.", "Sample video. Your export uses your product information and media.")}</p>
            </div>
          ) : useRecordedPreview && chosenTemplatePreview ? (
            <div className={`local-p1-creative-preview ${chosenTemplatePreview.previewOrientation}`}>
              <video key={template} src={chosenTemplatePreview.videoUrl} poster={chosenTemplatePreview.posterUrl}
                controls muted playsInline preload="metadata" aria-label={t("Video mẫu", "Template demo")} />
            </div>
          ) : <div
            key={`${template}-${isModular ? `${modularPreviewIdx}-${modularPalette}-${modularTexture}` : isKinetic ? `${kineticPreviewIdx}-${kineticTheme}` : isStomp ? `${stompPreviewIdx}-${stompPalette}` : isSwiss ? `${swissPreviewIdx}-${swissPalette}` : `${previewSceneIndex}-${pvLayout}-${captionStyle}`}`}
            className={`local-p1-template-preview ${template} layout-${pvLayout} ${effectivePreviewRatio === "9:16" ? "portrait" : "landscape"}`}
            style={{
              backgroundColor: isSwiss ? swissBgHex : isStomp ? stompBgHex : isKinetic ? (isKinWhiteBeat ? "#FFFFFF" : activeKinTheme.swatches[0]) : isModular ? activeModPal.paper : pvBg,
              backgroundImage: (isStomp || isSwiss)
                ? "none"
                : isKinetic
                  ? (isKinWhiteBeat
                    ? "none"
                    : `radial-gradient(circle at 30% 25%, ${kinPrimary}E8 0%, transparent 56%), radial-gradient(circle at 75% 74%, ${activeKinTheme.dark}EE 0%, transparent 58%), radial-gradient(circle at 20% 82%, ${kinPrimary}99 0%, transparent 48%)`)
                  : isModular
                    ? modBgImage
                    : isOffsetLite
                      ? `linear-gradient(to bottom, transparent 62%, rgba(7,12,14,0.82) 100%), radial-gradient(${isLightBg ? "rgba(17,24,39,0.12)" : "rgba(255,255,255,0.12)"} 1px, transparent 1px)`
                      : isOffset
                        ? `radial-gradient(${isLightBg ? "rgba(17,24,39,0.13)" : "rgba(255,255,255,0.14)"} 1px, transparent 1px)`
                        : isSocial
                          ? `linear-gradient(to right, ${isLightBg ? "rgba(15,23,42,0.06)" : "rgba(255,255,255,0.08)"} 1px, transparent 1px), linear-gradient(to bottom, ${isLightBg ? "rgba(15,23,42,0.06)" : "rgba(255,255,255,0.08)"} 1px, transparent 1px)`
                          : `radial-gradient(circle at ${pvSurface === "inverted" ? "24% 22%" : "78% 18%"}, ${pvAccent}26, transparent 52%), radial-gradient(rgba(255,255,255,0.07) 1px, transparent 1px)`,
              backgroundSize: (isStomp || isSwiss) ? "auto" : isKinetic ? "140% 140%" : isModular ? (modularTexture === "dots" ? "14px 14px" : "16px 16px") : isOffsetLite ? "100% 100%, 14px 14px" : isOffset ? "12px 12px" : isSocial ? "22px 22px" : "100% 100%, 16px 16px",
              color: isSwiss ? swissInkHex : isStomp ? stompInkHex : isKinetic ? (isKinWhiteBeat ? "#111315" : "#FFFFFF") : isModular ? activeModPal.ink : textColor,
            }}
          >
            {isModular ? (
              <div className={`local-p1-ms-stage ${activeModPal.dark ? "is-dark" : ""}`}>
                <i className="local-p1-ms-shape s1" style={{ background: activeModPal.swatches[2] }} aria-hidden="true" />
                <i className="local-p1-ms-shape s2" style={{ background: (modularPalette === "brand-adaptive" && modularBrandColor) ? modularBrandColor : activeModPal.swatches[1] }} aria-hidden="true" />
                <i className="local-p1-ms-shape s3" style={{ background: activeModPal.swatches[3] }} aria-hidden="true" />
                <i className="local-p1-ms-shape s4" style={{ background: activeModPal.swatches[0] }} aria-hidden="true" />
                <span className="local-p1-ms-tag" style={{ background: activeModPal.swatches[0] }}>
                  {activeModPal.name.toUpperCase()} · {modularTempo} BPM · NO TTS
                </span>
                <div className="local-p1-ms-modal">
                  <small>{activeModSum?.secondary || `Introducing ${name || host}`}</small>
                  <strong>{activeModSum?.primary || name || "Đang chờ AI tạo kịch bản…"}</strong>
                </div>
                <div className="local-p1-ms-tree">
                  <b className="g" style={{ background: (modularPalette === "brand-adaptive" && modularBrandColor) ? modularBrandColor : activeModPal.swatches[1] }}>{modularIntro.toUpperCase()}</b>
                  <b className="b" style={{ background: activeModPal.swatches[3] }}>{modularOutro.toUpperCase()}</b>
                </div>
              </div>
            ) : isKinetic ? (
              <div className="local-p1-kp-stage">
                <span
                  className="local-p1-kp-tag"
                  style={isKinWhiteBeat ? { background: "rgba(17,19,21,0.08)", borderColor: "rgba(17,19,21,0.18)", color: kinPrimary } : undefined}
                >
                  {isKinWhiteBeat ? "WHITE FLASH BEAT" : `${activeKinTheme.name.toUpperCase()} · ${kineticAudioMode === "music-sfx" ? "MUSIC+SFX" : "TTS"}`}
                </span>
                <div className="local-p1-kp-headline" style={{ color: isKinWhiteBeat ? "#111315" : "#FFFFFF" }}>
                  {activeKinSum?.secondary && <span>{activeKinSum.secondary}</span>}
                  <em style={{ color: isKinWhiteBeat ? "#FFFFFF" : kinPrimary, background: isKinWhiteBeat ? kinPrimary : "#FFFFFF" }}>
                    {activeKinSum?.primary || name || "Bắt Đầu"}
                  </em>
                </div>
                {!isKinWhiteBeat && (
                  <div className="local-p1-kp-wave" aria-hidden="true">
                    <i style={{ color: kinPrimary }}>{activeKinBeat ? `${activeKinBeat.min_duration_s.toFixed(1)}s` : "2.2s"}</i>
                  </div>
                )}
              </div>
            ) : isStomp ? (
              <div className="local-p1-stomp-stage" style={{ color: stompInkHex }}>
                <span className="local-p1-stomp-meta" style={{ borderColor: `${stompInkHex}40`, color: stompInkHex }}>
                  {activeStompPal.name.toUpperCase()}
                  {stompVariation ? ` · ${(STOMP_VISUAL_STYLE_LABELS[stompVariation.visual_style] ?? stompVariation.visual_style).toUpperCase()}` : ""}
                  {" "}· {stompTempo} BPM
                </span>
                {activeStompBeat?.type === "micro_echo_word" && (
                  <>
                    <span className="local-p1-stomp-micro t">{activeStompSum?.primary || "STOMP"}</span>
                    <span className="local-p1-stomp-micro bl">{activeStompSum?.primary || "STOMP"}</span>
                    <span className="local-p1-stomp-micro br">{activeStompSum?.primary || "STOMP"}</span>
                  </>
                )}
                {activeStompBeat?.type === "echo_stack" ? (
                  <div className="local-p1-stomp-stack">
                    <span className="hollow" style={{ WebkitTextStrokeColor: stompInkHex }}>{activeStompSum?.primary || "STOMP"}</span>
                    <span className="solid">{activeStompSum?.primary || "STOMP"}</span>
                    <span className="hollow" style={{ WebkitTextStrokeColor: stompInkHex }}>{activeStompSum?.primary || "STOMP"}</span>
                  </div>
                ) : (activeStompBeat?.type === "slash_swap" || activeStompBeat?.type === "split_clap") && stompSlashWords ? (
                  <div className="local-p1-stomp-slash">
                    <small>{stompSlashWords.before}</small>
                    <i style={{ background: stompInkHex }} aria-hidden="true" />
                    <em>{stompSlashWords.after}</em>
                  </div>
                ) : activeStompBeat?.type === "black_flash_lockup" ? (
                  <div className="local-p1-stomp-lockup">
                    <strong>{activeStompSum?.primary || (name || "BRAND").toUpperCase()}</strong>
                    <span>{activeStompSum?.secondary || host.toUpperCase()}</span>
                  </div>
                ) : (
                  <strong className="local-p1-stomp-word">
                    {activeStompSum?.primary || (name || "STOMP").toUpperCase()}
                  </strong>
                )}
              </div>
            ) : isSwiss ? (
              <div className="local-p1-swiss-stage" style={{ color: swissInkHex }}>
                <div className="local-p1-swiss-hud-top">
                  <span>{(name || "SHOWREEL").toUpperCase().slice(0, 10)} &apos;26</span>
                  <span>00:00:{String(Math.min(14, swissPreviewIdx * 2)).padStart(2, "0")}:12</span>
                </div>
                <div className="local-p1-swiss-body">
                  <em className="local-p1-swiss-kicker" style={{ color: swissSurface === "accent" ? swissInkHex : swissAccentHex }}>
                    {SWISS_SCENE_LABELS[activeSwissScene?.type ?? "init_radar"] ?? "SWISS LAB"}
                  </em>
                  <strong className="local-p1-swiss-main">
                    {activeSwissSum?.primary || (name || "SWISS LAB").toUpperCase()}
                  </strong>
                  {activeSwissSum?.secondary && (
                    <small className="local-p1-swiss-sub">{activeSwissSum.secondary}</small>
                  )}
                </div>
                <div className="local-p1-swiss-hud-bot">
                  <span>{String(swissPreviewIdx).padStart(2, "0")}/{String(Math.max(1, swissScenes.length - 1)).padStart(2, "0")}</span>
                  <span>● {swissTempo} BPM</span>
                </div>
                <div className="local-p1-swiss-rail" aria-hidden="true">
                  <i style={{ width: `${Math.round(((swissPreviewIdx + 1) / Math.max(1, swissScenes.length)) * 100)}%`, background: swissSurface === "accent" ? "#111111" : swissAccentHex }} />
                </div>
              </div>
            ) : <>
            <div className={`local-p1-pv-segments ${isSocial ? "is-story" : ""}`}>
              {Array.from({ length: stepCount }, (_, i) => {
                const isCompleted = i < stepNum - 1;
                const isCurrent = i === stepNum - 1;
                const trackBg = isLightBg ? "rgba(17,24,39,0.14)" : "rgba(255,255,255,0.20)";
                const doneBg = isSocial ? textColor : pvAccent;
                return (
                  <i key={i} style={{ background: isCompleted ? doneBg : trackBg }}>
                    {isCurrent && <b className="local-p1-pv-seg-fill" style={{ background: pvAccent }} />}
                  </i>
                );
              })}
            </div>
            {isOffset && <div className="local-p1-pv-meta">
              <span className="local-p1-pv-brand" style={{ background: pvCard, color: cardText, border: `2px solid ${borderColor}`, boxShadow: `3px 3px 0 ${shadowColor}` }}>
                <i style={{ background: pvCardAccent }} />{host}
              </span>
              <span className="local-p1-pv-step" style={{ background: badgeBg, color: badgeFg, border: `2px solid ${borderColor}`, boxShadow: `3px 3px 0 ${shadowColor}` }}>
                {String(stepNum).padStart(2, "0")} / {String(stepCount).padStart(2, "0")}
              </span>
            </div>}
            {isOffsetLite && (pvLayout === "hero-hook" || pvLayout === "cta-closer" || pvLayout === "split-checklist") && <div className="local-p1-ol-top">
              <div className="local-p1-ol-num-wrap">
                <span className="local-p1-ol-num" style={{ WebkitTextStrokeColor: isLightBg ? "#0b0e11" : "#f8fafc" }}>{String(stepNum).padStart(2, "0")}</span>
                <span className="local-p1-ol-dash"><i style={{ background: isLightBg ? "#0b0e11" : "#f8fafc" }} /><b style={{ background: isLightBg ? "#0b0e11" : "#f8fafc" }} /></span>
              </div>
              <div className="local-p1-ol-badge" aria-hidden="true">
                <span>✦</span>
                <i style={{ background: pvAccent }}>★</i>
              </div>
            </div>}

            {pvLayout === "cta-closer" || (!previewAsset && pvLayout !== "stat-callout" && pvLayout !== "compare-pricing") ? (
              <div className={`local-p1-pv-center ${isOffset ? "is-stamp" : ""}`}>
                <div className="local-p1-pv-cta-card" style={pvCardStyle}>
                  {!isSocial && <span className="local-p1-pv-cta-ribbon" style={{ background: pvCardAccent }} />}
                  <span className={`local-p1-pv-badge ${isOffset ? "is-corner-pop" : ""}`} style={{ background: badgeBg, color: badgeFg, borderRadius: isSocial ? "999px" : "4px", border: isOffset ? `2px solid ${borderColor}` : "none", ...(isOffset ? { ["--badge-tilt" as string]: badgeTilt } : {}) }}>{isSocial ? `# ${activeScene?.badge || "TRẢI NGHIỆM"}` : (activeScene?.badge || "TRẢI NGHIỆM")}</span>
                  <strong>{activeScene?.headline || name || "Khám phá ngay"}</strong>
                  <span className="local-p1-pv-cta-btn" style={{ background: badgeBg, color: badgeFg, borderRadius: isSocial ? "999px" : "6px", border: isOffset ? `2px solid ${borderColor}` : "none", boxShadow: isOffset ? `3px 3px 0 ${shadowColor}` : "0 6px 14px rgb(0 0 0 / .22)" }}>Khám phá {name || host} →</span>
                </div>
              </div>
            ) : pvLayout === "stat-callout" ? (
              <div className="local-p1-pv-stack">
                <div className={`local-p1-pv-stat-box ${isOffset ? "is-stamp" : ""}`} style={pvCardStyle}>
                  <span className="local-p1-pv-badge" style={{ background: badgeBg, color: badgeFg }}>{activeScene?.badge || "SỐ LIỆU THẬT"}</span>
                  <strong className="local-p1-pv-stat-val" style={{ color: pvCardAccent }}>{pvStat || `${String(stepNum).padStart(2, "0")}/${String(stepCount).padStart(2, "0")}`}</strong>
                  <span className="local-p1-pv-stat-lbl">{activeScene?.headline || name}</span>
                </div>
                {mediaEl && <div className="local-p1-pv-card" style={pvCardStyle}><div className="local-p1-pv-media local-p1-pv-media-compact">{mediaEl}</div></div>}
              </div>
            ) : pvLayout === "compare-pricing" ? (
              <div className="local-p1-pv-stack">
                <strong className="local-p1-pv-headline" style={{ color: textColor }}>{activeScene?.headline || name}</strong>
                <div className="local-p1-pv-compare-grid">
                  <div className="local-p1-pv-compare-col" style={pvCardStyle}>
                    <span className="local-p1-pv-badge" style={{ background: "#111827", color: "#FFFFFF" }}>GÓI BẮT ĐẦU</span>
                    <p>{pvHighlights[0] || "Dùng thử miễn phí ngay"}</p>
                  </div>
                  <div className="local-p1-pv-compare-col" style={{ ...pvCardStyle, borderColor: pvAccent }}>
                    <span className="local-p1-pv-badge" style={{ background: pvAccent, color: contrastOn(pvAccent) }}>NÂNG CẤP PRO</span>
                    <p>{pvHighlights[1] || activeScene?.headline || "Mở khóa toàn bộ tính năng"}</p>
                  </div>
                </div>
                {mediaEl && <div className="local-p1-pv-card" style={pvCardStyle}><div className="local-p1-pv-media local-p1-pv-media-compact">{mediaEl}</div></div>}
              </div>
            ) : pvLayout === "split-checklist" ? (
              <div className="local-p1-pv-stack">
                <div className={`local-p1-pv-info-card local-p1-pv-checklist-top ${isOffset ? "is-stamp" : ""}`} style={pvCardStyle}>
                  <span className="local-p1-pv-kicker" style={{ color: pvAccent }}>◆ {(activeScene?.badge || "ĐIỂM NỔI BẬT").toUpperCase()}</span>
                  <strong className="local-p1-pv-headline" style={{ color: cardText }}>{activeScene?.headline || name}</strong>
                  {isOffsetLite && <span className="local-p1-ol-underline" style={{ background: pvAccent }} />}
                  <ul>{pvHighlights.map((pt, i) => <li key={i}><i style={{ background: badgeBg, color: badgeFg }}>✓</i><span>{pt}</span></li>)}</ul>
                </div>
                {mediaEl && <div className="local-p1-pv-card" style={pvCardStyle}><div className="local-p1-pv-media local-p1-pv-media-compact">{mediaEl}</div></div>}
              </div>
            ) : pvLayout === "browser-focus" && mediaEl ? (
              <div className="local-p1-pv-stack">
                <div className="local-p1-pv-focus-head">
                  <span className="local-p1-pv-badge" style={{ background: badgeBg, color: badgeFg }}>{activeScene?.badge || "DEMO"}</span>
                  <strong className="local-p1-pv-headline" style={{ color: textColor }}>{activeScene?.headline || name}</strong>
                </div>
                <div className={`local-p1-pv-card ${isReviewPro ? "is-review-pro" : ""}`} style={pvCardStyle}>
                  <div className={`local-p1-pv-chrome ${isReviewPro ? "has-sheen" : ""}`} style={{ background: pvCard, borderBottom: "1px solid rgba(15,23,42,0.10)" }}>
                    <div><i /><i /><i /></div>
                    <span style={{ color: cardText }}>{host}</span>
                    <b style={{ background: badgeBg, color: badgeFg }}>{previewAsset && isVideoAsset(previewAsset) ? "CLIP" : "DEMO"}</b>
                  </div>
                  <div className={`local-p1-pv-media local-p1-pv-focus-media ${isReviewPro ? "has-spotlight" : ""}`}>
                    {mediaEl}
                    {isReviewPro && <span className="local-p1-rp-ripple" style={{ color: pvAccent }} aria-hidden="true"><i /><b /></span>}
                  </div>
                </div>
              </div>
            ) : isOffsetLite ? (
              <div className="local-p1-pv-center">
                <div className="local-p1-ol-card" style={pvCardStyle}>
                  <span className="local-p1-ol-kicker">{(activeScene?.badge || "ĐIỂM NỔI BẬT").toUpperCase()}</span>
                  <strong className="local-p1-ol-headline" style={{ color: cardText }}>{activeScene?.headline || name || "Sản phẩm của bạn"}</strong>
                  <span className="local-p1-ol-underline" style={{ background: pvAccent }} />
                  {pvHighlights[0] && <p className="local-p1-ol-sub">{pvHighlights[0]}</p>}
                  {mediaEl && <div className="local-p1-pv-media local-p1-ol-media">{mediaEl}</div>}
                </div>
              </div>
            ) : isSocial && mediaEl ? <>
              <div className="local-p1-sm-micro">
                <span>Daily Product Story</span>
                <span>Review Poster</span>
              </div>
              <div className="local-p1-sm-hero">
                <strong className="local-p1-pv-headline" style={{ color: textColor }}>{activeScene?.headline || name || "Sản phẩm của bạn"}</strong>
                <div className="local-p1-sm-hero-right">
                  <span className="local-p1-sm-url-pill" style={{ background: textColor, color: pvBg }}>https://{host}</span>
                  <span className="local-p1-sm-count" style={{ color: textColor }}>{String(stepNum).padStart(2, "0")}/{String(stepCount).padStart(2, "0")} ↖</span>
                </div>
              </div>
              <div className="local-p1-pv-center">
                <div className="local-p1-pv-card local-p1-sm-post" style={pvCardStyle}>
                  <div className="local-p1-sm-post-head">
                    <div className="local-p1-sm-user">
                      <span className="local-p1-ig-ring"><i style={{ background: cardText, color: pvCard }}>{(name || host)[0]?.toUpperCase() || "R"}</i></span>
                      <strong style={{ color: cardText }}>{host} <b>✓</b></strong>
                    </div>
                    <span className="local-p1-sm-dots">⋮</span>
                  </div>
                  <div className="local-p1-pv-media local-p1-sm-media">{mediaEl}</div>
                  <div className="local-p1-sm-post-bar">
                    <span>
                      <span className="local-p1-sm-heart-wrap" aria-hidden="true">
                        <b className="local-p1-sm-heart-main">♥</b>
                        <i className="local-p1-sm-heart-float f1">♥</i>
                        <i className="local-p1-sm-heart-float f2">♥</i>
                        <i className="local-p1-sm-heart-float f3">♥</i>
                      </span>
                      💬 ✈
                    </span>
                    <em className="local-p1-sm-script">Tap here</em>
                    <span>🔖</span>
                  </div>
                </div>
              </div>
              <div className="local-p1-sm-editorial">
                <strong style={{ color: textColor }}>{activeScene?.badge || "NỔI BẬT"}</strong>
                <p style={{ color: textColor }}>{pvHighlights.join(". ")}</p>
              </div>
            </> : <>
              <div
                className={`local-p1-pv-title-card ${isOffset ? "is-stamp" : ""}`}
                style={isOffset ? { ...pvCardStyle, borderLeft: `6px solid ${pvAccent}` } : undefined}
              >
                <span
                  className={`local-p1-pv-badge ${isOffset ? "is-corner-pop" : ""}`}
                  style={{
                    background: badgeBg,
                    color: badgeFg,
                    borderRadius: "4px",
                    border: isOffset ? `2px solid ${borderColor}` : "none",
                    boxShadow: isOffset ? `3px 3px 0 ${shadowColor}` : "none",
                    ...(isOffset ? { ["--badge-tilt" as string]: badgeTilt } : {}),
                  }}
                >
                  {activeScene?.badge || TEMPLATE_CATALOG.find(item => item.id === template)?.badge || "ĐIỂM NỔI BẬT"}
                </span>
                <strong className="local-p1-pv-headline" style={{ color: isOffset ? cardText : textColor }}>{activeScene?.headline || name || "Sản phẩm của bạn"}</strong>
              </div>
              {mediaEl && <div className={`local-p1-pv-center ${isOffset ? "is-stamp" : ""}`}>
                <div className={`local-p1-pv-card ${isOffset ? "is-stamp-card" : ""} ${isReviewPro ? "is-review-pro" : ""}`} style={pvCardStyle}>
                  <div className={`local-p1-pv-chrome ${isReviewPro ? "has-sheen" : ""}`} style={{ background: pvCard, borderBottom: isOffset ? `2px solid ${borderColor}` : "1px solid rgba(255,255,255,0.08)" }}>
                    <div><i /><i /><i /></div>
                    <span style={{ color: cardText }}>{host}</span>
                    <b style={{ background: badgeBg, color: badgeFg }}>{previewAsset && isVideoAsset(previewAsset) ? "CLIP" : "WEB"}</b>
                  </div>
                  <div className={`local-p1-pv-media ${isReviewPro ? "has-spotlight" : ""}`}>
                    {mediaEl}
                    {isReviewPro && <span className="local-p1-rp-ripple" style={{ color: pvAccent }} aria-hidden="true"><i /><b /></span>}
                  </div>
                </div>
              </div>}
            </>}

            <div className="local-p1-pv-bottom">
              {captionStyle === "highlight-box" ? (
                <span
                  className="local-p1-pv-caption is-highlight-box"
                  style={{
                    boxShadow: isOffset ? `3px 3px 0 ${isLightBg ? "#000000" : pvAccent}` : "none",
                  }}
                >
                  {captionWords.map((w, idx) => (
                    <span
                      key={`${w}-${idx}`}
                      className={idx === activeWordIndex ? "local-p1-cap-hl-word" : undefined}
                      style={idx === activeWordIndex ? { background: hlBoxColor, color: hlBoxFg } : undefined}
                    >
                      {w}{idx < captionWords.length - 1 ? " " : ""}
                    </span>
                  ))}
                </span>
              ) : captionStyle === "karaoke-pop" ? (
                <span className="local-p1-pv-caption is-karaoke-pop">
                  {captionWords.map((w, idx) => (
                    <span
                      key={`${w}-${idx}`}
                      className={idx === activeWordIndex ? "local-p1-cap-karaoke-word" : undefined}
                      style={idx === activeWordIndex ? { color: isOffsetLite ? "#FACC15" : pvAccent } : undefined}
                    >
                      {w}{idx < captionWords.length - 1 ? " " : ""}
                    </span>
                  ))}
                </span>
              ) : isOffsetLite ? (
                <span className="local-p1-ol-caption">
                  {captionWords.slice(0, -1).join(" ")}{captionWords.length > 1 ? " " : ""}
                  <em style={{ color: "#FACC15" }}>{captionWords.at(-1)}</em>
                </span>
              ) : (
                <span className="local-p1-pv-caption is-clean-minimal">
                  {captionWords.map((w, idx) => (
                    <span
                      key={`${w}-${idx}`}
                      style={idx === activeWordIndex ? { color: pvAccent } : undefined}
                    >
                      {w}{idx < captionWords.length - 1 ? " " : ""}
                    </span>
                  ))}
                </span>
              )}
            </div>
            </>}
          </div>}
          </>;
          })()}
          {(() => {
            const manualCost = estimateP1VideoTokens({
              template,
              duration: resolveTemplateDuration(template, requestedDuration),
              resolution,
            });
            const insufficientManual = Boolean(studioUser && manualCost > studioUser.tokens);
            const manualPaused = Boolean(studioUser && !studioUser.active);
            return <>
              <button
                type="button"
                className="primary-button local-p1-render-cta"
                onClick={render}
                disabled={busy || designLoading || modularLoading || kineticLoading || stompLoading || swissLoading || insufficientManual || manualPaused}
              >
                Tạo video MP4 ({manualCost.toLocaleString("vi-VN")} token) →
              </button>
              {insufficientManual && studioUser && (
                <p role="alert" className="studio-error">
                  Không đủ token (cần {manualCost.toLocaleString("vi-VN")} token, hiện còn {studioUser.tokens.toLocaleString("vi-VN")} token).
                </p>
              )}
            </>;
          })()}
        </aside>
      </div>

      {templateCapability(template).usesSceneEditor && (
      <details className="local-p1-disclosure local-p1-storyboard-wrap">
        <summary>Chỉnh chi tiết từng cảnh ({sceneDrafts.length} cảnh · tùy chọn)</summary>
        <div className="local-p1-storyboard">
          {sceneDrafts.map((scene, index) => {
            const assetIndex = assets.findIndex(asset => text(asset.asset_id) === scene.assetId);
            const selectedAsset = assetIndex >= 0 ? assets[assetIndex] : undefined;
            const preview = assetIndex >= 0 && session.crawlJobId ? (isVideoAsset(selectedAsset) ? <video controls muted playsInline preload="metadata" src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${assetIndex}`)} /> : (<img width={1280} height={720} src={mediaUrl(`/api/p1/jobs/${session.crawlJobId}/assets/${assetIndex}`)} alt={`Xem trước ${scene.id}`} />)) : <span>Thẻ CTA (không dùng ảnh)</span>;
            return <article key={scene.id}>
              <div className="local-p1-storyboard-preview">{preview}</div>
              <div className="local-p1-storyboard-fields">
                <div className="local-p1-sb-head">
                  <strong>Cảnh {index + 1}</strong>
                  <div>
                    <button type="button" className="text-button" onClick={() => setPreviewSceneIndex(index)}>Xem trước</button>
                    <button type="button" className="text-button" onClick={() => moveScene(index, -1)} disabled={index === 0}>↑</button>
                    <button type="button" className="text-button" onClick={() => moveScene(index, 1)} disabled={index === sceneDrafts.length - 1}>↓</button>
                  </div>
                </div>
                <div className="local-p1-grid">
                  <label className="local-p1-field"><span>Nhãn (Badge)</span><input value={scene.badge} maxLength={24} onChange={event => updateScene(scene.id, { badge: event.target.value })} /></label>
                  <label className="local-p1-field"><span>Tiêu đề ngắn</span><input value={scene.headline} maxLength={72} onChange={event => updateScene(scene.id, { headline: event.target.value })} /></label>
                </div>
                <label className="local-p1-field"><span>Điểm nổi bật (tối đa 2 dòng)</span><textarea rows={2} value={scene.highlights.join("\n")} onChange={event => updateScene(scene.id, { highlights: event.target.value.split("\n").map(line => line.trim()).filter(Boolean).slice(0, 2) })} placeholder="Mỗi dòng 1 ý ngắn…" /></label>
                <div className="local-p1-grid">
                  <label className="local-p1-field"><span>Hình / clip</span><select value={scene.assetId} onChange={event => updateScene(scene.id, { assetId: event.target.value })}><option value="">Thẻ CTA (không dùng ảnh)</option>{assets.map(asset => <option key={text(asset.asset_id)} value={text(asset.asset_id)}>{text(asset.kind) === "screen_recording" ? "▶ Clip · " : "Ảnh · "}{text(asset.label) ? `${text(asset.label)} (${text(asset.asset_id)})` : text(asset.asset_id)}</option>)}</select></label>
                  <label className="local-p1-field"><span>Bố cục cảnh</span><select value={scene.layout || "auto"} onChange={event => updateScene(scene.id, { layout: event.target.value })}>{sceneLayoutOptions.map(opt => <option key={opt.id} value={opt.id}>{opt.vi}</option>)}</select></label>
                </div>
                <div className="local-p1-grid">
                  <label className="local-p1-field"><span>Chuyển động</span><select value={scene.motion} disabled={isVideoAsset(selectedAsset) || !selectedAsset} onChange={event => updateScene(scene.id, { motion: event.target.value })}><option value="zoom_in">Zoom vào nhẹ</option><option value="zoom_out">Zoom ra nhẹ</option><option value="pan_left">Trượt sang trái</option><option value="pan_right">Trượt sang phải</option><option value="none">Đứng yên</option></select></label>
                  <label className="local-p1-field"><span>Chỉ số nổi bật <small>(tùy chọn)</small></span><input value={scene.statValue ?? ""} maxLength={16} placeholder="VD: 50M+, $0, 99%…" onChange={event => updateScene(scene.id, { statValue: event.target.value })} /></label>
                </div>
                <label className="local-p1-field"><span>Phụ đề</span><textarea rows={2} value={scene.subtitle} onChange={event => updateScene(scene.id, { subtitle: event.target.value })} /></label>
              </div>
            </article>;
          })}
        </div>
      </details>
      )}
    </section>}

    {!autoRunning && stage === "production" && session.videoJobId && <section className="local-p1-card local-p1-wait">
      <div className="local-p1-card-title">
        <span aria-hidden="true">5</span>
        <div>
          <h2 ref={stepHeadingRef} tabIndex={-1}>Đang dựng video MP4…</h2>
          <p>Hệ thống đang đọc lời thoại, ghép từng cảnh theo mẫu đã chọn và kiểm tra chất lượng đầu ra.</p>
        </div>
      </div>
      <div className="local-p1-pipeline"><span>Giọng đọc</span><i>→</i><span>Dựng cảnh</span><i>→</i><span>Xuất MP4</span><i>→</i><span>Kiểm tra</span></div>
    </section>}

    {cloudMedia.error && <p role="alert">{cloudMedia.error}</p>}
    {!autoRunning && stage === "done" && videoJob && <ManualVideoResult qa={qa} manifest={manifest} session={session} accessToken={cloudMedia.cloud ? null : accessToken} resolveMedia={cloudMedia.cloud ? mediaUrl : undefined} busy={busy} stepHeadingRef={stepHeadingRef} retryProduction={retryProduction} returnToScript={returnToScript} restartDiscovery={restartDiscovery} />}
  </div>;
}
