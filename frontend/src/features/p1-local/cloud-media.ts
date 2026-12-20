"use client";
import { useContext, useEffect, useState } from "react";
import { getSupabase } from "@/lib/supabase/client";
import { CloudStudioContext } from "./workspace-storage";

type FileRef = { storage_bucket?: string; storage_path?: string };
type Manifest = FileRef & { qa?: { passed?: boolean }; assets?: FileRef[] };

// Use the signed-in user's RLS policies both for the job and for the private objects.
export function useCloudMedia(jobIds: string[], accountId?: string) {
  const cloud = useContext(CloudStudioContext);
  const ids = [...new Set(jobIds.filter(Boolean))].sort().join(",");
  const [state, setState] = useState<{urls: Record<string, string>; error: string}>({urls: {}, error: ""});
  useEffect(() => {
    const client = getSupabase();
    if (!cloud || !ids || !client || !accountId) return;
    let active = true;
    async function refresh() {
      if (!client) return;
      const urls: Record<string, string> = {};
      const { data, error } = await client.from("generation_jobs").select("id,result_manifest")
        .in("id", ids.split(",")).eq("status", "completed");
      if (error) throw error;
      const groups = new Map<string, Map<string, string[]>>();
      function add(ref: FileRef, bucket: string, route: string) {
        if (ref.storage_bucket !== bucket || !ref.storage_path?.startsWith(accountId + "/")) return;
        const files = groups.get(bucket) ?? new Map<string, string[]>();
        files.set(ref.storage_path, [...(files.get(ref.storage_path) ?? []), route]);
        groups.set(bucket, files);
      }
      for (const row of data ?? []) {
        const manifest = (row.result_manifest ?? {}) as Manifest;
        const root = `/api/p1/jobs/${row.id}`;
        if (manifest.qa?.passed) add(manifest, "rendered-videos", root + "/video");
        manifest.assets?.forEach((asset, index) => add(asset, "crawl-assets", `${root}/assets/${index}`));
      }
      for (const [bucket, files] of groups) {
        const result = await client.storage.from(bucket).createSignedUrls([...files.keys()], 900);
        if (result.error) throw result.error;
        for (const item of result.data) {
          if (item.error || !item.path || !item.signedUrl) throw new Error("Storage");
          for (const route of files.get(item.path) ?? []) urls[route] = item.signedUrl;
        }
      }
      if (active) setState({urls, error: ""});
    }
    const load = () => refresh().catch(() => {
      if (active) setState({urls: {}, error: "Không tải được liên kết xem video và tư liệu."});
    });
    void load();
    const timer = window.setInterval(load, 12 * 60_000);
    return () => { active = false; window.clearInterval(timer); };
  }, [cloud, ids, accountId]);
  return {cloud, ...state};
}
