import * as DialogPrimitive from "@radix-ui/react-dialog";
import * as DropdownPrimitive from "@radix-ui/react-dropdown-menu";
import * as PopoverPrimitive from "@radix-ui/react-popover";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import { TriangleAlert, X } from "lucide-react";
import { useId, useRef, type ReactNode } from "react";
import { cn } from "../../lib/cn";
import { Button } from "./button";

// ------------------------------------------------------------------------------------------------------------ Modal
/**
 * A dialog that is open while it is mounted (render it conditionally). Focus is trapped inside, Escape and the
 * backdrop close it, and focus returns to the button that opened it.
 */
export function Modal({ title, description, onClose, children, footer, size = "md" }: {
  title: string; description?: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; size?: "sm" | "md" | "lg" | "xl";
}) {
  // The parent usually passes a new onClose on every render (each keystroke in a form). Reading it from a ref means we
  // always call the latest handler without re-running effects that could move focus away from the field being typed in.
  const close = useRef(onClose);
  close.current = onClose;
  const width = { sm: "max-w-md", md: "max-w-lg", lg: "max-w-2xl", xl: "max-w-4xl" }[size];
  return (
    <DialogPrimitive.Root open onOpenChange={(open) => !open && close.current()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-40 animate-fade-in bg-ink/40 backdrop-blur-[2px]" />
        <DialogPrimitive.Content
          aria-describedby={description ? undefined : undefined}
          {...(description ? {} : { "aria-describedby": undefined })}
          className={cn(
            "fixed left-1/2 top-1/2 z-50 flex max-h-[90vh] w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-card bg-surface shadow-modal focus:outline-none",
            "animate-scale-in",
            width,
          )}
        >
          <div className="flex items-start justify-between gap-4 border-b border-border px-6 py-4">
            <div className="min-w-0">
              <DialogPrimitive.Title className="text-lg font-semibold text-ink">{title}</DialogPrimitive.Title>
              {description && <DialogPrimitive.Description className="mt-0.5 text-sm text-ink-secondary">{description}</DialogPrimitive.Description>}
            </div>
          </div>
          <div className="overflow-y-auto px-6 py-5">{children}</div>
          {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-border bg-surface-muted/40 px-6 py-4">{footer}</div>}
          {/* Last in the DOM so the first form field, not the close button, receives focus when the dialog opens. */}
          <DialogPrimitive.Close asChild>
            <Button variant="ghost" size="icon-sm" aria-label="Close dialog" className="absolute right-3 top-3"><X /></Button>
          </DialogPrimitive.Close>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

/** Asks before anything destructive. Says exactly what will be lost; the red button repeats the action. */
export function ConfirmDialog({ title, message, confirmLabel = "Delete", busy, error, onConfirm, onClose, tone = "danger" }: {
  title: string; message: ReactNode; confirmLabel?: string; busy?: boolean; error?: ReactNode; onConfirm: () => void; onClose: () => void; tone?: "danger" | "primary";
}) {
  return (
    <Modal
      title={title}
      size="sm"
      onClose={onClose}
      footer={<>
        <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant={tone} onClick={onConfirm} loading={busy}>{confirmLabel}</Button>
      </>}
    >
      <div className="flex gap-3">
        {tone === "danger" && (
          <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-danger-soft text-danger-text" aria-hidden>
            <TriangleAlert className="size-4" />
          </span>
        )}
        <div className="space-y-3 text-sm leading-relaxed text-ink-secondary">{message}{error}</div>
      </div>
    </Modal>
  );
}

// ----------------------------------------------------------------------------------------------------------- Switch
export function Switch({ label, checked, onCheckedChange, disabled, hint, hideLabel }: {
  label: string; checked: boolean; onCheckedChange: (v: boolean) => void; disabled?: boolean; hint?: ReactNode; hideLabel?: boolean;
}) {
  const id = useId();
  return (
    <div className="flex items-center justify-between gap-4">
      <label htmlFor={id} className={cn("text-sm font-medium text-ink", hideLabel && "sr-only")}>
        {label}
        {hint && <span className="block text-xs font-normal text-ink-secondary">{hint}</span>}
      </label>
      <SwitchPrimitive.Root
        id={id}
        checked={checked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        className="relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full bg-border-strong transition-colors data-[state=checked]:bg-primary disabled:cursor-not-allowed disabled:opacity-50"
      >
        <SwitchPrimitive.Thumb className="block size-5 translate-x-0.5 rounded-full bg-surface shadow transition-transform data-[state=checked]:translate-x-[22px]" />
      </SwitchPrimitive.Root>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------- Dropdown menu
export const DropdownMenu = DropdownPrimitive.Root;
export const DropdownMenuTrigger = DropdownPrimitive.Trigger;

export function DropdownMenuContent({ children, align = "end", className }: { children: ReactNode; align?: "start" | "center" | "end"; className?: string }) {
  return (
    <DropdownPrimitive.Portal>
      <DropdownPrimitive.Content
        align={align}
        sideOffset={8}
        className={cn("z-50 min-w-48 animate-scale-in rounded-card border border-border bg-surface p-1.5 shadow-popover", className)}
      >
        {children}
      </DropdownPrimitive.Content>
    </DropdownPrimitive.Portal>
  );
}

export function DropdownMenuItem({ children, onSelect, danger, asChild }: { children: ReactNode; onSelect?: () => void; danger?: boolean; asChild?: boolean }) {
  return (
    <DropdownPrimitive.Item
      asChild={asChild}
      onSelect={onSelect}
      className={cn(
        "flex cursor-pointer select-none items-center gap-2.5 rounded-control px-2.5 py-2 text-sm outline-none transition-colors [&_svg]:size-4",
        danger ? "text-danger-text data-[highlighted]:bg-danger-soft" : "text-ink data-[highlighted]:bg-surface-muted",
      )}
    >
      {children}
    </DropdownPrimitive.Item>
  );
}

export const DropdownMenuSeparator = () => <DropdownPrimitive.Separator className="my-1.5 h-px bg-border" />;
export const DropdownMenuLabel = ({ children }: { children: ReactNode }) => (
  <DropdownPrimitive.Label className="px-2.5 py-2 text-xs text-ink-secondary">{children}</DropdownPrimitive.Label>
);

// ---------------------------------------------------------------------------------------------------------- Popover
export const Popover = PopoverPrimitive.Root;
export const PopoverTrigger = PopoverPrimitive.Trigger;
export function PopoverContent({ children, className, align = "center" }: { children: ReactNode; className?: string; align?: "start" | "center" | "end" }) {
  return (
    <PopoverPrimitive.Portal>
      <PopoverPrimitive.Content align={align} sideOffset={8} className={cn("z-50 w-72 animate-scale-in rounded-card border border-border bg-surface p-4 shadow-popover", className)}>
        {children}
      </PopoverPrimitive.Content>
    </PopoverPrimitive.Portal>
  );
}
