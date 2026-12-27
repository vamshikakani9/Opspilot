# Lumo website (demo)

The customer site of the fictional Lumo brand, built for the support demo. It has no OpsPilot branding. It talks only to the customer API (`/api/auth/*`, `/api/portal/*`) through the Vite proxy.

- Run: `cd website; npm install; npm run dev` then open **http://127.0.0.1:5174** (needs the backend on port 8000).
- Test and build: `npm test`, `npm run build`.
- Help articles: `content/help/*.md` (one source for this site and for the AI's automatic replies). Load them into OpsPilot Documents with `python db\load_help_articles.py` (see `DEMO.md`).
- Placeholders such as `[PRICE]` and `[DATE]` are intentional; the language list and the delivery time in the two demo articles are invented demo facts.
