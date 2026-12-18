import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import AskDocs from "../pages/AskDocs.jsx";

vi.mock("../api.js", () => ({ api: { documents: vi.fn(), askDocs: vi.fn() } }));

const DOCS = [{ n: 1, id: 7, title: "Refund policy" }, { n: 2, id: 9, title: "Billing SOP" }];

// Starts a question and returns the stream handler plus a way to finish or fail the request.
async function ask(question = "What is the refund window?") {
  let handler;
  let finish;
  let fail;
  api.askDocs.mockImplementation((q, opts) => {
    handler = opts.onEvent;
    return new Promise((res, rej) => { finish = res; fail = rej; });
  });
  render(<AskDocs go={vi.fn()} />);
  fireEvent.change(screen.getByLabelText("Question"), { target: { value: question } });
  fireEvent.click(screen.getByText("Ask"));
  await screen.findByText("Searching the documents…");
  return {
    send: (e) => act(() => handler(e)),
    finish: () => act(async () => finish()),
    fail: (e) => act(async () => fail(e)),
  };
}

beforeEach(() => {
  api.documents.mockResolvedValue([{ id: 1 }, { id: 2 }, { id: 3 }]);
  api.askDocs.mockReset();
});

describe("Ask Docs page", () => {
  it("shows the empty state and the size of the knowledge base", async () => {
    // The page explains what it does before any question and counts the uploaded documents.
    render(<AskDocs go={vi.fn()} />);
    expect(screen.getByText(/you will be told so instead of getting a guess/)).toBeTruthy();
    expect(await screen.findByText("3 documents")).toBeTruthy();
  });

  it("says 1 document in the singular and Loading before the count arrives", async () => {
    // Small wording details of the knowledge base card.
    api.documents.mockResolvedValue([{ id: 1 }]);
    render(<AskDocs go={vi.fn()} />);
    expect(screen.getByText("Loading…")).toBeTruthy();
    expect(await screen.findByText("1 document")).toBeTruthy();
  });

  it("opens the Documents page from the upload button", async () => {
    // The knowledge base card links to where documents are uploaded.
    const go = vi.fn();
    render(<AskDocs go={go} />);
    fireEvent.click(screen.getByText("Upload documents"));
    expect(go).toHaveBeenCalledWith("documents");
  });

  it("only allows asking when there is a question", async () => {
    // A blank or whitespace question cannot be sent.
    render(<AskDocs go={vi.fn()} />);
    const button = screen.getByText("Ask");
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "   " } });
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "hello" } });
    expect(button.disabled).toBe(false);
  });

  it("sends the trimmed question, shows it, and clears the box", async () => {
    // The question appears in the conversation and the input is ready for the next one.
    const s = await ask("  What is the refund window?  ");
    expect(api.askDocs.mock.calls[0][0]).toBe("What is the refund window?");
    expect(screen.getByText("What is the refund window?")).toBeTruthy();
    expect(screen.getByLabelText("Question").value).toBe("");
    await s.finish();
  });

  it("streams the answer in, then shows citation chips and the sources", async () => {
    // Text grows as it arrives; the final event swaps in the checked answer and lists the cited documents.
    const s = await ask();
    await s.send({ type: "documents", documents: DOCS });
    await s.send({ type: "text", text: "Within 30 days " });
    expect(screen.getByText(/Within 30 days/)).toBeTruthy();
    expect(screen.queryByText("Searching the documents…")).toBeNull();
    await s.send({ type: "text", text: "[1]." });
    await s.send({ type: "done", answer: "Within 30 days [1].", found: true, sources: [DOCS[0]], warning: null, seconds: 1.1, model: "m" });
    await s.finish();
    const chip = screen.getAllByRole("note")[0];
    expect(chip.textContent).toBe("1");
    expect(chip.getAttribute("aria-label")).toBe("Source 1: Refund policy");
    expect(screen.getByText("Refund policy")).toBeTruthy();                  // the sources panel
    expect(screen.getByText("Answered in 1.1 s")).toBeTruthy();
  });

  it("shows a citation number that names no document as plain text", async () => {
    // Only [n] markers that match a found document become chips.
    const s = await ask();
    await s.send({ type: "documents", documents: DOCS });
    await s.send({ type: "done", answer: "Known [2] and unknown [9].", found: true, sources: [DOCS[1]], warning: null, seconds: 0.5 });
    await s.finish();
    expect(screen.getAllByRole("note")).toHaveLength(1);
    expect(screen.getByText(/unknown \[9\]\./)).toBeTruthy();
  });

  it("marks a not-found answer with text and says there are no sources", async () => {
    // BR-06: the page says plainly that the documents did not hold the answer, not by colour alone.
    const s = await ask();
    await s.send({ type: "documents", documents: [] });
    await s.send({ type: "done", answer: "I couldn't find this in the documents.", found: false, sources: [], warning: null, seconds: 0.1 });
    await s.finish();
    expect(screen.getByText("Not found in the documents")).toBeTruthy();
    expect(screen.getByText("I couldn't find this in the documents.")).toBeTruthy();
    expect(screen.getByText(/No sources: nothing in the documents answered this/)).toBeTruthy();
  });

  it("warns when an answer cites no source", async () => {
    // BR-05: an uncited answer is shown with the server's warning.
    const s = await ask();
    await s.send({ type: "documents", documents: DOCS });
    await s.send({ type: "done", answer: "Probably 30 days.", found: true, sources: [], warning: "This answer cites no source. Check it against the documents before using it.", seconds: 0.9 });
    await s.finish();
    expect(screen.getByRole("alert").textContent).toMatch(/cites no source/);
  });

  it("keeps the text so far and shows the reason when the stream reports an error", async () => {
    // A failure after some text keeps what was written and explains what went wrong.
    const s = await ask();
    await s.send({ type: "documents", documents: DOCS });
    await s.send({ type: "text", text: "It takes " });
    await s.send({ type: "error", detail: "Claude is not configured: set ANTHROPIC_API_KEY", status: 503 });
    await s.finish();
    expect(screen.getByText(/It takes/)).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/not configured/);
    expect(screen.queryByText("Copy")).toBeNull();
  });

  it("shows the server's message when the request itself is refused", async () => {
    // For example a validation error or an unreachable backend rejects before any event arrives.
    const s = await ask();
    await s.fail(new Error("Cannot reach the backend. Is it running on port 8000?"));
    expect(screen.getByRole("alert").textContent).toMatch(/Cannot reach the backend/);
    expect(screen.getByText("Ask")).toBeTruthy();                           // the box is usable again
  });

  it("can be stopped part way and keeps the partial text", async () => {
    // Stop aborts the request; the turn is marked stopped instead of failed.
    const s = await ask();
    await s.send({ type: "text", text: "Partial answer" });
    fireEvent.click(screen.getByText("Stop"));
    expect(api.askDocs.mock.calls[0][1].signal.aborted).toBe(true);
    await s.fail(Object.assign(new Error("aborted"), { name: "AbortError" }));
    expect(screen.getByText("Stopped.")).toBeTruthy();
    expect(screen.getByText("Partial answer")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("copies the answer", async () => {
    // The Copy button puts the answer text on the clipboard and confirms it.
    const writeText = vi.fn().mockResolvedValue();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const s = await ask();
    await s.send({ type: "documents", documents: DOCS });
    await s.send({ type: "done", answer: "Within 30 days [1].", found: true, sources: [DOCS[0]], warning: null, seconds: 1 });
    await s.finish();
    fireEvent.click(screen.getByText("Copy"));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("Within 30 days [1]."));
    expect(await screen.findByText("Copied")).toBeTruthy();
  });

  it("keeps earlier questions on the page and shows the sources of the newest answer", async () => {
    // A second question is added below the first; the Sources panel follows the latest answer.
    const s1 = await ask("First?");
    await s1.send({ type: "documents", documents: DOCS });
    await s1.send({ type: "done", answer: "One [1].", found: true, sources: [DOCS[0]], warning: null, seconds: 1 });
    await s1.finish();
    api.askDocs.mockImplementation(async (q, opts) => {
      opts.onEvent({ type: "documents", documents: DOCS });
      opts.onEvent({ type: "done", answer: "Two [2].", found: true, sources: [DOCS[1]], warning: null, seconds: 1 });
    });
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "Second?" } });
    fireEvent.click(screen.getByText("Ask"));
    await screen.findByText("Second?");
    expect(screen.getByText("First?")).toBeTruthy();
    await waitFor(() => expect(screen.getByText("Billing SOP")).toBeTruthy());
    expect(screen.queryByText("Refund policy")).toBeNull();
  });
});
