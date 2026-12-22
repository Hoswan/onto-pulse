import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { Languages } from "lucide-react";

export type Lang = "zh" | "en";

const STORAGE_KEY = "ontopulse.lang";

function detectInitialLang(): Lang {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved === "zh" || saved === "en") return saved;
  } catch {
    // ignore storage errors in restricted environments
  }
  const nav = (typeof navigator !== "undefined" ? navigator.language : "zh").toLowerCase();
  return nav.startsWith("zh") ? "zh" : "en";
}

let _currentLang: Lang = typeof window !== "undefined" ? detectInitialLang() : "zh";

export function getCurrentLang(): Lang {
  return _currentLang;
}

export function trStatic(zh: string, en: string): string {
  return _currentLang === "en" ? en : zh;
}

interface I18nContextValue {
  lang: Lang;
  setLang: (next: Lang) => void;
  toggleLang: () => void;
  tr: (zh: string, en: string) => string;
}

const I18nContext = createContext<I18nContextValue>({
  lang: "zh",
  setLang: () => {},
  toggleLang: () => {},
  tr: (zh) => zh,
});

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => detectInitialLang());

  const setLang = useCallback((next: Lang) => {
    _currentLang = next;
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore storage errors
    }
  }, []);

  const toggleLang = useCallback(() => {
    setLang(lang === "zh" ? "en" : "zh");
  }, [lang, setLang]);

  useEffect(() => {
    _currentLang = lang;
    document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
    document.title =
      lang === "en"
        ? "onto-pulse · Enterprise Ontology & Agent Platform"
        : "onto-pulse · 企业级本体与 Agent 决策平台";
  }, [lang]);

  const tr = useCallback((zh: string, en: string) => (lang === "en" ? en : zh), [lang]);

  const value = useMemo(
    () => ({ lang, setLang, toggleLang, tr }),
    [lang, setLang, toggleLang, tr],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}

export function LanguageSwitcher({ compact = false }: { compact?: boolean }) {
  const { lang, toggleLang } = useI18n();
  return (
    <button
      type="button"
      className="btn btn-ghost"
      onClick={toggleLang}
      title={lang === "zh" ? "Switch to English" : "切换为简体中文"}
      aria-label={lang === "zh" ? "Switch to English" : "切换为简体中文"}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        padding: compact ? "6px 8px" : "6px 10px",
        fontSize: 12,
        width: compact ? "auto" : "100%",
        justifyContent: compact ? "center" : "flex-start",
      }}
    >
      <Languages size={14} strokeWidth={1.6} />
      {!compact && <span>{lang === "zh" ? "中文 / EN" : "EN / 中文"}</span>}
    </button>
  );
}
