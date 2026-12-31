import { useState, type FormEvent } from "react";
import { Scale, ShieldCheck, Tag, TrendingUp } from "lucide-react";
import { loginLocal, registerLocal, type AuthStatus } from "../api";
import { useLang } from "../i18n";
import { ErrorNotice } from "./ui";

const FIELD =
  "mt-1.5 block w-full h-12 px-4 rounded-xl border border-slate-300 bg-white text-base font-normal text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500";

interface WelcomeAuthProps {
  googleOAuthEnabled: boolean;
  onAuthenticated: (status: AuthStatus) => void;
}

export function WelcomeAuth({ googleOAuthEnabled, onAuthenticated }: WelcomeAuthProps) {
  const { lang, setLang, t } = useLang();
  const [isRegister, setIsRegister] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const status = isRegister
        ? await registerLocal(email.trim(), password, displayName.trim())
        : await loginLocal(email.trim(), password);
      onAuthenticated(status);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Sign-in failed", "Přihlášení se nezdařilo"));
    } finally {
      setLoading(false);
    }
  }

  const features = [
    {
      icon: Scale,
      title: t("Normalized unit prices", "Srovnání jednotkových cen"),
      body: t(
        "Compare products side-by-side across Rohlík.cz and Košík.cz ranked by CZK/kg, CZK/l, or per piece — even when pack sizes differ.",
        "Porovnejte produkty vedle sebe na Rohlíku a Košíku podle ceny za kg, litr nebo kus — i když mají různou velikost balení.",
      ),
    },
    {
      icon: Tag,
      title: t("Weekly discounts & flyers", "Týdenní akce a letáky"),
      body: t(
        "Browse active supermarket promotions and spot which discounts are genuine savings compared to regular shelf prices.",
        "Procházejte aktuální slevy v supermarketech a rychle poznáte, která akce je skutečně výhodná.",
      ),
    },
    {
      icon: TrendingUp,
      title: t("Price history & trends", "Historie a trendy cen"),
      body: t(
        "Track everyday Czech grocery staples over time to see seasonal changes and find the best store for your basket.",
        "Sledujte vývoj cen základních potravin v čase a snadno zjistěte, kde se nákup vyplatí nejvíce.",
      ),
    },
    {
      icon: ShieldCheck,
      title: t("Minimal Google Sign-In permissions", "Minimální oprávnění Google"),
      body: t(
        "Google Sign-In is used only to identify your account (name and email). We never request access to Gmail, Drive, or other Google data.",
        "Přihlášení přes Google slouží pouze k identifikaci účtu (jméno a e-mail). Nikdy nežádáme přístup k Gmailu, Disku ani dalším datům.",
      ),
    },
  ];

  return (
    <div className="min-h-dvh bg-slate-50 flex flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <span className="inline-flex items-center gap-2.5 text-lg font-bold text-slate-900">
            <img src="/favicon.svg" alt="" className="w-8 h-8 rounded-lg shadow-xs" />
            Grocery Planner
          </span>
          <nav className="flex items-center gap-4 text-sm text-slate-600">
            <a href="/privacy" className="hover:text-slate-900 hover:underline">
              {t("Privacy Policy", "Soukromí")}
            </a>
            <a href="/terms" className="hover:text-slate-900 hover:underline">
              {t("Terms of Use", "Podmínky")}
            </a>
            <button
              type="button"
              onClick={() => setLang(lang === "en" ? "cs" : "en")}
              className="px-2.5 py-1 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-100 cursor-pointer"
            >
              {lang === "en" ? "CZ" : "EN"}
            </button>
          </nav>
        </div>
      </header>

      <main className="flex-1 max-w-5xl w-full mx-auto px-4 sm:px-6 py-10 sm:py-14">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-12 items-start">
          <section className="lg:col-span-7 space-y-6">
            <div>
              <p className="text-sm font-semibold uppercase tracking-wide text-indigo-600">
                {t("Prague Grocery Price Comparison", "Srovnávač cen potravin v Praze")}
              </p>
              <h1 className="mt-2 text-3xl sm:text-4xl font-bold tracking-tight text-slate-900">
                {t(
                  "Compare Rohlík and Košík prices by true unit cost.",
                  "Porovnejte ceny na Rohlíku a Košíku podle skutečné jednotkové ceny.",
                )}
              </h1>
              <p className="mt-4 text-base leading-relaxed text-slate-600">
                {t(
                  "Grocery Planner is a bilingual (English & Czech) web app for shoppers in Prague. Search in either language to compare live grocery prices, weekly discounts, and historical price trends across Rohlík.cz and Košík.cz.",
                  "Grocery Planner je dvojjazyčná (anglicko-česká) webová aplikace pro nakupování v Praze. Hledejte v libovolném jazyce a porovnejte aktuální ceny, týdenní akce i dlouhodobé cenové trendy na Rohlík.cz a Košík.cz.",
                )}
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {features.map(({ icon: Icon, title, body }) => (
                <div
                  key={title}
                  className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
                >
                  <div className="flex items-center gap-2.5 text-slate-900 font-semibold text-sm">
                    <Icon className="w-4 h-4 text-indigo-600 shrink-0" />
                    <span>{title}</span>
                  </div>
                  <p className="mt-2 text-sm leading-relaxed text-slate-600">{body}</p>
                </div>
              ))}
            </div>

            <p className="text-xs leading-relaxed text-slate-500">
              {t(
                "Grocery Planner is an independent personal project and is not affiliated with Rohlík.cz, Košík.cz, or Kupi.cz. Always verify final checkout prices on the retailer's website.",
                "Grocery Planner je nezávislý projekt a není nijak propojen se společnostmi Rohlík.cz, Košík.cz ani Kupi.cz. Konečné ceny si vždy ověřte přímo u prodejce.",
              )}
            </p>
          </section>

          <section
            aria-label={t("Sign in", "Přihlášení")}
            className="lg:col-span-5 rounded-2xl border border-slate-200 bg-white p-6 sm:p-7 shadow-sm"
          >
            <h2 className="text-xl font-bold text-slate-900">
              {isRegister
                ? t("Create an account", "Vytvořit účet")
                : t("Sign in to Grocery Planner", "Přihlásit se do Grocery Planner")}
            </h2>
            <p className="mt-1 text-sm text-slate-500">
              {t(
                "Sign in to search live prices, view weekly deals, and track staple trends.",
                "Přihlaste se pro vyhledávání cen, zobrazení slev a sledování trendů.",
              )}
            </p>

            {googleOAuthEnabled && (
              <>
                <a
                  href="/auth/google/login"
                  className="mt-6 h-12 flex items-center justify-center rounded-xl border border-slate-300 bg-white text-base font-semibold text-slate-700 hover:bg-slate-100"
                >
                  {t("Continue with Google", "Pokračovat přes Google")}
                </a>
                <div className="mt-5 flex items-center gap-3 text-sm text-slate-500">
                  <div className="h-px flex-1 bg-slate-200" />
                  {t("or", "nebo")}
                  <div className="h-px flex-1 bg-slate-200" />
                </div>
              </>
            )}

            <form
              onSubmit={handleSubmit}
              className="mt-5 space-y-4 text-sm font-medium text-slate-700"
            >
              {isRegister && (
                <label className="block">
                  {t("Name", "Jméno")}
                  <input
                    type="text"
                    autoComplete="name"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    className={FIELD}
                  />
                </label>
              )}
              <label className="block">
                {t("Email", "E-mail")}
                <input
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className={FIELD}
                />
              </label>
              <label className="block">
                {isRegister
                  ? t("Password (at least 8 characters)", "Heslo (alespoň 8 znaků)")
                  : t("Password", "Heslo")}
                <input
                  type="password"
                  required
                  minLength={8}
                  autoComplete={isRegister ? "new-password" : "current-password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={FIELD}
                />
              </label>

              {error && <ErrorNotice>{error}</ErrorNotice>}

              <button
                type="submit"
                disabled={loading}
                className="w-full h-12 rounded-xl bg-indigo-600 text-white text-base font-semibold hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                {loading
                  ? t("Please wait…", "Čekejte prosím…")
                  : isRegister
                    ? t("Create account", "Vytvořit účet")
                    : t("Sign in", "Přihlásit se")}
              </button>
            </form>

            <button
              type="button"
              onClick={() => {
                setIsRegister(!isRegister);
                setError(null);
              }}
              className="mt-2 w-full h-11 text-sm font-medium text-indigo-700 hover:underline cursor-pointer"
            >
              {isRegister
                ? t("Already have an account? Sign in", "Máte účet? Přihlaste se")
                : t("Create an account", "Vytvořit účet")}
            </button>
          </section>
        </div>
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 py-4 flex flex-wrap items-center justify-between gap-4 text-sm text-slate-500">
          <span>Grocery Planner · praguegroceries.travel-acorn.com</span>
          <div className="flex items-center gap-6">
            <a href="/privacy" className="hover:text-slate-900 hover:underline">
              {t("Privacy Policy", "Zásady ochrany osobních údajů")}
            </a>
            <a href="/terms" className="hover:text-slate-900 hover:underline">
              {t("Terms of Use", "Podmínky použití")}
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
