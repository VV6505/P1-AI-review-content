"""Renderer cho thư viện template preset: `dem-nguoc`, `ban-tin`, `neon`, `pixel`, `chia-doi`.

Nguồn gốc: thư viện template của spike `p1-render-v2` (monorepo cá nhân của Hoang), vốn dựng bằng
HyperFrames. Ở đây giữ nguyên phần thiết kế (base.css, motion.css, preset, layout HTML, runtime.js
trong `assets/template_library/`) nhưng chạy trên lõi của repo này: mỗi cảnh là một trang HTML
tĩnh (`stages/<scene>.html`) do `scene_renderer.py` chụp từng khung theo `setTime(t)`, rồi ghép
FFmpeg như các template motion khác. Không phụ thuộc HyperFrames hay worktree spike.

Dữ liệu vào là kịch bản M2 chuẩn (`scenes[].narration_segments / claims / visual_plan`), giống nhóm
canvas (`review-pro`, `offset-shadow`...): không cần endpoint sinh kịch bản riêng.

Luồng:
1. Giọng đọc liền mạch cho mọi câu (`synthesize_continuous`, fallback từng câu) → mốc từng câu.
2. Mỗi cảnh chọn layout (hook / stat / feature_clip / claim / cta), template đổi sang khối thay thế
   (vd claim → punch, count_*, split_*), rồi đổ props vào layout.
3. Dựng `stages/<scene>.html` (CSS + layout + dữ liệu), chụp song song, nối cảnh, trộn tiếng
   (giọng + nhạc nền tự hạ khi có giọng + tiếng pop đầu mỗi câu nếu template yêu cầu).
"""

from __future__ import annotations

import functools
import html
import json
import logging
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.language_utils import is_text_wrong_language, resolve_video_language
from worker.render.asset_paths import resolve_page_asset_path
from worker.render.canvas import ui_label
from worker.render.demo_clips import (
    collect_product_demo_clips,
    match_demo_clips_semantic,
    resolve_include_product_demo,
)
from worker.render.scene_renderer import (
    SceneJob,
    render_scenes_parallel,
    stitch_scenes_and_mix_audio,
)
from worker.render.sfx import (
    SAMPLE_RATE,
    SfxEvent,
    bgm_base_volume_db,
    build_sfx_track,
    normalize_bgm_preset,
    normalize_sfx_preset,
    resolve_bgm_path,
)
from worker.render.tts import ContinuousAudio, Synthesizer, TtsError
from worker.settings import Settings

log = logging.getLogger("worker.render.template_library")

LIBRARY_DIR = Path(__file__).resolve().parent / "assets" / "template_library"
LIBRARY_TEMPLATE_IDS: tuple[str, ...] = ("dem-nguoc", "ban-tin", "neon", "pixel", "chia-doi")

# Khung thiết kế cố định của layout (px CSS); 720p dùng `zoom` của trang để thu nhỏ.
DESIGN_SIZE = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
RATIO_CLASS = {"16:9": "r169", "9:16": "r916"}
FPS = 30
TAIL_S = 0.5  # đuôi sau câu cuối (hết giọng vẫn còn hình)
MIN_CLIP_SPEED, MAX_CLIP_SPEED = 0.6, 2.0
CLIP_FRAME_MAX_W = 1280
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
TRANSITIONS = {
    "zoom", "slide", "wipe", "flash", "fade", "skew", "pixel", "bounce", "rise", "glitch",
    "drift", "split", "none",
}  # fmt: skip

TEMPLATE_BGM_PRESET: dict[str, str] = {
    "dem-nguoc": "kinetic-funk",
    "ban-tin": "corporate-clean",
    "neon": "minimal-tech",
    "pixel": "upbeat-social",
    "chia-doi": "lofi-tech",
}

BRAND_ICON = "sparkles"
CHECK_ICON = "check"

_NUMBER = re.compile(r"[$€£]?\d[\d.,]*(?:\s?(?:%|₫|\$|(?:k|K|M|x|X|đ|USD|VND)(?!\w)))?")
_STOP = {
    "và", "của", "cho", "với", "một", "những", "các", "được", "trong", "khi", "là", "có",
    "the", "and", "for", "with", "that", "your", "from", "this", "you", "are",
}  # fmt: skip


class TemplateLibraryError(ValueError):
    """Đầu vào không dựng được bằng template thư viện (lỗi của người gọi, không thử lại)."""


@functools.cache
def load_library() -> dict[str, dict[str, Any]]:
    """`templates.json` đã nạp: {id: cấu hình}. Kiểm các kiểu chuyển cảnh và preset có thật."""
    data = json.loads((LIBRARY_DIR / "templates.json").read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for key, tpl in data["templates"].items():
        bad = [t for t in tpl.get("transitions", []) if t not in TRANSITIONS]
        if bad:
            raise TemplateLibraryError(f"template {key}: kiểu chuyển cảnh lạ {bad}")
        preset = str(tpl.get("preset") or "")
        if not (LIBRARY_DIR / "presets" / f"{preset}.css").is_file():
            raise TemplateLibraryError(f"template {key}: thiếu preset {preset!r}")
        out[key] = {"id": key, **tpl}
    return out


@functools.cache
def _icons_js() -> str:
    """Gộp SVG Lucide thành `window.TPL_ICONS = {tên: "<svg…>"}` (giấy phép ISC: icons/LICENSE)."""
    icons: dict[str, str] = {}
    for f in sorted((LIBRARY_DIR / "icons").glob("*.svg")):
        svg = f.read_text(encoding="utf-8")
        svg = svg[svg.index("<svg") :]
        icons[f.stem] = " ".join(svg.split())
    return f"window.TPL_ICONS = {json.dumps(icons, ensure_ascii=False)};"


@functools.cache
def _layout_fragment(name: str) -> str:
    path = LIBRARY_DIR / "layouts" / f"{name}.html"
    if not path.is_file():
        raise TemplateLibraryError(f"không có layout {name!r} trong template_library/layouts")
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Chữ và props
# ---------------------------------------------------------------------------


def _clip_chars(text: str, max_chars: int) -> str:
    """Cắt ở ranh giới từ để chữ không tràn khung; thêm … khi đã cắt."""
    text = " ".join(str(text or "").split())
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars + 1].rsplit(" ", 1)[0].rstrip(" ,;:-–—")
    return (cut or text[:max_chars]) + "…"


