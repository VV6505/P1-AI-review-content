"use client";

import { useId } from "react";
import { AudioLines, Check, ChevronDown } from "lucide-react";
import { videoVoices, type VoiceId } from "./model";

export type AudioModeChoice = "voiceover" | "music-sfx";
export type SfxSourceChoice = "elevenlabs-fresh" | "default";

type AudioConfigPopoverProps = {
  voice: string;
  onVoiceChange: (voice: VoiceId) => void;
  supportsMusicSfxToggle: boolean;
  audioMode: AudioModeChoice;
  onAudioModeChange: (mode: AudioModeChoice) => void;
  sfxSource: SfxSourceChoice;
  onSfxSourceChange: (source: SfxSourceChoice) => void;
  t: (vi: string, en: string) => string;
};

function shortVoiceLabel(voiceId: string, t: (vi: string, en: string) => string): string {
  if (voiceId === "auto") return "ElevenLabs";
  if (voiceId === "vi-VN-HoaiMyNeural") return t("Hoài My (Edge)", "Hoai My (Edge)");
  const found = videoVoices.find(item => item.id === voiceId);
  if (!found) return "ElevenLabs";
  const full = t(found.vi, found.en);
  const withoutParen = full.split("(")[0]?.trim() ?? full;
  const afterDot = withoutParen.includes("·") ? withoutParen.split("·")[1]?.trim() : withoutParen;
  return afterDot || withoutParen;
}

export function AudioConfigPopover({
  voice,
  onVoiceChange,
  supportsMusicSfxToggle,
  audioMode,
  onAudioModeChange,
  sfxSource,
  onSfxSourceChange,
  t,
}: AudioConfigPopoverProps) {
  const rawId = useId();
  const popoverId = `composer-audio-${rawId.replace(/[^a-zA-Z0-9_-]/g, "")}`;

  const activeVoiceSummary =
    supportsMusicSfxToggle && audioMode === "music-sfx"
      ? t("Không giọng", "No voice")
      : shortVoiceLabel(voice, t);
  const activeSfxSummary =
    sfxSource === "default"
      ? t("Nhạc Mặc định", "Default SFX")
      : t("Nhạc ElevenLabs", "ElevenLabs SFX");
  const triggerSummary = supportsMusicSfxToggle
    ? `${activeVoiceSummary} · ${activeSfxSummary}`
    : activeVoiceSummary;

  return (
    <div className="composer-strip-control composer-voice-control composer-audio-control">
      <button
        type="button"
        popoverTarget={popoverId}
        className="composer-audio-trigger"
        title={
          supportsMusicSfxToggle
            ? t(
                "Chọn độc lập cả giọng đọc (ElevenLabs / Edge / Tắt) và nguồn nhạc + SFX (ElevenLabs / Mặc định).",
                "Choose both voiceover (ElevenLabs / Edge / Off) and music + SFX source (ElevenLabs / Default) independently.",
              )
            : t("Chọn giọng đọc (mặc định ElevenLabs hoặc Edge miễn phí).", "Choose voiceover (ElevenLabs default or free Edge).")
        }
      >
        <AudioLines size={13} aria-hidden="true" />
        <span className="composer-audio-kicker">{t("Âm thanh", "Audio")}</span>
        <span className="composer-audio-summary">{triggerSummary}</span>
        <ChevronDown size={13} aria-hidden="true" />
      </button>

      <div id={popoverId} popover="auto" className="composer-audio-popover">
        <div className="composer-audio-section">
          <div className="composer-audio-section-title">
            {t("1. Giọng đọc (mặc định ElevenLabs)", "1. Voiceover (ElevenLabs default)")}
          </div>
          <div className="composer-audio-list">
            {videoVoices.map(item => {
              const selected = (!supportsMusicSfxToggle || audioMode === "voiceover") && voice === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-pressed={selected}
                  className={`composer-audio-option ${selected ? "is-selected" : ""}`}
                  onClick={() => {
                    if (supportsMusicSfxToggle && audioMode !== "voiceover") {
                      onAudioModeChange("voiceover");
                    }
                    onVoiceChange(item.id);
                  }}
                >
                  <span className="composer-audio-check" aria-hidden="true">
                    {selected ? <Check size={13} /> : null}
                  </span>
                  <span>{t(item.vi, item.en)}</span>
                </button>
              );
            })}
            {supportsMusicSfxToggle && (
              <button
                type="button"
                aria-pressed={audioMode === "music-sfx"}
                className={`composer-audio-option ${audioMode === "music-sfx" ? "is-selected" : ""}`}
                onClick={() => onAudioModeChange("music-sfx")}
              >
                <span className="composer-audio-check" aria-hidden="true">
                  {audioMode === "music-sfx" ? <Check size={13} /> : null}
                </span>
                <span>{t("Không dùng giọng đọc (Chỉ nhạc + SFX)", "No voiceover (Music + SFX only)")}</span>
              </button>
            )}
          </div>
        </div>

        {supportsMusicSfxToggle && (
          <div className="composer-audio-section composer-audio-section-divider">
            <div className="composer-audio-section-title">
              {t("2. Nhạc nền & SFX", "2. Background Music & SFX")}
            </div>
            <div className="composer-audio-list">
              {(
                [
                  {
                    id: "elevenlabs-fresh" as const,
                    vi: "Nhạc + SFX · ElevenLabs",
                    en: "Music + SFX · ElevenLabs",
                  },
                  {
                    id: "default" as const,
                    vi: "Nhạc + SFX · Mặc định",
                    en: "Music + SFX · Default",
                  },
                ] as const
              ).map(opt => {
                const selected = sfxSource === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    aria-pressed={selected}
                    className={`composer-audio-option ${selected ? "is-selected" : ""}`}
                    onClick={() => onSfxSourceChange(opt.id)}
                  >
                    <span className="composer-audio-check" aria-hidden="true">
                      {selected ? <Check size={13} /> : null}
                    </span>
                    <span>{t(opt.vi, opt.en)}</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
