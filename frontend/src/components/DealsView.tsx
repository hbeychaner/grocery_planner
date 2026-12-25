import { useEffect, useMemo, useState } from "react";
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

export function DealsView() {
  const { t } = useLang();
  const { unitName, date } = useMoney();
  const categoryName = (id: string) => (CATEGORIES[id] ? t(...CATEGORIES[id]) : id.replace(/_/g, " "));
  const [deals, setDeals] = useState<Deal[] | null>(null);
  const [error, setError] = useState("");
  const [store, setStore] = useState<string | null>(null);
  const [nearExpiry, setNearExpiry] = useState(false);
  const [category, setCategory] = useState<string | null>(null);
  const [visible, setVisible] = useState(PAGE);

  useEffect(() => {
    fetch("/api/v1/discounts?limit=5000")
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.json();
      })
      .then((d: { items: Deal[] }) => setDeals(d.items))
      .catch(() => setError(t("Deals could not be loaded. Try again later.", "Slevy se nepodařilo načíst. Zkuste to později.")));
    // Loaded once; the language only changes the wording of an error
  }, []);

  const inStore = useMemo(
    () => (deals ?? []).filter((d) => (!store || d.product.store === store) && (!nearExpiry || isNearExpiry(d))),
    [deals, store, nearExpiry]
  );
  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    for (const d of inStore) if (d.category) counts.set(d.category, (counts.get(d.category) ?? 0) + 1);
    return [...counts].sort((a, b) => b[1] - a[1]).map(([name]) => name);
  }, [inStore]);
  const shown = category ? inStore.filter((d) => d.category === category) : inStore;

  function change(apply: () => void) {
    apply();
    setVisible(PAGE);
  }

  function detail(deal: Deal): string {
    const { best_sale: sale, product } = deal;
    return [
      STORE_NAMES[product.store],
      sale.discount_percentage && `−${sale.discount_percentage} %`,
      isNearExpiry(deal) && t("near expiry", "blízká expirace"),
      sale.sale_type.toLowerCase() === "multipack" && t("when buying several", "při koupi více kusů"),
      sale.ends_at && !isNearExpiry(deal) && `${t("until", "do")} ${date(sale.ends_at.replace(" ", "T"))}`,
    ]
      .filter(Boolean)
      .join(" · ");
  }

  return (
    <div className="pt-6">
      <h1 className="mb-3 text-[27px] leading-tight font-bold tracking-tight text-slate-900">{t("Deals", "Slevy")}</h1>
      {error && <ErrorNotice>{error}</ErrorNotice>}
      {!deals && !error && <Notice>{t("Loading deals…", "Načítám slevy…")}</Notice>}
      {deals && (
        <>
          <ChipRow label={t("Filters", "Filtry")}>
            {Object.entries(STORE_NAMES).map(([id, name]) => (
              <Chip key={id} on={store === id} onClick={() => change(() => setStore(store === id ? null : id))}>
                {name}
              </Chip>
            ))}
            <Chip on={nearExpiry} onClick={() => change(() => setNearExpiry(!nearExpiry))}>
              {t("Near expiry", "Blízká expirace")}
            </Chip>
            {[...new Set([...(category ? [category] : []), ...categories])].map((name) => (
              <Chip key={name} on={category === name} onClick={() => change(() => setCategory(category === name ? null : name))}>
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
                      detail: detail(deal),
                      price: Number(sale.price),
                      original: Number(sale.original_price ?? product.original_price) || null,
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
