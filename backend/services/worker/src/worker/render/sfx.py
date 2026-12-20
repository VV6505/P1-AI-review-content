"""Tổng hợp hiệu ứng âm thanh (SFX) sạch, nhẹ và đồng bộ chính xác mốc chuyển cảnh.

Dùng tổng hợp dạng sóng thuần Python (48kHz 16-bit PCM) — không phụ thuộc file tải ngoài,
không tốn quota API và không dính bản quyền. Xuất một track `sfx_track.wav` duy nhất để
FFmpeg trộn nhẹ dưới giọng đọc (`amix` + `alimiter`).
"""

from __future__ import annotations

import array
import math
import random
import wave
from dataclasses import dataclass
from pathlib import Path

SAMPLE_RATE = 48_000
VALID_SFX_PRESETS = ("subtle", "energetic", "dramatic", "ui-minimal", "none")
VALID_BGM_PRESETS = (
    "none",
    "lofi-tech",
    "upbeat-social",
    "corporate-clean",
    "kinetic-funk",
    "minimal-tech",
    "stomp-percussion",
)
BGM_ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "bgm"
BGM_PRESET_DB: dict[str, float] = {
    "lofi-tech": -18.0,
    "upbeat-social": -16.0,
    "corporate-clean": -20.0,
    "kinetic-funk": -13.0,
    "minimal-tech": -11.0,
    "stomp-percussion": -8.0,
}


@dataclass(frozen=True)
class SfxEvent:
    kind: str  # whoosh | whip_whoosh | pop | click | key_tick | ripple_bloom | riser | sub_drop
    time_s: float
    gain: float = 1.0


def _synth_pop(duration_s: float = 0.065) -> list[float]:
    """Tiếng pop/bubble UI tròn ấm (320Hz -> 780Hz), gọn sắc nét."""
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        frac = i / max(1, n - 1)
        freq = 320.0 + 460.0 * (frac**0.65)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        attack = min(1.0, t / 0.004)
        decay = math.exp(-t / 0.017)
        val = (math.sin(phase) * 0.82 + math.sin(phase * 2.0) * 0.18) * attack * decay
        out.append(val)
    return out


def _synth_whoosh(duration_s: float = 0.28) -> list[float]:
    """Tiếng whoosh chuyển cảnh êm, lọc thông thấp biến thiên (không chói tai)."""
    rng = random.Random(4207)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    lp1 = 0.0
    lp2 = 0.0
    # Bộ lọc thông cao nhẹ để bỏ ù trầm
    hp_prev_in = 0.0
    hp_prev_out = 0.0
    for i in range(n):
        frac = i / max(1, n - 1)
        # Đường cong chuông mượt đỉnh ở giữa đoạn chuyển cảnh
        env = math.sin(math.pi * frac) ** 1.7
        noise = rng.uniform(-1.0, 1.0)
        # Tần số cắt tăng từ 260Hz lên ~1450Hz ở giữa rồi dịu xuống
        cutoff = 260.0 + 1190.0 * (math.sin(math.pi * frac) ** 1.2)
        alpha = min(0.85, (2.0 * math.pi * cutoff) / (SAMPLE_RATE + 2.0 * math.pi * cutoff))
        lp1 += alpha * (noise - lp1)
        lp2 += alpha * (lp1 - lp2)
        # High-pass ~160Hz
        hp_out = 0.978 * (hp_prev_out + lp2 - hp_prev_in)
        hp_prev_in = lp2
        hp_prev_out = hp_out
        out.append(hp_out * env * 1.45)
    return out


