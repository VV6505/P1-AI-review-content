"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUpRight, Pause, Play } from "lucide-react";
import { useAuth } from "@/features/auth/provider";
import { usePreferences } from "@/features/studio/preferences";
import { PublicLayout } from "./public-layout";
import { PricingCards } from "./pricing";

type DemoRatio = "9:16" | "16:9";
type StudioMode = "automation" | "manual";

const DEMO_VIDEOS: Record<DemoRatio, { src: string; poster: string; width: number; height: number }> = {
  "9:16": {
    src: "/video-template/s03-centered/9x16.mp4",
    poster: "/video-template/s03-centered/9x16.png",
    width: 1080,
    height: 1920,
  },
  "16:9": {
    src: "/video-template/s03-centered/16x9.mp4",
    poster: "/video-template/s03-centered/16x9.png",
    width: 1920,
    height: 1080,
  },
};

const TEMPLATES = [
  "Swiss Motion Lab",
  "Kinetic Promo",
  "Modular SaaS",
  "Stomp Typo",
  "Offset Shadow",
  "Review Pro",
];

function CreativeShowcase() {
  const { t } = usePreferences();
  const { account } = useAuth();
  const [ratio, setRatio] = useState("16:9");
  const [style, setStyle] = useState("minimal");
  const [playing, setPlaying] = useState(false);

  return (
    <section className="creative-showcase" data-style={style} aria-labelledby="hero-title">
      <div className="showcase-stage">
        <h1 id="hero-title" className="showcase-title">
          {t("Creative — Sáng tạo video cùng AI", "Creative — Create videos with AI")}
        </h1>
        <div
          className={`showcase-film${ratio === "9:16" ? " is-portrait" : ""}${playing ? " is-playing" : ""}`}
          onContextMenu={event => event.preventDefault()}
        >
          <Image
            src="/images/creative-ai-transparent.png"
            alt={t(
              "Chữ Creative bằng bạc và trắng, biểu tượng phát video cùng dải phim uốn lượn",
              "Pearl-white Creative lettering, silver play symbol and flowing filmstrip",
            )}
            fill
            sizes="(max-width: 760px) 80vw, 928px"
            loading="eager"
            className="showcase-product"
            draggable={false}
            onDragStart={event => event.preventDefault()}
          />
        </div>
      </div>

      <div className="showcase-copy">
        <h2>{t("Sản phẩm của bạn. Sáng tạo cùng AI.", "Your product. Reimagined with AI.")}</h2>
        <p>
          {t(
            "Từ một đường link đến video review chuẩn 9:16 và 16:9. Chọn phong cách, khung hình và bắt đầu ngay trong Studio.",
            "From a single product link to a 9:16 or 16:9 review video. Pick your style, set the format, and create in the Studio.",
          )}
        </p>
      </div>

      <div className="showcase-controls">
        <label className="showcase-choice">
          <span>{t("Phong cách", "Style")}</span>
          <select
            aria-label={t("Phong cách minh họa", "Illustration style")}
            value={style}
            onChange={event => setStyle(event.target.value)}
          >
            <option value="minimal">{t("Tối giản", "Minimal")}</option>
            <option value="cinema">{t("Điện ảnh", "Cinema")}</option>
            <option value="editorial">{t("Tạp chí", "Editorial")}</option>
          </select>
        </label>
        <label className="showcase-choice">
          <span>{t("Khung hình", "Format")}</span>
          <select
            aria-label={t("Khung hình minh họa", "Illustration format")}
            value={ratio}
            onChange={event => setRatio(event.target.value)}
          >
            <option value="16:9">16:9</option>
            <option value="9:16">9:16</option>
          </select>
        </label>
        <button
          className="showcase-preview-button"
          type="button"
          aria-label={t(
            playing ? "Dừng chuyển động minh họa" : "Xem chuyển động minh họa",
            playing ? "Pause illustration animation" : "Play illustration animation",
          )}
          onClick={() => setPlaying(!playing)}
        >
          {playing ? <Pause size={14} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />}
          <span>{t(playing ? "Tạm dừng" : "Xem minh họa", playing ? "Pause" : "Preview")}</span>
        </button>
        <Link className="showcase-start" href={account ? "/creator/create" : "/signup"}>
          {account ? t("Mở Studio", "Open Studio") : t("Bắt đầu sáng tạo", "Start creating")}
          <ArrowUpRight size={15} aria-hidden="true" />
        </Link>
      </div>
    </section>
  );
}

