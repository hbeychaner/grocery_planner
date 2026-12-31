import { Fragment, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Search, Tag, X } from "lucide-react";
import { STORE_NAMES, useLang, useMoney } from "../i18n";
import { DealsView } from "./DealsView";
import { Chip, ChipRow, ErrorNotice, Notice, PriceRow, SegmentedChipGroup, type PropertyTag } from "./ui";

interface Suggestion {
  en: string;
  cs: string;
  words: string[];
  tracked: boolean;
}
interface Facet {
  label: string;
  name_en: string;
  name_cs: string;
  count: number;
  active: boolean;
  is_form: boolean;
}
interface ListedProduct {
  store: string;
  product_id: string;
  name: string;
  brand: string | null;
  price: string;
  original_price: string | null;
  is_on_sale: boolean;
  discount_percentage: number | null;
  sale_type: string | null;
  unit: string;
  unit_price: string | null;
  pack: string | null;
  labels: string[];
  image_url: string | null;
  url: string | null;
  section: string | null;
  secondary: boolean;
}
interface ListedKupiDeal {
  store: string;
  product_name: string;
  price: string;
  unit: string;
  unit_price: string | null;
  pack: string | null;
  url: string;
}
interface ProductList {
  query: string;
  verified: boolean;
  filters: string[];
  facets: Facet[];
  label_names: Record<string, { en: string; cs: string }>;
  kinds: Suggestion[];
  related: Suggestion[];
  total: number;
  products: ListedProduct[];
  kupi_deals: ListedKupiDeal[];
  prices_updated_at: string | null;
}

type SortKey = "unit" | "price" | "quantity_asc" | "quantity_desc" | "discount";
type StoreFilterKey = "all" | "rohlik" | "kosik" | "kupi";

interface UnifiedItem {
  key: string;
  isKupi: boolean;
  store: string;
  storeLabel?: string;
  productId?: string;
  name: string;
  brand: string | null;
  price: number;
  originalPrice: number | null;
  isOnSale: boolean;
  discountPct: number | null;
  unit: string;
  unitPrice: number | null;
  pack: number | null;
  labels: string[];
  imageUrl: string | null;
  url: string | null;
  section: string | null;
  secondary: boolean;
}

const PAGE = 40;
const EVERYTHING = 2000;
const COMMON = ["butter", "whole milk", "eggs", "bananas", "white yogurt", "chicken breast", "cheese", "ground coffee"];
const RECENT_KEY = "gp_recent";
const MAX_RECENT = 6;
const EXCLUSIVE_GROUPS: ReadonlyArray<{ id: string; en: string; cs: string; labels: ReadonlySet<string> }> = [
  { id: "fat", en: "Fat content", cs: "Obsah tuku", labels: new Set(["whole", "semi_skimmed", "skimmed"]) },
  { id: "flour", en: "Flour type", cs: "Typ mouky", labels: new Set(["fine", "semi_coarse", "coarse"]) },
  { id: "eggs", en: "Farming", cs: "Chov", labels: new Set(["free_range", "barn"]) },
  { id: "salt", en: "Salting", cs: "Solení", labels: new Set(["salted", "unsalted"]) },
];

const plain = (text: string) =>
  text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .trim();

function readRecent(): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]");
    return Array.isArray(saved) ? saved.filter((s): s is string => typeof s === "string") : [];
  } catch {
    return [];
  }
}

function readAddress(): { query: string; filters: string[] | null; dealsOnly: boolean } {
  const params = new URLSearchParams(window.location.search);
  const filters = params.get("filters");
  return {
    query: params.get("q") ?? "",
    filters: filters === null ? null : filters.split(",").filter(Boolean),
    dealsOnly: params.get("deals") === "1",
  };
}

