import { useEffect, useMemo, useState } from "react";
import { Search, X } from "lucide-react";
import { STORE_NAMES, useLang, useMoney } from "../i18n";
import { Chip, ChipRow, ErrorNotice, Notice, PriceRow } from "./ui";

interface Sale {
  sale_type: string;
  price: string;
  original_price: string | null;
  unit_price: string | null;
  discount_percentage: number | null;
  ends_at: string | null;
}
interface Deal {
  category: string | null;
  product: {
    store: string;
    product_id: string;
    name: string;
    price: string;
    original_price: string | null;
    unit_type: string;
    unit_price: string | null;
    url: string | null;
  };
  best_sale: Sale;
}

type ExpiryMode = "regular" | "all" | "only";
type DealSort = "discount" | "unit" | "ending";

const PAGE = 60;
const CATEGORIES: Record<string, [en: string, cs: string]> = {
  alcohol: ["Alcohol", "Alkohol"],
  bakery: ["Bakery", "Pečivo"],
  baking: ["Baking", "Na pečení"],
  beverages: ["Drinks", "Nápoje"],
  dairy: ["Dairy", "Mléčné"],
  dairy_eggs: ["Eggs", "Vejce"],
  desserts: ["Desserts", "Dezerty"],
  fruits: ["Fruit", "Ovoce"],
  goods: ["Household", "Domácnost"],
  meat: ["Meat", "Maso"],
  milk_alternatives: ["Plant milk", "Rostlinná mléka"],
  pantry: ["Pantry", "Spíž"],
  seafood: ["Fish", "Ryby"],
  spices: ["Spices", "Koření"],
  vegetables: ["Vegetables", "Zelenina"],
};

const isNearExpiry = (deal: Deal) => deal.best_sale.sale_type.toLowerCase() === "expiration";
const plain = (text: string) =>
  text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .trim();

interface DealsUrlState {
  store: string | null;
  expiry: ExpiryMode;
  category: string | null;
  q: string;
  sort: DealSort;
}

function readDealsUrl(): DealsUrlState {
  const params = new URLSearchParams(window.location.search);
  const rawStore = params.get("store");
  const store = rawStore && rawStore in STORE_NAMES ? rawStore : null;
  const rawExpiry = params.get("expiry");
  const expiry: ExpiryMode = rawExpiry === "all" || rawExpiry === "only" ? rawExpiry : "regular";
  const category = params.get("category") || null;
  const q = params.get("q") || "";
  const rawSort = params.get("sort");
  const sort: DealSort = rawSort === "unit" || rawSort === "ending" ? rawSort : "discount";
  return { store, expiry, category, q, sort };
}

function writeDealsUrl(state: DealsUrlState, embedded: boolean) {
  const path = window.location.pathname;
  if (!embedded && path !== "/discounts") return;
  const params = new URLSearchParams();
  if (embedded) params.set("deals", "1");
  if (state.store) params.set("store", state.store);
  if (state.expiry !== "regular") params.set("expiry", state.expiry);
  if (state.category) params.set("category", state.category);
  if (state.q.trim()) params.set("dq", state.q.trim());
  if (state.sort !== "discount") params.set("sort", state.sort);
  const base = embedded ? "/" : "/discounts";
  const url = params.size ? `${base}?${params}` : base;
  window.history.replaceState({}, "", url);
}

