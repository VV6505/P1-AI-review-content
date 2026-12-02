"use client";
import { useWorkspaceStorage } from "@/features/p1-local/workspace-storage";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Search, PanelLeftClose, PanelLeftOpen, LayoutGrid, List, ArrowUpRight, Trash2, Plus, Workflow } from "lucide-react";
import { usePreferences } from "@/features/studio/preferences";
import { useStudio } from "@/features/studio/provider";
import { emptyDraft, initialStudio } from "@/features/studio/model";
import { projectHistory, requestDraft } from "@/features/studio/projects";
import { Modal } from "@/features/studio/common";
import { useAuth } from "@/features/auth/provider";
import { useWorkspace } from "@/features/content-factory/workspace-provider";
import { P1_INTAKE_KEY, P1_OPEN_EVENT, P1_PENDING_OPEN_KEY, P1_SESSIONS_EVENT, P1_SESSION_KEY, P1_SESSION_HISTORY_KEY, P1_TITLE_EVENT, p1DisplayTitle, readP1Sessions, type P1Session } from "@/features/p1-local/sessions";
import { p1AuthHeaders } from "@/features/p1-local/auth";
import { fetchP1ProjectsFromServer } from "@/features/p1-local/api";

function normalizeSearch(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "d")
    .toLowerCase()
    .trim();
}

type SearchResultItem = {
  id: string;
  title: string;
  subtitle: string;
  badge: string;
  onSelect: () => void;
};

