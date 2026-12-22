import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Outbox from "../pages/Outbox.jsx";

vi.mock("../api.js", () => ({ api: { outbox: vi.fn(), outboxNotices: vi.fn() } }));

const REPLY = { id: 1, subject: "Re: Where is it", status: "delivered", to_email: "a@b.c", transport: "mock", created_at: "2026-01-01T10:00:00", body: "Your order shipped.", kind: "reply" };
const NOTICE = { id: 2, subject: "Reset your Lumo password", status: "delivered", to_email: "c@d.e", transport: "mock", created_at: "2026-01-01T10:05:00", body: "Open http://localhost:5174/reset-password?token=abc", kind: "password_reset" };

beforeEach(() => {
  vi.clearAllMocks();
  api.outbox.mockResolvedValue([REPLY]);
  api.outboxNotices.mockResolvedValue([NOTICE]);
});

describe("Outbox page", () => {
  it("shows replies to every ops user and never asks for the notices", async () => {
    render(<Outbox />);
    expect(await screen.findByText("Re: Where is it")).toBeTruthy();
    expect(screen.queryByText("Customer notices")).toBeNull();
    expect(api.outboxNotices).not.toHaveBeenCalled();
  });

  it("shows the lead the customer notices below the replies", async () => {
    render(<Outbox isLead />);
    expect(await screen.findByText("Customer notices")).toBeTruthy();
    expect(await screen.findByText("Reset your Lumo password")).toBeTruthy();
    expect(screen.getByText(/reset-password\?token=abc/)).toBeTruthy();
  });

  it("says when no notice has been sent", async () => {
    api.outboxNotices.mockResolvedValue([]);
    render(<Outbox isLead />);
    expect(await screen.findByText("No notices sent yet.")).toBeTruthy();
  });
});
