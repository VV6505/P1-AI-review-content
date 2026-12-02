import { Check } from "lucide-react";

export type Stage = "intake" | "crawl" | "pkb" | "script" | "production" | "done";
const stages: Array<[Stage, string]> = [
  ["intake", "Sản phẩm"],
  ["crawl", "Thu thập"],
  ["pkb", "Thông tin"],
  ["script", "Kịch bản"],
  ["production", "Giao diện"],
  ["done", "Tải video"],
];

export function ManualStepper({ stage }: { stage: Stage }) {
  const stageIndex = stages.findIndex(([key]) => key === stage);
  return <nav className="local-p1-stepper-nav" aria-label="Tiến trình tạo video">
      <ol className="local-p1-steps">
        {stages.map(([key, label], index) => {
          const isDone = index < stageIndex;
          const isActive = index === stageIndex;
          return <li key={key} className={isDone ? "done" : isActive ? "active" : ""} aria-current={isActive ? "step" : undefined}>
            <span aria-hidden="true">{isDone ? <Check size={12} strokeWidth={2.7} /> : index + 1}</span>
            <small>{label}</small>
          </li>;
        })}
      </ol>
    </nav>;
}