def _synth_chime(notes_hz: tuple[float, ...], step_s: float, tail_s: float) -> list[float]:
    """Hợp âm chuông ấm sáng (dùng cho mở đầu / nút CTA cuối)."""
    total_s = step_s * max(0, len(notes_hz) - 1) + tail_s
    n = int(SAMPLE_RATE * total_s)
    buf = [0.0] * n
    for idx, freq in enumerate(notes_hz):
        start = int(idx * step_s * SAMPLE_RATE)
        note_n = int(tail_s * SAMPLE_RATE)
        for j in range(note_n):
            pos = start + j
            if pos >= n:
                break
            t = j / SAMPLE_RATE
            attack = min(1.0, t / 0.008)
            decay = math.exp(-t / (tail_s * 0.34))
            tone = (
                math.sin(2.0 * math.pi * freq * t) * 0.72
                + math.sin(2.0 * math.pi * (freq * 2.0) * t) * 0.20
                + math.sin(2.0 * math.pi * (freq * 3.0) * t) * 0.08
            )
            buf[pos] += tone * attack * decay * (0.72 / max(1, len(notes_hz) ** 0.5))
    return buf


def _synth_click(duration_s: float = 0.036) -> list[float]:
    """Tiếng click chuột sắc gọn cho hoạt ảnh con trỏ chọn chữ."""
    rng = random.Random(101)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        env = math.exp(-t / 0.0045)
        snap = (
            math.sin(2.0 * math.pi * 2450.0 * t) * 0.55
            + math.sin(2.0 * math.pi * 5100.0 * t) * 0.35
        )
        tick = rng.uniform(-1.0, 1.0) * 0.36 * math.exp(-t / 0.002)
        out.append((snap + tick) * env * 0.92)
    return out


def _synth_whip_whoosh(duration_s: float = 0.22) -> list[float]:
    """Tiếng whip-pan gắt & nhanh hơn whoosh thường, hợp chuyển cảnh kinetic."""
    rng = random.Random(8819)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    lp1 = lp2 = hp_in = hp_out = 0.0
    for i in range(n):
        frac = i / max(1, n - 1)
        env = (math.sin(math.pi * frac) ** 1.35) * (0.75 + 0.35 * math.sin(math.pi * frac * 2.0))
        noise = rng.uniform(-1.0, 1.0)
        cutoff = 420.0 + 2600.0 * (math.sin(math.pi * frac) ** 1.05)
        alpha = min(0.88, (2.0 * math.pi * cutoff) / (SAMPLE_RATE + 2.0 * math.pi * cutoff))
        lp1 += alpha * (noise - lp1)
        lp2 += alpha * (lp1 - lp2)
        hp_out = 0.968 * (hp_out + lp2 - hp_in)
        hp_in = lp2
        out.append(math.tanh(hp_out * 1.9) * env * 1.2)
    return out


def _synth_sub_drop(duration_s: float = 0.34) -> list[float]:
    """Tiếng sub-bass impact trầm uy lực cho các cú đập chữ cỡ lớn / chuyển chương."""
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 160.0 * math.exp(-t / 0.055) + 42.0
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        attack = min(1.0, t / 0.003)
        decay = math.exp(-t / 0.11)
        punch = math.sin(2.0 * math.pi * 620.0 * t) * math.exp(-t / 0.008) * 0.25
        out.append((math.tanh(math.sin(phase) * 1.55) * 0.88 + punch) * attack * decay)
    return out


def _synth_riser(duration_s: float = 0.55) -> list[float]:
    """Tiếng riser hút lên tăng kịch tính trước khi rơi vào cảnh cao trào."""
    rng = random.Random(5512)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    lp = 0.0
    phase = 0.0
    for i in range(n):
        frac = i / max(1, n - 1)
        noise = rng.uniform(-1.0, 1.0)
        cutoff = 300.0 + 4200.0 * (frac**2.1)
        alpha = min(0.88, (2.0 * math.pi * cutoff) / (SAMPLE_RATE + 2.0 * math.pi * cutoff))
        lp += alpha * (noise - lp)
        tone_f = 240.0 + 960.0 * (frac**2.0)
        phase += 2.0 * math.pi * tone_f / SAMPLE_RATE
        env = (frac**2.2) * (1.0 - max(0.0, (frac - 0.94) / 0.06))
        out.append((lp * 0.72 + math.sin(phase) * 0.28) * env * 0.85)
    return out


