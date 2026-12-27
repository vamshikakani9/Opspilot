import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Settings from "../pages/Settings.jsx";

vi.mock("../api.js", () => ({ api: { liveChatSettings: vi.fn(), setLiveChat: vi.fn(), billingInfoSettings: vi.fn(), setBillingInfo: vi.fn(), reviewerSettings: vi.fn(), setReviewer: vi.fn(), autoReplySettings: vi.fn(), setAutoReply: vi.fn(), autoDraftSettings: vi.fn(), setAutoDraft: vi.fn(), actionSettings: vi.fn(), setActionSwitch: vi.fn(), reopenFollowupSettings: vi.fn(), setReopenFollowup: vi.fn() } }));

const VIEW = { enabled: false, threshold: 0.85, hold_minutes: 5, per_customer_limit: 3, today: { eligible: 2, held: 1, sent: 4, held_now: 0 } };

beforeEach(() => {
  vi.clearAllMocks();
  api.autoReplySettings.mockResolvedValue(VIEW);
  api.autoDraftSettings.mockResolvedValue({ enabled: true });
  api.reviewerSettings.mockResolvedValue({ enabled: true });
  api.liveChatSettings.mockResolvedValue({ enabled: false });
  api.billingInfoSettings.mockResolvedValue({ enabled: false, threshold: 0.9 });
  api.reopenFollowupSettings.mockResolvedValue({ enabled: true });
  api.actionSettings.mockResolvedValue({ order_status: { title: "AI order status reply", enabled: true }, password_reset: { title: "AI password reset reply", enabled: true }, plan_change: { title: "AI plan change proposal", enabled: false }, address_change: { title: "AI address change proposal", enabled: true }, invoice_resend: { title: "AI invoice resend proposal", enabled: true } });
});

describe("customer action switches", () => {
  it("shows the password reset switch with what it does and does not control", async () => {
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: "AI password reset reply" });
    expect(sw.getAttribute("aria-checked")).toBe("true");
    expect(screen.getByText(/The Forgot password page itself is always available/)).toBeTruthy();
    expect(screen.getByText(/no email is sent from a ticket/)).toBeTruthy();
  });

  it("turns it off through the API and says so", async () => {
    api.setActionSwitch.mockImplementation(async () => { api.actionSettings.mockResolvedValue({ password_reset: { title: "AI password reset reply", enabled: false } }); return {}; });
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: "AI password reset reply" }));
    await waitFor(() => expect(api.setActionSwitch).toHaveBeenCalledWith("password_reset", false));
    expect(await screen.findByText("AI password reset reply is off.")).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("switch", { name: "AI password reset reply" }).getAttribute("aria-checked")).toBe("false"));
  });
});

describe("plan change switch", () => {
  it("shows what it controls and what it does not", async () => {
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: "AI plan change proposal" });
    expect(sw.getAttribute("aria-checked")).toBe("false");
    expect(screen.getByText(/Customers can always do this themselves from the Account page/)).toBeTruthy();
    expect(screen.getByText(/the customer confirms on Lumo, never the AI/)).toBeTruthy();
  });

  it("turns it on through the API", async () => {
    api.setActionSwitch.mockResolvedValue({});
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: "AI plan change proposal" }));
    await waitFor(() => expect(api.setActionSwitch).toHaveBeenCalledWith("plan_change", true));
  });
});

describe("address change switch", () => {
  it("says the address is typed by the customer and the Orders page is unaffected", async () => {
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: "AI address change proposal" });
    expect(sw.getAttribute("aria-checked")).toBe("true");
    expect(screen.getByText(/Customers can always do this themselves from the Orders page/)).toBeTruthy();
    expect(screen.getByText(/the address never reaches the AI or this screen/)).toBeTruthy();
  });
});

