import { useEffect, useMemo, useState } from "react";
import { ChevronRight, Search, X } from "lucide-react";
import { getDataRev } from "../api";
import { useLang, useMoney } from "../i18n";
import {
  Brush,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

interface CategoryRow {
  category: string;
  display_name: string;
  item_count: number;
  avg_rohlik_unit_price: number | null;
  avg_kosik_unit_price: number | null;
  blended_avg_unit_price: number | null;
  avg_bio_unit_price: number | null;
  avg_csu_unit_price: number | null;
  avg_bls_unit_price: number | null;
  manual_unit_prices?: Record<string, number>;
  wow_change_pct: number | null;
}

interface SeriesPoint {
  recorded_at: string;
  ts: number;
  avg_rohlik: number | null;
  avg_kosik: number | null;
  blended_avg: number | null;
  avg_bio: number | null;
  avg_csu: number | null;
  avg_bls: number | null;
  manual?: Record<string, number>;
  [manualKey: `manual:${string}`]: number | null | undefined;
}

const MANUAL_COLORS = ["#dc2626", "#0891b2", "#be185d", "#65a30d", "#9333ea", "#ea580c"];

interface TrackedItem {
  query: string;
  query_cs?: string | null;
  category?: string | null;
  latest_rohlik_unit_price?: number | null;
  latest_kosik_unit_price?: number | null;
  latest_unit_type?: string | null;
}

function stripAccents(str: string): string {
  return str.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function parseTimestamp(recordedAt: string): number {
  const normalized = recordedAt.includes("T") ? recordedAt : recordedAt.replace(" ", "T");
  const parsed = Date.parse(normalized);
  return Number.isFinite(parsed) ? parsed : 0;
}

export function TrendsView({ onSelectItem }: { onSelectItem?: (query: string) => void }) {
  const { lang, t } = useLang();
  const { unitName } = useMoney();
  const locale = lang === "cs" ? "cs-CZ" : "en-GB";

  const [mode, setMode] = useState<"comparison" | "generic">("comparison");
  const [normalizeByIncome, setNormalizeByIncome] = useState(false);
  const [rebaseIndex, setRebaseIndex] = useState(false);
  const [granularity, setGranularity] = useState<"daily" | "monthly">("daily");
  const [days, setDays] = useState("3650");
  const [categories, setCategories] = useState<CategoryRow[]>([]);
  const [selectedCategory, setSelectedCategory] = useState("overall");
  const [seriesPoints, setSeriesPoints] = useState<SeriesPoint[]>([]);
  const [zoomRange, setZoomRange] = useState<[number, number] | null>(null);
  const [dragStart, setDragStart] = useState<number | null>(null);
  const [dragEnd, setDragEnd] = useState<number | null>(null);
  const [inspectedPoint, setInspectedPoint] = useState<SeriesPoint | null>(null);
  const [stats, setStats] = useState<{
    tracked_items_count?: number;
    total_snapshots?: number;
    last_recorded_at?: string;
  }>({});
  const [items, setItems] = useState<TrackedItem[]>([]);
  const [filterText, setFilterText] = useState("");

  // Load tracked watchlist items once on mount (instead of re-fetching on every chart control click)
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/v1/history/items", { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((iData) => {
        if (!iData) return;
        setStats(iData.stats || {});
        setItems(iData.items || []);
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  // Load category analytics only when mode or normalization changes
  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/v1/history/analytics?mode=${mode}&normalize_by_income=${normalizeByIncome}&rev=${getDataRev()}`, {
      signal: controller.signal,
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((aData) => {
        if (!aData) return;
        setCategories([aData.overall, ...(aData.categories || [])]);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [mode, normalizeByIncome]);

  // Load chart series when chart parameters change
  useEffect(() => {
    const controller = new AbortController();
    fetch(
      `/api/v1/history/analytics/series?category=${encodeURIComponent(selectedCategory)}&days=${days}&mode=${mode}&normalize_by_income=${normalizeByIncome}&rebase_index=${rebaseIndex}&granularity=${granularity}&rev=${getDataRev()}`,
      { signal: controller.signal }
    )
      .then((r) => (r.ok ? r.json() : null))
      .then((sData) => {
        if (!sData) return;
        const pts: SeriesPoint[] = (sData.points || [])
          .map((pt: SeriesPoint) => ({
            ...pt,
            ts: parseTimestamp(pt.recorded_at),
            ...Object.fromEntries(Object.entries(pt.manual || {}).map(([name, v]) => [`manual:${name}`, v])),
          }))
          .sort((a: SeriesPoint, b: SeriesPoint) => a.ts - b.ts);
        setSeriesPoints(pts);
        setZoomRange(null);
        setInspectedPoint(null);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [selectedCategory, mode, normalizeByIncome, days, rebaseIndex, granularity]);

  const manualGrocers = useMemo(
    () => Array.from(new Set(seriesPoints.flatMap((pt) => Object.keys(pt.manual || {})))).sort(),
    [seriesPoints]
  );
  const activeMeta = categories.find((c) => c.category === selectedCategory) || categories[0];

  const fmtVal = (v: number | null | undefined) =>
    v !== null && v !== undefined
      ? normalizeByIncome
        ? `${v.toFixed(4)}%`
        : `${v.toFixed(2)} CZK`
      : "—";

  const formatAxisDate = (ts: number) => {
    if (!Number.isFinite(ts) || ts <= 0) return "";
    return new Date(ts).toLocaleDateString(locale, { month: "short", year: "2-digit" });
  };

  const formatTooltipDate = (ts: number) => {
    if (!Number.isFinite(ts) || ts <= 0) return "";
    return new Date(ts).toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" });
  };

  const formatLastCheck = (raw?: string) => {
    if (!raw) return "—";
    const ts = parseTimestamp(raw);
    if (!ts) return raw;
    return new Date(ts).toLocaleString(locale, {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  };

  // True filtering (not just re-ordering) across English name, Czech name, and category
  const filteredItems = useMemo(() => {
    const base = items.filter((it) => selectedCategory === "overall" || it.category === selectedCategory);
    const q = stripAccents(filterText.trim());
    if (!q) return base;
    const tokens = q.split(/\s+/).filter(Boolean);
    const matched = base.filter((it) => {
      const hay = `${stripAccents(it.query)} ${stripAccents(it.query_cs || "")} ${stripAccents(it.category || "")}`;
      return tokens.every((tok) => hay.includes(tok));
    });
    return matched.sort((a, b) => {
      const score = (it: TrackedItem) => {
        const en = stripAccents(it.query);
        const cs = stripAccents(it.query_cs || "");
        if (en === q || cs === q) return 4;
        if (en.startsWith(q) || cs.startsWith(q)) return 3;
        if (en.includes(q) || cs.includes(q)) return 2;
        return 1;
      };
      return score(b) - score(a) || a.query.localeCompare(b.query);
    });
  }, [items, selectedCategory, filterText]);

  const extendedPoints = useMemo(() => {
    const onlineKeys: Array<keyof SeriesPoint> = ["blended_avg", "avg_rohlik", "avg_kosik", "avg_bio"];
    const earliestOnline: Partial<Record<keyof SeriesPoint, number>> = {};
    const firstIdx: Partial<Record<keyof SeriesPoint, number>> = {};
    for (const key of onlineKeys) {
      const idx = seriesPoints.findIndex((pt) => pt[key] !== null && pt[key] !== undefined);
      firstIdx[key] = idx;
      if (idx >= 0 && typeof seriesPoints[idx][key] === "number") {
        earliestOnline[key] = seriesPoints[idx][key] as number;
      }
    }
    return seriesPoints.map((pt, idx) => {
      const copy = { ...pt };
      for (const key of onlineKeys) {
        const fi = firstIdx[key] ?? -1;
        if (fi > 0 && idx < fi && copy[key] === null && earliestOnline[key] !== undefined) {
          (copy[key] as number | null) = earliestOnline[key]!;
        }
      }
      return copy;
    });
  }, [seriesPoints]);

  const visiblePoints = zoomRange ? extendedPoints.slice(zoomRange[0], zoomRange[1] + 1) : extendedPoints;
  const bothMarketStartIdx = extendedPoints.findIndex(
    (pt) => pt.avg_csu !== null && pt.avg_csu !== undefined && pt.avg_bls !== null && pt.avg_bls !== undefined
  );
  const defaultBrushStart = bothMarketStartIdx >= 0 ? bothMarketStartIdx : 0;

  return (
    <div className="space-y-5">
      {/* Top KPIs */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div className="grid grid-cols-3 gap-4 sm:flex sm:flex-wrap sm:gap-8 w-full sm:w-auto">
          <div>
            <div className="text-[11px] font-semibold uppercase text-slate-400">
              {t("Tracked Groceries", "Sledované položky")}
            </div>
            <div className="text-xl font-bold text-slate-900 tabular-nums">
              {stats.tracked_items_count != null ? stats.tracked_items_count.toLocaleString(locale) : "—"}
            </div>
          </div>
          <div>
            <div className="text-[11px] font-semibold uppercase text-slate-400">
              {t("Snapshots", "Záznamy")}
            </div>
            <div className="text-xl font-bold text-slate-900 tabular-nums">
              {stats.total_snapshots != null ? stats.total_snapshots.toLocaleString(locale) : "—"}
            </div>
          </div>
          <div>
            <div className="text-[11px] font-semibold uppercase text-slate-400">
              {t("Last Check", "Poslední kontrola")}
            </div>
            <div className="text-sm font-semibold text-slate-700 mt-1 tabular-nums">
              {formatLastCheck(stats.last_recorded_at)}
            </div>
          </div>
        </div>
      </div>

      {/* Mobile compact category & mode bar (keeps chart above the fold on phones) */}
      <div className="lg:hidden rounded-2xl border border-slate-200 bg-white p-3.5 shadow-xs space-y-2.5">
        <div className="flex items-center gap-2">
          <label htmlFor="trends-mobile-category" className="sr-only">
            {t("Category", "Kategorie")}
          </label>
          <select
            id="trends-mobile-category"
            name="category"
            value={selectedCategory}
            onChange={(e) => setSelectedCategory(e.target.value)}
            className="flex-1 min-w-0 h-10 px-3 rounded-xl border border-slate-300 bg-white text-sm font-medium text-slate-900"
          >
            {categories.map((row) => (
              <option key={row.category} value={row.category}>
                {row.display_name} ({row.item_count})
              </option>
            ))}
          </select>
          <div className="inline-flex rounded-xl border border-slate-200 p-0.5 text-xs bg-slate-50 shrink-0">
            <button
              type="button"
              onClick={() => setMode("comparison")}
              className={`px-2.5 py-1.5 rounded-lg font-medium cursor-pointer ${
                mode === "comparison" ? "bg-indigo-600 text-white" : "text-slate-600"
              }`}
            >
              {t("Compare", "Srovnání")}
            </button>
            <button
              type="button"
              onClick={() => setMode("generic")}
              className={`px-2.5 py-1.5 rounded-lg font-medium cursor-pointer ${
                mode === "generic" ? "bg-indigo-600 text-white" : "text-slate-600"
              }`}
            >
              {t("All", "Vše")}
            </button>
          </div>
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1.5">
          <label htmlFor="trends-mobile-norm" className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              id="trends-mobile-norm"
              name="normalizeByIncomeMobile"
              type="checkbox"
              checked={normalizeByIncome}
              onChange={(e) => setNormalizeByIncome(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600"
            />
            <span>{t("Normalize by Income", "Normalizovat příjmem")}</span>
          </label>
          <label htmlFor="trends-mobile-rebase" className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              id="trends-mobile-rebase"
              name="rebaseIndexMobile"
              type="checkbox"
              checked={rebaseIndex}
              onChange={(e) => setRebaseIndex(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600"
            />
            <span>{t("Inflation Index (100)", "Index inflace (100)")}</span>
          </label>
        </div>
      </div>

      {/* Main Analytics Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Desktop Category Selector */}
        <aside className="hidden lg:block lg:col-span-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">{t("Categories", "Kategorie")}</h3>
            <div className="inline-flex rounded-lg border border-slate-200 p-0.5 text-xs bg-slate-50">
              <button
                type="button"
                onClick={() => setMode("comparison")}
                className={`px-2.5 py-1 rounded-md font-medium cursor-pointer ${
                  mode === "comparison" ? "bg-indigo-600 text-white" : "text-slate-600"
                }`}
              >
                Comparison
              </button>
              <button
                type="button"
                onClick={() => setMode("generic")}
                className={`px-2.5 py-1 rounded-md font-medium cursor-pointer ${
                  mode === "generic" ? "bg-indigo-600 text-white" : "text-slate-600"
                }`}
              >
                Generic
              </button>
            </div>
          </div>

          <label htmlFor="trends-desktop-norm" className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              id="trends-desktop-norm"
              name="normalizeByIncome"
              type="checkbox"
              checked={normalizeByIncome}
              onChange={(e) => setNormalizeByIncome(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600"
            />
            <span>Normalize by Median Income (CZ vs. Midwest US)</span>
          </label>
          <label htmlFor="trends-desktop-rebase" className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              id="trends-desktop-rebase"
              name="rebaseIndex"
              type="checkbox"
              checked={rebaseIndex}
              onChange={(e) => setRebaseIndex(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600"
            />
            <span>Relative Inflation Mode (Base = 100)</span>
          </label>

          <div className="max-h-80 overflow-y-auto space-y-1 pr-1">
            {categories.map((row) => {
              const active = row.category === selectedCategory;
              return (
                <button
                  key={row.category}
                  type="button"
                  onClick={() => setSelectedCategory(row.category)}
                  className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-lg text-xs text-left transition cursor-pointer ${
                    active
                      ? "bg-indigo-50 text-indigo-900 font-semibold border border-indigo-200"
                      : "hover:bg-slate-50 text-slate-700 border border-transparent"
                  }`}
                >
                  <span className="truncate">
                    {row.display_name} ({row.item_count})
                  </span>
                  <span className="text-slate-500 whitespace-nowrap shrink-0 tabular-nums">
                    {row.blended_avg_unit_price !== null
                      ? normalizeByIncome
                        ? `${row.blended_avg_unit_price.toFixed(3)}%`
                        : `${row.blended_avg_unit_price.toFixed(1)} CZK`
                      : "—"}
                  </span>
                </button>
              );
            })}
          </div>
        </aside>

        {/* Chart & KPIs */}
        <div className="lg:col-span-8 rounded-2xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                {activeMeta?.display_name || "Overall"}
              </h2>
              <p className="text-xs text-slate-500">
                {mode === "comparison"
                  ? "Comparison mode: Rohlík ∩ Košík & ČSÚ ∩ US BLS"
                  : "Generic mode: all available items per source"}
                {normalizeByIncome ? " • Normalized as % of monthly median income" : ""}
                {rebaseIndex ? " • Rebased to Index 100 at start of window" : ""}
              </p>
            </div>
            <div className="flex items-center gap-2">
              {zoomRange && (
                <button
                  type="button"
                  onClick={() => setZoomRange(null)}
                  className="text-xs px-2.5 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50 text-indigo-700 font-medium cursor-pointer"
                >
                  {t("Reset Zoom", "Zrušit přiblížení")}
                </button>
              )}
              <select
                id="trends-granularity"
                name="granularity"
                aria-label={t("Granularity", "Rozlišení")}
                value={granularity}
                onChange={(e) => setGranularity(e.target.value as "daily" | "monthly")}
                className="text-xs px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
              >
                <option value="daily">{t("Daily", "Denně")}</option>
                <option value="monthly">{t("Monthly", "Měsíčně")}</option>
              </select>
              <select
                id="trends-days"
                name="days"
                aria-label={t("Time window", "Časové období")}
                value={days}
                onChange={(e) => setDays(e.target.value)}
                className="text-xs px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
              >
                <option value="90">{t("Last 3 months", "Poslední 3 měsíce")}</option>
                <option value="365">{t("Last 12 months", "Posledních 12 měsíců")}</option>
                <option value="730">{t("Last 24 months", "Posledních 24 měsíců")}</option>
                <option value="3650">{t("All time", "Celá historie")}</option>
              </select>
            </div>
          </div>

          {activeMeta && (
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2 text-xs">
              <KpiPill label="Blended" value={fmtVal(activeMeta.blended_avg_unit_price)} />
              <KpiPill label="Rohlík" value={fmtVal(activeMeta.avg_rohlik_unit_price)} />
              <KpiPill label="Košík" value={fmtVal(activeMeta.avg_kosik_unit_price)} />
              <KpiPill label="BIO" value={fmtVal(activeMeta.avg_bio_unit_price)} />
              <KpiPill label="ČSÚ Avg" value={fmtVal(activeMeta.avg_csu_unit_price)} />
              <KpiPill label="US BLS" value={fmtVal(activeMeta.avg_bls_unit_price)} />
              {Object.entries(activeMeta.manual_unit_prices || {}).map(([name, v]) => (
                <KpiPill key={name} label={name} value={fmtVal(v)} />
              ))}
            </div>
          )}

          <div className="h-72 sm:h-80 w-full select-none">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                data={visiblePoints}
                onMouseDown={(e) => {
                  if (e && typeof e.activeLabel === "number") setDragStart(e.activeLabel);
                }}
                onMouseMove={(e) => {
                  if (dragStart !== null && e && typeof e.activeLabel === "number") setDragEnd(e.activeLabel);
                }}
                onMouseUp={() => {
                  if (dragStart !== null && dragEnd !== null && dragStart !== dragEnd) {
                    const low = Math.min(dragStart, dragEnd);
                    const high = Math.max(dragStart, dragEnd);
                    const i1 = extendedPoints.findIndex((p) => p.ts >= low);
                    let i2 = extendedPoints.length - 1;
                    for (let i = extendedPoints.length - 1; i >= 0; i--) {
                      if (extendedPoints[i].ts <= high) {
                        i2 = i;
                        break;
                      }
                    }
                    if (i1 !== -1 && i2 > i1) {
                      setZoomRange([i1, i2]);
                    }
                  }
                  setDragStart(null);
                  setDragEnd(null);
                }}
                onClick={(e) => {
                  if (e && e.activePayload && e.activePayload.length > 0) {
                    setInspectedPoint(e.activePayload[0].payload as SeriesPoint);
                  }
                }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="ts"
                  type="number"
                  scale="time"
                  domain={["dataMin", "dataMax"]}
                  tickFormatter={formatAxisDate}
                  tick={{ fontSize: 11 }}
                />
                <YAxis domain={["auto", "auto"]} tick={{ fontSize: 11 }} width={52} />
                <Tooltip labelFormatter={(val) => formatTooltipDate(Number(val))} />
                <Legend wrapperStyle={{ fontSize: "11px" }} />
                <Line type="monotone" dataKey="blended_avg" name="Blended" stroke="#0f172a" strokeWidth={2} connectNulls dot={{ r: 2 }} activeDot={{ r: 5 }} />
                <Line type="monotone" dataKey="avg_rohlik" name="Rohlík" stroke="#16a34a" connectNulls dot={{ r: 2 }} activeDot={{ r: 5 }} />
                <Line type="monotone" dataKey="avg_kosik" name="Košík" stroke="#d97706" connectNulls dot={{ r: 2 }} activeDot={{ r: 5 }} />
                <Line type="monotone" dataKey="avg_bio" name="BIO" stroke="#7c3aed" strokeDasharray="4 4" connectNulls dot={{ r: 2 }} />
                <Line type="monotone" dataKey="avg_csu" name="ČSÚ Avg" stroke="#64748b" strokeDasharray="2 3" connectNulls dot={{ r: 2 }} activeDot={{ r: 5 }} />
                <Line type="monotone" dataKey="avg_bls" name="US BLS" stroke="#2563eb" strokeDasharray="4 4" connectNulls dot={{ r: 2 }} activeDot={{ r: 5 }} />
                {manualGrocers.map((name, i) => (
                  <Line
                    key={name}
                    type="monotone"
                    dataKey={`manual:${name}`}
                    name={name}
                    stroke={MANUAL_COLORS[i % MANUAL_COLORS.length]}
                    strokeWidth={2}
                    connectNulls
                    dot={{ r: 3 }}
                    activeDot={{ r: 5 }}
                  />
                ))}
                {dragStart !== null && dragEnd !== null && (
                  <ReferenceArea x1={dragStart} x2={dragEnd} strokeOpacity={0.3} fill="#6366f1" fillOpacity={0.15} />
                )}
                {!zoomRange && visiblePoints.length > 2 && (
                  <Brush
                    key={`${selectedCategory}-${mode}-${granularity}-${days}-${extendedPoints.length}`}
                    dataKey="ts"
                    tickFormatter={formatAxisDate}
                    ariaLabel={t("Date range selector", "Výběr časového období")}
                    height={22}
                    stroke="#6366f1"
                    startIndex={defaultBrushStart}
                    endIndex={Math.max(0, visiblePoints.length - 1)}
                  />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
          <p className="text-[11px] text-slate-400">
            {t(
              "Tip: Drag across the chart to zoom in, use the range slider, or click any point to inspect values.",
              "Tip: Tažením po grafu přiblížíte období, případně klikněte na libovolný bod."
            )}
          </p>
          {inspectedPoint && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-slate-800">{formatTooltipDate(inspectedPoint.ts)}</span>
              <div className="flex flex-wrap gap-3 text-slate-600 tabular-nums">
                <span>Blended: {inspectedPoint.blended_avg ?? "—"}</span>
                <span>Rohlík: {inspectedPoint.avg_rohlik ?? "—"}</span>
                <span>Košík: {inspectedPoint.avg_kosik ?? "—"}</span>
                <span>ČSÚ: {inspectedPoint.avg_csu ?? "—"}</span>
                <span>US BLS: {inspectedPoint.avg_bls ?? "—"}</span>
                {Object.entries(inspectedPoint.manual || {}).map(([name, v]) => (
                  <span key={name}>
                    {name}: {v}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Watchlist: Cards on Mobile, Table on Desktop */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-900">
            {t("Tracked Watchlist", "Sledované položky")} ({filteredItems.length})
          </h3>
          <div className="relative w-full sm:w-64">
            <Search aria-hidden className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="trends-watchlist-filter"
              name="watchlistFilter"
              type="text"
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              aria-label={t("Filter tracked groceries", "Filtrovat sledované položky")}
              placeholder={t("Filter groceries…", "Filtrovat položky…")}
              className="w-full h-9 pl-9 pr-8 rounded-lg border border-slate-300 text-sm sm:text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 outline-none"
            />
            {filterText && (
              <button
                type="button"
                onClick={() => setFilterText("")}
                aria-label={t("Clear filter", "Vymazat filtr")}
                className="w-7 h-7 absolute right-1 top-1/2 -translate-y-1/2 flex items-center justify-center text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>

        {filteredItems.length === 0 ? (
          <p className="py-8 text-center text-sm text-slate-500">
            {t("No tracked groceries match this filter.", "Tomuto filtru neodpovídá žádná sledovaná položka.")}
          </p>
        ) : (
          <>
            {/* Mobile stacked cards */}
            <ul className="sm:hidden divide-y divide-slate-100">
              {filteredItems.slice(0, 50).map((it) => {
                const unit = unitName(it.latest_unit_type || "kg");
                const r = it.latest_rohlik_unit_price;
                const k = it.latest_kosik_unit_price;
                const rohlikWins = r != null && (k == null || r <= k);
                const kosikWins = k != null && (r == null || k <= r);
                return (
                  <li key={it.query}>
                    <button
                      type="button"
                      onClick={() => onSelectItem?.(it.query)}
                      className="w-full py-2.5 flex items-center justify-between gap-3 text-left cursor-pointer"
                    >
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-slate-900 capitalize truncate">{it.query}</div>
                        <div className="text-xs text-slate-500 truncate">{it.query_cs || it.category || "—"}</div>
                      </div>
                      <div className="shrink-0 flex items-center gap-2">
                        <div className="text-right text-xs tabular-nums space-y-0.5">
                          <div className={rohlikWins ? "font-semibold text-emerald-800" : "text-slate-500"}>
                            R: {r != null ? `${r.toFixed(2)}/${unit}` : "—"}
                          </div>
                          <div className={kosikWins ? "font-semibold text-amber-800" : "text-slate-500"}>
                            K: {k != null ? `${k.toFixed(2)}/${unit}` : "—"}
                          </div>
                        </div>
                        {onSelectItem && <ChevronRight aria-hidden className="w-4 h-4 text-slate-400" />}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>

            {/* Desktop table */}
            <div className="hidden sm:block max-h-80 overflow-y-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead className="sticky top-0 bg-white">
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-3">{t("Item", "Položka")}</th>
                    <th className="py-2 pr-3">{t("Czech", "Česky")}</th>
                    <th className="py-2 pr-3">{t("Category", "Kategorie")}</th>
                    <th className="py-2 pr-3 text-right">Rohlík</th>
                    <th className="py-2 text-right">Košík</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredItems.slice(0, 50).map((it) => {
                    const unit = unitName(it.latest_unit_type || "kg");
                    const r = it.latest_rohlik_unit_price;
                    const k = it.latest_kosik_unit_price;
                    const rohlikWins = r != null && (k == null || r <= k);
                    const kosikWins = k != null && (r == null || k <= r);
                    return (
                      <tr
                        key={it.query}
                        onClick={() => onSelectItem?.(it.query)}
                        className={`border-b border-slate-100 ${onSelectItem ? "hover:bg-indigo-50/50 cursor-pointer" : ""}`}
                      >
                        <td className="py-2 pr-3 font-medium text-slate-900 capitalize">{it.query}</td>
                        <td className="py-2 pr-3 text-slate-500">{it.query_cs || "—"}</td>
                        <td className="py-2 pr-3 text-slate-500">{it.category || "—"}</td>
                        <td className={`py-2 pr-3 text-right tabular-nums ${rohlikWins ? "font-semibold text-emerald-800" : "text-slate-600"}`}>
                          {r != null ? `${r.toFixed(2)} / ${unit}` : "—"}
                        </td>
                        <td className={`py-2 text-right tabular-nums ${kosikWins ? "font-semibold text-amber-800" : "text-slate-600"}`}>
                          {k != null ? `${k.toFixed(2)} / ${unit}` : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function KpiPill({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2">
      <div className="text-[10px] text-slate-500 uppercase font-medium">{label}</div>
      <div className="text-xs font-bold text-slate-900 mt-0.5 tabular-nums">{value}</div>
    </div>
  );
}
