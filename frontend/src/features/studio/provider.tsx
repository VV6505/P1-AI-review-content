"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { initialStudio, STUDIO_KEY, type Plan, type StudioState, type Transaction, type User } from "./model";
import { LOCAL_STUDIO_KEY, persistLocalStudio, restoreLocalStudio, persistStudio, restoreStudio } from "./storage";
import { useAuth } from "@/features/auth/provider";
import { getP1AccessToken, recoverOrClearStaleP1Session } from "@/features/p1-local/auth";

export type StudioSyncAction =
  | { action: "change_plan"; userId: string; planId: string; reason?: string }
  | { action: "reset_tokens"; userId: string; reason?: string }
  | { action: "adjust_tokens"; userId: string; amount: number; reason: string }
  | { action: "update_user"; userId: string; name: string; email: string; planId: string; active: boolean }
  | { action: "update_plan"; plan: Plan }
  | { action: "consume_tokens"; amount: number; reason: string };

type RemoteStudioPayload = {
  role: "admin" | "creator";
  plans: Plan[];
  users: User[];
  transactions: Transaction[];
};

type Store = StudioState & {
  ready: boolean;
  error: boolean;
  serverSynced: boolean;
  commit: (update: (state: StudioState) => StudioState) => void;
  syncAction: (payload: StudioSyncAction) => Promise<void>;
  refreshFromServer: () => Promise<void>;
  resetStorage: () => void;
};

const Context = createContext<Store | null>(null);

async function fetchStudioSync(init?: RequestInit): Promise<Response | null> {
  const token = await getP1AccessToken();
  if (!token) return null;
  const run = (bearer: string) =>
    fetch("/api/studio/sync", {
      ...init,
      cache: "no-store",
      headers: {
        "content-type": "application/json",
        Authorization: `Bearer ${bearer}`,
        ...init?.headers,
      },
    });
  let res = await run(token);
  if (res.status === 401) {
    const fresh = await recoverOrClearStaleP1Session();
    if (!fresh) return res;
    res = await run(fresh);
  }
  return res;
}

export function StudioProvider({ children, localMode = false }: { children: ReactNode; localMode?: boolean }) {
  const { account } = useAuth();
  const storageKey = !account && localMode ? LOCAL_STUDIO_KEY : account && !["demo", "admin-demo"].includes(account.id) ? `${STUDIO_KEY}.${account.id}` : STUDIO_KEY;
  const [state, setState] = useState(initialStudio);
  const current = useRef(state);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState(false);
  const [serverSynced, setServerSynced] = useState(false);

  const applyRemoteSnapshot = useCallback(
    (remote: RemoteStudioPayload) => {
      if (!account) return;
      const base = current.current;
      let next: StudioState;
      if (remote.role === "creator") {
        const me = remote.users[0];
        if (!me) return;
        const mappedUser: User = { ...me, id: "demo" };
        const mappedTxs: Transaction[] = remote.transactions.map(tx => ({ ...tx, userId: "demo" }));
        next = {
          ...base,
          plans: remote.plans.length ? remote.plans : base.plans,
          users: [mappedUser],
          transactions: mappedTxs,
        };
        try {
          persistStudio(localStorage, account, { ...next, revision: base.revision + 1 });
          next = { ...next, revision: base.revision + 1 };
        } catch {
          // Bỏ qua conflict cục bộ; dữ liệu từ server luôn là nguồn chuẩn.
        }
      } else {
        next = {
          ...base,
          plans: remote.plans.length ? remote.plans : base.plans,
          users: remote.users,
          transactions: remote.transactions,
        };
      }
      current.current = next;
      setState(next);
      setError(false);
      setReady(true);
      setServerSynced(true);
    },
    [account],
  );

  const refreshFromServer = useCallback(async () => {
    if (!account) return;
    try {
      const res = await fetchStudioSync({ method: "GET" });
      if (!res || !res.ok) return;
      const data = (await res.json()) as RemoteStudioPayload;
      if (data && Array.isArray(data.plans) && Array.isArray(data.users)) {
        applyRemoteSnapshot(data);
      }
    } catch {
      // Giữ trạng thái local khi mất kết nối tạm thời
    }
  }, [account, applyRemoteSnapshot]);

  useEffect(() => {
    let alive = true;
    const restore = () => {
      if (!alive) return;
      try {
        if (!account && !localMode) return;
        const restored = account ? restoreStudio(localStorage, account) : restoreLocalStudio(localStorage);
        current.current = restored;
        setState(restored);
        setError(false);
        setReady(true);
      } catch {
        setError(true);
        setReady(false);
      }
    };
    queueMicrotask(() => {
      restore();
      if (alive) void refreshFromServer();
    });
    const sync = (event: StorageEvent) => {
      if ([storageKey, STUDIO_KEY, null].includes(event.key)) restore();
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") void refreshFromServer();
    };
    const onFocus = () => {
      void refreshFromServer();
    };
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refreshFromServer();
    }, 10_000);
    window.addEventListener("storage", sync);
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener("storage", sync);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [account, localMode, storageKey, refreshFromServer]);

  function commit(update: (state: StudioState) => StudioState) {
    if (!ready || (!account && !localMode)) throw new Error("storage");
    try {
      const next = { ...update(current.current), revision: current.current.revision + 1 };
      if (account) persistStudio(localStorage, account, next);
      else persistLocalStudio(localStorage, next);
      current.current = next;
      setState(next);
      setError(false);
    } catch {
      setError(true);
      throw new Error("storage");
    }
  }

  async function syncAction(payload: StudioSyncAction): Promise<void> {
    const res = await fetchStudioSync({
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (!res) throw new Error("Chưa đăng nhập.");
    const body = (await res.json().catch(() => ({}))) as Partial<RemoteStudioPayload> & { detail?: string };
    if (!res.ok) {
      throw new Error(body.detail || `Không lưu được thay đổi (${res.status}).`);
    }
    if (Array.isArray(body.plans) && Array.isArray(body.users)) {
      applyRemoteSnapshot(body as RemoteStudioPayload);
    }
  }

  function resetStorage() {
    try {
      if (!account && localMode) localStorage.removeItem(LOCAL_STUDIO_KEY);
      else {
        localStorage.removeItem(STUDIO_KEY);
        if (storageKey !== STUDIO_KEY) localStorage.removeItem(storageKey);
      }
      if (!account && !localMode) return;
      const restored = account ? restoreStudio(localStorage, account) : restoreLocalStudio(localStorage);
      current.current = restored;
      setState(restored);
      setError(false);
      setReady(true);
      void refreshFromServer();
    } catch {
      setError(true);
      setReady(false);
    }
  }

  return (
    <Context.Provider value={{ ...state, ready, error, serverSynced, commit, syncAction, refreshFromServer, resetStorage }}>
      {children}
    </Context.Provider>
  );
}

export function useStudio() {
  const context = useContext(Context);
  if (!context) throw new Error("StudioProvider required");
  return context;
}
