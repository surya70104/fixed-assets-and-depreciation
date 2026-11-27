import { Fragment, useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, Drawer, ErrorBanner, Field, Loading, Money, Section } from "../components/ui";
import { fmtDate, fyLabel, humanise } from "../format";
import { useAsync } from "../hooks";
import { cleanAmount, isValidAmount, sumAmounts } from "../money";
import { useSession } from "../session";
import type { Block, BlockCompute, EntityRecompute } from "../types";

interface Row {
  block: Block;
  drill: BlockCompute | undefined;
}

/** What the table shows for a block: the SAVED figures once computed, otherwise a live preview. */
function shown(row: Row) {
  const { block, drill } = row;
  const saved = block.closing_wdv !== null;
  const f = drill?.figures;
  return {
    saved,
    additionsFull: saved ? block.additions_full : f?.additions_full ?? null,
    additionsHalf: saved ? block.additions_half : f?.additions_half ?? null,
    deductions: saved ? block.deductions : f?.deductions ?? null,
    additional: saved ? block.additional_dep : f?.additional_claimed ?? null,
    depreciation: saved ? block.depreciation : f?.depreciation ?? null,
    closing: saved ? block.closing_wdv : f?.closing_wdv ?? null,
    opening: saved ? block.opening_wdv : f?.opening_wdv ?? block.opening_wdv,
  };
}

