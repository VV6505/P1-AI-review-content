# Đánh thức Azure runner qua n8n

Backend hỗ trợ thông báo sau khi lưu job `crawl` hoặc `video`. Cấu hình trên
**dịch vụ API Render**, không phải frontend Vercel:

```dotenv
P1_RUNNER_WAKEUP_URL=https://phungvu065005.app.n8n.cloud/webhook/p1-runner-wakeup
P1_RUNNER_WAKEUP_TOKEN=<cùng Value trong n8n Header Auth>
```

Header name của credential n8n phải là `X-P1-Wakeup-Token`. Không đặt khóa trong
`NEXT_PUBLIC_*`, URL, body hoặc file được commit. Biến `N8N_SERVICE_TOKEN` là khóa
khác, dùng cho chiều n8n gọi API P1; không dùng thay khóa webhook.

Sau khi deploy code, thông báo chạy nền với timeout 3 giây, không theo redirect,
không tự retry POST. Payload chỉ có `job_id`, `job_type`. Không gửi website,
nội dung người dùng, Supabase key hoặc JWT. Local JSON mode không gửi webhook.
Chưa có URL thì cơ chế khởi động thủ công giữ nguyên. Job đã chạy/hoàn thành
được trả lại bởi RPC idempotent không phát thông báo. Job queued được trả lại
do trùng crawl có thể phát thông báo để đánh thức runner đang tắt.

## Workflow trước khi kích hoạt tự động

1. Webhook POST, Header Auth, Respond Immediately.
2. Supabase đọc `generation_jobs`, lọc `status=queued`, limit 1; không bật
   Always Output Data. Rỗng thì dừng, không khởi động Azure.
3. Azure GET danh sách executions bằng credential OAuth2 Client Credentials.
4. Chỉ cho qua khi trả về mảng `value`, không có `nextLink`, và mọi status đều
   là `Succeeded`, `Failed` hoặc `Stopped`. Lỗi HTTP phải dừng workflow.
5. Nhánh true: POST `/start` của job `p1-runner`.
6. Nhánh false do runner còn hoạt động: **Wait**, sau đó quay về bước 2 để đọc
   lại hàng đợi và trạng thái Azure. Không bỏ luôn thông báo. Đặt giới hạn
   thời gian/lần chờ, nhánh báo lỗi riêng; response thiếu schema hoặc phân trang
   chưa xử lý phải báo lỗi, không coi là runner bận và chờ vô hạn.

Chỉ dựa vào GET rồi POST không bảo đảm chống chạy trùng: hai workflow đồng thời
có thể cùng thấy Azure rảnh. Cần tuần tự hóa dispatcher (concurrency 1 nếu gói
hỗ trợ) hoặc khóa phân tán trước khi nhận nhiều yêu cầu. Chưa kiểm chứng cơ chế
khóa đó trong workflow người dùng. Không coi workflow hiện tại là sẵn sàng cho
nhiều người dùng chỉ vì If đã trả True một lần.

## Chi phí và giới hạn vận hành

Không publish/gọi webhook thật trong quá trình kiểm tra local. POST `/start`
thực sự tiêu hao tài nguyên/credit Azure và runner có thể gọi API AI tính phí.
n8n Cloud của người dùng đang dùng thử có thời hạn, không miễn phí lâu dài.

Đây là best-effort wakeup, chưa có durable outbox/scheduler: API có thể chết
sau khi lưu job nhưng trước khi chạy background task. Timeout webhook có thể
xảy ra sau khi n8n đã nhận. Job không bị xóa/đánh fail khi dispatch lỗi. Log API
báo HTTP lỗi hoặc timeout nhưng không log secret/response body. Cần cơ chế
reconciliation cho queued jobs và kiểm thử toàn bộ luồng trước khi mở công khai.

Execution cũ giữ snapshot env cũ: muốn xác minh model Gemini hiện dùng phải đọc
cấu hình job Azure hiện tại, không suy từ env của execution đã hoàn thành.
Command runner từng dùng `sleep 300` chỉ để giữ log; bỏ đoạn đó khỏi template
Azure khi không còn cần chẩn đoán để tránh giữ container thêm 5 phút.

## Kiểm tra không gọi cloud

```powershell
cd backend/services/worker
.\.venv\Scripts\python -m pytest tests/api/test_runner_wakeup.py tests/api/test_routes.py tests/test_settings.py -q
```

Mock HTTP kiểm tra 200, 401, 503 và timeout cho cả hai endpoint. Các phép thử
không chứng minh Azure thực sự khởi động hoặc video được dựng thành công.