def _pick_highlight(text: str) -> str | None:
    """Từ khoá tô màu nhấn: ưu tiên con số/giá; không có thì từ dài nhất không phải từ nối."""
    m = _NUMBER.search(text)
    if m and m.group(0).strip():
        return m.group(0).strip()
    words = [w.strip(".,;:!?\"'()[]") for w in text.split()]
    words = [w for w in words if len(w) >= 5 and w.lower() not in _STOP]
    if not words:
        return None
    best = max(words, key=len)
    return best if best in text else None


def _text(text: str, *, highlight: bool = False, **extra: Any) -> dict[str, Any]:
    item: dict[str, Any] = {"text": text, **extra}
    if highlight:
        hl = _pick_highlight(text)
        if hl and hl in text:
            item["highlight"] = hl
    return item


def _host(url: str) -> str:
    raw = url.strip()
    if not raw:
        return ""
    parsed = urlparse(raw if "//" in raw else f"//{raw}")
    return (parsed.hostname or raw).removeprefix("www.")


@dataclass
class SceneSpec:
    scene_id: str
    role: str
    layout: str  # layout gốc (trước khi template đổi sang khối thay thế)
    narration: list[tuple[str, str]]  # (segment_id, text)
    claims: list[dict[str, Any]]
    subtitle: str
    image: Path | None = None
    clip: Path | None = None
    still: bool = False  # ảnh chụp màn hình đặt vào ô clip (một khung)
    clip_start_s: float = 0.0
    clip_duration_s: float = 0.0
    demo_clip_id: str | None = None
    props: dict[str, Any] = field(default_factory=dict)


def _resolve_asset(raw: Any, asset_root: Path) -> Path | None:
    if raw is None:
        return None
    path = resolve_page_asset_path(raw, asset_root)
    return path if path is not None and path.is_file() else None


