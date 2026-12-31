import { useEffect, useRef, useState, type ReactNode } from "react";
import { useMoney } from "../i18n";

export interface PricedRow {
  name: string;
  detail: string;
  price: number;
  unitPrice?: number | null;
  unit: string;
  original?: number | null;
  url?: string | null;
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
  const content = (
    <>
      <span className="flex-1 min-w-0">
        <span className="block text-base font-medium leading-snug text-slate-900">{row.name}</span>
        <span className="block mt-0.5 text-sm text-slate-500">
          {row.detail}
          {row.original != null && row.original > row.price && (
            <>
              {" · "}
              <s>{money(row.original)}</s>
            </>
          )}
        </span>
      </span>
      <span className="shrink-0 text-right text-base font-semibold tabular-nums text-slate-900">
        <span className="block">{money(row.price)}</span>
        {row.unitPrice != null && (
          <span className="block">
            {money(row.unitPrice)}/{row.unit}
          </span>
        )}
      </span>
    </>
  );
  const cls = "flex items-center gap-4 min-h-16 py-3";
  return (
    <li className="border-b border-slate-200">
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
