# Creative Template Library V1 trên P1

P1 giữ các template đang có, bao gồm Product Spotlight, và thêm sáu mẫu gốc từ
CodeCast: Bento SaaS Showcase, Viral Screen Demo, Cinematic AI Launch, Before & After,
Premium Minimal và Prompt to Result. Tại bước 5, sáu mẫu dùng cùng danh sách thẻ
và phát video minh họa trong khung xem trước. Video thật dùng PKB và ảnh sản phẩm.

`worker/render/creative_templates.json` là manifest của sáu mẫu, được kết hợp với
`catalog.json` của P1 ở API `GET /templates` và khi chạy
`node scripts/sync-template-catalog.mjs` trong frontend. Renderer dùng scene registry,
Modular Composer, Playwright và FFmpeg; các scene riêng không tham gia chọn cảnh cũ.
`POST /products/{id}/template-recommendations` cần xác thực và PKB version, trả
`source=ai` hoặc `source=rules` khi AI lỗi. Không có theo dõi trend tự động.

Before & After cần chọn hai ảnh khác nhau; Prompt to Result cần prompt và ảnh kết quả
ở chế độ thủ công. Mỗi mẫu hỗ trợ 9:16, 16:9 và audio voiceover hoặc music-sfx.
Preview trong `frontend/public/creative-templates` là video demo, không phải bản dựng
theo sản phẩm. Tài nguyên và code này do dự án tạo, không sao chép template thương mại.

Tham khảo: [Jitter](https://jitter.video/templates/),
[Remotion](https://www.remotion.dev/templates), [CapCut](https://www.capcut.com/templates),
[TikTok Creative Center](https://ads.tiktok.com/business/creativecenter/).

Kiểm tra: backend `pytest tests/api -q`, `pytest tests/test_creative_templates.py
tests/runner/test_creative_video.py -q`; frontend `corepack pnpm test` và
`corepack pnpm exec tsc --noEmit`. Render preview thử bằng
`python scripts/render_creative_previews.py --template cinematic-ai-launch --ratio 9:16`
trong worker; cần Playwright Chromium và FFmpeg.