def build_scene_specs(
    script: dict[str, Any], options: dict[str, Any], settings: Settings
) -> list[SceneSpec]:
    """Kịch bản M2 → danh sách cảnh có layout gốc. Cảnh nào không đủ dữ liệu thì rơi về `claim`
    (chữ nguyên văn), không bịa nội dung."""
    scenes = script.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise TemplateLibraryError("script không có cảnh")
    template_id = str(options.get("template") or "dem-nguoc").strip().lower()
    include_product_demo = resolve_include_product_demo(options, template_id)
    raw_assets = options.get("asset_paths")
    assets: dict[str, Any] = raw_assets if isinstance(raw_assets, dict) else {}
    asset_root = Path(settings.page_store_dir).resolve()
    fallback_image = next(
        (
            p
            for p in (_resolve_asset(v, asset_root) for v in assets.values())
            if p is not None and p.suffix.lower() in IMAGE_EXTS
        ),
        None,
    )
    demo_clips = (
        collect_product_demo_clips(options, settings, max_clips=6) if include_product_demo else []
    )

    # Phân tích trước từng cảnh để khớp ngữ nghĩa lời thoại ↔ clip thao tác
    parsed_rows: list[dict[str, Any]] = []
    slots_payload: list[dict[str, Any]] = []
    last = len(scenes) - 1
    for i, scene in enumerate(scenes):
        sid = str(scene.get("scene_id") or f"s{i + 1:02}")
        segments = [
            (str(g.get("segment_id") or f"{sid}-u{n + 1:02}"), str(g.get("text") or "").strip())
            for n, g in enumerate(scene.get("narration_segments") or [])
            if str(g.get("text") or "").strip()
        ]
        if not segments:
            raise TemplateLibraryError(f"cảnh {sid} thiếu lời đọc")
        role = str(scene.get("role") or "").lower()
        claims = [c for c in (scene.get("claims") or []) if isinstance(c, dict) and c.get("text")]
        visual = scene.get("visual_plan") if isinstance(scene.get("visual_plan"), dict) else {}
        asset_id = str(visual.get("asset_id") or "").strip()
        asset = _resolve_asset(assets.get(asset_id), asset_root) if asset_id else None
        raw_clip = asset if asset is not None and asset.suffix.lower() in VIDEO_EXTS else None
        image = asset if asset is not None and asset.suffix.lower() in IMAGE_EXTS else None
        subtitle = str(scene.get("subtitle_text") or "").strip() or " ".join(t for _, t in segments)
        is_cta = role == "cta" or (i == last and not claims and role not in {"hook"})
        has_stat = any(isinstance(c.get("stat_display"), dict) for c in claims)
        is_hook_with_img = role == "hook" and (image is not None or fallback_image is not None)
        parsed_rows.append(
            {
                "sid": sid,
                "role": role,
                "segments": segments,
                "claims": claims,
                "subtitle": subtitle,
                "asset_id": asset_id,
                "raw_clip": raw_clip,
                "image": image,
                "is_cta": is_cta,
                "has_stat": has_stat,
                "is_hook_with_img": is_hook_with_img,
            }
        )
        # Chỉ gán clip thao tác cho cảnh thân bài (giữ opener hook, stat & CTA chuẩn mẫu)
        allow_video = (
            include_product_demo
            and bool(demo_clips)
            and not is_cta
            and not has_stat
            and not is_hook_with_img
            and bool(claims or subtitle)
        )
        scene_text = " ".join(
            part
            for part in (
                str(scene.get("headline") or "").strip(),
                subtitle,
                " ".join(t for _, t in segments),
                " ".join(str(c.get("text") or "").strip() for c in claims),
            )
            if part
        )
        slots_payload.append(
            {
                "role": "pricing" if role == "pricing" else (role or "demo"),
                "text": scene_text,
                "preferred_asset_id": asset_id if raw_clip is not None else "",
                "parent_id": sid,
                "allow_video": allow_video,
            }
        )

    matched_clips = (
        match_demo_clips_semantic(slots_payload, demo_clips)
        if include_product_demo and demo_clips
        else [None] * len(parsed_rows)
    )

    specs: list[SceneSpec] = []
    for row, matched in zip(parsed_rows, matched_clips, strict=True):
        role = row["role"]
        claims = row["claims"]
        subtitle = row["subtitle"]
        image: Path | None = row["image"]
        clip: Path | None = None
        clip_start_s = 0.0
        clip_duration_s = 0.0
        demo_clip_id: str | None = None
        if include_product_demo:
            if matched is not None:
                clip = matched.path
                clip_start_s = matched.start_s
                clip_duration_s = matched.duration_s
                demo_clip_id = matched.asset_id
            elif (
                (raw_clip_p := row["raw_clip"]) is not None
                and not row["is_cta"]
                and not row["has_stat"]
            ):
                clip = raw_clip_p
                demo_clip_id = row["asset_id"] or raw_clip_p.stem
        still = False
        if row["is_cta"]:
            layout = "cta"
        elif row["is_hook_with_img"] and clip is None:
            layout = "hook"
            image = image or fallback_image
        elif clip is not None and (claims or subtitle):
            layout = "feature_clip"
        elif row["has_stat"]:
            layout = "stat"
        elif image is not None and (claims or subtitle):
            layout = "feature_clip"
            still = True
        else:
            layout = "claim"
        specs.append(
            SceneSpec(
                row["sid"],
                role,
                layout,
                row["segments"],
                claims,
                subtitle,
                image,
                clip,
                still=still,
                clip_start_s=clip_start_s,
                clip_duration_s=clip_duration_s,
                demo_clip_id=demo_clip_id,
            )
        )
    return specs


def _claim_items(spec: SceneSpec, *, target_lang: str = "vi") -> list[dict[str, Any]]:
    """Các ý của cảnh theo thứ tự, mỗi ý gắn với câu thoại nói tới nó (`at`).
    Có claim đúng ngôn ngữ thì dùng claim; nếu claim bị dính sai ngôn ngữ (vd. chép nguyên văn
    tiếng Anh từ PKB trên video Hindi/Trung/Việt), tự fallback về câu thoại tương ứng."""
    seg_by_id = dict(spec.narration)
    items: list[dict[str, Any]] = []
    seen_texts: set[str] = set()
    for c in spec.claims:
        at = next((s for s in c.get("segment_ids") or [] if s in seg_by_id), None)
        text = str(c["text"]).strip()
        if not text:
            continue
        if is_text_wrong_language(text, target_lang):
            alt = seg_by_id.get(at, "").strip() if at else ""
            if alt and not is_text_wrong_language(alt, target_lang):
                text = alt
            else:
                continue
        if text in seen_texts:
            continue
        seen_texts.add(text)
        items.append({"text": text, **({"at": at} if at else {})})
    if not items:
        items = [{"text": t, "at": sid} for sid, t in spec.narration]
    return items