export default function BlocksScreen() {
  const { entityId, fy } = useSession();
  const taxYear = fy;
  const date = `${taxYear}-04-01`;
  const blocks = useAsync(() => (entityId ? api.blocks(entityId, taxYear) : Promise.resolve([] as Block[])), [entityId, taxYear]);
  const drills = useAsync(async () => Promise.all((blocks.data ?? []).map((b) => api.drilldown(b.id))), [blocks.data]);
  const rates = useAsync(() => api.rules("it_block_rates", date), [taxYear]);
  const provisions = useAsync(() => api.rules("it_depreciation_provisions", date), [taxYear]);

  const [open, setOpen] = useState<number | null>(null);
  const [busy, setBusy] = useState<number | "all" | null>(null);
  const [actionError, setActionError] = useState<Error | null>(null);
  const [recompute, setRecompute] = useState<EntityRecompute | null>(null);
  const [creating, setCreating] = useState(false);

  // match each live drill-down to its block BY ID: a stale answer for an earlier list must never be paired with the wrong block
  const drillById = new Map((drills.data ?? []).map((d) => [d.block.id, d]));
  const rows: Row[] = (blocks.data ?? []).map((block) => ({ block, drill: drillById.get(block.id) }));
  const reload = () => { blocks.reload(); };

  async function compute(id: number) {
    setBusy(id);
    setActionError(null);
    try {
      await api.computeBlock(id);
      reload();
    } catch (e) {
      setActionError(e as Error);
    } finally {
      setBusy(null);
    }
  }

  async function recomputeAll() {
    if (!entityId) return;
    setBusy("all");
    setActionError(null);
    try {
      setRecompute(await api.recomputeYear(entityId, taxYear));
      reload();
    } catch (e) {
      setActionError(e as Error);
    } finally {
      setBusy(null);
    }
  }

  const edition = rates.data?.[0];
  const law = provisions.data?.[0];
  const col = (pick: (r: ReturnType<typeof shown>) => string | null) => sumAmounts(rows.map((r) => pick(shown(r))));

  return (
    <div className="stack">
      <Banner tone="info" title={`Tax year ${fyLabel(taxYear)} (1 April ${taxYear} to 31 March ${taxYear + 1})`}>
        {edition && law ? (
          <>The law in force for this year: <strong>{law.version_label}</strong> (sections) and <strong>{edition.version_label}</strong> (rates). Sealed, effective {fmtDate(edition.effective_from)}{edition.effective_to ? ` to ${fmtDate(edition.effective_to)}` : " onwards"}.
            {" "}{!edition.verified && <Badge tone="warn" title="No Chartered Accountant has recorded verifying these rates against the gazette yet">not yet verified by a CA</Badge>}</>
        ) : rates.error ? <>No rule edition covers this year: {rates.error.message}</> : <Loading what="Loading the rules" />}
      </Banner>

      <div className="toolbar">
        <p className="muted">Section 33 block of assets. Depreciation is computed on the block, never on the asset.</p>
        <div className="row">
          <button type="button" onClick={() => setCreating(true)} disabled={!entityId}>+ New block</button>
          <button type="button" className="primary" onClick={recomputeAll} disabled={busy !== null || rows.length === 0}>
            {busy === "all" ? "Recomputing..." : "Recompute all blocks"}
          </button>
        </div>
      </div>

      <ErrorBanner error={actionError} />
      <ErrorBanner error={blocks.error ?? drills.error} />
      {recompute && <RecomputeSummary result={recompute} onClose={() => setRecompute(null)} />}

      {blocks.loading && !blocks.data ? <Loading what="Loading the blocks" /> : (
        <div className="table-wrap">
          <table className="blocks" aria-label="Tax blocks">
            <thead>
              <tr>
                <th>Block class</th><th className="r">Rate</th><th className="r">Opening WDV</th><th className="r" title="Put to use for 180 days or more, or acquired in an earlier tax year">Additions (full rate)</th>
                <th className="r" title="Acquired in this tax year and put to use for fewer than 180 days">Additions (half rate)</th><th className="r">Deductions (sales)</th>
                <th className="r">Additional dep.</th><th className="r">Depreciation</th><th className="r">Closing WDV</th><th>Status</th><th />
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={11} className="muted empty">No blocks for this tax year yet. Create one with "+ New block".</td></tr>}
              {rows.map((r) => {
                const s = shown(r);
                const sync = r.drill?.in_sync;
                return (
                  <Fragment key={r.block.id}>
                    <tr className={open === r.block.id ? "open" : ""}>
                      <td><strong>{r.block.block_class_code}</strong></td>
                      <td className="r">{Number(r.block.rate_pct)}%</td>
                      <td className="r"><Money value={s.opening} /></td>
                      <td className={`r ${s.saved ? "" : "preview"}`}><Money value={s.additionsFull} /></td>
                      <td className={`r ${s.saved ? "" : "preview"}`}><Money value={s.additionsHalf} /></td>
                      <td className={`r ${s.saved ? "" : "preview"}`}><Money value={s.deductions} /></td>
                      <td className={`r ${s.saved ? "" : "preview"}`}><Money value={s.additional} /></td>
                      <td className={`r ${s.saved ? "" : "preview"}`}><Money value={s.depreciation} /></td>
                      <td className={`r strong ${s.saved ? "" : "preview"}`}><Money value={s.closing} /></td>
                      <td>
                        {!r.drill ? <Badge tone="muted" title="Comparing the saved figures with today's events">Checking...</Badge>
                          : !s.saved ? <Badge tone="muted" title="The figures shown are a live preview, not yet saved">Not computed (preview)</Badge>
                            : sync ? <Badge tone="ok" title="The saved figures match today's events">In sync</Badge>
                              : <Badge tone="warn" title="Events changed since this block was computed">Out of date: recompute</Badge>}
                      </td>
                      <td className="nowrap">
                        <button type="button" className="link" onClick={() => setOpen(open === r.block.id ? null : r.block.id)} aria-expanded={open === r.block.id} aria-label={`Details of ${r.block.block_class_code}`}>
                          {open === r.block.id ? "Hide" : "Assets"}
                        </button>
                        <button type="button" onClick={() => compute(r.block.id)} disabled={busy !== null} aria-label={`${s.saved ? "Recompute" : "Compute"} ${r.block.block_class_code}`}>
                          {busy === r.block.id ? "..." : s.saved ? "Recompute" : "Compute"}
                        </button>
                      </td>
                    </tr>
                    {open === r.block.id && (
                      <tr className="detail"><td colSpan={11}>{r.drill ? <DrillDown drill={r.drill} /> : <Loading what="Loading the drill-down" />}</td></tr>
                    )}
                  </Fragment>
                );
              })}
              {rows.length > 1 && (
                <tr className="total">
                  <td colSpan={2}><strong>All blocks</strong></td>
                  <td className="r"><Money value={col((s) => s.opening)} /></td><td className="r"><Money value={col((s) => s.additionsFull)} /></td>
                  <td className="r"><Money value={col((s) => s.additionsHalf)} /></td><td className="r"><Money value={col((s) => s.deductions)} /></td>
                  <td className="r"><Money value={col((s) => s.additional)} /></td><td className="r"><Money value={col((s) => s.depreciation)} /></td>
                  <td className="r"><Money value={col((s) => s.closing)} /></td><td colSpan={2} />
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      <p className="hint">Closing WDV = opening + additions - deductions - depreciation. Click Assets on a row to see exactly which assets sit in each pool and how many days they were in use.</p>

      {creating && (
        <Drawer title="New tax block" onClose={() => setCreating(false)}>
          <NewBlock taxYear={taxYear} onDone={() => { setCreating(false); reload(); }} />
        </Drawer>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ drill-down ------
function DrillDown({ drill }: { drill: BlockCompute }) {
  const f = drill.figures;
  return (
    <div className="stack drill">
      <div className="grid2">
        <Section title="How the number is built">
          <dl className="facts compact">
            <div><dt>Opening WDV</dt><dd><Money value={f.opening_wdv} /> <span className="hint">({drill.opening_source === "prior_year_closing" ? "prior year's closing WDV" : "entered"})</span></dd></div>
            <div><dt>Full-rate pool</dt><dd><Money value={f.full_rate_pool} /> {"×"} {Number(f.rate_pct)}% = <Money value={f.normal_depreciation_full} /></dd></div>
            <div><dt>Half-rate pool</dt><dd><Money value={f.half_rate_pool} /> {"×"} {Number(f.rate_pct)}% {"×"} 50% = <Money value={f.normal_depreciation_half} /></dd></div>
            <div><dt>Additional depreciation</dt><dd><Money value={f.additional_claimed} /> <span className="hint">(this year <Money value={f.additional_current} /> + brought forward <Money value={f.additional_brought_forward} />; carried forward <Money value={f.additional_deferred} />)</span></dd></div>
            <div><dt>Total depreciation</dt><dd><strong><Money value={f.depreciation} /></strong></dd></div>
          </dl>
        </Section>
        <Section title="The law applied">
          <ul className="cites">
            <li><span className="muted">Block and WDV:</span> {drill.citations.block_wdv}</li>
            <li><span className="muted">180-day half-rate rule:</span> {drill.citations.half_rate_180_days}</li>
            <li><span className="muted">Additional depreciation:</span> {drill.citations.additional_depreciation}</li>
            <li><span className="muted">Capital gain if the block ceases:</span> {drill.citations.capital_gain_block_ceases}</li>
            <li><span className="muted">Rate:</span> {drill.citations.rate}</li>
          </ul>
        </Section>
      </div>

      <Section title={`Additions (${drill.additions.length})`}>
        <div className="table-wrap">
          <table aria-label="Additions">
            <thead><tr><th>Asset</th><th>Kind</th><th>Put to use</th><th className="r">Days in use</th><th>Pool</th><th className="r">Tax cost</th><th className="r">Additional dep. (this year / deferred)</th></tr></thead>
            <tbody>
              {drill.additions.length === 0 && <tr><td colSpan={7} className="muted empty">No assets were put to use in this block this year.</td></tr>}
              {drill.additions.map((a) => (
                <tr key={`${a.asset_id}-${a.kind}-${a.put_to_use_on}`}>
                  <td><strong>{a.asset_code}</strong></td>
                  <td>{a.kind === "improve" ? "Improvement" : "Acquisition"}</td>
                  <td>{fmtDate(a.put_to_use_on)}</td>
                  <td className="r">{a.days_in_use}</td>
                  <td>{a.bucket === "full" && a.days_in_use < 180 ? <Badge tone="ok" title="Acquired in an earlier tax year, so the half rate does not apply">Full rate (acquired in an earlier year)</Badge> : a.bucket === "full" ? <Badge tone="ok" title="180 days or more">Full rate ({"≥"} 180 days)</Badge> : a.bucket === "half" ? <Badge tone="warn" title="Fewer than 180 days">Half rate ({"<"} 180 days)</Badge> : <Badge>outside year</Badge>}</td>
                  <td className="r"><Money value={a.cost} /></td>
                  <td className="r">{a.additional_eligible ? <><Money value={a.additional_current} /> / <Money value={a.additional_deferred} /></> : <span className="muted">not eligible</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="hint">The half rate applies only to an asset acquired in this tax year and put to use for fewer than 180 days in it. Days run from the date put to use to 31 March, both included. It is worked out from the dates every time, never stored: correct the date on the Register and recompute.</p>
      </Section>

      <Section title={`Deductions: sales in the year (${drill.deductions.length})`}>
        <div className="table-wrap">
          <table aria-label="Deductions">
            <thead><tr><th>Asset</th><th>Sold on</th><th className="r">Consideration</th></tr></thead>
            <tbody>
              {drill.deductions.length === 0 && <tr><td colSpan={3} className="muted empty">No sales in this block this year.</td></tr>}
              {drill.deductions.map((d) => <tr key={d.asset_id}><td><strong>{d.asset_code}</strong></td><td>{fmtDate(d.occurred_on)}</td><td className="r"><Money value={d.consideration} /></td></tr>)}
              {drill.deductions.length > 0 && <tr className="total"><td colSpan={2}>Total applied to the block</td><td className="r"><Money value={f.deductions} /></td></tr>}
            </tbody>
          </table>
        </div>
        <p className="hint"><strong>No tax gain or loss</strong> arises on these sales while the block survives: the consideration simply reduces the block (full-rate side first, then the half-rate additions). The books still recognise their own gain or loss on the Register.</p>
      </Section>

      {Number(f.excess_consideration) > 0 && (
        <Banner tone="warn" title="Sale consideration is more than the block holds">
          <Money value={f.excess_consideration} /> of consideration could not reduce the block (it never goes below nil). That excess is a capital gain situation ({drill.citations.capital_gain_block_ceases}); it is flagged, not computed here.
        </Banner>
      )}
      {drill.not_yet_put_to_use.length > 0 && <Banner tone="info" title="Bought but not yet put to use">{drill.not_yet_put_to_use.join(", ")} are not additions until they are put to use.</Banner>}
      {drill.warnings.length > 0 && (
        <Banner tone="warn" title="Notes">
          <ul>{drill.warnings.map((w) => <li key={w}>{humanise(w.replace(":", " : "))}</li>)}</ul>
        </Banner>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ summaries -------
function RecomputeSummary({ result, onClose }: { result: EntityRecompute; onClose: () => void }) {
  const missing = Object.entries(result.classes_without_block);
  return (
    <Banner tone={result.errors.length ? "warn" : "ok"} title={`Recomputed ${result.blocks.length} block(s) for ${result.tax_year_label}`}>
      {result.errors.length > 0 && <ul>{result.errors.map((e) => <li key={e.block_id}><strong>{e.block_class_code}</strong>: {e.error}</li>)}</ul>}
      {missing.length > 0 && <p>Assets with tax activity but no block yet: {missing.map(([cls, codes]) => `${cls} (${codes.join(", ")})`).join("; ")}. Create the block to include them.</p>}
      {result.assets_without_block_class.length > 0 && <p>Assets with no block class: {result.assets_without_block_class.join(", ")}.</p>}
      <button type="button" className="link" onClick={onClose}>Dismiss</button>
    </Banner>
  );
}

function NewBlock({ taxYear, onDone }: { taxYear: number; onDone: () => void }) {
  const { entityId } = useSession();
  const rates = useAsync(() => api.rules("it_block_rates", `${taxYear}-04-01`), [taxYear]);
  const [code, setCode] = useState("");
  const [opening, setOpening] = useState("0.00");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const valid = !!code && isValidAmount(opening);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid || entityId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api.createBlock({ entity_id: entityId, block_class_code: code, tax_year_start: taxYear, opening_wdv: cleanAmount(opening) });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack" aria-label="New block">
      <p className="muted">A block belongs to one entity, one block class and one tax year ({fyLabel(taxYear)}). If the previous year's block exists, this year's opening WDV is taken from it when you compute.</p>
      <Field label="Block class">
        <select value={code} onChange={(e) => setCode(e.target.value)}>
          <option value="">Choose...</option>
          {(rates.data ?? []).map((r) => <option key={r.class_code} value={r.class_code}>{r.class_code} {"–"} {r.description} ({Number(r.rate_pct)}%)</option>)}
        </select>
      </Field>
      <Field label="Opening WDV (INR)" hint="Only used when there is no prior-year block (a cut-over)" error={isValidAmount(opening) ? undefined : "Enter an amount"}>
        <input inputMode="decimal" value={opening} onChange={(e) => setOpening(e.target.value)} />
      </Field>
      {error && <Banner tone="bad" title="Could not create the block">{error}</Banner>}
      <div className="row end"><button type="submit" className="primary" disabled={!valid || busy}>{busy ? "Saving..." : "Create block"}</button></div>
    </form>
  );
}
