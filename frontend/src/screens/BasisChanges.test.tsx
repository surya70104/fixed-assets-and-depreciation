import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BasisReviewReport } from "../types";
import { asset, basis } from "../test/fixtures";
import { mockApi, renderWithSession } from "../test/fakeApi";
import BasisRow from "./BasisRow";
import YearlyReview from "./YearlyReview";

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const open = async (over = {}) => {
  renderWithSession(<BasisRow asset={asset(over)} basis={basis()} revisions={[]} canEdit onSaved={() => {}} />);
  await userEvent.click(screen.getByRole("button", { name: "Edit schedule_ii basis" }));
};
const retype = async (value: string) => {
  const box = screen.getByLabelText("Useful life (years)");
  await userEvent.clear(box);
  await userEvent.type(box, value);
};

describe("Changing how an asset in use is depreciated", () => {
  it("will not save a new life until the kind of change, the date and the reason are given", async () => {
    const m = mockApi({ "PUT /api/assets/1/bases/schedule_ii": basis() });
    await open();
    await retype("10");
    const save = screen.getByRole("button", { name: "Save basis" });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Kind of change"), "estimate");
    await userEvent.type(screen.getByLabelText("Reason for the change"), "Engineer revised the life");
    expect(save).toBeDisabled(); // an estimate still needs its date
    await userEvent.type(screen.getByLabelText("Applies from"), "2026-10-01");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("PUT", "/api/assets/1/bases/schedule_ii")).toHaveLength(1));
    expect(m.lastCall("PUT", "/api/assets/1/bases/schedule_ii")?.body).toMatchObject({
      useful_life_years: "10", change_type: "estimate", effective_from: "2026-10-01", change_reason: "Engineer revised the life" });
  });

  it("warns that a correction recalculates earlier years, and sends no date", async () => {
    const m = mockApi({ "PUT /api/assets/1/bases/schedule_ii": basis() });
    await open();
    await retype("10");
    await userEvent.selectOptions(screen.getByLabelText("Kind of change"), "correction");
    expect(screen.getByText(/recalculates the years the wrong value covered/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Reason for the change"), "Typed wrongly at entry");
    await userEvent.click(screen.getByRole("button", { name: "Save basis" }));
    await waitFor(() => expect(m.callsTo("PUT", "/api/assets/1/bases/schedule_ii")).toHaveLength(1));
    expect(m.lastCall("PUT", "/api/assets/1/bases/schedule_ii")?.body).toMatchObject({ change_type: "correction", effective_from: null });
  });

  it("asks nothing extra when only the wording changes or the asset is not yet in use", async () => {
    const m = mockApi({ "PUT /api/assets/1/bases/schedule_ii": basis() });
    await open();
    await userEvent.type(screen.getByLabelText("Life justification"), "As per Schedule II");
    expect(screen.queryByLabelText("Kind of change")).toBeNull();
    cleanup();
    await open({ available_for_use_on: null, put_to_use_on: null });
    await retype("10");
    expect(screen.queryByLabelText("Kind of change")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save basis" }));
    await waitFor(() => expect(m.callsTo("PUT", "/api/assets/1/bases/schedule_ii")).toHaveLength(1));
    expect(m.lastCall("PUT", "/api/assets/1/bases/schedule_ii")?.body).not.toHaveProperty("change_type");
  });

  it("shows the history of changes", () => {
    renderWithSession(<BasisRow asset={asset()} basis={basis()} canEdit={false} onSaved={() => {}} revisions={[{
      id: 1, basis: "schedule_ii", kind: "estimate", effective_from: "2026-04-01", previous_method: "straight_line", previous_useful_life_years: "15.00",
      previous_residual: "0.00", method: "straight_line", useful_life_years: "10.00", residual: "0.00", reason: "Engineer report" }]} />);
    expect(within(screen.getByRole("list", { name: "Schedule II changes" })).getByText(/From 1 Apr 2026 \(change in estimate\)/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit/ })).toBeNull();
  });
});

describe("Yearly review", () => {
  const report: BasisReviewReport = {
    fy_start_year: 2026, year_start: "2026-04-01", year_end: "2027-03-31", year_has_ended: false, due: 2, pending: 1,
    rows: [
      { asset_id: 1, asset_code: "PM-001", description: "Lathe", method: "straight_line", useful_life_years: "15.00", residual: "0.00", changed_in_year: false, reviewed_on: null, reviewed_by: null, note: null },
      { asset_id: 2, asset_code: "PM-002", description: "Pump", method: "straight_line", useful_life_years: "10.00", residual: "0.00", changed_in_year: true, reviewed_on: "2026-11-01", reviewed_by: "S. Iyer", note: "No change" },
    ],
  };

  it("records who reviewed the selected assets", async () => {
    const m = mockApi({ "GET /api/basis-reviews": report, "POST /api/basis-reviews": report });
    renderWithSession(<YearlyReview onChanged={() => {}} />);
    expect(await screen.findByText("1 of 2 still to review")).toBeInTheDocument();
    expect(screen.queryByLabelText("Select PM-002")).toBeNull(); // already reviewed
    await userEvent.click(await screen.findByLabelText("Select PM-001"));
    await userEvent.type(screen.getByLabelText("Reviewed by"), "A. Rao");
    const save = screen.getByRole("button", { name: "Record review for 1 asset(s)" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Review note"), "Condition and usage considered");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/basis-reviews")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/basis-reviews")?.body).toMatchObject({ fy_start_year: 2026, asset_ids: [1], reviewed_by: "A. Rao" });
  });

  it("gives a viewer nothing to record", async () => {
    localStorage.setItem("oak.userId", "3");
    mockApi({ "GET /api/basis-reviews": report });
    renderWithSession(<YearlyReview onChanged={() => {}} />);
    await screen.findByRole("table", { name: "Yearly review" });
    expect(screen.queryByRole("group", { name: "Record review" })).toBeNull();
    expect(screen.queryByLabelText("Select PM-001")).toBeNull();
  });
});
