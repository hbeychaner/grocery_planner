import { useEffect, useState, type FormEvent } from "react";
import { useLang } from "../i18n";
import { bumpDataRev } from "../api";

interface Grocer {
  id: number;
  name: string;
}
interface TrackedItem {
  query: string;
  category?: string | null;
}
interface ManualEntry {
  id: number;
  grocer: string;
  item_query: string;
  product_name: string;
  unit_price: number;
  unit_type: string;
  price: number | null;
  recorded_on: string;
}
interface CategoryOption {
  category: string;
  display_name: string;
}

const today = () => new Date().toISOString().slice(0, 10);
const inputCls = "w-full rounded-lg border border-slate-200 px-3 py-2 text-sm bg-white";
const labelCls = "block text-xs font-medium text-slate-600 mb-1";

async function errorText(resp: Response): Promise<string> {
  try {
    const d = await resp.json();
    return typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail);
  } catch {
    return `Request failed (${resp.status})`;
  }
}

export function ManualPricesView() {
  const { t } = useLang();
  const [grocers, setGrocers] = useState<Grocer[]>([]);
  const [grocerId, setGrocerId] = useState<number | null>(null);
  const [newGrocer, setNewGrocer] = useState("");
  const [search, setSearch] = useState("");
  const [results, setResults] = useState<TrackedItem[]>([]);
  const [item, setItem] = useState<string>("");
  const [categories, setCategories] = useState<CategoryOption[]>([]);
  const [newItemCategory, setNewItemCategory] = useState("other");
  const [date, setDate] = useState(today());
  const [unitPrice, setUnitPrice] = useState("");
  const [unitType, setUnitType] = useState("kg");
  const [price, setPrice] = useState("");
  const [size, setSize] = useState("");
  const [sizeUnit, setSizeUnit] = useState("g");
  const [productName, setProductName] = useState("");
  const [entries, setEntries] = useState<ManualEntry[]>([]);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const num = (v: string) => (v.trim() === "" ? null : Number(v.replace(",", ".")));
  const inferred =
    num(unitPrice) === null && num(price) && num(size)
      ? (() => {
          const f = { g: 0.001, kg: 1, ml: 0.001, l: 1, pcs: 1 }[sizeUnit] ?? 1;
          const base = sizeUnit === "g" || sizeUnit === "kg" ? "kg" : sizeUnit === "pcs" ? "pcs" : "l";
          return `${((num(price) as number) / ((num(size) as number) * f)).toFixed(2)} CZK / ${base}`;
        })()
      : null;

  async function loadGrocers() {
    const resp = await fetch("/api/v1/manual/grocers");
    if (resp.ok) {
      const data: Grocer[] = await resp.json();
      setGrocers(data);
      setGrocerId((cur) => cur ?? data[0]?.id ?? null);
    }
  }
  async function loadEntries() {
    const resp = await fetch("/api/v1/manual/prices?limit=30");
    if (resp.ok) setEntries(await resp.json());
  }

  useEffect(() => {
    loadGrocers();
    loadEntries();
    fetch("/api/v1/history/analytics")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setCategories(d.categories || []));
  }, []);

  useEffect(() => {
    const q = search.trim();
    if (!q) {
      setResults([]);
      return;
    }
    const timer = setTimeout(async () => {
      const resp = await fetch(`/api/v1/history/items/search?q=${encodeURIComponent(q)}`);
      if (resp.ok) setResults((await resp.json()).slice(0, 8));
    }, 180);
    return () => clearTimeout(timer);
  }, [search]);

  async function createGrocer() {
    if (!newGrocer.trim()) return;
    const resp = await fetch("/api/v1/manual/grocers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: newGrocer }),
    });
    if (resp.ok) {
      const g: Grocer = await resp.json();
      setNewGrocer("");
      await loadGrocers();
      setGrocerId(g.id);
    } else {
      setMessage({ ok: false, text: await errorText(resp) });
    }
  }

  async function createItem(q: string) {
    if (!q) return;
    const resp = await fetch("/api/v1/history/items", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, category: newItemCategory }),
    });
    if (resp.ok) {
      const created: TrackedItem = await resp.json();
      setItem(created.query);
      setSearch("");
      setMessage({ ok: true, text: t(`Added "${created.query}" to tracked products`, `Produkt "${created.query}" přidán`) });
    } else {
      setMessage({ ok: false, text: await errorText(resp) });
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setMessage(null);
    if (grocerId === null || !item) {
      setMessage({ ok: false, text: t("Pick a grocer and a product", "Vyberte obchod a produkt") });
      return;
    }
    const up = num(unitPrice);
    const body = {
      grocer_id: grocerId,
      item_query: item,
      recorded_on: date,
      unit_price: up,
      unit_type: up !== null ? unitType : null,
      price: num(price),
      package_size: num(size),
      package_unit: num(size) !== null ? sizeUnit : null,
      product_name: productName.trim() || null,
    };
    const resp = await fetch("/api/v1/manual/prices", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (resp.ok) {
      const saved: ManualEntry = await resp.json();
      bumpDataRev();
      setMessage({
        ok: true,
        text: t(
          `Saved ${saved.unit_price.toFixed(2)} CZK / ${saved.unit_type} for ${saved.item_query}`,
          `Uloženo ${saved.unit_price.toFixed(2)} Kč / ${saved.unit_type} – ${saved.item_query}`
        ),
      });
      setUnitPrice("");
      setPrice("");
      setSize("");
      setProductName("");
      loadEntries();
    } else {
      setMessage({ ok: false, text: await errorText(resp) });
    }
  }

  async function remove(id: number) {
    const resp = await fetch(`/api/v1/manual/prices/${id}`, { method: "DELETE" });
    if (resp.ok) {
      bumpDataRev();
      loadEntries();
    }
  }

  const exact = results.some((r) => r.query === search.trim().toLowerCase());

  return (
    <div className="space-y-6">
      <h2 className="text-lg font-bold text-slate-900">{t("Add in-store prices", "Přidat ceny z obchodu")}</h2>

      <form onSubmit={submit} className="rounded-2xl border border-slate-200 bg-white p-5 space-y-5">
        <div className="grid md:grid-cols-2 gap-5">
          <div>
            <label htmlFor="manual-grocer" className={labelCls}>{t("Grocer", "Obchod")}</label>
            <select id="manual-grocer" name="grocer_id" className={inputCls} value={grocerId ?? ""} onChange={(e) => setGrocerId(Number(e.target.value))}>
              {grocers.length === 0 && <option value="">{t("No grocers yet", "Zatím žádné obchody")}</option>}
              {grocers.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
            <div className="flex gap-2 mt-2">
              <input
                id="manual-new-grocer"
                name="new_grocer"
                aria-label={t("New grocer name", "Název nového obchodu")}
                className={inputCls}
                placeholder={t("New grocer, e.g. Albert", "Nový obchod, např. Albert")}
                value={newGrocer}
                onChange={(e) => setNewGrocer(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    createGrocer();
                  }
                }}
              />
              <button type="button" onClick={createGrocer} className="px-3 rounded-lg border border-slate-200 text-sm hover:bg-slate-50 cursor-pointer">
                {t("Add", "Přidat")}
              </button>
            </div>
          </div>

          <div>
            <label htmlFor="manual-product-search" className={labelCls}>{t("Product", "Produkt")}</label>
            <input
              id="manual-product-search"
              name="product_search"
              className={inputCls}
              placeholder={t("Search tracked products…", "Hledat produkty…")}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            {results.length > 0 && (
              <ul className="mt-1 rounded-lg border border-slate-200 divide-y divide-slate-100 text-sm max-h-48 overflow-auto">
                {results.map((r) => (
                  <li key={r.query}>
                    <button
                      type="button"
                      className="w-full text-left px-3 py-1.5 hover:bg-indigo-50 cursor-pointer"
                      onClick={() => {
                        setItem(r.query);
                        setSearch("");
                      }}
                    >
                      {r.query} <span className="text-xs text-slate-400">{r.category}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {search.trim() && !exact && (
              <div className="mt-2 flex gap-2 items-center text-xs">
                <span className="text-slate-500">{t("Not found?", "Nenalezeno?")}</span>
                <select
                  id="manual-new-item-category"
                  name="new_item_category"
                  aria-label={t("Category for new item", "Kategorie nové položky")}
                  className="rounded-lg border border-slate-200 px-2 py-1"
                  value={newItemCategory}
                  onChange={(e) => setNewItemCategory(e.target.value)}
                >
                  {categories.map((c) => (
                    <option key={c.category} value={c.category}>
                      {c.display_name}
                    </option>
                  ))}
                  {!categories.some((c) => c.category === "other") && <option value="other">Other</option>}
                </select>
                <button
                  type="button"
                  className="px-2 py-1 rounded-lg bg-indigo-600 text-white cursor-pointer"
                  onClick={() => createItem(search.trim())}
                >
                  {t(`Add "${search.trim()}"`, `Přidat "${search.trim()}"`)}
                </button>
              </div>
            )}
            <p className="mt-2 text-sm text-slate-700">
              {t("Selected:", "Vybráno:")} <span className="font-semibold">{item || "—"}</span>
            </p>
          </div>
        </div>

        <div className="grid md:grid-cols-4 gap-4">
          <div>
            <label htmlFor="manual-date" className={labelCls}>{t("Date", "Datum")}</label>
            <input id="manual-date" name="recorded_on" type="date" className={inputCls} value={date} max={today()} onChange={(e) => setDate(e.target.value)} />
          </div>
          <div>
            <label htmlFor="manual-unit-price" className={labelCls}>{t("Price per unit (CZK)", "Cena za jednotku (Kč)")}</label>
            <div className="flex gap-2">
              <input id="manual-unit-price" name="unit_price" className={inputCls} inputMode="decimal" value={unitPrice} onChange={(e) => setUnitPrice(e.target.value)} placeholder="e.g. 89.90" />
              <select id="manual-unit-type" name="unit_type" aria-label={t("Unit type", "Jednotka")} className="rounded-lg border border-slate-200 px-2 text-sm" value={unitType} onChange={(e) => setUnitType(e.target.value)}>
                <option value="kg">/ kg</option>
                <option value="l">/ l</option>
                <option value="pcs">/ pcs</option>
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="manual-shelf-price" className={labelCls}>{t("…or shelf price (CZK)", "…nebo cena balení (Kč)")}</label>
            <input id="manual-shelf-price" name="price" className={inputCls} inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} placeholder="e.g. 29.90" />
          </div>
          <div>
            <label htmlFor="manual-package-size" className={labelCls}>{t("Package size", "Velikost balení")}</label>
            <div className="flex gap-2">
              <input id="manual-package-size" name="package_size" className={inputCls} inputMode="decimal" value={size} onChange={(e) => setSize(e.target.value)} placeholder="e.g. 500" />
              <select id="manual-package-unit" name="package_unit" aria-label={t("Package unit", "Jednotka balení")} className="rounded-lg border border-slate-200 px-2 text-sm" value={sizeUnit} onChange={(e) => setSizeUnit(e.target.value)}>
                {["g", "kg", "ml", "l", "pcs"].map((u) => (
                  <option key={u}>{u}</option>
                ))}
              </select>
            </div>
          </div>
        </div>
        <p className="text-xs text-slate-500">
          {t(
            "A price per unit takes precedence; otherwise it is calculated from the shelf price and package size.",
            "Cena za jednotku má přednost; jinak se vypočítá z ceny balení a jeho velikosti."
          )}
          {inferred && <span className="ml-2 font-semibold text-slate-800">→ {inferred}</span>}
        </p>

        <div className="grid md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="manual-product-name" className={labelCls}>{t("Product name on the label (optional)", "Název na etiketě (volitelné)")}</label>
            <input id="manual-product-name" name="product_name" className={inputCls} value={productName} onChange={(e) => setProductName(e.target.value)} />
          </div>
        </div>

        <div className="flex items-center gap-4">
          <button type="submit" className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium cursor-pointer">
            {t("Save price", "Uložit cenu")}
          </button>
          {message && <span className={`text-sm ${message.ok ? "text-emerald-700" : "text-red-600"}`}>{message.text}</span>}
        </div>
      </form>

      <div className="rounded-2xl border border-slate-200 bg-white p-5">
        <h3 className="text-sm font-semibold text-slate-800 mb-3">{t("Recent entries", "Poslední záznamy")}</h3>
        <table className="w-full text-sm">
          <tbody>
            {entries.map((e) => (
              <tr key={e.id} className="border-t border-slate-100">
                <td className="py-1.5 text-slate-500">{e.recorded_on}</td>
                <td>{e.grocer}</td>
                <td>{e.item_query}</td>
                <td className="text-right">
                  {e.unit_price.toFixed(2)} / {e.unit_type}
                </td>
                <td className="text-right">
                  <button type="button" onClick={() => remove(e.id)} className="text-xs text-red-600 hover:underline cursor-pointer">
                    {t("Delete", "Smazat")}
                  </button>
                </td>
              </tr>
            ))}
            {entries.length === 0 && (
              <tr>
                <td className="text-slate-400 py-2">{t("Nothing entered yet", "Zatím nic")}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
