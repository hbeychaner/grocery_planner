import { Fragment, useState, type FormEvent } from "react";
import { ExternalLink, Search } from "lucide-react";
import { useLang } from "../i18n";

interface ProductItem {
  product_id: string;
  name: string;
  brand?: string | null;
  price: number | string;
  original_price?: number | string | null;
  is_on_sale?: boolean;
  discount_percentage?: number | null;
  sale_type?: string | null;
  unit_type: string;
  unit_price?: number | string | null;
  package_amount?: number | string | null;
  image_url?: string | null;
  url?: string | null;
  labels: string[];
  section?: string | null;
  secondary: boolean;
}

interface Facet {
  label: string;
  name_en: string;
  name_cs: string;
  count: number;
  active: boolean;
  is_form: boolean;
}

interface KupiDeal {
  store: string;
  product_name: string;
  price: number;
  unit_price?: number | null;
  unit_type?: string | null;
  url?: string | null;
}

interface ComparisonData {
  query: string;
  query_translated: string;
  advantage: string;
  price_difference: number | string;
  percentage_savings: number | string;
  rohlik_ranked: ProductItem[];
  kosik_ranked: ProductItem[];
  rohlik_total: number;
  kosik_total: number;
  verified: boolean;
  filters: string[];
  facets: Facet[];
  prices_updated_at?: string | null;
  primary_pair?: {
    rohlik_product?: ProductItem | null;
    kosik_product?: ProductItem | null;
  } | null;
}

// Products shown per store before "Show all"
const PAGE = 30;
const ALL = 500;
const CHIPS = 14;

const STAPLES = ["butter", "whole milk", "eggs", "pilsner urquell", "bananas"];

