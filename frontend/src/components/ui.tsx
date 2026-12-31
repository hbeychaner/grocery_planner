import { useEffect, useRef, useState, type ReactNode } from "react";
import { Check, Croissant, Flag, ShoppingBasket, Store } from "lucide-react";
import { useLang, useMoney } from "../i18n";

export interface PropertyTag {
  key: string;
  label: string;
  isForm?: boolean;
}

export interface PricedRow {
  name: string;
  brand?: string | null;
  store?: string;
  storeLabel?: string;
  isKupi?: boolean;
  detail?: string;
  quantity?: string | null;
  price: number;
  unitPrice?: number | null;
  unit: string;
  original?: number | null;
  discountPct?: number | null;
  imageUrl?: string | null;
  tags?: PropertyTag[];
  savedPerUnit?: number | null;
  savingsRatio?: number | null;
  url?: string | null;
  onReport?: () => Promise<void> | void;
  reported?: boolean;
}

const STORE_META: Record<string, { label: string; cls: string; iconBg: string }> = {
  rohlik: {
    label: "Rohlík",
    cls: "bg-emerald-50 text-emerald-800 border-emerald-200",
    iconBg: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  kosik: {
    label: "Košík",
    cls: "bg-amber-50 text-amber-800 border-amber-200",
    iconBg: "bg-amber-50 text-amber-700 border-amber-200",
  },
};

export function StoreIcon({ store, className = "w-3.5 h-3.5" }: { store?: string; className?: string }) {
  if (store === "rohlik") return <Croissant aria-hidden className={className} />;
  if (store === "kosik") return <ShoppingBasket aria-hidden className={className} />;
  return <Store aria-hidden className={className} />;
}

export function StoreBadge({ store, label, isKupi }: { store?: string; label?: string; isKupi?: boolean }) {
  if (!store && !label) return null;
  const known = store ? STORE_META[store] : undefined;
  const cls = known?.cls ?? "bg-sky-50 text-sky-800 border-sky-200";
  const text = label || known?.label || store || "";
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border text-xs font-medium leading-none ${cls}`}>
      <StoreIcon store={store} className="w-3 h-3 shrink-0" />
      <span>{text}</span>
      {isKupi && <span className="text-[10px] font-semibold uppercase tracking-wide opacity-80">· Sale</span>}
    </span>
  );
}

function splitBrand(name: string, brand?: string | null): { brandPart: string | null; titlePart: string } {
  const cleanBrand = brand?.trim();
  if (!cleanBrand) return { brandPart: null, titlePart: name };
  const norm = (s: string) => s.toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "");
  const normName = norm(name);
  const normBrand = norm(cleanBrand);
  if (normName.startsWith(normBrand)) {
    const rest = name.slice(cleanBrand.length).replace(/^[\s\-–:,]+/, "").trim();
    if (rest) return { brandPart: name.slice(0, cleanBrand.length).trim(), titlePart: rest };
  }
  return { brandPart: cleanBrand, titlePart: name };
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

/** Product row with Open Food Facts thumbnail, color-coded brand, quantity column, property chips, savings bar, and report action. */
export function PriceRow({ row }: { row: PricedRow }) {
  const { t } = useLang();
  const { money } = useMoney();
  const [imgFailed, setImgFailed] = useState(false);
  const [reporting, setReporting] = useState(false);

  const hasOriginal = row.original != null && row.original > row.price;
  const computedPct =
    row.discountPct ??
    (hasOriginal && row.original ? Math.round(((row.original - row.price) / row.original) * 100) : null);
  const showBadge = computedPct != null && computedPct >= 5;
  const { brandPart, titlePart } = splitBrand(row.name, row.brand);
  const fallbackBg = (row.store && STORE_META[row.store]?.iconBg) || "bg-sky-50 text-sky-700 border-sky-200";
  const showSavingsBar = row.savedPerUnit != null && row.savingsRatio != null;

  async function handleReport(e: React.MouseEvent) {
    e.preventDefault();
    e.stopPropagation();
    if (!row.onReport || reporting || row.reported) return;
    setReporting(true);
    try {
      await row.onReport();
    } finally {
      setReporting(false);
    }
  }

  const inner = (
    <>
      {/* Open Food Facts thumbnail or generic store icon fallback */}
      <div
        className={`w-11 h-11 shrink-0 rounded-xl border flex items-center justify-center overflow-hidden ${
          row.imageUrl && !imgFailed ? "bg-white border-slate-200 p-0.5" : fallbackBg
        }`}
      >
        {row.imageUrl && !imgFailed ? (
          <img
            src={row.imageUrl}
            alt=""
            loading="lazy"
            onError={() => setImgFailed(true)}
            className="w-full h-full object-contain"
          />
        ) : (
          <StoreIcon store={row.store} className="w-5 h-5" />
        )}
      </div>

      {/* Color-coded brand + product title + store badge + property chips */}
      <div className="flex-1 min-w-0">
        <div className="text-[15px] sm:text-base leading-snug">
          {brandPart && (
            <span className="font-semibold text-indigo-700 mr-1.5">{brandPart}</span>
          )}
          <span className="font-medium text-slate-900">{titlePart}</span>
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
          <StoreBadge store={row.store} label={row.storeLabel} isKupi={row.isKupi} />
          {row.tags &&
            row.tags.map((tag) => (
              <span
                key={tag.key}
                className={`px-1.5 py-0.5 rounded-full border text-[11px] leading-none font-medium ${
                  tag.key === "bio"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                    : tag.isForm
                      ? "border-sky-200 bg-sky-50 text-sky-700"
                      : "border-slate-200 bg-slate-50 text-slate-600"
                }`}
              >
                {tag.label}
              </span>
            ))}
          {row.detail && <span>{row.detail}</span>}
          {hasOriginal && row.original != null && (
            <span className="text-slate-400">
              <s>{money(row.original)}</s>
            </span>
          )}
        </div>
      </div>

      {/* Dedicated Quantity column */}
      {row.quantity !== undefined && (
        <div className="w-16 sm:w-20 shrink-0 text-right text-xs sm:text-sm font-medium text-slate-700 tabular-nums">
          {row.quantity || "—"}
        </div>
      )}

      {/* Price & unit price column */}
      <div className="w-24 sm:w-28 shrink-0 text-right tabular-nums">
        <div className="flex items-center justify-end gap-1">
          {showBadge && (
            <span className="px-1.5 py-0.5 rounded-md bg-rose-100 text-rose-700 text-[11px] font-semibold leading-none">
              −{computedPct}%
            </span>
          )}
          <span className="text-sm sm:text-base font-semibold text-slate-900">{money(row.price)}</span>
        </div>
        {row.unitPrice != null && (
          <div className="text-xs sm:text-sm font-medium text-slate-600">
            {money(row.unitPrice)}/{row.unit}
          </div>
        )}
      </div>

      {/* Side relative savings bar: max(x - y) across distribution */}
      {showSavingsBar && (
        <div
          className="hidden md:flex flex-col justify-center w-24 shrink-0 pl-2 border-l border-slate-100"
          title={t("Savings per unit vs. highest price in results", "Úspora za jednotku oproti nejvyšší ceně")}
        >
          <span className="text-[11px] font-semibold tabular-nums text-emerald-700 text-right leading-tight">
            {row.savedPerUnit && row.savedPerUnit >= 0.05
              ? `−${row.savedPerUnit.toFixed(0)} Kč/${row.unit}`
              : t("Highest", "Nejvyšší")}
          </span>
          <div className="mt-1 h-1.5 w-full rounded-full bg-slate-100 overflow-hidden">
            <div
              className="h-full rounded-full bg-emerald-500 transition-all"
              style={{ width: `${Math.max(4, Math.min(100, Math.round((row.savingsRatio ?? 0) * 100)))}%` }}
            />
          </div>
        </div>
      )}
    </>
  );

  return (
    <li className="border-b border-slate-200 last:border-b-0 flex items-center gap-1">
      {row.url ? (
        <a
          href={row.url}
          target="_blank"
          rel="noopener noreferrer"
          className="flex-1 min-w-0 flex items-center gap-3 min-h-16 py-3 hover:bg-slate-100/70 -mx-2 px-2 rounded-xl transition-colors"
        >
          {inner}
        </a>
      ) : (
        <div className="flex-1 min-w-0 flex items-center gap-3 min-h-16 py-3">{inner}</div>
      )}
      {row.onReport && (
        <button
          type="button"
          onClick={handleReport}
          disabled={reporting || row.reported}
          aria-label={
            row.reported
              ? t("Reported incorrect classification", "Nahlášeno jako chybná klasifikace")
              : t("Report incorrect classification", "Nahlásit chybnou klasifikaci")
          }
          title={
            row.reported
              ? t("Reported for review", "Nahlášeno ke kontrole")
              : t("Report incorrect classification", "Nahlásit chybnou klasifikaci")
          }
          className={`shrink-0 w-8 h-8 rounded-lg flex items-center justify-center transition-colors cursor-pointer ${
            row.reported
              ? "text-emerald-600 bg-emerald-50"
              : "text-slate-400 hover:text-rose-600 hover:bg-rose-50"
          }`}
        >
          {row.reported ? <Check className="w-4 h-4" /> : <Flag className="w-3.5 h-3.5" />}
        </button>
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