def build_props(
    spec: SceneSpec,
    *,
    brand: str,
    url: str,
    cta_text: str,
    hook_text: str,
    target_lang: str = "vi",
) -> dict[str, Any]:
    """Props của layout gốc. Layout thay thế (punch, count_*, split_*) dùng cùng props."""
    items = _claim_items(spec, target_lang=target_lang)
    layout = spec.layout
    if layout == "hook":
        safe_hook = (
            hook_text if (hook_text and not is_text_wrong_language(hook_text, target_lang)) else ""
        )
        title = _clip_chars(safe_hook or items[0]["text"], 80)
        props: dict[str, Any] = {
            "brand": _text(brand, icon=BRAND_ICON),
            "title": _text(title, highlight=True),
            "chips": [],
        }
        if spec.image is not None:
            props["image"] = {"src": spec.image.resolve().as_uri()}
        return props
    if layout == "stat":
        c = next(c for c in spec.claims if isinstance(c.get("stat_display"), dict))
        sd = c["stat_display"]
        value = f"{sd.get('value', '')} {sd.get('unit') or ''}".strip()
        raw_scope = str(sd.get("scope") or "").strip()
        safe_scope = (
            raw_scope
            if (raw_scope and not is_text_wrong_language(raw_scope, target_lang))
            else brand
        )
        raw_label = str(sd.get("label") or c["text"]).strip()
        safe_label = (
            raw_label
            if (raw_label and not is_text_wrong_language(raw_label, target_lang))
            else (items[0]["text"] or spec.subtitle)
        )
        return {
            "eyebrow": _text(_clip_chars(safe_scope, 40)),
            "value": _text(_clip_chars(value, 14)),
            "label": _text(_clip_chars(safe_label, 70), highlight=True),
            "visual": {"icon": BRAND_ICON, "badge_icon": CHECK_ICON},
            "chips": [],
        }
    if layout == "feature_clip":
        title = _clip_chars(items[0]["text"] or spec.subtitle, 70)
        steps = [
            _text(
                _clip_chars(it["text"], 48),
                icon=CHECK_ICON,
                **({"at": it["at"]} if "at" in it else {}),
            )
            for it in items[1:4]
        ]
        props = {
            "eyebrow": _text(brand),
            "icon": BRAND_ICON,
            "title": _text(title, highlight=True),
            "steps": steps,
        }
        if url:
            props["url"] = url
        return props
    if layout == "cta":
        safe_cta = (
            cta_text if (cta_text and not is_text_wrong_language(cta_text, target_lang)) else ""
        )
        props = {
            "brand": _text(brand, icon=BRAND_ICON),
            "chips": [],
            "button": {"text": _clip_chars(safe_cta or items[0]["text"], 60)},
        }
        if url:
            props["url"] = url
        return props
    # claim (và layout thay thế punch / split_claim / count_card)
    return {
        "eyebrow": _text(brand),
        "icon": BRAND_ICON,
        "claim": _text(_clip_chars(items[0]["text"] or spec.subtitle, 90), highlight=True),
        "points": [
            _text(
                _clip_chars(it["text"], 70),
                icon=CHECK_ICON,
                **({"at": it["at"]} if "at" in it else {}),
            )
            for it in items[1:4]
        ],
    }


# ---------------------------------------------------------------------------
# Template: đổi layout, chuyển cảnh, đánh số đếm ngược
# ---------------------------------------------------------------------------


def transition_for(tpl: dict[str, Any], index: int) -> str:
    """Kiểu vào cảnh của cảnh thứ `index` (0 = cảnh đầu, không chuyển); xoay vòng từ cảnh 2."""
    kinds = tpl.get("transitions") or []
    if index == 0 or not kinds:
        return "none"
    return str(kinds[(index - 1) % len(kinds)])


def apply_template(specs: list[SceneSpec], tpl: dict[str, Any]) -> list[dict[str, Any]]:
    """Layout cuối cùng, kiểu vào cảnh và hạng đếm ngược cho từng cảnh."""
    swap = tpl.get("layouts") or {}
    layouts = [str(swap.get(s.layout, s.layout)) for s in specs]
    ranked = set(tpl.get("ranked") or [])
    n_ranked = sum(1 for lay in layouts if lay in ranked)
    out: list[dict[str, Any]] = []
    k = 0
    for i, lay in enumerate(layouts):
        rank = None
        if lay in ranked:
            rank = str(n_ranked - k)
            k += 1
        out.append({"layout": lay, "transition": transition_for(tpl, i), "rank": rank})
    return out


# ---------------------------------------------------------------------------
# Giọng đọc và mốc thời gian
# ---------------------------------------------------------------------------


