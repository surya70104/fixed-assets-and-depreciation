import { Badge, Banner, Field, Money } from "../components/ui";
import { amountAtLeast, cleanAmount, exceedsPercent, isValidAmount, sumAmounts } from "../money";
import type { BasisName, ComponentPolicy } from "../types";

export type ComponentChoice = "not_assessed" | "assessed_not_significant" | "componentised";

export interface PartBasisForm { life: string; residual: string; lifeJust: string; openingAmount: string; openingAccumulated: string }
export interface PartForm { id: number; code: string; description: string; cost: string; bases: Record<BasisName, PartBasisForm> }
export interface ComponentForm { choice: ComponentChoice; basis: string; parts: PartForm[] }

const emptyPartBasis = (): PartBasisForm => ({ life: "", residual: "0", lifeJust: "", openingAmount: "", openingAccumulated: "" });
export const emptyPart = (id: number): PartForm => ({ id, code: "", description: "", cost: "", bases: { schedule_ii: emptyPartBasis(), ind_as: emptyPartBasis() } });
export const emptyComponents = (): ComponentForm => ({ choice: "not_assessed", basis: "", parts: [emptyPart(1)] });

const isLife = (text: string) => /^\d+(\.\d{1,2})?$/.test(text.trim()) && Number(text) > 0 && Number(text) <= 200;

/** What the parts add up to, and what is left for the main part (exact amounts). Null until every cost typed is valid. */
export function splitTotals(cost: string, parts: PartForm[]): { parts: string; main: string } | null {
  if (!isValidAmount(cost) || parts.some((p) => !isValidAmount(p.cost))) return null;
  const total = sumAmounts(parts.map((p) => cleanAmount(p.cost)));
  return { parts: total, main: sumAmounts([cleanAmount(cost), `-${total}`]) };
}

/** Everything that stops the form being sent. */
export function componentProblems(form: ComponentForm, cost: string, assetCode: string, bases: { key: BasisName; label: string }[], cutover: boolean): string[] {
  if (form.choice === "assessed_not_significant") {
    return form.basis.trim().length < 10 ? ["Components: write the basis for 'not significant' (at least 10 characters)"] : [];
  }
  if (form.choice !== "componentised") return [];
  const problems: string[] = [];
  if (form.parts.length === 0) problems.push("Components: add at least one part");
  const codes = [assetCode.trim(), ...form.parts.map((p) => p.code.trim())];
  if (new Set(codes).size !== codes.length) problems.push("Components: the asset and each part need different codes");
  form.parts.forEach((p, i) => {
    const name = `Part ${i + 1}`;
    if (!p.code.trim() || !p.description.trim()) problems.push(`${name}: enter a code and a description`);
    if (!isValidAmount(p.cost) || amountAtLeast("0", cleanAmount(p.cost))) problems.push(`${name}: enter a cost above zero`);
    for (const b of bases) {
      const f = p.bases[b.key];
      if (!isLife(f.life)) problems.push(`${name}, ${b.label}: enter a useful life in years`);
      if (!isValidAmount(f.residual)) problems.push(`${name}, ${b.label}: residual value must be an amount`);
      if (cutover && (!isValidAmount(f.openingAmount) || !isValidAmount(f.openingAccumulated))) problems.push(`${name}, ${b.label}: enter this part's opening cost and accumulated depreciation`);
    }
  });
  const totals = splitTotals(cost, form.parts);
  if (totals && amountAtLeast("0", totals.main)) problems.push("Components: the parts must cost less than the whole asset, because the main part keeps the rest");
  return problems;
}

