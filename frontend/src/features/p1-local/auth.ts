"use client";

import { getSupabase } from "@/lib/supabase/client";

let recoveryInFlight: Promise<string | null> | null = null;

export async function getP1AccessToken(): Promise<string | null> {
  try {
    const supabase = getSupabase();
    if (!supabase) return null;
    const { data } = await supabase.auth.getSession();
    return data.session?.access_token ?? null;
  } catch {
    return null;
  }
}

/**
 * Gọi khi BE trả 401 cho một request có Bearer token:
 * 1) Thử refreshSession() một lần (nếu access token chỉ hết hạn tự nhiên).
 * 2) Nếu session đã bị thu hồi (vd: 403 session_not_found), xóa sạch phiên cục bộ
 *    (`scope: "local"`) để UI tự chuyển sang trạng thái đăng nhập lại, tránh spam 401.
 */
export async function recoverOrClearStaleP1Session(): Promise<string | null> {
  if (recoveryInFlight) return recoveryInFlight;
  recoveryInFlight = (async () => {
    try {
      const supabase = getSupabase();
      if (!supabase) return null;
      const { data, error } = await supabase.auth.refreshSession();
      if (!error && data.session?.access_token) {
        const { data: userData } = await supabase.auth.getUser(data.session.access_token);
        if (userData.user) return data.session.access_token;
      }
      await supabase.auth.signOut({ scope: "local" }).catch(() => undefined);
      return null;
    } catch {
      return null;
    } finally {
      recoveryInFlight = null;
    }
  })();
  return recoveryInFlight;
}

export async function p1AuthHeaders(): Promise<Record<string, string>> {
  const token = await getP1AccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export function p1MediaUrl(path: string, accessToken?: string | null): string {
  if (!accessToken) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}access_token=${encodeURIComponent(accessToken)}`;
}
