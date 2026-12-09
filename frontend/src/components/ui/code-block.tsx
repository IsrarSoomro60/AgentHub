import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { cn } from "../../lib/cn";
import { Button } from "./button";

/** Dark code snippet container with a built-in Copy button, as shown on Publish & Embed. */
export function CodeBlock({
  code,
  language,
  copyLabel = "Copy code",
  onCopied,
  className,
}: {
  code: string;
  language?: string;
  copyLabel?: string;
  onCopied?: () => void;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      onCopied?.();
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard API may be unavailable in non-HTTPS contexts; ignore silently.
    }
  }

  return (
    <div className={cn("relative overflow-hidden rounded-card bg-code text-code-text shadow-card", className)}>
      <div className="flex items-center justify-between gap-2 border-b border-ink-secondary/20 px-4 py-2.5">
        <span className="text-xs font-medium uppercase tracking-wider text-ink-muted">{language ?? "snippet"}</span>
        <Button type="button" size="sm" variant="primary" onClick={() => void handleCopy()}>
          {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
          {copied ? "Copied" : copyLabel}
        </Button>
      </div>
      <pre className="overflow-x-auto p-4 font-mono text-xs leading-relaxed sm:text-[13px]">
        <code>{code}</code>
      </pre>
    </div>
  );
}