def _synth_key_tick(duration_s: float = 0.024) -> list[float]:
    """Tiếng gõ phím cơ gọn nhẹ, sạch sẽ cho cảnh gõ prompt AI."""
    rng = random.Random(303)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        env = math.exp(-t / 0.0032)
        body = (
            math.sin(2.0 * math.pi * 1850.0 * t) * 0.45
            + math.sin(2.0 * math.pi * 4200.0 * t) * 0.35
        )
        tick = rng.uniform(-1.0, 1.0) * 0.30 * math.exp(-t / 0.0018)
        out.append((body + tick) * env * 0.72)
    return out


def _synth_ripple_bloom(duration_s: float = 0.42) -> list[float]:
    """Âm click nút gọn kèm vòng hòa âm lan tỏa cho cảnh one [click]."""
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        click = math.sin(2.0 * math.pi * 2600.0 * t) * math.exp(-t / 0.004) * 0.55
        bloom_env = min(1.0, t / 0.015) * math.exp(-t / 0.16)
        chord = (
            math.sin(2.0 * math.pi * 554.37 * t) * 0.45
            + math.sin(2.0 * math.pi * 659.25 * t) * 0.32
            + math.sin(2.0 * math.pi * 880.0 * t) * 0.23
        )
        out.append(click + chord * bloom_env * 0.55)
    return out


def _synth_bass_hit(
    duration_s: float = 0.22, *, f_start: float = 148.0, f_end: float = 48.0
) -> list[float]:
    """Tiếng trống bass stomp gọn chắc, độ ấm tròn, không rè hay vỡ đỉnh."""
    rng = random.Random(7101)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    phase = 0.0
    lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = f_end + (f_start - f_end) * math.exp(-t / 0.032)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        attack = min(1.0, t / 0.0025)
        body = math.sin(phase) * math.exp(-t / 0.068)
        # Mũi gõ trống rất ngắn đã lọc thông thấp để tạo lực mà không chói
        noise = rng.uniform(-1.0, 1.0)
        lp += 0.18 * (noise - lp)
        punch = lp * math.exp(-t / 0.008) * 0.28
        fade_out = 1.0 if i < n - 480 else (n - i) / 480.0
        out.append((body * 0.86 + punch) * attack * fade_out * 0.85)
    return out


def _synth_perc_hit(duration_s: float = 0.145, *, brightness: float = 0.34) -> list[float]:
    """Tiếng vỗ tay / snare stomp chắc sạch, lọc bỏ tần số chói gây rè."""
    rng = random.Random(7209)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    lp = 0.0
    hp_prev_in = 0.0
    hp_prev_out = 0.0
    phase = 0.0
    tap_offsets = (0.0, 0.008, 0.017)
    for i in range(n):
        t = i / SAMPLE_RATE
        raw = rng.uniform(-1.0, 1.0)
        # Thông cao ~420Hz bỏ ù nền, sau đó thông thấp giữ tiếng vỗ tay êm gọn
        hp = 0.94 * (hp_prev_out + raw - hp_prev_in)
        hp_prev_in = raw
        hp_prev_out = hp
        lp += brightness * (hp - lp)
        clap_env = 0.0
        for off in tap_offsets:
            dt = t - off
            if dt >= 0.0:
                clap_env += math.exp(-dt / 0.022) * (0.42 if off > 0 else 0.58)
        freq = 195.0 - 55.0 * min(1.0, t / 0.05)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        snare_body = math.sin(phase) * math.exp(-t / 0.026) * 0.36
        attack = min(1.0, t / 0.0018)
        fade_out = 1.0 if i < n - 384 else (n - i) / 384.0
        out.append((lp * clap_env * 0.72 + snare_body) * attack * fade_out * 0.82)
    return out


