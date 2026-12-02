import { createClient, type SupabaseClient, type User as AuthUser } from "@supabase/supabase-js";
import { initialStudio, type Plan, type Transaction, type User } from "@/features/studio/model";

// Supabase nhúng toàn bộ app_metadata vào JWT access token; giữ studio_tx gọn (<= ~1.8KB)
// để header Authorization: Bearer <jwt> luôn nằm xa dưới ngưỡng 8KB của Kong/Nginx.
const MAX_TX_PER_USER = 10;
const MAX_TX_REASON_LEN = 64;
const MAX_TX_JSON_BYTES = 1800;
const WELCOME_TOKENS = 2500;

type StoredTx = {
  id: string;
  amount: number;
  reason: string;
  createdAt: string;
};

function compactTransactionsForJwt(txs: Transaction[]): StoredTx[] {
  const out: StoredTx[] = [];
  for (const tx of txs.slice(0, MAX_TX_PER_USER)) {
    const item: StoredTx = {
      id: String(tx.id).slice(0, 36),
      amount: tx.amount,
      reason: tx.reason.trim().slice(0, MAX_TX_REASON_LEN),
      createdAt: tx.createdAt,
    };
    const nextBytes = new TextEncoder().encode(JSON.stringify([...out, item])).length;
    if (out.length > 0 && nextBytes > MAX_TX_JSON_BYTES) break;
    out.push(item);
  }
  return out;
}

type StoredUserStudio = {
  planId?: string;
  tokens?: number;
  active?: boolean;
  name?: string;
};

function getAdminClient(): SupabaseClient {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL?.trim();
  const serviceKey = process.env.SUPABASE_SERVICE_ROLE_KEY?.trim();
  if (!url || !serviceKey) {
    throw new Error("Thiếu cấu hình NEXT_PUBLIC_SUPABASE_URL hoặc SUPABASE_SERVICE_ROLE_KEY.");
  }
  return createClient(url, serviceKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
}

function isAdminUser(user: AuthUser): boolean {
  return user.app_metadata?.role === "admin";
}

function bearerToken(request: Request): string | null {
  const raw = request.headers.get("authorization")?.trim() ?? "";
  if (!raw.toLowerCase().startsWith("bearer ")) return null;
  return raw.slice(7).trim() || null;
}

function parsePlans(raw: unknown): Plan[] {
  if (!Array.isArray(raw) || raw.length === 0) return structuredClone(initialStudio.plans);
  const valid = raw.filter(
    (p): p is Plan =>
      Boolean(p) &&
      typeof p === "object" &&
      typeof (p as Plan).id === "string" &&
      typeof (p as Plan).name === "string" &&
      (p as Plan).name.trim().length > 0 &&
      Number.isSafeInteger((p as Plan).price) &&
      (p as Plan).price >= 0 &&
      Number.isSafeInteger((p as Plan).tokens) &&
      (p as Plan).tokens >= 0 &&
      typeof (p as Plan).active === "boolean",
  );
  return valid.length ? valid : structuredClone(initialStudio.plans);
}

function parseUserTransactions(raw: unknown, userId: string): Transaction[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter(
      (item): item is Transaction =>
        Boolean(item) &&
        typeof item === "object" &&
        typeof (item as Transaction).id === "string" &&
        Number.isSafeInteger((item as Transaction).amount) &&
        (item as Transaction).amount !== 0 &&
        typeof (item as Transaction).reason === "string" &&
        typeof (item as Transaction).createdAt === "string",
    )
    .map(item => ({
      id: item.id,
      userId,
      amount: item.amount,
      reason: item.reason,
      createdAt: item.createdAt,
    }));
}

function resolveUserRecord(authUser: AuthUser, plans: Plan[]): User {
  const email = (authUser.email ?? "").trim().toLowerCase();
  const meta = (authUser.app_metadata?.studio ?? {}) as StoredUserStudio;
  const freeTokens = plans.find(p => p.id === "free")?.tokens ?? WELCOME_TOKENS;
  const planId =
    typeof meta.planId === "string" && plans.some(p => p.id === meta.planId)
      ? meta.planId
      : (plans[0]?.id ?? "free");
  const tokens =
    typeof meta.tokens === "number" && Number.isSafeInteger(meta.tokens) && meta.tokens >= 0
      ? meta.tokens
      : freeTokens;
  const active = typeof meta.active === "boolean" ? meta.active : true;
  const userMetaName =
    typeof authUser.user_metadata?.name === "string" && authUser.user_metadata.name.trim()
      ? authUser.user_metadata.name.trim()
      : "";
  const name =
    (typeof meta.name === "string" && meta.name.trim()) ||
    userMetaName ||
    (email ? email.split("@")[0] : "Creator");

  return {
    id: authUser.id,
    name,
    email,
    planId,
    tokens,
    active,
  };
}

async function loadAllStudioData(supabaseAdmin: SupabaseClient) {
  const { data, error } = await supabaseAdmin.auth.admin.listUsers({ page: 1, perPage: 200 });
  if (error) throw new Error(error.message);
  const allAuthUsers = data.users ?? [];

  let plans = structuredClone(initialStudio.plans);
  for (const u of allAuthUsers) {
    if (isAdminUser(u) && Array.isArray(u.app_metadata?.studio_plans)) {
      plans = parsePlans(u.app_metadata.studio_plans);
      break;
    }
  }

  const creatorAuthUsers = allAuthUsers.filter(u => !isAdminUser(u));
  const users = creatorAuthUsers.map(u => resolveUserRecord(u, plans));
  const transactions = creatorAuthUsers
    .flatMap(u => parseUserTransactions(u.app_metadata?.studio_tx, u.id))
    .sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt));

  return { allAuthUsers, plans, users, transactions };
}

