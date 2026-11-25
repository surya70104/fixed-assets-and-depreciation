import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { block, blockRules, drill, provisionRules } from "../test/fixtures";
import { mockApi, renderWithSession } from "../test/fakeApi";
import BlocksScreen from "./BlocksScreen";

const base = (over: Record<string, unknown> = {}) => ({
  "GET /api/blocks": [block()],
  "GET /api/blocks/5/drilldown": drill(),
  "GET /api/rule-sets/it_block_rates/rules": blockRules("Income-tax Rules, 2026", "2026-04-01", null),
  "GET /api/rule-sets/it_depreciation_provisions/rules": provisionRules("Income-tax Act, 2025", "2026-04-01", null),
  ...over,
});

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Blocks", () => {
  it("shows the section 33 columns, Indian grouping and the sealed edition", async () => {
    mockApi(base());
    renderWithSession(<BlocksScreen />);
    const table = await screen.findByRole("table", { name: "Tax blocks" });
    for (const h of ["Opening WDV", "Additions (full rate)", "Additions (half rate)", "Deductions (sales)", "Additional dep.", "Depreciation", "Closing WDV"]) {
      expect(within(table).getByText(h)).toBeInTheDocument();
    }
    expect(await within(table).findByText("₹45,50,000.00")).toBeInTheDocument();
    expect(await screen.findByText("Income-tax Act, 2025")).toBeInTheDocument();
    expect(screen.getByText("Income-tax Rules, 2026")).toBeInTheDocument();
  });

  it("shows Checking... until the live comparison arrives, then In sync", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => { release = r; });
    mockApi(base({ "GET /api/blocks/5/drilldown": async () => { await gate; return drill(); } }));
    renderWithSession(<BlocksScreen />);
    expect(await screen.findByText("Checking...")).toBeInTheDocument();
    expect(screen.queryByText(/Out of date/)).toBeNull();
    release();
    expect(await screen.findByText("In sync")).toBeInTheDocument();
  });

  it("flags a block that no longer matches the events", async () => {
    mockApi(base({ "GET /api/blocks/5/drilldown": drill({ in_sync: false }) }));
    renderWithSession(<BlocksScreen />);
    expect(await screen.findByText(/Out of date: recompute/)).toBeInTheDocument();
  });

  it("computes one block with a POST", async () => {
    const m = mockApi(base({ "POST /api/blocks/5/compute": drill() }));
    renderWithSession(<BlocksScreen />);
    await userEvent.click(await screen.findByRole("button", { name: "Recompute PM_GENERAL" }));
    await waitFor(() => expect(m.callsTo("POST", "/api/blocks/5/compute")).toHaveLength(1));
  });

  it("drills down to days in use, pool and a note that a sale has no tax gain or loss", async () => {
    mockApi(base());
    renderWithSession(<BlocksScreen />);
    await userEvent.click(await screen.findByRole("button", { name: "Details of PM_GENERAL" }));
    const additions = await screen.findByRole("table", { name: "Additions" });
    expect(within(additions).getByText("326")).toBeInTheDocument();
    expect(within(additions).getByText("112")).toBeInTheDocument();
    expect(within(additions).getByText(/Full rate/)).toBeInTheDocument();
    expect(within(additions).getByText(/Half rate/)).toBeInTheDocument();
    const deductions = screen.getByRole("table", { name: "Deductions" });
    expect(within(deductions).getByText("SOLD")).toBeInTheDocument();
    expect(screen.getByText(/No tax gain or loss/)).toBeInTheDocument();
    expect(screen.getByText(/Income-tax Act, 2025, s\.33\(4\)/)).toBeInTheDocument();
  });

  it("recomputes the whole entity and summarises it", async () => {
    const m = mockApi(base({ "POST /api/blocks/recompute": { tax_year_label: "2026-27", blocks: [block()], errors: [], classes_without_block: { PM: ["PM-009"] }, assets_without_block_class: [] } }));
    renderWithSession(<BlocksScreen />);
    await userEvent.click(await screen.findByRole("button", { name: "Recompute all blocks" }));
    expect(await screen.findByText(/Recomputed 1 block\(s\) for 2026-27/)).toBeInTheDocument();
    expect(screen.getByText(/PM \(PM-009\)/)).toBeInTheDocument();
    expect(m.lastCall("POST", "/api/blocks/recompute")?.query.get("tax_year_start")).toBe("2026");
  });
});
