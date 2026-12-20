"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowUp, ArrowUpRight, Pause, Play } from "lucide-react";
import { useAuth } from "@/features/auth/provider";
import { TEMPLATE_CATALOG } from "@/features/p1-local/template-catalog";
import { LandingLanguageProvider, useLandingPreferences as usePreferences } from "./landing-language";
import { PublicLayout } from "./public-layout";
import { TemplateGallery } from "./template-gallery";

type StudioMode = "automation" | "manual";
type StageView = "studio" | "video";

const HERO_BACKGROUND_VIDEO: string | null = "/media/hero-creative-water.mp4";
const HERO_BACKGROUND_POSTER = "/media/hero-creative-water.jpg";
const SHOWCASE_VIDEO = "/video-template/reviewlab-showcase.mp4";
const SHOWCASE_POSTER = "/video-template/reviewlab-showcase.jpg";
const TOUR_VIDEO = "/media/reviewlab-creator-tour.mp4";
const TOUR_POSTER = "/media/reviewlab-creator-tour.jpg";

const HERO_MOSAIC_POSTERS = [
  "/media/template-previews/explainer-host.jpg",
  "/media/template-previews/stomp-typo.jpg",
  "/media/template-previews/swiss-lab.jpg",
  "/media/template-previews/offset-shadow.jpg",
  "/media/template-previews/modular-saas.jpg",
  "/media/template-previews/light-grunge.jpg",
] as const;

const TECH_STACK = [
  { name: "Crawl4AI", style: "bold" },
  { name: "FFmpeg", style: "mono" },
  { name: "Playwright", style: "bold" },
  { name: "Next.js", style: "tight" },
  { name: "FastAPI", style: "mono" },
  { name: "ElevenLabs", style: "wide" },
  { name: "Gemini", style: "bold" },
  { name: "DeepSeek", style: "tight" },
  { name: "Firecrawl", style: "mono" },
  { name: "Tavily", style: "wide" },
  { name: "Supabase", style: "bold" },
] as const;

const EXAMPLE_LINKS = [
  { label: "todoist.com", url: "https://www.todoist.com" },
  { label: "linear.app", url: "https://linear.app" },
  { label: "notion.so", url: "https://www.notion.so" },
] as const;

const TYPEWRITER_URLS = [
  "https://www.todoist.com",
  "https://linear.app",
  "https://www.notion.so",
  "https://stripe.com",
  "https://figma.com",
] as const;

