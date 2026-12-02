# Đề xuất cấu trúc dự án AI Video Content

Trạng thái: **đề xuất**, chưa phải cấu trúc hoặc API đã triển khai. Tài liệu này dùng để thống nhất ranh giới trước khi thay đổi chức năng. Mục tiêu là tạo video từ link sản phẩm, mở rộng kho template và chuẩn bị tích hợp agent theo dõi xu hướng.

## 1. Hiện trạng

- `frontend/src/app`: route Next.js và proxy P1 tại `/api/p1/*`.
- `frontend/src/features/p1-local`: luồng P1, giao diện, trạng thái, lời gọi API và xử lý riêng theo template; `flow.tsx` hiện tập trung nhiều trách nhiệm.
- `backend/services/worker/src/worker/api`: API sản phẩm, công việc, PKB, kịch bản và video; nhiều route nằm trong `routes.py`.
- `worker/m1`: khám phá và trích xuất thông tin sản phẩm; `worker/m2`: tạo và kiểm tra kịch bản.
- `worker/runner`, `worker/produce`, `worker/render`: nhận job, chuẩn bị tài nguyên và dựng video.
- Chế độ local dùng dữ liệu trên máy; chế độ Supabase có lớp dữ liệu và lưu trữ riêng. Đây là hai chế độ khác nhau.
- Danh sách template hiện được khai báo ở nhiều nơi; luồng P1 có tám mẫu. Chưa có kho template động hay agent trend.

## 2. Ranh giới đề xuất

```mermaid
flowchart LR
  User[Người dùng] --> UI[Giao diện Next.js]
  UI --> BFF[API phía Next.js / proxy]
  BFF --> API[API ứng dụng Python]
  API --> DB[(Dữ liệu / lưu trữ)]
  API --> Jobs[Hàng đợi công việc]
  Jobs --> Product[Khám phá sản phẩm]
  Jobs --> Script[Tạo kịch bản]
  Jobs --> Render[Dựng video]
  Render --> Catalog[Danh mục và phiên bản template]
  Trend[Nguồn xu hướng được phép] --> Agent[Agent phân tích xu hướng]
  Agent --> Review[Đề xuất / duyệt template]
  Review --> Catalog
```

- **Giao diện** hiển thị trạng thái, thu thập lựa chọn và gọi API qua client dùng chung. Không tự giữ luật dựng video hoặc thông tin xác thực dịch vụ.
- **API ứng dụng** xác thực, kiểm tra đầu vào, quản lý tài nguyên và tạo job. API trả trạng thái job thay vì chờ dựng video hoàn tất.
- **Worker** thực hiện các việc tốn thời gian, cập nhật trạng thái và kết quả. Các dịch vụ crawl, AI, TTS và render được bọc qua interface để thay thế và kiểm thử.
- **Danh mục template** định nghĩa metadata, khả năng, cấu hình và phiên bản. Mỗi lần tạo video lưu phiên bản template đã dùng để có thể tái tạo.
- **Agent xu hướng** chỉ nhận dữ liệu từ nguồn có quyền truy cập, lưu bằng chứng và tạo đề xuất. Đề xuất được kiểm tra và duyệt trước khi xuất hiện trong kho người dùng.
- **Lưu trữ** giữ sản phẩm, phiên bản PKB/kịch bản/template, job và đường dẫn tài nguyên. Adapter local và Supabase có cùng hợp đồng nhưng khác cách lưu.

## 3. Cấu trúc đích đề xuất

Không tạo microservice riêng cho từng phần ở giai đoạn đầu; dùng các module tách trách nhiệm trong ứng dụng hiện có:

```text
frontend/src/
  app/                     # route và lớp proxy phía server
  features/
    products/              # nhập link và duyệt thông tin
    projects/              # dự án, lịch sử
    scripts/               # xem và duyệt kịch bản
    templates/             # thư viện, chi tiết, xem trước
    video-jobs/            # cấu hình, tiến độ, kết quả
    trends/                # quản trị đề xuất xu hướng, khi được xây dựng
  lib/api/                 # client HTTP, kiểu dữ liệu và xử lý lỗi

backend/services/worker/src/worker/
  api/                     # router, schema, xác thực và dependency
  products/                # quy tắc nghiệp vụ sản phẩm và PKB
  scripts/                 # quy tắc nghiệp vụ kịch bản
  templates/               # danh mục, phiên bản, khả năng và kiểm tra
  jobs/                    # vòng đời job và hợp đồng hàng đợi
  trends/                  # nguồn, lịch quét, phân tích, đề xuất (tương lai)
  integrations/            # adapter nguồn web, AI, TTS và lưu trữ
  render/                  # engine, thành phần cảnh và adapter template
  runner/                  # tiến trình thực thi công việc
```

