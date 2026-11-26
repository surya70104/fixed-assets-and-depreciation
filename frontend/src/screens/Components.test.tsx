import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ComponentRow, ComponentStatus } from "../types";
import { asset, assets, blockRules, bookRows, classPM, classSW, scheduleRules } from "../test/fixtures";
import { mockApi, renderWithSession } from "../test/fakeApi";
import AssetForm from "./AssetForm";
import { componentProblems, emptyComponents, emptyPart, splitTotals } from "./ComponentFields";
import ComponentPanel from "./ComponentPanel";
import ComponentThresholds, { policyInForce } from "./ComponentThresholds";
import RegisterScreen from "./RegisterScreen";

const checkRow = (over: Partial<ComponentRow> = {}): ComponentRow => ({
  asset_id: 1, code: "PM-001", description: "CNC lathe", asset_class_id: 10, class_code: "PM", component_state: "not_assessed", component_basis: null,
  check: "needs_assessment", main_part_cost: "1000000.00", whole_cost: "1000000.00", cost_threshold: "500000.00", part_pct_guidance: "10.00",
  policy_effective_from: "2026-04-01", components: [], assessed_cost: null, cost_changed_since_assessment: false, finding_id: 9, ...over,
});
const statusOf = (rows: ComponentRow[], notConfigured: string[] = ["SW"]): ComponentStatus => ({
  entity_id: 1, as_on: "2026-11-26", needs_assessment: rows.filter((r) => r.check === "needs_assessment").length,
  not_configured: rows.filter((r) => r.check === "not_configured").length, not_configured_classes: notConfigured, rows,
});
const policy = { id: 1, entity_id: 1, asset_class_id: 10, effective_from: "2020-01-01", cost_threshold: "500000.00", part_pct_guidance: "10.00", note: null };
const BASES = [{ key: "schedule_ii" as const, label: "Schedule II" }];

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("component helpers", () => {
  it("picks the latest threshold that has started, and the later entry for the same date", () => {
    const list = [policy, { ...policy, id: 2, effective_from: "2024-04-01", cost_threshold: "900.00" }, { ...policy, id: 3, effective_from: "2024-04-01", cost_threshold: "700.00" },
      { ...policy, id: 4, effective_from: "2999-01-01" }];
    expect(policyInForce(list, 10, "2026-01-01")?.cost_threshold).toBe("700.00");
    expect(policyInForce(list, 10, "2023-01-01")?.id).toBe(1);
    expect(policyInForce(list, 11, "2026-01-01")).toBeNull();
  });
  it("works out what the main part keeps, exactly", () => {
    expect(splitTotals("1000000", [{ ...emptyPart(1), cost: "200000.10" }, { ...emptyPart(2), cost: "0.20" }])).toEqual({ parts: "200000.30", main: "799999.70" });
    expect(splitTotals("1000000", [emptyPart(1)])).toBeNull();
  });
  it("stops an impossible split and a thin basis", () => {
    const part = { ...emptyPart(1), code: "M", description: "Motor", cost: "100.00", bases: { ...emptyPart(1).bases, schedule_ii: { ...emptyPart(1).bases.schedule_ii, life: "5" } } };
    const form = { choice: "componentised" as const, basis: "", parts: [part] };
    expect(componentProblems(form, "1000", "A", BASES, false)).toEqual([]);
    expect(componentProblems(form, "100", "A", BASES, false).join()).toMatch(/must cost less/);
    expect(componentProblems(form, "1000", "M", BASES, false).join()).toMatch(/different codes/);
    expect(componentProblems(form, "1000", "A", BASES, true).join()).toMatch(/opening cost/);
    expect(componentProblems({ ...emptyComponents(), choice: "assessed_not_significant", basis: "short" }, "1", "A", BASES, false)).toHaveLength(1);
    expect(componentProblems(emptyComponents(), "1", "A", BASES, false)).toEqual([]);
  });
});

