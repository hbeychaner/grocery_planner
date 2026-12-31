import { Fragment, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Search, X } from "lucide-react";
import { STORE_NAMES, useLang, useMoney } from "../i18n";
import { Chip, ChipRow, ErrorNotice, Notice, PriceRow, SegmentedChipGroup } from "./ui";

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
  price: string;
  original_price: string | null;
  unit: string;
  unit_price: string | null;
  pack: string | null;
  url: string | null;
  section: string | null;
  secondary: boolean;
}
interface ProductList {
  query: string;
  verified: boolean;
  filters: string[];
  facets: Facet[];
  kinds: Suggestion[];
  related: Suggestion[];
  total: number;
  products: ListedProduct[];
  prices_updated_at: string | null;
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

/** Lower case without accents, as the server compares words. */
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

/** What the address bar asks for, so that the back button and shared links work. */
function readAddress(): { query: string; filters: string[] | null } {
  const params = new URLSearchParams(window.location.search);
  const filters = params.get("filters");
  return { query: params.get("q") ?? "", filters: filters === null ? null : filters.split(",").filter(Boolean) };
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
  const [storeFilter, setStoreFilter] = useState<"all" | "rohlik" | "kosik">("all");
  const [sortBy, setSortBy] = useState<"unit" | "price" | "discount">("unit");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);

