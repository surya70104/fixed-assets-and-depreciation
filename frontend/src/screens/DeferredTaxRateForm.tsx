import { useState } from "react";
import { api } from "../api";
import { Banner, Field } from "../components/ui";

const RATE = /^\d{1,2}(\.\d{1,4})?$/;

/** The one number the bridge cannot work out. A person records it, with where it comes from. */
export default function DeferredTaxRateForm({ entityId, years, onDone, onCancel }: {
  entityId: number; years: { year: number; label: string }[]; onDone: () => void; onCancel: () => void;
}) {
  const [year, setYear] = useState(years[0].year);
  const [rate, setRate] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const goodRate = RATE.test(rate.trim()) && Number(rate) > 0;
  const ready = goodRate && reason.trim().length >= 10;

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.recordDeferredTaxRate({ entity_id: entityId, fy_start_year: year, rate_pct: rate.trim(), reason: reason.trim() });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack inset" role="group" aria-label="Record a rate">
      <p className="hint">Enter the rate the company expects to apply when the difference reverses, including any surcharge and cess. The app does not suggest one; confirm it with a CA.</p>
      <div className="grid2">
        <Field label="Financial year">
          <select value={year} onChange={(e) => setYear(Number(e.target.value))} aria-label="Rate year">
            {years.map((y) => <option key={y.year} value={y.year}>{y.label}</option>)}
          </select>
        </Field>
        <Field label="Rate (%)" error={rate !== "" && !goodRate ? "A number above 0 and below 100, with up to four decimals" : undefined}>
          <input inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} aria-label="Rate percent" />
        </Field>
      </div>
      <Field label="Where this rate comes from (at least 10 characters)"><textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Rate reason" /></Field>
      <p className="hint">Saved rates cannot be edited. To correct one, save a new rate for the same year: the latest counts.</p>
      {error && <Banner tone="bad">{error}</Banner>}
      <div className="row end">
        <button type="button" onClick={onCancel}>Cancel</button>
        <button type="button" className="primary" disabled={!ready || busy} onClick={save}>{busy ? "Saving..." : "Save rate"}</button>
      </div>
    </div>
  );
}
