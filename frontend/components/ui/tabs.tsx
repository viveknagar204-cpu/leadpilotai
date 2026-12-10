"use client";
import { cn } from "@/lib/utils";

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: readonly T[]; value: T; onChange: (t: T) => void }) {
  return (
    <div role="tablist" className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
      {tabs.map((t) => (
        <button key={t} role="tab" aria-selected={value === t} onClick={() => onChange(t)}
          className={cn("-mb-px whitespace-nowrap border-b-2 px-4 py-2 text-sm", value === t ? "border-lagoon font-medium text-ink" : "border-transparent text-muted hover:text-ink")}>{t}</button>
      ))}
    </div>
  );
}
