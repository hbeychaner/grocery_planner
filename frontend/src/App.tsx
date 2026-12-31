import { lazy, Suspense, useEffect, useState, type JSX } from "react";
import { ArrowLeft, Menu, Search, TrendingUp, type LucideIcon } from "lucide-react";
import { fetchAuthStatus, logoutUser, type AuthStatus } from "./api";
import { LegalPages } from "./components/LegalPages";
import { MoreView } from "./components/MoreView";
import { SearchView } from "./components/SearchView";
import { Notice } from "./components/ui";
import { WelcomeAuth } from "./components/WelcomeAuth";
import { LanguageProvider, useLang } from "./i18n";

// Loaded when opened, so that the price search starts quickly on a phone
const AssistantView = lazy(() => import("./components/AssistantView").then((m) => ({ default: m.AssistantView })));
const ManualPricesView = lazy(() => import("./components/ManualPricesView").then((m) => ({ default: m.ManualPricesView })));
const ReviewView = lazy(() => import("./components/ReviewView").then((m) => ({ default: m.ReviewView })));
const TrendsView = lazy(() => import("./components/TrendsView").then((m) => ({ default: m.TrendsView })));

export function App() {
  return (
    <LanguageProvider>
      <AppShell />
    </LanguageProvider>
  );
}

function AppShell() {
  const { t } = useLang();
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [path, setPath] = useState(window.location.pathname);
  // Tapping Prices again starts a new search
  const [searchKey, setSearchKey] = useState(0);

  useEffect(() => {
    fetchAuthStatus().then(setAuth);
    // Redirect legacy /discounts bookmarks into the unified Prices page with deals mode enabled
    if (window.location.pathname === "/discounts") {
      const params = new URLSearchParams(window.location.search);
      params.set("deals", "1");
      window.history.replaceState({}, "", `/?${params}`);
      setPath("/");
    }
    const onBack = () => setPath(window.location.pathname);
    window.addEventListener("popstate", onBack);
    return () => window.removeEventListener("popstate", onBack);
  }, []);

  function navigate(next: string) {
    window.history.pushState({}, "", next);
    setPath(next);
    setSearchKey((n) => n + 1);
    window.scrollTo({ top: 0 });
  }

  async function signOut() {
    await logoutUser();
    setAuth((prev) => ({ google_oauth_enabled: false, ...prev, authenticated: false, user: null }));
  }

  if (path === "/privacy" || path === "/terms") {
    return <LegalPages page={path === "/privacy" ? "privacy" : "terms"} onNavigate={navigate} />;
  }
  if (auth === null) {
    return (
      <div className="min-h-dvh flex items-center justify-center text-base text-slate-500">
        {t("Loading…", "Načítám…")}
      </div>
    );
  }
  if (!auth.authenticated) {
    return <WelcomeAuth googleOAuthEnabled={auth.google_oauth_enabled} onAuthenticated={setAuth} />;
  }

  const isAdmin = auth.user?.role === "admin";
  const deeper: Record<string, JSX.Element | false> = {
    "/assistant": <AssistantView />,
    "/manual": isAdmin && <ManualPricesView />,
    "/review": isAdmin && <ReviewView />,
  };
  const page = deeper[path];
  const section = path === "/trends" ? "/trends" : page || path === "/more" ? "/more" : "/";

  return (
    <div className="min-h-dvh bg-slate-50 sm:pt-16 pb-[calc(5rem+env(safe-area-inset-bottom))] sm:pb-10">
      <main
        className={`mx-auto px-4 ${
          page || section === "/trends" ? "max-w-5xl" : section === "/" ? "max-w-4xl" : "max-w-2xl"
        }`}
      >
        {page ? (
          <>
            <button
              type="button"
              onClick={() => navigate("/more")}
              className="h-12 my-1 inline-flex items-center gap-2 text-base font-medium text-indigo-700 cursor-pointer"
            >
              <ArrowLeft aria-hidden className="w-5 h-5" />
              {t("More", "Více")}
            </button>
            <Suspense fallback={<Notice>{t("Loading…", "Načítám…")}</Notice>}>{page}</Suspense>
          </>
        ) : section === "/trends" ? (
          <div className="pt-6">
            <h1 className="mb-4 text-[27px] leading-tight font-bold tracking-tight text-slate-900">
              {t("Analytics", "Analytika")}
            </h1>
            <Suspense fallback={<Notice>{t("Loading…", "Načítám…")}</Notice>}>
              <TrendsView onSelectItem={(q) => navigate(`/?q=${encodeURIComponent(q)}`)} />
            </Suspense>
          </div>
        ) : section === "/more" ? (
          <MoreView
            account={auth.user?.display_name || auth.user?.email || ""}
            isAdmin={isAdmin}
            onNavigate={navigate}
            onSignOut={signOut}
          />
        ) : (
          <SearchView key={searchKey} />
        )}
      </main>

      {/* At the thumb on a phone, along the top on a computer */}
      <nav
        aria-label={t("Main", "Hlavní")}
        className="fixed z-20 inset-x-0 bottom-0 sm:bottom-auto sm:top-0 border-t sm:border-t-0 sm:border-b border-slate-200 bg-white pb-[env(safe-area-inset-bottom)]"
      >
        <div className="mx-auto max-w-2xl flex">
          <Tab icon={Search} name={t("Prices", "Ceny")} on={section === "/"} onClick={() => navigate("/")} />
          <Tab icon={TrendingUp} name={t("Analytics", "Analytika")} on={section === "/trends"} onClick={() => navigate("/trends")} />
          <Tab icon={Menu} name={t("More", "Více")} on={section === "/more"} onClick={() => navigate("/more")} />
        </div>
      </nav>
    </div>
  );
}

function Tab({ icon: Icon, name, on, onClick }: { icon: LucideIcon; name: string; on: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-current={on ? "page" : undefined}
      onClick={onClick}
      className={`flex-1 h-16 flex flex-col sm:flex-row items-center justify-center gap-1 sm:gap-2 text-[13px] sm:text-base font-semibold cursor-pointer ${
        on ? "text-indigo-700" : "text-slate-500"
      }`}
    >
      <Icon aria-hidden className="w-6 h-6 sm:w-5 sm:h-5" />
      {name}
    </button>
  );
}
