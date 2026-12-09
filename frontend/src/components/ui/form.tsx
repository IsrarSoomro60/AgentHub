import { ChevronDown } from "lucide-react";
import {
  forwardRef, useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes,
} from "react";
import { cn } from "../../lib/cn";
import { InfoTip } from "./tooltip";

const control =
  "block w-full rounded-control border border-border bg-surface px-3 text-sm text-ink shadow-sm transition-colors " +
  "placeholder:text-ink-muted hover:border-border-strong focus:border-primary focus:outline-none focus:ring-4 focus:ring-primary/15 " +
  "disabled:cursor-not-allowed disabled:bg-surface-muted disabled:text-ink-secondary " +
  "aria-[invalid=true]:border-danger aria-[invalid=true]:focus:ring-danger/15";

/** Bare controls, for places that build their own label (search bars, inline editors). */
export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input({ className, ...props }, ref) {
  return <input ref={ref} className={cn(control, "h-10", className)} {...props} />;
});

export const TextareaControl = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(function TextareaControl({ className, ...props }, ref) {
  return <textarea ref={ref} className={cn(control, "min-h-24 py-2 leading-relaxed", className)} {...props} />;
});

export const SelectControl = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(function SelectControl({ className, children, ...props }, ref) {
  return (
    <div className="relative">
      <select ref={ref} className={cn(control, "h-10 appearance-none pr-9", className)} {...props}>{children}</select>
      <ChevronDown className="pointer-events-none absolute right-3 top-1/2 size-4 -translate-y-1/2 text-ink-muted" aria-hidden />
    </div>
  );
});

export interface FieldChrome {
  label: string;
  /** Shown under the control when there is no error. Use it to explain what to type. */
  hint?: ReactNode;
  error?: string;
  /** Adds an "Optional" marker next to the label. */
  optional?: boolean;
  /** Adds an info icon with this explanation next to the label. */
  tooltip?: ReactNode;
}

/** Label, helper text and error message around any control, wired up for screen readers. */
export function FieldWrapper({ id, label, hint, error, optional, tooltip, children }: FieldChrome & { id: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-1.5">
        <label htmlFor={id} className="text-sm font-medium text-ink">{label}</label>
        {optional && <span className="text-xs font-normal text-ink-muted">(optional)</span>}
        {tooltip && <InfoTip label={`About ${label}`}>{tooltip}</InfoTip>}
      </div>
      {children}
      {hint && !error && <p id={`${id}-h`} className="text-xs text-ink-secondary">{hint}</p>}
      {error && <p id={`${id}-e`} className="text-xs font-medium text-danger-text">{error}</p>}
    </div>
  );
}

function describedBy(id: string, hint?: ReactNode, error?: string) {
  return error ? `${id}-e` : hint ? `${id}-h` : undefined;
}

export function Field({ label, error, hint, optional, tooltip, className, ...props }: InputHTMLAttributes<HTMLInputElement> & FieldChrome) {
  const id = useId();
  return (
    <FieldWrapper id={id} label={label} hint={hint} error={error} optional={optional} tooltip={tooltip}>
      <Input id={id} className={className} aria-invalid={error ? true : undefined} aria-describedby={describedBy(id, hint, error)} {...props} />
    </FieldWrapper>
  );
}

export function Textarea({ label, error, hint, optional, tooltip, className, rows = 4, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement> & FieldChrome) {
  const id = useId();
  return (
    <FieldWrapper id={id} label={label} hint={hint} error={error} optional={optional} tooltip={tooltip}>
      <TextareaControl id={id} rows={rows} className={className} aria-invalid={error ? true : undefined} aria-describedby={describedBy(id, hint, error)} {...props} />
    </FieldWrapper>
  );
}

export function Select({ label, error, hint, optional, tooltip, className, children, ...props }: SelectHTMLAttributes<HTMLSelectElement> & FieldChrome) {
  const id = useId();
  return (
    <FieldWrapper id={id} label={label} hint={hint} error={error} optional={optional} tooltip={tooltip}>
      <SelectControl id={id} className={className} aria-invalid={error ? true : undefined} aria-describedby={describedBy(id, hint, error)} {...props}>{children}</SelectControl>
    </FieldWrapper>
  );
}

export function Checkbox({ label, hint, className, ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: ReactNode }) {
  const id = useId();
  return (
    <div className={cn("flex items-start gap-2.5", className)}>
      <input
        id={id}
        type="checkbox"
        className="mt-0.5 size-4 shrink-0 cursor-pointer rounded border-border-strong accent-primary focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2"
        {...props}
      />
      <label htmlFor={id} className="cursor-pointer text-sm text-ink">
        {label}
        {hint && <span className="block text-xs text-ink-secondary">{hint}</span>}
      </label>
    </div>
  );
}

/** Segmented choice chips, as in "Agent Tone: Friendly · Professional · Casual". Behaves like a radio group. */
export function ChoiceChips<T extends string>({ label, value, options, onChange, hint }: {
  label: string; value: T; options: { value: T; label: string; description?: string }[]; onChange: (v: T) => void; hint?: ReactNode;
}) {
  const id = useId();
  return (
    <fieldset className="space-y-1.5" aria-describedby={hint ? `${id}-h` : undefined}>
      <legend className="mb-1.5 text-sm font-medium text-ink">{label}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => {
          const on = o.value === value;
          return (
            <label
              key={o.value}
              title={o.description}
              className={cn(
                "inline-flex h-9 cursor-pointer items-center rounded-control border px-4 text-sm font-medium transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-primary has-[:focus-visible]:ring-offset-2",
                on ? "border-primary bg-primary text-primary-foreground shadow-sm" : "border-border bg-surface text-ink hover:border-border-strong hover:bg-surface-muted",
              )}
            >
              <input type="radio" name={id} value={o.value} checked={on} onChange={() => onChange(o.value)} className="sr-only" />
              {o.label}
            </label>
          );
        })}
      </div>
      {hint && <p id={`${id}-h`} className="text-xs text-ink-secondary">{hint}</p>}
    </fieldset>
  );
}
