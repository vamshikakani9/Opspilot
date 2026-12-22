import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ArticleBody, toBlocks } from "../markdown.jsx";

describe("markdown", () => {
  it("splits a body into lead, steps, section heading and list", () => {
    const b = toBlocks("Lead.\n\n1. **One** first\n2. **Two** second\n\n## Heading\n\n- a\n- b");
    expect(b.map((x) => x.type)).toEqual(["p", "steps", "h2", "list"]);
    expect(b[1].items).toHaveLength(2);
  });

  it("renders steps as numbered cards with the bold part as the title", () => {
    render(<ArticleBody body={"Lead.\n\n1. **Install the app** Download it.\n2. **Pair** Tap Pair."} />);
    expect(screen.getByRole("heading", { name: "Install the app" })).toBeTruthy();
    expect(screen.getByText("Download it.")).toBeTruthy();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("shows HTML in an article as plain text, never as markup", () => {
    const { container } = render(<ArticleBody body={"Lead <img src=x onerror=alert(1)> end"} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img");
  });
});