function HeroSection() {
  const { t } = usePreferences();
  const { account } = useAuth();
  const router = useRouter();
  const [urlInput, setUrlInput] = useState("");
  const [inputFocused, setInputFocused] = useState(false);
  const [typedPreview, setTypedPreview] = useState("");
  const heroVideoRef = useRef<HTMLVideoElement>(null);
  const [heroPlaying, setHeroPlaying] = useState(false);
  const [heroLight, setHeroLight] = useState(false);

  useEffect(() => {
    window.dispatchEvent(new CustomEvent("rl-hero-surface", { detail: heroLight ? "light" : "dark" }));
  }, [heroLight]);

  useEffect(() => {
    return () => {
      window.dispatchEvent(new CustomEvent("rl-hero-surface", { detail: "dark" }));
    };
  }, []);

  useEffect(() => {
    const video = heroVideoRef.current;
    if (!video || !HERO_BACKGROUND_VIDEO) return;
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (prefersReduced) {
      video.pause();
      return;
    }
    video.play().catch(() => {});
  }, []);

  const syncHeroSurface = (timeSec: number) => {
    const mod = ((timeSec % 20) + 20) % 20;
    const nextLight = mod >= 4.65 && mod < 9.65;
    setHeroLight(prev => (prev === nextLight ? prev : nextLight));
  };

  const toggleHeroVideo = () => {
    const video = heroVideoRef.current;
    if (!video) return;
    if (video.paused) {
      video.play().catch(() => {});
    } else {
      video.pause();
    }
  };

  useEffect(() => {
    if (urlInput || inputFocused) return;
    if (typeof window !== "undefined" && !window.matchMedia("(prefers-reduced-motion: no-preference)").matches) {
      return;
    }

    let wordIdx = 0;
    let charIdx = 0;
    let deleting = false;
    let timer: ReturnType<typeof setTimeout>;

    const tick = () => {
      const target = TYPEWRITER_URLS[wordIdx];
      if (!deleting) {
        charIdx += 1;
        setTypedPreview(target.slice(0, charIdx));
        if (charIdx >= target.length) {
          deleting = true;
          timer = setTimeout(tick, 1500);
          return;
        }
        timer = setTimeout(tick, 68);
      } else {
        charIdx -= 1;
        setTypedPreview(target.slice(0, charIdx));
        if (charIdx <= 0) {
          deleting = false;
          wordIdx = (wordIdx + 1) % TYPEWRITER_URLS.length;
          timer = setTimeout(tick, 320);
          return;
        }
        timer = setTimeout(tick, 34);
      }
    };

    timer = setTimeout(tick, 450);
    return () => clearTimeout(timer);
  }, [urlInput, inputFocused]);

  const handleComposerSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = urlInput.trim();
    const destination = cleaned
      ? `/creator/create?url=${encodeURIComponent(cleaned)}`
      : "/creator/create";
    router.push(destination);
  };

  const showTypewriter = !urlInput && !inputFocused;

  return (
    <section className="rl-hero-zone" aria-labelledby="hero-title">
      <div
        className={`rl-hero-stage${HERO_BACKGROUND_VIDEO ? " has-hero-video" : ""}`}
        data-hero-surface={heroLight ? "light" : "dark"}
        data-nav-theme={heroLight ? "white" : "black"}
      >
        <div className="rl-hero-backdrop" aria-hidden="true">
          {HERO_BACKGROUND_VIDEO ? (
            <video
              ref={heroVideoRef}
              className="rl-hero-bg-video"
              muted
              loop
              playsInline
              preload="auto"
              poster={HERO_BACKGROUND_POSTER}
              onPlay={() => setHeroPlaying(true)}
              onPause={() => setHeroPlaying(false)}
              onTimeUpdate={event => syncHeroSurface(event.currentTarget.currentTime)}
              onSeeked={event => syncHeroSurface(event.currentTarget.currentTime)}
            >
              <source src={HERO_BACKGROUND_VIDEO} type="video/mp4" />
            </video>
          ) : (
            <div className="rl-hero-mosaic">
              {HERO_MOSAIC_POSTERS.map((src, index) => (
                <div key={src} className={`rl-hero-tile rl-hero-tile-${index + 1}`}>
                  <Image src={src} alt="" fill sizes="(max-width: 760px) 50vw, 33vw" priority={index < 2} />
                </div>
              ))}
            </div>
          )}
          <div className="rl-hero-scrim" />
        </div>

        {HERO_BACKGROUND_VIDEO && (
          <button
            type="button"
            className="rl-hero-motion-btn"
            onClick={toggleHeroVideo}
            aria-label={heroPlaying ? t("Tạm dừng video", "Pause video") : t("Phát video", "Play video")}
          >
            {heroPlaying ? <Pause size={13} aria-hidden="true" /> : <Play size={13} fill="currentColor" aria-hidden="true" />}
          </button>
        )}

        <div className="rl-hero-content public-container">
          <h1 id="hero-title">
            {t("Một URL duy nhất.", "One product URL.")}
            <br />
            <span>{t("Video sản phẩm 1080p.", "A 1080p product video.")}</span>
          </h1>
          <p className="rl-hero-lead">
            {t("Tự quay thao tác thực tế. Dựng video với mẫu có sẵn.", "Capture real interactions. Create videos with ready-to-use templates.")}
          </p>
          <div className="rl-hero-cta-row">
            <Link className={heroLight ? "rl-pill-black" : "rl-pill-white"} href={account ? "/creator/create" : "/signup"}>
              <span>{account ? t("Mở Studio", "Open Studio") : t("Bắt đầu ngay", "Try it now")}</span>
              <ArrowUpRight size={15} aria-hidden="true" />
            </Link>
          </div>
        </div>
      </div>

      {/* Frosted glass composer straddling the dark hero and crisp white section */}
      <div className="rl-composer-bridge public-container" data-nav-theme="white">
        <form className="rl-glass-composer" onSubmit={handleComposerSubmit}>
          <p className="rl-composer-prompt">
            {t("Bạn muốn dựng video cho sản phẩm nào?", "Which product will you turn into video?")}
          </p>
          <div className="rl-composer-box">
            <div className="rl-composer-input-wrap">
              <input
                type="text"
                inputMode="url"
                value={urlInput}
                onFocus={() => setInputFocused(true)}
                onBlur={() => setInputFocused(false)}
                onChange={event => setUrlInput(event.target.value)}
                placeholder={showTypewriter ? "" : t("Dán URL sản phẩm, ví dụ https://www.todoist.com", "Paste a product URL, e.g. https://www.todoist.com")}
                aria-label={t("URL sản phẩm", "Product URL")}
              />
              {showTypewriter && (
                <span className="rl-composer-typewriter" aria-hidden="true">
                  <span className="rl-typewriter-prefix">{t("Dán URL:", "Paste URL:")} </span>
                  <span className="rl-typewriter-text">{typedPreview || TYPEWRITER_URLS[0]}</span>
                  <span className="rl-typewriter-caret" />
                </span>
              )}
            </div>
            <button
              type="submit"
              className="rl-composer-submit"
              aria-label={t("Bắt đầu tạo video", "Start creating video")}
            >
              <ArrowUp size={17} aria-hidden="true" />
            </button>
          </div>
        </form>

        <div className="rl-composer-examples" aria-label={t("Đường link gợi ý", "Suggested links")}>
          <span>{t("Thử nhanh với", "Try with")}</span>
          {EXAMPLE_LINKS.map(item => (
            <button
              key={item.url}
              type="button"
              className="rl-example-chip"
              onClick={() => setUrlInput(item.url)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}

function ModePreviewTile({
  label,
  title,
  description,
  videoUrl,
  posterUrl,
  href,
  ctaLabel,
  orientation = "landscape",
}: {
  label: string;
  title: string;
  description: string;
  videoUrl: string;
  posterUrl: string;
  href: string;
  ctaLabel: string;
  orientation?: "landscape" | "portrait";
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [hovered, setHovered] = useState(false);

  const onEnter = () => {
    setHovered(true);
    if (typeof window !== "undefined" && !window.matchMedia("(prefers-reduced-motion: no-preference)").matches) return;
    const video = videoRef.current;
    if (!video) return;
    if (video.readyState === 0) video.load();
    void video.play().catch(() => { /* Keep poster on autoplay block. */ });
  };

  const onLeave = () => {
    setHovered(false);
    const video = videoRef.current;
    if (!video) return;
    video.pause();
    video.currentTime = 0;
  };

  return (
    <article
      className={`rl-mode-card${orientation === "portrait" ? " is-portrait" : " is-landscape"}`}
      onMouseEnter={onEnter}
      onMouseLeave={onLeave}
    >
      <div className="rl-mode-media">
        <Image
          src={posterUrl}
          alt=""
          fill
          sizes={orientation === "portrait" ? "(max-width: 760px) 75vw, 320px" : "(max-width: 760px) 94vw, 680px"}
          className="rl-mode-poster"
        />
        <video
          ref={videoRef}
          className={`rl-mode-video${hovered ? " is-active" : ""}`}
          muted
          loop
          playsInline
          preload="none"
          poster={posterUrl}
          aria-hidden="true"
        >
          <source src={videoUrl} type="video/mp4" />
        </video>
        <span className="rl-mode-tag">{label}</span>
      </div>
      <div className="rl-mode-body">
        <h3>{title}</h3>
        <p>{description}</p>
        <Link className="rl-pill-white-sm" href={href}>
          {ctaLabel}
          <ArrowUpRight size={14} aria-hidden="true" />
        </Link>
      </div>
    </article>
  );
}

function LandingPageContent() {
  const { t, number } = usePreferences();
  const { account } = useAuth();
  const [studioMode, setStudioMode] = useState<StudioMode>("automation");
  const [stageView, setStageView] = useState<StageView>("studio");
  const [marqueePaused, setMarqueePaused] = useState(false);
  const tourVideoRef = useRef<HTMLVideoElement>(null);
  const [tourPlaying, setTourPlaying] = useState(false);

  useEffect(() => {
    const video = tourVideoRef.current;
    if (!video || typeof window === "undefined") return;
    if (!window.matchMedia("(prefers-reduced-motion: no-preference)").matches) return;

    const observer = new IntersectionObserver(
      entries => {
        const visible = entries.some(entry => entry.isIntersecting);
        if (visible) {
          void video.play().then(() => setTourPlaying(true)).catch(() => { /* Play button stays usable. */ });
        } else if (!video.paused) {
          video.pause();
          setTourPlaying(false);
        }
      },
      { threshold: 0.35 },
    );
    observer.observe(video);
    return () => observer.disconnect();
  }, []);

  const toggleTourVideo = () => {
    const video = tourVideoRef.current;
    if (!video) return;
    if (video.paused) {
      void video.play().then(() => setTourPlaying(true)).catch(() => { /* Controls remain usable. */ });
    } else {
      video.pause();
      setTourPlaying(false);
    }
  };

  const studioHref = account ? "/creator/create" : "/signup";

  return (
    <PublicLayout>
      <main id="main-content" tabIndex={-1} className="rl-landing-main">
        {/* BAND 1 — DEEP BLACK HERO + FLOATING COMPOSER */}
        <HeroSection />

        {/* BAND 2 — PURE WHITE: MISSION STATEMENT + PRODUCT SHOWCASE */}
        <section className="rl-band rl-band-white" data-nav-theme="white" aria-labelledby="mission-title">
          <div className="public-container">
            <div className="rl-mission">
              <h2 id="mission-title">
                {t(
                  "Biến mọi website sản phẩm thành câu chuyện hình ảnh rõ ràng, sắc nét và sẵn sàng phát hành.",
                  "Turn every product website into a clear, sharp visual story ready to publish.",
                )}
              </h2>
              <div className="rl-tech-strip" aria-label={t("Nền tảng kỹ thuật", "Technology stack")}>
                <div className="rl-tech-strip-head">
                  <span>{t("VẬN HÀNH TRÊN NỀN TẢNG KỸ THUẬT", "BUILT ON PRODUCTION STACK")}</span>
                  <button
                    type="button"
                    className="rl-marquee-toggle"
                    onClick={() => setMarqueePaused(prev => !prev)}
                    aria-label={marqueePaused ? t("Tiếp tục chạy dải công nghệ", "Resume tech marquee") : t("Tạm dừng dải công nghệ", "Pause tech marquee")}
                  >
                    {marqueePaused ? <Play size={11} fill="currentColor" aria-hidden="true" /> : <Pause size={11} aria-hidden="true" />}
                  </button>
                </div>
                <div className={`rl-marquee-viewport${marqueePaused ? " is-paused" : ""}`}>
                  <div className="rl-marquee-track">
                    <ul className="rl-marquee-group">
                      {TECH_STACK.map(tech => (
                        <li key={tech.name} className={`rl-tech-word is-${tech.style}`}>
                          {tech.name}
                        </li>
                      ))}
                    </ul>
                    <ul className="rl-marquee-group" aria-hidden="true">
                      {TECH_STACK.map(tech => (
                        <li key={`${tech.name}-dup`} className={`rl-tech-word is-${tech.style}`}>
                          {tech.name}
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              </div>
            </div>

            <div id="about" className="rl-product-showcase">
              <span id="tinh-nang" className="section-anchor" aria-hidden="true" />
              <div className="rl-block-head">
                <div>
                  <h2>{t("Từ đường link đến thành phẩm", "Where links become the work")}</h2>
                  <p>
                    {t(
                      "Nhập URL, kiểm tra thông tin sản phẩm và xuất nhiều phiên bản video trong một màn hình.",
                      "Paste a URL, verify product facts, and export multiple video cuts in one workspace.",
                    )}
                  </p>
                </div>
                <div className="rl-stage-switch" role="tablist" aria-label={t("Góc nhìn trình diễn", "Showcase view")}>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={stageView === "studio"}
                    className={stageView === "studio" ? "is-active" : undefined}
                    onClick={() => setStageView("studio")}
                  >
                    {t("Không gian Studio", "Studio canvas")}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={stageView === "video"}
                    className={stageView === "video" ? "is-active" : undefined}
                    onClick={() => setStageView("video")}
                  >
                    {t("Video thành phẩm", "Sample output")}
                  </button>
                </div>
              </div>

              <div className="rl-dark-frame">
                {stageView === "studio" ? (
                  <div className="rl-studio-perspective">
                    <div className="rl-studio-shot">
                      <Image
                        src="/images/studio-workspace-preview.png"
                        alt={t(
                          "Giao diện không gian làm việc reviewlab. với danh sách dự án và các video đã xuất",
                          "reviewlab. workspace interface showing project history and rendered product videos",
                        )}
                        width={2880}
                        height={1640}
                        sizes="(max-width: 760px) 94vw, 1140px"
                        priority
                      />
                    </div>
                  </div>
                ) : (
                  <div className="rl-showcase-player">
                    <video controls playsInline preload="metadata" poster={SHOWCASE_POSTER}>
                      <source src={SHOWCASE_VIDEO} type="video/mp4" />
                    </video>
                  </div>
                )}
              </div>

              <div className="rl-showcase-foot">
                <div className="rl-showcase-foot-left">
                  <div className="rl-mode-pills" role="tablist" aria-label={t("Chế độ làm việc", "Workspace modes")}>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={studioMode === "automation"}
                      className={studioMode === "automation" ? "is-active" : undefined}
                      onClick={() => setStudioMode("automation")}
                    >
                      {t("Tự động", "Automation")}
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={studioMode === "manual"}
                      className={studioMode === "manual" ? "is-active" : undefined}
                      onClick={() => setStudioMode("manual")}
                    >
                      {t("Thủ công", "Manual")}
                    </button>
                  </div>
                  <p>
                    {studioMode === "automation"
                      ? t(
                          "Dán đường link, chọn mẫu và khung hình. Hệ thống tự thu thập, viết kịch bản và xuất video 1080p.",
                          "Paste a URL, pick a style and ratio. Reviewlab gathers facts, writes the script, and renders 1080p video automatically.",
                        )
                      : t(
                          "Kiểm duyệt dữ liệu sản phẩm, chỉnh lời thoại từng cảnh, chọn giọng đọc và bảng màu trước khi xuất.",
                          "Verify extracted facts, edit every scene line, and fine-tune voice and palette before rendering.",
                        )}
                  </p>
                </div>
                <Link className="rl-pill-black" href="/creator/create">
                  {t("Mở Studio", "Open Studio")}
                  <ArrowUpRight size={15} aria-hidden="true" />
                </Link>
              </div>
            </div>
          </div>
        </section>

        {/* BAND 3 — PURE BLACK CINEMA: CLEAN MEDIA SEPARATED FROM EDITORIAL TEXT */}
        <section className="rl-band rl-band-black" data-nav-theme="black" aria-labelledby="craft-title">
          <div className="public-container">
            <div className="rl-black-head">
              <h2 id="craft-title">{t("Dựng hình & Phong cách", "Craft & Templates")}</h2>
              <p>
                {t(
                  "Tách bạch khung hình thực tế và chuyển động đồ họa, giữ nhịp xem gọn và sắc nét.",
                  "Real product footage paired with sharp motion graphics, cut clean for clarity.",
                )}
              </p>
            </div>

            {/* 1. Standalone Wide Video Stage + Separate Bare Text Row Underneath */}
            <div className="rl-cinema-feature">
              <div className="rl-cinema-stage">
                <video
                  ref={tourVideoRef}
                  className="rl-cinema-video"
                  playsInline
                  loop
                  muted
                  preload="metadata"
                  poster={TOUR_POSTER}
                  onEnded={() => setTourPlaying(false)}
                >
                  <source src={TOUR_VIDEO} type="video/mp4" />
                </video>
                <button
                  type="button"
                  className="rl-cinema-play-btn"
                  onClick={toggleTourVideo}
                  aria-label={tourPlaying ? t("Tạm dừng video", "Pause video") : t("Phát video", "Play video")}
                >
                  {tourPlaying ? <Pause size={15} /> : <Play size={15} fill="currentColor" />}
                </button>
              </div>
              <div className="rl-cinema-caption">
                <div className="rl-cinema-caption-copy">
                  <span className="rl-mono-label">CREATOR STUDIO</span>
                  <h3>{t("Dán URL, chọn tùy chọn và xuất video trong một luồng", "Paste a URL, pick options, and export in one flow")}</h3>
                  <p>
                    {t(
                      "Nhập địa chỉ sản phẩm, chọn khung hình, chế độ thao tác, mẫu dựng rồi bấm Tự động để nhận bản 1080p ngay trên canvas.",
                      "Enter a product URL, set ratio, demo mode, and template, then click Run to receive 1080p cuts right on the canvas.",
                    )}
                  </p>
                </div>
                <Link className="rl-pill-white-sm" href={studioHref}>
                  {t("Trải nghiệm ngay", "Try in Studio")}
                  <ArrowUpRight size={14} aria-hidden="true" />
                </Link>
              </div>
            </div>

            {/* 2. Dual-Format Mode Showcase: True 16:9 Widescreen + True 9:16 Vertical Reel */}
            <div className="rl-mode-split">
              <ModePreviewTile
                label="16:9 · DEMO"
                title={t("Có thao tác sản phẩm", "With product demo")}
                description={t(
                  "Lồng trực tiếp từng đoạn clip thao tác vào khung mẫu, khớp đúng tính năng đang giới thiệu.",
                  "Embed real interface clips directly into each template frame, synced to the narration.",
                )}
                videoUrl="/media/template-previews/explainer-host.mp4"
                posterUrl="/media/template-previews/explainer-host.jpg"
                href="/creator/create?template=explainer-host&demo=1"
                ctaLabel={t("Dùng Explainer Host", "Use Explainer Host")}
                orientation="landscape"
              />
              <ModePreviewTile
                label="9:16 · REEL"
                title={t("Thuần quảng cáo", "Pure promo")}
                description={t(
                  "Chữ lớn, nhịp cắt nhanh và khung dọc 9:16 tối ưu cho Reels, Shorts hay TikTok.",
                  "Bold typography, fast cuts, and native 9:16 vertical framing built for Reels and Shorts.",
                )}
                videoUrl="/media/template-previews/swiss-lab.mp4"
                posterUrl="/media/template-previews/swiss-lab.jpg"
                href="/creator/create?template=swiss-lab&ratio=9:16&demo=0"
                ctaLabel={t("Dùng Swiss Motion Lab", "Use Swiss Motion Lab")}
                orientation="portrait"
              />
            </div>

            {/* 3. Compact 3-Column Template Row (Expandable to 18) */}
            <TemplateGallery />
          </div>
        </section>

        {/* BAND 4 — PURE WHITE: TYPOGRAPHY-FIRST 4 STEPS (NO CLUNKY BOXED CARDS) */}
        <section id="quy-trinh" className="rl-band rl-band-white" data-nav-theme="white" aria-labelledby="process-title">
          <div className="public-container">
            <div className="rl-block-head">
              <div>
                <h2 id="process-title">{t("Bốn bước rõ ràng", "Four clear steps")}</h2>
                <p>
                  {t(
                    "Mọi dự án được lưu riêng theo sản phẩm để dễ chỉnh sửa và xuất lại bất cứ lúc nào.",
                    "Every project stays organized by product so you can refine and export new cuts anytime.",
                  )}
                </p>
              </div>
              <Link className="rl-pill-black" href="/price">
                {t("Xem bảng giá", "View pricing")}
                <ArrowUpRight size={15} aria-hidden="true" />
              </Link>
            </div>

            <ol className="rl-steps-editorial">
              <li className="rl-step-col">
                <span className="rl-mono-step">01</span>
                <h3>{t("Dán URL & thu thập dữ liệu", "Paste a URL & gather facts")}</h3>
                <p>
                  {t(
                    "Quét trực tiếp website sản phẩm, chụp giao diện và quay các phân cảnh thao tác quan trọng.",
                    "Scan the live product website, capture clean visuals, and record key interface walkthrough clips.",
                  )}
                </p>
              </li>
              <li className="rl-step-col">
                <span className="rl-mono-step">02</span>
                <h3>{t("Kiểm duyệt nội dung & nguồn", "Verify facts & citations")}</h3>
                <p>
                  {t(
                    "Tính năng, bảng giá và điểm nổi bật được chuẩn hóa rõ ràng để bạn kiểm soát trước khi viết thoại.",
                    "Features, pricing, and positioning are organized clearly so you control accuracy before scripting.",
                  )}
                </p>
              </li>
              <li className="rl-step-col">
                <span className="rl-mono-step">03</span>
                <h3>{t("Chọn mẫu & giọng đọc", "Choose template & voice")}</h3>
                <p>
                  {t(
                    "Kết hợp mẫu chuyển động, nhạc nền theo nhịp và giọng đọc đa ngôn ngữ.",
                    "Combine motion templates, rhythmic background tracks, and multilingual narration.",
                  )}
                </p>
              </li>
              <li className="rl-step-col">
                <span className="rl-mono-step">04</span>
                <h3>{t("Xuất MP4 1080p đa khung hình", "Export 1080p MP4 in both ratios")}</h3>
                <p>
                  {t(
                    "Dựng song song bản ngang 16:9 cho trang chủ, YouTube và bản dọc 9:16 cho Reels hay Shorts.",
                    "Render 16:9 widescreen cuts for websites and YouTube alongside 9:16 vertical cuts for Reels and Shorts.",
                  )}
                </p>
              </li>
            </ol>
          </div>
        </section>

        {/* BAND 4B — WARM STONE: USERS, RATINGS & VIDEOS CREATED */}
        <section className="rl-band rl-band-stone" data-nav-theme="stone" aria-labelledby="proof-title">
          <div className="public-container">
            <div className="rl-block-head">
              <h2 id="proof-title">{t("Video sẵn sàng để đăng", "Videos ready to publish")}</h2>
            </div>
            <dl className="rl-impact-grid" aria-label={t("Khả năng của Studio", "Studio capabilities")}>
              <div className="rl-impact-item">
                <dt>{number(TEMPLATE_CATALOG.length)}</dt>
                <dd><strong>{t("Mẫu video", "Video templates")}</strong>
                  <span>{t("Từ quay thao tác đến video quảng cáo và giới thiệu.", "From product walkthroughs to ads and explainers.")}</span></dd>
              </div>
              <div className="rl-impact-item">
                <dt>9:16 / 16:9</dt>
                <dd><strong>{t("Tỷ lệ khung hình", "Aspect ratios")}</strong>
                  <span>{t("Chọn mẫu dọc cho Reels hoặc mẫu ngang cho web.", "Choose a vertical template for Reels or a widescreen template for the web.")}</span></dd>
              </div>
              <div className="rl-impact-item">
                <dt>1080p</dt>
                <dd><strong>{t("Xuất MP4", "MP4 export")}</strong>
                  <span>{t("Có tùy chọn 720p khi cần tệp nhỏ hơn.", "Use the 720p option for a smaller file.")}</span></dd>
              </div>
            </dl>
          </div>
        </section>

        {/* BAND 6 — PURE WHITE: TWO BALANCED EDITORIAL PHOTO COLUMNS */}
        <section className="rl-band rl-band-white rl-band-audience" data-nav-theme="white" aria-labelledby="audience-title">
          <div className="public-container">
            <div className="rl-block-head">
              <div>
                <h2 id="audience-title">{t("Dành cho nhịp ra mắt thực tế", "Built for real shipping pace")}</h2>
                <p>
                  {t(
                    "Từ nhà sáng lập làm video giới thiệu đầu tiên đến đội ngũ nội dung sản xuất đều đặn mỗi tuần.",
                    "From founders shipping a launch clip to content teams publishing every week.",
                  )}
                </p>
              </div>
            </div>

            <div className="rl-editorial-pair">
              <article className="rl-editorial-card">
                <div className="rl-editorial-photo">
                  <Image
                    src="/images/landing-founders.jpg"
                    alt={t(
                      "Bàn làm việc ánh sáng tự nhiên với laptop và khối thủy tinh tím",
                      "Sunlit minimalist studio desk with laptop and violet glass prism",
                    )}
                    fill
                    sizes="(max-width: 760px) 94vw, 560px"
                  />
                </div>
                <div className="rl-editorial-card-copy">
                  <h3>{t("Founder & Nhóm sản phẩm", "Founders & Product teams")}</h3>
                  <p>
                    {t(
                      "Ra mắt tính năng mới, cập nhật trang chủ hoặc gửi bản giới thiệu trực quan cho khách hàng ngay trong ngày.",
                      "Launch new features, refresh your homepage, or share clear walkthroughs with customers the same day.",
                    )}
                  </p>
                  <Link className="rl-text-link" href={studioHref}>
                    {t("Bắt đầu từ một URL", "Start with a URL")}
                    <ArrowUpRight size={15} aria-hidden="true" />
                  </Link>
                </div>
              </article>

              <article className="rl-editorial-card">
                <div className="rl-editorial-photo">
                  <Image
                    src="/images/landing-creators.jpg"
                    alt={t(
                      "Khối lăng kính thủy tinh đặt trên đá tối với ánh sáng điện ảnh",
                      "Sculpted optical glass lenses resting on matte dark slate in studio light",
                    )}
                    fill
                    sizes="(max-width: 760px) 94vw, 560px"
                  />
                </div>
                <div className="rl-editorial-card-copy">
                  <h3>{t("Creator & Đội ngũ nội dung", "Creators & Content teams")}</h3>
                  <p>
                    {t(
                      "Chủ động chọn mẫu, chỉnh lời thoại từng phân cảnh và xuất nhiều phiên bản dọc ngang cho từng kênh phát hành.",
                      "Choose styles, refine every line of narration, and export vertical and widescreen cuts for every channel.",
                    )}
                  </p>
                  <Link className="rl-text-link" href="/price">
                    {t("Khám phá gói & bảng giá", "Explore plans & pricing")}
                    <ArrowUpRight size={15} aria-hidden="true" />
                  </Link>
                </div>
              </article>
            </div>
          </div>
        </section>
      </main>
    </PublicLayout>
  );
}

export function LandingPage() {
  return (
    <LandingLanguageProvider>
      <LandingPageContent />
    </LandingLanguageProvider>
  );
}
