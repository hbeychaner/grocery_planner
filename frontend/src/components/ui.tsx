import type { ReactNode } from "react";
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
export function Chip({ on = false, onClick, children }: { on?: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={`shrink-0 h-11 px-4 rounded-full border text-[15px] font-medium whitespace-nowrap cursor-pointer ${
        on ? "border-indigo-600 bg-indigo-600 text-white" : "border-slate-300 bg-white text-slate-700"
      }`}
    >
      {children}
    </button>
  );
}

/** One line of chips that scrolls sideways, to the edges of the screen on a phone. */
export function ChipRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className="no-scrollbar -mx-4 px-4 py-1 flex gap-2 overflow-x-auto">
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
