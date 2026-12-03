# Chuẩn bị triển khai P1 lên cloud

Tích hợp đánh thức Azure qua n8n: xem [cấu hình và giới hạn](n8n-runner-wakeup.md).

Trạng thái: **chưa sẵn sàng mở công khai**. Đây là cấu hình chuẩn bị, không phải bản deploy đã xác minh.

Kiến trúc dự kiến: Next.js trên Vercel, FastAPI và tiến trình `python -m worker.runner --types crawl,video` trên hai dịch vụ Render, Supabase cloud cho Auth, Postgres và Storage. Backend image dùng `backend/services/worker/Dockerfile`, build context `backend/services/worker`; API dùng CMD mặc định và runner cần command riêng `python -m worker.runner --types crawl,video`.

Các bucket riêng `crawl-assets` và `rendered-videos` được tạo bởi migration Storage. API và runner cần dùng cùng project Supabase cloud. Không dùng SQLite/JSON local hoặc địa chỉ localhost trên cloud. Không gửi service-role key, FreeModel key hoặc token qua trình duyệt; chỉ đặt trong environment variables phía server.

## Việc bắt buộc trước khi tạo deployment cho người dùng

- Đặt `P1_CLOUD_MODE=1`, `P1_LOCAL_MODE=0` và `P1_API_BASE_URL=https://<API Render>` trên Vercel. Đặt `NEXT_PUBLIC_WORKER_API_URL` cùng địa chỉ cho trang Pipeline. Studio tại `/creator/create` yêu cầu đăng nhập và lưu lịch sử trình duyệt theo ID tài khoản.
- Điền `NEXT_PUBLIC_SUPABASE_URL` và `NEXT_PUBLIC_SUPABASE_ANON_KEY` trước khi build frontend. Trang quản lý người dùng và số dư cần `SUPABASE_SERVICE_ROLE_KEY` ở phía server Vercel. Đặt Site URL và redirect URL của Supabase Auth theo tên miền Vercel thực tế.
- Trình phát cloud dùng URL ký riêng từng tệp có hiệu lực 15 phút, cấp bằng phiên người dùng sau khi kiểm tra RLS. Storage phục vụ trực tiếp MP4 và Range. Tài khoản nhận URL ký có thể chia sẻ URL trong thời gian hiệu lực.
- Runner báo thất bại nếu upload video lên Storage lỗi; vẫn cần kiểm thử với Storage cloud thực tế.
- Music MV đã có luồng lưu nhạc vào bucket riêng `music-uploads` và runner tải về từ Storage. Cần kiểm thử tải lên API và render thực tế với Supabase cloud; bucket đã được tạo trên project P1 Singapore.
- Cần kiểm tra quyền người dùng, chống truy cập URL nội bộ qua chức năng crawl, CORS, media và bảo vệ khóa trước khi công khai.
- Cơ chế giữ/hoàn token trong `docs/token-reservation-contract.md` chưa tích hợp hoàn chỉnh, không dùng để tính phí thật.
- Migration mới phải kiểm tra riêng trước khi áp dụng; không tự áp dụng migration token chưa hoàn thiện.
- Xác minh image Linux bằng build và render MP4 thật, thử Supabase cloud, frontend và runner end-to-end trước khi thông báo sẵn sàng.

## Tạo dịch vụ

Tạo project Supabase mới riêng cho P1, không dùng project của ứng dụng khác. Sau khi các mục trên hoàn tất: áp dụng migration đã kiểm duyệt; cấu hình Auth URL/redirect; tạo Web Service và Background Worker Render từ đúng repo P1; import repo vào Vercel với root `frontend`. Cấu hình environment trên dashboard, không commit file `.env`.

Render Background Worker cần gói trả phí; cần kiểm tra giá thực tế trước khi tạo. Mỗi dịch vụ có filesystem riêng và tạm thời, vì vậy file cần dùng chung phải qua Storage. Hạn mức FreeModel không đảm bảo quota hoặc render thành công.

## Đã kiểm tra trên project P1 Singapore