  // Loaded once and matched on the phone, so that suggestions keep up with typing on a poor connection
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
    if (address.filters) params.set("filters", address.filters.join(","));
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
        setError(t("Prices could not be loaded. Check your connection and try again.", "Ceny se nepodařilo načíst. Zkontrolujte připojení a zkuste to znovu."));
        setLoading(false);
      });
    return () => controller.abort();
    // The language only changes the wording of a later error
  }, [address, limit]);

  function go(query: string, filters: string[] | null, replace = false) {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (filters !== null) params.set("filters", filters.join(","));
    const url = params.size ? `/?${params}` : "/";
    if (replace) window.history.replaceState({}, "", url);
    else window.history.pushState({}, "", url);
    setAddress({ query, filters });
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
      // Private browsing: recent searches last until the page closes
    }
    setText(query);
    setTyping(false);
    input.current?.blur();
    if (query !== address.query || address.filters) setList(null);
    go(query, null);
    window.scrollTo({ top: 0 });
  }

  function clear() {
    setText("");
    setTyping(false);
    go("", null);
    input.current?.focus();
  }

  function toggle(facet: Facet) {
    if (!list) return;
    const forms = new Set(list.facets.filter((f) => f.is_form).map((f) => f.label));
    if (facet.active) {
      const kept = list.filters.filter((f) => f !== facet.label);
      // Omit `&filters=` from the URL when clearing the last non-form filter; keep `filters=`
      // when clearing a form filter so the backend doesn't re-apply a default form.
      const next = kept.length === 0 && !facet.is_form ? null : kept;
      go(address.query, next, true);
      return;
    }
    // If combining with current filters yields 0 items, switch directly to this facet
    // (preserving any active form label when toggling a non-form facet).
    if (facet.count === 0) {
      const keptForms = facet.is_form ? [] : list.filters.filter((f) => forms.has(f));
      go(address.query, [...keptForms, facet.label], true);
      return;
    }
    const exclusive = facet.is_form
      ? forms
      : EXCLUSIVE_GROUPS.find((g) => g.labels.has(facet.label))?.labels;
    const kept = list.filters.filter((f) => f !== facet.label && !(exclusive && exclusive.has(f)));
    go(address.query, [...kept, facet.label], true);
  }

  function clearFilters() {
    if (!list) return;
    const hasActiveForm = list.facets.some((f) => f.is_form && f.active);
    go(address.query, hasActiveForm ? [] : null, true);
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
  const facets = list?.facets ?? [];
  const sectionName = (label: string) => {
    const facet = facets.find((f) => f.label === label);
    return facet ? t(facet.name_en, facet.name_cs) : label;
  };

  const groupedFacets = useMemo(() => {
    const formFacets = facets.filter((f) => f.is_form);
    const used = new Set<string>();
    const exclusiveGroups: Array<{ id: string; label: string; tone: "sky" | "violet"; facets: Facet[] }> = [];

    if (formFacets.length >= 2) {
      exclusiveGroups.push({
        id: "form",
        label: t("Form", "Forma"),
        tone: "sky",
        facets: formFacets,
      });
      for (const f of formFacets) used.add(f.label);
    }

    for (const grp of EXCLUSIVE_GROUPS) {
      const members = facets.filter((f) => !used.has(f.label) && grp.labels.has(f.label));
      if (members.length >= 2) {
        exclusiveGroups.push({
          id: grp.id,
          label: t(grp.en, grp.cs),
          tone: "violet",
          facets: members,
        });
        for (const f of members) used.add(f.label);
      }
    }

    const standalone = facets
      .filter((f) => !used.has(f.label))
      .sort((a, b) => Number(b.active) - Number(a.active));

    return { exclusiveGroups, standalone };
  }, [facets, lang]);

  // Summary of cheapest unit price per store across primary (non-secondary) items
  const storeSummary = useMemo(() => {
    if (!list || list.products.length === 0) return null;
    const primary = list.products.filter((p) => !p.secondary && p.unit_price != null);
    const pool = primary.length > 0 ? primary : list.products.filter((p) => p.unit_price != null);
    const unitCounts = new Map<string, number>();
    for (const p of pool) unitCounts.set(p.unit, (unitCounts.get(p.unit) ?? 0) + 1);
    const mainUnit = [...unitCounts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;

    let bestRohlik: number | null = null;
    let bestKosik: number | null = null;
    for (const p of pool) {
      if (mainUnit && p.unit !== mainUnit) continue;
      const val = Number(p.unit_price);
      if (!Number.isFinite(val)) continue;
      if (p.store === "rohlik" && (bestRohlik === null || val < bestRohlik)) bestRohlik = val;
      if (p.store === "kosik" && (bestKosik === null || val < bestKosik)) bestKosik = val;
    }
    if (bestRohlik === null && bestKosik === null) return null;
    return { mainUnit, bestRohlik, bestKosik };
  }, [list]);

  const displayedProducts = useMemo(() => {
    if (!list) return [];
    const byStore = storeFilter === "all" ? list.products : list.products.filter((p) => p.store === storeFilter);
    if (sortBy === "unit") return byStore;
    return [...byStore].sort((a, b) => {
      if (a.secondary !== b.secondary) return Number(a.secondary) - Number(b.secondary);
      if (sortBy === "price") return Number(a.price) - Number(b.price);
      const disc = (p: ListedProduct) => {
        const orig = p.original_price ? Number(p.original_price) : 0;
        const cur = Number(p.price);
        return orig > cur ? (orig - cur) / orig : 0;
      };
      return disc(b) - disc(a) || Number(a.unit_price ?? a.price) - Number(b.unit_price ?? b.price);
    });
  }, [list, storeFilter, sortBy]);

  return (
    <div className={showResults ? "" : "pt-6 sm:pt-12"}>
      {!showResults && !text && (
        <h1 className="mb-5 text-[27px] leading-tight font-bold tracking-tight text-slate-900">
          {t("What are you looking at?", "Co si vybíráte?")}
        </h1>
      )}
      <form onSubmit={submit} role="search" className="sticky top-0 z-10 -mx-4 px-4 py-3 bg-slate-50">
        <div className="flex items-center h-14 rounded-2xl border-2 border-slate-300 bg-white pl-4 focus-within:border-indigo-600">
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
      </form>

      {!showResults &&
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
              {list.total === 0 ? (
                <Notice>{t("Neither store has this in stock.", "Ani jeden obchod to nemá skladem.")}</Notice>
              ) : (
                <>
                  {storeSummary && (
                    <div className="mt-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-sm">
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 tabular-nums">
                        {storeSummary.bestRohlik !== null && (
                          <span
                            className={
                              storeSummary.bestKosik === null || storeSummary.bestRohlik <= storeSummary.bestKosik
                                ? "font-semibold text-emerald-800"
                                : "text-slate-600"
                            }
                          >
                            Rohlík {t("from", "od")} {money(storeSummary.bestRohlik)}
                            {storeSummary.mainUnit ? `/${unitName(storeSummary.mainUnit)}` : ""}
                          </span>
                        )}
                        {storeSummary.bestKosik !== null && (
                          <span
                            className={
                              storeSummary.bestRohlik === null || storeSummary.bestKosik <= storeSummary.bestRohlik
                                ? "font-semibold text-amber-800"
                                : "text-slate-600"
                            }
                          >
                            Košík {t("from", "od")} {money(storeSummary.bestKosik)}
                            {storeSummary.mainUnit ? `/${unitName(storeSummary.mainUnit)}` : ""}
                          </span>
                        )}
                      </div>
                      <span className="text-xs text-slate-500 tabular-nums">
                        {displayedProducts.length} / {list.total} {t("items", "položek")}
                      </span>
                    </div>
                  )}
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                    <div
                      role="group"
                      aria-label={t("Store", "Obchod")}
                      className="inline-flex rounded-xl border border-slate-200 bg-white p-0.5 text-sm"
                    >
                      {(["all", "rohlik", "kosik"] as const).map((s) => (
                        <button
                          key={s}
                          type="button"
                          aria-pressed={storeFilter === s}
                          onClick={() => setStoreFilter(s)}
                          className={`px-3 py-1 rounded-lg font-medium cursor-pointer transition-colors ${
                            storeFilter === s ? "bg-indigo-600 text-white" : "text-slate-600 hover:text-slate-900"
                          }`}
                        >
                          {s === "all" ? t("All", "Vše") : STORE_NAMES[s]}
                        </button>
                      ))}
                    </div>
                    <label className="inline-flex items-center gap-1.5 text-sm text-slate-600">
                      <span className="sr-only">{t("Sort by", "Řadit podle")}</span>
                      <select
                        id="prices-sort"
                        name="sort"
                        value={sortBy}
                        onChange={(e) => setSortBy(e.target.value as "unit" | "price" | "discount")}
                        className="h-9 px-2.5 rounded-xl border border-slate-300 bg-white text-sm text-slate-700 cursor-pointer"
                      >
                        <option value="unit">{t("Unit price", "Jednotková cena")}</option>
                        <option value="price">{t("Total price", "Celková cena")}</option>
                        <option value="discount">{t("Biggest discount", "Největší sleva")}</option>
                      </select>
                    </label>
                  </div>
                  {displayedProducts.length === 0 ? (
                    <Notice>{t("No items from this store match the current filters.", "Žádná položka z tohoto obchodu neodpovídá filtrům.")}</Notice>
                  ) : (
                    <ol className={`mt-2 transition-opacity ${loading ? "opacity-50" : ""}`}>
                      {displayedProducts.map((p, i) => {
                        const before = displayedProducts[i - 1];
                        const heading =
                          sortBy === "unit"
                            ? p.secondary
                              ? !before?.secondary && t("Mixes and combined products", "Směsi a kombinované výrobky")
                              : p.section && p.section !== before?.section && sectionName(p.section)
                            : false;
                        return (
                          <Fragment key={`${p.store}-${p.product_id}`}>
                            {heading && (
                              <li className="pt-5 pb-1 text-base font-semibold text-slate-600 first-letter:uppercase">{heading}</li>
                            )}
                            <PriceRow
                              row={{
                                name: p.name,
                                store: p.store,
                                detail: p.pack ? pack(Number(p.pack), p.unit) : "",
                                price: Number(p.price),
                                original: p.original_price ? Number(p.original_price) : null,
                                unitPrice: p.unit_price ? Number(p.unit_price) : null,
                                unit: unitName(p.unit),
                                url: p.url,
                              }}
                            />
                          </Fragment>
                        );
                      })}
                    </ol>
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
