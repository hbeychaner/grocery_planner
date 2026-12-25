import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { useLang } from "../i18n";

interface Props {
  account: string;
  isAdmin: boolean;
  onNavigate: (path: string) => void;
  onSignOut: () => void;
}

export function MoreView({ account, isAdmin, onNavigate, onSignOut }: Props) {
  const { lang, setLang, t } = useLang();
  const link = (path: string, name: string) => (
    <Item onClick={() => onNavigate(path)} end={<ChevronRight aria-hidden className="w-5 h-5 text-slate-400" />}>
      {name}
    </Item>
  );
  return (
    <div className="pt-6 space-y-5">
      <h1 className="text-[27px] leading-tight font-bold tracking-tight text-slate-900">{t("More", "Více")}</h1>
      <Group>
        {link("/trends", t("Price trends", "Vývoj cen"))}
        {link("/assistant", t("Ask the assistant", "Zeptat se asistenta"))}
      </Group>
      {isAdmin && (
        <Group title={t("Admin", "Správa")}>
          {link("/manual", t("Add shop prices", "Přidat ceny z obchodu"))}
          {link("/review", t("Review products", "Kontrola produktů"))}
        </Group>
      )}
      <Group title={account}>
        <Item onClick={() => setLang(lang === "en" ? "cs" : "en")} end={<span className="text-slate-500">{lang === "en" ? "English" : "Čeština"}</span>}>
          {t("Language", "Jazyk")}
        </Item>
        {link("/privacy", t("Privacy policy", "Zásady ochrany osobních údajů"))}
        {link("/terms", t("Terms of use", "Podmínky použití"))}
        <Item onClick={onSignOut}>{t("Sign out", "Odhlásit se")}</Item>
      </Group>
    </div>
  );
}

function Group({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <section>
      {title && <h2 className="mb-2 text-sm font-semibold text-slate-600">{title}</h2>}
      <div className="rounded-2xl border border-slate-200 bg-white divide-y divide-slate-200 overflow-hidden">{children}</div>
    </section>
  );
}

function Item({ onClick, end, children }: { onClick: () => void; end?: ReactNode; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="w-full min-h-14 px-4 flex items-center justify-between gap-3 text-left text-[17px] text-slate-900 cursor-pointer"
    >
      <span>{children}</span>
      {end}
    </button>
  );
}
