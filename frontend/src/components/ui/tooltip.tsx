import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { Info } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "../../lib/cn";

/** Hover/focus tooltip. Carries its own provider so it works anywhere, including isolated tests. */
export function Tooltip({ content, children, side = "top", className }: { content: ReactNode; children: ReactNode; side?: "top" | "right" | "bottom" | "left"; className?: string }) {
  return (
    <TooltipPrimitive.Provider delayDuration={200}>
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content
          side={side}
          sideOffset={6}
          className={cn("z-50 max-w-xs animate-fade-in rounded-control bg-ink px-3 py-2 text-xs leading-relaxed text-ink-inverse shadow-popover", className)}
        >
          {content}
          <TooltipPrimitive.Arrow className="fill-ink" />
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  );
}

/** A small "i" button next to a label that explains a confusing field. Reachable by keyboard. */
export function InfoTip({ children, label = "More information" }: { children: ReactNode; label?: string }) {
  return (
    <Tooltip content={children}>
      <button type="button" aria-label={label} className="inline-flex size-4 items-center justify-center rounded-full text-ink-muted hover:text-ink-secondary focus-visible:text-primary">
        <Info className="size-3.5" aria-hidden />
      </button>
    </Tooltip>
  );
}
