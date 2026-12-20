"""Vietnamese TTS adapters with deterministic file caching and crisp short-video pacing."""

from __future__ import annotations

import asyncio
import base64
import difflib
import hashlib
import json
import logging
import re
import subprocess
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from worker.language_utils import gtts_lang_for_language
from worker.settings import Settings

log = logging.getLogger("worker.render.tts")


class TtsError(RuntimeError):
    pass


@dataclass(frozen=True)
class WordTiming:
    text: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class ContinuousAudio:
    audio_path: Path
    total_duration_s: float
    provider: str
    segments: dict[str, tuple[float, float]]
    words_by_id: dict[str, list[WordTiming]]


class Synthesizer(Protocol):
    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]: ...


class FallbackTts:
    """Dùng một provider duy nhất cho toàn video, tránh đổi giọng giữa các cảnh."""

    def __init__(self, primary: Synthesizer, fallback: Synthesizer) -> None:
        self.primary = primary
        self.fallback = fallback

    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
        try:
            return self.primary.synthesize(scene_id, text, output_dir)
        except TtsError as exc:
            log.warning("Primary TTS failed for %s (%s); falling back", scene_id, exc)
            return self.fallback.synthesize(scene_id, text, output_dir)

    def synthesize_continuous(
        self, items: list[tuple[str, str]], output_dir: Path
    ) -> ContinuousAudio | None:
        synth_fn = getattr(self.primary, "synthesize_continuous", None)
        if not callable(synth_fn):
            return None
        result = synth_fn(items, output_dir)
        return result if isinstance(result, ContinuousAudio) else None

    def synthesize_all(
        self, items: list[tuple[str, str]], output_dir: Path
    ) -> dict[str, tuple[Path, float]]:
        try:
            return {
                scene_id: self.primary.synthesize(scene_id, text, output_dir)
                for scene_id, text in items
            }
        except TtsError as exc:
            log.warning("Primary TTS failed in synthesize_all (%s); falling back for all", exc)
            # Một cảnh lỗi thì dựng lại tất cả bằng provider dự phòng. Không trộn giọng.
            return {
                scene_id: self.fallback.synthesize(scene_id, text, output_dir)
                for scene_id, text in items
            }


def _clean_tts_text(text: str) -> str:
    """Chuẩn hóa dấu câu/ký tự lạ để Edge TTS không trả NoAudioReceived."""
    cleaned = text.replace("\u2014", ", ").replace("\u2013", ", ").replace("…", ".")
    cleaned = re.sub(r"[“”\"'`*_~•◆✦]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def split_tts_text(text: str, max_chars: int = 160) -> list[str]:
    """Chia lời dài ở biên câu/từ để Edge không trả ``NoAudioReceived``."""
    units = re.split(r"(?<=[.!?…])\s+", text.strip())
    chunks: list[str] = []
    for unit in units:
        words = unit.split()
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if current and len(candidate) > max_chars:
                chunks.append(current)
                current = word
            else:
                current = candidate
        if current:
            if chunks and len(chunks[-1]) + 1 + len(current) <= max_chars:
                chunks[-1] = f"{chunks[-1]} {current}"
            else:
                chunks.append(current)
    return chunks


def _parse_tempo(rate_str: str | None, default_tempo: float = 1.12) -> float:
    """Chuyển chuỗi kiểu '+12%' / '+15%' sang hệ số atempo an toàn (0.85..1.35)."""
    if not rate_str:
        return default_tempo
    match = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?)\s*%\s*", rate_str)
    if not match:
        return default_tempo
    pct = float(match.group(1))
    tempo = 1.0 + pct / 100.0
    return max(0.85, min(1.35, tempo))


def _speech_post_filter(tempo: float) -> str:
    """Giữ nguyên khoảng nghỉ tự nhiên của giọng đọc, tăng tốc nhẹ và làm tiếng vang rõ."""
    return (
        f"atempo={tempo:.3f},"
        "highpass=f=75,"
        "acompressor=threshold=-18dB:ratio=2.2:attack=10:release=120:makeup=2,"
        "alimiter=limit=0.95"
    )


