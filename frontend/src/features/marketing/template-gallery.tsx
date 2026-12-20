"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Play, X } from "lucide-react";
import {
  TEMPLATE_PREVIEW_CATALOG,
  type TemplatePreviewCategory,
  type TemplatePreviewItem,
} from "@/features/studio/template-previews";
import { useLandingPreferences } from "./landing-language";

const CURATED_IDS = [
  "stomp-typo",
  "light-grunge",
  "modular-saas",
] as const;

function CompactTemplateItem({
  item,
  onSelect,
}: {
  item: TemplatePreviewItem;
  onSelect: (item: TemplatePreviewItem) => void;
}) {
  const { t } = useLandingPreferences();
  const videoRef = useRef<HTMLVideoElement>(null);
  const [hovered, setHovered] = useState(false);

  const startHoverPreview = () => {
    setHovered(true);
    if (typeof window !== "undefined" && !window.matchMedia("(prefers-reduced-motion: no-preference)").matches) {
      return;
    }
    const video = videoRef.current;
    if (!video) return;
    if (video.readyState === 0) video.load();
    void video.play().catch(() => { /* Keep poster on autoplay block. */ });
  };

  const stopHoverPreview = () => {
    setHovered(false);
    const video = videoRef.current;
    if (!video) return;
    video.pause();
    video.currentTime = 0;
  };

  const title = t(item.name, item.nameEn);
  const description = t(item.descriptionVi, item.descriptionEn);
  const ratioLabel = t(item.ratioLabelVi, item.ratioLabelEn);

  const isPortrait = item.previewOrientation === "portrait";

  return (
    <article
      className={`rl-tpl-item${isPortrait ? " is-portrait" : ""}`}
      onMouseEnter={startHoverPreview}
      onMouseLeave={stopHoverPreview}
    >
      <button
        type="button"
        className="rl-tpl-thumb"
        onClick={() => onSelect(item)}
        aria-label={`${t("Xem mẫu", "Preview template")}: ${title}`}
      >
        <Image
          src={item.posterUrl}
          alt=""
          fill
          sizes="(max-width: 720px) 92vw, (max-width: 1024px) 46vw, 370px"
          className="rl-tpl-poster"
        />
        <video
          ref={videoRef}
          className={`rl-tpl-video${hovered ? " is-active" : ""}`}
          muted
          loop
          playsInline
          preload="none"
          poster={item.posterUrl}
          aria-hidden="true"
        >
          <source src={item.videoUrl} type="video/mp4" />
        </video>
        <span className="rl-tpl-play-dot" aria-hidden="true">
          <Play size={13} fill="currentColor" />
        </span>
      </button>

      <div className="rl-tpl-caption">
        <div className="rl-tpl-caption-top">
          <span className="rl-tpl-ratio">{ratioLabel}</span>
          <button type="button" className="rl-tpl-open" onClick={() => onSelect(item)}>
            {t("Xem mẫu", "Preview template")}
            <ArrowUpRight size={13} aria-hidden="true" />
          </button>
        </div>
        <h3>{title}</h3>
        <p>{description}</p>
      </div>
    </article>
  );
}

