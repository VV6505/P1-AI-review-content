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
có thể cùng thấy Azure rảnh. n8n Cloud không cung cấp tùy chọn concurrency riêng
workflow theo cách cấu hình trước đây đã đề xuất.

### Khóa ngắn hạn Supabase

Chỉ áp dụng migration `20261204010000_runner_start_gate.sql` sau khi kiểm tra;
không chạy toàn bộ thư mục migrations vì có phần token ledger đang làm dở.
Migration tạo một bảng nhỏ và RPC `try_acquire_runner_start`, không chạy Azure.
Không sửa dữ liệu products/users/jobs. RPC chỉ cấp execute cho `service_role`.

Chèn thêm hai node **sau Get many rows, trước Azure GET**:

1. HTTP Request POST tới
   `https://<project>.supabase.co/rest/v1/rpc/try_acquire_runner_start`.
   Authentication: Predefined Credential Type, chọn credential Supabase hiện có.
   Send Body JSON: `{"p_execution_id":"{{ $execution.id }}"}`.
2. If Boolean `{{ $json.acquired }}` is true. True nối Azure GET; false nối
   Wait hiện có. Wait quay lại Get many rows. Giữ nhánh false của If kiểm tra
   Azure nối cùng Wait. Không bật automatic retry cho POST Azure start.

RPC cấp một lease 2 phút bằng INSERT ON CONFLICT có điều kiện nguyên tử. Hai
workflow đồng thời chỉ một workflow được `acquired=true`. Gọi lại với cùng
execution ID trong thời hạn cũng bị từ chối. Lease tự hết hạn để workflow chết
không giữ khóa vô thời hạn. Trước khi Publish, đặt HTTP timeout cho Azure GET và
POST là 10 giây; không thêm Wait giữa node cấp khóa và các node kiểm tra/start.

Giới hạn: lease không phải fencing token cho Azure. Một workflow bị treo quá
2 phút rồi tiếp tục POST vẫn có thể trùng với workflow đã lấy lease mới; Azure
cũng có thể chưa phản ánh execution vừa nhận. Không khẳng định exactly-once
hoặc chống trùng tuyệt đối. Chưa thử workflow thật; cần kiểm tra end-to-end trong
ngân sách được người dùng cho phép trước khi mở cho nhiều người.

Kiểm chứng ngày 2026-12-04 trên database PostgreSQL local riêng: caller đầu được
cấp, caller tiếp theo/caller lặp bị từ chối, lease hết hạn được cấp lại, anon và
authenticated không có quyền gọi; service_role chỉ gọi RPC. 12 kết nối đồng thời
có đúng 1 true và 11 false. Database kiểm tra đã được dọn. Chưa áp dụng cloud.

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
