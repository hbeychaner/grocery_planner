import { useEffect, useId, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { useLang } from "../i18n";

export interface PickerOption {
  value: string;
  name: string;
  note?: string;
  // Other words that find this option
  words?: string;
}

export function plainText(text: string): string {
  return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

/** Options containing every typed word. Names that start with the text come first. */
export function findOptions(options: PickerOption[], query: string): PickerOption[] {
  const typed = plainText(query).trim();
  if (!typed) return options;
  const words = typed.split(/\s+/);
  const found = options.filter((o) => {
    const text = plainText(`${o.name} ${o.words ?? ""}`);
    return words.every((w) => text.includes(w));
  });
  const rank = (o: PickerOption) => {
    const name = plainText(o.name);
    return name.startsWith(typed) ? 0 : name.includes(typed) ? 1 : 2;
  };
  return found.sort((a, b) => rank(a) - rank(b));
}

interface PickerProps {
  label: string;
  placeholder: string;
  options: PickerOption[];
  value: string;
  onChange: (value: string) => void;
}

/** A choice from a long list, found by typing part of its name. */
export function Picker({ label, placeholder, options, value, onChange }: PickerProps) {
  const { t } = useLang();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const listId = useId();
  const shown = open ? findOptions(options, query) : [];

  useEffect(() => {
    if (!open) return;
    const close = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [open]);

  useEffect(() => {
    if (open) document.getElementById(`${listId}-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [open, active, listId]);

  function show() {
    setQuery("");
    setActive(Math.max(0, options.findIndex((o) => o.value === value)));
    setOpen(true);
  }

  function choose(option: PickerOption) {
    onChange(option.value);
    setOpen(false);
    button.current?.focus();
  }

  return (
    <div
      ref={root}
      className="relative w-full sm:w-72"
      onBlur={(e) => {
        if (e.relatedTarget && !root.current?.contains(e.relatedTarget as Node)) setOpen(false);
      }}
    >
      <button
        ref={button}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => (open ? setOpen(false) : show())}
        className="w-full h-11 px-3 flex items-center gap-2 rounded-lg border border-slate-300 bg-white text-left text-base cursor-pointer"
      >
        <span className="sr-only">{label}: </span>
        <span className={`flex-1 truncate ${value ? "text-slate-900" : "text-slate-600"}`}>
          {options.find((o) => o.value === value)?.name ?? placeholder}
        </span>
        <ChevronDown aria-hidden className="w-4 h-4 shrink-0 text-slate-500" />
      </button>
      {open && (
        <div className="absolute z-10 inset-x-0 top-full mt-1 rounded-lg border border-slate-300 bg-white shadow-lg">
          <input
            id={`${listId}-input`}
            name={`${listId}-input`}
            autoFocus
            role="combobox"
            aria-expanded
            aria-controls={listId}
            aria-activedescendant={shown.length ? `${listId}-${active}` : undefined}
            aria-label={`${label}: ${t("search", "hledat")}`}
            placeholder={t("Type to search", "Pište pro hledání")}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") setActive(Math.min(active + 1, shown.length - 1));
              else if (e.key === "ArrowUp") setActive(Math.max(active - 1, 0));
              else if (e.key === "Enter" && shown[active]) choose(shown[active]);
              else if (e.key === "Escape") {
                setOpen(false);
                button.current?.focus();
              } else return;
              e.preventDefault();
            }}
            className="w-full h-11 px-3 rounded-t-lg border-b border-slate-200 text-base focus:outline-none"
          />
          <ul id={listId} role="listbox" aria-label={label} className="max-h-72 overflow-y-auto overscroll-contain py-1">
            {shown.map((o, n) => (
              <li
                key={o.value}
                id={`${listId}-${n}`}
                role="option"
                aria-selected={o.value === value}
                onClick={() => choose(o)}
                className={`min-h-11 px-3 py-2 flex items-center gap-2 text-base cursor-pointer hover:bg-slate-100 ${
                  n === active ? "bg-slate-100" : ""
                } ${o.value === value ? "font-semibold text-indigo-700" : "text-slate-900"}`}
              >
                <span className="flex-1">{o.name}</span>
                {o.note && <span className="text-sm text-slate-500">{o.note}</span>}
              </li>
            ))}
            {shown.length === 0 && <li className="px-3 py-3 text-base text-slate-500">{t("No match", "Nic nenalezeno")}</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