describe("invoice resend switch", () => {
  it("says the copy goes only to the account email and the Account page is unaffected", async () => {
    render(<Settings />);
    expect(await screen.findByRole("switch", { name: "AI invoice resend proposal" })).toBeTruthy();
    expect(screen.getByText(/only to the email on the customer's account/)).toBeTruthy();
    expect(screen.getByText(/Customers can always ask for a copy themselves from the Account page/)).toBeTruthy();
  });
});

describe("all action switches", () => {
  it("lists the order status, password reset, plan change, address change and invoice resend switches, each with a description", async () => {
    render(<Settings />);
    for (const name of ["AI order status reply", "AI password reset reply", "AI plan change proposal", "AI address change proposal", "AI invoice resend proposal"]) {
      expect(await screen.findByRole("switch", { name })).toBeTruthy();
    }
    expect(screen.getByText(/gets an automatic reply built from their own order/)).toBeTruthy();
  });
});

describe("Settings page", () => {
  it("shows the auto-reply switch off by default, with the limits and today's counts", async () => {
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: "AI auto-reply" });
    expect(sw.getAttribute("aria-checked")).toBe("false");
    expect(sw.textContent).toBe("Off");
    for (const w of ["Needs 85% confidence", "Held 5 min before sending", "At most 3 per customer per day", "Today: 2 ready, 1 held, 4 sent"]) expect(screen.getByText(new RegExp(w))).toBeTruthy();
  });

  it("turns it on through the API and shows the new state", async () => {
    api.setAutoReply.mockImplementation(async () => { api.autoReplySettings.mockResolvedValue({ ...VIEW, enabled: true }); return {}; });
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: "AI auto-reply" }));
    await waitFor(() => expect(api.setAutoReply).toHaveBeenCalledWith(true));
    expect(await screen.findByText("Auto-reply is on.")).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("switch", { name: "AI auto-reply" }).getAttribute("aria-checked")).toBe("true"));
  });

  it("asks before turning it off while replies are waiting, and does nothing if the lead says no", async () => {
    api.autoReplySettings.mockResolvedValue({ ...VIEW, enabled: true, today: { ...VIEW.today, held_now: 2 } });
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: "AI auto-reply" }));
    expect(ask).toHaveBeenCalledWith(expect.stringContaining("2 AI replies are waiting"));
    expect(api.setAutoReply).not.toHaveBeenCalled();
    ask.mockReturnValue(true);
    api.setAutoReply.mockResolvedValue({ ...VIEW, enabled: false });
    fireEvent.click(screen.getByRole("switch", { name: "AI auto-reply" }));
    await waitFor(() => expect(api.setAutoReply).toHaveBeenCalledWith(false));
    expect(await screen.findByText(/Waiting replies were cancelled/)).toBeTruthy();
  });

  it("turns off without a question when nothing is waiting", async () => {
    api.autoReplySettings.mockResolvedValue({ ...VIEW, enabled: true });
    api.setAutoReply.mockResolvedValue({ ...VIEW, enabled: false });
    const ask = vi.spyOn(window, "confirm");
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: "AI auto-reply" }));
    await waitFor(() => expect(api.setAutoReply).toHaveBeenCalledWith(false));
    expect(ask).not.toHaveBeenCalled();
  });

  it("shows the server's message when saving fails, and when the page cannot load", async () => {
    api.setAutoReply.mockRejectedValue(new Error("Only the ops lead can do this."));
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: "AI auto-reply" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Only the ops lead can do this.");
  });

  it("explains a load failure", async () => {
    api.autoReplySettings.mockRejectedValue(new Error("Cannot reach the backend."));
    render(<Settings />);
    expect((await screen.findByRole("alert")).textContent).toBe("Cannot reach the backend.");
  });

  it("says Sent straight away when no hold is set", async () => {
    api.autoReplySettings.mockResolvedValue({ ...VIEW, enabled: true, hold_minutes: 0 });
    render(<Settings />);
    expect(await screen.findByText("Sent straight away")).toBeTruthy();
    expect(screen.queryByText(/Held 0 min/)).toBeNull();
  });

  it("shows the AI follow-up switch and turns it off through the API", async () => {
    api.setReopenFollowup.mockImplementation(async () => { api.reopenFollowupSettings.mockResolvedValue({ enabled: false }); return {}; });
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: "AI follow-up after a reopen" });
    expect(sw.getAttribute("aria-checked")).toBe("true");
    expect(screen.getByText(/At most one follow-up per ticket/)).toBeTruthy();
    fireEvent.click(sw);
    await waitFor(() => expect(api.setReopenFollowup).toHaveBeenCalledWith(false));
    expect(await screen.findByText("AI follow-up after a reopen is off.")).toBeTruthy();
  });

  it("shows the auto-draft switch on by default and turns it off through the API without a question", async () => {
    api.setAutoDraft.mockImplementation(async () => { api.autoDraftSettings.mockResolvedValue({ enabled: false }); return {}; });
    const ask = vi.spyOn(window, "confirm");
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: "Auto-draft replies" });
    expect(sw.getAttribute("aria-checked")).toBe("true");
    expect(screen.getByText(/Never sent: the assignee or you approve it/)).toBeTruthy();
    fireEvent.click(sw);
    await waitFor(() => expect(api.setAutoDraft).toHaveBeenCalledWith(false));
    expect(await screen.findByText("Auto-draft is off.")).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("switch", { name: "Auto-draft replies" }).getAttribute("aria-checked")).toBe("false"));
    expect(ask).not.toHaveBeenCalled();
  });

  it("shows the server's message when the auto-draft change fails", async () => {
    api.setAutoDraft.mockRejectedValue(new Error("Only the ops lead can do this."));
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: "Auto-draft replies" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Only the ops lead can do this.");
  });
});

