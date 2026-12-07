import type { CatalogLayer } from "@/types/catalog";
import { humanSize } from "@/types/catalog";

/**
 * Light-theme layer palette (R11 follow-up A).
 *
 * The site is light-only (`cross-page.spec.ts` pins that and offers no dark
 * toggle), so these are the palette's only values: each layer is a pale tint of
 * its own hue with dark ink from the same hue. Measured against the composited
 * card background: headings 8.38:1–13.98:1, muted body copy 5.85:1–6.07:1, and
 * the layer dot 4.55:1–6.51:1 (non-text 3:1). Each of those claims is asserted in
 * `app/tests/e2e/a11y-journeys.spec.ts` against the computed styles, the dot
 * included — so a palette edit that drops the dot below 3:1 fails the suite
 * rather than quietly contradicting this comment. The card border is decorative —
 * the link's accessible name is the heading inside it — so it is deliberately
 * a light hairline rather than a 3:1 boundary.
 */
const LAYER_COLOR_CLASSES: Record<
  string,
  { bg: string; border: string; text: string; dot: string }
> = {
  bronze: {
    bg: "bg-amber-50",
    border: "border-amber-300",
    text: "text-amber-900",
    dot: "bg-amber-700",
  },
  silver: {
    bg: "bg-slate-50",
    border: "border-slate-300",
    text: "text-slate-800",
    dot: "bg-slate-500",
  },
  gold: {
    bg: "bg-yellow-50",
    border: "border-yellow-300",
    text: "text-yellow-900",
    dot: "bg-yellow-700",
  },
  platinum: {
    bg: "bg-purple-50",
    border: "border-purple-300",
    text: "text-purple-900",
    dot: "bg-purple-700",
  },
};

interface LayerCardProps {
  layer: CatalogLayer;
  baseUrl: string;
}

export default function LayerCard({ layer, baseUrl }: LayerCardProps) {
  const colors = LAYER_COLOR_CLASSES[layer.id] || LAYER_COLOR_CLASSES.bronze;

  return (
    <a
      href={`${baseUrl}${layer.id}`}
      className={`block p-6 rounded-lg border ${colors.border} ${colors.bg} hover:ring-2 hover:ring-primary/50 transition-all`}
    >
      <div className="flex items-center gap-2 mb-3">
        <div className={`h-3 w-3 rounded-full ${colors.dot}`} />
        <h2 className={`text-lg font-bold ${colors.text}`}>{layer.label}</h2>
      </div>
      <p className="text-sm text-muted-foreground mb-4">{layer.description}</p>
      <div className="grid grid-cols-3 gap-4">
        <div>
          <div className="text-2xl font-bold text-foreground tabular-nums">
            {layer.dataset_count}
          </div>
          <div className="text-xs text-muted-foreground">datasets</div>
        </div>
        <div>
          <div className="text-2xl font-bold text-foreground tabular-nums">
            {layer.total_rows.toLocaleString()}
          </div>
          <div className="text-xs text-muted-foreground">total rows</div>
        </div>
        <div>
          <div className="text-2xl font-bold text-foreground tabular-nums">
            {humanSize(layer.total_size_bytes)}
          </div>
          <div className="text-xs text-muted-foreground">total size</div>
        </div>
      </div>
    </a>
  );
}
