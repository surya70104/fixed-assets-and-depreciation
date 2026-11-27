import { useState } from "react";
import { api } from "../api";
import { Badge, Banner, Drawer, ErrorBanner, Loading, Money, Section, type Tone } from "../components/ui";
import { fmtDate, humanise } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { Programme, VerificationItem, VerificationReport } from "../types";
import ScanImport from "./ScanImport";
import { AddAssets, ItemHistory, ProgrammeForm, RecordResult, TreatmentForm } from "./VerificationForms";

export const STATUS_LABEL: Record<VerificationItem["status"], { text: string; tone: Tone }> = {
  pending: { text: "To be checked", tone: "muted" },
  overdue: { text: "Not checked: cycle ended", tone: "bad" },
  verified: { text: "Checked, no difference", tone: "ok" },
  open_discrepancy: { text: "Discrepancy open", tone: "bad" },
  dealt_with: { text: "Discrepancy dealt with", tone: "info" },
  disposed_unverified: { text: "Disposed before being checked", tone: "muted" },
};

type DrawerState = null | { kind: "programme" } | { kind: "assets" } | { kind: "scans" } | { kind: "record" | "treat" | "history"; itemId: number };

const pct = (value: string | null) => (value === null ? "–" : `${Number(value)}%`);

export default function VerificationScreen() {
  const { entityId } = useSession();
  const programmes = useAsync(() => (entityId ? api.programmes(entityId) : Promise.resolve([] as Programme[])), [entityId]);
  const [picked, setPicked] = useState<number | null>(null);
  const selectedId = programmes.data?.find((p) => p.id === picked)?.id ?? programmes.data?.[0]?.id ?? null;
  const report = useAsync(() => (selectedId ? api.verificationReport(selectedId) : Promise.resolve(null)), [selectedId]);
  const [drawer, setDrawer] = useState<DrawerState>(null);
  const [filter, setFilter] = useState("");
  const [actionError, setActionError] = useState<Error | null>(null);

  // never show one programme's figures under another's name while the new answer is on its way
  const data = report.data && report.data.programme.id === selectedId ? report.data : null;
  const close = () => setDrawer(null);
  const saved = () => { setDrawer(null); report.reload(); };
  const drawerItem = drawer && "itemId" in drawer ? data?.items.find((i) => i.item_id === drawer.itemId) : undefined;

  async function act(work: () => Promise<unknown>, after: () => void) {
    setActionError(null);
    try {
      await work();
      after();
    } catch (e) {
      setActionError(e as Error);
    }
  }

  const empty = !!data && data.items.length === 0;
  const recorded = !!data && data.items.some((i) => i.records_count > 0);

  return (
    <div className="stack">
      <div className="toolbar">
        <div className="filters">
          <select aria-label="Programme" value={selectedId ?? ""} onChange={(e) => setPicked(Number(e.target.value))} disabled={!programmes.data?.length}>
            {!programmes.data?.length && <option value="">No programmes yet</option>}
            {(programmes.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name} ({fmtDate(p.cycle_start)} to {fmtDate(p.cycle_end)})</option>)}
          </select>
        </div>
        <div className="row">
          {data && !recorded && (
            <button type="button" className="link" onClick={() => act(() => api.deleteProgramme(data.programme.id), () => { setPicked(null); programmes.reload(); })}>Delete programme</button>
          )}
          {data && <button type="button" onClick={() => act(() => api.recheckProgramme(data.programme.id), report.reload)}>Re-check findings</button>}
          {data && <button type="button" onClick={() => setDrawer({ kind: "assets" })}>+ Select assets</button>}
          {data && data.items.length > 0 && <button type="button" onClick={() => setDrawer({ kind: "scans" })}>Import scans</button>}
          <button type="button" className="primary" onClick={() => setDrawer({ kind: "programme" })} disabled={!entityId}>+ New programme</button>
        </div>
      </div>

      <ErrorBanner error={programmes.error ?? report.error ?? actionError} />
      {programmes.data?.length === 0 && (
        <Banner tone="info" title="No verification programme yet">Create a programme for a cycle, then select the assets that will be physically checked.</Banner>
      )}
      {selectedId && !data && !report.error && <Loading what="Loading the programme" />}

      {data && (
        <>
          <Summary report={data} />
          <Section title="Selected assets" actions={
            <select aria-label="Filter by result" value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="">All results</option>
              {Object.entries(STATUS_LABEL).map(([key, v]) => <option key={key} value={key}>{v.text}</option>)}
            </select>
          }>
            <div className="table-wrap">
              <table aria-label="Verification items">
                <thead><tr><th>Asset</th><th>Register location</th><th className="r">Cost</th><th>Checked</th><th>Result</th><th>Treatment</th><th /></tr></thead>
                <tbody>
                  {empty && <tr><td colSpan={7} className="muted empty">No assets selected yet. Use "+ Select assets".</td></tr>}
                  {data.items.filter((i) => !filter || i.status === filter).map((i) => (
                    <ItemRow key={i.item_id} item={i} open={setDrawer}
                      onRemove={() => act(() => api.removeVerificationItem(i.item_id), report.reload)} />
                  ))}
                </tbody>
              </table>
            </div>
          </Section>
          {data.not_selected.length > 0 && (
            <Banner tone="warn" title={`${data.not_selected.length} physical asset(s) are not in this programme`}>
              {data.not_selected.map((c) => c.asset_code).join(", ")}
            </Banner>
          )}
        </>
      )}

      {drawer?.kind === "programme" && (
        <Drawer title="New verification programme" onClose={close}>
          <ProgrammeForm onDone={(p) => { setPicked(p.id); programmes.reload(); close(); }} />
        </Drawer>
      )}
      {drawer?.kind === "assets" && data && (
        <Drawer title="Select assets" onClose={close} wide><AddAssets programme={data.programme} candidates={data.not_selected} onDone={saved} /></Drawer>
      )}
      {drawer?.kind === "scans" && data && (
        <Drawer title="Import scanned results" onClose={() => { close(); report.reload(); }} wide><ScanImport programme={data.programme} onDone={saved} /></Drawer>
      )}
      {drawer?.kind === "record" && drawerItem && (
        <Drawer title="Record verification" onClose={close}><RecordResult item={drawerItem} onDone={saved} /></Drawer>
      )}
      {drawer?.kind === "treat" && drawerItem && (
        <Drawer title="Discrepancy treatment" onClose={close}><TreatmentForm item={drawerItem} onDone={saved} /></Drawer>
      )}
      {drawer?.kind === "history" && drawerItem && (
        <Drawer title={`History: ${drawerItem.asset_code}`} onClose={close} wide><ItemHistory itemId={drawerItem.item_id} /></Drawer>
      )}
    </div>
  );
}

