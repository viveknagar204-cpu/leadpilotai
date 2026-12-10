import { cn } from "@/lib/utils";
import { label } from "@/lib/types";

const TONE: Record<string, string> = {
  unverified: "bg-canvas text-muted ring-line",
  partially_verified: "bg-amber-soft text-amber ring-amber/30",
  business_verified: "bg-lagoon-soft text-lagoon-ink ring-lagoon/30",
  outdated: "bg-amber-soft text-amber ring-amber/30",
  invalid: "bg-rose-soft text-rose ring-rose/30",
};
export const VERIFY_COLOR: Record<string, string> = {
  unverified: "#B9C3CC", partially_verified: "#D9A441", business_verified: "#0F7F82", outdated: "#C98A4B", invalid: "#B4382E",
};

export function StatusBadge({ value }: { value: string }) {
  return (
    <span className={cn("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", TONE[value] ?? TONE.unverified)}>
      {label(value)}
    </span>
  );
}

const BAND: Record<string, string> = {
  hot: "bg-rose-soft text-rose ring-rose/30", warm: "bg-amber-soft text-amber ring-amber/30",
  cold: "bg-canvas text-ink ring-line", low_priority: "bg-canvas text-muted ring-line",
};
export function ScoreBadge({ score, band }: { score: number | null; band: string | null }) {
  if (score === null || !band) return <span className="text-xs text-muted">Not analysed</span>;
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium tabular-nums ring-1 ring-inset", BAND[band])}>
      {score}<span className="font-normal">{label(band)}</span>
    </span>
  );
}
