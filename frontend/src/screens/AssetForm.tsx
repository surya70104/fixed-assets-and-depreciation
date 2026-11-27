import { useMemo, useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, Field, Loading } from "../components/ui";
import { useAsync } from "../hooks";
import { amountAtLeast, cleanAmount, exceedsPercent, isValidAmount } from "../money";
import { useSession } from "../session";
import type { Asset, AssetClass, BasisName, ComponentPolicy, Finding } from "../types";
import ComponentFields, { componentProblems, emptyComponents, type ComponentForm } from "./ComponentFields";
import { policyInForce } from "./ComponentThresholds";

interface BasisForm {
  on: boolean;
  method: "straight_line" | "written_down";
  life: string;
  residual: string;
  lifeJust: string;
  residualJust: string;
}
interface OpeningForm {
  amount: string;
  accumulated: string;
}

const BASES: { key: BasisName; label: string }[] = [
  { key: "schedule_ii", label: "Schedule II (Companies Act)" },
  { key: "ind_as", label: "Ind AS 16" },
];

const emptyBasis = (): BasisForm => ({ on: true, method: "straight_line", life: "", residual: "0", lifeJust: "", residualJust: "" });
const isLife = (text: string) => /^\d+(\.\d{1,2})?$/.test(text.trim()) && Number(text) > 0 && Number(text) <= 200;

/** A number of years is not money, so the (float) Number is only used to COMPARE it with the standard life. */
export function departsFromStandard(life: string, standard: string | null | undefined): boolean {
  return !!standard && isLife(life) && Number(life) !== Number(standard);
}

