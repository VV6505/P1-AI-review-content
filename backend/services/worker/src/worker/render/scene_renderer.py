"""Lõi Modular / Scene-based Renderer: Playwright Worker Pool + Alpha Compositing + Scene Cache.

Thay vì giữ 1 tab Playwright chạy tuần tự 900–1350 frame liên tục:
1. Tách timeline thành các phân cảnh / nhóm cảnh độc lập (`SceneJob`).
2. Chạy song song 2–4 worker (mỗi worker mở 1 Chromium riêng và ĐÓNG/TÁI TẠO `context`+`page`
   sau từng scene để triệt tiêu rò rỉ RAM).
3. Khóa đồng hồ deterministic `t = frame_idx / fps`, tắt CSS infinite và gọi `fitText()`.
4. Xuất `scene_XX.mp4` chuẩn hóa tuyệt đối (`WxH`, `fps`, `libx264`, `yuv420p`, `timescale 30000`):
   - Cảnh tĩnh (chữ/SVG/ảnh chụp): `image2pipe` JPEG → FFmpeg.
   - Cảnh có clip quay màn hình chuyển động (`.webm`/`.mp4`): `omitBackground: true` PNG alpha
     → FFmpeg 1-pass overlay lên clip nền đã reset `setpts=...*(PTS-STARTPTS)`.
5. Lưu Content-Addressed Scene Cache (`_scene_cache/`) theo SHA-256 để tái sử dụng Intro/Outro
   hoặc chỉ chạy lại đúng `scene_id` bị chỉnh sửa.
6. Nối cảnh bằng `ffmpeg -f concat -c copy` (hoặc `xfade`) và trộn track audio (TTS/BGM/SFX)
   liền mạch 48kHz ở bước cuối cùng.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import shutil
import subprocess
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from worker.settings import Settings

log = logging.getLogger("worker.render.scene_renderer")

SCENE_TIMESCALE = 30000
DEFAULT_XFADE_DURATION_S = 0.28
XFADE_TRANSITION_MAP: dict[str, str] = {
    "smoothup": "smoothup",
    "wipeup": "wipeup",
    "slide": "smoothleft",
    "zoomin": "zoomin",
    "fadewhite": "fadewhite",
    "fade": "fade",
}
STAGE_UTILS_PATH = Path(__file__).resolve().parent / "assets" / "stage_utils.js"
_FILE_HASH_LOCK = threading.Lock()
_FILE_HASH_CACHE: dict[tuple[str, int, int], str] = {}


def resolve_xfade_name(transition: str) -> str:
    """Chuẩn hóa tên transition sang tên bộ lọc `xfade` của FFmpeg (hoặc '' nếu cắt thẳng)."""
    return XFADE_TRANSITION_MAP.get(str(transition or "none").strip().lower(), "")


def compute_safe_xfade(
    durations: Sequence[float],
    xfade_duration_s: float = DEFAULT_XFADE_DURATION_S,
) -> float:
    """Tính thời lượng chồng cảnh `xfade` an toàn không vượt quá 35% độ dài cảnh ngắn nhất."""
    if len(durations) <= 1:
        return 0.0
    shortest = min(max(0.4, float(d)) for d in durations)
    return round(max(0.05, min(float(xfade_duration_s), shortest * 0.35)), 3)


@dataclass(frozen=True)
class SceneJob:
    index: int
    scene_id: str
    stage_html: Path
    payload: dict[str, Any]
    start_s: float
    end_s: float
    width: int
    height: int
    fps: int = 30
    bg_video_path: Path | None = None
    bg_video_speed: float = 1.0
    bg_video_rect: tuple[int, int, int, int] | None = None
    bg_video_start_s: float = 0.0
    bg_video_fit: str = "cover"
    bg_video_pad_color: str = "#090b0f"
    bg_video_loop: bool = False
    cache_namespace: str = "motion"
    transparent_bg: bool = False
    extra_asset_paths: tuple[Path, ...] = ()


@dataclass(frozen=True)
class SceneRenderStats:
    total_scenes: int
    cache_hits: int
    rendered_scenes: int
    workers_used: int
    elapsed_s: float


def compute_scene_frame_ranges(
    spans: Sequence[tuple[float, float]],
    fps: int = 30,
) -> list[tuple[int, int]]:
    """Quy đổi danh sách `(start_s, end_s)` thành đoạn frame nguyên.

    Hỗ trợ cả 2 chế độ:
    - Timeline toàn cục liên tiếp `[(0, 3.0), (3.0, 6.5), ...]`: khóa biên khung nối tiếp nhau,
      không rớt hay trùng frame ở ranh giới cảnh.
    - Timeline cục bộ độc lập `[(0, 3.0), (0, 3.5), ...]`: mỗi cảnh tính riêng `[start_f, end_f)`
      theo `[start_s, end_s]` để cache hoạt động độc lập theo nội dung cảnh.
    """
    if not spans:
        return []
    ranges: list[tuple[int, int]] = []
    prev_end_s: float | None = None
    prev_end_f = 0
    for start_s_raw, end_s_raw in spans:
        start_s = float(start_s_raw)
        end_s = float(end_s_raw)
        if prev_end_s is not None and abs(start_s - prev_end_s) <= 0.02:
            start_f = prev_end_f
            end_f = max(start_f + 1, int(round(end_s * fps)))
        else:
            start_f = max(0, int(round(start_s * fps)))
            end_f = max(start_f + 1, int(round(end_s * fps)))
        ranges.append((start_f, end_f))
        prev_end_s = end_s
        prev_end_f = end_f
    return ranges


def _file_sha256(path: Path) -> str:
    try:
        resolved = path.resolve()
        st = resolved.stat()
    except OSError:
        return "missing"
    key = (str(resolved), st.st_mtime_ns, st.st_size)
    with _FILE_HASH_LOCK:
        cached = _FILE_HASH_CACHE.get(key)
        if cached is not None:
            return cached
    h = hashlib.sha256()
    with resolved.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    digest = h.hexdigest()[:16]
    with _FILE_HASH_LOCK:
        if len(_FILE_HASH_CACHE) > 256:
            _FILE_HASH_CACHE.clear()
        _FILE_HASH_CACHE[key] = digest
    return digest


def _fast_media_sig(path: Path | None) -> str:
    if path is None:
        return "none"
    try:
        st = path.resolve().stat()
        return f"{path.name}:{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        return "missing"


def compute_scene_cache_key(job: SceneJob, start_frame: int, end_frame: int) -> str:
    """Tính khóa cache SHA-256 cho đúng 1 phân cảnh độc lập."""
    extra_hashes = [
        _file_sha256(p) for p in job.extra_asset_paths if isinstance(p, Path) and p.is_file()
    ]
    material = {
        "v": 2,
        "ns": job.cache_namespace,
        "html": _file_sha256(job.stage_html),
        "utils": _file_sha256(STAGE_UTILS_PATH) if STAGE_UTILS_PATH.is_file() else "none",
        "extra": extra_hashes,
        "scene_id": job.scene_id,
        "payload": job.payload,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "w": job.width,
        "h": job.height,
        "fps": job.fps,
        "alpha": bool(job.transparent_bg or job.bg_video_path is not None),
        "bg_video": _fast_media_sig(job.bg_video_path),
        "bg_speed": round(float(job.bg_video_speed), 3),
    }
    if job.bg_video_rect is not None:
        material["bg_rect"] = [int(v) for v in job.bg_video_rect]
    if job.bg_video_start_s > 0.0:
        material["bg_start"] = round(float(job.bg_video_start_s), 3)
    if str(job.bg_video_fit or "cover").strip().lower() != "cover":
        material["bg_fit"] = str(job.bg_video_fit).strip().lower()
    if str(job.bg_video_pad_color or "#090b0f").strip().lower() != "#090b0f":
        material["bg_pad"] = str(job.bg_video_pad_color).strip().lower()
    if job.bg_video_loop:
        material["bg_loop"] = True
    raw = json.dumps(material, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _prune_scene_cache(cache_dir: Path, max_mb: int) -> None:
    if not cache_dir.is_dir():
        return
    limit_bytes = max(32, int(max_mb)) * 1024 * 1024
    files: list[tuple[float, int, Path]] = []
    total = 0
    for item in cache_dir.glob("*.mp4"):
        try:
            st = item.stat()
            files.append((st.st_mtime, st.st_size, item))
            total += st.st_size
        except OSError:
            continue
    if total <= limit_bytes:
        return
    files.sort(key=lambda row: row[0])
    for _mtime, size, path in files:
        if total <= limit_bytes:
            break
        try:
            path.unlink(missing_ok=True)
            total -= size
        except OSError:
            continue


def _build_scene_ffmpeg_cmd(
    *,
    ffmpeg_bin: str,
    width: int,
    height: int,
    fps: int,
    num_frames: int,
    out_mp4: Path,
    bg_video_path: Path | None,
    bg_video_speed: float,
    transparent_bg: bool = False,
    bg_video_rect: tuple[int, int, int, int] | None = None,
    bg_video_start_s: float = 0.0,
    bg_video_fit: str = "cover",
    bg_video_pad_color: str = "#090b0f",
    bg_video_loop: bool = False,
) -> tuple[list[str], bool]:
    """Tạo lệnh FFmpeg đóng gói 1 scene chuẩn hóa và trả về `(cmd, use_alpha)`.

    Hàm này là nguồn sự thật duy nhất cho định dạng frame đầu vào (`png` vs `mjpeg`):
    - Có `bg_video_path`: nhận PNG alpha và overlay lên clip nền → H.264 `.mp4`.
      Hỗ trợ tùy chọn `bg_video_rect=(x, y, w, h)` để lồng clip vào khung cửa sổ cụ thể,
      `bg_video_fit` (`cover` | `contain`) và `bg_video_start_s` để tua tới mốc cắt mong muốn.
    - `transparent_bg=True` không có `bg_video_path`: luôn nhận PNG alpha (`.webm` giữ kênh
      alpha `libvpx-vp9/yuva420p`; `.mp4` chuẩn hóa `libx264/yuv420p` để nối pipeline an toàn).
    - Mặc định (không trong suốt): nhận `mjpeg` nhanh → H.264 `.mp4`.
    """
    if bg_video_path is not None and bg_video_path.is_file():
        pts_mul = 1.0 / max(0.25, min(3.0, float(bg_video_speed or 1.0)))
        seek_s = max(0.0, float(bg_video_start_s or 0.0))
        fit_mode = str(bg_video_fit or "cover").strip().lower()
        pad_color = str(bg_video_pad_color or "#090b0f").strip() or "#090b0f"
        if not pad_color.startswith("#") or len(pad_color) not in {4, 7}:
            pad_color = "#090b0f"
        tpad_dur = max(5.0, round((num_frames / max(1, fps)) + 1.5, 2))
        if seek_s > 0.01:
            bg_input_args = ["-ss", f"{seek_s:.3f}", "-i", str(bg_video_path)]
            tpad_suffix = f",tpad=stop_mode=clone:stop_duration={tpad_dur:.2f}"
        elif bg_video_loop:
            bg_input_args = ["-stream_loop", "-1", "-i", str(bg_video_path)]
            tpad_suffix = ""
        else:
            bg_input_args = ["-i", str(bg_video_path)]
            tpad_suffix = f",tpad=stop_mode=clone:stop_duration={tpad_dur:.2f}"
        if bg_video_rect is not None:
            rx, ry, rw, rh = (int(v) for v in bg_video_rect)
            if fit_mode == "contain":
                scale_crop = (
                    f"scale={rw}:{rh}:force_original_aspect_ratio=decrease:flags=lanczos,"
                    f"pad={rw}:{rh}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
                )
            else:
                scale_crop = (
                    f"scale={rw}:{rh}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={rw}:{rh}"
                )
            filter_complex = (
                f"color=c={pad_color}:s={width}x{height}:r={fps}[base];"
                f"[0:v]setpts={pts_mul:.4f}*(PTS-STARTPTS),"
                f"{scale_crop},setsar=1,fps={fps}{tpad_suffix},format=rgba[clip];"
                f"[base][clip]overlay={rx}:{ry}:shortest=0[bg];"
                f"[bg][1:v]overlay=0:0:shortest=1,format=yuv420p[out]"
            )
        else:
            if fit_mode == "contain":
                scale_crop = (
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
                )
            else:
                scale_crop = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={width}:{height}"
                )
            filter_complex = (
                f"[0:v]setpts={pts_mul:.4f}*(PTS-STARTPTS),"
                f"{scale_crop},setsar=1,fps={fps}{tpad_suffix},format=rgba[bg];"
                f"[bg][1:v]overlay=0:0:shortest=1,format=yuv420p[out]"
            )
        cmd = [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            *bg_input_args,
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-framerate",
            str(fps),
            "-i",
            "-",
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-frames:v",
            str(num_frames),
            "-r",
            str(fps),
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-threads",
            "2",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-video_track_timescale",
            str(SCENE_TIMESCALE),
            "-an",
            str(out_mp4),
        ]
        return cmd, True

    if transparent_bg:
        if out_mp4.suffix.lower() == ".webm":
            cmd = [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "-framerate",
                str(fps),
                "-i",
                "-",
                "-vf",
                f"scale={width}:{height},setsar=1,format=yuva420p",
                "-frames:v",
                str(num_frames),
                "-r",
                str(fps),
                "-c:v",
                "libvpx-vp9",
                "-pix_fmt",
                "yuva420p",
                "-auto-alt-ref",
                "0",
                "-an",
                str(out_mp4),
            ]
            return cmd, True

        cmd = [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-framerate",
            str(fps),
            "-i",
            "-",
            "-vf",
            f"scale={width}:{height},setsar=1,format=yuv420p",
            "-frames:v",
            str(num_frames),
            "-r",
            str(fps),
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-threads",
            "2",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-video_track_timescale",
            str(SCENE_TIMESCALE),
            "-an",
            str(out_mp4),
        ]
        return cmd, True

    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-framerate",
        str(fps),
        "-i",
        "-",
        "-vf",
        f"scale={width}:{height},setsar=1",
        "-frames:v",
        str(num_frames),
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-threads",
        "2",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-video_track_timescale",
        str(SCENE_TIMESCALE),
        "-an",
        str(out_mp4),
    ]
    return cmd, False


def _render_scene_on_context(
    context: Any,
    job: SceneJob,
    start_frame: int,
    end_frame: int,
    out_mp4: Path,
    ffmpeg_bin: str,
) -> None:
    """Render đúng 1 scene trong tab `page` cô lập (đóng `page` ngay sau khi xong),
    nhưng giữ `context` dùng chung của worker để tái sử dụng HTTP cache font Google."""
    num_frames = max(1, end_frame - start_frame)
    tmp_out = out_mp4.with_name(f"{out_mp4.stem}.tmp.{threading.get_ident()}{out_mp4.suffix}")
    ff_cmd, use_alpha = _build_scene_ffmpeg_cmd(
        ffmpeg_bin=ffmpeg_bin,
        width=job.width,
        height=job.height,
        fps=job.fps,
        num_frames=num_frames,
        out_mp4=tmp_out,
        bg_video_path=job.bg_video_path,
        bg_video_speed=job.bg_video_speed,
        transparent_bg=job.transparent_bg,
        bg_video_rect=job.bg_video_rect,
        bg_video_start_s=job.bg_video_start_s,
        bg_video_fit=job.bg_video_fit,
        bg_video_pad_color=job.bg_video_pad_color,
        bg_video_loop=job.bg_video_loop,
    )

    page = context.new_page()
    proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    pipe_error: BaseException | None = None
    render_error: BaseException | None = None
    try:
        page.set_viewport_size({"width": job.width, "height": job.height})
        page.goto(job.stage_html.resolve().as_uri(), wait_until="load")
        page.evaluate("() => document.fonts.ready")
        page.evaluate("() => { if (window.StageUtils) window.StageUtils.freezeCssAnimations(); }")
        init_payload = {**job.payload, "transparent_bg": use_alpha}
        page.evaluate("(payload) => window.initScript(payload)", init_payload)

        set_time_and_decode_js = """async (t) => {
          await window.setTime(t);
          const imgs = document.querySelectorAll('img');
          if (!imgs.length) return;
          await Promise.all(
            Array.from(imgs).map((img) => {
              const src = img.getAttribute('src');
              if (!src) return Promise.resolve();
              if (img.complete && img.naturalWidth > 0) {
                return typeof img.decode === 'function'
                  ? img.decode().catch(() => {})
                  : Promise.resolve();
              }
              return new Promise((res) => {
                const done = () => {
                  if (typeof img.decode === 'function') {
                    img.decode().catch(() => {}).finally(res);
                  } else {
                    res();
                  }
                };
                img.addEventListener('load', done, { once: true });
                img.addEventListener('error', res, { once: true });
                setTimeout(res, 1500);
              });
            })
          );
        }"""

        for f_idx in range(start_frame, end_frame):
            t_sec = f_idx / job.fps
            page.evaluate(set_time_and_decode_js, t_sec)
            if use_alpha:
                frame_bytes = page.screenshot(type="png", omit_background=True)
            else:
                frame_bytes = page.screenshot(type="jpeg", quality=92)
            try:
                proc.stdin.write(frame_bytes)
            except (BrokenPipeError, OSError) as exc:
                pipe_error = exc
                break
    except BaseException as exc:  # noqa: BLE001
        render_error = exc
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            page.close()
        except Exception:  # noqa: BLE001
            pass

    if render_error is not None:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
        if proc.stderr is not None:
            try:
                proc.stderr.close()
            except OSError:
                pass
        tmp_out.unlink(missing_ok=True)
        raise render_error

    stderr_bytes = b""
    try:
        stderr_bytes = proc.stderr.read() if proc.stderr is not None else b""
    finally:
        if proc.stderr is not None:
            try:
                proc.stderr.close()
            except OSError:
                pass
        try:
            ret = proc.wait(timeout=300)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
            tmp_out.unlink(missing_ok=True)
            detail = stderr_bytes.decode("utf-8", errors="ignore")[-800:]
            raise RuntimeError(
                f"FFmpeg encode scene {job.scene_id} quá thời gian (timeout): {detail}"
            ) from None

    if pipe_error is not None or ret != 0 or not tmp_out.is_file():
        tmp_out.unlink(missing_ok=True)
        detail = stderr_bytes.decode("utf-8", errors="ignore")[-800:]
        pipe_note = f" ({type(pipe_error).__name__}: {pipe_error})" if pipe_error else ""
        raise RuntimeError(
            f"FFmpeg encode scene {job.scene_id} thất bại (exit {ret}){pipe_note}: {detail}"
        )
    tmp_out.replace(out_mp4)


def render_scenes_parallel(
    jobs: Sequence[SceneJob],
    scenes_dir: Path,
    settings: Settings,
    *,
    cache_dir: Path | None = None,
) -> tuple[list[Path], SceneRenderStats]:
    """Render song song danh sách `SceneJob` bằng Playwright Worker Pool + Scene Cache."""
    if not jobs:
        raise ValueError("Danh sách SceneJob rỗng")

    started = time.monotonic()
    scenes_dir.mkdir(parents=True, exist_ok=True)
    use_cache = bool(settings.render_scene_cache_enabled)
    resolved_cache = (
        cache_dir
        if cache_dir is not None
        else Path(settings.video_output_dir).resolve() / "_scene_cache"
    )
    if use_cache:
        resolved_cache.mkdir(parents=True, exist_ok=True)

    spans = [(j.start_s, j.end_s) for j in jobs]
    unique_fps = {j.fps for j in jobs}
    if len(unique_fps) == 1:
        frame_ranges = compute_scene_frame_ranges(spans, fps=jobs[0].fps)
    else:
        frame_ranges = [
            compute_scene_frame_ranges([(j.start_s, j.end_s)], fps=j.fps)[0] for j in jobs
        ]

    output_paths: list[Path] = []
    pending: list[tuple[SceneJob, int, int, Path, Path | None]] = []
    cache_hits = 0

    for job, (start_f, end_f) in zip(jobs, frame_ranges, strict=True):
        scene_mp4 = scenes_dir / f"scene_{job.index:02d}_{job.scene_id}.mp4"
        output_paths.append(scene_mp4)
        cache_file: Path | None = None
        if use_cache:
            ckey = compute_scene_cache_key(job, start_f, end_f)
            cache_file = resolved_cache / f"{job.cache_namespace}_{ckey}.mp4"
            if cache_file.is_file() and cache_file.stat().st_size > 2048:
                shutil.copy2(cache_file, scene_mp4)
                cache_hits += 1
                continue
        pending.append((job, start_f, end_f, scene_mp4, cache_file))

    workers_used = 0
    if pending:
        from playwright.sync_api import sync_playwright

        workers_used = max(1, min(int(settings.render_scene_workers or 3), len(pending)))
        work_q: queue.Queue[tuple[SceneJob, int, int, Path, Path | None]] = queue.Queue()
        for item in pending:
            work_q.put(item)

        errors: list[BaseException] = []
        err_lock = threading.Lock()

        def _worker_loop() -> None:
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    contexts: dict[tuple[int, int], Any] = {}
                    try:
                        while True:
                            with err_lock:
                                if errors:
                                    break
                            try:
                                job, s_f, e_f, out_mp4, cfile = work_q.get_nowait()
                            except queue.Empty:
                                break
                            try:
                                size_key = (job.width, job.height)
                                context = contexts.get(size_key)
                                if context is None:
                                    context = browser.new_context(
                                        viewport={"width": job.width, "height": job.height},
                                        device_scale_factor=1,
                                    )
                                    contexts[size_key] = context
                                _render_scene_on_context(
                                    context,
                                    job,
                                    s_f,
                                    e_f,
                                    out_mp4,
                                    settings.ffmpeg_bin,
                                )
                                if cfile is not None and out_mp4.is_file():
                                    tmp_c = cfile.with_suffix(f".tmp.{threading.get_ident()}.mp4")
                                    try:
                                        shutil.copy2(out_mp4, tmp_c)
                                        tmp_c.replace(cfile)
                                    except OSError:
                                        tmp_c.unlink(missing_ok=True)
                            finally:
                                work_q.task_done()
                    finally:
                        for ctx in contexts.values():
                            try:
                                ctx.close()
                            except Exception:  # noqa: BLE001
                                pass
                        browser.close()
            except BaseException as exc:  # noqa: BLE001
                with err_lock:
                    errors.append(exc)

        if workers_used == 1:
            _worker_loop()
        else:
            with ThreadPoolExecutor(max_workers=workers_used) as pool:
                futs = [pool.submit(_worker_loop) for _ in range(workers_used)]
                for f in futs:
                    f.result()

        if errors:
            raise errors[0]

        if use_cache:
            _prune_scene_cache(resolved_cache, settings.render_scene_cache_max_mb)

    stats = SceneRenderStats(
        total_scenes=len(jobs),
        cache_hits=cache_hits,
        rendered_scenes=len(pending),
        workers_used=workers_used,
        elapsed_s=round(time.monotonic() - started, 3),
    )
    log.info(
        "Modular render xong %d scenes (cache_hits=%d, rendered=%d, workers=%d) trong %.2fs",
        stats.total_scenes,
        stats.cache_hits,
        stats.rendered_scenes,
        stats.workers_used,
        stats.elapsed_s,
    )
    return output_paths, stats


def stitch_scenes_and_mix_audio(
    scene_files: Sequence[Path],
    master_audio_wav: Path,
    output_video: Path,
    settings: Settings,
    *,
    transition: str = "none",
    xfade_duration_s: float = 0.28,
    fps: int = 30,
) -> Path:
    """Nối toàn bộ `scene_XX.mp4` chuẩn hóa và trộn track audio liền mạch 48kHz."""
    if not scene_files:
        raise ValueError("Không có file scene để nối")

    output_video.parent.mkdir(parents=True, exist_ok=True)
    xfade_name = resolve_xfade_name(transition)

    if not xfade_name or len(scene_files) == 1:
        listing = output_video.parent / "scenes.ffconcat"
        lines = ["ffconcat version 1.0"]
        for path in scene_files:
            escaped = str(path.resolve()).replace("\\", "/").replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
        listing.write_text("\n".join(lines) + "\n", encoding="utf-8")

        cmd = [
            settings.ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-i",
            str(master_audio_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_video),
        ]
    else:
        # Đọc duration thực của từng scene để tính offset xfade chính xác
        durations: list[float] = []
        for path in scene_files:
            done = subprocess.run(
                [
                    settings.ffprobe_bin,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(path),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            durations.append(max(0.4, float(done.stdout.strip() or "1.0")))

        safe_xfade = compute_safe_xfade(durations, xfade_duration_s)
        cmd = [settings.ffmpeg_bin, "-y", "-v", "error"]
        for path in scene_files:
            cmd += ["-i", str(path)]
        audio_idx = len(scene_files)
        cmd += ["-i", str(master_audio_wav)]

        parts: list[str] = []
        v_cur = "[0:v]"
        offset = durations[0] - safe_xfade
        for idx in range(1, len(scene_files)):
            nxt = f"[vxf{idx}]"
            parts.append(
                f"{v_cur}[{idx}:v]xfade=transition={xfade_name}:"
                f"duration={safe_xfade:.3f}:offset={max(0.05, offset):.3f}{nxt}"
            )
            v_cur = nxt
            offset += durations[idx] - safe_xfade

        cmd += [
            "-filter_complex",
            ";".join(parts),
            "-map",
            v_cur,
            "-map",
            f"{audio_idx}:a:0",
            "-r",
            str(fps),
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_video),
        ]

    done = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        raise RuntimeError(
            f"FFmpeg concat/mix thất bại (exit {done.returncode}): {(done.stderr or '')[-1000:]}"
        )
    return output_video
