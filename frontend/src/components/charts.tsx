import { useId, useState } from "react";

/** Series colours: the first three slots of the validated categorical palette (blue, orange, aqua). */
export const SERIES = ["#2a78d6", "#eb6834", "#1baf7a"];

export interface Series { key: string; name: string }

function ticks(max: number) {
  if (max <= 4) return Array.from({ length: Math.max(1, Math.ceil(max)) + 1 }, (_, i) => i); // small whole numbers: 0,1,2,..
  const step = 10 ** Math.floor(Math.log10(max / 4)) * ([1, 2, 5, 10].find((m) => (10 ** Math.floor(Math.log10(max / 4))) * m >= max / 4) ?? 10);
  return Array.from({ length: Math.ceil(max / step) + 1 }, (_, i) => i * step);
}

/** A line chart over days: one line per series, legend, hover crosshair with a tooltip, and a table view for screen readers. */
export function TimeChart<T extends { date: string }>({ data, series, title }: { data: T[]; series: Series[]; title: string }) {
  const id = useId();
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const W = 720, H = 240, L = 36, R = 12, T = 12, B = 28;
  const values = (k: string, d: T) => Number((d as Record<string, unknown>)[k] ?? 0);
  const max = Math.max(1, ...data.flatMap((d) => series.map((s) => values(s.key, d))));
  const yTicks = ticks(max);
  const top = yTicks[yTicks.length - 1];
  const x = (i: number) => L + (data.length <= 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (data.length - 1));
  const y = (v: number) => T + (H - T - B) * (1 - v / top);
  const every = Math.max(1, Math.ceil(data.length / 7));
  const point = (e: React.MouseEvent<SVGRectElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    if (!box.width) return;
    const px = ((e.clientX - box.left) / box.width) * (W - L - R);
    setHover(Math.min(data.length - 1, Math.max(0, Math.round((px / (W - L - R)) * (data.length - 1)))));
  };
  const empty = data.every((d) => series.every((s) => values(s.key, d) === 0));

  return (
    <figure aria-labelledby={`${id}-t`} className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <figcaption id={`${id}-t`} className="text-sm font-medium text-slate-700">{title}</figcaption>
        <div className="flex items-center gap-4 text-xs text-slate-600">
          {series.map((s, i) => <span key={s.key} className="flex items-center gap-1.5"><span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: SERIES[i] }} />{s.name}</span>)}
          <button className="text-brand-600 underline" onClick={() => setTable(!table)}>{table ? "Show chart" : "Show table"}</button>
        </div>
      </div>
      {table ? (
        <div className="max-h-60 overflow-auto">
          <table className="w-full text-left text-sm"><thead><tr><th className="py-1 pr-3">Day</th>{series.map((s) => <th key={s.key} className="py-1 pr-3">{s.name}</th>)}</tr></thead>
            <tbody>{data.map((d) => <tr key={d.date} className="border-t border-slate-100"><td className="py-1 pr-3">{d.date}</td>{series.map((s) => <td key={s.key} className="py-1 pr-3">{values(s.key, d)}</td>)}</tr>)}</tbody></table>
        </div>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`${title}. ${empty ? "No activity in this period." : "Use Show table for the numbers."}`}>
            {yTicks.map((t) => <g key={t}><line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="#e2e8f0" strokeWidth={1} /><text x={L - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill="#64748b">{t}</text></g>)}
            {data.map((d, i) => i % every === 0 && <text key={d.date} x={x(i)} y={H - 8} textAnchor="middle" fontSize={11} fill="#64748b">{d.date.slice(5)}</text>)}
            {series.map((s, si) => <polyline key={s.key} fill="none" stroke={SERIES[si]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" points={data.map((d, i) => `${x(i)},${y(values(s.key, d))}`).join(" ")} />)}
            {hover !== null && <g><line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke="#94a3b8" strokeDasharray="3 3" />{series.map((s, si) => <circle key={s.key} cx={x(hover)} cy={y(values(s.key, data[hover]))} r={4} fill={SERIES[si]} stroke="#fff" strokeWidth={2} />)}</g>}
            <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="transparent" onMouseMove={point} onMouseLeave={() => setHover(null)} data-testid="chart-area" />
          </svg>
          {hover !== null && (
            <div className="pointer-events-none absolute top-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow" style={{ left: `${(x(hover) / W) * 100}%`, transform: hover > data.length / 2 ? "translateX(-105%)" : "translateX(5%)" }} role="tooltip">
              <div className="mb-1 font-medium">{data[hover].date}</div>
              {series.map((s, si) => <div key={s.key} className="flex items-center gap-1.5"><span className="inline-block h-2 w-2 rounded-full" style={{ background: SERIES[si] }} />{s.name}: <strong>{values(s.key, data[hover])}</strong></div>)}
            </div>
          )}
          {empty && <p className="absolute inset-x-0 top-1/3 text-center text-sm text-slate-400">No activity in this period.</p>}
        </div>
      )}
    </figure>
  );
}

/** Horizontal bars for a few categories (outcomes, channels, ratings). One colour: the length carries the value. */
export function BarList({ title, rows, empty = "Nothing yet." }: { title: string; rows: { label: string; value: number }[]; empty?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <figure className="space-y-2">
      <figcaption className="text-sm font-medium text-slate-700">{title}</figcaption>
      {rows.length === 0 ? <p className="text-sm text-slate-400">{empty}</p> : (
        <ul className="space-y-2">
          {rows.map((r) => (
            <li key={r.label} className="grid grid-cols-[8rem_1fr_3rem] items-center gap-2 text-sm">
              <span className="truncate text-slate-600" title={r.label}>{r.label}</span>
              <span className="h-3 rounded-sm bg-slate-100"><span className="block h-3 rounded-r-md" style={{ width: `${Math.max(2, (r.value / max) * 100)}%`, background: SERIES[0] }} role="img" aria-label={`${r.label}: ${r.value}`} /></span>
              <span className="text-right tabular-nums text-slate-700">{r.value}</span>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}

/** A headline number with how it compares to the period before (when that is known). */
export function StatTile({ label, value, hint, change }: { label: string; value: string; hint?: string; change?: { now: number | null; before: number | null; goodWhenUp?: boolean } }) {
  let delta: { text: string; tone: string } | null = null;
  if (change && change.now !== null && change.before !== null) {
    const diff = change.now - change.before;
    if (diff === 0) delta = { text: "same as the previous period", tone: "text-slate-500" };
    else {
      const rel = change.before === 0 ? "" : ` (${diff > 0 ? "+" : ""}${Math.round((diff / change.before) * 100)}%)`;
      const good = (diff > 0) === (change.goodWhenUp ?? true);
      delta = { text: `${diff > 0 ? "up" : "down"} ${Math.abs(Math.round(diff * 100) / 100)}${rel}`, tone: good ? "text-green-700" : "text-red-700" };
    }
  }
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs uppercase tracking-wide text-slate-400">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      {delta && <div className={`mt-1 text-xs ${delta.tone}`}>{delta.text.startsWith("same") ? delta.text : `${delta.text} vs previous period`}</div>}
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}