export function DealsView({ embedded = false }: { embedded?: boolean }) {
  const { t } = useLang();
  const { unitName, date } = useMoney();
  const categoryName = (id: string) => (CATEGORIES[id] ? t(...CATEGORIES[id]) : id.replace(/_/g, " "));
  const [deals, setDeals] = useState<Deal[] | null>(null);
  const [error, setError] = useState("");
  const [initial] = useState(readDealsUrl);
  const [store, setStore] = useState<string | null>(initial.store);
  const [expiry, setExpiry] = useState<ExpiryMode>(initial.expiry);
  const [category, setCategory] = useState<string | null>(initial.category);
  const [searchText, setSearchText] = useState(initial.q);
  const [sortBy, setSortBy] = useState<DealSort>(initial.sort);
  const [visible, setVisible] = useState(PAGE);

  useEffect(() => {
    fetch("/api/v1/discounts?limit=5000")
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.json();
      })
      .then((d: { items: Deal[] }) => setDeals(d.items))
      .catch(() => setError(t("Deals could not be loaded. Try again later.", "Slevy se nepodařilo načíst. Zkuste to později.")));
  }, []);

  useEffect(() => {
    writeDealsUrl({ store, expiry, category, q: searchText, sort: sortBy }, embedded);
  }, [store, expiry, category, searchText, sortBy, embedded]);

  useEffect(() => {
    const onPop = () => {
      if (window.location.pathname !== "/discounts") return;
      const next = readDealsUrl();
      setStore(next.store);
      setExpiry(next.expiry);
      setCategory(next.category);
      setSearchText(next.q);
      setSortBy(next.sort);
      setVisible(PAGE);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const scoped = useMemo(() => {
    const needle = plain(searchText);
    return (deals ?? []).filter((d) => {
      if (store && d.product.store !== store) return false;
      const near = isNearExpiry(d);
      if (expiry === "regular" && near) return false;
      if (expiry === "only" && !near) return false;
      if (needle && !plain(d.product.name).includes(needle)) return false;
      return true;
    });
  }, [deals, store, expiry, searchText]);

  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    for (const d of scoped) if (d.category) counts.set(d.category, (counts.get(d.category) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [scoped]);

  const shown = useMemo(() => {
    const filtered = category ? scoped.filter((d) => d.category === category) : scoped;
    if (sortBy === "discount") {
      return [...filtered].sort(
        (a, b) => (b.best_sale.discount_percentage ?? 0) - (a.best_sale.discount_percentage ?? 0)
      );
    }
    if (sortBy === "unit") {
      return [...filtered].sort((a, b) => {
        const ua = a.best_sale.unit_price ? Number(a.best_sale.unit_price) : Number.POSITIVE_INFINITY;
        const ub = b.best_sale.unit_price ? Number(b.best_sale.unit_price) : Number.POSITIVE_INFINITY;
        return ua - ub;
      });
    }
    return [...filtered].sort((a, b) => {
      const ta = a.best_sale.ends_at ? Date.parse(a.best_sale.ends_at.replace(" ", "T")) : Number.POSITIVE_INFINITY;
      const tb = b.best_sale.ends_at ? Date.parse(b.best_sale.ends_at.replace(" ", "T")) : Number.POSITIVE_INFINITY;
      return ta - tb;
    });
  }, [scoped, category, sortBy]);

  const hasActiveFilters = Boolean(store || expiry !== "regular" || category || searchText.trim());

  function change(apply: () => void) {
    apply();
    setVisible(PAGE);
  }

  function clearAll() {
    setStore(null);
    setExpiry("regular");
    setCategory(null);
    setSearchText("");
    setVisible(PAGE);
  }

  function detail(deal: Deal): string {
    const { best_sale: sale } = deal;
    return [
      isNearExpiry(deal) && t("near expiry", "blízká expirace"),
      sale.sale_type.toLowerCase() === "multipack" && t("when buying several", "při koupi více kusů"),
      sale.ends_at && !isNearExpiry(deal) && `${t("until", "do")} ${date(sale.ends_at.replace(" ", "T"))}`,
    ]
      .filter(Boolean)
      .join(" · ");
  }

  return (
    <div className={embedded ? "pt-2" : "pt-6"}>
      {!embedded && (
        <div className="mb-3 flex items-baseline justify-between gap-3">
          <h1 className="text-[27px] leading-tight font-bold tracking-tight text-slate-900">{t("Deals", "Slevy")}</h1>
          {deals && (
            <span className="text-sm text-slate-500 tabular-nums">
              {shown.length.toLocaleString()} {t("deals", "slev")}
            </span>
          )}
        </div>
      )}

      {error && <ErrorNotice>{error}</ErrorNotice>}
      {!deals && !error && <Notice>{t("Loading deals…", "Načítám slevy…")}</Notice>}
      {deals && (
        <>
          {/* Search box */}
          <div className="relative mb-3">
            <Search aria-hidden className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="deals-search"
              name="q"
              type="text"
              value={searchText}
              onChange={(e) => change(() => setSearchText(e.target.value))}
              aria-label={t("Search deals", "Hledat ve slevách")}
              placeholder={t("Search deals (e.g. butter, coffee, chicken)…", "Hledat ve slevách (např. máslo, káva, kuře)…")}
              className="w-full h-11 pl-10 pr-10 rounded-xl border border-slate-300 bg-white text-base text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 outline-none"
            />
            {searchText && (
              <button
                type="button"
                onClick={() => change(() => setSearchText(""))}
                aria-label={t("Clear search", "Vymazat hledání")}
                className="w-9 h-9 absolute right-1 top-1/2 -translate-y-1/2 flex items-center justify-center text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          {/* Group 1: Store, Expiry mode, Sort */}
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <div
              role="group"
              aria-label={t("Store", "Obchod")}
              className="inline-flex rounded-xl border border-slate-200 bg-white p-0.5 text-sm"
            >
              <button
                type="button"
                aria-pressed={store === null}
                onClick={() => change(() => setStore(null))}
                className={`px-3 py-1 rounded-lg font-medium cursor-pointer ${
                  store === null ? "bg-indigo-600 text-white" : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {t("All", "Vše")}
              </button>
              {Object.entries(STORE_NAMES).map(([id, name]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={store === id}
                  onClick={() => change(() => setStore(store === id ? null : id))}
                  className={`px-3 py-1 rounded-lg font-medium cursor-pointer ${
                    store === id ? "bg-indigo-600 text-white" : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  {name}
                </button>
              ))}
            </div>

            <div
              role="group"
              aria-label={t("Expiry", "Expirace")}
              className="inline-flex rounded-xl border border-slate-200 bg-white p-0.5 text-sm"
            >
              {(
                [
                  ["regular", t("Standard", "Běžné")],
                  ["only", t("Near expiry", "Blízká expirace")],
                  ["all", t("All", "Všechny")],
                ] as const
              ).map(([mode, label]) => (
                <button
                  key={mode}
                  type="button"
                  aria-pressed={expiry === mode}
                  onClick={() => change(() => setExpiry(mode))}
                  className={`px-2.5 py-1 rounded-lg font-medium cursor-pointer ${
                    expiry === mode ? "bg-indigo-600 text-white" : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            <label className="ml-auto inline-flex items-center gap-1.5 text-sm text-slate-600">
              <span className="sr-only">{t("Sort by", "Řadit podle")}</span>
              <select
                id="deals-sort"
                name="sort"
                value={sortBy}
                onChange={(e) => change(() => setSortBy(e.target.value as DealSort))}
                className="h-9 px-2.5 rounded-xl border border-slate-300 bg-white text-sm text-slate-700 cursor-pointer"
              >
                <option value="discount">{t("Biggest % off", "Největší sleva")}</option>
                <option value="unit">{t("Lowest unit price", "Nejnižší jednotková")}</option>
                <option value="ending">{t("Ending soonest", "Brzy končí")}</option>
              </select>
            </label>
          </div>

          {/* Group 2: Categories with counts */}
          <ChipRow label={t("Categories", "Kategorie")}>
            {hasActiveFilters && (
              <button
                type="button"
                onClick={clearAll}
                className="shrink-0 h-10 sm:h-9 px-3 rounded-full border border-slate-300 bg-slate-100 text-[15px] sm:text-sm font-medium text-slate-700 hover:bg-slate-200 whitespace-nowrap cursor-pointer inline-flex items-center gap-1"
              >
                <X aria-hidden className="w-3.5 h-3.5" />
                {t("Reset", "Resetovat")}
              </button>
            )}
            {category && !categories.some(([name]) => name === category) && (
              <Chip key={category} on count={0} onClick={() => change(() => setCategory(null))}>
                {categoryName(category)}
              </Chip>
            )}
            {categories.map(([name, count]) => (
              <Chip
                key={name}
                on={category === name}
                count={count}
                onClick={() => change(() => setCategory(category === name ? null : name))}
              >
                {categoryName(name)}
              </Chip>
            ))}
          </ChipRow>

          {shown.length === 0 ? (
            <Notice>{t("No deals match these filters.", "Těmto filtrům neodpovídá žádná sleva.")}</Notice>
          ) : (
            <ol className="mt-2">
              {shown.slice(0, visible).map((deal) => {
                const { best_sale: sale, product } = deal;
                return (
                  <PriceRow
                    key={`${product.store}-${product.product_id}`}
                    row={{
                      name: product.name,
                      store: product.store,
                      detail: detail(deal),
                      price: Number(sale.price),
                      original: Number(sale.original_price ?? product.original_price) || null,
                      discountPct: sale.discount_percentage,
                      unitPrice: sale.unit_price ? Number(sale.unit_price) : null,
                      unit: unitName(product.unit_type),
                      url: product.url,
                    }}
                  />
                );
              })}
            </ol>
          )}
          {shown.length > visible && (
            <button
              type="button"
              onClick={() => setVisible(visible + PAGE)}
              className="w-full h-12 mt-3 rounded-xl border border-slate-300 bg-white text-base font-medium text-indigo-700 cursor-pointer"
            >
              {t("Show more", "Zobrazit další")}
            </button>
          )}
        </>
      )}
    </div>
  );
}
