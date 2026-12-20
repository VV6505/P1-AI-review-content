"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { ArrowUpRight, Menu, X } from "lucide-react";
import { useAuth } from "@/features/auth/provider";
import { useLandingPreferences as usePreferences } from "./landing-language";
import { LandingAccountMenu, LandingFooter, LandingSettings, usePublicAccountSummary } from "./landing-chrome";
import "./public.css";
import "./design-foundation.css";

type NavTone = "hero" | "hero-light" | "white" | "stone" | "black" | "violet";

export function PublicLayout({ children }: { children: ReactNode }) {
  const { t } = usePreferences();
  const { signOut } = useAuth();
  const summary = usePublicAccountSummary();
  const pathname = usePathname();
  const isHome = pathname === "/";
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [navTone, setNavTone] = useState<NavTone>(isHome ? "hero" : "white");
  const [heroSurface, setHeroSurface] = useState<"dark" | "light">("dark");

  useEffect(() => {
    if (!menuOpen) return;
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [menuOpen]);

  useEffect(() => {
    if (!isHome) return;
    let raf = 0;

    const updateNavTone = () => {
      raf = 0;
      const y = window.scrollY;
      setScrolled(y > 38);

      if (y <= 38) {
        setNavTone("hero");
        return;
      }

      const probeY = 36;
      const sections = document.querySelectorAll<HTMLElement>("[data-nav-theme]");
      let active: NavTone = "white";
      for (const el of sections) {
        const rect = el.getBoundingClientRect();
        if (rect.top <= probeY && rect.bottom > probeY) {
          const theme = el.dataset.navTheme as NavTone | undefined;
          if (theme) active = theme;
          break;
        }
      }
      setNavTone(active);
    };

    const schedule = () => {
      if (!raf) raf = window.requestAnimationFrame(updateNavTone);
    };

    const onHeroSurface = (event: Event) => {
      const detail = (event as CustomEvent<string>).detail;
      setHeroSurface(detail === "light" ? "light" : "dark");
      schedule();
    };

    updateNavTone();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule, { passive: true });
    window.addEventListener("rl-hero-surface", onHeroSurface);
    return () => {
      if (raf) window.cancelAnimationFrame(raf);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      window.removeEventListener("rl-hero-surface", onHeroSurface);
    };
  }, [isHome]);

  const overHero = isHome && !scrolled && !menuOpen;
  const heroTone: NavTone = heroSurface === "light" ? "hero-light" : "hero";
  const activeTone: NavTone = !isHome ? "white" : overHero ? heroTone : menuOpen ? "white" : navTone;
  const showPromoBar = pathname !== "/price";

  return (
    <div className={`public-design${isHome ? " is-home" : pathname === "/about" ? " is-about" : ""}${showPromoBar ? " has-promo-bar" : ""}`}>
      <a className="public-skip" href="#main-content">
        {t("Đến nội dung chính", "Skip to content")}
      </a>
      <div className="rl-top-anchor">
        {showPromoBar && (
          <div className="rl-promo-bar" role="region" aria-label={t("Thư viện mẫu", "Template library")}>
            <div className="public-container rl-promo-bar-inner">
              <span>
                {t(
                  "Khám phá các mẫu video và tùy chọn xuất 720p hoặc 1080p.",
                  "Explore video templates with 720p and 1080p export options.",
                )}
              </span>
              <Link href="/#template-gallery" className="rl-promo-link">
                {t("Xem mẫu video", "Browse templates")}
                <ArrowUpRight size={13} aria-hidden="true" />
              </Link>
            </div>
          </div>
        )}
        <header
          className={`public-header${isHome ? " is-overlay" : ""}`}
          data-over-hero={overHero ? "true" : undefined}
          data-nav-tone={activeTone}
        >
          <div className="public-container public-header-inner">
            <Link className="public-brand" href="/" onClick={() => setMenuOpen(false)} aria-label={`Reviewlab — ${t("Trang chủ", "Home")}`}>
              reviewlab<span>.</span>
            </Link>
            <nav className="public-nav" aria-label={t("Điều hướng chính", "Main navigation")}>
              <Link href="/" aria-current={isHome ? "page" : undefined}>{t("Trang chủ", "Home")}</Link>
              <Link href="/creator/create">{t("Sáng tạo", "Create")}</Link>
              <Link href="/price" aria-current={pathname === "/price" ? "page" : undefined}>{t("Bảng giá", "Price")}</Link>
              <Link href="/about" aria-current={pathname === "/about" ? "page" : undefined}>{t("Giới thiệu", "About")}</Link>
            </nav>
            <div className="public-account">
              <LandingSettings />
              {summary ? (
                <LandingAccountMenu summary={summary} />
              ) : (
                <>
                  <Link className="public-login" href="/login" aria-current={pathname === "/login" ? "page" : undefined}>
                    {t("Đăng nhập", "Sign in")}
                  </Link>
                  <Link className="primary-button nav-start" href="/signup">
                    {t("Bắt đầu", "Get started")}
                    <ArrowUpRight size={15} aria-hidden="true" />
                  </Link>
                </>
              )}
              <button
                className="public-menu-toggle"
                type="button"
                aria-expanded={menuOpen}
                aria-controls="public-mobile-menu"
                aria-label={menuOpen ? t("Đóng menu", "Close menu") : t("Mở menu", "Open menu")}
                onClick={() => setMenuOpen(!menuOpen)}
              >
                {menuOpen ? <X size={20} /> : <Menu size={20} />}
              </button>
            </div>
          </div>
          {menuOpen && (
            <nav
              id="public-mobile-menu"
              className="public-mobile-menu public-container"
              aria-label={t("Điều hướng di động", "Mobile navigation")}
              onClick={() => setMenuOpen(false)}
            >
              {summary && (
                <div className="public-mobile-user">
                  <span className="public-user-avatar" aria-hidden="true">{summary.initials}</span>
                  <div className="public-mobile-user-copy">
                    <strong>{summary.displayName}</strong>
                    <span>{summary.role === "admin" ? "Admin" : `${t("Gói", "Plan")} ${summary.planName}`}</span>
                  </div>
                </div>
              )}
              <Link href="/" aria-current={isHome ? "page" : undefined}>{t("Trang chủ", "Home")}</Link>
              <Link href="/creator/create">{t("Sáng tạo", "Create")}</Link>
              <Link href="/price" aria-current={pathname === "/price" ? "page" : undefined}>{t("Bảng giá", "Price")}</Link>
              <Link href="/about" aria-current={pathname === "/about" ? "page" : undefined}>{t("Giới thiệu", "About")}</Link>
              {summary ? (
                <>
                  <Link href={summary.workspaceHref} className="primary-button">
                    {summary.role === "admin" ? t("Mở trang quản trị", "Open Admin") : t("Mở Studio", "Open Studio")}
                    <ArrowUpRight size={15} aria-hidden="true" />
                  </Link>
                  <button type="button" className="public-mobile-signout" onClick={() => void signOut()}>
                    {t("Đăng xuất", "Sign out")}
                  </button>
                </>
              ) : (
                <>
                  <Link href="/login">{t("Đăng nhập", "Sign in")}</Link>
                  <Link href="/signup" className="primary-button">
                    {t("Bắt đầu sáng tạo", "Start creating")}
                    <ArrowUpRight size={16} aria-hidden="true" />
                  </Link>
                </>
              )}
            </nav>
          )}
        </header>
      </div>
      {children}
      <LandingFooter />
    </div>
  );
}
