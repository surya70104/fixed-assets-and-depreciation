import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { assets, blockRules, bookRows, classPM, classSW, scheduleRules } from "../test/fixtures";
import { mockApi, renderWithSession } from "../test/fakeApi";
import RegisterScreen from "./RegisterScreen";

const routes = () => ({
  "GET /api/asset-classes": [classPM, classSW],
  "GET /api/assets": assets,
  "GET /api/component-status": { entity_id: 1, as_on: "2026-11-26", needs_assessment: 0, not_configured: 0, not_configured_classes: [], rows: [] },
  "GET /api/book-depreciation": { fy_label: "2026-27", assets_with_errors: 1, rows: bookRows },
  "GET /api/rule-sets/schedule_ii/rules": scheduleRules,
  "GET /api/rule-sets/it_block_rates/rules": blockRules("Rules 1962", "2020-04-01", null),
});

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Register", () => {
  it("groups by class with subtotals and Indian grouping, and shows both bases", async () => {
    mockApi(routes());
    renderWithSession(<RegisterScreen />);
    await screen.findByRole("button", { name: "Open PM-001" });
    const table = screen.getByRole("table", { name: "Asset register" });
    expect(await within(table).findByText(/PM – Plant and machinery/)).toBeInTheDocument();
    expect(within(table).getByText(/SW – Software and licences/)).toBeInTheDocument();
    expect(within(table).getAllByText("₹10,00,000.00").length).toBeGreaterThan(0);
    expect(within(table).getByText("Schedule II")).toBeInTheDocument();
    expect(within(table).getByText("Ind AS")).toBeInTheDocument();
  });

  it("shows only a block link for tax, never a tax WDV on the asset", async () => {
    mockApi(routes());
    renderWithSession(<RegisterScreen />);
    await screen.findByRole("button", { name: "Open PM-001" });
    const table = screen.getByRole("table", { name: "Asset register" });
    expect(within(table).getByText("Tax block class")).toBeInTheDocument();
    expect(within(table).getAllByText("PM_GENERAL").length).toBeGreaterThan(0);
    expect(within(table).queryByText(/tax wdv|tax written/i)).toBeNull();
  });

  it("shows an asset that could not be depreciated", async () => {
    mockApi(routes());
    renderWithSession(<RegisterScreen />);
    expect(await screen.findByText(/1 asset\(s\) could not be depreciated/)).toBeInTheDocument();
    expect(screen.getAllByText("error").length).toBeGreaterThan(0);
  });

  it("filters by category and by search", async () => {
    mockApi(routes());
    renderWithSession(<RegisterScreen />);
    await screen.findByRole("button", { name: "Open PM-001" });
    await userEvent.selectOptions(screen.getByLabelText("Filter by category"), "intangible");
    expect(screen.queryByRole("button", { name: "Open PM-001" })).toBeNull();
    expect(screen.getByRole("button", { name: "Open SW-001" })).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Filter by category"), "");
    await userEvent.type(screen.getByLabelText("Search assets"), "pump");
    expect(screen.getByRole("button", { name: "Open PM-002" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open SW-001" })).toBeNull();
  });

  it("filters by location including assets with none", async () => {
    mockApi(routes());
    renderWithSession(<RegisterScreen />);
    await screen.findByRole("button", { name: "Open PM-001" });
    await userEvent.selectOptions(screen.getByLabelText("Filter by location"), "__none__");
    expect(screen.getByRole("button", { name: "Open PM-002" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open PM-001" })).toBeNull();
  });

  it("creates an asset class with the right body", async () => {
    const m = mockApi({ ...routes(), "POST /api/asset-classes": classPM });
    renderWithSession(<RegisterScreen />);
    await userEvent.click(await screen.findByRole("button", { name: "+ Asset class" }));
    const form = await screen.findByRole("form", { name: "New asset class" });
    await userEvent.type(within(form).getByPlaceholderText("PM"), "VEH");
    await userEvent.type(within(form).getByPlaceholderText("Plant and machinery"), "Vehicles");
    await userEvent.click(within(form).getByRole("button", { name: "Create asset class" }));
    await waitFor(() => expect(m.callsTo("POST", "/api/asset-classes")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/asset-classes")?.body).toMatchObject({ entity_id: 1, code: "VEH", name: "Vehicles", asset_category: "ppe", schedule_ii_class_code: null, block_class_code: null });
  });
});
