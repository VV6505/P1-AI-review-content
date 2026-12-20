import type { Ref } from "react";
import { p1MediaUrl } from "../auth";
import type { P1Session } from "../sessions";

type Json = Record<string, unknown>;
function text(value: unknown, fallback = ""): string { return typeof value === "string" ? value : fallback; }
function warnings(value: unknown): string[] { return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : []; }

type Props = {
  qa: Json; manifest: Json; session: P1Session; accessToken: string | null; resolveMedia?: (path: string) => string | undefined; busy: boolean;
  stepHeadingRef: Ref<HTMLHeadingElement>; retryProduction: () => void; returnToScript: () => Promise<void>; restartDiscovery: () => Promise<void>;
};

export function ManualVideoResult({ qa, manifest, session, accessToken, resolveMedia, busy, stepHeadingRef, retryProduction, returnToScript, restartDiscovery }: Props) {
  const resolve = resolveMedia ?? ((path: string) => p1MediaUrl(path, accessToken));
  const videoUrl = resolve(`/api/p1/jobs/${session.videoJobId}/video`);
  const instrumentalOnly = manifest.template === "music-mv" && manifest.audio_source === "local_fallback";
  return <section className="local-p1-card">
      <div className="local-p1-card-title">
        <span aria-hidden="true">6</span>
        <div>
          <h2 ref={stepHeadingRef} tabIndex={-1}>{instrumentalOnly ? "Video chỉ có nhạc nền — chưa có bài hát AI" : qa.passed ? "Video đã sẵn sàng!" : "Video cần chỉnh lại trước khi tải"}</h2>
          <p>{qa.passed ? "Bạn có thể xem thử ngay bên dưới, tải MP4 hoặc đổi sang mẫu giao diện khác." : "Kiểm tra cảnh báo bên dưới rồi đổi cấu hình hoặc sửa kịch bản."}</p>
        </div>
      </div>

      <div className={`local-p1-qa ${qa.passed ? "pass" : "fail"}`}>
        <strong>{instrumentalOnly ? "Chưa đáp ứng yêu cầu có giọng hát. Chọn nhạc upload hoặc kiểm tra ElevenLabs Music." : qa.passed ? "✓ Đạt chất lượng — sẵn sàng tải về" : "Chưa đạt kiểm tra đầu ra"}</strong>
        <span>{text(manifest.resolution)} · {text(manifest.ratio)} · {String(manifest.duration_s ?? "—")}s · H.264/AAC</span>
        {warnings(qa.warnings).map((warning, index) => <p key={index}>{warning}</p>)}
      </div>

      {qa.passed ? (
        <div className="local-p1-video">
          <video controls playsInline preload="metadata" src={videoUrl} />
          <div className="local-p1-actions">
            <a className="primary-button" href={resolveMedia && videoUrl ? videoUrl + "&download=" + encodeURIComponent(`reviewlab-p1-${session.videoJobId}.mp4`) : videoUrl} download={`reviewlab-p1-${session.videoJobId}.mp4`}>Tải video MP4</a>
            <button type="button" className="secondary-button" onClick={retryProduction}>Đổi giao diện & dựng lại</button>
            <button type="button" className="secondary-button" onClick={() => void returnToScript()}>Sửa kịch bản</button>
          </div>
        </div>
      ) : (
        <div className="local-p1-actions">
          <button type="button" className="secondary-button" onClick={retryProduction}>Đổi giao diện & dựng lại</button>
          <button type="button" className="primary-button" onClick={() => void returnToScript()}>Sửa kịch bản</button>
        </div>
      )}

      <details className="local-p1-disclosure">
        <summary>Thông tin kỹ thuật & tùy chọn khác</summary>
        <div className="local-p1-tech-grid">
          <code>Product: {session.productId}</code>
          <code>PKB: v{session.pkbVersion}</code>
          <code>Script: #{session.scriptRevision}</code>
          <code>Job: {session.videoJobId}</code>
          <code>Render: {String(manifest.render_seconds ?? "—")}s</code>
        </div>
        <div className="local-p1-actions">
          <button type="button" className="secondary-button" onClick={restartDiscovery} disabled={busy}>Quét lại dữ liệu website</button>
        </div>
      </details>
    </section>;
}