- Migration `20261202050000_product_url_per_merchant.sql` đặt tính duy nhất của URL theo `(merchant_id, website_url)`, thay cho URL duy nhất toàn hệ thống trong đặc tả cũ. Đã thử hai tài khoản tạo cùng URL thành công, chặn bản trùng trong cùng merchant và xác nhận RLS chỉ trả sản phẩm của chủ sở hữu.
- Backend FastAPI chạy với Supabase cloud đã tạo sản phẩm bằng phiên đăng nhập thật (HTTP 201). Đọc lịch sử bằng tài khoản sở hữu trả 200, bằng tài khoản khác trả 404.
- Tải một MP4 thử lên bucket riêng, ký URL và đọc một phần tệp bằng HTTP Range thành công. Storage từ chối tài khoản khác xin URL của tệp. Các tài khoản và dữ liệu thử đã được dọn.
- Build production của Next.js thành công. Chưa kiểm tra một job dựng video từ đầu đến cuối qua các dịch vụ đã host.

## Nối bản thử của Creator Studio

1. Trong Render tạo Web Service từ nhánh `feature/p1-cloud-studio` của repo P1. Đặt Language là Docker, Root Directory là `backend/services/worker`, Dockerfile Path là `./Dockerfile`, giữ Docker Command trống. Điền các biến trong mục `p1-api` của [cấu hình Render](render.example.yaml).
2. Sau khi Render báo Live, mở đường dẫn `/health` trên tên miền dịch vụ. Phản hồi mong đợi là `{"status":"ok"}`.
3. Trong Vercel chọn cùng repo, Root Directory `frontend`, framework Next.js. Đặt các biến Vercel ghi ở trên cho môi trường của nhánh thử. Build đúng commit của nhánh sau khi lưu biến.
4. Dùng URL bản Vercel vừa deploy cho Supabase Auth (Site URL và các redirect hợp lệ) và `WORKER_CORS_ORIGINS` trên API. Mở `/creator/create`, đăng nhập và thử đọc danh mục template.
5. Để xử lý hàng đợi, chạy runner từ cùng commit với các biến trong mục `p1-runner`. API và runner phải trỏ cùng database. Kiểm tra trạng thái job và phát MP4 từ tài khoản đã tạo job.

## FreeModel trên Render

API và runner dùng LLM_PROVIDER=freemodel, LLM_MODEL=glm-5.3-flash, LLM_BASE_URL=https://freemodel.in/v1 và FREEMODEL_API_KEY. Đặt cùng provider, model và URL cho LLM_EXTRACT_PROVIDER, LLM_EXTRACT_MODEL, LLM_EXTRACT_BASE_URL. Xóa LLM_API_KEY và LLM_EXTRACT_API_KEY cũ nếu muốn cả hai bước dùng FREEMODEL_API_KEY. Model cần có quyền truy cập trên tài khoản FreeModel thực tế. File YAML là cấu hình mẫu; dịch vụ tạo thủ công phải cập nhật Environment trên dashboard cho cả API và runner, rồi triển khai lại. Giọng đọc dùng cấu hình TTS riêng.

## Image runner cho Azure

Workflow `.github/workflows/runner-image.yml` dựng Dockerfile của worker trên GitHub Actions khi nhánh cloud thay đổi mã worker hoặc workflow. Image được gắn nhãn commit và đẩy tới `ghcr.io/vv6505/p1-runner:cloud`. Không đưa file env hay key thật vào image. Có thể đổi package sang Public trong GitHub Packages sau lần publish đầu để Azure kéo image mà không cần token GitHub.

Runner trên Azure cần ghi đè command thành `python -m worker.runner --types crawl,video --once` cho một lần xử lý hàng đợi. Chế độ này kết thúc khi hàng đợi hết việc; cần cấu hình kích hoạt và kiểm tra nhận job trước khi công bố hoạt động. Phí chạy Azure, log và truyền dữ liệu theo subscription thực tế. Workflow chỉ xây dựng image, chưa tạo tài nguyên Azure.
