import { useCallback, useEffect, useState } from "react";
import { useLang } from "../i18n";

interface Item {
  store: string;
  product_id: string;
  name: string;
  brand: string | null;
  category: string[];
  ingredients: string | null;
  url: string;
  images: string[];
  type: string | null;
  status: string;
  reason: string;
  labels: Record<string, string>;
  needs_recheck: boolean;
}
interface Options {
  types: string[];
  labels_for_type: Record<string, string[]>;
}
interface Summary {
  queue: number;
  manual: number;
  not_tracked: number;
  types: Record<string, number>;
}
interface Backup {
  destination: string | null;
  succeeded_at: string | null;
  ok: boolean | null;
  message: string;
}
interface StoreImport {
  succeeded_at: string | null;
  ok: boolean | null;
  error: string;
  added: number;
  waiting: number;
  not_listed: number;
  failed_categories: string[];
}
interface HistoryEntry {
  changed_at: string;
  old_type: string | null;
  new_type: string | null;
  new_status: string;
  labels: string[];
}

const PAGE = 20;
// No answer yet, which is different from the answer "not tracked" ("")
const UNSET = "?";
const isWaiting = (i: Item) => i.status === "needs_review" || i.needs_recheck;
const inputCls = "rounded-lg border border-slate-200 px-3 py-2 text-sm bg-white";
const buttonCls = "px-3 py-1.5 rounded-lg border border-slate-200 text-sm hover:bg-slate-50 cursor-pointer disabled:opacity-40";
const productPath = (i: Item) => `/api/v1/review/products/${i.store}/${encodeURIComponent(i.product_id)}`;

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  const data = await resp.json().catch(() => null);
  if (!resp.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${resp.status})`);
  return data as T;
}

function ProductCard({ item, options, onSaved }: { item: Item; options: Options; onSaved: (i: Item) => void }) {
  const { t } = useLang();
  const [type, setType] = useState(item.type ?? (item.status === "needs_review" ? UNSET : ""));
  const [labels, setLabels] = useState<string[]>(Object.keys(item.labels));
  const [photo, setPhoto] = useState(0);
  const [history, setHistory] = useState<HistoryEntry[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const offered = [...new Set([...(options.labels_for_type[type] ?? []), ...labels])];

  async function send(init: RequestInit) {
    setBusy(true);
    setError("");
    try {
      const saved = await getJson<Item>(productPath(item), init);
      setType(saved.type ?? "");
      setLabels(Object.keys(saved.labels));
      setHistory(null);
      onSaved(saved);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const save = () =>
    send({
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: type || null, labels: type ? labels : [] }),
    });

  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-4 flex flex-col sm:flex-row gap-4">
      <div className="sm:w-40 shrink-0">
        {item.images[photo] ? (
          <a href={item.images[photo]} target="_blank" rel="noopener noreferrer">
            <img src={item.images[photo]} alt={item.name} loading="lazy" className="w-full h-40 object-contain" />
          </a>
        ) : (
          <div className="h-40 flex items-center justify-center text-xs text-slate-400">{t("No photo", "Bez fotky")}</div>
        )}
        {item.images.length > 1 && (
          <button type="button" className={`${buttonCls} w-full mt-1`} onClick={() => setPhoto((photo + 1) % item.images.length)}>
            {t("Next photo", "Další fotka")} {photo + 1}/{item.images.length}
          </button>
        )}
      </div>

      <div className="flex-1 min-w-0 space-y-2">
        <div>
          <a href={item.url} target="_blank" rel="noopener noreferrer" className="font-semibold text-slate-900 hover:underline">
            {item.name}
          </a>
          <p className="text-xs text-slate-500">
            {item.store} · {item.category.join(" › ")}
          </p>
        </div>
        <p className="text-xs text-slate-600">
          <span className="font-medium">{item.status}</span>: {item.reason}
          {item.needs_recheck && (
            <span className="ml-2 text-amber-700 font-medium">
              {t("The store changed this product. Check it again.", "Obchod produkt změnil. Zkontrolujte znovu.")}
            </span>
          )}
        </p>
        {item.ingredients && (
          <details className="text-xs text-slate-600">
            <summary className="cursor-pointer">{t("Ingredients", "Složení")}</summary>
            <p className="mt-1">{item.ingredients}</p>
          </details>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <select
            className={inputCls}
            aria-label={t("Type", "Typ")}
            value={type}
            onChange={(e) => {
              const next = e.target.value;
              setType(next);
              // Labels that make no sense for the new type are dropped
              setLabels((cur) => cur.filter((l) => (options.labels_for_type[next] ?? []).includes(l)));
            }}
          >
            {type === UNSET && (
              <option value={UNSET} disabled>
                {t("Choose a type…", "Vyberte typ…")}
              </option>
            )}
            <option value="">{t("Not tracked", "Nesledovat")}</option>
            {options.types.map((o) => (
              <option key={o} value={o}>
                {o}
              </option>
            ))}
          </select>
          <button type="button" disabled={busy || type === UNSET} onClick={save} className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium cursor-pointer disabled:opacity-40">
            {item.status === "manual" ? t("Save", "Uložit") : t("Confirm", "Potvrdit")}
          </button>
          {item.status === "manual" && (
            <button type="button" disabled={busy} className={buttonCls} onClick={() => send({ method: "DELETE" })}>
              {t("Back to automatic", "Vrátit na automatické")}
            </button>
          )}
          <button
            type="button"
            className={buttonCls}
            onClick={async () => {
              if (history) return setHistory(null);
              try {
                setHistory(await getJson<HistoryEntry[]>(`${productPath(item)}/history`));
              } catch (e) {
                setError((e as Error).message);
              }
            }}
          >
            {t("History", "Historie")}
          </button>
        </div>

        {type && offered.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {offered.map((label) => {
              const on = labels.includes(label);
              return (
                <button
                  key={label}
                  type="button"
                  aria-pressed={on}
                  title={item.labels[label]}
                  onClick={() => setLabels(on ? labels.filter((l) => l !== label) : [...labels, label])}
                  className={`px-2 py-0.5 rounded-full border text-xs cursor-pointer ${
                    on ? "bg-indigo-600 border-indigo-600 text-white" : "border-slate-200 text-slate-500"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>
        )}

        {history && (
          <ul className="text-xs text-slate-500 space-y-0.5">
            {history.map((h, n) => (
              <li key={n}>
                {h.changed_at.slice(0, 16).replace("T", " ")} · {h.new_status} · {h.old_type ?? "—"} → {h.new_type ?? "—"} ·{" "}
                {h.labels.join(", ")}
              </li>
            ))}
          </ul>
        )}
        {error && <p className="text-sm text-red-600">{error}</p>}
      </div>
    </article>
  );
}

