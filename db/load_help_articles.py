"""Loads the Lumo help articles (website/content/help/*.md) into OpsPilot's Documents through the real, lead-only API.

The same markdown files feed the Lumo website, so auto-reply cites exactly what customers can read there. Run it again any
time: an unchanged article is skipped, a changed one is replaced, a new one is added, and no other document is ever touched.
Usage (backend running):  set OPSPILOT_LEAD_PASSWORD, then  python db/load_help_articles.py [--dry-run]
"""
import argparse
import os
import sys
from pathlib import Path

import httpx

ARTICLES_DIR = Path(__file__).resolve().parent.parent / "website" / "content" / "help"
TITLE_PREFIX = "Lumo Help: "


def parse_article(path: Path) -> dict:
    """Reads one article file into {slug, title, topic, body}; the text between the --- lines is the header, the rest is the body."""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise ValueError(f"{path.name}: the file must start with a --- header")
    head, body = text[4:].split("\n---\n", 1)
    meta = dict(line.split(":", 1) for line in head.split("\n") if ":" in line)
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    if not meta.get("title"):
        raise ValueError(f"{path.name}: the header needs a title")
    return {"slug": path.stem, "title": meta["title"], "topic": meta.get("topic", ""), "body": body.strip()}


def load_articles(folder: Path = ARTICLES_DIR) -> list[dict]:
    """Returns every article in the folder, in file-name order."""
    return [parse_article(p) for p in sorted(folder.glob("*.md"))]


def plan(existing: list[dict], articles: list[dict]) -> list[tuple[str, dict, int | None]]:
    """Decides per article: ("add", article, None), ("update", article, old id) or ("keep", article, id).
    Only documents whose title starts with the Lumo Help prefix are considered, so other documents are never touched."""
    mine = {d["title"]: d for d in existing if d["title"].startswith(TITLE_PREFIX)}
    steps = []
    for a in articles:
        old = mine.get(TITLE_PREFIX + a["title"])
        if old is None:
            steps.append(("add", a, None))
        elif old["content"].strip() == a["body"]:
            steps.append(("keep", a, old["id"]))
        else:
            steps.append(("update", a, old["id"]))
    return steps


def sync(client, articles: list[dict], dry_run: bool = False) -> dict:
    """Applies the plan through the documents API of a signed-in client (httpx or the test client) and returns the counts.
    An updated article is deleted and created again, so it gets a new document id."""
    r = client.get("/api/documents")
    r.raise_for_status()
    counts = {"added": 0, "updated": 0, "unchanged": 0}
    for action, a, old_id in plan(r.json(), articles):
        if action == "keep":
            counts["unchanged"] += 1
            continue
        if not dry_run:
            if action == "update":
                client.delete(f"/api/documents/{old_id}").raise_for_status()
            client.post("/api/documents", json={"title": TITLE_PREFIX + a["title"], "content": a["body"]}).raise_for_status()
        counts["added" if action == "add" else "updated"] += 1
    return counts


def main() -> int:
    """Signs in as the ops lead (OPSPILOT_LEAD_PASSWORD, optional OPSPILOT_LEAD_USER and OPSPILOT_URL) and syncs the articles."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="show what would change without changing anything")
    args = ap.parse_args()
    password = os.getenv("OPSPILOT_LEAD_PASSWORD")
    if not password:
        print("Set OPSPILOT_LEAD_PASSWORD (the ops lead's password) in this shell first.", file=sys.stderr)
        return 2
    url = os.getenv("OPSPILOT_URL", "http://localhost:8000")
    with httpx.Client(base_url=url, timeout=30) as client:
        login = client.post("/api/auth/login", json={"username": os.getenv("OPSPILOT_LEAD_USER", "sara.lead"), "password": password})
        if login.status_code != 200:
            print(f"Sign-in failed ({login.status_code}). Is the backend running at {url}?", file=sys.stderr)
            return 1
        counts = sync(client, load_articles(), args.dry_run)
    print(("Dry run: " if args.dry_run else "") + ", ".join(f"{k} {v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
