# Đề xuất hệ thống Template Effect cho 4 template video P1

**Ngày:** 23/11/2026  
**Phạm vi:** Đồng bộ hiệu ứng giữa **FE Live Preview** (`AI-review-FE/src/features/p1-local/flow.tsx`, `local-p1.css`) và **BE Renderer** (`AI-review-BE/services/worker/src/worker/render/`).  
**Mục tiêu:** Tạo cá tính thị giác rõ rệt giữa 4 template hiện tại, tăng độ giữ chân người xem trên TikTok / Reels / Shorts / YouTube nhưng vẫn nhẹ cho FFmpeg CPU render và CSS preview.

---

## 1. Hiện trạng

### 4 template đang hoạt động ở Bước 5
| Template ID | Tên hiển thị | Module BE | Đặc trưng hiện tại |
|---|---|---|---|
| `offset-shadow` | Offset Shadow | `render/canvas.py` | Thẻ viền đậm, bóng cứng lệch góc, phối màu theo website |
| `offset-shadow-lite` | Offset Shadow Lite | `render/offset_lite_canvas.py` | Số thứ tự lớn rỗng viền, 1 thẻ trắng tâm điểm bóng cứng |
| `social-media` | Social Media | `render/social_canvas.py` | Instagram Story Poster nền ô vuông, thẻ Post nổi `@brand ✓`, cụm icon social |
| `review-pro` | Review Pro | `render/ffmpeg.py` | Khung trình duyệt macOS tối giản nền tối, tập trung ảnh/clip demo |

### Hiệu ứng đã có sẵn
- **Chuyển cảnh (`transition`):** 3 kiểu (`slide` → `xfade=smoothleft`, `fade` → `xfade=fade`, `none`).
- **Chuyển động ảnh tĩnh (`_motion_filter`):** Ken Burns (`zoom_in`, `zoom_out`, `pan_left`, `pan_right`).
- **Vào cảnh thẻ (`_ease_out_expr`):** Trượt mượt cubic ease-out theo thứ tự layer + thanh tiến độ chạy sống.
- **Phụ đề (ASS):** Chia chunk theo nhịp beat, highlight từ khóa theo màu accent.
- **Âm thanh (`sfx.py`):** 3 preset SFX (`subtle`, `energetic`, `none`).
- **Dữ liệu đã có nhưng chưa khai thác hết:** `WordTiming` (mốc thời gian từng từ) đã được trả về ở cả **ElevenLabs** và **Edge TTS** (`render/tts.py`).

---

## 2. Effect đặc trưng theo từng template

Các effect dưới đây gắn mặc định theo từng template để người dùng chỉ cần đổi template là thấy khác biệt rõ rệt, không cần tự chỉnh quá nhiều thông số.

### 2.1. `offset-shadow` (Neo-brutalist)
- **Hard-Drop / Stamp Entrance:** Thẻ nội dung rơi/đập vào nhanh trong `0.28s` kèm độ nảy nhẹ (`overshoot` ~6–8px), lớp bóng đen cứng tách lệch góc sau ~`0.08s`.
- **Corner Tag Pop:** Nhãn góc (`TÍNH NĂNG`, `GIÁ`, `DEMO`, `MẸO`) bật vào và xoay nhẹ `±3°` khi mở cảnh.
- **Halftone / Paper Grain nhẹ:** Lớp hạt giấy/chấm in ~5–6% opacity trên nền để tăng chất đồ họa in ấn, tránh cảm giác nền phẳng.
- **Cách triển khai:**
  - *FE CSS:* `@keyframes stampDrop` với `cubic-bezier(0.22, 1.28, 0.36, 1)`.
  - *BE FFmpeg:* Biểu thức `overlay` overshoot nhẹ theo `t` + tách lớp `shadow` delay `0.08s`; vẽ grain 1 lần trong `canvas.py`.

### 2.2. `offset-shadow-lite` (Số lớn rỗng viền, 1 thẻ tâm điểm)
- **Big Number Wipe Reveal:** Số thứ tự lớn (`01`, `02`, `03`…) trượt mở từ dưới lên trước thẻ trắng `0.15s`.
- **Parallax 2.5D nhẹ:** Số nền trượt chậm hơn thẻ trắng ~12px theo hướng ngược nhẹ để tạo chiều sâu.
- **Accent Underline Swipe:** Thanh gạch chân màu nhấn (`#FACC15`) quét ngang dưới tiêu đề chính trong `0.35s`.
- **Cách triển khai:**
  - *FE CSS:* `clip-path: inset(100% 0 0 0)` → `inset(0)` cho số lớn và thanh gạch chân `scaleX(0 → 1)`.
  - *BE FFmpeg:* Tách layer `numeral` dùng filter `crop`/`overlay` theo `t` + vẽ progress mask ngang cho gạch chân trong `offset_lite_canvas.py`.

