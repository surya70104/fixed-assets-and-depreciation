// Stage 16 additions to an asset: missing particulars, splitting it into components, and the impairment indicator log.
import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Banner, ErrorBanner, Field, Loading, Money, Section } from "../components/ui";
import { fmtDate, fyLabel, INDICATOR_LABEL } from "../format";
import { cleanAmount, isValidAmount, sumAmounts } from "../money";
import { useSession } from "../session";
import type { Asset, ImpairmentIndicator, IndicatorCategory } from "../types";
import { todayIso } from "./ComponentThresholds";

const isQuantity = (value: string) => /^\d+(\.\d{1,3})?$/.test(value) && Number(value) > 0;
/** An exact comparison of two amounts: BigInt paise, never floating point. */
const paise = (value: string) => BigInt(sumAmounts([value]).replace(".", ""));

// ------------------------------------------------------------------------------------------------ particulars -------
export function ParticularsForm({ asset, onSaved }: { asset: Asset; onSaved: () => void }) {
  const needsQuantity = asset.quantity === null;
  const needsLocation = !asset.location && asset.asset_category !== "intangible" && !asset.is_component;
  const [quantity, setQuantity] = useState("");
  const [location, setLocation] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!needsQuantity && !needsLocation) return null;
  const valid = (quantity !== "" || location.trim() !== "") && (quantity === "" || isQuantity(quantity));

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setBusy(true);
    setError(null);
    try {
      await api.setParticulars(asset.id, { quantity: quantity || null, location: location.trim() || null });
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title="Particulars not recorded">
      <form onSubmit={submit} className="stack" aria-label="Record particulars">
        <p className="hint">CARO 3(i)(a) asks for full particulars, including quantity and location. The app never assumes them.</p>
        <div className="grid2">
          {needsQuantity && <Field label="Quantity"><input inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} aria-label="Quantity to record" /></Field>}
          {needsLocation && <Field label="Location"><input value={location} onChange={(e) => setLocation(e.target.value)} aria-label="Location to record" /></Field>}
        </div>
        {error && <Banner tone="bad">{error}</Banner>}
        <div className="row end"><button type="submit" disabled={!valid || busy}>{busy ? "Saving..." : "Save particulars"}</button></div>
      </form>
    </Section>
  );
}

// ------------------------------------------------------------------------------------------------ split -------------
interface PartDraft { code: string; description: string; cost: string; life: Record<string, string>; why: string }
const emptyPart = (): PartDraft => ({ code: "", description: "", cost: "", life: {}, why: "" });
const BASIS_LABEL: Record<string, string> = { schedule_ii: "Schedule II", ind_as: "Ind AS" };