def _synth_perc_accent(duration_s: float = 0.090) -> list[float]:
    """Tiếng gõ dùi gỗ / rimshot / woodblock đanh gọn kiểu Stomp acoustic."""
    rng = random.Random(7313)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        attack = min(1.0, t / 0.0012)
        # Cộng hưởng gỗ rỗng (woodblock / rimshot ~760Hz + 1480Hz) kèm tiếng gõ dùi ngắn
        wood = (
            math.sin(2.0 * math.pi * 760.0 * t) * 0.62 + math.sin(2.0 * math.pi * 1480.0 * t) * 0.38
        ) * math.exp(-t / 0.015)
        lp += 0.36 * (rng.uniform(-1.0, 1.0) - lp)
        stick = lp * math.exp(-t / 0.0045) * 0.34
        fade_out = 1.0 if i < n - 240 else (n - i) / 240.0
        out.append((wood + stick) * attack * fade_out * 0.84)
    return out


def _synth_digital_tick(duration_s: float = 0.042) -> list[float]:
    """Tiếng gõ dùi trống / búng tay (stick tap & finger snap) giòn khô kiểu Stomp."""
    rng = random.Random(7417)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    hp_in = 0.0
    hp_out = 0.0
    lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        raw = rng.uniform(-1.0, 1.0)
        hp = 0.80 * (hp_out + raw - hp_in)
        hp_in = raw
        hp_out = hp
        lp += 0.38 * (hp - lp)
        attack = min(1.0, t / 0.001)
        snap = lp * math.exp(-t / 0.006) * 0.55
        wood_click = (
            math.sin(2.0 * math.pi * 1650.0 * t) * 0.50
            + math.sin(2.0 * math.pi * 2850.0 * t) * 0.25
        ) * math.exp(-t / 0.008)
        fade_out = 1.0 if i < n - 144 else (n - i) / 144.0
        out.append((snap + wood_click) * attack * fade_out * 0.72)
    return out


def _synth_slash_cut(duration_s: float = 0.19) -> list[float]:
    """Tiếng chém gió nhanh cho chuyển cảnh slash_swap."""
    rng = random.Random(7523)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    lp = 0.0
    for i in range(n):
        frac = i / max(1, n - 1)
        cutoff = 700.0 + 2900.0 * math.sin(math.pi * frac)
        alpha = min(0.65, (2.0 * math.pi * cutoff) / (SAMPLE_RATE + 2.0 * math.pi * cutoff))
        lp += alpha * (rng.uniform(-1.0, 1.0) - lp)
        env = (math.sin(math.pi * frac) ** 1.6) * 0.74
        out.append(lp * env)
    return out


def _synth_flash_impact(duration_s: float = 0.55) -> list[float]:
    """Tiếng bass boom gọn ấm cho điểm nhấn flash impact."""
    rng = random.Random(7621)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    phase = 0.0
    lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 38.0 + 78.0 * math.exp(-t / 0.065)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        attack = min(1.0, t / 0.004)
        sub = math.sin(phase) * math.exp(-t / 0.18)
        lp += 0.12 * (rng.uniform(-1.0, 1.0) - lp)
        air = lp * math.exp(-t / 0.06) * 0.30
        fade_out = 1.0 if i < n - 960 else (n - i) / 960.0
        out.append((sub * 0.82 + air) * attack * fade_out * 0.85)
    return out


def _synth_impact_tail(duration_s: float = 1.35) -> list[float]:
    """Tiếng impact kết thúc ấm sâu kèm đuôi ngân êm."""
    rng = random.Random(7727)
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    phase = 0.0
    lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 36.0 + 74.0 * math.exp(-t / 0.08)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        attack = min(1.0, t / 0.005)
        sub = math.sin(phase) * math.exp(-t / 0.34)
        shimmer = (
            math.sin(2.0 * math.pi * 220.0 * t) * 0.14 + math.sin(2.0 * math.pi * 330.0 * t) * 0.10
        ) * math.exp(-t / 0.55)
        lp += 0.10 * (rng.uniform(-1.0, 1.0) - lp)
        air = lp * math.exp(-t / 0.16) * 0.24
        fade_out = 1.0 if i < n - 2400 else (n - i) / 2400.0
        out.append((sub * 0.74 + shimmer + air) * attack * fade_out * 0.82)
    return out