export function SearchView() {
  const { lang, t } = useLang();
  const { money, unitName, pack, date } = useMoney();
  const [address, setAddress] = useState(readAddress);
  const [text, setText] = useState(address.query);
  const [typing, setTyping] = useState(false);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [recent, setRecent] = useState(readRecent);
  const [list, setList] = useState<ProductList | null>(null);
  const [limit, setLimit] = useState(PAGE);
  const [storeFilter, setStoreFilter] = useState<StoreFilterKey>("all");
  const [sortBy, setSortBy] = useState<SortKey>("unit");
  const [reportedKeys, setReportedKeys] = useState<Set<string>>(() => new Set());
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetch("/api/v1/compare/suggestions")
      .then((r) => (r.ok ? r.json() : []))
      .then(setSuggestions)
      .catch(() => {});
  }, []);

  useEffect(() => {
    const onBack = () => {
      if (window.location.pathname !== "/") return;
      const next = readAddress();
      setAddress(next);
      setText(next.query);
      setTyping(false);
      setLimit(PAGE);
    };
    window.addEventListener("popstate", onBack);
    return () => window.removeEventListener("popstate", onBack);
  }, []);

  useEffect(() => {
    if (!address.query) {
      setList(null);
      setError("");
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    const params = new URLSearchParams({ q: address.query, limit: String(limit) });
    if (address.filters !== null) params.set("filters", address.filters.join(","));
    setLoading(true);
    setError("");
    fetch(`/api/v1/compare/list?${params}`, { signal: controller.signal })
      .then(async (r) => {
        if (!r.ok) throw new Error(String(r.status));
        setList(await r.json());
        setLoading(false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setError(
          t(
            "Prices could not be loaded. Check your connection and try again.",
            "Ceny se nepodařilo načíst. Zkontrolujte připojení a zkuste to znovu."
          )
        );
        setLoading(false);
      });
    return () => controller.abort();
  }, [address.query, address.filters, limit]);

  function go(query: string, filters: string[] | null, dealsOnly = address.dealsOnly, replace = false) {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (filters !== null) params.set("filters", filters.join(","));
    if (dealsOnly) params.set("deals", "1");
    const url = params.size ? `/?${params}` : "/";
    if (replace) window.history.replaceState({}, "", url);
    else window.history.pushState({}, "", url);
    setAddress({ query, filters, dealsOnly });
    setLimit(PAGE);
  }

  function search(term: string) {
    const query = term.trim();
    if (!query) return;
    const next = [query, ...recent.filter((r) => plain(r) !== plain(query))].slice(0, MAX_RECENT);
    setRecent(next);
    try {
      localStorage.setItem(RECENT_KEY, JSON.stringify(next));
    } catch {
      // ignore storage errors
    }
    setText(query);
    setTyping(false);
    input.current?.blur();
    if (query !== address.query || address.filters) setList(null);
    go(query, null, address.dealsOnly);
    window.scrollTo({ top: 0 });
  }

  function clear() {
    setText("");
    setTyping(false);
    go("", null, address.dealsOnly);
    input.current?.focus();
  }

  function toggleDealsMode() {
    const nextDeals = !address.dealsOnly;
    setTyping(false);
    go(address.query, address.filters, nextDeals, true);
  }

  function toggle(facet: Facet) {
    if (!list) return;
    const forms = new Set(list.facets.filter((f) => f.is_form).map((f) => f.label));
    if (facet.active) {
      const kept = list.filters.filter((f) => f !== facet.label);
      const next = kept.length === 0 && !facet.is_form ? null : kept;
      go(address.query, next, address.dealsOnly, true);
      return;
    }
    if (facet.count === 0) {
      const keptForms = facet.is_form ? [] : list.filters.filter((f) => forms.has(f));
      go(address.query, [...keptForms, facet.label], address.dealsOnly, true);
      return;
    }
    const exclusive = facet.is_form
      ? forms
      : EXCLUSIVE_GROUPS.find((g) => g.labels.has(facet.label))?.labels;
    const kept = list.filters.filter((f) => f !== facet.label && !(exclusive && exclusive.has(f)));
    go(address.query, [...kept, facet.label], address.dealsOnly, true);
  }

  function clearFilters() {
    if (!list) return;
    const hasActiveForm = list.facets.some((f) => f.is_form && f.active);
    go(address.query, hasActiveForm ? [] : null, address.dealsOnly, true);
  }

  async function reportIncorrect(store: string, productId: string) {
    const key = `${store}-${productId}`;
    const resp = await fetch("/api/v1/compare/report", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ store, product_id: productId, query: address.query }),
    });
    if (resp.ok) {
      setReportedKeys((prev) => new Set(prev).add(key));
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    search(text);
  }

  const nameOf = (s: Suggestion) => (lang === "cs" ? s.cs : s.en);
  const matches = useMemo(() => {
    const typed = plain(text);
    if (!typed) return [];
    const rank = (s: Suggestion) => {
      if (s.words.some((w) => w.startsWith(typed))) return s.tracked ? 0 : 1;
      return s.words.some((w) => w.includes(` ${typed}`)) ? 2 : 3;
    };
    return suggestions
      .map((s) => ({ s, rank: rank(s) }))
      .filter((m) => m.rank < 3)
      .sort((a, b) => a.rank - b.rank || a.s.en.length - b.s.en.length)
      .slice(0, 10)
      .map((m) => m.s);
  }, [suggestions, text]);
  const common = COMMON.map((en) => suggestions.find((s) => s.en === en)).filter((s): s is Suggestion => !!s);

  const showResults = address.query !== "" && !typing;
  const showBrowseDeals = !showResults && !text && address.dealsOnly;
  const facets = list?.facets ?? [];
  const formLabelSet = useMemo(() => new Set(facets.filter((f) => f.is_form).map((f) => f.label)), [facets]);

  const sectionName = (label: string) => {
    const facet = facets.find((f) => f.label === label);
    return facet ? t(facet.name_en, facet.name_cs) : label;
  };

  const groupedFacets = useMemo(() => {
    const formFacets = facets.filter((f) => f.is_form);
    const used = new Set<string>();
    const exclusiveGroups: Array<{ id: string; label: string; tone: "sky" | "violet"; facets: Facet[] }> = [];

    if (formFacets.length >= 2) {
      exclusiveGroups.push({ id: "form", label: t("Form", "Forma"), tone: "sky", facets: formFacets });
      for (const f of formFacets) used.add(f.label);
    }

    for (const grp of EXCLUSIVE_GROUPS) {
      const members = facets.filter((f) => !used.has(f.label) && grp.labels.has(f.label));
      if (members.length >= 2) {
        exclusiveGroups.push({ id: grp.id, label: t(grp.en, grp.cs), tone: "violet", facets: members });
        for (const f of members) used.add(f.label);
      }
    }

    const standalone = facets
      .filter((f) => !used.has(f.label))
      .sort((a, b) => Number(b.active) - Number(a.active));

    return { exclusiveGroups, standalone };
  }, [facets, lang]);

  // Merge Rohlík/Košík products with Kupi brick-and-mortar flyer deals into one unified list
  const unifiedItems = useMemo<UnifiedItem[]>(() => {
    if (!list) return [];
    const online: UnifiedItem[] = list.products.map((p) => {
      const price = Number(p.price);
      const originalPrice = p.original_price ? Number(p.original_price) : null;
      const isOnSale = Boolean(p.is_on_sale || (originalPrice != null && originalPrice > price));
      return {
        key: `${p.store}-${p.product_id}`,
        isKupi: false,
        store: p.store,
        productId: p.product_id,
        name: p.name,
        brand: p.brand,
        price,
        originalPrice,
        isOnSale,
        discountPct: p.discount_percentage,
        unit: p.unit,
        unitPrice: p.unit_price ? Number(p.unit_price) : null,
        pack: p.pack ? Number(p.pack) : null,
        labels: p.labels || [],
        imageUrl: p.image_url,
        url: p.url,
        section: p.section,
        secondary: p.secondary,
      };
    });

    const kupi: UnifiedItem[] = (list.kupi_deals || []).map((d, idx) => ({
      key: `kupi-${idx}-${d.store}-${d.product_name}`,
      isKupi: true,
      store: "kupi",
      storeLabel: d.store,
      name: d.product_name,
      brand: null,
      price: Number(d.price),
      originalPrice: null,
      isOnSale: true,
      discountPct: null,
      unit: d.unit,
      unitPrice: d.unit_price ? Number(d.unit_price) : null,
      pack: d.pack ? Number(d.pack) : null,
      labels: [],
      imageUrl: null,
      url: d.url,
      section: null,
      secondary: false,
    }));

    return [...online, ...kupi];
  }, [list]);

  // Distribution stats across ALL providers (Rohlík + Košík + Kupi): max(x - y)
  const distribution = useMemo(() => {
    const primary = unifiedItems.filter((p) => !p.secondary && p.unitPrice != null && p.unit !== "unknown");
    const pool = primary.length > 0 ? primary : unifiedItems.filter((p) => p.unitPrice != null && p.unit !== "unknown");
    const unitCounts = new Map<string, number>();
    for (const p of pool) unitCounts.set(p.unit, (unitCounts.get(p.unit) ?? 0) + 1);
    const mainUnit = [...unitCounts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;

    let minUnitPrice: number | null = null;
    let maxUnitPrice: number | null = null;
    const bestByProvider = new Map<string, number>();

    for (const p of pool) {
      if (mainUnit && p.unit !== mainUnit) continue;
      const v = p.unitPrice!;
      if (!Number.isFinite(v) || v <= 0) continue;
      if (minUnitPrice === null || v < minUnitPrice) minUnitPrice = v;
      if (maxUnitPrice === null || v > maxUnitPrice) maxUnitPrice = v;
      const providerLabel = p.isKupi ? (p.storeLabel || "Kupi") : (STORE_NAMES[p.store] || p.store);
      const prev = bestByProvider.get(providerLabel);
      if (prev === undefined || v < prev) bestByProvider.set(providerLabel, v);
    }

    if (minUnitPrice === null || maxUnitPrice === null) return null;
    const maxSavings = Math.max(0, maxUnitPrice - minUnitPrice);
    const providers = [...bestByProvider.entries()].sort((a, b) => a[1] - b[1]);
    return { mainUnit, minUnitPrice, maxUnitPrice, maxSavings, providers };
  }, [unifiedItems]);

  const displayedItems = useMemo(() => {
    let pool = unifiedItems;
    if (address.dealsOnly) pool = pool.filter((p) => p.isOnSale);
    if (storeFilter === "rohlik") pool = pool.filter((p) => p.store === "rohlik");
    else if (storeFilter === "kosik") pool = pool.filter((p) => p.store === "kosik");
    else if (storeFilter === "kupi") pool = pool.filter((p) => p.isKupi);

    return [...pool].sort((a, b) => {
      if (a.secondary !== b.secondary) return Number(a.secondary) - Number(b.secondary);
      if (sortBy === "price") return a.price - b.price;
      if (sortBy === "quantity_asc") {
        const qa = a.pack ?? Number.POSITIVE_INFINITY;
        const qb = b.pack ?? Number.POSITIVE_INFINITY;
        return qa - qb || (a.unitPrice ?? a.price) - (b.unitPrice ?? b.price);
      }
      if (sortBy === "quantity_desc") {
        const qa = a.pack ?? -1;
        const qb = b.pack ?? -1;
        return qb - qa || (a.unitPrice ?? a.price) - (b.unitPrice ?? b.price);
      }
      if (sortBy === "discount") {
        const disc = (p: UnifiedItem) => {
          if (p.discountPct != null) return p.discountPct / 100;
          if (p.originalPrice && p.originalPrice > p.price) return (p.originalPrice - p.price) / p.originalPrice;
          return p.isKupi ? 0.01 : 0;
        };
        return disc(b) - disc(a) || (a.unitPrice ?? a.price) - (b.unitPrice ?? b.price);
      }
      // Default: unit price ascending across all providers (primary unit first)
      const mainUnit = distribution?.mainUnit;
      const aMain = mainUnit ? a.unit === mainUnit : true;
      const bMain = mainUnit ? b.unit === mainUnit : true;
      if (aMain !== bMain) return Number(bMain) - Number(aMain);
      return (a.unitPrice ?? a.price) - (b.unitPrice ?? b.price);
    });
  }, [unifiedItems, address.dealsOnly, storeFilter, sortBy, distribution]);

  const kupiCount = list?.kupi_deals?.length ?? 0;

  return (
    <div className={showResults || showBrowseDeals ? "" : "pt-6 sm:pt-12"}>
      {!showResults && !text && !showBrowseDeals && (
        <h1 className="mb-5 text-[27px] leading-tight font-bold tracking-tight text-slate-900">
          {t("What are you looking at?", "Co si vybíráte?")}
        </h1>
      )}

      <form onSubmit={submit} role="search" className="sticky top-0 z-10 -mx-4 px-4 py-3 bg-slate-50">
        <div className="flex items-center gap-2">
          <div className="flex-1 min-w-0 flex items-center h-14 rounded-2xl border-2 border-slate-300 bg-white pl-4 focus-within:border-indigo-600">
            <Search aria-hidden className="w-5 h-5 shrink-0 text-slate-500" />
            <input
              ref={input}
              id="prices-search"
              name="q"
              type="text"
              enterKeyHint="search"
              autoComplete="off"
              autoCapitalize="none"
              aria-label={t("Product", "Produkt")}
              placeholder={t("Butter, whole milk, eggs", "Máslo, plnotučné mléko, vejce")}
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setTyping(true);
              }}
              className="flex-1 min-w-0 h-full px-3 bg-transparent text-lg text-slate-900 placeholder:text-slate-500 outline-none"
            />
            {text && (
              <button
                type="button"
                onClick={clear}
                aria-label={t("Clear search", "Vymazat hledání")}
                className="w-12 h-12 flex items-center justify-center text-slate-500 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            )}
          </div>
          <button
            type="button"
            aria-pressed={address.dealsOnly}
            onClick={toggleDealsMode}
            className={`h-14 px-4 rounded-2xl border-2 font-semibold text-sm sm:text-base whitespace-nowrap cursor-pointer inline-flex items-center gap-1.5 transition-colors shrink-0 ${
              address.dealsOnly
                ? "border-rose-600 bg-rose-600 text-white"
                : "border-slate-300 bg-white text-slate-700 hover:border-slate-400"
            }`}
          >
            <Tag aria-hidden className="w-4 h-4" />
            <span>{t("Deals", "Slevy")}</span>
          </button>
        </div>
      </form>

      {showBrowseDeals && <DealsView embedded />}

      {!showResults &&
        !showBrowseDeals &&
        (text ? (
          <div className="mt-3 flex flex-wrap gap-2">
            {matches.map((s) => (
              <Chip key={s.en} onClick={() => search(nameOf(s))}>
                {nameOf(s)}
              </Chip>
            ))}
          </div>
        ) : (
          <div className="mt-5 space-y-6">
            {recent.length > 0 && (
              <ChipGroup title={t("Recent", "Nedávné")}>
                {recent.map((r) => (
                  <Chip key={r} onClick={() => search(r)}>
                    {r}
                  </Chip>
                ))}
              </ChipGroup>
            )}
            {common.length > 0 && (
              <ChipGroup title={t("Common", "Časté")}>
                {common.map((s) => (
                  <Chip key={s.en} onClick={() => search(nameOf(s))}>
                    {nameOf(s)}
                  </Chip>
                ))}
              </ChipGroup>
            )}
          </div>
        ))}

      {showResults && (
        <div aria-busy={loading}>
          {error && <ErrorNotice>{error}</ErrorNotice>}
          {loading && !list && <Notice>{t("Loading prices…", "Načítám ceny…")}</Notice>}
          {list && !error && (
            <>
              {list.kinds.length > 0 && (
                <ChipRow label={t("Kinds", "Druhy")}>
                  {list.kinds.map((s) => (
                    <Chip key={s.en} onClick={() => search(nameOf(s))}>
                      {nameOf(s)}
                    </Chip>
                  ))}
                </ChipRow>
              )}
              {facets.length > 0 && (
                <ChipRow label={t("Filters", "Filtry")}>
                  {list.filters.length > 0 && (
                    <button
                      type="button"
                      onClick={clearFilters}
                      className="shrink-0 h-10 sm:h-9 px-3 rounded-full border border-slate-300 bg-slate-100 text-[15px] sm:text-sm font-medium text-slate-700 hover:bg-slate-200 whitespace-nowrap cursor-pointer inline-flex items-center gap-1"
                    >
                      <X aria-hidden className="w-3.5 h-3.5" />
                      {t("Clear", "Vymazat")}
                    </button>
                  )}
                  {groupedFacets.exclusiveGroups.map((group) => (
                    <SegmentedChipGroup
                      key={group.id}
                      label={group.label}
                      tone={group.tone}
                      items={group.facets.map((facet) => ({
                        key: facet.label,
                        label: t(facet.name_en, facet.name_cs),
                        on: facet.active,
                        subtle: !facet.active && facet.count === 0,
                        count: facet.count > 0 ? facet.count : undefined,
                        onClick: () => toggle(facet),
                      }))}
                    />
                  ))}
                  {groupedFacets.standalone.map((facet) => (
                    <Chip
                      key={facet.label}
                      on={facet.active}
                      subtle={!facet.active && facet.count === 0}
                      count={facet.count > 0 ? facet.count : undefined}
                      onClick={() => toggle(facet)}
                    >
                      {t(facet.name_en, facet.name_cs)}
                    </Chip>
                  ))}
                </ChipRow>
              )}
              {!list.verified && list.total > 0 && (
                <p className="mt-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-base text-amber-900">
                  {t(
                    "We don't know this product yet. These are the stores' own matches, and some may be something else.",
                    "Tento produkt zatím neznáme. Jde o výsledky hledání obchodů a některé mohou být něco jiného."
                  )}
                </p>
              )}
              {unifiedItems.length === 0 ? (
                <Notice>{t("Neither store has this in stock.", "Ani jeden obchod to nemá skladem.")}</Notice>
              ) : (
                <>
                  {distribution && (
                    <div className="mt-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-sm">
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 tabular-nums">
                        {distribution.providers.slice(0, 4).map(([providerName, bestVal], i) => (
                          <span
                            key={providerName}
                            className={i === 0 ? "font-semibold text-emerald-800" : "text-slate-600"}
                          >
                            {providerName} {t("from", "od")} {money(bestVal)}
                            {distribution.mainUnit ? `/${unitName(distribution.mainUnit)}` : ""}
                          </span>
                        ))}
                      </div>
                      <div className="flex items-center gap-3 text-xs tabular-nums">
                        {distribution.maxSavings >= 1 && distribution.mainUnit && (
                          <span className="px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 font-semibold">
                            {t("Max savings", "Max. úspora")}: {money(distribution.maxSavings)}/{unitName(distribution.mainUnit)}
                          </span>
                        )}
                        <span className="text-slate-500">
                          {displayedItems.length} {t("items", "položek")}
                        </span>
                      </div>
                    </div>
                  )}

                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                    <div
                      role="group"
                      aria-label={t("Store", "Obchod")}
                      className="inline-flex flex-wrap rounded-xl border border-slate-200 bg-white p-0.5 text-sm"
                    >
                      {(
                        [
                          ["all", t("All", "Vše")],
                          ["rohlik", "Rohlík"],
                          ["kosik", "Košík"],
                          ...(kupiCount > 0 ? [["kupi", `${t("Flyers", "Letáky")} (${kupiCount})`]] : []),
                        ] as Array<[StoreFilterKey, string]>
                      ).map(([s, label]) => (
                        <button
                          key={s}
                          type="button"
                          aria-pressed={storeFilter === s}
                          onClick={() => setStoreFilter(s)}
                          className={`px-3 py-1 rounded-lg font-medium cursor-pointer transition-colors ${
                            storeFilter === s ? "bg-indigo-600 text-white" : "text-slate-600 hover:text-slate-900"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                    <label className="inline-flex items-center gap-1.5 text-sm text-slate-600">
                      <span className="sr-only">{t("Sort by", "Řadit podle")}</span>
                      <select
                        id="prices-sort"
                        name="sort"
                        value={sortBy}
                        onChange={(e) => setSortBy(e.target.value as SortKey)}
                        className="h-9 px-2.5 rounded-xl border border-slate-300 bg-white text-sm text-slate-700 cursor-pointer"
                      >
                        <option value="unit">{t("Unit price", "Jednotková cena")}</option>
                        <option value="price">{t("Total price", "Celková cena")}</option>
                        <option value="quantity_asc">{t("Quantity: smallest first", "Množství: od nejmenšího")}</option>
                        <option value="quantity_desc">{t("Quantity: largest first", "Množství: od největšího")}</option>
                        <option value="discount">{t("Biggest discount", "Největší sleva")}</option>
                      </select>
                    </label>
                  </div>

                  {displayedItems.length === 0 ? (
                    <Notice>
                      {t(
                        "No items match the current store or deals filter.",
                        "Žádná položka neodpovídá zvolenému filtru obchodu nebo slev."
                      )}
                    </Notice>
                  ) : (
                    <>
                      {/* Column header strip for Quantity, Price, and Savings */}
                      <div className="mt-3 pb-1.5 border-b border-slate-200 flex items-center gap-3 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                        <div className="flex-1 min-w-0 pl-14">{t("Product", "Produkt")}</div>
                        <div className="w-16 sm:w-20 shrink-0 text-right">{t("Quantity", "Množství")}</div>
                        <div className="w-24 sm:w-28 shrink-0 text-right">{t("Price", "Cena")}</div>
                        <div className="hidden md:block w-24 shrink-0 text-right pl-2">{t("Savings", "Úspora")}</div>
                        <div className="w-8 shrink-0" aria-hidden />
                      </div>
                      <ol className={`transition-opacity ${loading ? "opacity-50" : ""}`}>
                        {displayedItems.map((p, i) => {
                          const before = displayedItems[i - 1];
                          const heading =
                            sortBy === "unit"
                              ? p.secondary
                                ? !before?.secondary && t("Mixes and combined products", "Směsi a kombinované výrobky")
                                : p.section && p.section !== before?.section && sectionName(p.section)
                              : false;

                          const tags: PropertyTag[] = p.labels.slice(0, 5).map((lb) => {
                            const names = list.label_names?.[lb];
                            return {
                              key: lb,
                              label: names ? (lang === "cs" ? names.cs : names.en) : lb.replace(/_/g, " "),
                              isForm: formLabelSet.has(lb),
                            };
                          });

                          const canCompareSavings =
                            distribution != null &&
                            distribution.mainUnit === p.unit &&
                            p.unitPrice != null &&
                            distribution.maxSavings > 0;
                          const savedPerUnit = canCompareSavings
                            ? Math.max(0, distribution.maxUnitPrice - p.unitPrice!)
                            : null;
                          const savingsRatio =
                            canCompareSavings && savedPerUnit != null
                              ? savedPerUnit / distribution.maxSavings
                              : null;

                          return (
                            <Fragment key={p.key}>
                              {heading && (
                                <li className="pt-5 pb-1 text-base font-semibold text-slate-600 first-letter:uppercase">
                                  {heading}
                                </li>
                              )}
                              <PriceRow
                                row={{
                                  name: p.name,
                                  brand: p.brand,
                                  store: p.store,
                                  storeLabel: p.storeLabel,
                                  isKupi: p.isKupi,
                                  quantity: p.pack != null ? pack(p.pack, p.unit) : "—",
                                  price: p.price,
                                  original: p.originalPrice,
                                  discountPct: p.discountPct,
                                  unitPrice: p.unitPrice,
                                  unit: unitName(p.unit),
                                  imageUrl: p.imageUrl,
                                  tags,
                                  savedPerUnit,
                                  savingsRatio,
                                  url: p.url,
                                  onReport:
                                    !p.isKupi && p.productId
                                      ? () => reportIncorrect(p.store, p.productId!)
                                      : undefined,
                                  reported: reportedKeys.has(p.key),
                                }}
                              />
                            </Fragment>
                          );
                        })}
                      </ol>
                    </>
                  )}
                </>
              )}
              {list.products.length < list.total && (
                <button
                  type="button"
                  onClick={() => setLimit(EVERYTHING)}
                  className="w-full h-12 mt-3 rounded-xl border border-slate-300 bg-white text-base font-medium text-indigo-700 cursor-pointer"
                >
                  {t(`Show all ${list.total}`, `Zobrazit všech ${list.total}`)}
                </button>
              )}
              {list.related.length > 0 && (
                <div className="mt-8">
                  <ChipGroup title={t("Related", "Související")}>
                    {list.related.map((s) => (
                      <Chip key={s.en} onClick={() => search(nameOf(s))}>
                        {nameOf(s)}
                      </Chip>
                    ))}
                  </ChipGroup>
                </div>
              )}
              {list.prices_updated_at && (
                <p className="mt-8 text-sm text-slate-500">
                  {t("Prices from", "Ceny z")} {date(list.prices_updated_at)}
                </p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function ChipGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="mb-2 text-sm font-semibold text-slate-600">{title}</h2>
      <div className="flex flex-wrap gap-2">{children}</div>
    </section>
  );
}