function Summary({ report: r }: { report: VerificationReport }) {
  const f = r.ppe_facts;
  const left = r.required.count - r.verified_in_cycle.count - r.verified_late.count;
  return (
    <>
      {r.long_cycle && <Banner tone="warn" title="Long cycle">This cycle is {r.programme.cycle_months} months. Consider whether that is a reasonable interval.</Banner>}
      <div className="grid2">
        <Section title="Coverage against the cycle">
          <dl className="facts compact" aria-label="Coverage">
            <div><dt>Cycle</dt><dd>{fmtDate(r.programme.cycle_start)} to {fmtDate(r.programme.cycle_end)} ({r.programme.cycle_months} months)</dd></div>
            <div><dt>Selected assets checked</dt><dd><strong>{r.verified_in_cycle.count} of {r.required.count}</strong> ({pct(r.plan_coverage_pct)}) · by cost <Money value={r.verified_in_cycle.cost} /> of <Money value={r.required.cost} /> ({pct(r.plan_coverage_cost_pct)})</dd></div>
            <div><dt>Whole register checked</dt><dd><strong>{r.register_verified_in_cycle.count} of {r.register_total.count}</strong> ({pct(r.register_coverage_pct)}) · by cost {pct(r.register_coverage_cost_pct)}</dd></div>
            <div><dt>Still to check</dt><dd>{left}{r.verified_late.count > 0 && <> · {r.verified_late.count} checked late, after the cycle ended</>}</dd></div>
            <div><dt>Open discrepancies</dt><dd>{r.open_discrepancies > 0 ? <Badge tone="bad">{r.open_discrepancies}</Badge> : "0"}</dd></div>
          </dl>
        </Section>
        <Section title="Facts for CARO 3(i)(b)">
          <dl className="facts compact" aria-label="CARO facts">
            <div><dt>PPE in the register</dt><dd>{f.in_register} ({f.selected} selected, {f.verified_in_cycle} checked in the cycle)</dd></div>
            <div><dt>Discrepancies noticed</dt><dd>{f.discrepancies}</dd></div>
            <div><dt>Judged material</dt><dd>{f.material} ({f.material_dealt_with} dealt with, {f.material_open} open)</dd></div>
            <div><dt>Judged not material</dt><dd>{f.not_material}</dd></div>
            <div><dt>Materiality not decided</dt><dd>{f.materiality_not_decided}</dd></div>
            <div><dt>Books adjusted</dt><dd>{f.books_adjusted}</dd></div>
          </dl>
          <p className="hint">These are facts from the records, for property, plant and equipment only. Whether the interval is reasonable and what the report says are for the auditor. The CARO pack on the Outputs screen gathers them.</p>
        </Section>
      </div>
    </>
  );
}