export function CompareView() {
  const { lang, t } = useLang();
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [comparison, setComparison] = useState<ComparisonData | null>(null);
  const [showAllChips, setShowAllChips] = useState(false);
  const [kupiDeals, setKupiDeals] = useState<KupiDeal[]>([]);

  async function loadComparison(term: string, limit = PAGE, filters?: string[]) {
    const params = new URLSearchParams({ q: term, lang, limit: String(limit) });
    if (filters) params.set("filters", filters.join(","));
    const resp = await fetch(`/api/v1/compare?${params}`);
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      throw new Error(body.detail || "Comparison request failed");
    }
    setComparison(await resp.json());
  }

  async function refine(filters: string[], limit = PAGE) {
    if (!comparison) return;
    setError(null);
    try {
      await loadComparison(comparison.query, limit, filters);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch comparison");
    }
  }

  function toggleFacet(facet: Facet) {
    if (!comparison) return;
    const forms = comparison.facets.filter((f) => f.is_form).map((f) => f.label);
    const kept = comparison.filters.filter(
      (f) => f !== facet.label && !(facet.is_form && forms.includes(f))
    );
    refine(facet.active ? kept : [...kept, facet.label]);
  }

  async function runSearch(term: string) {
    const clean = term.trim();
    if (!clean) return;
    setQuery(clean);
    setLoading(true);
    setError(null);
    setShowAllChips(false);

    try {
      const [, kupiResp] = await Promise.all([
        loadComparison(clean),
        fetch(`/api/v1/compare/kupi?q=${encodeURIComponent(clean)}`).catch(() => null),
      ]);
      if (kupiResp && kupiResp.ok) {
        const kupiData = await kupiResp.json();
        setKupiDeals(Array.isArray(kupiData) ? kupiData : []);
      } else {
        setKupiDeals([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch comparison");
    } finally {
      setLoading(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    runSearch(query);
  }

  const rohlikList = comparison?.rohlik_ranked ?? [];
  const kosikList = comparison?.kosik_ranked ?? [];
  const facets = comparison?.facets ?? [];
  // Forms and switched-on filters are always visible; the rest are cut to the most common
  const chips = facets.filter((f, i) => showAllChips || f.is_form || f.active || i < CHIPS);
  const nameOf = (label: string) => {
    const facet = facets.find((f) => f.label === label);
    return facet ? t(facet.name_en, facet.name_cs) : label;
  };

  const unitLabel =
    comparison?.primary_pair?.rohlik_product?.unit_type ||
    comparison?.primary_pair?.kosik_product?.unit_type ||
    rohlikList[0]?.unit_type ||
    kosikList[0]?.unit_type ||
    "unit";

  return (
    <div className="space-y-6">
      {/* Search Card */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
        <form onSubmit={handleSubmit} className="flex gap-2">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t(
                "Search any grocery item (e.g., 'butter', 'whole milk', 'blueberries')...",
                "Vyhledejte potravinu (např. 'máslo', 'plnotučné mléko', 'borůvky')..."
              )}
              required
              className="w-full pl-10 pr-4 py-2.5 rounded-xl border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="px-5 py-2.5 rounded-xl bg-indigo-600 text-white text-sm font-medium hover:bg-indigo-700 disabled:opacity-50 transition cursor-pointer"
          >
            {loading ? t("Searching...", "Hledám...") : t("Compare", "Porovnat")}
          </button>
        </form>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-500 font-medium">{t("Quick staples:", "Rychlé položky:")}</span>
          {STAPLES.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => runSearch(item)}
              className="px-3 py-1 rounded-lg border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 capitalize transition cursor-pointer"
            >
              {item}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {comparison && !loading && (
        <div className="space-y-6">
          {!comparison.verified && (
            <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
              <strong>{t("Unverified matches.", "Neověřené výsledky.")}</strong>{" "}
              {t(
                "We don't know this as a product type yet. These are the stores' own text matches and may be something else.",
                "Tento druh zboží zatím neznáme. Jde o textové výsledky obchodů a může mezi nimi být i něco jiného."
              )}
            </div>
          )}

          {chips.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-xs" role="group" aria-label={t("Filters", "Filtry")}>
              {chips.map((facet) => (
                <button
                  key={facet.label}
                  type="button"
                  aria-pressed={facet.active}
                  onClick={() => toggleFacet(facet)}
                  className={`px-3 py-1 rounded-full border transition cursor-pointer ${
                    facet.active
                      ? "border-indigo-600 bg-indigo-600 text-white"
                      : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  {t(facet.name_en, facet.name_cs)}{" "}
                  <span className={facet.active ? "text-indigo-100" : "text-slate-500"}>{facet.count}</span>
                </button>
              ))}
              {(showAllChips || chips.length < facets.length) && (
                <button
                  type="button"
                  onClick={() => setShowAllChips(!showAllChips)}
                  className="px-2 py-1 font-medium text-indigo-600 hover:underline cursor-pointer"
                >
                  {showAllChips
                    ? t("Fewer filters", "Méně filtrů")
                    : t(`${facets.length - chips.length} more filters`, `Další filtry (${facets.length - chips.length})`)}
                </button>
              )}
            </div>
          )}

          {/* Winner Banner */}
          {(comparison.advantage === "rohlik_cheaper" || comparison.advantage === "kosik_cheaper") &&
            Number(comparison.price_difference) > 0 && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
                <strong>
                  {comparison.advantage === "rohlik_cheaper"
                    ? t("Rohlík is cheaper.", "Rohlík je levnější.")
                    : t("Košík is cheaper.", "Košík je levnější.")}
                </strong>{" "}
                {t("Save", "Ušetříte")} {comparison.price_difference}{" "}
                {t("CZK per", "Kč za")} {unitLabel === "pcs" ? t("piece", "kus") : unitLabel} (
                {comparison.percentage_savings}%).
              </div>
            )}

          {/* Side-by-side Store Columns */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {(
              [
                ["Rohlík.cz", "text-emerald-700", rohlikList, comparison.rohlik_total],
                ["Košík.cz", "text-amber-700", kosikList, comparison.kosik_total],
              ] as const
            ).map(([title, accent, products, total]) => (
              <StoreColumn
                key={title}
                title={title}
                accent={accent}
                products={products}
                total={total}
                verified={comparison.verified}
                nameOf={nameOf}
                onShowAll={() => refine(comparison.filters, ALL)}
              />
            ))}
          </div>
          {comparison.verified && (
            <p className="text-xs text-slate-500">
              {comparison.prices_updated_at
                ? `${t("Prices from", "Ceny z")} ${new Date(comparison.prices_updated_at).toLocaleString(lang === "cs" ? "cs-CZ" : "en-GB", { dateStyle: "medium", timeStyle: "short" })}`
                : t(
                    "Prices are being loaded for the first time. Try again in a few minutes.",
                    "Ceny se poprvé načítají. Zkuste to za několik minut."
                  )}
            </p>
          )}

          {/* Kupi.cz Supermarket Promos */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                Brick-and-Mortar Supermarket Deals (Kupi.cz)
              </h3>
              <p className="text-xs text-slate-500">
                {t(
                  "Text matches from Tesco, Lidl, Penny, Kaufland, Billa & Albert leaflets. Not verified to be the product.",
                  "Textové výsledky z letáků Tesco, Lidl, Penny, Kaufland, Billa a Albert. Neověřeno, že jde o hledaný produkt."
                )}
              </p>
            </div>
            {kupiDeals.length === 0 ? (
              <p className="text-xs text-slate-400">
                No active Kupi.cz leaflet promotions found for this item.
              </p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
                {kupiDeals.map((d, idx) => (
                  <div
                    key={`${d.store}-${idx}`}
                    className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-1.5"
                  >
                    <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">
                      {d.store}
                    </div>
                    <div className="text-xs font-semibold text-slate-900 line-clamp-2">
                      {d.product_name}
                    </div>
                    <div className="flex items-baseline justify-between pt-1">
                      <span className="text-sm font-bold text-emerald-700">
                        {Number(d.price).toFixed(2)} CZK
                      </span>
                      {d.unit_price && (
                        <span className="text-[11px] text-slate-500">
                          {Number(d.unit_price).toFixed(2)} CZK / {d.unit_type}
                        </span>
                      )}
                    </div>
                    {d.url && (
                      <a
                        href={d.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-600 hover:underline pt-1"
                      >
                        View deal <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function StoreColumn({
  title,
  accent,
  products,
  total,
  verified,
  nameOf,
  onShowAll,
}: {
  title: string;
  accent: string;
  products: ProductItem[];
  total: number;
  verified: boolean;
  nameOf: (label: string) => string;
  onShowAll: () => void;
}) {
  const { t } = useLang();
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
      <div className={`text-sm font-bold ${accent}`}>
        {title} <span className="font-normal text-slate-500">({total})</span>
      </div>
      {products.length === 0 ? (
        <div className="py-10 text-center text-xs text-slate-400">
          {t(`Nothing found in stock on ${title}.`, `Na ${title} není nic skladem.`)}
        </div>
      ) : (
        <div className="space-y-2.5">
          {products.map((p, idx) => (
            <Fragment key={p.product_id}>
            {(p.secondary ? !products[idx - 1]?.secondary : p.section && p.section !== products[idx - 1]?.section) && (
              <h3 className="pt-1 text-xs font-semibold text-slate-600 first-letter:uppercase">
                {p.secondary ? t("Mixes and combined products", "Směsi a kombinované výrobky") : nameOf(p.section!)}
              </h3>
            )}
            <div
              className={`rounded-xl border p-3 flex gap-3 items-start ${
                verified && idx === 0 && !p.secondary ? "border-indigo-300 bg-indigo-50/30" : "border-slate-200 bg-white"
              }`}
            >
              <div className="w-12 h-12 rounded-lg bg-slate-50 border border-slate-100 shrink-0 flex items-center justify-center overflow-hidden">
                {p.image_url ? (
                  <img src={p.image_url} alt={p.name} className="w-full h-full object-contain" />
                ) : (
                  <span className="text-[10px] text-slate-400">No img</span>
                )}
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex flex-wrap gap-1.5 mb-1">
                  {verified && idx === 0 && !p.secondary && (
                    <span className="text-[10px] font-semibold px-2 py-0.5 rounded-md bg-indigo-100 text-indigo-800">
                      {t("Best Value", "Nejlepší cena")}
                    </span>
                  )}
                  {p.is_on_sale && (
                    <span className="text-[10px] font-semibold px-2 py-0.5 rounded-md bg-red-100 text-red-700">
                      {p.discount_percentage ? `-${p.discount_percentage}%` : "SALE"}
                      {p.sale_type === "premium" ? " Xtra" : ""}
                    </span>
                  )}
                  {p.labels
                    .filter((label) => !/^(also|contains):/.test(label) && label !== p.section)
                    .map((label) => (
                      <span key={label} className="text-[10px] font-medium px-2 py-0.5 rounded-md bg-slate-100 text-slate-600">
                        {nameOf(label)}
                      </span>
                    ))}
                </div>
                {p.brand && <div className="text-[11px] text-slate-500">{p.brand}</div>}
                <div className="text-xs font-semibold text-slate-900 leading-snug">{p.name}</div>
                <div className="flex items-baseline justify-between mt-2">
                  <div>
                    <span className="text-sm font-bold text-slate-900">
                      {Number(p.price).toFixed(2)} CZK
                    </span>
                    {p.original_price && Number(p.original_price) > Number(p.price) && (
                      <span className="text-[11px] text-slate-400 line-through ml-1.5">
                        {Number(p.original_price).toFixed(2)} CZK
                      </span>
                    )}
                    {p.unit_price && (
                      <span className="text-[11px] text-slate-500 ml-2">
                        ({Number(p.unit_price).toFixed(2)} CZK/{p.unit_type === "unknown" ? t("unit", "jedn.") : p.unit_type})
                      </span>
                    )}
                  </div>
                  {p.url && (
                    <a
                      href={p.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-[11px] font-medium text-indigo-600 hover:underline"
                    >
                      Open
                    </a>
                  )}
                </div>
              </div>
            </div>
            </Fragment>
          ))}
          {products.length < total && (
            <button
              type="button"
              onClick={onShowAll}
              className="w-full rounded-xl border border-slate-200 py-2 text-xs font-medium text-indigo-600 hover:bg-slate-50 cursor-pointer"
            >
              {t(`Show all ${total}`, `Zobrazit všech ${total}`)}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
