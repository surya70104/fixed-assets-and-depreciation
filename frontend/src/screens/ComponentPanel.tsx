import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Money, Section } from "../components/ui";
import { COMPONENT_LABEL, fmtDate } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { Asset, ComponentRow, ComponentState } from "../types";

/** The Components card in the asset drawer: where the asset stands, its parts, the history, and the Assess action. */
export default function ComponentPanel({ asset, onChanged }: { asset: Asset; onChanged: () => void }) {
  const { entityId, canWrite } = useSession();
  const status = useAsync(() => (entityId ? api.componentStatus(entityId) : Promise.resolve(null)), [entityId, asset.id, asset.version]);
  const history = useAsync(() => api.componentHistory(asset.id), [asset.id, asset.version]);
  const [assessing, setAssessing] = useState(false);

  if (asset.is_component) {
    const parent = status.data?.rows.find((r) => r.asset_id === asset.parent_asset_id);
    return (
      <Section title="Components">
        <p>This is a significant part of <strong>{parent?.code ?? `asset #${asset.parent_asset_id}`}</strong>. It is assessed together with that asset.</p>
      </Section>
    );
  }

  const row = status.data?.rows.find((r) => r.asset_id === asset.id);
  const hasLiveParts = !!row?.components.some((c) => !c.disposed_on);
  return (
    <Section title="Components" actions={canWrite && row && row.check !== "disposed" && !hasLiveParts && !assessing && <button type="button" onClick={() => setAssessing(true)}>Assess</button>}>
      <ErrorBanner error={status.error ?? history.error} />
      {!row ? (status.loading ? <Loading what="Checking components" /> : null) : (
        <div className="stack">
          <CheckMessage row={row} />
          {row.component_basis && <p className="small"><strong>Basis:</strong> {row.component_basis}</p>}
          {row.cost_changed_since_assessment && (
            <Banner tone="warn" title="Cost has changed since this assessment">
              It was assessed at <Money value={row.assessed_cost} />; the whole asset now costs <Money value={row.whole_cost} />. Check that the decision still holds.
            </Banner>
          )}
          {row.components.length > 0 && (
            <div className="table-wrap">
              <table aria-label="Component parts">
                <thead><tr><th>Part</th><th className="r">Cost</th><th className="r">Share of whole</th></tr></thead>
                <tbody>
                  <tr><td>Main part ({row.code})</td><td className="r"><Money value={row.main_part_cost} /></td><td className="r muted">rest</td></tr>
                  {row.components.map((c) => (
                    <tr key={c.asset_id}>
                      <td><strong>{c.code}</strong> <span className="small muted">{c.description}{c.disposed_on ? ` · disposed ${fmtDate(c.disposed_on)}` : ""}</span></td>
                      <td className="r"><Money value={c.cost} /></td>
                      <td className="r">{c.disposed_on ? "–" : `${Number(c.share_pct)}%`}</td>
                    </tr>
                  ))}
                  <tr className="total"><td>Whole asset</td><td className="r"><Money value={row.whole_cost} /></td><td /></tr>
                </tbody>
              </table>
            </div>
          )}
          {row.component_state === "not_assessed" && row.check !== "disposed" && (
            <p className="hint">Parts can be listed only when an asset is first entered (new or cut-over). Splitting an asset that already has history would also split its past depreciation, which this version does not do. If this asset needs splitting, leave it "Not assessed".</p>
          )}
          {assessing && <AssessForm asset={asset} onCancel={() => setAssessing(false)} onDone={() => { setAssessing(false); status.reload(); history.reload(); onChanged(); }} />}
          {(history.data ?? []).length > 0 && (
            <ul className="small muted" aria-label="Assessment history">
              {(history.data ?? []).map((h) => <li key={h.id}>{fmtDate(h.assessed_on)}: {COMPONENT_LABEL[h.state]}{h.basis_text ? ` — ${h.basis_text}` : ""}</li>)}
            </ul>
          )}
        </div>
      )}
    </Section>
  );
}

function CheckMessage({ row }: { row: ComponentRow }) {
  const badge = <Badge tone={row.component_state === "not_assessed" ? "warn" : "ok"}>{COMPONENT_LABEL[row.component_state]}</Badge>;
  const cost = <>Whole asset cost <Money value={row.whole_cost} />.</>;
  if (row.check === "needs_assessment") {
    return <Banner tone="bad" title="Needs a component assessment">{cost} It is above the threshold of <Money value={row.cost_threshold} /> for class {row.class_code}, so a finding is open.</Banner>;
  }
  if (row.check === "not_configured") {
    return <Banner tone="warn" title="Threshold not configured">{cost} No component threshold is set for class {row.class_code}, so this asset has not been tested. That does not mean it passed.</Banner>;
  }
  return (
    <p>
      {badge} {cost}{" "}
      {row.check === "below_threshold" && <>It is not above the threshold of <Money value={row.cost_threshold} />, so no assessment is required.</>}
      {row.check === "disposed" && "The asset has been disposed of."}
    </p>
  );
}

function AssessForm({ asset, onDone, onCancel }: { asset: Asset; onDone: () => void; onCancel: () => void }) {
  const [state, setState] = useState<ComponentState>(asset.component_state === "assessed_not_significant" ? "not_assessed" : "assessed_not_significant");
  const [basis, setBasis] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = basis.trim().length >= 10;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setBusy(true);
    setError(null);
    try {
      await api.assessComponents(asset.id, { state, basis: basis.trim() });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack inset" aria-label="Assess components">
      <Field label="Decision">
        <select value={state} onChange={(e) => setState(e.target.value as ComponentState)} aria-label="Decision">
          <option value="assessed_not_significant">Assessed: no part is significant</option>
          {asset.component_state !== "not_assessed" && <option value="not_assessed">Withdraw the assessment (back to Not assessed)</option>}
        </select>
      </Field>
      <Field label={state === "not_assessed" ? "Why is it being withdrawn?" : "Basis for this decision"} hint="At least 10 characters. It is kept permanently with your name and the date." error={basis.length > 0 && !valid ? "Write a little more" : undefined}>
        <textarea rows={3} value={basis} onChange={(e) => setBasis(e.target.value)} aria-label="Assessment basis" />
      </Field>
      {error && <Banner tone="bad">{error}</Banner>}
      <div className="row end"><button type="button" onClick={onCancel}>Cancel</button><button type="submit" className="primary" disabled={!valid || busy}>{busy ? "Saving..." : "Record decision"}</button></div>
    </form>
  );
}