Đây là hướng tổ chức, không yêu cầu đổi tên hoặc di chuyển toàn bộ mã ngay. Trong giai đoạn chuyển tiếp, `m1`, `m2` và các renderer hiện tại vẫn hoạt động; tạo adapter trước khi thay thế, tránh phá hợp đồng đang dùng.

## 4. Ranh giới API

### API hiện có

Các đường dẫn sau đã được khai báo trong `worker/api/routes.py`; FE P1 hiện gọi qua proxy Next.js `/api/p1/*`:

| Nhóm | Ví dụ endpoint BE hiện có | Vai trò |
|---|---|---|
| Sản phẩm | `POST /products`, `GET /products/{product_id}` | Tạo và đọc sản phẩm |
| Khám phá | `POST /products/{product_id}/crawl` | Tạo job thu thập thông tin |
| PKB | `GET /products/{product_id}/pkb/{version}`, `POST .../review` | Đọc và duyệt thông tin sản phẩm |
| Kịch bản | `POST /products/{product_id}/scripts/generate`, `GET /products/{product_id}/scripts/{revision}` | Tạo và đọc kịch bản |
| Video | `POST /products/{product_id}/videos`, `GET /jobs/{job_id}` | Tạo video job và theo dõi trạng thái |
| Media | `GET /jobs/{job_id}/video`, `GET /jobs/{job_id}/assets/{index}` | Đọc video và tài nguyên |

Các endpoint sinh kịch bản chuyên biệt của từng template cũng đang tồn tại. Danh sách và chi tiết request/response chính xác cần đối chiếu schema trong mã và OpenAPI của API đang chạy.

### API có thể bổ sung sau khi thống nhất

| Nhóm | Ví dụ dự kiến | Mục đích |
|---|---|---|
| Template | `GET /templates`, `GET /templates/{id}` | Danh sách và chi tiết phiên bản đã công bố |
| Quản trị template | API tạo bản nháp, duyệt và công bố | Kiểm soát chất lượng, phiên bản và quyền truy cập |
| Trend | API xem lần quét, bằng chứng và đề xuất | Theo dõi agent và duyệt đề xuất |

Tên route, schema, phân quyền, phân trang, lỗi, cách tương thích và hợp đồng phiên bản cần được thiết kế và kiểm thử trước khi triển khai. Không đưa các endpoint dự kiến vào giao diện như thể đã có thật.

## 5. Nguyên tắc triển khai

1. Một hợp đồng dữ liệu cho template, có ID và phiên bản rõ ràng; FE lấy khả năng từ cùng nguồn mà backend kiểm tra.
2. Video job lưu đầu vào, phiên bản dữ liệu và template, trạng thái, lỗi và kết quả; có quy tắc retry và tránh tạo trùng.
3. Các bước gọi dịch vụ ngoài có timeout, xử lý lỗi và log phù hợp; không lưu khóa trong mã hoặc đưa service token tới trình duyệt.
4. Tách cấu hình local khỏi production; kiểm tra quyền theo người dùng và tài nguyên. Rà soát cách truy cập media hiện dùng token trong URL trước khi triển khai thật.
5. Agent quét định kỳ chỉ sau khi xác định được nguồn, quyền sử dụng, giới hạn truy cập và chi phí; lịch 10 phút không bảo đảm phát hiện mọi xu hướng.
6. Template do agent đề xuất cần kiểm tra render, nội dung, tài nguyên và quyền sử dụng trước khi công bố.

## 6. Thứ tự chuyển đổi đề xuất

1. **Chốt hiện trạng và hợp đồng:** liệt kê luồng, route, schema, trạng thái job và tám template P1; đo hành vi hiện tại. Thống nhất nguồn duy nhất của danh sách template, tránh chọn mẫu rồi chuyển về mặc định.
2. **Tách FE an toàn:** gom gọi API vào client, tách trạng thái và giao diện từng bước từ `flow.tsx`; giữ đường dẫn và hành vi hiện có.
3. **Tách API BE:** chia router/schema theo sản phẩm, script, job; giữ endpoint cũ trong thời gian chuyển đổi, kiểm thử tương thích.
4. **Chuẩn hóa template:** thiết kế manifest có phiên bản và khả năng; chuyển dần tám mẫu, kiểm tra FE/BE/render cùng một định nghĩa. Bổ sung xem trước và kiểm thử render trước khi tăng số lượng.
5. **Sau đó mới mở rộng chức năng:** kho template, quy trình duyệt và agent trend theo nguồn được phép; kiểm thử tải và triển khai nhiều người dùng.

Mỗi bước cần giữ luồng tạo video đang chạy và được kiểm thử trước khi sang bước tiếp theo. Việc thay đổi cấu trúc không tự chứng minh chất lượng video hoặc khả năng xử lý tải; cần đo riêng.