export default function ComponentFields({ form, onChange, cost, bases, cutover, policy, standardLife }: {
  form: ComponentForm; onChange: (next: ComponentForm) => void; cost: string; bases: { key: BasisName; label: string }[];
  cutover: boolean; policy: ComponentPolicy | null; standardLife: string | null;
}) {
  const above = !!policy && isValidAmount(cost) && !amountAtLeast(policy.cost_threshold, cleanAmount(cost));
  const totals = splitTotals(cost, form.parts);
  const patchPart = (id: number, patch: Partial<PartForm>) => onChange({ ...form, parts: form.parts.map((p) => (p.id === id ? { ...p, ...patch } : p)) });
  const patchBasis = (part: PartForm, key: BasisName, patch: Partial<PartBasisForm>) => patchPart(part.id, { bases: { ...part.bases, [key]: { ...part.bases[key], ...patch } } });

  return (
    <fieldset>
      <legend>Components</legend>
      <div className="stack">
        <p className="hint">
          {policy ? <>Component threshold for this class: <strong><Money value={policy.cost_threshold} /></strong>.</> : <><Badge tone="warn">Threshold not configured</Badge> for this class.</>}
          {" "}The cost entered above is the cost of the WHOLE asset.
        </p>
        <Field label="Component assessment">
          <select value={form.choice} onChange={(e) => onChange({ ...form, choice: e.target.value as ComponentChoice })} aria-label="Component assessment">
            <option value="not_assessed">Not assessed yet</option>
            <option value="assessed_not_significant">Assessed: no part is significant</option>
            <option value="componentised">Has significant parts (componentise)</option>
          </select>
        </Field>
        {above && form.choice === "not_assessed" && (
          <Banner tone="warn">This asset is above the component threshold. You can save it as Not assessed, and an open finding will be raised.</Banner>
        )}
        {form.choice !== "not_assessed" && (
          <Field label={form.choice === "componentised" ? "How was the cost split? (optional)" : "Basis for 'not significant' (required)"}>
            <textarea rows={2} value={form.basis} onChange={(e) => onChange({ ...form, basis: e.target.value })} aria-label="Component basis" />
          </Field>
        )}
        {form.choice === "componentised" && (
          <>
            <p className="hint">Each part is depreciated on its own life, using the same method, dates, class and tax block as the asset. A life different from Schedule II{standardLife ? ` (${Number(standardLife)} years)` : ""} needs a justification.</p>
            {form.parts.map((p, i) => {
              const share = policy?.part_pct_guidance && isValidAmount(p.cost) && isValidAmount(cost) ? exceedsPercent(cleanAmount(p.cost), cleanAmount(cost), policy.part_pct_guidance) : null;
              return (
                <div key={p.id} className="stack inset" role="group" aria-label={`Part ${i + 1}`}>
                  <div className="grid3">
                    <Field label="Part code"><input value={p.code} onChange={(e) => patchPart(p.id, { code: e.target.value })} aria-label={`Part ${i + 1} code`} /></Field>
                    <Field label="Part description"><input value={p.description} onChange={(e) => patchPart(p.id, { description: e.target.value })} aria-label={`Part ${i + 1} description`} /></Field>
                    <Field label="Part cost (INR)" hint={share === null ? undefined : `${share ? "Above" : "Not above"} the ${Number(policy!.part_pct_guidance)}% guidance`}>
                      <input inputMode="decimal" value={p.cost} onChange={(e) => patchPart(p.id, { cost: e.target.value })} aria-label={`Part ${i + 1} cost`} />
                    </Field>
                  </div>
                  {bases.map((b) => (
                    <div key={b.key} className="stack">
                      <div className="grid3">
                        <Field label={`${b.label}: life (years)`}><input inputMode="decimal" value={p.bases[b.key].life} onChange={(e) => patchBasis(p, b.key, { life: e.target.value })} aria-label={`Part ${i + 1} ${b.label} life`} /></Field>
                        <Field label="Residual (INR)"><input inputMode="decimal" value={p.bases[b.key].residual} onChange={(e) => patchBasis(p, b.key, { residual: e.target.value })} aria-label={`Part ${i + 1} ${b.label} residual`} /></Field>
                        <Field label="Life justification"><input value={p.bases[b.key].lifeJust} onChange={(e) => patchBasis(p, b.key, { lifeJust: e.target.value })} aria-label={`Part ${i + 1} ${b.label} life justification`} /></Field>
                      </div>
                      {cutover && (
                        <div className="grid2">
                          <Field label="This part's opening cost (INR)"><input inputMode="decimal" value={p.bases[b.key].openingAmount} onChange={(e) => patchBasis(p, b.key, { openingAmount: e.target.value })} aria-label={`Part ${i + 1} ${b.label} opening cost`} /></Field>
                          <Field label="This part's accumulated depreciation (INR)"><input inputMode="decimal" value={p.bases[b.key].openingAccumulated} onChange={(e) => patchBasis(p, b.key, { openingAccumulated: e.target.value })} aria-label={`Part ${i + 1} ${b.label} opening accumulated`} /></Field>
                        </div>
                      )}
                    </div>
                  ))}
                  {form.parts.length > 1 && <div className="row end"><button type="button" className="link" onClick={() => onChange({ ...form, parts: form.parts.filter((x) => x.id !== p.id) })}>Remove part {i + 1}</button></div>}
                </div>
              );
            })}
            <div className="row wrap">
              <button type="button" onClick={() => onChange({ ...form, parts: [...form.parts, emptyPart(Math.max(0, ...form.parts.map((p) => p.id)) + 1)] })}>+ Add part</button>
              {totals && <span className="hint">Parts <strong><Money value={totals.parts} /></strong> · main part keeps <strong><Money value={totals.main} /></strong></span>}
            </div>
          </>
        )}
      </div>
    </fieldset>
  );
}