function buildResponsePayload(
  caller: AuthUser,
  data: { plans: Plan[]; users: User[]; transactions: Transaction[] },
) {
  if (isAdminUser(caller)) {
    return {
      role: "admin" as const,
      plans: data.plans,
      users: data.users,
      transactions: data.transactions,
    };
  }
  const me = resolveUserRecord(caller, data.plans);
  const myTxs = parseUserTransactions(caller.app_metadata?.studio_tx, caller.id).sort(
    (a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt),
  );
  return {
    role: "creator" as const,
    plans: data.plans,
    users: [me],
    transactions: myTxs,
  };
}

async function authenticate(request: Request) {
  const token = bearerToken(request);
  if (!token) {
    return { error: Response.json({ detail: "Thiếu access token." }, { status: 401 }) };
  }
  const supabaseAdmin = getAdminClient();
  const { data, error } = await supabaseAdmin.auth.getUser(token);
  if (error || !data.user) {
    return { error: Response.json({ detail: "Phiên đăng nhập không hợp lệ hoặc đã hết hạn." }, { status: 401 }) };
  }
  return { supabaseAdmin, caller: data.user };
}

export async function GET(request: Request) {
  try {
    const auth = await authenticate(request);
    if ("error" in auth) return auth.error;
    const data = await loadAllStudioData(auth.supabaseAdmin);
    // Lấy lại user mới nhất từ listUsers để đảm bảo app_metadata luôn fresh
    const freshCaller = data.allAuthUsers.find(u => u.id === auth.caller.id) ?? auth.caller;
    return Response.json(buildResponsePayload(freshCaller, data), {
      headers: { "cache-control": "no-store" },
    });
  } catch (err) {
    return Response.json(
      { detail: err instanceof Error ? err.message : "Không đồng bộ được dữ liệu gói & token." },
      { status: 500 },
    );
  }
}

