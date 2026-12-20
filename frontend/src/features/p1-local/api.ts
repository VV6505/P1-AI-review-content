import { p1AuthHeaders, recoverOrClearStaleP1Session } from "./auth";
import type { P1Session } from "./sessions";

type Json = Record<string, unknown>;

export async function ensureRenderTemplate(template: string): Promise<void> {
  let catalog: { templates: { id: string }[] };
  try { catalog = await api("templates"); }
  catch { throw new Error("Chưa tải được catalog render. Kiểm tra kết nối và khởi động lại API/runner P1."); }
  if (!Array.isArray(catalog.templates) || !catalog.templates.some(item => item.id === template)) {
    throw new Error("Backend đang chạy chưa hỗ trợ mẫu đã chọn. Hãy cập nhật và khởi động lại API cùng runner.");
  }
}

function record(value: unknown): Json {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Json : {};
}

function text(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const send = (authHeaders: Record<string, string>) =>
    fetch(`/api/p1/${path}`, {
      ...init,
      cache: "no-store",
      headers: { "content-type": "application/json", ...authHeaders, ...init?.headers },
    });

  const authHeaders = await p1AuthHeaders();
  let response = await send(authHeaders);
  if (response.status === 401 && authHeaders.Authorization) {
    const freshToken = await recoverOrClearStaleP1Session();
    if (freshToken) {
      response = await send({ Authorization: `Bearer ${freshToken}` });
    } else {
      throw new Error("Phiên đăng nhập đã hết hạn hoặc bị đăng xuất ở nơi khác. Vui lòng đăng nhập lại.");
    }
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(text(record(body).detail, `Yêu cầu thất bại (${response.status}).`));
  }
  return response.json() as Promise<T>;
}

export async function post<T>(path: string, body: Json, signal?: AbortSignal): Promise<T> {
  return api<T>(path, { method: "POST", body: JSON.stringify(body), signal });
}

export class RunCancelledError extends Error {
  constructor(msg = "Đã dừng dự án theo yêu cầu.") {
    super(msg);
    this.name = "RunCancelledError";
  }
}

export async function waitForJob(
  jobId: string,
  onTick: (job: Json) => void,
  signal?: AbortSignal,
): Promise<Json> {
  for (let attempt = 0; attempt < 900; attempt += 1) {
    if (signal?.aborted) throw new RunCancelledError();
    const job = await api<Json>(`jobs/${jobId}`);
    if (signal?.aborted) throw new RunCancelledError();
    onTick(job);
    if (job.status === "completed") return job;
    if (job.status === "failed") {
      const errText = text(job.error, "Tác vụ thất bại.");
      if (errText.includes("Đã dừng bởi người dùng")) throw new RunCancelledError(errText);
      throw new Error(errText);
    }
    await new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => {
        signal?.removeEventListener("abort", onAbort);
        resolve();
      }, 2000);
      function onAbort() {
        clearTimeout(timer);
        reject(new RunCancelledError());
      }
      if (signal) {
        if (signal.aborted) {
          clearTimeout(timer);
          reject(new RunCancelledError());
        } else {
          signal.addEventListener("abort", onAbort, { once: true });
        }
      }
    });
  }
  throw new Error("Tác vụ chạy quá 30 phút. Có thể mở lại trang để tiếp tục theo dõi.");
}


type ServerProductSummary = {
  product_id?: string;
  url?: string;
  project_name?: string | null;
  crawl_job_id?: string | null;
  pkb_version?: number | null;
  script_revision?: number | null;
  script_approved?: boolean;
  video_job_id?: string | null;
  video_count?: number;
  saved_at?: string | null;
};

export async function fetchP1ProjectsFromServer(): Promise<P1Session[] | null> {
  try {
    const rows = await api<unknown>("products");
    if (!Array.isArray(rows)) return null;
    return (rows as ServerProductSummary[])
      .filter(item => Boolean(item?.product_id))
      .map(item => ({
        productId: String(item.product_id),
        url: item.url ? String(item.url) : undefined,
        projectName: item.project_name ? String(item.project_name) : undefined,
        crawlJobId: item.crawl_job_id ? String(item.crawl_job_id) : undefined,
        pkbVersion: typeof item.pkb_version === "number" ? item.pkb_version : undefined,
        scriptRevision: typeof item.script_revision === "number" ? item.script_revision : undefined,
        scriptApproved: Boolean(item.script_approved),
        videoJobId: item.video_job_id ? String(item.video_job_id) : undefined,
        videoCount: typeof item.video_count === "number" ? item.video_count : undefined,
        savedAt: item.saved_at ? String(item.saved_at) : undefined,
      }));
  } catch {
    return null;
  }
}
