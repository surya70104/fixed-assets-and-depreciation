import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Money } from "../components/ui";
import { fmtDate } from "../format";
import { useAsync } from "../hooks";
import { cleanAmount, isValidAmount } from "../money";
import { useSession } from "../session";
import type { AssetClass, ComponentPolicy } from "../types";

/** Today as YYYY-MM-DD in local time. */
export function todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** The entry that applies on a date: the latest that has started; a later entry for the same date replaces an earlier one. */
export function policyInForce(policies: ComponentPolicy[], classId: number, on: string = todayIso()): ComponentPolicy | null {
  const started = policies.filter((p) => p.asset_class_id === classId && p.effective_from <= on);
  started.sort((a, b) => a.effective_from.localeCompare(b.effective_from) || a.id - b.id);
  return started.at(-1) ?? null;
}

export default function ComponentThresholds({ classes, onChanged }: { classes: AssetClass[]; onChanged: () => void }) {
  const { entityId, canWrite, fy } = useSession();
  const policies = useAsync(() => (entityId ? api.componentPolicies(entityId) : Promise.resolve([] as ComponentPolicy[])), [entityId]);
  const [classId, setClassId] = useState<number | "">("");
  const [from, setFrom] = useState(`${fy}-04-01`);
  const [threshold, setThreshold] = useState("");
  const [pct, setPct] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const pctValid = pct === "" || (/^\d+(\.\d{1,2})?$/.test(pct) && Number(pct) > 0 && Number(pct) <= 100);
  const valid = classId !== "" && from !== "" && isValidAmount(threshold) && pctValid;
  const byClass = new Map(classes.map((c) => [c.id, c.code]));

  async function act(work: () => Promise<string>) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      setMessage(await work());
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid || entityId === null) return;
    void act(async () => {
      await api.setComponentPolicy({ entity_id: entityId, asset_class_id: classId, effective_from: from, cost_threshold: cleanAmount(threshold), part_pct_guidance: pct || null, note: note.trim() || null });
      policies.reload();
      setThreshold("");
      return `Threshold saved for ${byClass.get(classId)}. Assets of that class were re-checked.`;
    });
  }

  function recheck() {
    if (entityId === null) return;
    void act(async () => {
      const result = await api.refreshComponents(entityId);
      return `Re-checked: ${result.needs_assessment} asset(s) need a component assessment.`;
    });
  }

  return (
    <div className="stack">
      <p className="muted">An asset costing more than its class's threshold must be assessed for components: does it have a significant part with a different useful life? The company sets the amount; the app has no default.</p>
      <ErrorBanner error={policies.error} />
      {policies.loading && !policies.data ? <Loading what="Loading thresholds" /> : (
        <div className="table-wrap">
          <table aria-label="Thresholds in force">
            <thead><tr><th>Class</th><th className="r">Threshold in force today</th><th className="r">Part guidance</th><th>From</th></tr></thead>
            <tbody>
              {classes.map((c) => {
                const p = policyInForce(policies.data ?? [], c.id);
                return (
                  <tr key={c.id}>
                    <td><strong>{c.code}</strong> <span className="small muted">{c.name}</span></td>
                    <td className="r">{p ? <Money value={p.cost_threshold} /> : <Badge tone="warn">Threshold not configured</Badge>}</td>
                    <td className="r">{p?.part_pct_guidance ? `${Number(p.part_pct_guidance)}% of cost` : "–"}</td>
                    <td>{p ? fmtDate(p.effective_from) : "–"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {canWrite && (
        <form onSubmit={submit} className="stack inset" aria-label="Set component threshold">
          <strong>Set a threshold</strong>
          <div className="grid2">
            <Field label="Asset class">
              <select value={classId} onChange={(e) => setClassId(e.target.value ? Number(e.target.value) : "")} aria-label="Threshold class">
                <option value="">Choose...</option>
                {classes.map((c) => <option key={c.id} value={c.id}>{c.code} {"–"} {c.name}</option>)}
              </select>
            </Field>
            <Field label="Effective from"><input type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="Effective from" /></Field>
            <Field label="Cost threshold (INR)" hint="Assets costing MORE than this must be assessed" error={threshold !== "" && !isValidAmount(threshold) ? "Enter an amount" : undefined}>
              <input inputMode="decimal" value={threshold} onChange={(e) => setThreshold(e.target.value)} aria-label="Cost threshold" />
            </Field>
            <Field label="Part guidance (% of cost, optional)" hint="Guidance only: a person decides what is significant" error={pctValid ? undefined : "Between 0 and 100"}>
              <input inputMode="decimal" value={pct} onChange={(e) => setPct(e.target.value)} aria-label="Part guidance percent" />
            </Field>
          </div>
          <Field label="Note (optional)"><input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Approved accounting policy, April 2026" aria-label="Threshold note" /></Field>
          <p className="hint">Entries are never edited or deleted. To change a threshold, add a new one.</p>
          <div className="row end">
            <button type="button" onClick={recheck} disabled={busy}>Re-check all assets</button>
            <button type="submit" className="primary" disabled={!valid || busy}>{busy ? "Saving..." : "Save threshold"}</button>
          </div>
        </form>
      )}
      {error && <Banner tone="bad" title="The backend refused this">{error}</Banner>}
      {message && <Banner tone="ok">{message}</Banner>}

      {(policies.data ?? []).length > 0 && (
        <div className="table-wrap">
          <table aria-label="Threshold history">
            <thead><tr><th>Class</th><th>From</th><th className="r">Threshold</th><th>Note</th></tr></thead>
            <tbody>
              {(policies.data ?? []).map((p) => (
                <tr key={p.id}><td>{byClass.get(p.asset_class_id) ?? "?"}</td><td>{fmtDate(p.effective_from)}</td><td className="r"><Money value={p.cost_threshold} /></td><td className="small">{p.note ?? ""}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