export function SplitPanel({ asset, onSaved }: { asset: Asset; onSaved: () => void }) {
  const { fy } = useSession();
  const [open, setOpen] = useState(false);
  const [splitOn, setSplitOn] = useState(`${fy}-04-01`);
  const [reason, setReason] = useState("");
  const [parts, setParts] = useState<PartDraft[]>([emptyPart()]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const change = (i: number, patch: Partial<PartDraft>) => setParts((all) => all.map((p, n) => (n === i ? { ...p, ...patch } : p)));

  const problems: string[] = [];
  if (!splitOn) problems.push("Choose the date: the first day of a financial year");
  else if (splitOn > todayIso()) problems.push("The split date cannot be in the future");
  if (reason.trim().length < 10) problems.push("Say why it is split and where the parts' cost comes from (at least 10 characters)");
  if (parts.some((p) => !p.code.trim() || !p.description.trim() || !isValidAmount(p.cost))) problems.push("Give each part a code, a description and a cost");
  else if (parts.some((p) => paise(p.cost) <= 0n) || paise(sumAmounts(parts.map((p) => cleanAmount(p.cost)))) >= paise(asset.cost)) {
    problems.push("Each part needs a cost above zero, and together less than the asset's cost: the main part keeps the rest");
  }
  if (parts.some((p) => Object.values(p.life).some((v) => v !== "" && !(Number(v) > 0)))) problems.push("A useful life must be above zero");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (problems.length) return;
    setBusy(true);
    setError(null);
    try {
      await api.splitAsset(asset.id, {
        split_on: splitOn, reason: reason.trim(),
        parts: parts.map((p) => ({
          code: p.code.trim(), description: p.description.trim(), cost: cleanAmount(p.cost),
          lives: Object.entries(p.life).filter(([, v]) => v !== "").map(([basis, v]) => ({ basis, useful_life_years: v, justification: p.why.trim() || null })),
        })),
      });
      setOpen(false);
      setParts([emptyPart()]);
      setReason("");
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title="Split into components" actions={!open && <button type="button" onClick={() => setOpen(true)}>Split this asset</button>}>
      <p className="hint">For a significant part found after the asset was entered. Cost and accumulated depreciation are divided in proportion to each part's cost; their totals do not change. Which parts are significant, and their cost and life, is your judgement.</p>
      {open && (
        <form onSubmit={submit} className="stack inset" aria-label="Split asset">
          <div className="grid2">
            <Field label="Split as at" hint="The first day of a financial year. Earlier years are not changed"><input type="date" value={splitOn} max={todayIso()} onChange={(e) => setSplitOn(e.target.value)} aria-label="Split date" /></Field>
            <Field label="Why, and how the cost was worked out"><input value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Split reason" /></Field>
          </div>
          <p>The asset's cost is <Money value={asset.cost} />.</p>
          {parts.map((p, i) => (
            <div key={i} className="stack inset" role="group" aria-label={`Part ${i + 1}`}>
              <div className="grid3">
                <Field label="Part code"><input value={p.code} onChange={(e) => change(i, { code: e.target.value })} aria-label={`Part ${i + 1} code`} /></Field>
                <Field label="Description"><input value={p.description} onChange={(e) => change(i, { description: e.target.value })} aria-label={`Part ${i + 1} description`} /></Field>
                <Field label="Its share of the cost (INR)"><input inputMode="decimal" value={p.cost} onChange={(e) => change(i, { cost: e.target.value })} aria-label={`Part ${i + 1} cost`} /></Field>
              </div>
              <div className="grid3">
                {asset.bases.filter((b) => b.useful_life_years !== null).map((b) => (
                  <Field key={b.basis} label={`Own life, ${BASIS_LABEL[b.basis]} (years)`} hint={`Empty keeps ${Number(b.useful_life_years)}`}>
                    <input inputMode="decimal" value={p.life[b.basis] ?? ""} onChange={(e) => change(i, { life: { ...p.life, [b.basis]: e.target.value } })} aria-label={`Part ${i + 1} life ${b.basis}`} />
                  </Field>
                ))}
                <Field label="Why that life"><input value={p.why} onChange={(e) => change(i, { why: e.target.value })} aria-label={`Part ${i + 1} life reason`} /></Field>
              </div>
              {parts.length > 1 && <div className="row end"><button type="button" className="link" onClick={() => setParts((all) => all.filter((_, n) => n !== i))}>Remove part {i + 1}</button></div>}
            </div>
          ))}
          <div className="row"><button type="button" onClick={() => setParts((all) => [...all, emptyPart()])}>+ Another part</button></div>
          <Banner tone="warn">A split cannot be undone. Afterwards, nothing dated before {splitOn || "that day"} can be added or changed on this asset or its parts.</Banner>
          {reason !== "" && problems.length > 0 && <ul className="hint problems">{problems.map((x) => <li key={x}>{x}</li>)}</ul>}
          {error && <Banner tone="bad" title="The split was refused; nothing changed">{error}</Banner>}
          <div className="row end"><button type="button" onClick={() => setOpen(false)}>Cancel</button><button type="submit" className="primary" disabled={busy || problems.length > 0}>{busy ? "Saving..." : `Split as at ${fyLabel(Number(splitOn.slice(0, 4)) || fy)}`}</button></div>
        </form>
      )}
    </Section>
  );
}

// ------------------------------------------------------------------------------------------------ indicators --------
export function IndicatorPanel({ assetId, indicators, error: loadError, onSaved }: {
  assetId: number; indicators: ImpairmentIndicator[] | undefined; error: Error | null | undefined; onSaved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [on, setOn] = useState(todayIso());
  const [category, setCategory] = useState<IndicatorCategory | "">("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const valid = on !== "" && category !== "" && description.trim().length >= 10;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setBusy(true);
    setError(null);
    try {
      await api.recordIndicator(assetId, { identified_on: on, category, description: description.trim() });
      setOpen(false);
      setCategory("");
      setDescription("");
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title="Impairment indicators" actions={!open && <button type="button" onClick={() => setOpen(true)}>Log an indicator</button>}>
      <p className="hint">A log of signs that the asset may be impaired. The categories are the app's own list. It does not work out a recoverable amount or decide whether there is a loss.</p>
      {loadError && <ErrorBanner error={loadError} />}
      {!indicators && !loadError && <Loading what="Loading indicators" />}
      {indicators?.length === 0 && <p className="muted">None logged.</p>}
      {!!indicators?.length && (
        <div className="table-wrap">
          <table aria-label="Impairment indicators">
            <thead><tr><th>Identified on</th><th>Source</th><th>Kind</th><th>What was observed</th></tr></thead>
            <tbody>{indicators.map((i) => <tr key={i.id}><td>{fmtDate(i.identified_on)}</td><td>{i.source === "external" ? "External" : "Internal"}</td><td>{INDICATOR_LABEL[i.category]}</td><td>{i.description}</td></tr>)}</tbody>
          </table>
        </div>
      )}
      {open && (
        <form onSubmit={submit} className="stack inset" aria-label="Log impairment indicator">
          <div className="grid2">
            <Field label="Identified on"><input type="date" value={on} max={todayIso()} onChange={(e) => setOn(e.target.value)} aria-label="Indicator date" /></Field>
            <Field label="Kind">
              <select value={category} onChange={(e) => setCategory(e.target.value as IndicatorCategory)} aria-label="Indicator kind">
                <option value="">Choose...</option>
                {Object.entries(INDICATOR_LABEL).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </Field>
          </div>
          <Field label="What was observed (at least 10 characters)"><textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} aria-label="Indicator description" /></Field>
          <p className="hint">Entries are permanent.</p>
          {error && <Banner tone="bad">{error}</Banner>}
          <div className="row end"><button type="button" onClick={() => setOpen(false)}>Cancel</button><button type="submit" className="primary" disabled={!valid || busy}>{busy ? "Saving..." : "Save indicator"}</button></div>
        </form>
      )}
    </Section>
  );
}