describe("Register: component checks", () => {
  const routes = () => ({
    "GET /api/asset-classes": [classPM, classSW],
    "GET /api/assets": assets,
    "GET /api/book-depreciation": { fy_label: "2026-27", assets_with_errors: 1, rows: bookRows },
    "GET /api/component-status": statusOf([checkRow(), checkRow({ asset_id: 2, code: "SW-001", component_state: "componentised", check: "assessed" }),
      checkRow({ asset_id: 3, code: "PM-002", check: "not_configured", cost_threshold: null })]),
  });

  it("says how many need an assessment, which classes have no threshold, and filters to them", async () => {
    mockApi(routes());
    renderWithSession(<RegisterScreen />);
    expect(await screen.findByText("1 asset(s) need a component assessment")).toBeInTheDocument();
    expect(screen.getByText(/No component threshold is set for: SW/)).toBeInTheDocument();
    expect(screen.getByText("needs assessment")).toBeInTheDocument();
    expect(screen.getByText("threshold not configured")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show them" }));
    expect(screen.getByRole("button", { name: "Open PM-001" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open PM-002" })).toBeNull();
  });
});

describe("Thresholds drawer", () => {
  it("shows 'not configured' and saves a threshold", async () => {
    const m = mockApi({ "GET /api/component-policies": [], "POST /api/component-policies": policy });
    const changed = vi.fn();
    renderWithSession(<ComponentThresholds classes={[classPM, classSW]} onChanged={changed} />);
    expect(await screen.findAllByText("Threshold not configured")).toHaveLength(2);
    await userEvent.selectOptions(await screen.findByLabelText("Threshold class"), "10");
    const save = screen.getByRole("button", { name: "Save threshold" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Cost threshold"), "5,00,000");
    await userEvent.click(save);
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(m.lastCall("POST", "/api/component-policies")?.body).toEqual({ entity_id: 1, asset_class_id: 10, effective_from: "2026-04-01", cost_threshold: "500000", part_pct_guidance: null, note: null });
  });

  it("gives a viewer no form", async () => {
    localStorage.setItem("oak.userId", "3");
    mockApi({ "GET /api/component-policies": [policy] });
    renderWithSession(<ComponentThresholds classes={[classPM]} onChanged={() => {}} />);
    expect(await screen.findByRole("table", { name: "Threshold history" })).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Set component threshold" })).toBeNull();
  });
});

describe("Asset drawer: components", () => {
  it("records 'not significant' only with a real basis", async () => {
    const m = mockApi({ "GET /api/component-status": statusOf([checkRow()]), "GET /api/assets/1/component-assessments": [], "POST /api/assets/1/component-assessment": {} });
    renderWithSession(<ComponentPanel asset={asset()} onChanged={() => {}} />);
    expect(await screen.findByText("Needs a component assessment")).toBeInTheDocument();
    expect(screen.getByText(/Parts can be listed only when an asset is first entered/)).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Assess" }));
    const submit = screen.getByRole("button", { name: "Record decision" });
    await userEvent.type(screen.getByLabelText("Assessment basis"), "short");
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Assessment basis"), ", and now a full reason");
    await userEvent.click(submit);
    await waitFor(() => expect(m.callsTo("POST", "/api/assets/1/component-assessment")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/assets/1/component-assessment")?.body).toEqual({ state: "assessed_not_significant", basis: "short, and now a full reason" });
  });

  it("lists the parts of a componentised asset with no Assess button", async () => {
    mockApi({
      "GET /api/component-status": statusOf([checkRow({ component_state: "componentised", check: "assessed", main_part_cost: "800000.00",
        components: [{ asset_id: 4, code: "PM-001-M", description: "Motor", cost: "200000.00", share_pct: "20.00", disposed_on: null }] })]),
      "GET /api/assets/1/component-assessments": [],
    });
    renderWithSession(<ComponentPanel asset={asset({ component_state: "componentised" })} onChanged={() => {}} />);
    const table = await screen.findByRole("table", { name: "Component parts" });
    expect(within(table).getByText("20%")).toBeInTheDocument();
    expect(within(table).getByText("₹8,00,000.00")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Assess" })).toBeNull();
  });
});

describe("Register form: componentise at entry", () => {
  it("sends the parts, and warns when an asset above the threshold is left unassessed", async () => {
    const m = mockApi({
      "GET /api/rule-sets/schedule_ii/rules": scheduleRules, "GET /api/rule-sets/it_block_rates/rules": blockRules("R", "2020-01-01", null),
      "GET /api/component-policies": [policy], "POST /api/assets": asset({ id: 50, bases: [] }), "GET /api/findings": [], "GET /api/assets": [],
    });
    renderWithSession(<AssetForm classes={[classPM]} onChanged={() => {}} onClose={() => {}} />);
    await userEvent.type(await screen.findByPlaceholderText("PM-001"), "NEW-1");
    await userEvent.type(screen.getByPlaceholderText("1000000.00"), "1000000");
    await userEvent.type(screen.getByLabelText("Description"), "Press");
    await userEvent.click(screen.getByLabelText("Use Ind AS 16"));
    await userEvent.type(screen.getByLabelText("Schedule II (Companies Act) useful life"), "15");
    expect(await screen.findByText(/You can save it as Not assessed/)).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("Component assessment"), "componentised");
    await userEvent.type(screen.getByLabelText("Part 1 code"), "NEW-1-M");
    await userEvent.type(screen.getByLabelText("Part 1 description"), "Motor");
    await userEvent.type(screen.getByLabelText("Part 1 cost"), "200000");
    await userEvent.type(screen.getByLabelText("Part 1 Schedule II (Companies Act) life"), "5");
    await userEvent.click(screen.getByRole("button", { name: "Register asset" }));
    await waitFor(() => expect(m.callsTo("POST", "/api/assets")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/assets")?.body).toMatchObject({
      cost: "1000000", component_state: "componentised",
      components: [{ code: "NEW-1-M", description: "Motor", cost: "200000", bases: [{ basis: "schedule_ii", useful_life_years: "5", residual: "0" }], opening_balances: [] }],
    });
  });
});