export function Header() {
  const pathname = usePathname();
  const router = useRouter();
  const admin = pathname.startsWith("/admin");
  const { account, signOut } = useAuth();
  const workspaceStorage = useWorkspaceStorage(account?.id);
  const { t, number, date, language, theme, setLanguage, setTheme, sidebarCollapsed, setSidebarCollapsed, videoView, setVideoView, workflowMode, setWorkflowMode } = usePreferences();
  const { users, plans, requests, ready, commit, draft } = useStudio();
  const { projects: pkbProjects } = useWorkspace();
  const user = users.find(item => item.id === "demo") ?? users[0] ?? initialStudio.users[0];
  const plan = plans.find(item => item.id === user.planId);
  const [settings, setSettings] = useState(false);
  const [sidebar, setSidebar] = useState(false);
  const [mobile, setMobile] = useState(false);
  const [query, setQuery] = useState("");
  const [searchFocused, setSearchFocused] = useState(false);
  const [activeSearchIndex, setActiveSearchIndex] = useState(0);
  const searchRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  const [p1Projects, setP1Projects] = useState<P1Session[]>([]);
  const [activeP1Id, setActiveP1Id] = useState("");
  const [activeP1Title, setActiveP1Title] = useState("");
  useEffect(() => {
    const media = window.matchMedia("(max-width: 640px)");
    let alive = true;
    queueMicrotask(() => { if (alive) setMobile(media.matches); });
    const resize = () => setMobile(media.matches);
    media.addEventListener("change", resize);
    const outside = (event: PointerEvent) => { if (!searchRef.current?.contains(event.target as Node)) setSearchFocused(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") { setSidebar(false); setSearchFocused(false); } };
    document.addEventListener("pointerdown", outside); document.addEventListener("keydown", escape);
    return () => { alive = false; media.removeEventListener("change", resize); document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", escape); };
  }, []);
  useEffect(() => {
    let alive = true;
    const syncState = (list: P1Session[]) => {
      if (!alive) return;
      setP1Projects(list);
      let currentSession: P1Session | null = null;
      try {
        currentSession = JSON.parse(workspaceStorage.getItem(P1_SESSION_KEY) ?? "null") as P1Session | null;
      } catch {
        currentSession = null;
      }
      const nextId = currentSession?.productId ?? "";
      setActiveP1Id(nextId);
      const matched = nextId ? list.find(item => item.productId === nextId) : undefined;
      let nextTitle = p1DisplayTitle(currentSession?.productId ? { ...matched, ...currentSession } : matched);
      if (!nextTitle) {
        try {
          const intake = JSON.parse(workspaceStorage.getItem(P1_INTAKE_KEY) ?? "null") as { url?: string } | null;
          if (intake?.url) nextTitle = p1DisplayTitle({ url: intake.url });
        } catch { /* ignore invalid intake */ }
      }
      setActiveP1Title(nextTitle);
    };
    const refreshP1Projects = () => {
      const cached = readP1Sessions(workspaceStorage);
      syncState(cached);
      void fetchP1ProjectsFromServer().then(remote => {
        if (!alive || !remote) return;
        // Ưu tiên dữ liệu thật từ Supabase/BE (kèm giữ metadata cục bộ bổ sung nếu cùng productId)
        const cachedById = new Map(cached.map(item => [item.productId, item]));
        const merged = remote.map(item => ({ ...cachedById.get(item.productId), ...item }));
        try {
          workspaceStorage.setItem(P1_SESSION_HISTORY_KEY, JSON.stringify(merged));
        } catch { /* ignore storage quota */ }
        syncState(merged);
      });
    };
    refreshP1Projects();
    window.addEventListener(P1_SESSIONS_EVENT, refreshP1Projects);
    window.addEventListener(P1_TITLE_EVENT, refreshP1Projects);
    window.addEventListener("reviewlab:p1-new", refreshP1Projects);
    window.addEventListener(P1_OPEN_EVENT, refreshP1Projects);
    window.addEventListener("storage", refreshP1Projects);
    return () => {
      alive = false;
      window.removeEventListener(P1_SESSIONS_EVENT, refreshP1Projects);
      window.removeEventListener(P1_TITLE_EVENT, refreshP1Projects);
      window.removeEventListener("reviewlab:p1-new", refreshP1Projects);
      window.removeEventListener(P1_OPEN_EVENT, refreshP1Projects);
      window.removeEventListener("storage", refreshP1Projects);
    };
  }, [account?.id]);
  const navigation = [
    { label: t("Người dùng", "Users"), href: "/admin/users" },
    { label: "Token", href: "/admin/tokens" },
    { label: t("Gói đăng ký", "Plans"), href: "/admin/plans" },
    { label: "PKB", href: "/admin/pkb" },
  ];
  const projects = projectHistory(requests);
  const needle = normalizeSearch(query);
  const closeSearch = () => {
    setSearchFocused(false);
    setQuery("");
    setActiveSearchIndex(0);
  };
  const searchResults: SearchResultItem[] = (() => {
    if (admin) {
      const adminItems: SearchResultItem[] = [];
      for (const u of users) {
        const planLabel = plans.find(p => p.id === u.planId)?.name ?? "Free";
        const statusLabel = u.active ? t("Hoạt động", "Active") : t("Tạm dừng", "Paused");
        const haystack = normalizeSearch(`${u.name} ${u.email} ${planLabel} ${statusLabel} ${u.tokens}`);
        if (!needle || haystack.includes(needle)) {
          adminItems.push({
            id: `admin-user-${u.id}`,
            title: u.name,
            subtitle: `${u.email} · ${planLabel} · ${number(u.tokens)} token`,
            badge: t("Người dùng", "User"),
            onSelect: () => {
              closeSearch();
              if (!pathname.startsWith("/admin/users")) router.push("/admin/users");
              window.setTimeout(() => window.dispatchEvent(new CustomEvent<string>("reviewlab:admin-search", { detail: u.email })), 60);
            },
          });
        }
      }
      for (const p of plans) {
        const haystack = normalizeSearch(`${p.name} ${p.price} ${p.tokens} goi plan`);
        if (!needle || haystack.includes(needle)) {
          adminItems.push({
            id: `admin-plan-${p.id}`,
            title: `${t("Gói", "Plan")} ${p.name}`,
            subtitle: `${number(p.price)} VND · ${number(p.tokens)} token/${t("tháng", "mo")}`,
            badge: t("Gói", "Plan"),
            onSelect: () => { closeSearch(); router.push("/admin/plans"); },
          });
        }
      }
      for (const pkbItem of pkbProjects) {
        const haystack = normalizeSearch(`${pkbItem.name} ${pkbItem.url} pkb`);
        if (!needle || haystack.includes(needle)) {
          adminItems.push({
            id: `admin-pkb-${pkbItem.id}`,
            title: pkbItem.name,
            subtitle: pkbItem.url,
            badge: "PKB",
            onSelect: () => { closeSearch(); router.push(`/admin/pkb/${pkbItem.id}`); },
          });
        }
      }
      return adminItems.slice(0, 10);
    }

    const creatorItems: SearchResultItem[] = [];
    for (const p1 of p1Projects) {
      if (!p1.productId) continue;
      const title = p1DisplayTitle(p1);
      const progress = p1.videoCount && p1.videoCount > 0
        ? `${p1.videoCount} video`
        : p1.videoJobId
          ? t("Video", "Video")
          : p1.scriptRevision
            ? `Script v${p1.scriptRevision}`
            : p1.pkbVersion
              ? `PKB v${p1.pkbVersion}`
              : t("Đang khám phá", "Exploring");
      const haystack = normalizeSearch(`${title} ${p1.url ?? ""} ${p1.ownerContext ?? ""} ${p1.audience ?? ""} ${progress} ${p1.productId}`);
      if (!needle || haystack.includes(needle)) {
        creatorItems.push({
          id: `p1-${p1.productId}`,
          title,
          subtitle: [progress, p1.url].filter(Boolean).join(" · "),
          badge: p1.videoCount && p1.videoCount > 0 ? "Video" : t("Dự án", "Project"),
          onSelect: () => {
            closeSearch();
            openP1Project(p1);
          },
        });
      }
    }
    for (const project of projects) {
      const haystack = normalizeSearch(
        requests
          .filter(request => (request.projectId ?? request.id) === project.id)
          .map(request => `${project.title} ${request.sourceUrl} ${request.notes} ${request.prompt} ${request.references.map(file => file.name).join(" ")}`)
          .join(" "),
      );
      if (!needle || haystack.includes(needle)) {
        creatorItems.push({
          id: `studio-${project.id}`,
          title: project.title,
          subtitle: `${project.count} ${t("lần tạo", "generations")} · ${project.latest.notes || project.latest.sourceUrl}`,
          badge: t("Dự án", "Project"),
          onSelect: () => {
            closeSearch();
            openProject(project.id);
          },
        });
      }
    }
    if (needle) {
      const quickLinks = [
        { id: "quick-new", title: t("Tạo dự án mới", "New project"), subtitle: t("Bắt đầu dự án video từ đường link mới", "Start a new video project from a URL"), keywords: "tao du an moi new project create", run: () => { closeSearch(); newProject(); } },
        { id: "quick-pipeline", title: t("Pipeline thật", "Live pipeline"), subtitle: "/creator/pipeline", keywords: "pipeline that live crawl", run: () => { closeSearch(); router.push("/creator/pipeline"); } },
        { id: "quick-price", title: t("Bảng giá & gói", "Pricing & plans"), subtitle: "/price", keywords: "bang gia goi price plan token", run: () => { closeSearch(); router.push("/price"); } },
      ];
      for (const item of quickLinks) {
        if (normalizeSearch(`${item.title} ${item.keywords}`).includes(needle)) {
          creatorItems.push({ id: item.id, title: item.title, subtitle: item.subtitle, badge: t("Lối tắt", "Shortcut"), onSelect: item.run });
        }
      }
    }
    return creatorItems.slice(0, 10);
  })();
  const highlightedIndex = searchResults.length ? Math.min(activeSearchIndex, searchResults.length - 1) : 0;
  const current = projects.find(p => pathname === `/creator/project/${p.id}` || (pathname === "/creator/create" && draft.projectId === p.id));
  const activeProjectName = pathname === "/creator/create" ? (activeP1Title || current?.title) : current?.title;
  const pageName = admin ? navigation.find(item => pathname.startsWith(item.href))?.label : (pathname.startsWith("/creator/pipeline") ? t("Pipeline thật", "Live pipeline") : activeProjectName) ?? t("Dự án mới", "New project");
  const displayName = account?.role === "creator" && ready ? user.name : account?.name ?? user.name;
  const initials = displayName.split(" ").map(part => part[0]).slice(-2).join("").toUpperCase();
  const expanded = mobile ? sidebar : !sidebarCollapsed;
  function newProject() {
    try { commit(s => ({ ...s, draft: { ...emptyDraft } })); workspaceStorage.removeItem(P1_SESSION_KEY); workspaceStorage.removeItem(P1_INTAKE_KEY); setActiveP1Id(""); setActiveP1Title(""); window.dispatchEvent(new Event("reviewlab:p1-new")); setError(""); setSidebar(false); router.push("/creator/create"); }
    catch { setError(t("Chưa mở được dự án mới. Hãy tải lại trang.", "Could not open a new project. Reload and retry.")); }
  }
  function openProject(id: string) {
    const project = projects.find(p => p.id === id);
    if (!project) return;
    try { commit(s => s.draft.projectId === id ? s : ({ ...s, draft: requestDraft(project.latest) })); setError(""); setSidebar(false); setSearchFocused(false); setQuery(""); router.push(`/creator/project/${id}`); }
    catch { setError(t("Chưa mở được dự án. Hãy tải lại trang.", "Could not open the project. Reload and retry.")); }
  }
  function deleteStudioProject(id: string) {
    const project = projects.find(item => item.id === id);
    if (!project || !window.confirm(t(`Xóa dự án ${project.title}?`, `Delete project ${project.title}?`))) return;
    commit(state => ({
      ...state,
      requests: state.requests.filter(request => (request.projectId ?? request.id) !== id),
      draft: state.draft.projectId === id ? { ...emptyDraft } : state.draft,
    }));
    if (current?.id === id) router.push("/creator/create");
  }
  function openP1Project(project: P1Session) {
    if (!project.productId) return;
    setActiveP1Id(project.productId);
    setActiveP1Title(p1DisplayTitle(project));
    setSidebar(false);
    if (pathname === "/creator/create") {
      workspaceStorage.setItem(P1_PENDING_OPEN_KEY, project.productId);
      window.dispatchEvent(new CustomEvent<P1Session>(P1_OPEN_EVENT, { detail: project }));
    } else {
      workspaceStorage.setItem(P1_PENDING_OPEN_KEY, project.productId);
      router.push("/creator/create");
    }
  }
  async function deleteP1Project(project: P1Session) {
    if (!project.productId) return;
    const title = project.url?.replace(/^https?:\/\/(www\.)?/i, "").split("/")[0] || project.productId.slice(0, 8);
    if (!window.confirm(t(`Xóa dự án ${title} và dữ liệu P1 local liên quan?`, `Delete ${title} and its local P1 data?`))) return;
    try {
      const authHeaders = await p1AuthHeaders();
      const response = await fetch(`/api/p1/products/${project.productId}`, { method: "DELETE", headers: authHeaders });
      if (!response.ok) {
        const body = await response.json().catch(() => ({})) as { detail?: string };
        throw new Error(body.detail || `HTTP ${response.status}`);
      }
      const remaining = readP1Sessions(workspaceStorage).filter(item => item.productId !== project.productId);
      workspaceStorage.setItem(P1_SESSION_HISTORY_KEY, JSON.stringify(remaining));
      if (activeP1Id === project.productId) workspaceStorage.removeItem(P1_SESSION_KEY);
      if (workspaceStorage.getItem(P1_PENDING_OPEN_KEY) === project.productId) workspaceStorage.removeItem(P1_PENDING_OPEN_KEY);
      window.dispatchEvent(new Event(P1_SESSIONS_EVENT));
      setError("");
      if (activeP1Id === project.productId) {
        window.dispatchEvent(new Event("reviewlab:p1-new"));
        router.push("/creator/create");
      }
    } catch (cause) { setError(cause instanceof Error ? cause.message : t("Chưa xóa được dự án.", "Could not delete project.")); }
  }
  function logout() {
    signOut().catch(() => setError(t("Chưa đăng xuất được. Hãy thử lại.", "Could not sign out. Please retry.")));
  }
  const collapseButton = (
    <button
      type="button"
      className="sidebar-collapse-button"
      aria-label={expanded ? t("Ẩn menu bên trái", "Hide sidebar") : t("Hiện menu bên trái", "Show sidebar")}
      title={expanded ? t("Ẩn menu bên trái", "Hide sidebar") : t("Hiện menu bên trái", "Show sidebar")}
      aria-controls="workspace-sidebar"
      aria-expanded={expanded}
      onClick={() => mobile ? setSidebar(!sidebar) : setSidebarCollapsed(!sidebarCollapsed)}
    >
      {expanded ? <PanelLeftClose size={17} aria-hidden="true" /> : <PanelLeftOpen size={17} aria-hidden="true" />}
    </button>
  );
  return <>
    <a className="studio-skip" href="#main-content">{t("Đến nội dung", "Skip to content")}</a>
    {mobile && sidebar && <button type="button" className="sidebar-backdrop" aria-label={t("Đóng menu", "Close menu")} onClick={() => setSidebar(false)} />}
    <aside id="workspace-sidebar" className={`studio-sidebar ${!admin ? "project-sidebar" : ""} ${sidebar ? "sidebar-open" : ""}`}>
      <div className="sidebar-head">
        <Link className="studio-brand" href={admin ? "/admin/users" : "/creator/create"}>reviewlab<span>.</span></Link>
        {expanded && collapseButton}
      </div>
      {admin ? <nav className="sidebar-nav" aria-label={t("Điều hướng", "Navigation")}>{navigation.map(item => <Link key={item.href} href={item.href} className={pathname.startsWith(item.href) ? "active" : ""} aria-current={pathname.startsWith(item.href) ? "page" : undefined} onClick={() => setSidebar(false)}>{item.label}</Link>)}</nav> : <>
        <div className="sidebar-actions">
          <button className="new-project-button" type="button" disabled={!ready} onClick={newProject}><Plus size={16} aria-hidden="true" /><span>{t("Tạo dự án mới", "New project")}</span></button>
          <Link className={`pipeline-link${pathname.startsWith("/creator/pipeline") ? " active" : ""}`} href="/creator/pipeline" aria-current={pathname.startsWith("/creator/pipeline") ? "page" : undefined} onClick={() => setSidebar(false)}><Workflow size={15} aria-hidden="true" /><span>{t("Pipeline thật", "Live pipeline")}</span></Link>
        </div>
        <div className="project-list-label"><span>{t("Dự án của bạn", "Your projects")}</span><span className="project-list-total" aria-label={t("Tổng số dự án", "Total projects")}>{String(projects.length + p1Projects.length).padStart(2, "0")}</span></div>
        <nav className="project-list" aria-label={t("Dự án", "Projects")}>
          {projects.map((project, index) => <div key={project.id} className="p1-project-entry"><button className={current?.id === project.id ? "active" : ""} type="button" aria-current={current?.id === project.id ? "page" : undefined} disabled={!ready} onClick={() => openProject(project.id)}>
            <span className="project-entry-index" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
            <span className="project-entry-body"><strong>{project.title}</strong><span className="project-entry-meta"><time dateTime={project.latest.createdAt}>{date(project.latest.createdAt)}</time><span>{project.count} {t("lần tạo", "generations")}</span></span></span>
            <ArrowUpRight className="project-entry-arrow" size={14} aria-hidden="true" />
          </button><button type="button" className="p1-project-delete" aria-label={t(`Xóa dự án ${project.title}`, `Delete project ${project.title}`)} title={t("Xóa dự án", "Delete project")} onClick={() => deleteStudioProject(project.id)}><Trash2 size={14} aria-hidden="true" /></button></div>)}
          {p1Projects.map((project, index) => {
            const title = p1DisplayTitle(project);
            const progress = project.videoCount && project.videoCount > 0 ? `${project.videoCount} video` : project.videoJobId ? t("Video", "Video") : project.scriptRevision ? `Script v${project.scriptRevision}` : project.pkbVersion ? `PKB v${project.pkbVersion}` : t("Đang khám phá", "Exploring");
            return <div key={`p1-${project.productId}`} className="p1-project-entry"><button className={activeP1Id === project.productId && pathname === "/creator/create" ? "active" : ""} type="button" aria-current={activeP1Id === project.productId && pathname === "/creator/create" ? "page" : undefined} onClick={() => openP1Project(project)}>
              <span className="project-entry-index" aria-hidden="true">{String(projects.length + index + 1).padStart(2, "0")}</span>
              <span className="project-entry-body"><strong>{title}</strong><span className="project-entry-meta"><time dateTime={project.savedAt}>{project.savedAt ? date(project.savedAt) : t("Đã lưu", "Saved")}</time><span>{progress}</span></span></span>
              <ArrowUpRight className="project-entry-arrow" size={14} aria-hidden="true" />
            </button><button type="button" className="p1-project-delete" aria-label={t(`Xóa dự án ${title}`, `Delete project ${title}`)} title={t("Xóa dự án", "Delete project")} onClick={() => void deleteP1Project(project)}><Trash2 size={14} aria-hidden="true" /></button></div>;
          })}
          {!projects.length && !p1Projects.length && <p className="project-empty">{t("Các dự án sẽ xuất hiện ở đây.", "Your projects will appear here.")}</p>}
        </nav>
      </>}
      {error && <p role="alert" className="studio-error">{error}</p>}
      <div className="sidebar-account">
        <div
          className="demo-label workflow-switch"
          data-mode={workflowMode}
          role="group"
          aria-label={t("Chế độ tạo video", "Video creation mode")}
        >
          <button
            type="button"
            className={workflowMode === "manual" ? "active" : ""}
            aria-pressed={workflowMode === "manual"}
            onClick={() => setWorkflowMode("manual")}
          >
            {t("Thủ công", "Manual")}
          </button>
          <button
            type="button"
            className={workflowMode === "automation" ? "active" : ""}
            aria-pressed={workflowMode === "automation"}
            onClick={() => setWorkflowMode("automation")}
          >
            Automation
          </button>
        </div>
      </div>
    </aside>
    <header className="studio-topbar">
      <div className="topbar-start">
        {!expanded && collapseButton}
        <span className="current-page">{pageName}</span>
      </div>
      <div className="navigation-search" ref={searchRef}>
        <Search size={14} aria-hidden="true" />
        <input
          type="search"
          aria-label={admin ? t("Tìm người dùng, gói và PKB", "Search users, plans and PKB") : t("Tìm dự án và video", "Search projects and videos")}
          placeholder={admin ? t("Tìm người dùng, gói, PKB…", "Search users, plans, PKB…") : t("Tìm dự án, video…", "Search projects, videos…")}
          value={query}
          onFocus={() => setSearchFocused(true)}
          onChange={e => { setQuery(e.target.value); setSearchFocused(true); setActiveSearchIndex(0); }}
          onKeyDown={e => {
            if (e.key === "ArrowDown" && searchResults.length) {
              e.preventDefault();
              setSearchFocused(true);
              setActiveSearchIndex(prev => (prev + 1) % searchResults.length);
            } else if (e.key === "ArrowUp" && searchResults.length) {
              e.preventDefault();
              setSearchFocused(true);
              setActiveSearchIndex(prev => (prev - 1 + searchResults.length) % searchResults.length);
            } else if (e.key === "Enter" && searchResults.length) {
              e.preventDefault();
              searchResults[highlightedIndex]?.onSelect();
            } else if (e.key === "Escape") {
              setSearchFocused(false);
            }
          }}
        />
        {searchFocused && (needle || searchResults.length > 0) && (
          <div className="navigation-search-results" role="region" aria-label={t("Kết quả tìm kiếm", "Search results")}>
            {!needle && <div className="navigation-search-heading">{admin ? t("Truy cập nhanh", "Quick jump") : t("Dự án gần đây", "Recent projects")}</div>}
            {searchResults.map((item, idx) => (
              <button
                type="button"
                key={item.id}
                className={idx === highlightedIndex ? "is-highlighted" : undefined}
                onMouseEnter={() => setActiveSearchIndex(idx)}
                onClick={item.onSelect}
              >
                <span className="navigation-search-row">
                  <strong>{item.title}</strong>
                  <span className="navigation-search-badge">{item.badge}</span>
                </span>
                <small>{item.subtitle}</small>
              </button>
            ))}
            {!searchResults.length && <p>{admin ? t("Không tìm thấy kết quả phù hợp.", "No matching results.") : t("Không tìm thấy dự án hoặc video.", "No matching projects or videos.")}</p>}
          </div>
        )}
      </div>
      <div className="topbar-user">
        {!admin && <span className="header-tokens">{number(user.tokens)} token</span>}
        <button type="button" className="preference-shortcut" aria-label={t("Cài đặt", "Settings")} onClick={() => setSettings(true)}>{language.toUpperCase()} · {theme === "light" ? t("Sáng", "Light") : t("Tối", "Dark")}</button>
        <button type="button" className="account-menu-button" aria-label={t("Cài đặt tài khoản", "Account settings")} onClick={() => setSettings(true)}><span className="avatar">{initials}</span><span className="header-user-name">{displayName}</span></button>
      </div>
    </header>
    {settings && <Modal title={t("Cài đặt", "Settings")} close={() => setSettings(false)}>
      <section className="settings-account" aria-label={t("Tài khoản mẫu", "Demo account")}>
        <div className="settings-account-heading"><strong>{displayName}</strong><span>{t("Tài khoản mẫu", "Demo account")}</span></div>
        <p className="field-hint">{account?.role === "creator" ? user.email : account?.email}</p>
        <div className="settings-account-values">
          <div><span>{t("Token hiện có", "Available tokens")}</span><strong>{number(user.tokens)} <small>token</small></strong></div>
          <div><span>{t("Gói đăng ký", "Subscription plan")}</span><strong>{plan?.name ?? "—"}</strong>{plan && !plan.active && <small>{t("Gói tạm dừng", "Plan paused")}</small>}</div>
        </div>
      </section>
      <div className="settings-row"><div><strong>{t("Ngôn ngữ", "Language")}</strong><p>{t("Ngôn ngữ hiển thị giao diện", "Interface language")}</p></div><div className="segmented"><button type="button" aria-pressed={language === "vi"} onClick={() => setLanguage("vi")}>Tiếng Việt</button><button type="button" aria-pressed={language === "en"} onClick={() => setLanguage("en")}>English</button></div></div>
      <div className="settings-row"><div><strong>{t("Giao diện", "Appearance")}</strong><p>{t("Chọn chế độ hiển thị", "Choose a color theme")}</p></div><div className="segmented"><button type="button" aria-pressed={theme === "light"} onClick={() => setTheme("light")}>{t("Sáng", "Light")}</button><button type="button" aria-pressed={theme === "dark"} onClick={() => setTheme("dark")}>{t("Tối", "Dark")}</button></div></div>
      <div className="settings-row"><div><strong>{t("Kiểu xem video", "Video layout")}</strong><p>{t("Cách sắp xếp video trong dự án", "Arrange videos in your project")}</p></div><div className="segmented"><button type="button" aria-pressed={videoView === "grid"} onClick={() => setVideoView("grid")}><LayoutGrid size={14} />{t("Lưới", "Grid")}</button><button type="button" aria-pressed={videoView === "list"} onClick={() => setVideoView("list")}><List size={14} />{t("Liệt kê", "List")}</button></div></div>
      <div className="settings-footer">{account?.role === "admin" && <Link className="text-button" onClick={() => setSettings(false)} href={admin ? "/creator/create" : "/admin/users"}>{admin ? t("Mở Creator", "Open Creator") : t("Mở Admin", "Open Admin")}</Link>}<button type="button" className="text-button" onClick={logout}>{t("Đăng xuất", "Sign out")}</button></div>
    </Modal>}
  </>;
}