export default function AssetForm({ classes, onChanged, onClose }: { classes: AssetClass[]; onChanged: () => void; onClose: () => void }) {
  const { entity, entityId, fy } = useSession();
  const month = entity?.financial_year_start_month ?? 4;
  const firstDay = `${fy}-${String(month).padStart(2, "0")}-01`;
  const schedule = useAsync(() => api.rules("schedule_ii", `${fy}-04-01`), [fy]);

  const [classId, setClassId] = useState<number | "">(classes[0]?.id ?? "");
  const [code, setCode] = useState("");
  const [description, setDescription] = useState("");
  const [location, setLocation] = useState("");
  const [cost, setCost] = useState("");
  const [quantity, setQuantity] = useState("");
  const [mode, setMode] = useState<"new" | "cutover">("new");
  const [acquiredOn, setAcquiredOn] = useState("");
  const [putToUseOn, setPutToUseOn] = useState("");
  const [availableOn, setAvailableOn] = useState("");
  const [shift, setShift] = useState("single");
  const [additional, setAdditional] = useState(false);
  const [businessUse, setBusinessUse] = useState("100");
  const [bases, setBases] = useState<Record<BasisName, BasisForm>>({ schedule_ii: emptyBasis(), ind_as: emptyBasis() });
  const [openingDate, setOpeningDate] = useState(firstDay);
  const [openings, setOpenings] = useState<Record<BasisName, OpeningForm>>({
    schedule_ii: { amount: "", accumulated: "" }, ind_as: { amount: "", accumulated: "" },
  });
  const [components, setComponents] = useState<ComponentForm>(emptyComponents);
  const policies = useAsync(() => (entityId ? api.componentPolicies(entityId) : Promise.resolve([] as ComponentPolicy[])), [entityId]);
  const [submitted, setSubmitted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<{ asset: Asset; findings: Finding[] } | null>(null);

  const cls = classes.find((c) => c.id === classId) ?? null;
  const land = !!cls?.is_land; // freehold land: no life, no components, no tax block
  const standardLife = useMemo(() => {
    if (!cls || cls.asset_category !== "ppe" || !cls.schedule_ii_class_code) return null;
    return schedule.data?.find((r) => r.class_code === cls.schedule_ii_class_code)?.life_years ?? null;
  }, [cls, schedule.data]);
  const residualLimit = schedule.data?.find((r) => r.class_code === "RESIDUAL_MAX")?.rate_pct ?? null;

  function patchBasis(key: BasisName, patch: Partial<BasisForm>) {
    setBases((b) => ({ ...b, [key]: { ...b[key], ...patch } }));
  }
  function patchOpening(key: BasisName, patch: Partial<OpeningForm>) {
    setOpenings((o) => ({ ...o, [key]: { ...o[key], ...patch } }));
  }

  // ---- blocking problems (the form will not submit) and warnings (it will, but a finding results) ----------------------
  const problems: string[] = [];
  if (classId === "") problems.push("Choose an asset class");
  if (!code.trim()) problems.push("Enter an asset code");
  if (!description.trim()) problems.push("Enter a description");
  if (!isValidAmount(cost)) problems.push("Cost must be an amount with at most two decimals");
  if (quantity.trim() !== "" && !(Number(quantity) > 0)) problems.push("Quantity must be more than zero, or left empty");
  if (!(Number(businessUse) >= 0 && Number(businessUse) <= 100)) problems.push("Business use must be between 0 and 100");
  if (acquiredOn && putToUseOn && putToUseOn < acquiredOn) problems.push("The put-to-use date cannot be before the acquisition date");
  const enabled = BASES.filter((b) => bases[b.key].on);
  if (enabled.length === 0) problems.push("Keep at least one basis (Schedule II or Ind AS)");
  for (const b of enabled) {
    const f = bases[b.key];
    if (!land && !isLife(f.life)) problems.push(`${b.label}: enter a useful life in years (more than 0)`);
    if (!land && !isValidAmount(f.residual)) problems.push(`${b.label}: residual value must be an amount`);
    if (mode === "cutover") {
      const o = openings[b.key];
      if (!isValidAmount(o.amount) || !isValidAmount(o.accumulated)) problems.push(`${b.label}: enter the opening cost and the accumulated depreciation`);
      else if (!amountAtLeast(cleanAmount(o.amount), cleanAmount(o.accumulated))) problems.push(`${b.label}: accumulated depreciation cannot exceed the opening cost`);
    }
  }
  if (mode === "cutover") {
    const m = /^\d{4}-(\d{2})-(\d{2})$/.exec(openingDate);
    if (!m || m[2] !== "01" || Number(m[1]) !== month) problems.push(`The cut-over date must be the first day of a financial year (for example ${firstDay})`);
  }

  if (!land) problems.push(...componentProblems(components, cost, code, enabled, mode === "cutover"));

  const warnings: { key: string; text: string }[] = [];
  for (const b of land ? [] : enabled) {
    const f = bases[b.key];
    if (cls?.asset_category === "ppe" && departsFromStandard(f.life, standardLife)) {
      warnings.push({
        key: `${b.key}-life`,
        text: `${b.label}: a life of ${Number(f.life)} years differs from Schedule II (${Number(standardLife)} years). ${f.lifeJust.trim() ? "The justification will be recorded." : "Without a written justification a defect will be raised."}`,
      });
    }
    if (residualLimit && isValidAmount(cost) && isValidAmount(f.residual)) {
      if (exceedsPercent(cleanAmount(f.residual), cleanAmount(cost), residualLimit)) {
        warnings.push({
          key: `${b.key}-residual`,
          text: `${b.label}: the residual value is above ${Number(residualLimit)}% of cost. ${f.residualJust.trim() ? "The justification will be recorded." : "Without a written justification a defect will be raised."}`,
        });
      }
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSubmitted(true);
    if (problems.length > 0 || entityId === null || classId === "") return;
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = {
        entity_id: entityId, code: code.trim(), description: description.trim(), asset_class_id: classId, cost: cleanAmount(cost),
        quantity: quantity.trim() || null, location: location.trim() || null, shift_type: land ? "single" : shift, is_additional_dep_eligible: !land && additional,
        business_use_pct: businessUse.trim(), acquired_on: acquiredOn || null, put_to_use_on: putToUseOn || null,
        available_for_use_on: availableOn || null,
        bases: enabled.map((b) => {
          if (land) return { basis: b.key, method: "not_depreciated", useful_life_years: null, residual: "0" };
          const f = bases[b.key];
          return {
            basis: b.key, method: f.method, useful_life_years: f.life.trim(), residual: cleanAmount(f.residual),
            life_justification: f.lifeJust.trim() || null, residual_justification: f.residualJust.trim() || null,
          };
        }),
        opening_balances: mode === "cutover"
          ? enabled.map((b) => ({ basis: b.key, occurred_on: openingDate, amount: cleanAmount(openings[b.key].amount), accumulated_depreciation: cleanAmount(openings[b.key].accumulated) }))
          : [],
        component_state: land ? "not_assessed" : components.choice,
        component_basis: land || components.choice === "not_assessed" ? null : components.basis.trim() || null,
        components: !land && components.choice === "componentised"
          ? components.parts.map((p) => ({
              code: p.code.trim(), description: p.description.trim(), cost: cleanAmount(p.cost),
              bases: enabled.map((b) => ({
                basis: b.key, method: bases[b.key].method, useful_life_years: p.bases[b.key].life.trim(), residual: cleanAmount(p.bases[b.key].residual),
                life_justification: p.bases[b.key].lifeJust.trim() || null,
              })),
              opening_balances: mode === "cutover"
                ? enabled.map((b) => ({ basis: b.key, amount: cleanAmount(p.bases[b.key].openingAmount), accumulated_depreciation: cleanAmount(p.bases[b.key].openingAccumulated) }))
                : [],
            }))
          : [],
      };
      const asset = await api.registerAsset(body);
      const open = await api.findings(entityId, { status: "open" });
      // the new asset and, if it was componentised, its parts
      const parts = components.choice === "componentised" ? (await api.assets(entityId)).filter((x) => x.parent_asset_id === asset.id) : [];
      const rows = [asset, ...parts];
      const baseIds = new Set(rows.flatMap((x) => x.bases.map((b) => b.id)));
      const assetIds = new Set(rows.map((x) => x.id));
      const mine = open.filter((f) => (f.subject_table === "asset_basis" && baseIds.has(f.subject_id)) || (f.subject_table === "asset" && assetIds.has(f.subject_id)));
      setCreated({ asset, findings: mine });
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function again() {
    setCreated(null);
    setSubmitted(false);
    setCode("");
    setDescription("");
    setCost("");
    setComponents(emptyComponents());
  }

  if (created) {
    return (
      <div className="stack">
        <Banner tone="ok" title={`Registered ${created.asset.code}`}>
          {mode === "cutover" ? "The opening balances were recorded as cut-over events." : "Events were recorded for the dates you entered, and the asset's dates are worked out from them."}
        </Banner>
        {created.findings.length === 0 ? (
          <Banner tone="ok" title="No findings">The useful life and residual value pass the Schedule II checks.</Banner>
        ) : (
          <div className="stack" aria-label="Findings raised">
            <Banner tone="warn" title={`${created.findings.length} finding(s) raised`}>
              These stay open until dealt with. Open the asset: each finding above says what it needs, such as a justification, a component assessment or the title-deed answer.
            </Banner>
            {created.findings.map((f) => (
              <div key={f.id} className="finding-row">
                <Badge tone={f.severity === "defect" ? "bad" : "warn"}>{f.severity}</Badge> {f.message}
              </div>
            ))}
          </div>
        )}
        <div className="row end">
          <button type="button" onClick={again}>Register another</button>
          <button type="button" className="primary" onClick={onClose}>Done</button>
        </div>
      </div>
    );
  }

  const showErr = (cond: boolean) => (submitted && cond ? "Required" : undefined);

  return (
    <form onSubmit={submit} className="stack" aria-label="Register asset" noValidate>
      <div className="seg" role="radiogroup" aria-label="Kind of asset">
        <button type="button" role="radio" aria-checked={mode === "new"} className={mode === "new" ? "on" : ""} onClick={() => setMode("new")}>New asset</button>
        <button type="button" role="radio" aria-checked={mode === "cutover"} className={mode === "cutover" ? "on" : ""} onClick={() => setMode("cutover")}>Cut-over asset (already in use)</button>
      </div>
      <div className="grid2">
        <Field label="Asset class" error={showErr(classId === "")}>
          <select value={classId} onChange={(e) => setClassId(e.target.value ? Number(e.target.value) : "")}>
            <option value="">Choose...</option>
            {classes.map((c) => <option key={c.id} value={c.id}>{c.code} {"–"} {c.name}</option>)}
          </select>
        </Field>
        <Field label="Asset code" error={showErr(!code.trim())}><input value={code} onChange={(e) => setCode(e.target.value)} placeholder="PM-001" /></Field>
      </div>
      <Field label="Description" error={showErr(!description.trim())}><input value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      <div className="grid3">
        <Field label="Location"><input value={location} onChange={(e) => setLocation(e.target.value)} placeholder="Plant 1" /></Field>
        <Field label="Cost (INR)" hint="Up to two decimals" error={submitted && !isValidAmount(cost) ? "Enter an amount" : undefined}>
          <input inputMode="decimal" value={cost} onChange={(e) => setCost(e.target.value)} placeholder="1000000.00" />
        </Field>
        <Field label="Quantity" hint="Leave empty if not known; CARO 3(i)(a) lists it as missing"><input inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} /></Field>
      </div>
      {cls && (
        <p className="hint">
          {land ? <>Freehold land: it is <strong>not depreciated</strong> and belongs to no income-tax block.</> : <>Tax block class: <strong>{cls.block_class_code ?? "none"}</strong> (from the asset class). The asset only points at its block; no tax value is held on it.</>}
          {standardLife && <> Schedule II life for {cls.schedule_ii_class_code}: <strong>{Number(standardLife)} years</strong>.</>}
        </p>
      )}

      {mode === "new" ? (
        <fieldset>
          <legend>Dates</legend>
          <div className="grid3">
            <Field label="Acquired on"><input type="date" value={acquiredOn} onChange={(e) => setAcquiredOn(e.target.value)} /></Field>
            <Field label="Put to use on" hint="Drives the 180-day tax test"><input type="date" value={putToUseOn} onChange={(e) => setPutToUseOn(e.target.value)} /></Field>
            <Field label="Available for use on" hint="Books; defaults to put to use"><input type="date" value={availableOn} onChange={(e) => setAvailableOn(e.target.value)} /></Field>
          </div>
        </fieldset>
      ) : (
        <fieldset>
          <legend>Cut-over</legend>
          <div className="grid3">
            <Field label="Cut-over date" hint="First day of a financial year"><input type="date" value={openingDate} onChange={(e) => setOpeningDate(e.target.value)} /></Field>
            <Field label="Originally acquired on"><input type="date" value={acquiredOn} onChange={(e) => setAcquiredOn(e.target.value)} /></Field>
            <Field label="Originally put to use on"><input type="date" value={putToUseOn} onChange={(e) => setPutToUseOn(e.target.value)} /></Field>
          </div>
        </fieldset>
      )}

      {schedule.loading && <Loading what="Loading Schedule II lives" />}
      {BASES.map((b) => {
        const f = bases[b.key];
        const departs = cls?.asset_category === "ppe" && departsFromStandard(f.life, standardLife);
        const residualHigh = !!residualLimit && isValidAmount(cost) && isValidAmount(f.residual) && exceedsPercent(cleanAmount(f.residual), cleanAmount(cost), residualLimit);
        return (
          <fieldset key={b.key} className={f.on ? "" : "off"}>
            <legend>
              <label className="check"><input type="checkbox" checked={f.on} onChange={(e) => patchBasis(b.key, { on: e.target.checked })} aria-label={`Use ${b.label}`} /> {b.label}</label>
            </legend>
            {f.on && land && <p className="hint">Not depreciated: there is no method, useful life or residual value to enter.</p>}
            {f.on && (
              <div className="stack">
                {!land && (<>
                <div className="grid3">
                  <Field label="Method">
                    <select value={f.method} onChange={(e) => patchBasis(b.key, { method: e.target.value as BasisForm["method"] })} aria-label={`${b.label} method`}>
                      <option value="straight_line">Straight line</option>
                      <option value="written_down">Written down value</option>
                    </select>
                  </Field>
                  <Field label="Useful life (years)" error={submitted && !isLife(f.life) ? "Enter years" : undefined}>
                    <input inputMode="decimal" value={f.life} onChange={(e) => patchBasis(b.key, { life: e.target.value })} aria-label={`${b.label} useful life`} />
                  </Field>
                  <Field label="Residual value (INR)">
                    <input inputMode="decimal" value={f.residual} onChange={(e) => patchBasis(b.key, { residual: e.target.value })} aria-label={`${b.label} residual value`} />
                  </Field>
                </div>
                <Field label={`Life justification${departs ? " (required)" : ""}`} error={departs && !f.lifeJust.trim() ? "A life that differs from Schedule II needs a written justification" : undefined}>
                  <textarea rows={2} value={f.lifeJust} onChange={(e) => patchBasis(b.key, { lifeJust: e.target.value })} aria-label={`${b.label} life justification`} placeholder="e.g. Two-shift use per the OEM report" />
                </Field>
                <Field label={`Residual justification${residualHigh ? " (required)" : ""}`} error={residualHigh && !f.residualJust.trim() ? "A residual above the limit needs a written justification" : undefined}>
                  <textarea rows={2} value={f.residualJust} onChange={(e) => patchBasis(b.key, { residualJust: e.target.value })} aria-label={`${b.label} residual justification`} />
                </Field>
                </>)}
                {mode === "cutover" && (
                  <div className="grid2">
                    <Field label="Opening cost brought forward (INR)">
                      <input inputMode="decimal" value={openings[b.key].amount} onChange={(e) => patchOpening(b.key, { amount: e.target.value })} aria-label={`${b.label} opening cost`} />
                    </Field>
                    <Field label={land ? "Accumulated impairment brought forward (INR, usually 0)" : "Opening accumulated depreciation (INR)"}>
                      <input inputMode="decimal" value={openings[b.key].accumulated} onChange={(e) => patchOpening(b.key, { accumulated: e.target.value })} aria-label={`${b.label} opening accumulated depreciation`} />
                    </Field>
                  </div>
                )}
              </div>
            )}
          </fieldset>
        );
      })}

      {!land && (<>
      <ComponentFields form={components} onChange={setComponents} cost={cost} bases={enabled} cutover={mode === "cutover"}
        policy={cls ? policyInForce(policies.data ?? [], cls.id) : null} standardLife={standardLife} />

      <fieldset>
        <legend>Tax and shifts</legend>
        <div className="grid3">
          <Field label="Shift working" hint="Schedule II Part C Note 6">
            <select value={shift} onChange={(e) => setShift(e.target.value)}>
              <option value="single">Single shift</option>
              <option value="double">Double shift</option>
              <option value="triple">Triple shift</option>
            </select>
          </Field>
          <Field label="Business use %"><input inputMode="decimal" value={businessUse} onChange={(e) => setBusinessUse(e.target.value)} /></Field>
          <label className="check pad"><input type="checkbox" checked={additional} onChange={(e) => setAdditional(e.target.checked)} /> Eligible for additional depreciation (s.33(8))</label>
        </div>
      </fieldset>
      </>)}

      {warnings.length > 0 && (
        <div className="stack" aria-label="Checks">
          {warnings.map((w) => <Banner key={w.key} tone="warn">{w.text}</Banner>)}
        </div>
      )}
      {submitted && problems.length > 0 && (
        <Banner tone="bad" title="Please fix these first">
          <ul>{problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </Banner>
      )}
      {error && <Banner tone="bad" title="The backend refused this asset">{error}</Banner>}
      <div className="row end">
        <button type="button" onClick={onClose}>Cancel</button>
        <button type="submit" className="primary" disabled={busy}>{busy ? "Saving..." : "Register asset"}</button>
      </div>
    </form>
  );
}
