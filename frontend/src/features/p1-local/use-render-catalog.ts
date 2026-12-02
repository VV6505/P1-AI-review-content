"use client";

import { useEffect, useState } from "react";
import { api } from "./api";
import { TEMPLATE_CATALOG } from "./template-catalog";

export function useRenderCatalog(enabled = true) {
  const [supportedIds, setSupportedIds] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    void api<{ templates: { id: string }[] }>("templates").then(data => {
      if (!Array.isArray(data.templates)) throw new Error("Catalog backend không hợp lệ.");
      if (alive) { setSupportedIds(data.templates.map(item => item.id)); setReady(true); }
    }).catch(() => {
      if (alive) setError("Chưa tải được catalog render. Kiểm tra kết nối và khởi động lại API/runner P1 sau khi cập nhật.");
    });
    return () => { alive = false; };
  }, [enabled]);
  const templates = TEMPLATE_CATALOG.filter(item => supportedIds.includes(item.id));
  function unavailableReason(template: string) {
    if (error) return error;
    if (!ready) return "Đang kiểm tra các mẫu backend hỗ trợ. Hãy thử lại sau giây lát.";
    if (!supportedIds.includes(template)) return "Backend đang chạy chưa hỗ trợ mẫu này. Hãy cập nhật và khởi động lại API cùng runner.";
    return "";
  }
  return { templates, ready, error, unavailableReason };
}
