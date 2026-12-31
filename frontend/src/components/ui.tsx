import { useEffect, useRef, useState, type ReactNode } from "react";
import { useMoney } from "../i18n";

export interface PricedRow {
  name: string;
  store?: string;
  detail: string;
  price: number;
  unitPrice?: number | null;
  unit: string;
  original?: number | null;
  discountPct?: number | null;
  url?: string | null;
}

const STORE_BADGE: Record<string, { label: string; cls: string }> = {
  rohlik: { label: "Rohlík", cls: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  kosik: { label: "Košík", cls: "bg-amber-50 text-amber-800 border-amber-200" },
};

export function StoreBadge({ store }: { store: string }) {
  const info = STORE_BADGE[store];
  if (!info) return null;
  return (
    <span className={`inline-flex items-center px-1.5 py-0.5 rounded-md border text-xs font-medium leading-none ${info.cls}`}>
      {info.label}
    </span>
  );
}

/** A tappable suggestion or filter. */
export function Chip({
  on = false,
  subtle = false,
  count,
  onClick,
  children,
}: {
  on?: boolean;
  subtle?: boolean;
  count?: number;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={`shrink-0 h-10 sm:h-9 px-3.5 rounded-full border text-[15px] sm:text-sm font-medium whitespace-nowrap cursor-pointer inline-flex items-center gap-1.5 transition-colors ${
        on
          ? "border-indigo-600 bg-indigo-600 text-white"
          : subtle
            ? "border-dashed border-slate-300 bg-slate-50 text-slate-500 hover:border-slate-400 hover:text-slate-700"
            : "border-slate-300 bg-white text-slate-700 hover:border-slate-400"
      }`}
    >
      <span>{children}</span>
      {count !== undefined && (
        <span className={`text-xs tabular-nums ${on ? "text-indigo-100" : "text-slate-400"}`}>{count}</span>
      )}
    </button>
  );
}

/** Connected, color-coded pill track for mutually exclusive filter options (pick one, or tap again to clear). */
export function SegmentedChipGroup({
  label,
  tone = "sky",
  items,
}: {
  label: string;
  tone?: "sky" | "violet";
  items: Array<{
    key: string;
    label: string;
    on: boolean;
    subtle?: boolean;
    count?: number;
    onClick: () => void;
  }>;
}) {
  const trackCls =
    tone === "sky"
      ? "border-sky-200 bg-sky-50/80"
      : "border-violet-200 bg-violet-50/80";
  const activeCls =
    tone === "sky"
      ? "bg-sky-600 text-white shadow-xs"
      : "bg-violet-600 text-white shadow-xs";
  const idleCls =
    tone === "sky"
      ? "text-sky-900/80 hover:bg-sky-100/80"
      : "text-violet-900/80 hover:bg-violet-100/80";
  const activeCountCls = tone === "sky" ? "text-sky-100" : "text-violet-100";
  const idleCountCls = tone === "sky" ? "text-sky-600/70" : "text-violet-600/70";

  return (
    <div
      role="group"
      aria-label={label}
      className={`shrink-0 inline-flex items-center rounded-full border p-0.5 gap-0.5 ${trackCls}`}
    >
      {items.map((item) => (
        <button
          key={item.key}
          type="button"
          aria-pressed={item.on}
          onClick={item.onClick}
          className={`h-9 sm:h-8 px-3 rounded-full text-[15px] sm:text-sm font-medium whitespace-nowrap cursor-pointer inline-flex items-center gap-1.5 transition-colors ${
            item.on
              ? activeCls
              : item.subtle
                ? "text-slate-400 hover:text-slate-600"
                : idleCls
          }`}
        >
          <span>{item.label}</span>
          {item.count !== undefined && (
            <span className={`text-xs tabular-nums ${item.on ? activeCountCls : idleCountCls}`}>
              {item.count}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

/** Horizontal scroll row on mobile with edge-fade affordance; wraps cleanly on desktop. */
export function ChipRow({ label, children }: { label: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [fadeStart, setFadeStart] = useState(false);
  const [fadeEnd, setFadeEnd] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const sync = () => {
      const maxScroll = el.scrollWidth - el.clientWidth;
      setFadeStart(el.scrollLeft > 4);
      setFadeEnd(maxScroll > 4 && el.scrollLeft < maxScroll - 4);
    };
    sync();
    el.addEventListener("scroll", sync, { passive: true });
    window.addEventListener("resize", sync);
    return () => {
      el.removeEventListener("scroll", sync);
      window.removeEventListener("resize", sync);
    };
  }, [children]);

  return (
    <div
      ref={ref}
      role="group"
      aria-label={label}
      data-fade-start={fadeStart ? "true" : undefined}
      data-fade-end={fadeEnd ? "true" : undefined}
      className="no-scrollbar chip-scroll-fade -mx-4 px-4 sm:mx-0 sm:px-0 py-1.5 flex sm:flex-wrap gap-2 overflow-x-auto sm:overflow-visible"
    >
      {children}
    </div>
  );
}

/** Price and price per unit carry the same weight, because pack sizes differ. */
export function PriceRow({ row }: { row: PricedRow }) {
  const { money } = useMoney();
  const hasOriginal = row.original != null && row.original > row.price;
  const computedPct =
    row.discountPct ??
    (hasOriginal && row.original ? Math.round(((row.original - row.price) / row.original) * 100) : null);
  const showBadge = computedPct != null && computedPct >= 5;

  const content = (
    <>
      <span className="flex-1 min-w-0">
        <span className="block text-base font-medium leading-snug text-slate-900">{row.name}</span>
        <span className="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-sm text-slate-500">
          {row.store && <StoreBadge store={row.store} />}
          {row.detail && <span>{row.detail}</span>}
          {hasOriginal && row.original != null && (
            <span className="text-slate-400">
              {row.detail ? "· " : ""}
              <s>{money(row.original)}</s>
            </span>
          )}
        </span>
      </span>
      <span className="shrink-0 text-right tabular-nums">
        <span className="flex items-center justify-end gap-1.5">
          {showBadge && (
            <span className="px-1.5 py-0.5 rounded-md bg-rose-100 text-rose-700 text-xs font-semibold leading-none">
              −{computedPct}%
            </span>
          )}
          <span className="text-base font-semibold text-slate-900">{money(row.price)}</span>
        </span>
        {row.unitPrice != null && (
          <span className="block text-sm font-medium text-slate-600">
            {money(row.unitPrice)}/{row.unit}
          </span>
        )}
      </span>
    </>
  );
  const cls = "flex items-center gap-4 min-h-16 py-3 hover:bg-slate-100/60 -mx-2 px-2 rounded-xl transition-colors";
  return (
    <li className="border-b border-slate-200 last:border-b-0">
      {row.url ? (
        <a href={row.url} target="_blank" rel="noopener noreferrer" className={cls}>
          {content}
        </a>
      ) : (
        <div className={cls}>{content}</div>
      )}
    </li>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return <p className="py-10 text-center text-base text-slate-500">{children}</p>;
}

export function ErrorNotice({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-base text-red-700">
      {children}
    </p>
  );
}
