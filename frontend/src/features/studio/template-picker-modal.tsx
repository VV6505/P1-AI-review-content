"use client";

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Check, ChevronDown, Volume2, VolumeX, X } from "lucide-react";
import { usePreferences } from "./preferences";
import {
  TEMPLATE_PREVIEW_CATALOG,
  getTemplatePreview,
  type TemplatePreviewMedia,
} from "./template-previews";
import "./template-picker-modal.css";

export type TemplatePickerOption = {
  id: string;
  name: string;
  description?: string;
  badge?: string;
};

type ResolvedOption = {
  id: string;
  name: string;
  preview: TemplatePreviewMedia | null;
};

function subscribeReducedMotion(onChange: () => void) {
  if (typeof window === "undefined") return () => {};
  const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
}

function getReducedMotionSnapshot() {
  if (typeof window === "undefined") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function getReducedMotionServerSnapshot() {
  return false;
}

export function TemplatePickerTrigger({
  templateName,
  open,
  onClick,
  ariaLabel = "Template",
}: {
  templateId?: string;
  templateName: string;
  open?: boolean;
  onClick: () => void;
  ariaLabel?: string;
}) {
  return (
    <button
      type="button"
      className="tpl-picker-trigger"
      aria-label={`${ariaLabel}: ${templateName}`}
      aria-expanded={Boolean(open)}
      onClick={onClick}
    >
      <span className="tpl-picker-trigger-name">{templateName}</span>
      <ChevronDown size={12} className="tpl-picker-trigger-icon" aria-hidden="true" />
    </button>
  );
}

export function TemplateSummaryCard({
  templateId,
  templateName,
  description,
  open,
  onOpenPicker,
}: {
  templateId: string;
  templateName: string;
  description: string;
  badge?: string;
  totalCount?: number;
  open?: boolean;
  onOpenPicker: () => void;
}) {
  const { t } = usePreferences();
  const preview = getTemplatePreview(templateId);
  const isPortrait = preview?.previewOrientation === "portrait";

  return (
    <div className="tpl-selected-card">
      <button
        type="button"
        className={`tpl-selected-thumb ${isPortrait ? "is-portrait" : ""} ${preview?.fullFrame ? "is-full-frame" : ""}`}
        aria-label={t(`Xem trước mẫu ${templateName}`, `Preview ${templateName}`)}
        onClick={onOpenPicker}
      >
        {preview ? (
          <>
            {isPortrait && (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={preview.posterUrl}
                alt=""
                aria-hidden="true"
                className="tpl-tile-bg"
                width={preview.previewWidth}
                height={preview.previewHeight}
              />
            )}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={preview.posterUrl}
              alt={templateName}
              width={preview.previewWidth}
              height={preview.previewHeight}
            />
          </>
        ) : (
          <div className="tpl-tile-fallback">{templateName}</div>
        )}
      </button>

      <div className="tpl-selected-info">
        <strong>{templateName}</strong>
        <p className="tpl-selected-desc">{description}</p>
        <div className="tpl-selected-actions">
          <button
            type="button"
            className="tpl-selected-open-btn"
            aria-expanded={Boolean(open)}
            onClick={onOpenPicker}
          >
            {open ? t("Ẩn bảng chọn mẫu", "Hide templates") : t("Đổi mẫu & xem trước", "Change & preview")}
            <ChevronDown
              size={13}
              aria-hidden="true"
              style={{ transform: open ? "rotate(180deg)" : undefined, transition: "transform .16s ease" }}
            />
          </button>
        </div>
      </div>
    </div>
  );
}

function TemplatePreviewTile({
  item,
  selected,
  activePreview,
  muted,
  reducedMotion,
  onHoverStart,
  onHoverEnd,
  onToggleMute,
  onSelect,
}: {
  item: ResolvedOption;
  selected: boolean;
  activePreview: boolean;
  muted: boolean;
  reducedMotion: boolean;
  onHoverStart: () => void;
  onHoverEnd: () => void;
  onToggleMute: () => void;
  onSelect: () => void;
}) {
  const { t } = usePreferences();
  const videoRef = useRef<HTMLVideoElement>(null);
  const meta = item.preview;
  const isPortrait = meta?.previewOrientation === "portrait";
  const shouldPlay = activePreview && !reducedMotion && Boolean(meta);

  useEffect(() => {
    const vid = videoRef.current;
    if (!vid || !shouldPlay) return;
    vid.muted = muted;
    vid.currentTime = 0;
    const p = vid.play();
    if (p && typeof p.catch === "function") {
      p.catch(() => {});
    }
    return () => {
      vid.pause();
    };
  }, [shouldPlay, muted]);

  return (
    <div
      className={`tpl-tile ${isPortrait ? "is-portrait" : ""} ${meta?.fullFrame ? "is-full-frame" : ""} ${selected ? "is-selected" : ""}`}
      role="option"
      aria-label={item.name}
      aria-selected={selected}
      tabIndex={0}
      onMouseEnter={onHoverStart}
      onMouseLeave={onHoverEnd}
      onFocus={onHoverStart}
      onBlur={onHoverEnd}
      onClick={onSelect}
      onKeyDown={e => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect();
        }
      }}
    >
      {meta ? (
        <>
          {isPortrait && (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={meta.posterUrl}
              alt=""
              aria-hidden="true"
              loading="lazy"
              width={meta.previewWidth}
              height={meta.previewHeight}
              className="tpl-tile-bg"
            />
          )}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={meta.posterUrl}
            alt=""
            loading="lazy"
            width={meta.previewWidth}
            height={meta.previewHeight}
            className="tpl-tile-poster"
          />
          {shouldPlay && (
            <video
              ref={videoRef}
              className="tpl-tile-video"
              src={meta.videoUrl}
              poster={meta.posterUrl}
              width={meta.previewWidth}
              height={meta.previewHeight}
              autoPlay
              loop
              muted={muted}
              playsInline
              preload="auto"
            />
          )}
        </>
      ) : (
        <div className="tpl-tile-fallback">{item.name}</div>
      )}

      <div className="tpl-tile-scrim" aria-hidden="true" />

      {selected && (
        <span className="tpl-tile-check" aria-hidden="true">
          <Check size={12} strokeWidth={2.8} />
        </span>
      )}


      {shouldPlay && (
        <button
          type="button"
          className="tpl-tile-sound"
          aria-label={muted ? t("Bật âm thanh xem trước", "Unmute preview") : t("Tắt âm thanh xem trước", "Mute preview")}
          onClick={e => {
            e.stopPropagation();
            onToggleMute();
          }}
        >
          {muted ? <VolumeX size={13} /> : <Volume2 size={13} />}
        </button>
      )}

      <span className="tpl-tile-title">{item.name}</span>
    </div>
  );
}

