import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AssetClass } from "../types";
import { asset, basis, blockRules, event, scheduleRules } from "../test/fixtures";
import { mockApi, renderWithSession } from "../test/fakeApi";
import AssetDetail from "./AssetDetail";
import AssetForm from "./AssetForm";
import ClassForm from "./ClassForm";

const land: AssetClass = { id: 20, entity_id: 1, code: "LAND", name: "Freehold land", asset_category: "ppe", schedule_ii_class_code: null, block_class_code: null, is_immovable: true, is_land: true };
const ruleRoutes = { "GET /api/rule-sets/schedule_ii/rules": scheduleRules, "GET /api/rule-sets/it_block_rates/rules": blockRules("R", "2020-01-01", null) };

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Freehold land", () => {
  it("creates a land class with no Schedule II line or tax block", async () => {
    const m = mockApi({ ...ruleRoutes, "POST /api/asset-classes": land });
    renderWithSession(<ClassForm onDone={() => {}} />);
    await userEvent.type(screen.getByPlaceholderText("PM"), "LAND");
    await userEvent.type(screen.getByPlaceholderText("Plant and machinery"), "Freehold land");
    await userEvent.click(screen.getByLabelText("Freehold land"));
    expect(screen.queryByText("Schedule II class")).toBeNull();
    expect(screen.queryByText("Income-tax block class")).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "Create asset class" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Create asset class" }));
    await waitFor(() => expect(m.callsTo("POST", "/api/asset-classes")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/asset-classes")?.body).toMatchObject({ asset_category: "ppe", is_land: true, is_immovable: true, schedule_ii_class_code: null, block_class_code: null });
  });

  it("registers land without asking for a life, components or tax details", async () => {
    const m = mockApi({ ...ruleRoutes, "GET /api/component-policies": [], "POST /api/assets": asset({ id: 60, bases: [] }), "GET /api/findings": [] });
    renderWithSession(<AssetForm classes={[land]} onChanged={() => {}} onClose={() => {}} />);
    expect(screen.queryByLabelText("Schedule II (Companies Act) useful life")).toBeNull();
    expect(screen.queryByLabelText("Component assessment")).toBeNull();
    expect(screen.queryByText("Tax and shifts")).toBeNull();
    await userEvent.type(screen.getByPlaceholderText("PM-001"), "LAND-1");
    await userEvent.type(screen.getByPlaceholderText("1000000.00"), "7000000");
    await userEvent.type(screen.getByLabelText("Description"), "Factory plot");
    await userEvent.click(screen.getByRole("button", { name: "Register asset" }));
    await waitFor(() => expect(m.callsTo("POST", "/api/assets")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/assets")?.body).toMatchObject({
      component_state: "not_assessed", components: [], shift_type: "single", is_additional_dep_eligible: false,
      bases: [{ basis: "schedule_ii", method: "not_depreciated", useful_life_years: null, residual: "0" }, { basis: "ind_as", method: "not_depreciated", useful_life_years: null, residual: "0" }],
    });
  });

  it("shows land as not depreciated, with a title-deed card and no component card", async () => {
    mockApi({
      "GET /api/assets/1": asset({ asset_class_id: 20, block_class_code: null, bases: [basis({ method: "not_depreciated", useful_life_years: null, residual: "0.00", life_source: "custom" })] }),
      "GET /api/assets/1/events": [event()], "GET /api/findings": [], "GET /api/asset-classes": [land], "GET /api/assets/1/title-deeds": [],
    });
    renderWithSession(<AssetDetail assetId={1} onChanged={() => {}} />);
    expect(await screen.findByText("Freehold land: not depreciated")).toBeInTheDocument();
    expect(await screen.findByText("Title deed (immovable property)")).toBeInTheDocument();
    const row = screen.getByText("Not depreciated (freehold land)").closest(".basis-row") as HTMLElement;
    expect(within(row).queryByRole("button", { name: /Edit/ })).toBeNull();
    expect(screen.queryByText("Components")).toBeNull();
  });
});
