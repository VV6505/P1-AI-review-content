"use client";
import { useWorkspaceStorage } from "@/features/p1-local/workspace-storage";

import { useAuth } from "@/features/auth/provider";
import { useEffect, useState } from "react";
import { CreatorStudio, type P1StartExtra, type StudioHandoff } from "@/features/studio/creator";
import type { Draft } from "@/features/studio/model";
import { usePreferences } from "@/features/studio/preferences";
import { LocalP1Flow } from "./flow";
import { P1_INTAKE_KEY, P1_PENDING_OPEN_KEY, P1_SESSION_KEY, P1_TITLE_EVENT } from "./sessions";

export { P1_INTAKE_KEY };
export const P1_NEW_EVENT = "reviewlab:p1-new";

export function LocalP1Entry({ handoff }: { handoff?: StudioHandoff }) {
  const { account } = useAuth();
  const workspaceStorage = useWorkspaceStorage(account?.id);
  const { workflowMode } = usePreferences();
  const [flow, setFlow] = useState(false);
  useEffect(() => {
    let alive = true;
    queueMicrotask(() => {
      if (!alive) return;
      try {
        const active = workspaceStorage.getItem(P1_SESSION_KEY);
        setFlow(!handoff?.url && !handoff?.template && Boolean(active && JSON.parse(active)?.productId));
      } catch {
        setFlow(false);
      }
    });
    const begin = () => setFlow(false);
    const open = () => setFlow(true);
    window.addEventListener(P1_NEW_EVENT, begin);
    window.addEventListener("reviewlab:p1-open", open);
    return () => { alive = false; window.removeEventListener(P1_NEW_EVENT, begin); window.removeEventListener("reviewlab:p1-open", open); };
  }, [handoff, workspaceStorage]);

  function start(draft: Draft, extra?: P1StartExtra) {
    workspaceStorage.removeItem(P1_SESSION_KEY);
    workspaceStorage.setItem(P1_INTAKE_KEY, JSON.stringify({
      url: draft.sourceUrl,
      template: draft.style,
      ratio: draft.ratio,
      resolution: draft.resolution,
      duration: draft.duration,
      voice: draft.voice,
      audioMode: extra?.audioMode,
      scriptLanguage: extra?.scriptLanguage,
      includeProductDemo: extra?.includeProductDemo,
      sfxSource: extra?.sfxSource,
      autoRun: workflowMode === "automation",
    }));
    workspaceStorage.removeItem(P1_PENDING_OPEN_KEY);
    window.dispatchEvent(new Event(P1_TITLE_EVENT));
    setFlow(true);
  }

  function handleReset() {
    workspaceStorage.removeItem(P1_INTAKE_KEY);
    window.dispatchEvent(new Event(P1_TITLE_EVENT));
    setFlow(false);
  }

  return flow ? <LocalP1Flow onReset={handleReset} /> : <CreatorStudio localP1Start={start} handoff={handoff} />;
}
