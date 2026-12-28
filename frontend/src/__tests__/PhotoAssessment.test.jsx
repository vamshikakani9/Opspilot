import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import AnalyticsOverview from "../pages/AnalyticsOverview.jsx";
import PhotoAssessments from "../pages/PhotoAssessment.jsx";

vi.mock("../api.js", () => ({ api: { confirmPhoto: vi.fn(), overridePhoto: vi.fn(), analyticsOverview: vi.fn() } }));

const A = {
  id: 7, photo_id: 70, damage_type: "a crack", location: "left hinge", likely_cause: "manufacturing_defect", confidence: 0.82,
  visible_evidence: ["no signs of impact around it", "a clean break line"], image_quality: "good", suggested_next_step: "Check the hinge seam.",
  warranty: "Your Lumo glasses from order LUMO-1 were delivered on 15 June 2026; the 1-year limited warranty covers manufacturing faults until 15 June 2027.",
  reply_kind: "assessment", reviewer: { verdict: "send", reason: "Matches the records." }, status: "ai", decided_by: null, decision_note: null,
};

beforeEach(() => { vi.resetAllMocks(); });

describe("the AI assessment card on a ticket", () => {
  it("shows nothing for a ticket without a photo", () => {
    const { container } = render(<PhotoAssessments t={{ photo_assessments: [], can_decide: true }} onChanged={vi.fn()} />);
    expect(container.textContent).toBe("");
  });

  it("shows the photo, the facts, the confidence bar, the evidence, the warranty and the reviewer verdict", () => {
    render(<PhotoAssessments t={{ photo_assessments: [A], can_decide: true }} onChanged={vi.fn()} />);
    expect(screen.getByRole("region", { name: "AI assessment" })).toBeTruthy();
    expect(screen.getByAltText("Customer's photo of their glasses").getAttribute("src")).toBe("/api/photos/70");
    expect(screen.getByText("a crack")).toBeTruthy();
    expect(screen.getByText("left hinge")).toBeTruthy();
    expect(screen.getAllByText("Looks like a manufacturing defect").length).toBeGreaterThan(0);
    expect(screen.getByRole("meter", { name: "Confidence" }).getAttribute("aria-valuenow")).toBe("82");
    expect(screen.getByText("no signs of impact around it")).toBeTruthy();
    expect(screen.getByText(/limited warranty covers manufacturing faults until 15 June 2027/)).toBeTruthy();
    expect(screen.getByText("Approved: Matches the records.")).toBeTruthy();
    expect(screen.getByText("Check the hinge seam.")).toBeTruthy();
  });

  it("opens the photo larger and closes it with Escape", () => {
    render(<PhotoAssessments t={{ photo_assessments: [A], can_decide: true }} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Enlarge the customer's photo" }));
    expect(screen.getByRole("dialog", { name: "Customer photo" })).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Customer photo" })).toBeNull();
  });

  it("confirms with an optional note, then reloads the ticket; the buttons say they only record a decision", async () => {
    api.confirmPhoto.mockResolvedValue({});
    const changed = vi.fn().mockResolvedValue();
    render(<PhotoAssessments t={{ photo_assessments: [A], can_decide: true }} onChanged={changed} />);
    expect(screen.getByText(/record your decision only/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Note/), { target: { value: "Seam is faulty." } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm assessment" }));
    await waitFor(() => expect(api.confirmPhoto).toHaveBeenCalledWith(7, "Seam is faulty."));
    expect(changed).toHaveBeenCalled();
    expect(api.overridePhoto).not.toHaveBeenCalled();
  });

  it("overrides without a note and shows a failure in words", async () => {
    api.overridePhoto.mockRejectedValue(new Error("Only the assignee or the ops lead can confirm or override this assessment."));
    render(<PhotoAssessments t={{ photo_assessments: [A], can_decide: true }} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Override" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Only the assignee or the ops lead");
    expect(api.overridePhoto).toHaveBeenCalledWith(7, "");
  });

  it("hides the buttons for someone who cannot decide, and shows who decided once it is decided", () => {
    const { rerender } = render(<PhotoAssessments t={{ photo_assessments: [A], can_decide: false }} onChanged={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Confirm assessment" })).toBeNull();
    expect(screen.getByText(/Only the assignee or the ops lead can confirm or override this/)).toBeTruthy();
    rerender(<PhotoAssessments t={{ photo_assessments: [{ ...A, status: "overridden", decided_by: "sara.lead", decision_note: "Looks dropped." }], can_decide: true }} onChanged={vi.fn()} />);
    expect(screen.getByText(/Overridden/, { selector: "p" })).toBeTruthy();
    expect(screen.getByText("sara.lead")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Confirm assessment" })).toBeNull();
  });

  it("shows a poor photo as such, without a cause", () => {
    render(<PhotoAssessments t={{ photo_assessments: [{ ...A, image_quality: "poor", likely_cause: "unclear", damage_type: "", location: "", visible_evidence: [], reply_kind: "retry", warranty: null }], can_decide: true }} onChanged={vi.fn()} />);
    expect(screen.getAllByText("Poor photo").length).toBeGreaterThan(0);
    expect(screen.getByText(/asked for a clearer photo/)).toBeTruthy();
    expect(screen.getAllByText("Not clear").length).toBe(2);
  });
});

describe("the Photo checks tile", () => {
  const OVERVIEW = { total_tickets: 3, categories: [{ name: "Billing", count: 3 }], handled: [{ name: "Answered by AI", count: 1 }, { name: "Self-service", count: 1 }, { name: "Handled by a person", count: 1 }],
                     closed_without_reply: 0, open_by_member: [{ name: "Unassigned", count: 1 }], per_day: [{ day: "2027-01-01", count: 3 }] };

  it("shows the count and the percentages", async () => {
    api.analyticsOverview.mockResolvedValue({ ...OVERVIEW, photo_checks: { count: 8, pct_defect: 50, decided: 4, pct_confirmed: 75, pct_overridden: 25 } });
    render(<AnalyticsOverview />);
    const tile = await screen.findByRole("region", { name: "Photo checks" });
    expect(tile.textContent).toContain("8photo checks");
    expect(tile.textContent).toContain("50%likely defect");
    expect(tile.textContent).toContain("75%confirmed by staff");
    expect(tile.textContent).toContain("25%overridden by staff");
    expect(tile.textContent).toContain("4 of 8 checks have a staff decision");
  });

  it("says plainly when there are none yet", async () => {
    api.analyticsOverview.mockResolvedValue({ ...OVERVIEW, photo_checks: { count: 0, pct_defect: null, decided: 0, pct_confirmed: null, pct_overridden: null } });
    render(<AnalyticsOverview />);
    expect(await screen.findByText("No photo checks yet")).toBeTruthy();
  });
});
