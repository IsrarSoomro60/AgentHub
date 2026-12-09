import { Check } from "lucide-react";
import { cn } from "../../lib/cn";

export interface StepItem {
  id: string;
  label: string;
}

/**
 * Horizontal stepper for multi-step flows (Add Website 3-step wizard, Create Agent 6-step stepper).
 * Supports numbered circles ("numbered") or dot markers ("dots") matching the design screens.
 */
export function Stepper({
  steps,
  current,
  onStepClick,
  variant = "numbered",
  className,
}: {
  steps: StepItem[];
  current: number;
  onStepClick?: (index: number) => void;
  variant?: "numbered" | "dots";
  className?: string;
}) {
  return (
    <nav aria-label="Progress" className={cn("w-full", className)}>
      <ol className="flex items-start justify-between gap-2">
        {steps.map((step, index) => {
          const isDone = index < current;
          const isActive = index === current;
          const clickable = Boolean(onStepClick && index <= current);

          const indicator =
            variant === "numbered" ? (
              <span
                className={cn(
                  "flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold transition-colors",
                  isDone || isActive
                    ? "bg-primary text-primary-foreground shadow-sm"
                    : "bg-surface-muted text-ink-secondary",
                )}
              >
                {isDone ? <Check className="size-4" aria-hidden /> : index + 1}
              </span>
            ) : (
              <span
                className={cn(
                  "flex size-4 shrink-0 items-center justify-center rounded-full transition-colors",
                  isDone || isActive ? "bg-primary ring-4 ring-primary-soft" : "bg-border-strong",
                )}
              >
                {isDone && <Check className="size-2.5 text-primary-foreground" strokeWidth={3} aria-hidden />}
              </span>
            );

          const labelEl = (
            <div className={cn("min-w-0", variant === "dots" ? "mt-2 text-center" : "text-left")}>
              <span
                className={cn(
                  "block text-xs font-medium sm:text-sm",
                  isActive ? "text-ink" : isDone ? "text-ink" : "text-ink-secondary",
                )}
              >
                {step.label}
              </span>
              {variant === "numbered" && (
                <span className={cn("block text-xs", isActive ? "font-medium text-primary-text" : "text-ink-muted")}>
                  {isDone ? "Done" : isActive ? "Active" : "Upcoming"}
                </span>
              )}
            </div>
          );

          return (
            <li
              key={step.id}
              aria-current={isActive ? "step" : undefined}
              className={cn(
                "flex min-w-0 flex-1 items-center",
                index === steps.length - 1 && "flex-none",
              )}
            >
              <div
                className={cn(
                  "flex items-center",
                  variant === "dots" ? "flex-col items-center" : "gap-2.5",
                )}
              >
                {clickable ? (
                  <button
                    type="button"
                    onClick={() => onStepClick?.(index)}
                    className={cn(
                      "flex items-center rounded-control focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2",
                      variant === "dots" ? "flex-col" : "gap-2.5",
                    )}
                  >
                    {indicator}
                    {labelEl}
                  </button>
                ) : (
                  <>
                    {indicator}
                    {labelEl}
                  </>
                )}
              </div>

              {index < steps.length - 1 && (
                <div
                  aria-hidden
                  className={cn(
                    "mx-2 h-0.5 flex-1 rounded-full transition-colors sm:mx-4",
                    variant === "dots" && "-mt-6",
                    isDone ? "bg-primary" : "bg-border",
                  )}
                />
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
