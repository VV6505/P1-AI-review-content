"use client";
import { createContext, useContext, useMemo } from "react";

export const CloudStudioContext = createContext(false);

export function useWorkspaceStorage(accountId?: string) {
  const cloud = useContext(CloudStudioContext);
  return useMemo(() => {
    const keyFor = (key: string) => {
      if (!cloud) return key;
      if (!accountId) throw new Error("Vui lòng đăng nhập để mở dự án.");
      return `p1.cloud.${accountId}.${key}`;
    };
    return {
      getItem: (key: string) => window.localStorage.getItem(keyFor(key)),
      setItem: (key: string, value: string) => window.localStorage.setItem(keyFor(key), value),
      removeItem: (key: string) => window.localStorage.removeItem(keyFor(key)),
    };
  }, [accountId, cloud]);
}
