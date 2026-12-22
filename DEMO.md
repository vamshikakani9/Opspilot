# OpsPilot demo guide

Two workflows, one customer site (Lumo smart glasses) and one support tool (OpsPilot). About 10 minutes in total.

## Before you start (once, the evening before)

1. **`.env`** (edit it yourself; it is never read by the assistant). These must be set, then restart the backend:

   | Setting | Value | Why |
   |---|---|---|
   | `ANTHROPIC_API_KEY` | your real key | without it nothing is analysed |
   | `ENV` | `development` | the demo users need it |
   | `AUTO_TRIAGE` | `1` | new tickets are analysed and assigned automatically |
   | `AUTO_REPLY_HOLD_MINUTES` | `1` | the AI reply waits 1 minute, not 5 |
   | `AUTO_CLOSE_MINUTES` | `1` | a ticket the customer does not answer closes by itself after 1 minute (shows the auto-close) |
| `DAILY_AUTO_COST_CAP_USD` | `2` | stops automatic AI spend for the day at 2 dollars |

2. **Database and articles:** `.\.venv\Scripts\python db\migrate.py --status` must show `pending: -` (16 migrations). The 10 Lumo help articles must be in Documents (`.\.venv\Scripts\python db\load_help_articles.py --dry-run` shows what it would add; it needs `OPSPILOT_LEAD_PASSWORD` set to Sara's password).
3. **Back up the database** (see "Back up and restore" below). Do this before every rehearsal and before the real demo.
4. **Cost:** every ticket makes 1 to 3 paid AI calls (analysis, then a reply or a draft). Rough guess, not measured: 2 to 5 cents per ticket, so the whole demo is well under 1 dollar. The daily cap above is the safety net.

## Start everything (three terminals, from the repo root)

```powershell
# 1. Backend (port 8000)
cd backend; ..\.venv\Scripts\python -m uvicorn app.main:app --port 8000

# 2. OpsPilot frontend (port 5173)
cd frontend; npm run dev

# 3. Lumo website (port 5174)
cd website; npm run dev
```

Check: `http://localhost:8000/api/health` shows `database` and `anthropic_key` as true.

## Two windows, so the sign-ins never clash

Both apps use the cookie `opspilot_session`, and cookies ignore ports. So:

- **Lumo website: `http://127.0.0.1:5174` in a normal window.**
- **OpsPilot: `http://localhost:5173` in an Incognito window.**

Use exactly these addresses (127.0.0.1 for the website, localhost for OpsPilot). Never open both on the same host.

## Accounts

| Where | Who | Username | Password |
|---|---|---|---|
| OpsPilot | Ops lead (Sara Thomas) | `sara.lead` | `Sara@Lead26` |
| OpsPilot | Specialist (Anita Rao) | `anita.ops` | `Anita@Ops26` |
| Lumo site | your own account | the one you signed up with | your password |

The other demo accounts (Rahul, Meera, Vikram, and the customers priya, tom, lena, arjun, maria) are in `db/seed_demo_users.py`. They are DEMO ONLY.

## One-time switch: auto-reply (off by default)

In OpsPilot (Incognito), sign in as **Sara Thomas**, open **System > Settings**:

- **AI auto-reply:** press it to **On**. (Needed for workflow 2.)
- **Auto-draft replies:** leave it **On** (the default). (Needed for workflow 1.)

Both changes are in the Audit log.

## Workflow 1: an action ticket (billing). The AI reads, categorises, assigns and drafts

**Story:** a customer is charged twice. A person must act, so the AI prepares everything and a person decides.

0. **Use a newly created customer account** (Lumo > Sign up). The limit is 3 AI auto-replies per customer per day and older demo customers have unrelated tickets.
1. **Lumo site** (normal window): sign in as that customer, choose **Raise a ticket**, and type:
   - Subject: `Charged twice for Lumo AI Pro`
   - Message: `I was charged twice for AI Pro this month. Please refund the extra payment.`
   - While typing the subject, **These guides might help** shows up to 3 matching help guides (a local search, no AI); keep going and send the ticket.
2. Say: "Nobody here sees AI. The customer gets a ticket number."
3. **OpsPilot** (Incognito), sign in as **Sara Thomas** > **Tickets**. Within about 20 seconds the ticket appears and shows:
   - the AI summary, category **Billing**, priority and sentiment;
   - **Assigned to** a specialist (the reason is on the ticket page, Assignment card).
4. Open the ticket. Show: the **AI analysis** card, the **Assignment** card with why, the **Agent steps** list, and the reply **Drafted by AI, waiting for your approval**.
5. Point out the **AI reply card** says **No automatic AI reply** and **Not sent automatically: …** with the first failed check (a billing ticket always goes to a person).
6. Read the draft, edit a word if you like, press **Approve & send**. (Sara is the lead, so she may approve any ticket.)
7. **Lumo site:** open **My tickets**. The ticket says **Replied: waiting for you** (lime, at the top, with a dot on the menu) and the reply is there with **Did this solve your problem?**.

What to say: "The AI never sends this one. Only a person pressing Approve sends it. And a reply is not a solution: the ticket waits for the customer."

In OpsPilot the ticket now shows **Waiting on customer** with an **Auto-closes in m:ss** countdown.

## Workflow 2: an informational ticket. The AI answers from the help articles

**Story:** a simple question the help centre already answers. The AI answers after a short hold.

1. Check **Settings > AI auto-reply** is **On** (and `AUTO_REPLY_HOLD_MINUTES=1`).
2. **Lumo site:** raise a ticket:
   - Subject: `Live translation languages`
   - Message: `Which languages does live translation support?`
3. **OpsPilot** > **Tickets**. After about 20 seconds open the ticket. The **AI reply card** shows:
   - **AI reply waiting to be sent**, with a countdown (about 1:00);
   - the reply text, its **sources** (Lumo Help: Supported languages), the confidence and every safety check ticked;
   - **Cancel reply** and **Edit** buttons (to show the human stays in control; do not press them unless you want to show them).
4. Wait for the countdown. Up to 15 seconds after 0:00 the reply is sent (the sender checks every 15 seconds). The card becomes **Answered by AI**, the list shows the **Answered by AI** chip, and the **AI replied** filter finds it.
5. **Lumo site:** the ticket shows the reply, labelled as from Lumo AI support, with **Did this solve your problem?** and a countdown ("closes automatically in m:ss").
6. Click **Yes, solved**. The ticket becomes **Solved**. (To show the other path, click **No, I still need help**, add a note, and see "Customer says: …" at the top of the ticket in OpsPilot. If nobody answers, the ticket closes by itself after the minute and Lumo shows "Closed after 1 minute with no reply".)

What to say: "Only informational tickets, only when the lead switched this on, and only after every safety check passed. A person can cancel it for a minute first."

## If something goes wrong

- **Nothing appears in OpsPilot after a minute:** check the backend terminal for errors; check the key at `/api/health`; check the Audit log for `auto_triage_failed`.
- **Workflow 2 shows "Not sent automatically":** the card says why (for example the wording looked like a billing or account question). Rephrase the question to match a help article.
- **Ticket has no draft:** the page says why (for example "daily AI cost limit reached"). Press **Draft reply** to make one by hand.
- **Signed out of one app after signing in to the other:** you opened both on the same host. Use 127.0.0.1 for Lumo and localhost for OpsPilot.

## Back up and restore the dev database

**Before the demo:** stop the backend, restore `opspilot_demo_start.bak`, start the backend, check Settings (auto-reply ON, auto-draft ON).

Take a backup before every rehearsal and before the demo (the file goes to SQL Server's Backup folder):

```powershell
sqlcmd -S "lpc:.\SQLEXPRESS" -E -C -b -Q "BACKUP DATABASE opspilot TO DISK = N'opspilot_demo_start.bak' WITH INIT, CHECKSUM"
```

Restore it after a rehearsal (**stop the backend first**; this replaces every ticket made since the backup):

```powershell
sqlcmd -S "lpc:.\SQLEXPRESS" -E -C -b -Q "ALTER DATABASE opspilot SET SINGLE_USER WITH ROLLBACK IMMEDIATE; RESTORE DATABASE opspilot FROM DISK = N'opspilot_demo_start.bak' WITH REPLACE; ALTER DATABASE opspilot SET MULTI_USER;"
```

After restoring a backup taken before migration 016, run `.\.venv\Scripts\python db\migrate.py` before starting the backend (it adds the lifecycle columns). Then start the backend again. Rehearsal tickets, drafts, replies and audit rows are gone, and the switches go back to how they were when you took the backup. Check them in **Settings** afterwards.
