// Generated from worker/render/catalog.json. Run node scripts/sync-template-catalog.mjs
export const TEMPLATE_CATALOG = [
  {
    "id": "offset-shadow",
    "name": "Offset Shadow",
    "use": "Thẻ viền đậm, bóng cứng lệch góc, tự phối màu theo web",
    "badge": "OFFSET"
  },
  {
    "id": "offset-shadow-lite",
    "name": "Offset Shadow Lite",
    "use": "Số lớn rỗng viền, 1 thẻ trắng tâm điểm bóng cứng hút mắt",
    "badge": "LITE"
  },
  {
    "id": "social-media",
    "name": "Social Media",
    "use": "Instagram Story Poster nền ô vuông, khung Post nổi ♥ & editorial",
    "badge": "SOCIAL"
  },
  {
    "id": "review-pro",
    "name": "Review Pro",
    "use": "Khung trình duyệt macOS tối giản, tập trung vào ảnh & clip thao tác",
    "badge": "DEMO"
  },
  {
    "id": "kinetic-promo",
    "name": "Kinetic Promo",
    "use": "Motion graphics cường điệu, nền mesh động, chạy chữ kinetic, dải sóng KPI & kịch bản riêng",
    "badge": "MOTION"
  },
  {
    "id": "modular-saas",
    "name": "Modular SaaS",
    "use": "Bauhaus / Composer: Bento Grid, Prompt AI, biểu đồ, thuần nhạc + SFX (không TTS)",
    "badge": "SAAS"
  },
  {
    "id": "stomp-typo",
    "name": "Stomp Typo",
    "use": "Cắt siêu nhanh theo nhịp trống/vỗ tay ElevenLabs: chữ đơn IN HOA, chém chéo /, 6 hàng viền rỗng & 3 khối màu phẳng",
    "badge": "STOMP"
  },
  {
    "id": "swiss-lab",
    "name": "Swiss Motion Lab",
    "use": "Showreel kỹ thuật kiểu Thụy Sĩ 9:16: khung ngắm timecode, hạt 3D, băng chuyền thẻ 3D ảnh web, Bento KPI & nhịp 120 BPM",
    "badge": "SWISS"
  },
  {
    "id": "modular-composer",
    "name": "Modular Composer",
    "use": "Kho 14 scene xoay vòng chống trùng lặp (Text Punch, UI Showcase, Bento, Typing, Bar Chart, Overlay Clip WebM) + màu thương hiệu động & khóa nhịp TTS",
    "badge": "MODULAR"
  },
  {
    "id": "music-mv",
    "name": "Music MV · Rap Review",
    "use": "Bài hát rap/pop tự sáng tác bằng ElevenLabs Music (hoặc upload .mp3/.wav) + nhân vật 2D nhún nhịp, Karaoke từng từ & flashcard ảnh sản phẩm thật",
    "badge": "MUSIC MV"
  },
  {
    "id": "product-spotlight",
    "name": "Product Spotlight",
    "use": "Giới thiệu sản phẩm, tối đa 3 điểm nổi bật có thật và lời mời tìm hiểu; không tự bịa giá hay đánh giá.",
    "badge": "SPOTLIGHT"
  },
  {
    "id": "bento-saas-showcase",
    "name": "Bento SaaS Showcase",
    "use": "Các khối tính năng xuất hiện lệch nhịp quanh giao diện sản phẩm.",
    "badge": "SaaS"
  },
  {
    "id": "viral-screen-demo",
    "name": "Viral Screen Demo",
    "use": "Hook lớn, cận cảnh màn hình, con trỏ dẫn mắt và caption bật theo nhịp.",
    "badge": "Demo"
  },
  {
    "id": "cinematic-ai-launch",
    "name": "Cinematic AI Launch",
    "use": "Ánh sáng sân khấu, chữ mở dần và giao diện nổi trong không gian tối.",
    "badge": "Launch"
  },
  {
    "id": "before-after",
    "name": "Before & After",
    "use": "Hai ảnh người dùng xác nhận, thanh wipe đối chiếu và nhãn Trước / Sau rõ ràng.",
    "badge": "Comparison"
  },
  {
    "id": "premium-minimal",
    "name": "Premium Minimal",
    "use": "Bố cục editorial bất đối xứng, khoảng trắng rộng và ảnh chuyển chậm.",
    "badge": "Brand"
  },
  {
    "id": "prompt-to-result",
    "name": "Prompt to Result",
    "use": "Prompt được gõ lên màn hình rồi mở ảnh kết quả do người dùng chọn.",
    "badge": "AI workflow"
  }
] as const;

export const DEFAULT_P1_TEMPLATE = "offset-shadow";

export function resolveP1Template(id: string): typeof TEMPLATE_CATALOG[number]["id"] {
  return TEMPLATE_CATALOG.find(item => item.id === id)?.id ?? DEFAULT_P1_TEMPLATE;
}
