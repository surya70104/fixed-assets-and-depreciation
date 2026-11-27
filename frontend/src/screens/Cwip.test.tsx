import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CwipBuckets, CwipProjectRow, CwipReport } from "../types";
import { mockApi, renderWithSession } from "../test/fakeApi";
import { CwipEventForm, CwipHistory, ProjectForm } from "./CwipForms";
import CwipScreen from "./CwipScreen";

const b = (over: Partial<CwipBuckets> = {}): CwipBuckets => ({ under_1: "0.00", years_1_2: "0.00", years_2_3: "0.00", over_3: "0.00", total: "0.00", ...over });
const row = (over: Partial<CwipProjectRow> = {}): CwipProjectRow => ({
  id: 4, entity_id: 1, kind: "ppe", code: "CWIP-01", name: "New line", started_on: "2022-04-01", original_plan_cost: "500000.00",
  planned_completion: "2025-03-31", state: "in_progress", cost_to_date: "600000.00", balance: "600000.00", overdue: true, over_cost: true,
  expected_completion: null, expected_cost: null, closed_on: null, linked_asset_id: null, linked_asset_code: null, linked_asset_cost: null, events_count: 1, ...over,
});
const ageing = (basis: "spend_date" | "project_start", amounts: CwipBuckets) => (["ppe", "intangible"] as const).map((kind) => ({
  kind, basis, rows: (["in_progress", "suspended", "total"] as const).map((status) => ({ status, amounts: kind === "ppe" && status !== "suspended" ? amounts : b() })),
}));
const report: CwipReport = {
  fy_start_year: 2026, as_at: "2026-11-26", balance_ppe: "600000.00", balance_intangible: "0.00", balance_total: "600000.00",
  projects: [row(), row({ id: 5, code: "CWIP-02", state: "suspended", overdue: false, over_cost: false, events_count: 0 }),
    row({ id: 6, code: "CWIP-03", state: "capitalised", balance: "0.00", closed_on: "2026-06-01", overdue: false, over_cost: false })],
  ageing: [...ageing("spend_date", b({ under_1: "600000.00", total: "600000.00" })), ...ageing("project_start", b({ over_3: "600000.00", total: "600000.00" }))],
  completion_schedule: [{ code: "CWIP-01", name: "New line", kind: "ppe", status: "in_progress", overdue: true, over_cost: true, original_plan_cost: "500000.00",
    planned_completion: "2025-03-31", expected_completion: null, bucket: null, amounts: b() }],
  not_estimated: ["CWIP-01"],
};
const spendEvent = { id: 31, cwip_id: 4, event_type: "spend" as const, occurred_on: "2026-05-01", amount: "600000.00", expected_completion: null, expected_cost: null,
  asset_id: null, note: null, supersedes_event_id: null, is_void: false, correction_reason: null, is_effective: true, superseded_by_event_id: null };

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Screen 5: CWIP", () => {
  it("shows both ageing bases on request, says neither is confirmed, and separates suspended and closed projects", async () => {
    mockApi({ "GET /api/cwip": report });
    renderWithSession(<CwipScreen />);
    const table = await screen.findByRole("table", { name: "Ageing: Capital work in progress" });
    expect(screen.getByText("Which date starts the ageing is not confirmed")).toBeInTheDocument();
    const inProgress = () => within(screen.getByRole("table", { name: "Ageing: Capital work in progress" })).getByText("Projects in progress").closest("tr")!;
    expect(inProgress().children[1].textContent).toBe("₹6,00,000.00"); // under one year, by spending date
    expect(within(table).getByText("Projects temporarily suspended")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Ageing basis"), "project_start");
    expect(inProgress().children[4].textContent).toBe("₹6,00,000.00"); // more than three years, from the start
    expect(screen.getByRole("table", { name: "Ageing: Intangible assets under development" })).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Suspended projects" })).getByText("CWIP-02")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Closed projects" })).getByText("Not linked to a register asset")).toBeInTheDocument();
  });

  it("flags the overdue, over-cost project with no completion date", async () => {
    mockApi({ "GET /api/cwip": report });
    renderWithSession(<CwipScreen />);
    expect(await screen.findByText("Completion date needed")).toBeInTheDocument();
    const schedule = screen.getByRole("table", { name: "Completion schedule" });
    expect(within(schedule).getByText("Overdue")).toBeInTheDocument();
    expect(within(schedule).getByText("Over cost")).toBeInTheDocument();
    expect(within(schedule).getByText("No date given")).toBeInTheDocument();
  });

  it("offers Delete only for an empty project and lets a viewer change nothing", async () => {
    mockApi({ "GET /api/cwip": report });
    renderWithSession(<CwipScreen />);
    expect(await screen.findByRole("button", { name: "Delete CWIP-02" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete CWIP-01" })).toBeNull();
    cleanup();
    localStorage.setItem("oak.userId", "3");
    renderWithSession(<CwipScreen />);
    await screen.findByRole("table", { name: "Completion schedule" });
    expect(screen.getByRole("button", { name: "+ New project" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Record entry for CWIP-01" })).toBeNull();
    expect(screen.getByRole("button", { name: "History of CWIP-01" })).toBeInTheDocument();
  });

  it("creates a project with its original plan", async () => {
    const m = mockApi({ "POST /api/cwip": {} });
    const done = vi.fn();
    renderWithSession(<ProjectForm onDone={done} />);
    const save = screen.getByRole("button", { name: "Create project" });
    await userEvent.type(screen.getByLabelText("Project code"), "C-1");
    await userEvent.type(screen.getByLabelText("Project name"), "Boiler house");
    await userEvent.type(screen.getByLabelText("Planned cost"), "10,00,000");
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Planned completion"), "2027-03-31");
    await userEvent.click(save);
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(m.lastCall("POST", "/api/cwip")?.body).toMatchObject({ kind: "ppe", original_plan_cost: "1000000", started_on: "2026-04-01", planned_completion: "2027-03-31" });
  });

  it("asks for a reason to suspend and sends the entry", async () => {
    const m = mockApi({ "GET /api/assets": [], "POST /api/cwip/4/events": spendEvent });
    renderWithSession(<CwipEventForm project={row()} onDone={() => {}} />);
    await userEvent.selectOptions(screen.getByLabelText("What happened"), "suspend");
    const save = screen.getByRole("button", { name: "Save entry" });
    await userEvent.type(screen.getByLabelText("Reason or note"), "short");
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Reason or note"), " of approvals for now");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/cwip/4/events")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/cwip/4/events")?.body).toMatchObject({ event_type: "suspend", note: "short of approvals for now" });
  });

  it("voids a wrong entry only with a reason", async () => {
    const m = mockApi({ "GET /api/cwip/4/events": [spendEvent], "POST /api/cwip-events/31/correct": spendEvent });
    renderWithSession(<CwipHistory project={row()} onChanged={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Correct entry 31" }));
    await userEvent.click(screen.getByLabelText(/Void this entry/));
    const voidButton = screen.getByRole("button", { name: "Void entry" });
    expect(voidButton).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Correction reason"), "Booked to the wrong project");
    await userEvent.click(voidButton);
    await waitFor(() => expect(m.callsTo("POST", "/api/cwip-events/31/correct")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/cwip-events/31/correct")?.body).toEqual({ correction_reason: "Booked to the wrong project", void: true });
  });
});
