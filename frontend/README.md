# AI-review-FE

Web app của **AI Review Content Factory & Affiliate Network**: gồm landing page công khai, xác thực Supabase Auth, trang pipeline nối Worker API thật (`/pipeline`) và **P1 Local Studio 6 bước** (`/creator/create`) với live preview cho bộ 8 template dựng video.

Backend, schema DB và toàn bộ tài liệu (PRD, ADR, report, log) nằm ở [AI-review-BE](https://github.com/PotatoMine725/AI-review-BE).

## Stack
Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui, pnpm.

## Cấu trúc

```
AI-review-FE/
├── src/
│   ├── app/             # App Router: layout.tsx, page.tsx, globals.css
│   ├── components/ui/   # component shadcn/ui (thêm bằng: pnpm dlx shadcn@latest add <tên>)
│   ├── features/        # (khi có) code theo tính năng: features/<module>/
│   └── lib/
│       ├── utils.ts
│       ├── api/         # (khi có) MỌI lời gọi HTTP tới worker/service đi qua đây
│       └── supabase/    # (khi có) client Supabase server + browser
├── components.json      # cấu hình shadcn/ui
├── .env.example
└── .github/             # CI (ci.yml), PR/issue template, CODEOWNERS
```

## Chạy local

### Yêu cầu môi trường
- **Node.js 24** và **pnpm** qua Corepack (`corepack pnpm`, đúng phiên bản trong `packageManager` của `package.json`; khuyến nghị dùng `corepack pnpm` trên Windows để tránh lỗi chặn file thực thi `pnpm`).

### Bước 1: Cài dependencies và tạo `.env.local`
```bash
corepack pnpm install --frozen-lockfile
cp .env.example .env.local    # Windows PowerShell: Copy-Item .env.example .env.local
```

### Bước 2: Cấu hình `.env.local` theo chế độ chạy

1. **Chế độ P1 Local Studio (`/creator/create` — nối Worker local):**
   Khởi chạy Worker API (cổng `8000`) và Job Runner (`--types crawl,video`) bên [AI-review-BE](https://github.com/PotatoMine725/AI-review-BE#ch%E1%BA%A1y-local) với `LOCAL_P1_MODE=1`, sau đó điền vào `.env.local`:
   ```env
   P1_LOCAL_MODE=1
   P1_API_BASE_URL=http://127.0.0.1:8000
   P1_SERVICE_TOKEN=<trung-N8N_SERVICE_TOKEN-trong-AI-review-BE/services/worker/.env>
   ```
2. **Chế độ Supabase + Pipeline (`/login`, `/pipeline`):**
   Chạy Supabase local bên `AI-review-BE` (`corepack pnpm dlx supabase@2.119.0 status`) và điền thêm:
   ```env
   NEXT_PUBLIC_SUPABASE_URL=http://127.0.0.1:54321
   NEXT_PUBLIC_SUPABASE_ANON_KEY=<anon-key>
   SUPABASE_SERVICE_ROLE_KEY=<service-role-key>
   NEXT_PUBLIC_WORKER_API_URL=http://127.0.0.1:8000
   ```
3. **Chế độ Mock UI (không cần Backend / Docker):**
   Giữ `P1_LOCAL_MODE=0`, có thể để trống các key Supabase và Worker.

### Bước 3: Khởi chạy dev server
```bash
corepack pnpm dev --hostname 127.0.0.1
```
- Trang chủ: `http://127.0.0.1:3000`
- P1 Local Studio 6 bước: `http://127.0.0.1:3000/creator/create`
- Pipeline nối Worker + Supabase: `http://127.0.0.1:3000/pipeline`

### Kiểm tra giống CI
```bash
corepack pnpm lint
corepack pnpm exec next typegen
corepack pnpm exec tsc --noEmit
corepack pnpm test
```
Khi dev server đang chạy, có thể chạy thêm kiểm tra trình duyệt: `node tests/landing.browser.cjs`, `node tests/auth-product.browser.cjs`, `node tests/studio.browser.cjs` (đặt `TEST_BASE_URL` nếu đổi host/cổng).

## Các tính năng đã triển khai

Báo cáo tổng kết chi tiết BE + FE nằm tại [AI-review-BE/docs/report/p1-local-studio-templates-2026-11-25.md](https://github.com/PotatoMine725/AI-review-BE/blob/dev/docs/report/p1-local-studio-templates-2026-11-25.md).

### 1. Trang công khai & xác thực
- Trang `/` dùng minh họa Creative giới thiệu sáng tạo video sản phẩm cùng AI (hỗ trợ đổi phong cách, khung hình, Việt/Anh, sáng/tối), cùng các trang `/price`, `/about`, `/credits`.
- Đăng nhập `/login` và đăng ký `/signup` hỗ trợ **Supabase Auth** (khi cấu hình `NEXT_PUBLIC_SUPABASE_*`). Khi chạy chế độ mock trình duyệt vẫn có thể dùng tài khoản demo `creator` / `admin` (mật khẩu `123456`).

### 2. Trang Pipeline nối Worker thật (`/pipeline`)
- Kết nối trực tiếp FastAPI worker (`src/lib/api/`) và Supabase để tạo sản phẩm, chạy job crawl → PKB → sinh kịch bản M2 → dựng video MP4 và hiển thị lỗi theo từng bước.

### 3. P1 Local Studio 6 bước (`/creator/create`, khi bật `P1_LOCAL_MODE=1`)
- Luồng tạo video 6 bước thiết kế lại dạng Studio 2 cột kèm live preview cố định ở bước 5, hỗ trợ chế độ **Manual / Automation**, chọn giọng đọc (`tts_voice`), chọn tỉ lệ khung hình **9:16 & 16:9** và hiệu ứng template (transition, caption, BGM/SFX).
- Bộ **8 template Studio UI & live preview** đồng bộ với renderer bên `AI-review-BE`:
  - Nhóm cổ điển: **Offset Shadow**, **Offset Shadow Lite**, **Social Media** (Instagram Story Poster + floating Post card), **Review Pro** (khung macOS).
  - Nhóm Studio chuyên biệt: **Kinetic Promo** (short-word AI beats, `music-sfx` mode), **Modular SaaS** (biến thể AI script & bố cục), **Stomp Typo** (live beat preview), **Swiss Motion Lab** (3D carousel media picker, HUD preview).
- Tự động chuyển đổi `draft.style` cũ và cung cấp nút đặt lại cache trình duyệt khi `localStorage` cũ không tương thích.

[Mô tả giao diện mock Creator và Admin](https://github.com/PotatoMine725/AI-review-BE/blob/dev/docs/specs/web-creator-admin-mock.md) và [đặc tả Template Effects](https://github.com/PotatoMine725/AI-review-BE/blob/dev/docs/specs/p1-template-effects.md) nằm ở repo BE.

## Tài liệu

- [CONTRIBUTING.md](CONTRIBUTING.md): Git flow, commit, PR, Definition of Done
- [AI-review-BE/docs](https://github.com/PotatoMine725/AI-review-BE/tree/dev/docs): PRD, API contract và tài liệu backend
