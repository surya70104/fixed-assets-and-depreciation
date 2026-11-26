import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Banner, Field, Loading } from "../components/ui";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { Category } from "../types";

export default function ClassForm({ onDone }: { onDone: () => void }) {
  const { entityId, fy } = useSession();
  const schedule = useAsync(() => api.rules("schedule_ii", `${fy}-04-01`), [fy]);
  const blocks = useAsync(() => api.rules("it_block_rates", `${fy}-04-01`), [fy]);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [category, setCategory] = useState<Category>("ppe");
  const [scheduleCode, setScheduleCode] = useState("");
  const [blockCode, setBlockCode] = useState("");
  const [immovable, setImmovable] = useState(false);
  const [land, setLand] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const lives = (schedule.data ?? []).filter((r) => r.life_years !== null && !r.class_code.startsWith("INTANGIBLE"));
  const missing = !code.trim() ? "Enter a short code" : !name.trim() ? "Enter a name" : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (missing || entityId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api.createClass({
        entity_id: entityId, code: code.trim(), name: name.trim(), asset_category: land ? "ppe" : category,
        schedule_ii_class_code: land ? null : scheduleCode || null, block_class_code: land ? null : blockCode || null,
        is_immovable: land || immovable, is_land: land,
      });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack" aria-label="New asset class">
      <p className="muted">An asset class groups similar assets. It also says which Schedule II line their useful life is compared with and which income-tax block they belong to.</p>
      <div className="grid2">
        <Field label="Code"><input value={code} onChange={(e) => setCode(e.target.value)} placeholder="PM" maxLength={40} /></Field>
        <Field label="Name"><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Plant and machinery" /></Field>
      </div>
      <label className="check"><input type="checkbox" checked={land} onChange={(e) => setLand(e.target.checked)} aria-label="Freehold land" /> Freehold land (never depreciated)</label>
      {land && <Banner tone="info">Land in this class is property, plant and equipment and immovable property. It has no useful life, no depreciation and no income-tax block. This cannot be changed later. For land the company only leases, use a right-of-use class instead.</Banner>}
      <Field label="Category">
        <select disabled={land} value={land ? "ppe" : category} onChange={(e) => setCategory(e.target.value as Category)}>
          <option value="ppe">PPE (property, plant and equipment)</option>
          <option value="intangible">Intangible asset</option>
          <option value="rou">Right-of-use asset (lease)</option>
        </select>
      </Field>
      {land ? null : schedule.loading || blocks.loading ? <Loading what="Loading the rule library" /> : (
        <>
          <Field label="Schedule II class" hint="Used to check the useful life. Leave empty for intangibles and leases.">
            <select value={scheduleCode} onChange={(e) => setScheduleCode(e.target.value)}>
              <option value="">{"—"} none {"—"}</option>
              {lives.map((r) => <option key={r.class_code} value={r.class_code}>{r.class_code} {"–"} {r.description} ({Number(r.life_years)} years)</option>)}
            </select>
          </Field>
          <Field label="Income-tax block class" hint={blocks.data?.[0] ? `Rates from ${blocks.data[0].version_label}` : undefined}>
            <select value={blockCode} onChange={(e) => setBlockCode(e.target.value)}>
              <option value="">{"—"} none {"—"}</option>
              {(blocks.data ?? []).map((r) => <option key={r.class_code} value={r.class_code}>{r.class_code} {"–"} {r.description} ({Number(r.rate_pct)}%)</option>)}
            </select>
          </Field>
        </>
      )}
      <label className="check"><input type="checkbox" checked={land || immovable} disabled={land} onChange={(e) => setImmovable(e.target.checked)} /> Land or buildings (immovable property: each asset must answer the title-deed question)</label>
      {error && <Banner tone="bad" title="Could not create the class">{error}</Banner>}
      <div className="row end">
        <button type="submit" className="primary" disabled={busy || !!missing}>{busy ? "Saving..." : "Create asset class"}</button>
      </div>
      {missing && <p className="hint">{missing}</p>}
    </form>
  );
}