def _synthesize_voice(
    items: list[tuple[str, str]], tts: Synthesizer, audio_dir: Path, settings: Settings
) -> ContinuousAudio:
    """Một giọng đọc liền mạch cho mọi câu. Hết cách liền mạch thì đọc từng câu rồi nối lại."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    continuous: ContinuousAudio | None = None
    synth_cont = getattr(tts, "synthesize_continuous", None)
    if callable(synth_cont):
        try:
            raw = synth_cont(items, audio_dir)
            continuous = raw if isinstance(raw, ContinuousAudio) else None
        except TtsError as exc:
            log.warning("template-library: TTS liền mạch lỗi (%s), đọc từng câu", exc)
    if continuous is not None:
        return continuous

    wavs: list[Path] = []
    spans: dict[str, tuple[float, float]] = {}
    cursor = 0.0
    for seg_id, text in items:
        wav, dur = tts.synthesize(seg_id, text, audio_dir)
        wavs.append(wav)
        spans[seg_id] = (round(cursor, 3), round(cursor + float(dur), 3))
        cursor += float(dur)
    merged = audio_dir / "template_library_voice.wav"
    listing = audio_dir / "template_library_voice.ffconcat"
    listing.write_text(
        "ffconcat version 1.0\n"
        + "\n".join(f"file '{str(w.resolve()).replace(chr(92), '/')}'" for w in wavs)
        + "\n",
        encoding="utf-8",
    )
    subprocess.run(
        [settings.ffmpeg_bin, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
         "-ar", str(SAMPLE_RATE), "-ac", "2", str(merged)],
        check=True, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    provider = str(getattr(tts, "provider", settings.tts_provider) or settings.tts_provider)
    return ContinuousAudio(merged, cursor, provider, spans, {})


def plan_timeline(specs: list[SceneSpec], voice: ContinuousAudio) -> list[dict[str, Any]]:
    """Ranh giới cảnh nằm giữa khoảng nghỉ của câu cuối cảnh trước và câu đầu cảnh sau.
    Mốc từng câu được tính từ đầu cảnh (cho nhịp theo câu của layout)."""
    spans: list[list[tuple[str, float, float]]] = []
    for s in specs:
        row = []
        for seg_id, _ in s.narration:
            span = voice.segments.get(seg_id)
            if span is None:
                raise TemplateLibraryError(f"TTS không trả mốc cho câu {seg_id}")
            row.append((seg_id, float(span[0]), float(span[1])))
        spans.append(row)
    total = max(float(voice.total_duration_s), spans[-1][-1][2]) + TAIL_S
    bounds = [0.0]
    for prev, cur in zip(spans, spans[1:], strict=False):
        bounds.append(round((prev[-1][2] + cur[0][1]) / 2, 3))
    bounds.append(round(total, 3))
    out = []
    for idx, row in enumerate(spans):
        start, end = bounds[idx], bounds[idx + 1]
        out.append(
            {
                "start": start,
                "end": end,
                "duration_s": round(end - start, 3),
                "segments": [
                    {"id": sid, "start": round(a - start, 3), "end": round(b - start, 3)}
                    for sid, a, b in row
                ],
                "words": {
                    sid: [
                        {
                            "text": w.text,
                            "s": round(w.start_s - start, 3),
                            "e": round(w.end_s - start, 3),
                        }
                        for w in voice.words_by_id.get(sid, [])
                    ]
                    for sid, _, _ in row
                },
            }
        )
    return out


def build_captions(
    spec: SceneSpec, plan: dict[str, Any], max_words: int = 7
) -> list[dict[str, Any]]:
    """Phụ đề: mỗi câu chia mảnh ≤ `max_words` từ. Có mốc từng từ của TTS (và số từ khớp) thì
    mảnh theo đúng mốc đó, không thì chia đều trong khoảng câu được đọc."""
    caps: list[dict[str, Any]] = []
    seg_time = {s["id"]: (s["start"], s["end"]) for s in plan["segments"]}
    for seg_id, text in spec.narration:
        start, end = seg_time[seg_id]
        words = text.split()
        timings = plan["words"].get(seg_id) or []
        exact = len(timings) == len(words) and len(words) > 0
        n_words = max(1, len(words))
        for lo in range(0, max(1, len(words)), max_words):
            chunk = words[lo : lo + max_words]
            hi = lo + len(chunk)
            if exact:
                a, b = timings[lo]["s"], timings[hi - 1]["e"]
            else:
                a = start + (end - start) * lo / n_words
                b = start + (end - start) * hi / n_words
            caps.append({"s": round(a, 3), "e": round(b + 0.02, 3), "text": " ".join(chunk)})
    return caps


# ---------------------------------------------------------------------------
# Clip thao tác → chuỗi khung ảnh (trang chụp từng khung nên không dùng <video>)
# ---------------------------------------------------------------------------


def _probe_size(settings: Settings, media: Path) -> tuple[int, int, float]:
    done = subprocess.run(
        [settings.ffprobe_bin, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:format=duration", "-of", "json", str(media)],
        check=True, capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    info = json.loads(done.stdout)
    stream = (info.get("streams") or [{}])[0]
    duration = float((info.get("format") or {}).get("duration") or 0.0)
    return int(stream.get("width") or 0), int(stream.get("height") or 0), duration


def extract_still_frame(settings: Settings, image: Path, out_dir: Path) -> dict[str, Any]:
    """Ảnh chụp màn hình → một khung `0001.jpg` (giữ nguyên suốt cảnh)."""
    width, height, _ = _probe_size(settings, image)
    if width <= 0 or height <= 0:
        raise TemplateLibraryError(f"không đọc được kích thước ảnh {image.name}")
    out_dir.mkdir(parents=True, exist_ok=True)
    scale_w = min(CLIP_FRAME_MAX_W, width) // 2 * 2
    done = subprocess.run(
        [settings.ffmpeg_bin, "-y", "-v", "error", "-i", str(image), "-frames:v", "1",
         "-vf", f"scale={scale_w}:-2:flags=bicubic", "-q:v", "3", str(out_dir / "0001.jpg")],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    if done.returncode != 0 or not (out_dir / "0001.jpg").is_file():
        raise TemplateLibraryError(f"chuẩn hoá ảnh {image.name} lỗi: {done.stderr[-400:]}")
    return {
        "base": out_dir.resolve().as_uri() + "/",
        "count": 1,
        "fps": FPS,
        "aspect": f"{width} / {height}",
        "ar": round(width / height, 5),
        "speed": 1.0,
    }


def extract_clip_frames(
    settings: Settings,
    clip: Path,
    scene_s: float,
    out_dir: Path,
    *,
    start_s: float = 0.0,
    clip_duration_s: float = 0.0,
) -> dict[str, Any]:
    """Tua clip cho vừa thời lượng cảnh (tốc độ 0,6–2,0 như spike gốc; quá ngắn thì giữ khung
    cuối, quá dài thì cắt đoạn đầu) và ghi `NNNN.jpg` ở 30 khung/s."""
    width, height, duration = _probe_size(settings, clip)
    if width <= 0 or height <= 0:
        raise TemplateLibraryError(f"không đọc được kích thước clip {clip.name}")
    seek_s = max(0.0, float(start_s or 0.0))
    avail_dur = (
        float(clip_duration_s)
        if clip_duration_s > 0
        else (max(0.4, duration - seek_s) if duration > 0 else 0.0)
    )
    speed = 1.0 if avail_dur <= 0 else min(MAX_CLIP_SPEED, max(MIN_CLIP_SPEED, avail_dur / scene_s))
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()
    scale_w = min(CLIP_FRAME_MAX_W, width) // 2 * 2
    seek_args = ["-ss", f"{seek_s:.3f}"] if seek_s > 0.01 else []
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
            f"{scene_s * speed:.3f}",
            "-vf",
            f"setpts=(PTS-STARTPTS)/{speed:.4f},fps={FPS},scale={scale_w}:-2:flags=lanczos",
            "-q:v",
            "3",
            str(out_dir / "%04d.jpg"),
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    count = len(list(out_dir.glob("*.jpg")))
    if done.returncode != 0 or count == 0:
        raise TemplateLibraryError(f"tách khung clip {clip.name} lỗi: {done.stderr[-400:]}")
    return {
        "base": (out_dir.resolve().as_uri() + "/"),
        "count": count,
        "fps": FPS,
        "aspect": f"{width} / {height}",
        "ar": round(width / height, 5),
        "speed": round(speed, 3),
    }


# ---------------------------------------------------------------------------
# Dựng trang cảnh
# ---------------------------------------------------------------------------

_VIDEO_TAG = re.compile(r"<video\b[^>]*\bdata-src=\"clip\.src\"[^>]*></video>")

_STAGE_CSS = """
html, body { margin: 0; background: #000; }
#cap { position: absolute; left: var(--pad); right: var(--pad); z-index: 60; text-align: center;
  font-family: var(--font); font-weight: 700; color: #fff; visibility: hidden;
  pointer-events: none; }