export function TemplatePickerTray({
  open,
  value,
  options,
  variant = "above-chat",
  onSelect,
  onClose,
}: {
  open: boolean;
  value: string;
  options?: readonly TemplatePickerOption[];
  variant?: "above-chat" | "inline";
  onSelect: (templateId: string) => void;
  onClose: () => void;
}) {
  const { t, language } = usePreferences();
  const trayRef = useRef<HTMLDivElement>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [muted, setMuted] = useState(true);
  const reducedMotion = useSyncExternalStore(
    subscribeReducedMotion,
    getReducedMotionSnapshot,
    getReducedMotionServerSnapshot,
  );

  const items = useMemo<ResolvedOption[]>(() => {
    if (!options) {
      return TEMPLATE_PREVIEW_CATALOG.map(p => ({
        id: p.id,
        name: language === "vi" ? p.name : p.nameEn,
        preview: p,
      }));
    }
    return options.map(opt => ({
      id: opt.id,
      name: opt.name,
      preview: getTemplatePreview(opt.id) ?? null,
    }));
  }, [options, language]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target) return;
      if (trayRef.current?.contains(target)) return;
      if (target.closest(".tpl-picker-trigger, .tpl-selected-open-btn, .tpl-selected-thumb")) return;
      onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      ref={trayRef}
      className={`tpl-tray ${variant === "inline" ? "is-inline" : ""}`}
      role="region"
      aria-label={t("Chọn mẫu video", "Choose a video template")}
    >
      <div className="tpl-tray-head">
        <span className="tpl-tray-label">
          {t("Di chuột vào mẫu để xem trước · Nhấn để chọn", "Hover a template to preview · Click to select")}
        </span>
        <button
          type="button"
          className="tpl-tray-close"
          aria-label={t("Đóng bảng chọn mẫu", "Close template list")}
          onClick={onClose}
        >
          <X size={15} aria-hidden="true" />
        </button>
      </div>

      <div className="tpl-tray-scroll">
        <div className="tpl-tray-grid" role="listbox" aria-label={t("Danh sách mẫu video", "Video templates")}>
          {items.map(item => (
            <TemplatePreviewTile
              key={item.id}
              item={item}
              selected={item.id === value}
              activePreview={hoveredId === item.id}
              muted={muted}
              reducedMotion={reducedMotion}
              onHoverStart={() => setHoveredId(item.id)}
              onHoverEnd={() => setHoveredId(prev => (prev === item.id ? null : prev))}
              onToggleMute={() => setMuted(prev => !prev)}
              onSelect={() => {
                setHoveredId(null);
                onSelect(item.id);
                onClose();
              }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