def _synth_glitch_blip(duration_s: float = 0.055) -> list[float]:
    """Tiếng blip điện tử sạch kiểu Swiss Lab."""
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        frac = i / max(1, n - 1)
        freq = 1150.0 + 700.0 * frac
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        attack = min(1.0, t / 0.002)
        env = math.exp(-t / 0.015)
        out.append(math.sin(phase) * attack * env * 0.48)
    return out


def _synth_synth_chord(duration_s: float = 1.35) -> list[float]:
    """Hợp âm synth ấm gọn kết thúc cho Swiss Lab."""
    n = int(SAMPLE_RATE * duration_s)
    out: list[float] = []
    freqs = (261.63, 329.63, 392.00, 493.88)
    for i in range(n):
        t = i / SAMPLE_RATE
        attack = min(1.0, t / 0.025)
        env = math.exp(-t / 0.48)
        fade_out = 1.0 if i < n - 2400 else (n - i) / 2400.0
        val = sum(math.sin(2.0 * math.pi * f * t) for f in freqs) / len(freqs)
        out.append(val * attack * env * fade_out * 0.62)
    return out


def _render_clip(kind: str) -> list[float]:
    if kind == "whoosh":
        return _synth_whoosh()
    if kind == "whip_whoosh":
        return _synth_whip_whoosh()
    if kind == "pop":
        return _synth_pop()
    if kind == "click":
        return _synth_click()
    if kind == "key_tick":
        return _synth_key_tick()
    if kind == "ripple_bloom":
        return _synth_ripple_bloom()
    if kind == "sub_drop":
        return _synth_sub_drop()
    if kind == "riser":
        return _synth_riser()
    if kind in {"bass_hit", "stomp_kick"}:
        return _synth_bass_hit()
    if kind in {"perc_hit", "clap_hit"}:
        return _synth_perc_hit()
    if kind == "perc_accent":
        return _synth_perc_accent()
    if kind == "digital_tick":
        return _synth_digital_tick()
    if kind == "slash_cut":
        return _synth_slash_cut()
    if kind == "flash_impact":
        return _synth_flash_impact()
    if kind == "impact_tail":
        return _synth_impact_tail()
    if kind == "tech_kick":
        return _synth_bass_hit(duration_s=0.19, f_start=136.0, f_end=46.0)
    if kind == "tech_clap":
        return _synth_perc_hit(duration_s=0.12, brightness=0.38)
    if kind == "glitch_blip":
        return _synth_glitch_blip()
    if kind == "synth_chord":
        return _synth_synth_chord()
    if kind == "intro_chime":
        return _synth_chime((523.25, 783.99), step_s=0.075, tail_s=0.30)  # C5 -> G5
    if kind == "cta_chime":
        return _synth_chime((523.25, 659.25, 783.99, 1046.50), step_s=0.065, tail_s=0.38)
    return _synth_pop()


def normalize_sfx_preset(raw: object, *, default: str = "subtle") -> str:
    val = str(raw or "").strip().lower()
    if val in {"off", "none", "mute", "disabled", "false", "0"}:
        return "none"
    if val in {"ui-minimal", "minimal", "saas", "ui", "clean"}:
        return "ui-minimal"
    if val in {"dramatic", "kinetic", "promo", "hype", "impact"}:
        return "dramatic"
    if val in {"energetic", "reels", "punchy", "high"}:
        return "energetic"
    if val in {"subtle", "soft", "on", "true", "1", "auto"}:
        return "subtle"
    return default


def normalize_bgm_preset(raw: object, *, default: str = "none") -> str:
    val = str(raw or "").strip().lower()
    if val in {"off", "none", "mute", "disabled", "false", "0"}:
        return "none"
    if val in {"stomp-percussion", "stomp", "percussion", "clap"}:
        return "stomp-percussion"
    if val in {"minimal-tech", "minimal", "deep-house", "composer", "bauhaus"}:
        return "minimal-tech"
    if val in {"kinetic-funk", "kinetic", "funk", "promo"}:
        return "kinetic-funk"
    if val in {"lofi-tech", "lofi", "tech"}:
        return "lofi-tech"
    if val in {"upbeat-social", "upbeat", "social", "reels", "tiktok"}:
        return "upbeat-social"
    if val in {"corporate-clean", "corporate", "clean", "saas"}:
        return "corporate-clean"
    return default


