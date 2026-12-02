import { useEffect, useRef, useState } from "react";
import type { AutomationVideo } from "./video-tile";

export type AutoPhase = "product" | "crawl" | "pkb" | "script" | "render" | "done";
export const AUTO_PHASE_META: Record<AutoPhase, { range: readonly [number, number]; caption: string }> = {
  product: { range: [8, 16], caption: "Đang khởi tạo không gian dựng video…" },
  crawl: { range: [18, 44], caption: "Đang phân tích sản phẩm và hình ảnh thực tế…" },
  pkb: { range: [46, 56], caption: "Đang tổng hợp điểm nổi bật của sản phẩm…" },
  script: { range: [58, 74], caption: "Đang sáng tạo kịch bản và phối cảnh…" },
  render: { range: [76, 96], caption: "Đang tạo giọng đọc và kết xuất video MP4…" },
  done: { range: [100, 100], caption: "Video đã sẵn sàng." },
};

export function formatClock(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const mins = String(Math.floor(safe / 60)).padStart(2, "0");
  const secs = String(safe % 60).padStart(2, "0");
  return `${mins}:${secs}`;
}


export function useAutomationState() {
  const [autoRunning, setAutoRunning] = useState(false);
  const [autoPhase, setAutoPhase] = useState<AutoPhase>("product");
  const [autoElapsedSec, setAutoElapsedSec] = useState(0);
  const [autoMotionPaused, setAutoMotionPaused] = useState(false);
  const [autoSubmittedUrl, setAutoSubmittedUrl] = useState("");
  const [autoCompletedVideos, setAutoCompletedVideos] = useState<AutomationVideo[]>([]);
  const autoScrollRef = useRef<HTMLDivElement>(null);
  const autoRunStartedRef = useRef(false);

  useEffect(() => {
    const el = autoScrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [autoRunning, autoCompletedVideos.length]);

  useEffect(() => {
    if (!autoRunning) return;
    const timer = window.setInterval(() => {
      setAutoElapsedSec(prev => prev + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [autoRunning]);

  return { autoRunning, setAutoRunning, autoPhase, setAutoPhase, autoElapsedSec, setAutoElapsedSec, autoMotionPaused, setAutoMotionPaused, autoSubmittedUrl, setAutoSubmittedUrl, autoCompletedVideos, setAutoCompletedVideos, autoScrollRef, autoRunStartedRef };
}