function MinimalVideoPreview({ ratio }: { ratio: DemoRatio }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const media = DEMO_VIDEOS[ratio];

  useEffect(() => {
    const el = videoRef.current;
    if (!el) return;
    if (Object.hasOwn(HTMLMediaElement.prototype, "loading")) return;

    const savedPoster = el.getAttribute("poster");
    if (savedPoster) {
      el.dataset.poster = savedPoster;
      el.removeAttribute("poster");
    }
    el.preload = "none";

    const observer = new IntersectionObserver(
      (entries, obs) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          if (el.dataset.poster) {
            el.poster = el.dataset.poster;
            delete el.dataset.poster;
          }
          el.preload = "metadata";
          obs.unobserve(el);
        }
      },
      { rootMargin: "200px 0px" },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [ratio]);

  return (
    <div className={`rl-minimal-video-frame${ratio === "9:16" ? " is-portrait" : " is-landscape"}`}>
      <video
        key={ratio}
        ref={videoRef}
        controls
        playsInline
        preload="none"
        poster={media.poster}
        width={media.width}
        height={media.height}
        {...({ loading: "lazy" } as Record<string, string>)}
      >
        <source src={media.src} type="video/mp4" />
      </video>
    </div>
  );
}

export function LandingPage() {
  const { t } = usePreferences();
  const { account } = useAuth();
  const [mode, setMode] = useState<StudioMode>("automation");
  const [demoRatio, setDemoRatio] = useState<DemoRatio>("9:16");

  const steps = [
    {
      num: "01",
      title: t("Dán link sản phẩm", "Paste product link"),
      text: t("Thu thập nội dung và ảnh giao diện thật từ website qua Crawl4AI.", "Crawl real copy and interface captures via Crawl4AI."),
    },
    {
      num: "02",
      title: t("Kiểm tra PKB", "Verify PKB"),
      text: t("Chuẩn hóa tính năng, bảng giá và nguồn trích dẫn trước khi viết kịch bản.", "Review extracted features, pricing, and citations before scripting."),
    },
    {
      num: "03",
      title: t("Chọn template", "Pick a template"),
      text: t("Tùy chọn Swiss Motion Lab, Kinetic Promo, Modular SaaS hoặc Stomp Typo.", "Choose Swiss Motion Lab, Kinetic Promo, Modular SaaS, or Stomp Typo."),
    },
    {
      num: "04",
      title: t("Xuất video 1080p", "Render 1080p video"),
      text: t("Render dọc 9:16 hoặc ngang 16:9, kèm giọng đọc hoặc Beat 120 BPM.", "Export crisp 9:16 or 16:9 MP4s with voiceover or 120 BPM beat."),
    },
  ];

  return (
    <PublicLayout>
      <main id="main-content" tabIndex={-1}>
        <CreativeShowcase />

        <section id="quy-trinh" className="rl-section public-container" aria-labelledby="process-title">
          <div className="rl-section-header">
            <h2 id="process-title">
              {t("Từ đường link", "From a link")}
              <br />
              <span>{t("đến video hoàn chỉnh.", "to a finished video.")}</span>
            </h2>
            <p className="rl-section-desc">
              {t(
                "Bốn bước gọn gàng trong một không gian duy nhất, đồng bộ lịch sử theo từng dự án.",
                "Four streamlined steps in one workspace, synced by project.",
              )}
            </p>
          </div>

          <ol className="rl-steps-minimal">
            {steps.map(step => (
              <li key={step.num} className="rl-step-minimal">
                <span className="rl-step-num">{step.num}</span>
                <h3>{step.title}</h3>
                <p>{step.text}</p>
              </li>
            ))}
          </ol>
        </section>

        <section id="about" className="rl-section rl-section-bordered public-container" aria-labelledby="workspace-title">
          <span id="tinh-nang" className="section-anchor" aria-hidden="true" />
          <div className="rl-studio-split">
            <div className="rl-studio-copy">
              <h2 id="workspace-title">
                {t("Tự động khi cần nhanh.", "Automated for speed.")}
                <br />
                <span>{t("Thủ công khi cần chỉnh sâu.", "Manual for full control.")}</span>
              </h2>

              <div className="rl-mode-tabs" role="tablist" aria-label={t("Chế độ làm việc", "Workspace modes")}>
                <button
                  type="button"
                  role="tab"
                  id="tab-automation"
                  aria-selected={mode === "automation"}
                  aria-controls="panel-mode"
                  className={mode === "automation" ? "is-active" : undefined}
                  onClick={() => setMode("automation")}
                >
                  Automation
                </button>
                <button
                  type="button"
                  role="tab"
                  id="tab-manual"
                  aria-selected={mode === "manual"}
                  aria-controls="panel-mode"
                  className={mode === "manual" ? "is-active" : undefined}
                  onClick={() => setMode("manual")}
                >
                  {t("Thủ công", "Manual")}
                </button>
              </div>

              <div
                id="panel-mode"
                role="tabpanel"
                aria-labelledby={mode === "automation" ? "tab-automation" : "tab-manual"}
                className="rl-mode-copy"
              >
                {mode === "automation" ? (
                  <p>
                    {t(
                      "Dán URL, chọn template và khung hình. Hệ thống tự động quét dữ liệu, viết kịch bản và xuất video 1080p trong một luồng duy nhất.",
                      "Paste a URL, choose a template and ratio. The studio crawls, scripts, and renders a 1080p video automatically.",
                    )}
                  </p>
                ) : (
                  <p>
                    {t(
                      "Kiểm duyệt dữ liệu PKB, chỉnh lời thoại từng cảnh, chọn bảng màu và cấu hình âm thanh trước khi bấm render.",
                      "Review PKB facts, edit each scene's narration, customize palettes, and fine-tune audio before rendering.",
                    )}
                  </p>
                )}
              </div>

              <ul className="rl-template-list" aria-label={t("Các template hỗ trợ", "Supported templates")}>
                {TEMPLATES.map(name => (
                  <li key={name}>{name}</li>
                ))}
              </ul>

              <Link className="rl-inline-cta" href="/creator/create">
                <span>{t("Mở không gian sáng tạo", "Open Creator Studio")}</span>
                <ArrowUpRight size={15} aria-hidden="true" />
              </Link>
            </div>

            <div className="rl-studio-preview">
              <div className="rl-preview-bar">
                <span className="rl-preview-label">pdfcraft.app · 1080p</span>
                <div className="rl-ratio-switch" role="group" aria-label={t("Chọn tỷ lệ video mẫu", "Choose sample ratio")}>
                  <button
                    type="button"
                    className={demoRatio === "9:16" ? "is-active" : undefined}
                    aria-pressed={demoRatio === "9:16"}
                    onClick={() => setDemoRatio("9:16")}
                  >
                    9:16
                  </button>
                  <button
                    type="button"
                    className={demoRatio === "16:9" ? "is-active" : undefined}
                    aria-pressed={demoRatio === "16:9"}
                    onClick={() => setDemoRatio("16:9")}
                  >
                    16:9
                  </button>
                </div>
              </div>
              <MinimalVideoPreview ratio={demoRatio} />
            </div>
          </div>
        </section>

        <section id="price" className="landing-pricing public-container" aria-labelledby="price-title">
          <div className="rl-section-header">
            <h2 id="price-title">
              {t("Một không gian.", "One creative space.")}
              <br />
              <span>{t("Cho từng nhịp sáng tạo.", "For every creative pace.")}</span>
            </h2>
            <p className="rl-section-desc">
              {t(
                "Các gói dưới đây là dữ liệu minh họa. Thanh toán chưa được kích hoạt.",
                "Sample plans for preview. Payments are not enabled yet.",
              )}
            </p>
          </div>
          <PricingCards />
        </section>

        <section className="rl-cta-section public-container" aria-labelledby="cta-title">
          <div className="rl-cta-box">
            <div className="rl-cta-copy">
              <h2 id="cta-title">
                {t("Đưa sản phẩm", "Bring your product")}
                <br />
                <span>{t("lên khung hình.", "into the frame.")}</span>
              </h2>
            </div>
            <div className="rl-cta-actions">
              <Link className="primary-button" href={account ? "/creator/create" : "/signup"}>
                <span>{account ? t("Mở Studio", "Open Studio") : t("Bắt đầu sáng tạo", "Start creating")}</span>
                <ArrowUpRight size={15} aria-hidden="true" />
              </Link>
              {!account && (
                <Link className="rl-cta-login" href="/login">
                  {t("Đã có tài khoản? Đăng nhập", "Already have an account? Sign in")}
                  <ArrowRight size={13} aria-hidden="true" />
                </Link>
              )}
            </div>
          </div>
        </section>
      </main>
    </PublicLayout>
  );
}
