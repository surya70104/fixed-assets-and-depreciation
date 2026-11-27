import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Banner, Field, Section } from "../components/ui";
import { useAsync } from "../hooks";
import { cleanAmount, isValidAmount, sumAmounts } from "../money";
import type { BasisName, ScheduleIII } from "../types";

const AMOUNTS = [
  ["gross_opening", "Gross: opening"], ["additions", "Gross: additions"], ["gross_revaluation", "Gross: revaluation (+/-)"],
  ["gross_disposals", "Gross: disposals"], ["gross_closing", "Gross: closing"], ["accumulated_opening", "Accumulated: opening"],
  ["charge", "Depreciation for the year"], ["impairment", "Impairment"], ["accumulated_disposals", "Accumulated: on disposals"],
  ["accumulated_revaluation", "Accumulated: removed on revaluation"], ["accumulated_closing", "Accumulated: closing"],
] as const;

const negate = (value: string) => (value.startsWith("-") ? value.slice(1) : `-${value}`);

/** What the typed figures add up to, in exact paise. */
export function closingFigures(v: Record<string, string>): { gross: string; accumulated: string } {
  const n = (key: string) => cleanAmount(v[key] || "0");
  return {
    gross: sumAmounts([n("gross_opening"), n("additions"), n("gross_revaluation"), negate(n("gross_disposals"))]),
    accumulated: sumAmounts([n("accumulated_opening"), n("charge"), n("impairment"), negate(n("accumulated_disposals")), negate(n("accumulated_revaluation"))]),
  };
}

/** Type in last year's movement for one class, from the signed accounts, where the app cannot work that year out. */
export default function ComparativeForm({ data, entityId, basis, onSaved }: { data: ScheduleIII; entityId: number; basis: BasisName; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const classes = useAsync(() => (open ? api.classes(entityId) : Promise.resolve([])), [open, entityId]);
  const [classId, setClassId] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [source, setSource] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const complete = AMOUNTS.every(([key]) => isValidAmount(values[key] ?? "", { allowNegative: key === "gross_revaluation" }));
  const totals = complete ? closingFigures(values) : null;
  const problems: string[] = [];
  if (!classId) problems.push("Choose the class");
  if (!complete) problems.push("Fill in all eleven amounts (use 0 where there is nothing)");
  if (totals && sumAmounts([cleanAmount(values.gross_closing)]) !== totals.gross) problems.push(`The gross amounts add up to ${totals.gross}, not the closing figure typed`);
  if (totals && sumAmounts([cleanAmount(values.accumulated_closing)]) !== totals.accumulated) problems.push(`The depreciation amounts add up to ${totals.accumulated}, not the closing figure typed`);
  if (source.trim().length < 10) problems.push("Say where the figures come from (at least 10 characters)");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (problems.length) return;
    setBusy(true);
    setError(null);
    try {
      await api.recordComparative({
        entity_id: entityId, fy_start_year: data.fy_start_year - 1, basis, asset_class_id: Number(classId), source_reference: source.trim(),
        ...Object.fromEntries(AMOUNTS.map(([key]) => [key, cleanAmount(values[key])])),
      });
      setOpen(false);
      setClassId("");
      setValues({});
      setSource("");
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="no-print">
      <Section title={`Last year's figures (${data.previous_fy_label}) from the signed accounts`} actions={!open && <button type="button" onClick={() => setOpen(true)}>Type in a class</button>}>
        <p className="hint">Only for a class whose {data.previous_fy_label} figures the app cannot work out completely, for example in the first year of using it. They are shown as typed in. The app checks that they add up and carry into this year, nothing more.</p>
        {open && (
          <form onSubmit={submit} className="stack inset" aria-label="Type in comparative figures">
            <Field label="Class">
              <select value={classId} onChange={(e) => setClassId(e.target.value)} aria-label="Comparative class">
                <option value="">Choose...</option>
                {(classes.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.code}: {c.name}</option>)}
              </select>
            </Field>
            <div className="grid3">
              {AMOUNTS.map(([key, label]) => (
                <Field key={key} label={label}><input inputMode="decimal" value={values[key] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))} aria-label={label} /></Field>
              ))}
            </div>
            <Field label="Taken from"><input value={source} onChange={(e) => setSource(e.target.value)} placeholder="e.g. Signed financial statements 2025-26, note 3" aria-label="Comparative source" /></Field>
            <p className="hint">Entries are permanent; the latest one for a class counts.</p>
            {classId !== "" && problems.length > 0 && <ul className="hint problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
            {error && <Banner tone="bad" title="The backend refused these figures">{error}</Banner>}
            <div className="row end"><button type="button" onClick={() => setOpen(false)}>Cancel</button><button type="submit" className="primary" disabled={busy || problems.length > 0}>{busy ? "Saving..." : "Save figures"}</button></div>
          </form>
        )}
      </Section>
    </div>
  );
}
