import { cn } from "../lib/cn";

/**
 * AgentHub logo mark (indigo rounded square with stylized "A" + voice waveform bars) and optional wordmark.
 * Shared by the sidebar and auth screens.
 */
export function BrandMark({
  showWordmark = true,
  size = "md",
  className,
}: {
  showWordmark?: boolean;
  size?: "sm" | "md" | "lg";
  className?: string;
}) {
  const iconBox = { sm: "size-7 rounded-lg", md: "size-8 rounded-lg", lg: "size-10 rounded-xl" }[size];
  const textClass = { sm: "text-base", md: "text-lg", lg: "text-xl" }[size];

  return (
    <span className={cn("inline-flex items-center gap-2.5 select-none", className)}>
      <span
        aria-hidden
        className={cn(
          "inline-flex shrink-0 items-center justify-center bg-primary text-primary-foreground shadow-sm",
          iconBox,
        )}
      >
        <svg viewBox="0 0 24 24" fill="none" className="size-5">
          <path
            d="M5.5 18L10.5 6H12.5L17.5 18H15L13.9 15.2H9.1L8 18H5.5ZM9.85 13.1H13.15L11.5 8.85L9.85 13.1Z"
            fill="currentColor"
          />
          <rect x="18.75" y="9" width="1.5" height="6" rx="0.75" fill="currentColor" opacity="0.85" />
          <rect x="21" y="10.75" width="1.5" height="2.5" rx="0.75" fill="currentColor" opacity="0.6" />
        </svg>
      </span>
      {showWordmark && <span className={cn("font-semibold tracking-tight text-ink", textClass)}>AgentHub</span>}
    </span>
  );
}
