"""Tầng dùng chung cho việc thu thập, cắt lát & phân bổ video thao tác sản phẩm.

Hỗ trợ 2 chế độ rõ ràng trên toàn bộ 18 template:
- **Có thao tác sản phẩm (`include_product_demo=True`)**: ưu tiên các clip thao tác đã cắt lát
  từ Bước 2 (`crawl:screen-recording:clip-*`, `is_sliced_clip=True`), fallback tự cắt 2–5 lát
  có mốc `start_s` khác nhau từ video quay tổng (`guided` / `raw-walkthrough`).
- **Thuần quảng cáo (`include_product_demo=False`)**: không ghép video thao tác, giữ nguyên
  bố cục & tư liệu quảng cáo gốc của từng template.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from worker.render.asset_paths import resolve_page_asset_path
from worker.settings import Settings

VIDEO_EXTS: frozenset[str] = frozenset({".mp4", ".webm", ".mov", ".mkv"})
IMAGE_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp"})

# Phương án A: Mặc định BẬT cho 12 mẫu thiên về Demo/Review/Preset,
# và mặc định TẮT (opt-in) cho 6 mẫu thuần Motion/Nghệ thuật/MV.
DEMO_DEFAULT_ON_TEMPLATES: frozenset[str] = frozenset(
    {
        "review-pro",
        "chia-doi",
        "modular-composer",
        "modular-saas",
        "explainer-host",
        "offset-shadow",
        "offset-shadow-lite",
        "social-media",
        "dem-nguoc",
        "ban-tin",
        "neon",
        "pixel",
    }
)

DEMO_DEFAULT_OFF_TEMPLATES: frozenset[str] = frozenset(
    {
        "stomp-typo",
        "kinetic-promo",
        "swiss-lab",
        "brand-ribbon",
        "light-grunge",
        "music-mv",
    }
)


@dataclass(frozen=True)
class DemoClip:
    """Một đoạn clip thao tác sản phẩm sẵn sàng đưa vào khung video của template."""

    asset_id: str
    path: Path
    label: str
    scene_role: str = "demo"
    zone: str = "main"
    duration_s: float = 2.4
    start_s: float = 0.0
    width: int = 1280
    height: int = 720
    is_sliced: bool = True
    zoom_mode: str = "none"

    @property
    def aspect_ratio(self) -> float:
        return round(self.width / max(1, self.height), 5)

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "path": self.path,
            "label": self.label,
            "scene_role": self.scene_role,
            "zone": self.zone,
            "duration_s": self.duration_s,
            "start_s": self.start_s,
            "width": self.width,
            "height": self.height,
            "is_sliced": self.is_sliced,
            "zoom_mode": self.zoom_mode,
        }


def default_include_product_demo(template_id: str) -> bool:
    """Trả về mặc định bật/tắt ghép video thao tác theo Phương án A."""
    tid = str(template_id or "").strip().lower()
    if tid in DEMO_DEFAULT_OFF_TEMPLATES:
        return False
    if tid in DEMO_DEFAULT_ON_TEMPLATES:
        return True
    return False


def resolve_include_product_demo(options: Mapping[str, Any], template_id: str) -> bool:
    """Đọc lựa chọn `include_product_demo` của người dùng; nếu chưa truyền thì dùng mặc định."""
    if "include_product_demo" not in options or options.get("include_product_demo") is None:
        return default_include_product_demo(template_id)
    raw = options.get("include_product_demo")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    text = str(raw).strip().lower()
    if text in {"1", "true", "yes", "on", "demo", "product_demo"}:
        return True
    if text in {"0", "false", "no", "off", "ad", "pure_ad"}:
        return False
    return default_include_product_demo(template_id)


def _probe_video_meta(settings: Settings, video: Path) -> tuple[int, int, float]:
    """Đọc `(width, height, duration_s)` bằng ffprobe, trả fallback an toàn nếu lỗi."""
    try:
        done = subprocess.run(
            [
                settings.ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height:format=duration",
                "-of",
                "json",
                str(video),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=25,
        )
        info = json.loads(done.stdout)
        streams = info.get("streams") or []
        v_stream = streams[0] if streams and isinstance(streams[0], dict) else {}
        w = int(v_stream.get("width") or 1280)
        h = int(v_stream.get("height") or 720)
        dur = float((info.get("format") or {}).get("duration") or 0.0)
        return max(1, w), max(1, h), max(0.0, dur)
    except Exception:  # noqa: BLE001
        return 1280, 720, 0.0


def _infer_clip_role(asset_id: str, path: Path, meta: Mapping[str, Any]) -> str:
    explicit = str(meta.get("scene_role") or "").strip().lower()
    if explicit:
        return explicit
    hay = f"{asset_id} {path.stem} {meta.get('label') or ''}".lower()
    if any(k in hay for k in ("overview", "hero", "home", "tong-quan", "clip-01")):
        return "overview"
    if any(k in hay for k in ("pricing", "price", "plan", "billing", "bang-gia")):
        return "pricing"
    if any(k in hay for k in ("chat", "prompt", "run", "generate", "editor", "studio")):
        return "interaction"
    if any(k in hay for k in ("sidebar", "menu", "nav", "history", "model", "tool")):
        return "feature"
    return "demo"


def _clean_clip_label(raw_label: str, path: Path) -> str:
    label = str(raw_label or "").strip()
    if label:
        return label
    stem = re.sub(r"^(browser-agent-)?clip-\d+[-_]?", "", path.stem, flags=re.IGNORECASE)
    stem = re.sub(r"[-_]+", " ", stem).strip()
    return stem.title() if stem else "Thao tác sản phẩm"


def _is_dismiss_clip(clip: DemoClip, meta: Mapping[str, Any]) -> bool:
    op = str(meta.get("op") or "").strip().lower()
    if clip.scene_role in {"dismiss", "wait"} or op in {"press", "wait"}:
        return True
    if clip.zoom_mode == "none":
        low_lbl = clip.label.strip().lower()
        if low_lbl.startswith(("đóng ", "close ", "dismiss ", "tắt popup", "esc")):
            return True
    return False


def collect_product_demo_clips(
    options: Mapping[str, Any],
    settings: Settings,
    *,
    max_clips: int = 6,
) -> list[DemoClip]:
    """Thu thập clip thao tác từ Bước 2 (ưu tiên `clip-*`), fallback cắt lát từ video tổng."""
    raw_assets = options.get("asset_paths")
    if not isinstance(raw_assets, Mapping):
        return []
    asset_root = Path(settings.page_store_dir).resolve()

    meta_by_id: dict[str, dict[str, Any]] = {}
    crawl_assets = options.get("crawl_assets")
    if isinstance(crawl_assets, list):
        for item in crawl_assets:
            if isinstance(item, Mapping) and item.get("asset_id"):
                meta_by_id[str(item["asset_id"])] = dict(item)

    sliced_entries: list[tuple[str, DemoClip, bool]] = []
    master_entries: list[tuple[int, str, DemoClip]] = []
    seen_paths: set[str] = set()

    for asset_id_raw, raw_path in raw_assets.items():
        asset_id = str(asset_id_raw or "").strip()
        path = resolve_page_asset_path(raw_path, asset_root)
        if path is None or path.suffix.lower() not in VIDEO_EXTS:
            continue
        resolved_key = str(path.resolve())
        if resolved_key in seen_paths:
            continue
        if not path.is_file() or path.stat().st_size < 1_000:
            continue
        seen_paths.add(resolved_key)

        meta = meta_by_id.get(asset_id) or {}
        is_sliced = (
            bool(meta.get("is_sliced_clip"))
            or ":clip-" in asset_id.lower()
            or path.stem.lower().startswith("clip-")
            or path.stem.lower().startswith("browser-agent-clip-")
        )
        raw_dur = float(meta.get("duration_s") or 0.0)
        w = int(meta.get("width") or 0)
        h = int(meta.get("height") or 0)
        if raw_dur <= 0.0 or w <= 0 or h <= 0:
            pw, ph, pdur = _probe_video_meta(settings, path)
            w = w if w > 0 else pw
            h = h if h > 0 else ph
            raw_dur = raw_dur if raw_dur > 0.0 else (pdur if pdur > 0.0 else 2.4)

        clip = DemoClip(
            asset_id=asset_id or f"clip:{path.stem}",
            path=path.resolve(),
            label=_clean_clip_label(str(meta.get("label") or ""), path),
            scene_role=_infer_clip_role(asset_id, path, meta),
            zone=str(meta.get("zone") or "main"),
            duration_s=round(max(0.8, raw_dur), 3),
            start_s=0.0,
            width=w,
            height=h,
            is_sliced=is_sliced,
            zoom_mode=str(meta.get("zoom_mode") or "none").strip().lower() or "none",
        )
        if is_sliced:
            sliced_entries.append((asset_id or path.name, clip, _is_dismiss_clip(clip, meta)))
        else:
            low = f"{asset_id} {path.stem}".lower()
            prio = 0 if "guided" in low else (1 if "walkthrough" in low else 2)
            master_entries.append((prio, asset_id or path.name, clip))

    limit = max(1, int(max_clips))
    if sliced_entries:
        meaningful_entries = [row for row in sliced_entries if not row[2]]
        selected_entries = meaningful_entries if meaningful_entries else sliced_entries
        selected_entries.sort(key=lambda pair: pair[0])
        return [item for _, item, _ in selected_entries[:limit]]

    if not master_entries:
        return []

    master_entries.sort(key=lambda row: (row[0], row[1]))
    master = master_entries[0][2]
    master_dur = float(master.duration_s)
    if master_dur < 4.0:
        return [master]

    slice_count = min(min(5, limit), max(2, int(master_dur // 3.0)))
    default_labels = (
        "Toàn cảnh giao diện",
        "Tính năng trực quan",
        "Thao tác thực tế",
        "Tùy chỉnh nhanh",
        "Kết quả tức thì",
    )
    default_roles = ("overview", "feature", "interaction", "demo", "demo")
    span_end = max(0.0, master_dur - 2.2)
    slices: list[DemoClip] = []
    for idx in range(slice_count):
        frac = idx / max(1, slice_count - 1) if slice_count > 1 else 0.0
        start_s = round(span_end * frac, 2)
        slices.append(
            DemoClip(
                asset_id=f"{master.asset_id}#slice-{idx + 1:02d}",
                path=master.path,
                label=default_labels[idx % len(default_labels)],
                scene_role=default_roles[idx % len(default_roles)],
                zone="main",
                duration_s=round(min(3.2, max(1.6, master_dur - start_s)), 3),
                start_s=start_s,
                width=master.width,
                height=master.height,
                is_sliced=False,
            )
        )
    return slices


_SEMANTIC_CONCEPTS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    # (từ khóa trong lời thoại/tiêu đề cảnh, từ khóa trong tên/nhãn/role của clip)
    (
        (
            "mô hình",
            "model",
            "phiên bản",
            "gemini",
            "flash",
            "chọn mô hình",
            "chọn model",
            "chuyển đổi mô hình",
            "模型",
            "切换模型",
            "系统指令",
        ),
        ("model", "selector", "mô hình", "chon-mo-hinh", "config_panel"),
    ),
    (
        (
            "công cụ",
            "tool",
            "tools",
            "bật công cụ",
            "bật ngay",
            "kích hoạt",
            "toggle",
            "cài đặt",
            "setting",
            "tùy chỉnh",
            "search",
            "code execution",
            "工具",
            "设置",
            "参数",
            "配置",
            "开关",
            "思考",
            "搜索",
            "代码",
        ),
        ("tool", "tools", "toggle", "setting", "công cụ", "bật", "tool_action", "config_panel"),
    ),
    (
        (
            "prompt",
            "khung chat",
            "chat",
            "nhập yêu cầu",
            "gõ prompt",
            "bấm chạy",
            "chạy tức thì",
            "run",
            "gửi yêu cầu",
            "phản hồi",
            "build",
            "generate",
            "app",
            "preview",
            "kết quả",
            "提示词",
            "输入",
            "运行",
            "发送",
            "生成",
            "应用",
            "对话",
            "预览",
            "效果",
            "代码",
        ),
        (
            "chat",
            "prompt",
            "run",
            "input",
            "nhập",
            "gõ",
            "interaction",
            "prompt_input",
            "prompt_submit",
        ),
    ),
    (
        (
            "lịch sử",
            "history",
            "xem lại",
            "phiên làm việc",
            "lưu lại",
            "quản lý lịch sử",
            "历史",
            "记录",
            "项目",
        ),
        ("history", "lịch sử", "saved", "library"),
    ),
    (
        (
            "thanh bên trái",
            "sidebar",
            "menu",
            "điều hướng",
            "danh mục",
            "thanh công cụ trái",
            "không gian làm việc",
            "侧边栏",
            "导航",
            "菜单",
            "工作区",
            "画廊",
        ),
        ("sidebar", "left", "menu", "nav", "điều hướng", "navigation"),
    ),
    (
        (
            "giá",
            "bảng giá",
            "chi phí",
            "miễn phí",
            "gói",
            "trả phí",
            "pricing",
            "plan",
            "billing",
            "价格",
            "定价",
            "费用",
            "免费",
            "套餐",
        ),
        ("pricing", "price", "plan", "billing", "bảng giá"),
    ),
    (
        (
            "toàn cảnh",
            "tổng quan",
            "trình duyệt",
            "không cần cài đặt",
            "mở",
            "giao diện",
            "overview",
            "trang chủ",
            "总览",
            "界面",
            "浏览器",
            "无需安装",
            "工作台",
            "打开",
        ),
        ("overview", "hero", "home", "toàn cảnh", "tổng quan"),
    ),
)


def _norm_words(text: str) -> set[str]:
    cleaned = re.sub(r"[^0-9a-zA-ZÀ-ỹ]+", " ", str(text or "").lower()).strip()
    return {w for w in cleaned.split() if len(w) >= 2}


def score_clip_for_scene_text(
    scene_text: str,
    slot_role: str,
    clip: DemoClip,
    *,
    preferred_asset_id: str | None = None,
) -> float:
    """Chấm điểm mức độ khớp ngữ nghĩa giữa lời thoại/tiêu đề cảnh và nội dung clip thao tác."""
    text_low = str(scene_text or "").lower()
    clip_hay = (
        f"{clip.asset_id} {clip.path.stem} {clip.label} {clip.scene_role} {clip.zone}".lower()
    )
    score = 0.0

    # 1. Khớp khái niệm chuyên biệt (ưu tiên cao nhất — tránh nói 1 đường hiện clip 1 nẻo)
    for scene_kws, clip_kws in _SEMANTIC_CONCEPTS:
        scene_hits = sum(1 for kw in scene_kws if kw in text_low)
        clip_hits = sum(1 for kw in clip_kws if kw in clip_hay)
        if scene_hits > 0 and clip_hits > 0:
            score += 6.0 + min(3.0, scene_hits * 1.2) + min(2.0, clip_hits * 0.8)

    # 2. Trùng từ trực tiếp giữa nội dung cảnh và nhãn/tên file clip
    # Loại các âm tiết tiếng Việt chung dễ trùng nhầm
    # (vd: "điều khiển bên phải" vs "điều hướng bên trái")
    s_words = _norm_words(text_low)
    c_words = _norm_words(f"{clip.label} {clip.path.stem.replace('-', ' ')}")
    stop = {
        "clip",
        "the",
        "and",
        "for",
        "with",
        "from",
        "cho",
        "cua",
        "của",
        "các",
        "với",
        "trên",
        "ngay",
        "tại",
        "thanh",
        "bên",
        "điều",
        "hướng",
        "khiển",
        "xem",
        "chọn",
        "bật",
        "nhập",
        "giao",
        "diện",
        "công",
        "tính",
        "năng",
        "làm",
        "việc",
        "nhanh",
        "bạn",
        "chỉ",
        "cần",
        "vào",
        "lại",
        "mở",
        "từ",
        "và",
        "để",
        "khi",
        "này",
        "một",
        "những",
        "được",
        "không",
        "view",
        "left",
        "right",
    }
    overlap = (s_words & c_words) - stop
    score += min(2.4, len(overlap) * 0.8)

    # Trừ điểm mạnh nếu lời thoại nói rõ 1 phía ("bên phải"/"right")
    # nhưng clip lại là phía ngược lại ("bên trái"/"left")
    scene_mentions_right = any(
        k in text_low
        for k in ("bên phải", "cột phải", "panel phải", "right panel", "right sidebar")
    )
    scene_mentions_left = any(
        k in text_low for k in ("bên trái", "cột trái", "panel trái", "left panel", "left sidebar")
    )
    clip_is_left = any(k in clip_hay for k in ("left", "bên trái", "trái"))
    clip_is_right = any(k in clip_hay for k in ("right", "bên phải", "phải"))
    if (scene_mentions_right and clip_is_left and not clip_is_right) or (
        scene_mentions_left and clip_is_right and not clip_is_left
    ):
        score -= 6.0

    # 3. Ưu tiên nhẹ nếu kịch bản đã gán sẵn đúng clip này cho cảnh gốc
    if preferred_asset_id and str(preferred_asset_id).strip() == clip.asset_id:
        score += 2.5

    # 4. Vai trò cảnh & Smart-Zoom (ưu tiên clip thao tác thật, tránh clip đóng popup)
    sr = str(slot_role or "").strip().lower()
    cr = str(clip.scene_role or "").strip().lower()
    if cr in {"dismiss", "wait"}:
        score -= 5.0
    if sr in {"hook", "hero", "overview", "intro"} and cr == "overview":
        score += 2.5
    elif sr in {"pricing", "price", "plan"} and cr == "pricing":
        score += 5.0
    elif sr in {"demo", "interaction"}:
        if cr == "prompt_input":
            score += 2.2
        elif cr in {"tool_action", "config_panel"}:
            score += 1.4
        elif cr in {"feature_action", "navigation"}:
            score += 1.0
        elif cr in {"interaction", "demo"}:
            score += 0.8
    elif sr in {"feature", "features"}:
        if cr in {"tool_action", "config_panel", "feature_action", "navigation"}:
            score += 1.4
        elif cr == "prompt_input":
            score += 1.2
        elif cr in {"feature", "interaction"}:
            score += 0.8

    if clip.zoom_mode == "smart_zoom" and sr not in {
        "hook",
        "hero",
        "overview",
        "intro",
        "pricing",
        "price",
        "plan",
    }:
        score += 0.8

    return round(score, 3)


def match_demo_clips_semantic(
    slots: Sequence[Mapping[str, Any]],
    clips: Sequence[DemoClip],
    *,
    max_uses: int | None = None,
    min_score_for_pricing: float = 4.0,
) -> list[DemoClip | None]:
    """Khớp toàn cục (global greedy best-match) giữa danh sách cảnh và clip thao tác.

    Mỗi phần tử trong `slots` có thể gồm:
    - `role`: vai trò cảnh (`hook`, `demo`, `feature`, `pricing`, `cta`, ...)
    - `text`: nội dung lời thoại + tiêu đề + claim của riêng cảnh/beat đó
    - `preferred_asset_id`: `asset_id` mà kịch bản đề xuất (nếu có)
    - `parent_id`: id cảnh gốc (giúp các beat phụ cùng 1 cảnh không cướp clip của cảnh khác)
    - `allow_video`: `bool` (mặc định `True`, đặt `False` cho CTA/thẻ chữ)
    """
    n_slots = len(slots)
    if n_slots == 0 or not clips:
        return [None] * n_slots

    cap = n_slots if max_uses is None else max(0, min(n_slots, int(max_uses)))
    assigned: list[DemoClip | None] = [None] * n_slots
    if cap == 0:
        return assigned

    # Tính ma trận điểm khớp cho mọi cặp (slot_idx, clip_idx)
    eligible_slots: list[int] = []
    scores: dict[tuple[int, int], float] = {}
    for s_idx, slot in enumerate(slots):
        role = str(slot.get("role") or "").strip().lower()
        if slot.get("allow_video") is False or role in {"cta", "outro", "skip", ""}:
            continue
        eligible_slots.append(s_idx)
        text = str(slot.get("text") or "")
        pref = str(slot.get("preferred_asset_id") or "").strip() or None
        for c_idx, clip in enumerate(clips):
            scores[(s_idx, c_idx)] = score_clip_for_scene_text(
                text, role, clip, preferred_asset_id=pref
            )

    used_clips: set[int] = set()
    used_count = 0

    # Vòng 1: Ưu tiên ghép các cặp khớp ngữ nghĩa mạnh nhất trước (global greedy)
    # để cảnh nói tính năng nào lấy đúng clip thao tác đó.
    strong_pairs: list[tuple[float, int, int]] = []
    for s_idx in eligible_slots:
        role = str(slots[s_idx].get("role") or "").strip().lower()
        min_req = min_score_for_pricing if role in {"pricing", "price", "plan"} else 3.0
        for c_idx in range(len(clips)):
            sc = scores[(s_idx, c_idx)]
            if sc >= min_req:
                strong_pairs.append((sc, s_idx, c_idx))
    strong_pairs.sort(key=lambda row: (-row[0], row[1], row[2]))

    for _sc, s_idx, c_idx in strong_pairs:
        if used_count >= cap:
            break
        if assigned[s_idx] is not None or c_idx in used_clips:
            continue
        assigned[s_idx] = clips[c_idx]
        used_clips.add(c_idx)
        used_count += 1

    # Vòng 2: Với các cảnh còn lại chưa có khớp mạnh (trừ cảnh pricing không có clip bảng giá):
    # - Nếu có clip chưa dùng: chọn clip điểm cao nhất còn lại.
    # - Nếu cùng parent_id với beat ngay trước đó (cùng 1 câu tách đôi) và không có clip mới khớp,
    #   giữ tiếp nối clip của beat trước thay vì gán bừa clip chủ đề khác.
    for s_idx in eligible_slots:
        if used_count >= cap:
            break
        if assigned[s_idx] is not None:
            continue
        role = str(slots[s_idx].get("role") or "").strip().lower()
        if role in {"pricing", "price", "plan"}:
            # Không gán bừa clip khác vào cảnh bảng giá khi không có clip bảng giá thật
            continue
        parent_id = str(slots[s_idx].get("parent_id") or "")
        if parent_id:
            # Kiểm tra cả beat liền trước lẫn beat liền sau có cùng parent_id (cùng 1 câu tách đôi)
            sibling_clip: DemoClip | None = None
            for adj_idx in (s_idx - 1, s_idx + 1):
                if 0 <= adj_idx < n_slots:
                    adj_parent = str(slots[adj_idx].get("parent_id") or "")
                    if adj_parent == parent_id and assigned[adj_idx] is not None:
                        sibling_clip = assigned[adj_idx]
                        break
            if sibling_clip is not None:
                # Chỉ giữ clip của beat anh em nếu không có clip chưa dùng nào khớp >= 2.0
                unused = [ci for ci in range(len(clips)) if ci not in used_clips]
                best_unused = max((scores[(s_idx, ci)] for ci in unused), default=0.0)
                if best_unused < 2.0:
                    assigned[s_idx] = sibling_clip
                    used_count += 1
                    continue

        unused = [ci for ci in range(len(clips)) if ci not in used_clips]
        pool = unused if unused else list(range(len(clips)))
        best_ci = max(pool, key=lambda ci: (scores[(s_idx, ci)], -ci))
        assigned[s_idx] = clips[best_ci]
        used_clips.add(best_ci)
        used_count += 1

    return assigned


def assign_demo_clips_to_slots(
    slot_roles: Sequence[str],
    clips: Sequence[DemoClip],
    *,
    max_uses: int | None = None,
) -> list[DemoClip | None]:
    """Khớp danh sách slot theo vai trò (`hook`/`overview`/`feature`/`pricing`/`demo`) với clip.

    Đảm bảo không lặp lại cùng 1 clip trước khi dùng hết các clip khác nhau.
    """
    n_slots = len(slot_roles)
    if n_slots == 0 or not clips:
        return [None] * n_slots

    cap = n_slots if max_uses is None else max(0, min(n_slots, int(max_uses)))
    if cap == 0:
        return [None] * n_slots

    def _role_score(slot_role: str, clip: DemoClip) -> int:
        sr = str(slot_role or "").strip().lower()
        cr = str(clip.scene_role or "").strip().lower()
        if sr in {"hook", "hero", "overview", "intro"}:
            return 0 if cr == "overview" else (1 if cr in {"demo", "feature"} else 2)
        if sr in {"pricing", "price", "plan"}:
            return 0 if cr == "pricing" else 2
        if sr in {"demo", "interaction", "workflow", "showcase"}:
            return 0 if cr in {"interaction", "demo"} else (1 if cr == "feature" else 2)
        if sr in {"feature", "features", "benefit"}:
            return 0 if cr in {"feature", "interaction"} else (1 if cr == "demo" else 2)
        return 1

    use_counts: dict[int, int] = {i: 0 for i in range(len(clips))}
    assigned: list[DemoClip | None] = [None] * n_slots
    used_slots = 0

    for idx, slot_role in enumerate(slot_roles):
        if used_slots >= cap:
            break
        sr = str(slot_role or "").strip().lower()
        if sr in {"cta", "outro", "skip", ""}:
            continue
        best_i = min(
            range(len(clips)),
            key=lambda ci: (use_counts[ci], _role_score(sr, clips[ci]), ci),
        )
        assigned[idx] = clips[best_i]
        use_counts[best_i] += 1
        used_slots += 1

    return assigned


def compute_clip_playback_speed(
    clip_duration_s: float,
    scene_duration_s: float,
    *,
    min_speed: float = 0.85,
    max_speed: float = 1.85,
) -> float:
    """Tính tốc độ phát tự động để clip thao tác chạy trọn vẹn trong đúng thời lượng cảnh.

    - Nếu clip dài hơn cảnh: tăng tốc mượt (tối đa `max_speed`) để chạy hết thao tác & kết quả.
    - Nếu clip ngắn hơn cảnh: giảm nhẹ tối đa tới `min_speed`, phần dư cuối giữ khung kết quả
      bằng `tpad=stop_mode=clone` (không nhảy vòng lặp lại giây 0).
    """
    c_dur = max(0.4, float(clip_duration_s or 0.0))
    s_dur = max(0.4, float(scene_duration_s or 0.0))
    ratio = c_dur / s_dur
    return round(max(min_speed, min(max_speed, ratio)), 3)


def scale_virtual_rect(
    rect_virtual: tuple[int, int, int, int],
    *,
    virtual_w: int,
    virtual_h: int,
    target_w: int,
    target_h: int,
) -> tuple[int, int, int, int]:
    """Quy đổi tọa độ khung cutout `(vx, vy, vw, vh)` từ canvas chuẩn sang pixel chẵn đầu ra."""
    vx, vy, vw, vh = rect_virtual
    sx = float(target_w) / float(max(1, virtual_w))
    sy = float(target_h) / float(max(1, virtual_h))

    rx = max(0, int(round(vx * sx)) // 2 * 2)
    ry = max(0, int(round(vy * sy)) // 2 * 2)
    rw = max(16, int(round(vw * sx)) // 2 * 2)
    rh = max(16, int(round(vh * sy)) // 2 * 2)

    if rx + rw > target_w:
        rw = max(16, (target_w - rx) // 2 * 2)
    if ry + rh > target_h:
        rh = max(16, (target_h - ry) // 2 * 2)
    return (rx, ry, rw, rh)


def extract_clip_frames_cached(
    settings: Settings,
    clip: Path,
    *,
    duration_s: float,
    out_root: Path,
    start_s: float = 0.0,
    clip_duration_s: float | None = None,
    fps: int = 24,
    max_width: int = 1280,
    min_speed: float = 0.65,
    max_speed: float = 2.0,
) -> dict[str, Any]:
    """Tách đoạn clip thành chuỗi ảnh JPEG `NNNN.jpg` (có cache) cho các cảnh biến dạng CSS/3D."""
    w, h, raw_dur = _probe_video_meta(settings, clip)
    st = clip.resolve().stat()
    raw_avail = max(0.5, raw_dur - max(0.0, start_s)) if raw_dur > 0 else duration_s
    if clip_duration_s is not None and clip_duration_s > 0:
        avail_dur = min(raw_avail, float(clip_duration_s))
    else:
        avail_dur = raw_avail
    speed = compute_clip_playback_speed(
        avail_dur,
        max(0.4, duration_s),
        min_speed=min_speed,
        max_speed=max_speed,
    )
    scale_w = min(max_width, max(64, w)) // 2 * 2

    sig_payload = (
        f"v2:{clip.resolve()}:{st.st_size}:{st.st_mtime_ns}:"
        f"{round(start_s, 3)}:{round(avail_dur, 3)}:{round(duration_s, 3)}:"
        f"{fps}:{scale_w}:{round(speed, 3)}"
    )
    key = hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()[:16]
    out_dir = out_root / f"frames_{key}"
    meta_file = out_dir / "meta.json"
    if meta_file.is_file():
        try:
            cached = json.loads(meta_file.read_text(encoding="utf-8"))
            if int(cached.get("count") or 0) > 0 and (out_dir / "0001.jpg").is_file():
                return dict(cached)
        except Exception:  # noqa: BLE001
            pass

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink(missing_ok=True)

    seek_args = ["-ss", f"{start_s:.3f}"] if start_s > 0.01 else []
    read_dur = min(avail_dur, max(0.4, duration_s) * speed)
    done = subprocess.run(
        [
            settings.ffmpeg_bin,
            "-y",
            "-v",
            "error",
            *seek_args,
            "-i",
            str(clip),
            "-t",
            f"{read_dur:.3f}",
            "-vf",
            f"setpts=(PTS-STARTPTS)/{speed:.4f},fps={fps},scale={scale_w}:-2:flags=lanczos",
            "-q:v",
            "3",
            str(out_dir / "%04d.jpg"),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    count = len(list(out_dir.glob("*.jpg")))
    if done.returncode != 0 or count == 0:
        raise RuntimeError(f"Không tách được khung hình từ {clip.name}: {done.stderr[-300:]}")
    info = {
        "base": out_dir.resolve().as_uri() + "/",
        "count": count,
        "fps": fps,
        "aspect": f"{w} / {h}",
        "ar": round(w / max(1, h), 5),
        "speed": round(speed, 3),
    }
    meta_file.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return info