function ItemRow({ item: i, open, onRemove }: { item: VerificationItem; open: (d: DrawerState) => void; onRemove: () => void }) {
  const status = STATUS_LABEL[i.status];
  const canRecord = i.status !== "disposed_unverified";
  return (
    <tr className={i.status === "open_discrepancy" || i.status === "overdue" ? "bad-row" : ""}>
      <td><strong>{i.asset_code}</strong><div className="small muted">{i.description} · {i.class_code}</div></td>
      <td>{i.location ?? "–"}</td>
      <td className="r"><Money value={i.whole_cost} /></td>
      <td>
        {i.record ? <>{fmtDate(i.record.verified_on)}<div className="small muted">by {i.record.verified_by}</div></> : <span className="muted">{i.planned_by ? `Check by ${fmtDate(i.planned_by)}` : "–"}</span>}
        {i.late && <Badge tone="warn">late</Badge>}
      </td>
      <td>
        <Badge tone={status.tone}>{status.text}</Badge>
        {i.record?.discrepancy_type && <div className="small named">{humanise(i.record.discrepancy_type)}: {i.record.discrepancy_note}</div>}
      </td>
      <td className="small">{i.treatment ? <>{i.treatment.action_note}<div className="muted">{humanise(i.treatment.materiality)}</div></> : <span className="muted">–</span>}</td>
      <td className="nowrap">
        {canRecord && <button type="button" onClick={() => open({ kind: "record", itemId: i.item_id })} aria-label={`${i.record ? "Correct" : "Record"} ${i.asset_code}`}>{i.record ? "Correct" : "Record"}</button>}
        {i.record?.discrepancy_type && <button type="button" onClick={() => open({ kind: "treat", itemId: i.item_id })} aria-label={`Treat ${i.asset_code}`}>Treat</button>}
        {i.records_count > 0 && <button type="button" className="link" onClick={() => open({ kind: "history", itemId: i.item_id })} aria-label={`History of ${i.asset_code}`}>History</button>}
        {i.records_count === 0 && <button type="button" className="link" onClick={onRemove} aria-label={`Remove ${i.asset_code}`}>Remove</button>}
      </td>
    </tr>
  );
}
