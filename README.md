# P1 AI review content

Mã nguồn local của luồng tạo video giới thiệu sản phẩm: cung cấp link → khám phá → duyệt PKB → duyệt kịch bản → dựng video → QA và tải MP4.

- `frontend/`: giao diện Next.js; chạy theo hướng dẫn trong `frontend/README.md`.
- `backend/services/worker/`: API, runner, M1, M2 và renderer; xem `backend/services/worker/README.md`.
- `backend/supabase/`: cấu hình và migration cơ sở dữ liệu dùng cùng worker.

Mã FE được cập nhật từ `AI-review-FE` nhánh `dev` tại `f74bbe7`, bao gồm các thay đổi local hiện có; worker, Supabase và đặc tả BE được cập nhật từ `AI-review-BE` nhánh `dev` tại `df1f806`. Luồng xử lý gồm khám phá và tạo PKB (`worker/m1`), tạo kịch bản (`worker/m2`), chuẩn bị và dựng video (`worker/produce`, `worker/render`), và xử lý job (`worker/runner`).

## Chạy luồng P1 trên Windows

Máy cần **Python 3.12**, [uv](https://docs.astral.sh/uv/), **Node.js 24**, pnpm (xem `frontend/package.json`) và **FFmpeg + ffprobe** trong `PATH`. Các lệnh bên dưới chạy bằng PowerShell, từ thư mục gốc repo. Chế độ local dùng dữ liệu trên máy, không cần chạy Supabase.

### 1. Cấu hình backend

```powershell
cd backend/services/worker
Copy-Item .env.example .env
uv sync
uv run playwright install chromium
```

Mở `.env` và đặt tối thiểu:

```dotenv
LOCAL_P1_MODE=1
N8N_SERVICE_TOKEN=mot-token-tu-ban-dat
GEMINI_API_KEY=key-gemini-cua-ban
LLM_PROVIDER=gemini
LLM_MODEL=gemini-3.8-flash
LLM_FALLBACK_MODELS=gemini-3.5-flash-lite,gemini-3.1-flash-lite
TTS_PROVIDER=edge
```

Token là chuỗi bất kỳ đủ khó đoán, **phải giống** `P1_SERVICE_TOKEN` ở frontend. Giữ `.env` trên máy, không đưa key hoặc token vào Git. Nếu thay `.env` khi đang chạy, dừng và mở lại cả API lẫn runner.

Gemini thử model chính trước; nếu gặp 429, 404 hoặc lỗi kết nối tạm thời sau khi thử lại, sẽ thử model dự phòng theo thứ tự. Các model phải được Google cấp quyền và quota cho dự án của bạn; nếu tất cả thất bại, hệ thống báo lỗi. Danh sách này không áp dụng cho FreeModel.

### 2. Cấu hình frontend

Mở một terminal khác ở thư mục gốc repo:

```powershell
cd frontend
Copy-Item .env.example .env.local
pnpm install
```

Đặt trong `frontend/.env.local`:

```dotenv
P1_LOCAL_MODE=1
P1_API_BASE_URL=http://127.0.0.1:8002
P1_SERVICE_TOKEN=mot-token-tu-ban-dat
```

### 3. Mở ba terminal

Chạy **mỗi lệnh trong một terminal riêng**:

```powershell
cd backend/services/worker
uv run --env-file .env uvicorn worker.main:app --host 127.0.0.1 --port 8002 --reload
```

```powershell
cd backend/services/worker
uv run --env-file .env python -m worker.runner --types crawl,video
```

```powershell
cd frontend
pnpm dev
```

Kiểm tra API P1 tại `http://127.0.0.1:8002/health` (trả `{"status":"ok"}`), rồi mở `http://localhost:3000/creator/create`. Cổng 8002 được dùng riêng cho P1 để tránh nhầm API CodeCast trên 8000. Chọn **Tạo dự án mới**, dán link sản phẩm và đi theo các bước khám phá → duyệt PKB → duyệt kịch bản → chọn template → dựng video → tải MP4. Nếu website yêu cầu đăng nhập, dùng cửa sổ đăng nhập do luồng P1 mở để tự nhập tài khoản; không đưa mật khẩu vào ô mô tả.

`/health` chỉ là kiểm tra API, không phải giao diện web. API nhận yêu cầu; **runner phải chạy** để xử lý khám phá và dựng video. Dừng từng tiến trình bằng `Ctrl+C` tại terminal của nó.

Chi tiết cấu hình và xử lý lỗi: [frontend/README.md](frontend/README.md), [backend/services/worker/README.md](backend/services/worker/README.md). Repo không lưu API key, phiên đăng nhập, dữ liệu crawl hay video xuất.

## Landing và thư viện mẫu CodeCast

P1 tích hợp 18 mẫu từ CodeCast-AI đến commit `65c34cd`. Catalog hiện có **25 mẫu video**, bao gồm Product Spotlight và 6 mẫu sáng tạo của P1. Mẫu chọn từ landing được chuyển sang Studio cùng URL, tỷ lệ khung hình hoặc chế độ demo nếu link có truyền các tùy chọn đó.

- **Các mẫu mới** gồm Explainer Host, Brand Ribbon, Light Grunge, Đếm ngược, Bản tin, Neon, Pixel 8-bit và Chia đôi. Ba mẫu đầu có bộ tạo kịch bản riêng từ PKB đã duyệt và tùy chọn sửa JSON ở bước dựng video thủ công.
- **Mẫu CodeCast** hỗ trợ chọn có thao tác sản phẩm hoặc thuần quảng cáo. Renderer ưu tiên clip thao tác phù hợp với nội dung, dùng ảnh chụp hoặc chia đoạn từ bản ghi đầy đủ tùy vào tư liệu có sẵn.
- **Landing** có hero video, tour Studio, 18 clip mẫu, bộ lọc và hộp xem trước. Giao diện công khai hỗ trợ Tiếng Việt, English, 中文, हिन्दी và Español.
- Khi cập nhật bản chạy, triển khai cùng phiên bản **frontend, API và runner** để trình chọn mẫu và bộ dựng video dùng chung catalog.

## Cải tiến kế thừa CodeCast — 01/12/2026

### Đồng bộ giao diện CodeCast, giữ template riêng của P1 — 02/12/2026

Các CSS dùng chung, điều khiển và HTML stage của 10 template CodeCast được giữ đồng nhất. Đã sửa nhãn tiếng Việt/thẻ kết quả Automation theo CodeCast, đồng bộ thứ tự template chung và bổ sung 12 file demo còn thiếu. Product Spotlight vẫn được giữ và hiển thị sau các mẫu chung: P1 có **11 template**; không xóa các module/component hoặc dữ liệu riêng của P1 để đồng bộ UI.

P1 tiếp tục dùng API client đã tách, catalog kiểm tra backend thật, cấu hình API riêng cổng 8002, sửa lỗi quota Music và fit-text tiếng Việt. Các khác biệt này là chủ đích; thông báo lỗi/fallback của P1 không bị thay bằng hành vi cũ của CodeCast.

Kiểm tra tương thích: `node --test tests/codecast-ui-compatibility.test.mjs` từ frontend đối chiếu CSS, metadata/thứ tự template chung, điều khiển, render stages, tài nguyên demo và markup các component Manual/Automation với repo CodeCast bên cạnh. Khi không có repo tham chiếu, các bài đối chiếu được skip nhưng bài bảo vệ Product Spotlight vẫn chạy. `node tests/codecast-ui.browser.cjs` so sánh trang đăng nhập desktop/mobile trên cổng P1 3000 và CodeCast 3001; ảnh chỉ so sánh chính xác khi cả hai môi trường đã tải cùng font. Không tuyên bố mọi trang và mọi video giống từng pixel chỉ từ các kiểm tra này.

### Đợt phát triển P1: catalog và Product Spotlight

Kho P1 hiện có **11 template**. Nguồn catalog chuẩn nằm ở `backend/services/worker/src/worker/render/catalog.json`; sau khi đổi catalog, chạy `pnpm catalog:sync` trong `frontend/`. `pnpm test` kiểm tra bản FE được sinh đúng với nguồn backend. `GET /templates` cho biết bản API đang chạy hỗ trợ mẫu nào; giao diện chỉ cho chọn các mẫu có trong cả FE và API, và kiểm tra lại trước khi trừ token/tạo video. API từ chối `options.template` lạ bằng 422 trước khi tạo job. Cần deploy và khởi động lại cả API **và runner**, vì catalog API không kiểm tra phiên bản tiến trình runner.

**Product Spotlight**: ảnh hoặc clip sản phẩm → tối đa 3 tính năng từ PKB đã duyệt → CTA. Runner luôn đọc lại đúng PKB version từ DB và URL sản phẩm, không dùng PKB/URL do client tự ghi đè. Mẫu không tự tạo giá, số liệu hay lời chứng thực; thiếu tính năng/tư liệu thì báo lỗi. Mẫu tái sử dụng scene engine, xuất 9:16/16:9; thời lượng thực tế phụ thuộc giọng đọc. Sửa nội dung ở bước Thông tin và duyệt lại; chưa có editor riêng cho các scene Spotlight.

**Music MV**: mặc định yêu cầu tạo được bài hát nếu chọn ElevenLabs. Thiếu key, lỗi 401/402/403/429 hoặc không tạo được bài hát sẽ báo lỗi rõ, không tự thay bằng nhạc không lời. Người dùng có thể chọn file upload có vocal; hệ thống chưa có bộ xác nhận file upload thực sự chứa giọng hát. Video cũ đã fallback được gắn cảnh báo ở kết quả Manual/Automation. Đã sửa phần fit-text để dấu tiếng Việt không làm tiêu đề co quá nhỏ.

Kiểm tra đợt này: 65 test FE, TypeScript đạt, ESLint không lỗi (2 cảnh báo hook cũ). Backend: 111 test API/render/Music MV/fit-text đạt và 2 test bảo vệ PKB Spotlight đạt; Ruff/Pyright đạt. Đã dựng MP4 mẫu 9:16 và 16:9 bằng ảnh/âm thanh kiểm thử, kiểm tra khung hình; chưa gọi dịch vụ AI trả phí. Kiểm tra HTTP local qua Postman: 2 assertions đạt cho catalog. Browser smoke xác nhận Spotlight xuất hiện, proxy catalog trả 200 và không có page error. API contract chi tiết ở `backend/docs/specs/api-contract.md`.

Đã gộp mã CodeCast đến commit `669b56e` vào `frontend/` và `backend/`, giữ API client tại `features/p1-local/api.ts`, catalog template và các component Manual/Automation đã tách riêng của P1. Các file cấu hình bí mật, dữ liệu người dùng và lịch sử Git không được sao chép từ CodeCast.

- 10 template: bổ sung Modular Composer (14 scene dùng chung) và Music MV (lời rap/pop, nhạc AI hoặc upload, karaoke, nhân vật 2D).
- Crawl fallback Firecrawl, research Tavily/DuckDuckGo và cấu hình LLM riêng cho extract; đây là tích hợp tùy chọn, có thể cần API key/quota của nhà cung cấp.
- Hủy job từ Studio, phục hồi phiên đăng nhập và runner tiếp tục poll khi database lỗi tạm thời.
- Render scene song song/cache, đồng bộ A/V khi chuyển cảnh, giảm nhạc nền khi có lời đọc, ánh xạ tư liệu cũ và lọc nhãn Stomp.
- Giữ chế độ lưu local không cần tài khoản cho `/creator/create`; tài khoản đăng nhập có thể đồng bộ quản trị Studio.

Music MV dùng `ELEVENLABS_API_KEY` để tạo bài hát/Scribe; nếu không có dịch vụ, có thể dùng nhạc upload, thời gian karaoke ước lượng hoặc nhạc nền fallback. Các kiểm thử render local không chứng minh chất lượng hoặc quota của dịch vụ AI thật. Sau khi cập nhật cần khởi động lại cả frontend, API và runner bằng hướng dẫn phía trên. Agent TikTok và cập nhật trend mỗi 10 phút chưa nằm trong đợt gộp này.

Kiểm tra sau gộp: FE 65 tests đạt, TypeScript đạt; ESLint không có lỗi và còn 2 cảnh báo hook dependencies trong `flow.tsx`. Backend Ruff/Pyright đạt; nhóm tests API, runner, research, Firecrawl, asset paths, Music MV và scene renderer: 173 tests đạt (có xuất MP4 thực tế bằng âm thanh mẫu). Trên máy này, bộ test render dùng FFmpeg trong `../.tools/ffmpeg-9.1-essentials_build/bin` ở workspace cha và Chromium trong `../.tools/playwright-browsers`; cần FFmpeg/FFprobe trên PATH và Chromium đã cài khi chạy ở máy khác.
