"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Menu } from "@base-ui/react/menu";
import { ArrowUpRight, Check } from "lucide-react";
import { useAuth } from "@/features/auth/provider";
import { usePreferences } from "@/features/studio/preferences";
import { initialStudio, type Plan, type User } from "@/features/studio/model";
import { restoreStudio } from "@/features/studio/storage";
import { getP1AccessToken } from "@/features/p1-local/auth";

export type PublicAccountSummary = {
  displayName: string;
  initials: string;
  email: string;
  planName: string;
  tokens: number;
  workspaceHref: string;
  role: "creator" | "admin";
};

export function usePublicAccountSummary(): PublicAccountSummary | null {
  const { account } = useAuth();
  const [meta, setMeta] = useState<{ displayName: string; planName: string; tokens: number } | null>(null);

  useEffect(() => {
    if (!account) return;
    let alive = true;
    const loadLocal = () => {
      if (!alive) return;
      try {
        const state = restoreStudio(window.localStorage, account);
        const studioUser = state.users.find(item => item.id === "demo");
        const plan = state.plans.find(item => item.id === studioUser?.planId) ?? initialStudio.plans[0];
        setMeta({
          displayName: account.role === "creator" && studioUser?.name ? studioUser.name : account.name,
          planName: account.role === "admin" ? "Admin" : plan?.name ?? "Free",
          tokens: studioUser?.tokens ?? 0,
        });
      } catch {
        setMeta({
          displayName: account.name,
          planName: account.role === "admin" ? "Admin" : "Free",
          tokens: 0,
        });
      }
    };
    const loadRemote = async () => {
      try {
        const token = await getP1AccessToken();
        if (!token || !alive) return;
        const res = await fetch("/api/studio/sync", {
          cache: "no-store",
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok || !alive) return;
        const data = (await res.json()) as { role?: string; plans?: Plan[]; users?: User[] };
        const me = data.users?.[0];
        const plan = data.plans?.find(item => item.id === me?.planId) ?? initialStudio.plans[0];
        if (!alive) return;
        setMeta({
          displayName: account.role === "creator" && me?.name ? me.name : account.name,
          planName: account.role === "admin" ? "Admin" : plan?.name ?? "Free",
          tokens: me?.tokens ?? 0,
        });
      } catch {
        // Fallback giữ meta local
      }
    };
    queueMicrotask(() => {
      loadLocal();
      void loadRemote();
    });
    const onFocus = () => { void loadRemote(); };
    window.addEventListener("focus", onFocus);
    return () => { alive = false; window.removeEventListener("focus", onFocus); };
  }, [account]);

  if (!account) return null;

  const displayName = meta?.displayName || account.name;
  const initials = displayName
    .split(/\s+/)
    .filter(Boolean)
    .map(part => part[0])
    .slice(-2)
    .join("")
    .toUpperCase() || "U";

  return {
    displayName,
    initials,
    email: account.email,
    planName: meta?.planName ?? (account.role === "admin" ? "Admin" : "Free"),
    tokens: meta?.tokens ?? 0,
    workspaceHref: account.role === "admin" ? "/admin/users" : "/creator/create",
    role: account.role,
  };
}

export function LandingAccountMenu({ summary }: { summary: PublicAccountSummary }) {
  const { signOut } = useAuth();
  const { t, number } = usePreferences();
  const router = useRouter();

  const handleSignOut = () => {
    void signOut().then(() => router.refresh());
  };

  return (
    <div className="public-user-cluster">
      <Link
        className="public-plan-badge"
        href="/price"
        aria-label={t(`Gói hiện tại: ${summary.planName}`, `Current plan: ${summary.planName}`)}
      >
        {summary.role === "admin" ? summary.planName : `${t("Gói", "Plan")} ${summary.planName}`}
      </Link>

      <Menu.Root modal={false}>
        <Menu.Trigger
          className="public-user-trigger"
          aria-label={t(`Tài khoản ${summary.displayName}`, `Account ${summary.displayName}`)}
        >
          <span className="public-user-avatar" aria-hidden="true">{summary.initials}</span>
          <span className="public-user-name">{summary.displayName}</span>
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Positioner align="end" sideOffset={10} className="public-settings-positioner">
            <Menu.Popup className="public-settings-menu public-user-menu studio-dialog" aria-label={t("Tài khoản", "Account")}>
              <div className="public-user-summary">
                <strong>{summary.displayName}</strong>
                <span>{summary.email}</span>
                <div className="public-user-summary-meta">
                  <span>{summary.role === "admin" ? "Admin" : `${t("Gói", "Plan")} ${summary.planName}`}</span>
                  {summary.role !== "admin" && <span>{number(summary.tokens)} token</span>}
                </div>
              </div>
              <Menu.Separator className="public-settings-separator" />
              <Menu.Item className="public-settings-item" onClick={() => router.push(summary.workspaceHref)}>
                <span>{summary.role === "admin" ? t("Mở trang quản trị", "Open Admin") : t("Mở Studio", "Open Studio")}</span>
                <ArrowUpRight size={13} aria-hidden="true" />
              </Menu.Item>
              <Menu.Item className="public-settings-item" onClick={() => router.push("/price")}>
                <span>{t("Quản lý gói", "Manage plan")}</span>
              </Menu.Item>
              <Menu.Separator className="public-settings-separator" />
              <Menu.Item className="public-settings-item public-user-signout" onClick={handleSignOut}>
                <span>{t("Đăng xuất", "Sign out")}</span>
              </Menu.Item>
            </Menu.Popup>
          </Menu.Positioner>
        </Menu.Portal>
      </Menu.Root>
    </div>
  );
}

export function LandingSettings() {
  const { t, language, theme, setLanguage, setTheme } = usePreferences();
  return <Menu.Root modal={false}>
    <Menu.Trigger className="public-settings-trigger">{t("Cài đặt", "Settings")}</Menu.Trigger>
    <Menu.Portal>
      <Menu.Positioner align="end" sideOffset={12} className="public-settings-positioner">
        <Menu.Popup className="public-settings-menu studio-dialog" aria-label={t("Cài đặt", "Settings")}>
          <Menu.Group>
            <Menu.GroupLabel className="public-settings-label">{t("Ngôn ngữ", "Language")}</Menu.GroupLabel>
            <Menu.RadioGroup value={language} onValueChange={value => setLanguage(value)}>
              <Menu.RadioItem className="public-settings-item" value="vi" lang="vi">Tiếng Việt<Menu.RadioItemIndicator><Check size={14} aria-hidden="true" /></Menu.RadioItemIndicator></Menu.RadioItem>
              <Menu.RadioItem className="public-settings-item" value="en" lang="en">English<Menu.RadioItemIndicator><Check size={14} aria-hidden="true" /></Menu.RadioItemIndicator></Menu.RadioItem>
            </Menu.RadioGroup>
          </Menu.Group>
          <Menu.Separator className="public-settings-separator" />
          <Menu.Group>
            <Menu.GroupLabel className="public-settings-label">{t("Giao diện", "Appearance")}</Menu.GroupLabel>
            <Menu.RadioGroup value={theme} onValueChange={value => setTheme(value)}>
              <Menu.RadioItem className="public-settings-item" value="light">{t("Sáng", "Light")}<Menu.RadioItemIndicator><Check size={14} aria-hidden="true" /></Menu.RadioItemIndicator></Menu.RadioItem>
              <Menu.RadioItem className="public-settings-item" value="dark">{t("Tối", "Dark")}<Menu.RadioItemIndicator><Check size={14} aria-hidden="true" /></Menu.RadioItemIndicator></Menu.RadioItem>
            </Menu.RadioGroup>
          </Menu.Group>
        </Menu.Popup>
      </Menu.Positioner>
    </Menu.Portal>
  </Menu.Root>;
}

export function LandingFooter() {
  const { t } = usePreferences();
  return <footer className="landing-footer">
    <div className="public-container">
      <div className="landing-footer-columns">
        <div className="landing-footer-brand">
          <Link className="public-brand" href="/" aria-label={t("Reviewlab — Trang chủ", "Reviewlab — Home")}>reviewlab<span>.</span></Link>
          <p>{t("Hiểu sản phẩm. Tìm góc nhìn.\nKể câu chuyện của bạn.", "Know the product. Find your angle.\nTell your own story.")}</p>
        </div>
        <nav aria-label={t("Liên kết sản phẩm", "Product links")}>
          <h2>{t("Khám phá", "Explore")}</h2>
          <Link href="/">{t("Trang chủ", "Home")}</Link>
          <Link href="/creator/create">{t("Sáng tạo", "Create")}</Link>
          <Link href="/price">{t("Bảng giá", "Price")}</Link>
          <Link href="/about">{t("Giới thiệu", "About")}</Link>
        </nav>
        <nav aria-label={t("Tài nguyên", "Resources")}>
          <h2>{t("Kết nối", "Connect")}</h2>
          <a href="https://github.com/PotatoMine725/AI-review-FE" target="_blank" rel="noopener noreferrer">GitHub<ArrowUpRight size={12} aria-hidden="true" /></a>
          <a href="https://github.com/PotatoMine725/AI-review-BE/tree/dev/docs" target="_blank" rel="noopener noreferrer">{t("Tài liệu", "Documentation")}<ArrowUpRight size={12} aria-hidden="true" /></a>
          <a href="https://github.com/PotatoMine725/AI-review-FE/issues" target="_blank" rel="noopener noreferrer">{t("Gửi góp ý", "Share feedback")}<ArrowUpRight size={12} aria-hidden="true" /></a>
          <Link href="/credits">{t("Ghi công nguồn mở", "Open source credits")}</Link>
        </nav>
      </div>
      <div className="landing-footer-bottom">
        <span>© {new Date().getFullYear()} Reviewlab</span>
        <span className="footer-crawl">{t("Với sự hỗ trợ của", "Built with")} <a href="https://github.com/unclecode/crawl4ai" target="_blank" rel="noopener noreferrer">Crawl4AI<ArrowUpRight size={12} aria-hidden="true" /></a><span aria-hidden="true">·</span><a href="https://x.com/unclecode" target="_blank" rel="noopener noreferrer">UncleCode</a></span>
      </div>
    </div>
  </footer>;
}
