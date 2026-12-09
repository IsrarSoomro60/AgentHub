export const pct = (v: number | null | undefined) => (v === null || v === undefined ? "-" : `${Math.round(v * 100)}%`);
export const num = (v: number | null | undefined) => (v === null || v === undefined ? "-" : v.toLocaleString("en-US"));
export function seconds(v: number | null | undefined) {
  if (v === null || v === undefined) return "-";
  if (v < 60) return `${Math.round(v)}s`;
  const m = Math.floor(v / 60);
  return m < 60 ? `${m}m ${Math.round(v % 60)}s` : `${Math.floor(m / 60)}h ${m % 60}m`;
}
export function when(iso: string | null | undefined) {
  if (!iso) return "-";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "-" : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
export const label = (key: string) => key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
export const CHANNEL_LABEL: Record<string, string> = { widget: "Website chat", playground: "Test chat", voice: "Voice call", api: "API" };