#cap span { padding: 0.12em 0.5em; border-radius: 0.4em; background: rgba(0, 0, 0, 0.66);
  line-height: 1.55; -webkit-box-decoration-break: clone; box-decoration-break: clone; }
.r916 #cap { bottom: 300px; font-size: 46px; }
.r169 #cap { bottom: 64px; font-size: 38px; }
"""


def _asset_uri(rel: str) -> str:
    return (LIBRARY_DIR / rel).resolve().as_uri()


def compose_scene_html(
    *,
    spec: SceneSpec,
    plan: dict[str, Any],
    final: dict[str, Any],
    tpl: dict[str, Any],
    ratio: str,
    zoom: float,
    scene_index: int,
    clip_info: dict[str, Any] | None,
    lang: str = "vi",
) -> str:
    """Trang HTML tĩnh của một cảnh: CSS thư viện + layout đã đổ dữ liệu + phụ đề."""
    layout = final["layout"]
    fragment = _layout_fragment(layout)
    props = json.loads(json.dumps(spec.props))  # bản sao sâu
    css: dict[str, str] = {
        "--dur": f"{plan['duration_s']:.3f}s",
        "--news-badge": json.dumps(ui_label("news_badge", lang), ensure_ascii=False),
    }
    seg_at: dict[str, float] = {}
    for n, seg in enumerate(plan["segments"], start=1):
        css[f"--b{n}"] = f"{seg['start']:.3f}s"
        seg_at[seg["id"]] = seg["start"]
    if final["rank"] is not None:
        props["rank"] = final["rank"]
    if clip_info is not None:
        fragment, n_sub = _VIDEO_TAG.subn(
            '<img data-src="clip.src" data-clip-frames alt="" />', fragment
        )
        if n_sub == 0:
            raise TemplateLibraryError(f"layout {layout} không có ô clip để gắn khung hình")
        props.setdefault("clip", {})["src"] = clip_info["base"] + "0001.jpg"
        css["--clip-aspect"] = clip_info["aspect"]
        css["--clip-ar"] = str(clip_info["ar"])
    variables = {
        "props": props,
        "css": css,
        "seg_at": seg_at,
        "transition": final["transition"],
        "index": scene_index,
    }
    attr = html.escape(json.dumps(variables, ensure_ascii=False), quote=True)
    flags = [f"tpl-{tpl['id']}"]
    if tpl.get("camera"):
        flags.append("cam-on")
    if tpl.get("words"):
        flags.append("words-on")
    root_cls = " ".join([RATIO_CLASS[ratio], f"preset-{tpl['preset']}", *flags])
    out_cls = " tr-out" if tpl.get("exit") else ""
    zoom_css = f"html {{ zoom: {zoom:.6f}; }}" if abs(zoom - 1.0) > 1e-6 else ""
    return f"""<!doctype html>
<html lang="{html.escape(lang)}">
<head>
<meta charset="utf-8">
<link rel="stylesheet" href="{_asset_uri("base.css")}">
<link rel="stylesheet" href="{_asset_uri("motion.css")}">
<link rel="stylesheet" href="{_asset_uri(f"presets/{tpl['preset']}.css")}">
<style>{_STAGE_CSS}{zoom_css}</style>
<script>{_icons_js()}</script>
<script src="{_asset_uri("runtime.js")}"></script>
</head>
<body>
<div id="root" class="{root_cls}">
<div class="clip scene-host" data-scene="{spec.scene_id}" data-vars="{attr}">
<div class="tr-wrap{out_cls}" style="--dur: {plan["duration_s"]:.3f}s">
{fragment}</div></div>
<div id="cap"><span></span></div>
</div>
<script src="{_asset_uri("stage.js")}"></script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Âm thanh
# ---------------------------------------------------------------------------


