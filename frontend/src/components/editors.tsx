import { useState } from "react";
import type { EscalationRule, Faq } from "../api/types";
import { Field, Select } from "./ui";

export function FaqEditor({ value, onChange }: { value: Faq[]; onChange: (v: Faq[]) => void }) {
  const set = (i: number, patch: Partial<Faq>) => onChange(value.map((f, j) => (j === i ? { ...f, ...patch } : f)));
  return (
    <div className="space-y-3">
      {value.map((f, i) => (
        <div key={i} className="space-y-2 rounded-lg border border-slate-200 p-3">
          <Field label={`Question ${i + 1}`} value={f.question} onChange={(e) => set(i, { question: e.target.value })} />
          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor={`faq-a-${i}`}>Answer {i + 1}</label>
            <textarea id={`faq-a-${i}`} rows={2} className="input" value={f.answer} onChange={(e) => set(i, { answer: e.target.value })} />
          </div>
          <button type="button" className="text-sm text-red-600 hover:underline" onClick={() => onChange(value.filter((_, j) => j !== i))}>Remove question {i + 1}</button>
        </div>
      ))}
      <button type="button" className="btn-secondary" onClick={() => onChange([...value, { question: "", answer: "" }])}>Add a question</button>
    </div>
  );
}

/** A list of short texts (restricted topics, allowed domains, suggested questions). */
export function StringListEditor({ label, value, onChange, placeholder, max }: { label: string; value: string[]; onChange: (v: string[]) => void; placeholder?: string; max?: number }) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const v = draft.trim();
    if (!v || value.some((x) => x.toLowerCase() === v.toLowerCase()) || (max && value.length >= max)) return;
    onChange([...value, v]);
    setDraft("");
  };
  return (
    <div>
      <span className="mb-1 block text-sm font-medium text-slate-700">{label}</span>
      <ul className="mb-2 flex flex-wrap gap-2">
        {value.map((v) => (
          <li key={v} className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-3 py-1 text-sm">
            {v}
            <button type="button" aria-label={`Remove ${v}`} className="text-slate-500 hover:text-red-600" onClick={() => onChange(value.filter((x) => x !== v))}>×</button>
          </li>
        ))}
      </ul>
      <div className="flex gap-2">
        <input aria-label={`New ${label}`} className="input" value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
        <button type="button" className="btn-secondary" onClick={add} disabled={!draft.trim() || (!!max && value.length >= max)}>Add</button>
      </div>
    </div>
  );
}

const DAYS = [["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"], ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"]] as const;

/** Opening hours: per day either closed or from-to. Saved as {"mon": "09:00-17:00", "sun": "closed"}. */
export function HoursEditor({ value, onChange }: { value: Record<string, string>; onChange: (v: Record<string, string>) => void }) {
  return (
    <div className="space-y-2">
      {DAYS.map(([key, name]) => {
        const raw = value[key] ?? "closed";
        const closed = raw === "closed";
        const [from, to] = closed ? ["09:00", "17:00"] : raw.split("-");
        const put = (next: string) => onChange({ ...value, [key]: next });
        return (
          <div key={key} className="flex flex-wrap items-center gap-3">
            <span className="w-24 text-sm">{name}</span>
            <label className="flex items-center gap-1 text-sm"><input type="checkbox" aria-label={`${name} open`} checked={!closed} onChange={(e) => put(e.target.checked ? "09:00-17:00" : "closed")} /> Open</label>
            {!closed && (
              <>
                <input type="time" aria-label={`${name} opens`} className="input w-32" value={from} onChange={(e) => put(`${e.target.value}-${to}`)} />
                <span className="text-sm text-slate-500">to</span>
                <input type="time" aria-label={`${name} closes`} className="input w-32" value={to} onChange={(e) => put(`${from}-${e.target.value}`)} />
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function RulesEditor({ value, onChange }: { value: EscalationRule[]; onChange: (v: EscalationRule[]) => void }) {
  const set = (i: number, patch: Partial<EscalationRule>) => onChange(value.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="space-y-3">
      {value.map((r, i) => (
        <div key={i} className="grid gap-2 rounded-lg border border-slate-200 p-3 sm:grid-cols-[1fr_200px_auto] sm:items-end">
          <Field label={`When (rule ${i + 1})`} value={r.condition} placeholder="The customer asks about a refund" onChange={(e) => set(i, { condition: e.target.value })} />
          <Select label="Then" value={r.action} onChange={(e) => set(i, { action: e.target.value })}>
            <option value="handoff">Hand over to a person</option>
            <option value="collect_lead">Collect contact details</option>
            <option value="end_conversation">End the conversation</option>
          </Select>
          <button type="button" className="pb-2 text-sm text-red-600 hover:underline" onClick={() => onChange(value.filter((_, j) => j !== i))}>Remove rule {i + 1}</button>
        </div>
      ))}
      <button type="button" className="btn-secondary" onClick={() => onChange([...value, { condition: "", action: "handoff" }])}>Add a rule</button>
    </div>
  );
}
