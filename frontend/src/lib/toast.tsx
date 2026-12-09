import { AlertCircle, CheckCircle2, X } from "lucide-react";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

interface Toast {
  id: number;
  kind: "success" | "error";
  text: string;
}

const Ctx = createContext<(kind: Toast["kind"], text: string) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);

  const dismiss = useCallback((id: number) => {
    setItems((x) => x.filter((t) => t.id !== id));
  }, []);

  const push = useCallback((kind: Toast["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, kind, text }]);
    window.setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 5000);
  }, []);

  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex max-w-sm flex-col gap-2" aria-live="polite">
        {items.map((t) => {
          const isError = t.kind === "error";
          const Icon = isError ? AlertCircle : CheckCircle2;
          return (
            <div
              key={t.id}
              role={isError ? "alert" : "status"}
              className={`flex animate-slide-in-right items-start gap-2.5 rounded-card border bg-surface px-4 py-3 text-sm shadow-popover ${
                isError ? "border-danger/30 text-danger-text" : "border-success/30 text-ink"
              }`}
            >
              <Icon className={`mt-0.5 size-4 shrink-0 ${isError ? "text-danger" : "text-success"}`} aria-hidden />
              <span className="min-w-0 flex-1 leading-snug">{t.text}</span>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => dismiss(t.id)}
                className="rounded p-0.5 text-ink-muted hover:bg-surface-muted hover:text-ink"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            </div>
          );
        })}
      </div>
    </Ctx.Provider>
  );
}

export const useToast = () => useContext(Ctx);
