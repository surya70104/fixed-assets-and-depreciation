import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { classPM, finding, reconRun, trialBalance } from "../test/fixtures";
import { mockApi, renderWithSession, reply } from "../test/fakeApi";
import ReconciliationScreen from "./ReconciliationScreen";

const mapping = { id: 1, entity_id: 1, account_code: "1001", account_name: "Plant and Machinery - Cost", role: "gross_block", asset_class_id: 10, created_by: 1, created_at: "2026-11-25T10:00:00Z", version: 1 };

const base = (over: Record<string, unknown> = {}) => ({
  "GET /api/spine/trial-balance": trialBalance,
  "GET /api/asset-classes": [classPM],
  "GET /api/ledger-mappings": [mapping],
  "GET /api/reconciliations": [{ id: 7 }],
  "GET /api/reconciliations/7": reconRun,
  "GET /api/findings": [
    finding({ id: 4 }),
    finding({ id: 5, finding_type: "NON_STANDARD_LIFE_NO_JUSTIFICATION", message: "Life differs from Schedule II" }),
    finding({ id: 6, status: "resolved", resolution_kind: "explained", resolution_note: "Timing of year end invoice", message: "Old one" }),
  ],
  ...over,
});

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Reconciliation", () => {
  it("shows the locked Trial Balance connection", async () => {
    mockApi(base());
    renderWithSession(<ReconciliationScreen />);
    expect(await screen.findByText("Locked Trial Balance connected")).toBeInTheDocument();
    expect(screen.getAllByText("fixture:DEMO-FA:FY2026-27:signed-off").length).toBeGreaterThan(0);
  });

  it("shows the lock guard when the Trial Balance is not locked, and cannot run", async () => {
    mockApi(base({ "GET /api/spine/trial-balance": reply(409, { detail: "The Trial Balance for FY 2026-27 is not locked." }) }));
    renderWithSession(<ReconciliationScreen />);
    expect(await screen.findByText(/Lock guard/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run reconciliation" })).toBeDisabled();
  });

  it("saves a ledger mapping with the right body", async () => {
    const m = mockApi(base({ "GET /api/ledger-mappings": [], "PUT /api/ledger-mappings": mapping }));
    renderWithSession(<ReconciliationScreen />);
    await userEvent.selectOptions(await screen.findByLabelText("Role of 1001"), "gross_block");
    await userEvent.selectOptions(screen.getByLabelText("Class of 1001"), "10");
    await userEvent.click(screen.getByRole("button", { name: "Save mapping of 1001" }));
    await waitFor(() => expect(m.callsTo("PUT", "/api/ledger-mappings")).toHaveLength(1));
    expect(m.lastCall("PUT", "/api/ledger-mappings")?.body).toMatchObject({ entity_id: 1, account_code: "1001", role: "gross_block", asset_class_id: 10 });
  });

  it("runs the reconciliation and shows named differences class by class", async () => {
    const m = mockApi(base({ "POST /api/reconciliations/run": reconRun }));
    renderWithSession(<ReconciliationScreen />);
    const tie = await screen.findByRole("table", { name: "Register versus locked Trial Balance" });
    expect(within(tie).getByText(/exceeds the ledger by ₹3,00,000.00/)).toBeInTheDocument();
    expect(within(tie).getByText("Whole entity")).toBeInTheDocument();
    expect(screen.getByText("2 open finding(s)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Run reconciliation" }));
    await waitFor(() => expect(m.callsTo("POST", "/api/reconciliations/run")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/reconciliations/run")?.body).toEqual({ entity_id: 1, fy_start_year: 2026, basis: "schedule_ii" });
  });

  it("lists the capitalisation flag under items to review", async () => {
    mockApi(base());
    renderWithSession(<ReconciliationScreen />);
    const flags = await screen.findByRole("table", { name: "Items to review" });
    expect(within(flags).getByText("PM-002 - addition")).toBeInTheDocument();
  });

  it("explains a reconciliation finding only with a real sentence", async () => {
    const m = mockApi(base({ "POST /api/findings/4/resolve": finding({ id: 4, status: "resolved", resolution_kind: "explained" }) }));
    renderWithSession(<ReconciliationScreen />);
    const item = await screen.findByRole("article", { name: "Finding 4" });
    await userEvent.click(within(item).getByRole("button", { name: "Explain finding 4" }));
    const submit = within(item).getByRole("button", { name: /Resolve with this explanation/ });
    expect(submit).toBeDisabled();
    await userEvent.type(within(item).getByLabelText("Explanation"), "short");
    expect(submit).toBeDisabled();
    await userEvent.type(within(item).getByLabelText("Explanation"), " but now a proper explanation");
    await userEvent.click(submit);
    await waitFor(() => expect(m.callsTo("POST", "/api/findings/4/resolve")).toHaveLength(1));
    expect(String(m.lastCall("POST", "/api/findings/4/resolve")?.body?.note)).toContain("proper explanation");
  });

  it("offers no Explain for a finding that is fixed at its cause", async () => {
    mockApi(base());
    renderWithSession(<ReconciliationScreen />);
    const item = await screen.findByRole("article", { name: "Finding 5" });
    expect(within(item).queryByRole("button", { name: /Explain/ })).toBeNull();
    expect(within(item).getByText(/closed by fixing its cause/)).toBeInTheDocument();
  });

  it("shows resolved findings with their explanation", async () => {
    mockApi(base());
    renderWithSession(<ReconciliationScreen />);
    const item = await screen.findByRole("article", { name: "Finding 6" });
    expect(within(item).getByText("Timing of year end invoice")).toBeInTheDocument();
  });



  it("says plainly that no Trial Balance is connected", async () => {
    mockApi({ ...base(), "GET /api/spine/trial-balance": () => reply(404, { detail: "No Trial Balance connected. Reconciliation needs the Financial Spine: ask whoever set up the application to connect it." }) });
    renderWithSession(<ReconciliationScreen />);
    expect(await screen.findByText("No Trial Balance connected")).toBeInTheDocument();
    expect(screen.getByText(/ask whoever set up the application/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run reconciliation" })).toBeDisabled();
  });
});