def assemble_audio(
    *,
    voice_wav: Path,
    total_s: float,
    pop_times: list[float],
    output_dir: Path,
    settings: Settings,
    bgm_preset: str,
) -> Path:
    """Giọng + nhạc nền (tự hạ khi có giọng, sidechain) + tiếng pop đầu câu → WAV 48 kHz."""
    master = output_dir / "template_library_master_audio.wav"
    bgm_path = resolve_bgm_path(bgm_preset)
    sfx_wav = output_dir / "template_library_sfx.wav"
    has_sfx = False
    if pop_times:
        build_sfx_track(sfx_wav, total_s, [SfxEvent("pop", t, 1.0) for t in pop_times])
        has_sfx = sfx_wav.is_file()

    cmd = [settings.ffmpeg_bin, "-y", "-v", "error", "-i", str(voice_wav)]
    parts = [
        f"[0:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
        f"apad=whole_dur={total_s:.3f},atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
        + (
            "asplit=2[v_clean][v_sc]"
            if bgm_path is not None and bgm_path.is_file()
            else "anull[v_clean]"
        )
    ]
    labels = ["[v_clean]"]
    n = 1
    if bgm_path is not None and bgm_path.is_file():
        cmd += ["-stream_loop", "-1", "-i", str(bgm_path)]
        fade_out_st = max(0.0, total_s - 0.9)
        bgm_db = bgm_base_volume_db(bgm_preset) + 3.0
        parts.append(
            f"[{n}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,volume={bgm_db:.1f}dB,"
            f"afade=t=in:st=0:d=0.30,afade=t=out:st={fade_out_st:.3f}:d=0.90[bgm_lvl]"
        )
        parts.append(
            "[bgm_lvl][v_sc]sidechaincompress=threshold=0.02:ratio=4.5:attack=30:release=300:makeup=1[bgm_clean]"
        )
        labels.append("[bgm_clean]")
        n += 1
    if has_sfx:
        cmd += ["-i", str(sfx_wav)]
        parts.append(
            f"[{n}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,volume=-6.5dB[sfx_clean]"
        )
        labels.append("[sfx_clean]")
    if len(labels) == 1:
        parts.append(f"{labels[0]}alimiter=limit=0.95[aout]")
    else:
        parts.append(
            f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0,alimiter=limit=0.95[aout]"
        )
    cmd += [
        "-filter_complex",
        ";".join(parts),
        "-map",
        "[aout]",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "2",
        str(master),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180)
    return master


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------


