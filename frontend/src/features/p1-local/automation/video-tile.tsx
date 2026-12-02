import { Download, SlidersHorizontal } from "lucide-react";
import { p1MediaUrl } from "../auth";

export type AutomationVideo = { jobId: string; templateName: string; ratio: string; resolution: string; duration: string };

export function AutomationVideoTile({ item, accessToken, resolveMedia, onEdit }: { item: AutomationVideo; accessToken: string | null; resolveMedia?: (path: string) => string | undefined; onEdit: () => void }) {
  const resolve = resolveMedia ?? ((path: string) => p1MediaUrl(path, accessToken));
  const vertical = item.ratio === "9:16";
  const videoUrl = resolve(`/api/p1/jobs/${item.jobId}/video`);
  return <article className="local-p1-auto-tile">
    <div className={`local-p1-auto-frame ${vertical ? "is-vertical" : "is-landscape"}`}>
      <video className="local-p1-auto-video" controls playsInline preload="metadata" src={videoUrl} />
    </div>
    <div className="local-p1-auto-tile-meta">
      <span className="local-p1-auto-tile-caption">{item.templateName} · {item.ratio} · {item.duration}s</span>
      <div className="local-p1-auto-tile-links">
        <a href={resolveMedia && videoUrl ? videoUrl + "&download=" + encodeURIComponent(`reviewlab-p1-${item.jobId}.mp4`) : videoUrl} download={`reviewlab-p1-${item.jobId}.mp4`} title="Tải video MP4">
          <Download size={12} aria-hidden="true" />
          Tải
        </a>
        <button type="button" onClick={onEdit} title="Mở chế độ thủ công">
          <SlidersHorizontal size={12} aria-hidden="true" />
          Chỉnh
        </button>
      </div>
    </div>
  </article>;
}