### 2.3. `social-media` (Instagram Story / Post)
- **Vertical Reel Swipe (`smoothup`):** Chuyển cảnh vuốt dọc từ dưới lên giống hành vi lướt Reels/TikTok/Shorts thật.
- **Story Segmented Progress Bar:** Chia thanh tiến độ mép trên thành `N` đoạn nhỏ tương ứng số cảnh (cảnh đã qua sáng đầy, cảnh hiện tại chạy dần, cảnh sau mờ) thay vì 1 thanh liền.
- **Heart / Reaction Pop:** Icon tim `♥` chuyển đỏ và phóng nảy ở giây `0.7–0.9s` kèm 2–3 icon nhỏ bay lên mờ dần, khớp tiếng `pop` của SFX.
- **Cách triển khai:**
  - *FE CSS:* Flex segments ở thanh progress đầu card + `@keyframes heartPop` / `floatUpFade`.
  - *BE FFmpeg:* Vẽ `N` đoạn nền trong `social_canvas.py`, chỉ chạy fill ở đoạn `scene_index`; overlay icon tim bay lên theo hàm `y(t)` và `alpha(t)`.

### 2.4. `review-pro` (Khung macOS tối giản, tập trung demo)
- **Glass Sheen Sweep:** Vệt sáng mảnh nghiêng lướt qua thanh tiêu đề macOS trong `0.45s` đầu cảnh.
- **Spotlight / Callout Zoom:** Khi nói tới chi tiết/giá, phóng nhẹ `1.15×` vào vùng trọng tâm và phủ vignette tối nhẹ vùng ngoài để kéo mắt vào chi tiết sản phẩm.
- **Cursor Ripple Click:** Vòng tròn sóng lan nhẹ màu accent (`#8EE8BC`) tại điểm nhấn thao tác trên màn hình demo.
- **Cách triển khai:**
  - *FE CSS:* Pseudo-element `::after` gradient lướt ngang + `@keyframes ripple`.
  - *BE FFmpeg:* Overlay dải gradient PNG trượt `x(t)` trên thanh header + lớp vòng tròn scale/fade nhẹ ở cảnh demo.

---

## 3. Nhóm Effect dùng chung (chọn ở Bước 5)

### 3.1. Bộ chuyển cảnh (`Transition Pack`)
Mở rộng từ 3 lên **7 lựa chọn** (FFmpeg `xfade` hỗ trợ sẵn, gần như không tăng thời gian render):

| Giá trị `transition` | Nhãn tiếng Việt | `xfade` trên FFmpeg | Mặc định gợi ý cho template |
|---|---|---|---|
| `smoothup` | Vuốt dọc (Reels) | `smoothup` | `social-media` |
| `wipeup` | Quét nhanh lên | `wipeup` | `offset-shadow-lite` |
| `slide` | Trượt ngang mượt | `smoothleft` | `offset-shadow` |
| `zoomin` | Phóng xuyên cảnh | `zoomin` | `review-pro` |
| `fadewhite` | Chớp sáng nhanh (`0.2s`) | `fadewhite` | Tùy chọn (hợp chuyển Hook → Demo / CTA) |
| `fade` | Mờ dần | `fade` | Tùy chọn |
| `none` | Cắt nhanh | *(concat trực tiếp)* | Tùy chọn |

### 3.2. Hiệu ứng phụ đề động (`caption_style`)
Tận dụng `WordTiming` đã có sẵn từ ElevenLabs & Edge TTS để đồng bộ phụ đề theo từng từ trong file ASS (render cực nhẹ):

| Giá trị `caption_style` | Mô tả | Template phù hợp nhất |
|---|---|---|
| `highlight-box` | Khối nền màu accent nhảy theo từ đang đọc | `offset-shadow`, `offset-shadow-lite` |
| `karaoke-pop` | Từ đang đọc đổi màu nhấn + phóng nhẹ `108%` (`\t(\fscx108\fscy108)`) | `social-media` |
| `clean-minimal` | Phụ đề gọn 1–2 dòng đáy khung, chỉ tô màu từ khóa chính | `review-pro` |

### 3.3. Âm thanh nền tự giảm âm (`bgm_preset`)
Bổ sung bên cạnh `sfx_preset` hiện tại:

| Giá trị `bgm_preset` | Mô tả | Xử lý FFmpeg |
|---|---|---|
| `none` | Không nhạc nền | Giữ nguyên voice + SFX |
| `lofi-tech` | Nhạc nền Lo-fi công nghệ nhẹ nhàng | Mix bằng `sidechaincompress` / giảm xuống `-18dB` khi có giọng đọc |
| `upbeat-social` | Nhịp sôi động cho TikTok/Reels | Tự ducking `-16dB` khi có giọng, tăng nhẹ ở đoạn chuyển cảnh/CTA |
| `corporate-clean` | Nhạc nền sạch, chuyên nghiệp cho SaaS | Tự ducking `-20dB` khi có giọng |

*(Lưu ý bản quyền: chỉ dùng nhạc royalty-free/CC0 hoặc MIT kèm file ghi nhận nguồn trong `services/worker/src/worker/render/assets/bgm/LICENSE.txt`.)*

---

## 4. Hợp đồng cấu hình FE ↔ BE (`input_snapshot.options`)

Mở rộng tương thích ngược với payload hiện tại (nếu thiếu field, BE tự lấy giá trị mặc định theo `template`):

```json
{
  "template": "social-media",
  "ratio": "9:16",
  "resolution": "1080p",
  "transition": "smoothup",
  "caption_style": "karaoke-pop",
  "sfx_preset": "subtle",
  "bgm_preset": "upbeat-social",
  "template_effects": true
}
```

### Quy tắc gọn UI cho Bước 5 (FE)
- Không bày thêm quá nhiều thanh trượt hiệu ứng lẻ.
- Khi người dùng đổi **Template**, FE tự áp bộ mặc định tương ứng (`transition`, `caption_style`, màu nền/accent).
- Chỉ hiển thị thêm **3 điều khiển gọn** ở bảng tùy chỉnh:
  1. **Chuyển cảnh** (`transition`)
  2. **Kiểu phụ đề** (`caption_style`)
  3. **Âm thanh** (`sfx_preset` + `bgm_preset`)

---

## 5. Lộ trình ưu tiên triển khai

### Giai đoạn 1 — Nhanh nhất, tăng chất lượng rõ nhất
- [ ] Mở rộng `Transition Pack` (`smoothup`, `wipeup`, `zoomin`, `fadewhite`) trong `ffmpeg.py` và dropdown Bước 5 (`flow.tsx`).
- [ ] Tự map `transition` mặc định theo từng template khi chọn ở Bước 5.
- [ ] Triển khai **Word-by-Word Caption** (`highlight-box`, `karaoke-pop`, `clean-minimal`) từ `WordTiming` sẵn có của ElevenLabs & Edge TTS.

### Giai đoạn 2 — Tạo cá tính riêng từng template
- [ ] `social-media`: Story Segmented Progress Bar + Heart Pop.
- [ ] `offset-shadow-lite`: Big Number Wipe Reveal + Underline Swipe.
- [ ] `offset-shadow`: Hard-Drop Stamp Entrance + Corner Tag Pop + Paper Grain nhẹ.
- [ ] `review-pro`: Glass Sheen Sweep + Cursor Ripple Click.
- [ ] Đồng bộ CSS animation tương ứng trên Live Preview ở `flow.tsx` / `local-p1.css`.

### Giai đoạn 3 — Hoàn thiện trải nghiệm âm thanh & nhấn trọng tâm
- [ ] Bổ sung kho nhạc nền CC0/royalty-free và pipeline `Auto-Ducking BGM` trong `sfx.py` / `ffmpeg.py`.
- [ ] Bổ sung Spotlight / Callout Zoom cho `review-pro` ở các cảnh demo/bảng giá.

---

## 6. Tiêu chí nghiệm thu (Acceptance Criteria)
- [ ] Thời gian render 1 video 720p/1080p không tăng quá **15%** so với baseline hiện tại.
- [ ] Không gây rung chữ/rung khung (giữ supersample zoompan và tắt float jitter sau khi vào cảnh).
- [ ] Phụ đề word-by-word khớp đúng lời đọc (sai lệch `< 150ms`) trên cả giọng ElevenLabs và Edge TTS; fallback mượt về chunk theo câu nếu không có `WordTiming`.
- [ ] Live Preview ở FE phản ánh đúng phong cách effect của từng template và không bị tràn layout ở cả `9:16` lẫn `16:9`.
- [ ] Toàn bộ nhạc nền / icon / asset mới đều có license rõ ràng (CC0 / MIT / Apache-2.0) trong thư mục `assets/`.