describe("auto-reply description follows the hold", () => {
  it("says the reply waits a few minutes when there is a hold", async () => {
    render(<Settings />);
    expect(await screen.findByText(/The reply waits a few minutes/)).toBeTruthy();
  });

  it("says the reply is sent straight away when the hold is 0", async () => {
    api.autoReplySettings.mockResolvedValue({ ...VIEW, hold_minutes: 0 });
    render(<Settings />);
    expect(await screen.findByText(/Once every check passes, the reply is sent straight away\. When off, a person writes every reply\./)).toBeTruthy();
    expect(screen.queryByText(/waits a few minutes/)).toBeNull();
  });
});

describe("auto-reply text spacing", () => {
  it("puts a space between the two sentences of the description", async () => {
    render(<Settings />);
    expect(await screen.findByText(/from the help documents\. The reply waits a few minutes/)).toBeTruthy();
  });
});

describe("Warranty lookup switch", () => {
  const NAME = "Warranty lookup";

  it("shows the switch off, with what it does and what it does not do", async () => {
    api.actionSettings.mockResolvedValue({ warranty_lookup: { title: NAME, enabled: false } });
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: NAME });
    expect(sw.getAttribute("aria-checked")).toBe("false");
    expect(screen.getByText(/the AI writes no date/i)).toBeTruthy();
    expect(screen.getByText(/does not depend on it/)).toBeTruthy();
  });

  it("turns it on through the API and says so", async () => {
    api.actionSettings.mockResolvedValue({ warranty_lookup: { title: NAME, enabled: false } });
    api.setActionSwitch.mockImplementation(async () => { api.actionSettings.mockResolvedValue({ warranty_lookup: { title: NAME, enabled: true } }); return {}; });
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: NAME }));
    await waitFor(() => expect(api.setActionSwitch).toHaveBeenCalledWith("warranty_lookup", true));
    expect(await screen.findByText("Warranty lookup is on.")).toBeTruthy();
  });
});

describe("Live chat on Lumo switch", () => {
  const NAME = "Live chat on Lumo";

  it("shows the switch off by default and says it needs AI auto-reply", async () => {
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: NAME });
    expect(sw.getAttribute("aria-checked")).toBe("false");
    expect(screen.getByText(/A chat bubble for signed-in customers/)).toBeTruthy();
    expect(screen.getByText(/only works while AI auto-reply is on/)).toBeTruthy();
  });

  it("turns it on through the API and says so", async () => {
    api.setLiveChat.mockImplementation(async () => { api.liveChatSettings.mockResolvedValue({ enabled: true }); return { enabled: true }; });
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: NAME }));
    await waitFor(() => expect(api.setLiveChat).toHaveBeenCalledWith(true));
    expect(await screen.findByText("Live chat on Lumo is on.")).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("switch", { name: NAME }).getAttribute("aria-checked")).toBe("true"));
  });

  it("turns it off again and shows a refusal in words", async () => {
    api.liveChatSettings.mockResolvedValue({ enabled: true });
    api.setLiveChat.mockRejectedValue(new Error("Only the ops lead can change this."));
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: NAME }));
    await waitFor(() => expect(api.setLiveChat).toHaveBeenCalledWith(false));
    expect((await screen.findByRole("alert")).textContent).toBe("Only the ops lead can change this.");
  });
});

describe("AI reviewer switch", () => {
  it("shows the switch on by default with its plain explanation", async () => {
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: "AI reviewer checks every auto-reply before it is sent" });
    expect(sw.getAttribute("aria-checked")).toBe("true");
    expect(screen.getByText(/Fixed replies .* are never reviewed/)).toBeTruthy();
  });

  it("turns it off through the API and says so", async () => {
    api.setReviewer.mockImplementation(async () => { api.reviewerSettings.mockResolvedValue({ enabled: false }); return { enabled: false }; });
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: "AI reviewer checks every auto-reply before it is sent" }));
    await waitFor(() => expect(api.setReviewer).toHaveBeenCalledWith(false));
    expect(await screen.findByText("AI reviewer is off.")).toBeTruthy();
  });
});

describe("AI general billing and account answers switch", () => {
  const NAME = "AI answers general billing and account questions";

  it("shows the switch off by default with its plain explanation", async () => {
    render(<Settings />);
    const sw = await screen.findByRole("switch", { name: NAME });
    expect(sw.getAttribute("aria-checked")).toBe("false");
    expect(screen.getByText("Needs 90% confidence that it is a plain question")).toBeTruthy();
    expect(screen.getByText(/always goes to a person/)).toBeTruthy();
  });

  it("turns it on through the API and says so", async () => {
    api.setBillingInfo.mockImplementation(async () => { api.billingInfoSettings.mockResolvedValue({ enabled: true, threshold: 0.9 }); return { enabled: true }; });
    render(<Settings />);
    fireEvent.click(await screen.findByRole("switch", { name: NAME }));
    await waitFor(() => expect(api.setBillingInfo).toHaveBeenCalledWith(true));
    expect(await screen.findByText("AI answers to general billing and account questions are on.")).toBeTruthy();
  });
});