export function TemplateGallery() {
  const { t } = useLandingPreferences();
  const [category, setCategory] = useState<TemplatePreviewCategory>("all");
  const [showAll, setShowAll] = useState(false);
  const [selected, setSelected] = useState<TemplatePreviewItem | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);

  const curatedItems = CURATED_IDS
    .map(id => TEMPLATE_PREVIEW_CATALOG.find(item => item.id === id))
    .filter((item): item is TemplatePreviewItem => Boolean(item));

  const filteredItems =
    category === "all"
      ? showAll
        ? [...TEMPLATE_PREVIEW_CATALOG]
        : curatedItems
      : TEMPLATE_PREVIEW_CATALOG.filter(item => item.category === category).slice(0, showAll ? 18 : 3);

  useEffect(() => {
    const element = dialogRef.current;
    if (!element || !selected) return;
    if (!element.open) element.showModal();

    const handleClose = () => setSelected(null);
    element.addEventListener("close", handleClose);

    // Light-dismiss fallback for browsers without native dialog `closedby="any"`.
    const handleBackdropClick = (event: MouseEvent) => {
      if ("closedBy" in HTMLDialogElement.prototype) return;
      if (event.target !== element) return;
      const rect = element.getBoundingClientRect();
      const inside =
        rect.top <= event.clientY &&
        event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX &&
        event.clientX <= rect.left + rect.width;
      if (!inside) element.close();
    };
    element.addEventListener("click", handleBackdropClick);

    return () => {
      element.removeEventListener("close", handleClose);
      element.removeEventListener("click", handleBackdropClick);
      if (element.open) element.close();
    };
  }, [selected]);

  const categories: Array<{ id: TemplatePreviewCategory; label: string }> = [
    { id: "all", label: t("Tiêu biểu", "Featured") },
    { id: "demo", label: t("Thao tác sản phẩm", "Product demo") },
    { id: "motion", label: t("Chuyển động nhanh", "Fast motion") },
    { id: "social", label: t("Thẻ mạng xã hội", "Social cards") },
  ];

  const destination = selected ? `/creator/create?template=${encodeURIComponent(selected.id)}` : "/creator/create";

  return (
    <div id="template-gallery" className="rl-tpl-section">
      <div className="rl-tpl-header">
        <div>
          <h3 id="template-gallery-title" className="rl-tpl-title">
            {t("Thư viện 18 mẫu dựng sẵn", "18 ready-to-render templates")}
          </h3>
          <p className="rl-tpl-subtitle">
            {t("Rê chuột xem nhanh, bấm vào từng mẫu để mở trong Studio.", "Hover to preview, click any template to open in Studio.")}
          </p>
        </div>

        <div className="rl-tpl-controls">
          <div className="rl-tpl-filters" role="tablist" aria-label={t("Lọc phong cách mẫu", "Filter template styles")}>
            {categories.map(tab => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={category === tab.id}
                className={`rl-filter-pill${category === tab.id ? " is-active" : ""}`}
                onClick={() => {
                  setCategory(tab.id);
                  setShowAll(false);
                }}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="rl-tpl-expand-link"
            onClick={() => setShowAll(prev => !prev)}
          >
            {showAll ? t("Thu gọn", "Show fewer") : t("Xem đủ 18 mẫu", "Explore all 18 templates")}
            <ArrowUpRight size={13} aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="rl-tpl-grid">
        {filteredItems.map(item => (
          <CompactTemplateItem key={item.id} item={item} onSelect={setSelected} />
        ))}
      </div>

      {selected && (
        <dialog
          ref={dialogRef}
          className="template-dialog"
          aria-labelledby="template-dialog-title"
          {...({ closedby: "any" } as Record<string, string>)}
        >
          <div className="template-dialog-head">
            <div>
              <span>{t(selected.ratioLabelVi, selected.ratioLabelEn)}</span>
              <h2 id="template-dialog-title">{t(selected.name, selected.nameEn)}</h2>
            </div>
            <button
              type="button"
              onClick={() => dialogRef.current?.close()}
              aria-label={t("Đóng", "Close")}
            >
              <X size={18} />
            </button>
          </div>
          <video
            className="template-dialog-media"
            controls
            autoPlay
            playsInline
            preload="metadata"
            poster={selected.posterUrl}
          >
            <source src={selected.videoUrl} type="video/mp4" />
          </video>
          <p className="template-dialog-desc">
            {t(selected.descriptionVi, selected.descriptionEn)}
          </p>
          <div className="template-dialog-foot">
            <span className="template-dialog-meta">
              {t(selected.audioLabelVi, selected.audioLabelEn)} · {t(selected.typicalDurationVi, selected.typicalDurationEn)}
            </span>
            <Link href={destination} className="primary-button template-select">
              {t("Chọn mẫu này", "Use this template")}
              <ArrowUpRight size={15} aria-hidden="true" />
            </Link>
          </div>
        </dialog>
      )}
    </div>
  );
}