def resolve_bgm_path(preset: str) -> Path | None:
    mode = normalize_bgm_preset(preset)
    if mode == "none":
        return None
    candidate = BGM_ASSETS_DIR / f"{mode}.wav"
    return candidate if candidate.is_file() else None


def bgm_base_volume_db(preset: str) -> float:
    """Mức âm lượng cơ sở (trước sidechain ducking) để nhạc nền giữ độ êm hợp phong cách."""
    mode = normalize_bgm_preset(preset)
    return BGM_PRESET_DB.get(mode, -18.0)


def plan_sfx_events(
    scene_starts: list[float],
    scene_roles: list[str],
    *,
    preset: str = "subtle",
    template: str = "",
) -> list[SfxEvent]:
    """Lập lịch các mốc SFX khớp animation vào cảnh, chuyển cảnh, heart-pop và nút CTA."""
    mode = normalize_sfx_preset(preset)
    if mode == "none" or not scene_starts:
        return []

    boost = 1.75 if mode == "dramatic" else (1.45 if mode == "energetic" else 1.0)
    is_social = template == "social-media"
    events: list[SfxEvent] = [
        SfxEvent("intro_chime", 0.06, gain=0.14 * boost),
        SfxEvent("pop", 0.18, gain=0.12 * boost),
    ]
    if is_social:
        events.append(SfxEvent("pop", 0.72, gain=0.13 * boost))
    total = len(scene_starts)
    for idx in range(1, total):
        start = max(0.0, float(scene_starts[idx]))
        # Whoosh đặt vắt ngang điểm cắt chuyển cảnh
        events.append(SfxEvent("whoosh", max(0.0, start - 0.13), gain=0.14 * boost))
        role = (scene_roles[idx] if idx < len(scene_roles) else "").strip().lower()
        is_cta = role == "cta" or (total > 1 and idx == total - 1)
        if is_cta:
            events.append(SfxEvent("cta_chime", start + 0.40, gain=0.15 * boost))
        else:
            events.append(SfxEvent("pop", start + 0.18, gain=0.11 * boost))
            if is_social:
                events.append(SfxEvent("pop", start + 0.72, gain=0.12 * boost))
    return events


def build_sfx_track(
    output_wav: Path,
    total_duration_s: float,
    events: list[SfxEvent],
    *,
    custom_clips: dict[str, list[float]] | None = None,
) -> Path | None:
    """Trộn tất cả SFX theo đúng mốc thời gian thành 1 file WAV 48kHz mono."""
    if not events or total_duration_s <= 0.1:
        return None

    total_samples = max(1, int(round(total_duration_s * SAMPLE_RATE)))
    mix = [0.0] * total_samples
    cache: dict[str, list[float]] = dict(custom_clips or {})

    for ev in events:
        if ev.kind not in cache:
            cache[ev.kind] = _render_clip(ev.kind)
        clip = cache[ev.kind]
        start_idx = max(0, int(round(ev.time_s * SAMPLE_RATE)))
        gain = max(0.0, min(0.65, float(ev.gain)))
        for j, sample in enumerate(clip):
            pos = start_idx + j
            if pos >= total_samples:
                break
            mix[pos] += sample * gain

    # Chống vỡ đỉnh (hard clipping) khi nhiều nhịp trống/SFX chồng lên nhau cùng lúc
    peak = max((abs(s) for s in mix), default=0.0)
    if peak > 0.88:
        norm_scale = 0.88 / peak
        mix = [s * norm_scale for s in mix]

    pcm = array.array("h", [max(-32767, min(32767, int(round(s * 32767.0)))) for s in mix])
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return output_wav