def duration_s(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as audio:
            if audio.getframerate() <= 0 or audio.getnframes() <= 0:
                raise TtsError("TTS trả về WAV rỗng")
            return audio.getnframes() / audio.getframerate()
    except (OSError, EOFError, wave.Error) as exc:
        raise TtsError("TTS trả về WAV không hợp lệ") from exc


def _run_coro(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def _edge_save_mp3(text: str, voice: str, out_mp3: Path) -> None:
    import edge_tts

    # Gửi rate mặc định (+0%) để tránh server Edge TTS từ chối SSML prosody bằng NoAudioReceived,
    # sau đó tăng tốc sạch bằng FFmpeg atempo (giữ nguyên cao độ & sắc thái giọng).
    comm = edge_tts.Communicate(text, voice, rate="+0%")
    await comm.save(str(out_mp3))


async def _edge_save_mp3_with_boundaries(text: str, voice: str, out_mp3: Path) -> list[WordTiming]:
    import edge_tts

    comm = edge_tts.Communicate(text, voice, rate="+0%", boundary="WordBoundary")
    words: list[WordTiming] = []
    with out_mp3.open("wb") as handle:
        async for chunk in comm.stream():
            kind = chunk.get("type")
            if kind == "audio":
                data = chunk.get("data")
                if isinstance(data, (bytes, bytearray)):
                    handle.write(data)
            elif kind == "WordBoundary":
                word_text = str(chunk.get("text") or "").strip()
                offset = float(chunk.get("offset") or 0) / 1e7
                dur = float(chunk.get("duration") or 0) / 1e7
                if word_text and dur >= 0:
                    words.append(
                        WordTiming(
                            text=word_text,
                            start_s=max(0.0, offset),
                            end_s=max(0.0, offset + dur),
                        )
                    )
    return words


def _probe_audio_duration(ffprobe_bin: str, path: Path) -> float | None:
    try:
        done = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        raw = json.loads(done.stdout).get("format", {}).get("duration")
        val = float(raw)
        return val if val > 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return None


_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_CJK_PUNCT_RE = re.compile(r"[\u3000-\u303f\uff01-\uff0f\uff1a-\uff20]")
_NORM_TOKEN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]|[\u0900-\u097F]+|[0-9A-Za-zÀ-ỹ]+")


def _norm_tokens(text: str) -> list[str]:
    return _NORM_TOKEN_RE.findall(text.lower())


def align_beats_to_words(
    items: list[tuple[str, str]],
    words: list[WordTiming],
    total_duration_s: float,
) -> tuple[dict[str, tuple[float, float]], dict[str, list[WordTiming]]]:
    """Ánh xạ danh sách mốc từ toàn bài về từng beat theo thứ tự đơn điệu."""
    if not items:
        return {}, {}
    total_dur = max(0.0, float(total_duration_s))
    words_by_idx: list[list[WordTiming]] = [[] for _ in items]

    if words:
        exp_tokens: list[str] = []
        exp_beats: list[int] = []
        for beat_idx, (_, text) in enumerate(items):
            for tok in _norm_tokens(text):
                exp_tokens.append(tok)
                exp_beats.append(beat_idx)

        bnd_tokens: list[str] = []
        bnd_word_idx: list[int] = []
        for w_idx, word in enumerate(words):
            toks = _norm_tokens(word.text)
            if not toks:
                bnd_tokens.append(word.text.lower())
                bnd_word_idx.append(w_idx)
            else:
                for tok in toks:
                    bnd_tokens.append(tok)
                    bnd_word_idx.append(w_idx)

        if exp_tokens and bnd_tokens:
            word_to_beat: list[int | None] = [None] * len(words)
            matcher = difflib.SequenceMatcher(None, exp_tokens, bnd_tokens, autojunk=False)
            blocks = matcher.get_matching_blocks()
            prev_i = 0
            prev_j = 0
            for block in blocks:
                gap_e_len = block.a - prev_i
                gap_b_len = block.b - prev_j
                if gap_b_len > 0:
                    for offset in range(gap_b_len):
                        j = prev_j + offset
                        w_idx = bnd_word_idx[j]
                        if word_to_beat[w_idx] is not None:
                            continue
                        if gap_e_len > 0:
                            rel = min(gap_e_len - 1, (offset * gap_e_len) // gap_b_len)
                            word_to_beat[w_idx] = exp_beats[prev_i + rel]
                        elif prev_i > 0:
                            word_to_beat[w_idx] = exp_beats[prev_i - 1]
                        else:
                            word_to_beat[w_idx] = exp_beats[min(block.a, len(exp_beats) - 1)]
                for offset in range(block.size):
                    w_idx = bnd_word_idx[block.b + offset]
                    if word_to_beat[w_idx] is None:
                        word_to_beat[w_idx] = exp_beats[block.a + offset]
                prev_i = block.a + block.size
                prev_j = block.b + block.size

            # Giữ đơn điệu tuyệt đối theo thứ tự từ trong audio.
            last_beat = 0
            for w_idx, word in enumerate(words):
                assigned = word_to_beat[w_idx]
                beat_idx = last_beat if assigned is None else max(last_beat, assigned)
                last_beat = beat_idx
                words_by_idx[beat_idx].append(word)

    # Tính (start_s, end_s) cho từng beat; beat nào không có từ khớp thì nội suy theo độ dài chữ.
    raw_spans: list[tuple[float, float] | None] = [
        (
            max(0.0, min(total_dur, bw[0].start_s)),
            max(0.0, min(total_dur, bw[-1].end_s)),
        )
        if bw
        else None
        for bw in words_by_idx
    ]
    weights = [max(1, len(_clean_tts_text(text))) for _, text in items]
    resolved: list[tuple[float, float]] = [(0.0, 0.0)] * len(items)
    idx = 0
    while idx < len(items):
        span = raw_spans[idx]
        if span is not None:
            resolved[idx] = span
            idx += 1
            continue
        run_end = idx
        while run_end < len(items) and raw_spans[run_end] is None:
            run_end += 1
        left_t = resolved[idx - 1][1] if idx > 0 else 0.0
        next_span = raw_spans[run_end] if run_end < len(items) else None
        right_t = next_span[0] if next_span is not None else total_dur
        right_t = max(left_t, right_t)
        run_weight = sum(weights[idx:run_end])
        cursor = left_t
        for k in range(idx, run_end):
            seg_end = (
                right_t
                if k == run_end - 1
                else cursor + (right_t - left_t) * (weights[k] / run_weight)
            )
            resolved[k] = (cursor, max(cursor, seg_end))
            cursor = seg_end
        idx = run_end

    segments: dict[str, tuple[float, float]] = {}
    words_by_id: dict[str, list[WordTiming]] = {}
    for (beat_id, _), span, bw in zip(items, resolved, words_by_idx, strict=True):
        start_s, end_s = span
        segments[beat_id] = (round(start_s, 4), round(max(start_s, end_s), 4))
        words_by_id[beat_id] = bw
    return segments, words_by_id


class EdgeTts:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _synthesize_chunk(self, chunk: str, out_mp3: Path) -> None:
        last_exc: Exception | None = None
        backoffs = (0.6, 1.2, 2.0, 3.0, 4.0)
        for attempt, delay in enumerate(backoffs):
            try:
                _run_coro(_edge_save_mp3(chunk, self.settings.tts_voice, out_mp3))
                if out_mp3.is_file() and out_mp3.stat().st_size > 200:
                    return
                last_exc = TtsError("Edge TTS trả về file rỗng")
            except Exception as exc:
                last_exc = exc
            if attempt < len(backoffs) - 1:
                time.sleep(delay)
        raise TtsError(f"Edge TTS không trả audio: {str(last_exc)[:300]}") from last_exc

    def _synthesize_chunk_with_boundaries(self, chunk: str, out_mp3: Path) -> list[WordTiming]:
        last_exc: Exception | None = None
        backoffs = (0.6, 1.2, 2.0, 3.0, 4.0)
        for attempt, delay in enumerate(backoffs):
            try:
                words = _run_coro(
                    _edge_save_mp3_with_boundaries(chunk, self.settings.tts_voice, out_mp3)
                )
                if out_mp3.is_file() and out_mp3.stat().st_size > 200:
                    return words
                last_exc = TtsError("Edge TTS trả về file rỗng")
            except Exception as exc:
                last_exc = exc
            if attempt < len(backoffs) - 1:
                time.sleep(delay)
        raise TtsError(f"Edge TTS không trả audio: {str(last_exc)[:300]}") from last_exc

    def synthesize_continuous(
        self, items: list[tuple[str, str]], output_dir: Path
    ) -> ContinuousAudio:
        """Đọc liền 1 mạch toàn bài để giữ ngữ điệu tự nhiên, trả về mốc thời gian từng cảnh."""
        if not items:
            raise TtsError("Edge TTS không nhận được lời đọc")
        output_dir.mkdir(parents=True, exist_ok=True)
        wav = output_dir / "full.wav"
        meta = output_dir / "full.json"
        cleaned_items = [(beat_id, _clean_tts_text(text)) for beat_id, text in items]
        tempo = _parse_tempo(self.settings.tts_rate, default_tempo=1.12)
        payload_sig = json.dumps(cleaned_items, ensure_ascii=False)
        key = hashlib.sha256(
            f"edge-continuous-v1\n{self.settings.tts_voice}\n{tempo:.3f}\n{payload_sig}".encode()
        ).hexdigest()

        try:
            saved = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        if saved.get("cache_key") == key and wav.is_file():
            cached_segments = {
                str(k): (float(v[0]), float(v[1]))
                for k, v in (saved.get("segments") or {}).items()
                if isinstance(v, list) and len(v) == 2
            }
            cached_words = {
                str(k): [
                    WordTiming(
                        text=str(w["text"]),
                        start_s=float(w["start_s"]),
                        end_s=float(w["end_s"]),
                    )
                    for w in v
                ]
                for k, v in (saved.get("words_by_id") or {}).items()
                if isinstance(v, list)
            }
            if set(cached_segments) == {beat_id for beat_id, _ in cleaned_items}:
                return ContinuousAudio(
                    audio_path=wav,
                    total_duration_s=duration_s(wav),
                    provider="edge",
                    segments=cached_segments,
                    words_by_id=cached_words,
                )

        full_text = " ".join(text for _, text in cleaned_items if text).strip()
        if not full_text:
            raise TtsError("Edge TTS không nhận được lời đọc")

        parts: list[Path] = []
        listing = output_dir / "full.ffconcat"
        raw_words: list[WordTiming] = []
        raw_total_dur = 0.0
        try:
            single_mp3 = output_dir / "full-01.mp3"
            try:
                raw_words = self._synthesize_chunk_with_boundaries(full_text, single_mp3)
                parts.append(single_mp3)
                probed = _probe_audio_duration(self.settings.ffprobe_bin, single_mp3)
                raw_total_dur = probed or 0.0
            except TtsError:
                single_mp3.unlink(missing_ok=True)
                # Nếu toàn bài quá dài khiến Edge từ chối, gom theo nhóm beat <= 500 ký tự
                # (không cắt ngang giữa một beat) rồi nối mượt trước khi chạy hậu kỳ 1 lần.
                batches: list[str] = []
                cur_batch = ""
                for _, text in cleaned_items:
                    if not text:
                        continue
                    candidate = f"{cur_batch} {text}".strip()
                    if cur_batch and len(candidate) > 500:
                        batches.append(cur_batch)
                        cur_batch = text
                    else:
                        cur_batch = candidate
                if cur_batch:
                    batches.append(cur_batch)
                if len(batches) <= 1:
                    raise
                raw_words = []
                offset_s = 0.0
                for batch_idx, batch_text in enumerate(batches, start=1):
                    mp3 = output_dir / f"full-{batch_idx:02}.mp3"
                    batch_words = self._synthesize_chunk_with_boundaries(batch_text, mp3)
                    parts.append(mp3)
                    for w in batch_words:
                        raw_words.append(
                            WordTiming(
                                text=w.text,
                                start_s=w.start_s + offset_s,
                                end_s=w.end_s + offset_s,
                            )
                        )
                    batch_dur = _probe_audio_duration(self.settings.ffprobe_bin, mp3)
                    if batch_dur is None:
                        batch_dur = (batch_words[-1].end_s + 0.15) if batch_words else 0.0
                    offset_s += batch_dur
                raw_total_dur = offset_s

            if len(parts) == 1:
                cmd = [
                    self.settings.ffmpeg_bin,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(parts[0]),
                    "-af",
                    _speech_post_filter(tempo),
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    str(wav),
                ]
            else:
                listing.write_text(
                    "ffconcat version 1.0\n"
                    + "".join(
                        f"file '{str(part.resolve()).replace('\\', '/')}'\n" for part in parts
                    ),
                    encoding="utf-8",
                )
                cmd = [
                    self.settings.ffmpeg_bin,
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(listing),
                    "-af",
                    _speech_post_filter(tempo),
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    str(wav),
                ]
            subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180)
        except TtsError:
            raise
        except (OSError, subprocess.SubprocessError) as exc:
            raise TtsError(f"Edge TTS thất bại: {str(exc)[:300]}") from exc
        finally:
            listing.unlink(missing_ok=True)
            for part in parts:
                part.unlink(missing_ok=True)

        wav_dur = duration_s(wav)
        time_scale = (wav_dur / raw_total_dur) if raw_total_dur > 0 else (1.0 / tempo)
        scaled_words = [
            WordTiming(
                text=w.text,
                start_s=max(0.0, min(wav_dur, w.start_s * time_scale)),
                end_s=max(0.0, min(wav_dur, w.end_s * time_scale)),
            )
            for w in raw_words
        ]
        segments, words_by_id = align_beats_to_words(cleaned_items, scaled_words, wav_dur)
        meta.write_text(
            json.dumps(
                {
                    "cache_key": key,
                    "provider": "edge",
                    "voice": self.settings.tts_voice,
                    "tempo": tempo,
                    "total_duration_s": round(wav_dur, 4),
                    "segments": {k: [v[0], v[1]] for k, v in segments.items()},
                    "words_by_id": {
                        k: [
                            {
                                "text": w.text,
                                "start_s": round(w.start_s, 4),
                                "end_s": round(w.end_s, 4),
                            }
                            for w in v
                        ]
                        for k, v in words_by_id.items()
                    },
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return ContinuousAudio(
            audio_path=wav,
            total_duration_s=wav_dur,
            provider="edge",
            segments=segments,
            words_by_id=words_by_id,
        )

    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
        output_dir.mkdir(parents=True, exist_ok=True)
        wav = output_dir / f"{scene_id}.wav"
        meta = output_dir / f"{scene_id}.json"
        cleaned = _clean_tts_text(text)
        tempo = _parse_tempo(self.settings.tts_rate, default_tempo=1.12)
        key = hashlib.sha256(
            f"edge-v3\n{self.settings.tts_voice}\n{tempo:.3f}\n{cleaned}".encode()
        ).hexdigest()
        try:
            saved = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        if saved.get("cache_key") == key and wav.is_file():
            return wav, duration_s(wav)

        chunks = split_tts_text(cleaned, max_chars=150)
        if not chunks:
            raise TtsError("Edge TTS không nhận được lời đọc")
        parts: list[Path] = []
        listing = output_dir / f"{scene_id}.ffconcat"
        try:
            part_idx = 0
            for chunk in chunks:
                part_idx += 1
                mp3 = output_dir / f"{scene_id}-{part_idx:02}.mp3"
                try:
                    self._synthesize_chunk(chunk, mp3)
                    parts.append(mp3)
                except TtsError:
                    # Nếu đoạn nhiều câu vẫn gặp NoAudioReceived, tách nhỏ từng câu và thử lại.
                    sub_chunks = split_tts_text(chunk, max_chars=70)
                    if len(sub_chunks) <= 1:
                        raise
                    for sub in sub_chunks:
                        part_idx += 1
                        sub_mp3 = output_dir / f"{scene_id}-{part_idx:02}.mp3"
                        self._synthesize_chunk(sub, sub_mp3)
                        parts.append(sub_mp3)

            listing.write_text(
                "ffconcat version 1.0\n"
                + "".join(f"file '{str(part.resolve()).replace('\\', '/')}'\n" for part in parts),
                encoding="utf-8",
            )
            subprocess.run(
                [
                    self.settings.ffmpeg_bin,
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(listing),
                    "-af",
                    _speech_post_filter(tempo),
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    str(wav),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except TtsError:
            raise
        except (OSError, subprocess.SubprocessError) as exc:
            raise TtsError(f"Edge TTS thất bại: {str(exc)[:300]}") from exc
        finally:
            listing.unlink(missing_ok=True)
            for part in parts:
                part.unlink(missing_ok=True)
        length = duration_s(wav)
        meta.write_text(
            json.dumps(
                {
                    "cache_key": key,
                    "provider": "edge",
                    "voice": self.settings.tts_voice,
                    "tempo": tempo,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return wav, length


class GoogleTranslateTts:
    """TTS tiếng Việt miễn phí, không cần key; tăng tốc & lọc sạch khoảng lặng khi dự phòng."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
        from gtts import gTTS

        output_dir.mkdir(parents=True, exist_ok=True)
        wav = output_dir / f"{scene_id}.wav"
        mp3 = output_dir / f"{scene_id}-google.mp3"
        meta = output_dir / f"{scene_id}.json"
        cleaned = _clean_tts_text(text)
        # gTTS gốc đọc chậm nên tăng tốc vừa phải 1.18x, giữ nguyên khoảng nghỉ tự nhiên.
        tempo = max(1.18, _parse_tempo(self.settings.tts_rate, default_tempo=1.18))
        gtts_lang = gtts_lang_for_language(self.settings.elevenlabs_language_code or "vi")
        key = hashlib.sha256(f"gtts-v3\n{gtts_lang}\n{tempo:.3f}\n{cleaned}".encode()).hexdigest()
        try:
            saved = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        if saved.get("cache_key") == key and wav.is_file():
            return wav, duration_s(wav)
        try:
            gTTS(text=cleaned, lang=gtts_lang).save(str(mp3))
            subprocess.run(
                [
                    self.settings.ffmpeg_bin,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(mp3),
                    "-af",
                    _speech_post_filter(tempo),
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    str(wav),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            raise TtsError(f"TTS dự phòng Google thất bại: {str(exc)[:300]}") from exc
        finally:
            mp3.unlink(missing_ok=True)
        length = duration_s(wav)
        meta.write_text(
            json.dumps(
                {
                    "cache_key": key,
                    "provider": "google-translate",
                    "language": gtts_lang,
                    "tempo": tempo,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return wav, length


def _elevenlabs_post_filter() -> str:
    """Làm sạch dải trầm và chặn vỡ tiếng mà không bóp nén hay chỉnh tốc độ bằng atempo."""
    return "highpass=f=75,alimiter=limit=0.95"


def alignment_to_words(alignment: dict[str, Any] | None) -> list[WordTiming]:
    """Gom mốc thời gian từng ký tự của ElevenLabs thành danh sách WordTiming."""
    if not isinstance(alignment, dict):
        return []
    chars = alignment.get("characters")
    starts = alignment.get("character_start_times_seconds")
    ends = alignment.get("character_end_times_seconds")
    if not (isinstance(chars, list) and isinstance(starts, list) and isinstance(ends, list)):
        return []
    count = min(len(chars), len(starts), len(ends))
    words: list[WordTiming] = []
    buf: list[str] = []
    word_start = 0.0
    word_end = 0.0

    def _flush() -> None:
        if not buf:
            return
        text = "".join(buf).strip()
        if text:
            start_val = max(0.0, word_start)
            words.append(WordTiming(text=text, start_s=start_val, end_s=max(start_val, word_end)))
        buf.clear()

    for idx in range(count):
        ch = str(chars[idx])
        try:
            st = float(starts[idx])
            ed = float(ends[idx])
        except (TypeError, ValueError):
            continue
        if ch.isspace() or _CJK_PUNCT_RE.match(ch):
            _flush()
            continue
        if _CJK_CHAR_RE.match(ch):
            _flush()
            start_val = max(0.0, st)
            words.append(WordTiming(text=ch, start_s=start_val, end_s=max(start_val, ed)))
            continue
        if not buf:
            word_start = st
            word_end = ed
        else:
            word_end = max(word_end, ed)
        buf.append(ch)
    _flush()
    return words


def _extract_elevenlabs_error(body: str) -> str:
    try:
        data = json.loads(body)
    except ValueError:
        return body.strip()[:300]
    detail = data.get("detail") if isinstance(data, dict) else None
    if isinstance(detail, dict):
        msg = detail.get("message") or detail.get("status")
        if msg:
            return str(msg)[:300]
    if isinstance(detail, str) and detail.strip():
        return detail.strip()[:300]
    return body.strip()[:300]


class ElevenLabsTts:
    """TTS qua ElevenLabs REST API (`/with-timestamps`), đọc liền mạch & khớp phụ đề từng từ."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        api_key = settings.elevenlabs_api_key.get_secret_value().strip()
        if not api_key:
            raise TtsError("TTS ElevenLabs cần ELEVENLABS_API_KEY")
        voice_id = settings.elevenlabs_voice_id.strip()
        if not voice_id:
            raise TtsError(
                "TTS ElevenLabs cần ELEVENLABS_VOICE_ID "
                "(chọn giọng tiếng Việt trong ElevenLabs Voice Library rồi dán Voice ID vào .env)"
            )
        self.settings = settings
        self.voice_id = voice_id
        self.model_id = settings.elevenlabs_model_id.strip() or "eleven_v4"
        self.language_code = settings.elevenlabs_language_code.strip()
        self.speed = max(0.7, min(1.2, float(settings.elevenlabs_speed)))
        self.stability = max(0.0, min(1.0, float(settings.elevenlabs_stability)))
        self.similarity_boost = max(0.0, min(1.0, float(settings.elevenlabs_similarity_boost)))
        self.base_url = (
            settings.elevenlabs_base_url.strip().rstrip("/") or "https://api.elevenlabs.io"
        )
        self._client = client

    def _supports_speed(self) -> bool:
        # Theo tài liệu chính thức Eleven v4 (`eleven_v4`, `eleven_v4_turbo`), chỉ hỗ trợ
        # `stability` & `similarity_boost` (không hỗ trợ `speed` / `style`).
        return not self.model_id.startswith("eleven_v4")

    def _redact(self, message: str) -> str:
        secret = self.settings.elevenlabs_api_key.get_secret_value()
        return message.replace(secret, "***") if secret else message

    def _build_payload(self, text: str) -> dict[str, Any]:
        voice_settings: dict[str, Any] = {
            "stability": self.stability,
            "similarity_boost": self.similarity_boost,
        }
        if self._supports_speed():
            voice_settings["speed"] = self.speed
        payload: dict[str, Any] = {
            "text": text,
            "model_id": self.model_id,
            "voice_settings": voice_settings,
        }
        # `eleven_multilingual_v2` không nhận `language_code`; các model v2.5 / v3 / v4 hỗ trợ `vi`.
        if self.language_code and self.model_id != "eleven_multilingual_v2":
            payload["language_code"] = self.language_code
        return payload

    def _request_with_timestamps(self, text: str) -> tuple[bytes, list[WordTiming]]:
        import httpx

        url = f"{self.base_url}/v1/text-to-speech/{self.voice_id}/with-timestamps"
        headers = {
            "xi-api-key": self.settings.elevenlabs_api_key.get_secret_value(),
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload = self._build_payload(text)
        params = {"output_format": "mp3_44100_128"}
        backoffs = (0.8, 1.6, 3.0)
        last_exc: Exception | None = None

        for attempt, delay in enumerate(backoffs):
            try:
                if self._client is not None:
                    response = self._client.post(
                        url, params=params, headers=headers, json=payload, timeout=120.0
                    )
                else:
                    with httpx.Client(timeout=120.0) as client:
                        response = client.post(url, params=params, headers=headers, json=payload)
            except Exception as exc:
                last_exc = exc
                if attempt < len(backoffs) - 1:
                    time.sleep(delay)
                    continue
                raise TtsError(
                    f"ElevenLabs TTS lỗi kết nối: {self._redact(str(exc))[:300]}"
                ) from exc

            status = int(response.status_code)
            if status in {429, 500, 502, 503, 504} and attempt < len(backoffs) - 1:
                last_exc = TtsError(f"HTTP {status}: {_extract_elevenlabs_error(response.text)}")
                time.sleep(delay)
                continue
            if status >= 400:
                detail = self._redact(_extract_elevenlabs_error(response.text))
                raise TtsError(f"ElevenLabs TTS lỗi HTTP {status}: {detail}")

            try:
                data = response.json()
            except ValueError as exc:
                raise TtsError("ElevenLabs TTS trả JSON không hợp lệ") from exc

            raw_audio = data.get("audio_base64") if isinstance(data, dict) else None
            if not isinstance(raw_audio, str) or not raw_audio.strip():
                raise TtsError("ElevenLabs TTS không trả về audio_base64")
            try:
                mp3_bytes = base64.b64decode(raw_audio, validate=True)
            except ValueError as exc:
                raise TtsError("ElevenLabs TTS trả audio_base64 không hợp lệ") from exc
            if len(mp3_bytes) <= 200:
                raise TtsError("ElevenLabs TTS trả audio rỗng")

            alignment = data.get("alignment") or data.get("normalized_alignment")
            words = alignment_to_words(alignment)
            return mp3_bytes, words

        raise TtsError(
            f"ElevenLabs TTS thất bại: {self._redact(str(last_exc))[:300]}"
        ) from last_exc

    def _mp3_bytes_to_wav(
        self, mp3_bytes: bytes, wav: Path, stem: str
    ) -> tuple[float, float | None]:
        mp3_path = wav.parent / f"{stem}-elevenlabs.mp3"
        try:
            mp3_path.write_bytes(mp3_bytes)
            raw_dur = _probe_audio_duration(self.settings.ffprobe_bin, mp3_path)
            subprocess.run(
                [
                    self.settings.ffmpeg_bin,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(mp3_path),
                    "-af",
                    _elevenlabs_post_filter(),
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    str(wav),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=180,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise TtsError(
                f"ElevenLabs TTS chuyển WAV thất bại: {self._redact(str(exc))[:300]}"
            ) from exc
        finally:
            mp3_path.unlink(missing_ok=True)
        return duration_s(wav), raw_dur

    def synthesize_continuous(
        self, items: list[tuple[str, str]], output_dir: Path
    ) -> ContinuousAudio:
        """Đọc liền 1 mạch toàn bài qua ElevenLabs và đồng bộ mốc từ theo từng beat."""
        if not items:
            raise TtsError("ElevenLabs TTS không nhận được lời đọc")
        output_dir.mkdir(parents=True, exist_ok=True)
        wav = output_dir / "full.wav"
        meta = output_dir / "full.json"
        cleaned_items = [(beat_id, _clean_tts_text(text)) for beat_id, text in items]
        payload_sig = json.dumps(cleaned_items, ensure_ascii=False)
        speed_sig = f"{self.speed:.3f}" if self._supports_speed() else "na"
        key = hashlib.sha256(
            (
                "elevenlabs-continuous-v2\n"
                f"{self.voice_id}\n{self.model_id}\n{self.language_code}\n"
                f"{speed_sig}\n{self.stability:.3f}\n{self.similarity_boost:.3f}\n"
                f"{payload_sig}"
            ).encode()
        ).hexdigest()

        try:
            saved = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        if saved.get("cache_key") == key and wav.is_file():
            cached_segments = {
                str(k): (float(v[0]), float(v[1]))
                for k, v in (saved.get("segments") or {}).items()
                if isinstance(v, list) and len(v) == 2
            }
            cached_words = {
                str(k): [
                    WordTiming(
                        text=str(w["text"]),
                        start_s=float(w["start_s"]),
                        end_s=float(w["end_s"]),
                    )
                    for w in v
                ]
                for k, v in (saved.get("words_by_id") or {}).items()
                if isinstance(v, list)
            }
            if set(cached_segments) == {beat_id for beat_id, _ in cleaned_items}:
                return ContinuousAudio(
                    audio_path=wav,
                    total_duration_s=duration_s(wav),
                    provider="elevenlabs",
                    segments=cached_segments,
                    words_by_id=cached_words,
                )

        full_text = " ".join(text for _, text in cleaned_items if text).strip()
        if not full_text:
            raise TtsError("ElevenLabs TTS không nhận được lời đọc")

        mp3_bytes, raw_words = self._request_with_timestamps(full_text)
        wav_dur, raw_dur = self._mp3_bytes_to_wav(mp3_bytes, wav, "full")
        time_scale = (wav_dur / raw_dur) if raw_dur and raw_dur > 0 else 1.0
        scaled_words = [
            WordTiming(
                text=w.text,
                start_s=max(0.0, min(wav_dur, w.start_s * time_scale)),
                end_s=max(0.0, min(wav_dur, w.end_s * time_scale)),
            )
            for w in raw_words
        ]
        segments, words_by_id = align_beats_to_words(cleaned_items, scaled_words, wav_dur)
        meta.write_text(
            json.dumps(
                {
                    "cache_key": key,
                    "provider": "elevenlabs",
                    "voice_id": self.voice_id,
                    "model_id": self.model_id,
                    "language_code": self.language_code,
                    "speed": self.speed,
                    "total_duration_s": round(wav_dur, 4),
                    "segments": {k: [v[0], v[1]] for k, v in segments.items()},
                    "words_by_id": {
                        k: [
                            {
                                "text": w.text,
                                "start_s": round(w.start_s, 4),
                                "end_s": round(w.end_s, 4),
                            }
                            for w in v
                        ]
                        for k, v in words_by_id.items()
                    },
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return ContinuousAudio(
            audio_path=wav,
            total_duration_s=wav_dur,
            provider="elevenlabs",
            segments=segments,
            words_by_id=words_by_id,
        )

    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
        output_dir.mkdir(parents=True, exist_ok=True)
        wav = output_dir / f"{scene_id}.wav"
        meta = output_dir / f"{scene_id}.json"
        cleaned = _clean_tts_text(text)
        if not cleaned:
            raise TtsError("ElevenLabs TTS không nhận được lời đọc")
        speed_sig = f"{self.speed:.3f}" if self._supports_speed() else "na"
        key = hashlib.sha256(
            (
                "elevenlabs-v2\n"
                f"{self.voice_id}\n{self.model_id}\n{self.language_code}\n"
                f"{speed_sig}\n{self.stability:.3f}\n{self.similarity_boost:.3f}\n"
                f"{cleaned}"
            ).encode()
        ).hexdigest()
        try:
            saved = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        if saved.get("cache_key") == key and wav.is_file():
            return wav, duration_s(wav)

        mp3_bytes, _ = self._request_with_timestamps(cleaned)
        length, _ = self._mp3_bytes_to_wav(mp3_bytes, wav, scene_id)
        meta.write_text(
            json.dumps(
                {
                    "cache_key": key,
                    "provider": "elevenlabs",
                    "voice_id": self.voice_id,
                    "model_id": self.model_id,
                    "language_code": self.language_code,
                    "speed": self.speed,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return wav, length


class GeminiTts:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        if not settings.gemini_api_key.get_secret_value():
            raise TtsError("TTS Gemini cần GEMINI_API_KEY")
        self.settings = settings
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.settings.gemini_api_key.get_secret_value())
        return self._client

    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
        output_dir.mkdir(parents=True, exist_ok=True)
        wav = output_dir / f"{scene_id}.wav"
        meta = output_dir / f"{scene_id}.json"
        key = hashlib.sha256(
            f"gemini\n{self.settings.gemini_tts_model}\n{self.settings.tts_voice}\n{text}".encode()
        ).hexdigest()
        try:
            saved = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        if saved.get("cache_key") == key and wav.is_file():
            return wav, duration_s(wav)
        try:
            interaction = self.client.interactions.create(
                model=self.settings.gemini_tts_model,
                input=text,
                response_format={"type": "audio"},
                generation_config={"speech_config": [{"voice": self.settings.tts_voice}]},
                timeout=180,
            )
            raw = interaction.output_audio.data
            audio = raw if isinstance(raw, bytes) else base64.b64decode(raw, validate=True)
            wav.write_bytes(audio)
        except Exception as exc:
            message = str(exc).replace(self.settings.gemini_api_key.get_secret_value(), "***")
            raise TtsError(f"Gemini TTS thất bại: {message[:300]}") from exc
        length = duration_s(wav)
        meta.write_text(
            json.dumps(
                {"cache_key": key, "provider": "gemini", "model": self.settings.gemini_tts_model},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return wav, length


def make_tts(settings: Settings) -> Synthesizer:
    if settings.tts_provider == "gemini":
        return GeminiTts(settings)
    if settings.tts_provider == "elevenlabs":
        return ElevenLabsTts(settings)
    if settings.tts_provider == "edge":
        return FallbackTts(EdgeTts(settings), GoogleTranslateTts(settings))
    raise TtsError("TTS_PROVIDER chỉ hỗ trợ edge, elevenlabs hoặc gemini")
