import { useState, type FormEvent } from "react";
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
  const { t } = useLang();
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

  return (
    <main className="min-h-dvh bg-slate-50 flex flex-col justify-center px-4 py-8">
      <div className="w-full max-w-sm mx-auto">
        <h1 className="text-2xl font-bold text-slate-900">Grocery Planner</h1>
        <p className="mt-1 text-base text-slate-500">
          {t("Compare prices at Rohlík and Košík.", "Porovnejte ceny na Rohlíku a Košíku.")}
        </p>

        {googleOAuthEnabled && (
          <>
            <a
              href="/auth/google/login"
              className="mt-8 h-12 flex items-center justify-center rounded-xl border border-slate-300 bg-white text-base font-semibold text-slate-700 hover:bg-slate-100"
            >
              {t("Continue with Google", "Pokračovat přes Google")}
            </a>
            <div className="mt-6 flex items-center gap-3 text-sm text-slate-500">
              <div className="h-px flex-1 bg-slate-200" />
              {t("or", "nebo")}
              <div className="h-px flex-1 bg-slate-200" />
            </div>
          </>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4 text-sm font-medium text-slate-700">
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
            {isRegister ? t("Password (at least 8 characters)", "Heslo (alespoň 8 znaků)") : t("Password", "Heslo")}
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
          className="mt-2 w-full h-12 text-base font-medium text-indigo-700 cursor-pointer"
        >
          {isRegister
            ? t("Already have an account? Sign in", "Máte účet? Přihlaste se")
            : t("Create an account", "Vytvořit účet")}
        </button>

        <div className="mt-4 flex justify-center gap-6 text-sm text-slate-500">
          <a href="/privacy" className="py-2 hover:underline">
            {t("Privacy", "Soukromí")}
          </a>
          <a href="/terms" className="py-2 hover:underline">
            {t("Terms", "Podmínky")}
          </a>
        </div>
      </div>
    </main>
  );
}