export async function POST(request: Request) {
  try {
    const auth = await authenticate(request);
    if ("error" in auth) return auth.error;
    const { supabaseAdmin, caller } = auth;
    const body = (await request.json().catch(() => ({}))) as Record<string, unknown>;
    const action = typeof body.action === "string" ? body.action.trim() : "";

    const snapshot = await loadAllStudioData(supabaseAdmin);
    const { allAuthUsers, plans } = snapshot;

    if (action === "consume_tokens") {
      const amount = Number(body.amount);
      const reason = typeof body.reason === "string" && body.reason.trim() ? body.reason.trim() : "Tạo video";
      if (!Number.isSafeInteger(amount) || amount <= 0) {
        return Response.json({ detail: "Số token tiêu thụ không hợp lệ." }, { status: 400 });
      }
      const targetAuth = allAuthUsers.find(u => u.id === caller.id) ?? caller;
      const current = resolveUserRecord(targetAuth, plans);
      if (!current.active) {
        return Response.json({ detail: "Tài khoản đang tạm dừng." }, { status: 403 });
      }
      if (current.tokens < amount) {
        return Response.json({ detail: "Không đủ token." }, { status: 400 });
      }
      const nextTokens = current.tokens - amount;
      const prevTxs = parseUserTransactions(targetAuth.app_metadata?.studio_tx, targetAuth.id);
      const nextTxs: Transaction[] = [
        {
          id: crypto.randomUUID(),
          userId: targetAuth.id,
          amount: -amount,
          reason,
          createdAt: new Date().toISOString(),
        },
        ...prevTxs,
      ].slice(0, MAX_TX_PER_USER);

      const { error: updErr } = await supabaseAdmin.auth.admin.updateUserById(targetAuth.id, {
        app_metadata: {
          ...(targetAuth.app_metadata ?? {}),
          studio: {
            planId: current.planId,
            tokens: nextTokens,
            active: current.active,
            name: current.name,
          },
          studio_tx: compactTransactionsForJwt(nextTxs),
        },
      });
      if (updErr) throw new Error(updErr.message);

      const updated = await loadAllStudioData(supabaseAdmin);
      const freshCaller = updated.allAuthUsers.find(u => u.id === caller.id) ?? caller;
      return Response.json(buildResponsePayload(freshCaller, updated), {
        headers: { "cache-control": "no-store" },
      });
    }

    // Mọi thao tác quản trị còn lại bắt buộc phải là admin
    if (!isAdminUser(caller)) {
      return Response.json({ detail: "Chỉ quản trị viên mới có quyền thực hiện thao tác này." }, { status: 403 });
    }

    if (action === "update_plan") {
      const rawPlan = body.plan as Partial<Plan> | undefined;
      if (
        !rawPlan ||
        typeof rawPlan.id !== "string" ||
        typeof rawPlan.name !== "string" ||
        !rawPlan.name.trim() ||
        !Number.isSafeInteger(rawPlan.price) ||
        (rawPlan.price as number) < 0 ||
        !Number.isSafeInteger(rawPlan.tokens) ||
        (rawPlan.tokens as number) < 0 ||
        typeof rawPlan.active !== "boolean"
      ) {
        return Response.json({ detail: "Thông tin gói đăng ký không hợp lệ." }, { status: 400 });
      }
      const nextPlan: Plan = {
        id: rawPlan.id,
        name: rawPlan.name.trim(),
        price: rawPlan.price as number,
        tokens: rawPlan.tokens as number,
        active: rawPlan.active,
      };
      const nextPlans = plans.some(p => p.id === nextPlan.id)
        ? plans.map(p => (p.id === nextPlan.id ? nextPlan : p))
        : [...plans, nextPlan];

      // Lưu cấu hình gói vào app_metadata của admin hiện tại (và đồng bộ nếu có nhiều admin)
      const adminAuth = allAuthUsers.find(u => u.id === caller.id) ?? caller;
      const { error: updErr } = await supabaseAdmin.auth.admin.updateUserById(adminAuth.id, {
        app_metadata: {
          ...(adminAuth.app_metadata ?? {}),
          studio_plans: nextPlans,
        },
      });
      if (updErr) throw new Error(updErr.message);

      const updated = await loadAllStudioData(supabaseAdmin);
      const freshCaller = updated.allAuthUsers.find(u => u.id === caller.id) ?? caller;
      return Response.json(buildResponsePayload(freshCaller, updated), {
        headers: { "cache-control": "no-store" },
      });
    }

    const userId = typeof body.userId === "string" ? body.userId.trim() : "";
    const targetAuth = allAuthUsers.find(u => u.id === userId);
    if (!targetAuth) {
      return Response.json({ detail: "Không tìm thấy người dùng trên hệ thống." }, { status: 404 });
    }
    const current = resolveUserRecord(targetAuth, plans);
    const prevTxs = parseUserTransactions(targetAuth.app_metadata?.studio_tx, targetAuth.id);

    if (action === "change_plan") {
      const nextPlanId = typeof body.planId === "string" ? body.planId.trim() : "";
      const nextPlan = plans.find(p => p.id === nextPlanId);
      if (!nextPlan) {
        return Response.json({ detail: "Gói đăng ký không tồn tại." }, { status: 400 });
      }
      const delta = nextPlan.tokens - current.tokens;
      const reason =
        typeof body.reason === "string" && body.reason.trim()
          ? body.reason.trim()
          : `Admin đổi gói sang ${nextPlan.name}`;
      const nextTxs: Transaction[] =
        delta !== 0
          ? [
            {
              id: crypto.randomUUID(),
              userId: targetAuth.id,
              amount: delta,
              reason,
              createdAt: new Date().toISOString(),
            },
            ...prevTxs,
          ].slice(0, MAX_TX_PER_USER)
          : prevTxs;

      const { error: updErr } = await supabaseAdmin.auth.admin.updateUserById(targetAuth.id, {
        app_metadata: {
          ...(targetAuth.app_metadata ?? {}),
          studio: {
            planId: nextPlan.id,
            tokens: nextPlan.tokens,
            active: current.active,
            name: current.name,
          },
          studio_tx: compactTransactionsForJwt(nextTxs),
        },
      });
      if (updErr) throw new Error(updErr.message);
    } else if (action === "reset_tokens") {
      const plan = plans.find(p => p.id === current.planId) ?? plans[0];
      const targetTokens = plan?.tokens ?? WELCOME_TOKENS;
      const planName = plan?.name ?? "Free";
      const delta = targetTokens - current.tokens;
      const reason =
        typeof body.reason === "string" && body.reason.trim()
          ? body.reason.trim()
          : `Admin reset token theo gói ${planName}`;
      const nextTxs: Transaction[] =
        delta !== 0
          ? [
            {
              id: crypto.randomUUID(),
              userId: targetAuth.id,
              amount: delta,
              reason,
              createdAt: new Date().toISOString(),
            },
            ...prevTxs,
          ].slice(0, MAX_TX_PER_USER)
          : prevTxs;

      const { error: updErr } = await supabaseAdmin.auth.admin.updateUserById(targetAuth.id, {
        app_metadata: {
          ...(targetAuth.app_metadata ?? {}),
          studio: {
            planId: current.planId,
            tokens: targetTokens,
            active: current.active,
            name: current.name,
          },
          studio_tx: compactTransactionsForJwt(nextTxs),
        },
      });
      if (updErr) throw new Error(updErr.message);
    } else if (action === "adjust_tokens") {
      const amount = Number(body.amount);
      const reason = typeof body.reason === "string" ? body.reason.trim() : "";
      if (!Number.isSafeInteger(amount) || amount === 0 || !reason) {
        return Response.json({ detail: "Số token điều chỉnh và lý do không hợp lệ." }, { status: 400 });
      }
      const nextTokens = current.tokens + amount;
      if (nextTokens < 0 || !Number.isSafeInteger(nextTokens)) {
        return Response.json({ detail: "Số dư token sau điều chỉnh không thể âm." }, { status: 400 });
      }
      const nextTxs: Transaction[] = [
        {
          id: crypto.randomUUID(),
          userId: targetAuth.id,
          amount,
          reason,
          createdAt: new Date().toISOString(),
        },
        ...prevTxs,
      ].slice(0, MAX_TX_PER_USER);

      const { error: updErr } = await supabaseAdmin.auth.admin.updateUserById(targetAuth.id, {
        app_metadata: {
          ...(targetAuth.app_metadata ?? {}),
          studio: {
            planId: current.planId,
            tokens: nextTokens,
            active: current.active,
            name: current.name,
          },
          studio_tx: compactTransactionsForJwt(nextTxs),
        },
      });
      if (updErr) throw new Error(updErr.message);
    } else if (action === "update_user") {
      const nextName = typeof body.name === "string" && body.name.trim() ? body.name.trim() : current.name;
      const nextPlanId = typeof body.planId === "string" ? body.planId.trim() : current.planId;
      const nextPlan = plans.find(p => p.id === nextPlanId);
      if (!nextPlan) {
        return Response.json({ detail: "Gói đăng ký không tồn tại." }, { status: 400 });
      }
      const nextActive = typeof body.active === "boolean" ? body.active : current.active;
      const planChanged = nextPlan.id !== current.planId;
      const nextTokens = planChanged ? nextPlan.tokens : current.tokens;
      const delta = nextTokens - current.tokens;
      const nextTxs: Transaction[] =
        planChanged && delta !== 0
          ? [
            {
              id: crypto.randomUUID(),
              userId: targetAuth.id,
              amount: delta,
              reason: `Admin đổi gói sang ${nextPlan.name}`,
              createdAt: new Date().toISOString(),
            },
            ...prevTxs,
          ].slice(0, MAX_TX_PER_USER)
          : prevTxs;

      const { error: updErr } = await supabaseAdmin.auth.admin.updateUserById(targetAuth.id, {
        user_metadata: {
          ...(targetAuth.user_metadata ?? {}),
          name: nextName,
        },
        app_metadata: {
          ...(targetAuth.app_metadata ?? {}),
          studio: {
            planId: nextPlan.id,
            tokens: nextTokens,
            active: nextActive,
            name: nextName,
          },
          studio_tx: compactTransactionsForJwt(nextTxs),
        },
      });
      if (updErr) throw new Error(updErr.message);
    } else {
      return Response.json({ detail: `Hành động không hỗ trợ: ${action}` }, { status: 400 });
    }

    const updated = await loadAllStudioData(supabaseAdmin);
    const freshCaller = updated.allAuthUsers.find(u => u.id === caller.id) ?? caller;
    return Response.json(buildResponsePayload(freshCaller, updated), {
      headers: { "cache-control": "no-store" },
    });
  } catch (err) {
    return Response.json(
      { detail: err instanceof Error ? err.message : "Không cập nhật được dữ liệu quản trị." },
      { status: 500 },
    );
  }
}