def _probe_video(settings: Settings, video: Path) -> dict[str, Any]:
    done = subprocess.run(
        [settings.ffprobe_bin, "-v", "error", "-show_entries",
         "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate",
         "-of", "json", str(video)],
        check=True, capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    return dict(json.loads(done.stdout))


def render_template_library(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> tuple[Path, dict[str, Any]]:
    """Dựng video bằng một template của thư viện (`options["template"]`)."""
    started = time.monotonic()
    template_id = str(options.get("template") or "").strip().lower()
    library = load_library()
    if template_id not in library:
        raise TemplateLibraryError(
            f"template {template_id!r} không có trong thư viện (có: {', '.join(library)})"
        )
    tpl = library[template_id]
    ratio = str(options.get("aspect_ratio") or "16:9").strip()
    if ratio not in DESIGN_SIZE:
        raise TemplateLibraryError("aspect_ratio chỉ nhận 16:9 hoặc 9:16")
    resolution = str(options.get("resolution") or "720p").strip()
    if resolution not in {"720p", "1080p"}:
        raise TemplateLibraryError("resolution chỉ nhận 720p hoặc 1080p")
    design_w, design_h = DESIGN_SIZE[ratio]
    if resolution == "1080p":
        width, height = design_w, design_h
    else:
        width, height = (1280, 720) if ratio == "16:9" else (720, 1280)
    zoom = width / design_w

    product_name = str(options.get("product_name") or "").strip() or "Sản phẩm"
    target_lang = resolve_video_language(options, script)
    website_url = str(options.get("website_url") or "").strip()
    raw_cta, raw_hook = script.get("cta"), script.get("hook")
    cta: dict[str, Any] = raw_cta if isinstance(raw_cta, dict) else {}
    hook: dict[str, Any] = raw_hook if isinstance(raw_hook, dict) else {}
    destination = str(cta.get("destination") or "").strip()
    url = _host(destination) or _host(website_url)

    include_product_demo = resolve_include_product_demo(options, template_id)
    specs = build_scene_specs(script, options, settings)
    for spec in specs:
        spec.props = {}  # đổ sau khi biết thời lượng cảnh (clip cần độ dài)

    output_dir.mkdir(parents=True, exist_ok=True)
    items = [seg for s in specs for seg in s.narration]
    voice = _synthesize_voice(items, tts, output_dir / "audio", settings)
    timeline = plan_timeline(specs, voice)
    finals = apply_template(specs, tpl)
    total_s = timeline[-1]["end"]

    stages_dir = output_dir / "stages"
    stages_dir.mkdir(parents=True, exist_ok=True)
    scene_jobs: list[SceneJob] = []
    scene_manifest: list[dict[str, Any]] = []
    clip_scenes = 0
    for idx, (spec, plan, final) in enumerate(zip(specs, timeline, finals, strict=True)):
        clip_info: dict[str, Any] | None = None
        if final["layout"] in {"feature_clip", "count_clip", "split_clip"}:
            frames_dir = output_dir / "clip_frames" / spec.scene_id
            if spec.clip is not None:
                clip_info = extract_clip_frames(
                    settings,
                    spec.clip,
                    plan["duration_s"],
                    frames_dir,
                    start_s=spec.clip_start_s,
                    clip_duration_s=spec.clip_duration_s,
                )
                clip_scenes += 1
            elif spec.image is not None:
                clip_info = extract_still_frame(settings, spec.image, frames_dir)
        spec.props = build_props(
            spec,
            brand=product_name,
            url=url,
            cta_text=str(cta.get("text") or ""),
            hook_text=str(hook.get("text") or ""),
            target_lang=target_lang,
        )
        stage = stages_dir / f"{spec.scene_id}.html"
        stage.write_text(
            compose_scene_html(
                spec=spec, plan=plan, final=final, tpl=tpl, ratio=ratio, zoom=zoom,
                scene_index=idx, clip_info=clip_info, lang=target_lang,
            ),
            encoding="utf-8",
        )  # fmt: skip
        payload: dict[str, Any] = {
            "scene_start_s": plan["start"],
            "captions": build_captions(spec, plan),
            "layout": final["layout"],
            "rank": final["rank"],
        }
        extra: list[Path] = []
        if clip_info is not None:
            payload["clip"] = {k: clip_info[k] for k in ("base", "count", "fps")}
            media = spec.clip or spec.image
            if media is not None:
                st = media.stat()
                payload["clip_sig"] = (
                    f"{media.name}:{st.st_size}:{st.st_mtime_ns}:{round(spec.clip_start_s, 3)}"
                )
        if spec.image is not None:
            extra.append(spec.image)
        scene_jobs.append(
            SceneJob(
                index=idx, scene_id=spec.scene_id, stage_html=stage, payload=payload,
                start_s=plan["start"], end_s=plan["end"], width=width, height=height, fps=FPS,
                cache_namespace=f"template-library:{template_id}", extra_asset_paths=tuple(extra),
            )
        )  # fmt: skip
        scene_manifest.append(
            {
                "scene_id": spec.scene_id,
                "role": spec.role,
                "layout": final["layout"],
                "transition": final["transition"],
                "start": plan["start"],
                "end": plan["end"],
                "start_s": plan["start"],
                "end_s": plan["end"],
                "duration_s": plan["duration_s"],
                "demo_clip_id": spec.demo_clip_id if spec.clip is not None else None,
            }
        )

    bgm_preset = normalize_bgm_preset(
        options.get("bgm_preset"), default=TEMPLATE_BGM_PRESET.get(template_id, "none")
    )
    sfx_preset = normalize_sfx_preset(options.get("sfx_preset"), default="subtle")
    pop_times: list[float] = []
    if tpl.get("sfx") == "pop" and sfx_preset != "none":
        starts = sorted(p["start"] + s["start"] for p in timeline for s in p["segments"])
        pop_times = [round(t, 3) for t in starts[1:]]
    master_wav = assemble_audio(
        voice_wav=voice.audio_path, total_s=total_s, pop_times=pop_times,
        output_dir=output_dir, settings=settings, bgm_preset=bgm_preset,
    )  # fmt: skip

    scene_files, stats = render_scenes_parallel(
        scene_jobs, scenes_dir=output_dir / "scenes", settings=settings
    )
    final_video = output_dir / "final.mp4"
    stitch_scenes_and_mix_audio(
        scene_files=scene_files, master_audio_wav=master_wav, output_video=final_video,
        settings=settings, transition="none", fps=FPS,
    )  # fmt: skip

    # Dọn khung clip tạm (có thể hàng trăm MB); manifest và cache cảnh vẫn giữ.
    shutil.rmtree(output_dir / "clip_frames", ignore_errors=True)

    elapsed = round(time.monotonic() - started, 2)
    probe = _probe_video(settings, final_video)
    streams = probe.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), {})
    actual_dur = float((probe.get("format") or {}).get("duration") or total_s)
    technical = (
        v_stream.get("codec_name") == "h264"
        and a_stream.get("codec_name") == "aac"
        and int(v_stream.get("width") or 0) == width
        and int(v_stream.get("height") or 0) == height
        and actual_dur >= 2.0
    )
    media_present = any(s.image is not None or s.clip is not None for s in specs)
    manifest: dict[str, Any] = {
        "video_path": str(final_video.resolve()),
        "template": template_id,
        "ratio": ratio,
        "aspect_ratio": ratio,
        "resolution": resolution,
        "width": width,
        "height": height,
        "fps": FPS,
        "duration_s": round(actual_dur, 3),
        "tts_provider": voice.provider,
        "bgm_preset": bgm_preset,
        "sfx_preset": sfx_preset if pop_times else "none",
        "scene_count": len(scene_manifest),
        "clip_scenes": clip_scenes,
        "include_product_demo": include_product_demo,
        "product_demo_clips_used": clip_scenes,
        "product_demo_clip_ids": [
            s.demo_clip_id for s in specs if s.clip is not None and s.demo_clip_id
        ],
        "scenes": scene_manifest,
        "render_elapsed_s": elapsed,
        "render_seconds": elapsed,
        "cache_hits": stats.cache_hits,
        "qa": {
            "technical_passed": technical,
            "product_media_present": media_present,
            "include_product_demo": include_product_demo,
            "product_demo_clips_used": clip_scenes,
            "passed": technical,
            "warnings": [] if media_present else ["không có ảnh/clip sản phẩm trong cảnh nào"],
        },
        "probe": probe,
        "video_probe": probe,
    }
    (output_dir / "result_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log.info(
        "Rendered %s (%dx%d, %.2fs, scenes=%d, clips=%d, hits=%d) in %.1fs",
        template_id,
        width,
        height,
        total_s,
        len(scene_manifest),
        clip_scenes,
        stats.cache_hits,
        elapsed,
    )
    return final_video, manifest