export function ReviewView() {
  const { t } = useLang();
  const [mode, setMode] = useState<"queue" | "audit">("queue");
  const [options, setOptions] = useState<Options | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [backup, setBackup] = useState<Backup | null>(null);
  const [imports, setImports] = useState<Record<string, StoreImport>>({});
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [sample, setSample] = useState(0);
  const [reload, setReload] = useState(0);
  const [page, setPage] = useState<{ total: number; items: Item[] }>({ total: 0, items: [] });
  const [error, setError] = useState("");

  const loadSummary = useCallback(() => {
    getJson<Summary>("/api/v1/review/summary").then(setSummary).catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    getJson<Options>("/api/v1/review/options").then(setOptions).catch((e: Error) => setError(e.message));
    getJson<Backup>("/api/v1/review/backup").then(setBackup).catch((e: Error) => setError(e.message));
    getJson<{ stores: Record<string, StoreImport> }>("/api/v1/review/import")
      .then((d) => setImports(d.stores))
      .catch((e: Error) => setError(e.message));
    loadSummary();
  }, [loadSummary]);

  useEffect(() => {
    const params = new URLSearchParams({ limit: String(PAGE), offset: String(offset), q: query });
    if (mode === "queue") params.set("queue", "true");
    else {
      if (type) params.set("type", type);
      if (status) params.set("status", status);
      if (sample) params.set("sample", "true");
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      getJson<{ total: number; items: Item[] }>(`/api/v1/review/products?${params}`, { signal: controller.signal })
        .then((d) => {
          setPage(d);
          setError("");
        })
        .catch((e: Error) => e.name !== "AbortError" && setError(e.message));
    }, 200);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [mode, type, status, query, offset, sample, reload]);

  function change(apply: () => void) {
    apply();
    setOffset(0);
    setSample(0);
  }

  // Answered products leave the queue, so the next page starts after the ones still waiting
  function nextPage() {
    const step = mode === "queue" ? page.items.filter(isWaiting).length : page.items.length;
    setOffset(offset + step);
    setReload((n) => n + 1);
    window.scrollTo({ top: 0 });
  }

  async function backUpNow() {
    try {
      setBackup(await getJson<Backup>("/api/v1/review/backup", { method: "POST" }));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const tabCls = (on: boolean) =>
    `px-3 py-1.5 rounded-md text-sm font-medium cursor-pointer ${on ? "bg-indigo-600 text-white" : "text-slate-600"}`;

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-bold text-slate-900">{t("Product review", "Kontrola produktů")}</h2>

      {backup && (
        <div
          className={`rounded-lg border px-3 py-2 text-xs flex flex-wrap items-center gap-3 ${
            backup.destination && backup.ok !== false ? "border-slate-200 text-slate-600" : "border-amber-300 bg-amber-50 text-amber-800"
          }`}
        >
          <span>
            {!backup.destination
              ? t("Nothing is backed up off this server: no destination is set.", "Nic se nezálohuje mimo server: není nastaven cíl.")
              : backup.ok === false
                ? `${t("The last backup failed", "Poslední záloha selhala")}: ${backup.message}`
                : backup.succeeded_at
                  ? `${t("Last backup", "Poslední záloha")}: ${new Date(backup.succeeded_at).toLocaleString()}`
                  : t("No backup yet.", "Zatím žádná záloha.")}
          </span>
          {backup.destination && (
            <button type="button" className={buttonCls} onClick={backUpNow}>
              {t("Back up now", "Zálohovat teď")}
            </button>
          )}
        </div>
      )}

      {Object.entries(imports).map(([store, last]) => (
        <div
          key={store}
          className={`rounded-lg border px-3 py-2 text-xs ${
            last.ok === false || last.failed_categories.length ? "border-amber-300 bg-amber-50 text-amber-800" : "border-slate-200 text-slate-600"
          }`}
        >
          {store === "rohlik" ? "Rohlík" : "Košík"}:{" "}
          {last.ok === false && `${t("the last import of new products failed", "poslední import nových produktů selhal")}: ${last.error}. `}
          {last.succeeded_at
            ? [
                `${t("new products last imported", "nové produkty naposledy načteny")} ${new Date(last.succeeded_at).toLocaleString()}`,
                `${last.added} ${t("added", "přidáno")}`,
                last.waiting > 0 && `${last.waiting} ${t("left for tomorrow", "zbývá na zítra")}`,
                `${last.not_listed} ${t("no longer listed by the store", "obchod už nenabízí")}`,
                last.failed_categories.length > 0 &&
                  `${t("categories skipped", "vynechané kategorie")}: ${last.failed_categories.join("; ")}`,
              ]
                .filter(Boolean)
                .join(" · ")
            : t("new products not imported yet", "nové produkty zatím nenačteny")}
        </div>
      ))}

      <div className="inline-flex rounded-lg border border-slate-200 p-0.5 bg-slate-50">
        <button type="button" className={tabCls(mode === "queue")} onClick={() => change(() => setMode("queue"))}>
          {t("Needs review", "Ke kontrole")} {summary ? `(${summary.queue})` : ""}
        </button>
        <button type="button" className={tabCls(mode === "audit")} onClick={() => change(() => setMode("audit"))}>
          {t("Audit", "Audit")}
        </button>
      </div>

      <div className="flex flex-wrap gap-2 items-center">
        <input className={inputCls} placeholder={t("Filter by name", "Filtrovat podle názvu")} value={query} onChange={(e) => change(() => setQuery(e.target.value))} />
        {mode === "audit" && (
          <>
            <select className={inputCls} aria-label={t("Type", "Typ")} value={type} onChange={(e) => change(() => setType(e.target.value))}>
              <option value="">{t("All types", "Všechny typy")}</option>
              {Object.entries(summary?.types ?? {})
                .sort()
                .map(([name, count]) => (
                  <option key={name} value={name}>
                    {name} ({count})
                  </option>
                ))}
            </select>
            <select className={inputCls} aria-label={t("Status", "Stav")} value={status} onChange={(e) => change(() => setStatus(e.target.value))}>
              <option value="">{t("Any status", "Jakýkoli stav")}</option>
              <option value="automatic">automatic</option>
              <option value="manual">manual ({summary?.manual ?? 0})</option>
              <option value="not_tracked">not_tracked ({summary?.not_tracked ?? 0})</option>
              <option value="needs_review">needs_review</option>
            </select>
            <button type="button" className={buttonCls} onClick={() => setSample((n) => n + 1)}>
              {t("Random sample", "Náhodný vzorek")}
            </button>
          </>
        )}
      </div>

      {error && <p className="text-sm text-red-600">{error}</p>}

      {options &&
        page.items.map((item) => (
          // Saved cards stay in place until the list is reloaded, so a slip can be corrected
          <ProductCard
            key={`${item.store}:${item.product_id}`}
            item={item}
            options={options}
            onSaved={(saved) => {
              setPage((p) => ({
                ...p,
                items: p.items.map((i) => (i.store === saved.store && i.product_id === saved.product_id ? saved : i)),
              }));
              loadSummary();
            }}
          />
        ))}

      {page.total === 0 && !error && (
        <p className="text-sm text-slate-500">
          {mode === "queue" ? t("Nothing is waiting for review.", "Nic nečeká na kontrolu.") : t("No products match.", "Žádné produkty.")}
        </p>
      )}

      {!(mode === "audit" && sample > 0) && page.total > 0 && (
        <div className="flex items-center gap-3 text-sm text-slate-600">
          <button type="button" className={buttonCls} disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
            {t("Previous", "Předchozí")}
          </button>
          <span>
            {offset + 1}–{Math.min(offset + PAGE, page.total)} / {page.total}
          </span>
          <button type="button" className={buttonCls} disabled={offset + page.items.length >= page.total} onClick={nextPage}>
            {t("Next", "Další")}
          </button>
        </div>
      )}
    </div>
  );
}
