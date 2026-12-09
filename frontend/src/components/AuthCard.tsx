import { Check, Eye, EyeOff } from "lucide-react";
import { useId, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { BrandMark } from "./BrandMark";
import { FieldWrapper, Input } from "./ui";

const HIGHLIGHTS = [
  "Train on your website content",
  "Deploy AI Voice & Chatbots",
  "Monitor conversations & analytics",
];

/**
 * Split-screen authentication shell matching the AgentHub login design:
 * left side holds the brand mark and white form card; right side holds the indigo hero panel.
 */
export default function AuthCard({
  title,
  subtitle,
  children,
  footer,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="grid min-h-screen bg-background lg:grid-cols-2">
      {/* Left column: form */}
      <main className="flex flex-col justify-between px-4 py-8 sm:px-8 lg:px-12">
        <div className="mx-auto w-full max-w-md">
          <BrandMark size="md" />
        </div>

        <div className="mx-auto my-8 w-full max-w-md">
          <div className="rounded-card border border-border bg-surface p-6 shadow-card sm:p-8">
            <div className="mb-6 text-center">
              <h1 className="text-2xl font-semibold tracking-tight text-ink">{title}</h1>
              {subtitle && <p className="mt-1.5 text-sm text-ink-secondary">{subtitle}</p>}
            </div>
            {children}
            {footer && <p className="mt-6 text-center text-sm text-ink-secondary">{footer}</p>}
          </div>
        </div>

        <p className="mx-auto w-full max-w-md text-center text-xs text-ink-muted">
          AgentHub · Multi-tenant AI Voice &amp; Chatbot Platform
        </p>
      </main>

      {/* Right column: indigo marketing panel */}
      <aside
        aria-hidden
        className="relative hidden flex-col justify-center overflow-hidden bg-gradient-to-br from-primary via-primary to-primary-hover px-12 py-16 text-primary-foreground lg:flex xl:px-20"
      >
        {/* Subtle decorative glow */}
        <div className="pointer-events-none absolute -right-24 -top-24 size-96 rounded-full bg-surface/10 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-24 -left-24 size-80 rounded-full bg-ink/15 blur-3xl" />

        <div className="relative z-10 mx-auto max-w-md">
          <h2 className="text-3xl font-semibold leading-tight tracking-tight xl:text-4xl">
            Build AI agents for your website in minutes
          </h2>

          <ul className="mt-8 space-y-4">
            {HIGHLIGHTS.map((item) => (
              <li key={item} className="flex items-center gap-3 text-base text-primary-foreground/95">
                <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-surface/15">
                  <Check className="size-3.5" strokeWidth={2.5} />
                </span>
                <span>{item}</span>
              </li>
            ))}
          </ul>

          {/* Stylized chat bubble + microphone emblem matching the design artwork */}
          <div className="mt-12 flex justify-center">
            <svg viewBox="0 0 260 170" fill="none" className="w-64 drop-shadow-2xl">
              <rect x="24" y="20" width="150" height="96" rx="26" fill="white" fillOpacity="0.95" />
              <path d="M56 114L44 136L78 114H56Z" fill="white" fillOpacity="0.95" />
              <circle cx="72" cy="68" r="10" fill="rgb(199 210 254)" />
              <circle cx="99" cy="68" r="10" fill="rgb(199 210 254)" />
              <circle cx="126" cy="68" r="10" fill="rgb(199 210 254)" />
              <rect x="150" y="48" width="54" height="80" rx="27" fill="rgb(238 242 255)" />
              <rect x="156" y="54" width="42" height="68" rx="21" fill="white" />
              <rect x="156" y="84" width="42" height="7" rx="3.5" fill="rgb(99 102 241)" />
              <path d="M138 96C138 118 155 135 177 135C199 135 216 118 216 96" stroke="white" strokeWidth="8" strokeLinecap="round" />
              <path d="M177 135V152" stroke="white" strokeWidth="8" strokeLinecap="round" />
              <rect x="152" y="150" width="50" height="10" rx="5" fill="white" fillOpacity="0.9" />
            </svg>
          </div>
        </div>
      </aside>
    </div>
  );
}

/** Password input with a keyboard-accessible show/hide toggle button. */
export function PasswordField({
  label,
  error,
  hint,
  ...props
}: Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & {
  label: string;
  error?: string;
  hint?: string;
}) {
  const id = useId();
  const [visible, setVisible] = useState(false);

  return (
    <FieldWrapper id={id} label={label} hint={hint} error={error}>
      <div className="relative">
        <Input
          id={id}
          type={visible ? "text" : "password"}
          className="pr-10"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-e` : hint ? `${id}-h` : undefined}
          {...props}
        />
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? "Hide password" : "Show password"}
          className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-ink-muted hover:text-ink"
        >
          {visible ? <EyeOff className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />}
        </button>
      </div>
    </FieldWrapper>
  );
}
