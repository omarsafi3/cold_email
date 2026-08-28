# LabCompass Outreach

LabCompass keeps the faculty directory and the local outreach state separate. The browser CRM stores research notes and contact metadata in `localStorage`; `dispatcher.py` reads the same metadata when it is exported or copied into `labcompass_state.json`.

## Safe dispatch defaults

The dispatcher now:

- attaches the CV by default and only attaches the TOEFL report with `--attach-toefl`;
- enforces a configurable daily limit (scheduled September pacing defaults to 50);
- skips malformed, previously contacted, or suppressed addresses;
- uses IANA time zones when a record has a `timezone` field and country fallbacks otherwise;
- permits only one follow-up in the day 10–14 window;
- requires evidence metadata or manual review for Tier S contacts;
- treats `AB` records as one lead track based on the professor's focus;
- records template variants for later positive-reply analysis.
- states that a funded opportunity is being sought;
- describes availability as February 2027 onward rather than requiring a February start date;
- frames every initial email as an end-of-studies project (PFE) with an explicit pathway toward PhD studies, in both languages.

Put one address per line in `suppression_list.txt` after a bounce or opt-out. Do not remove an address from that file merely to retry a campaign.

## Recommended automated workflow

You do not need to select professor IDs. Each morning, preview the next
eligible batch and its recipient-local schedule:

```bash
python3 dispatcher.py --dry-run --scheduled --language auto
```

If the previews look correct, run the same command without `--dry-run`:

```bash
python3 dispatcher.py --scheduled --language auto
```

Scheduled mode automatically takes the next eligible, unsent contacts,
calculates the next Monday–Friday 08:30 slot in each recipient's resolved
IANA timezone, staggers collisions, waits until each slot, and then sends. It
does not require `--ids`; it also ignores the current-time `--window-only`
filter because scheduling itself handles the window. Keep the terminal open
while a scheduled batch is waiting. Press Ctrl-C to stop before a send.

The default August 27–September 30 campaign has 25 business days. With 1,071
current eligible contacts, the dispatcher targets about 45 initial emails per day and
allocates each batch proportionally across the remaining Tier S, Tier 1, and
Tier 2 pools, so the tiers finish together. It also limits automatic batches
to two contacts per university by default. Override the dates or cap with
`--campaign-start`, `--campaign-end`, `--daily-limit`, or
`--university-daily-limit`.

Other useful commands:

```bash
python3 dispatcher.py --dry-run --tier S --limit 5
python3 dispatcher.py --follow-up --dry-run --limit 8
python3 dispatcher.py --stats
python3 dispatcher.py --audit --audit-json audit_report.json
python3 labcompass_server.py
```

Use `--window-only` for immediate sends only when the current time is already
inside Monday–Friday 08:30–11:30 in the recipient's local time. Scheduled
mode is the preferred automated path. The dispatcher sends the CV by default;
the TOEFL PDF is attached only when you explicitly add `--attach-toefl`.

## Browser sending

Run `python3 labcompass_server.py` and open `http://127.0.0.1:8765/index.html`. The browser's **Local Send** button uses a localhost-only API, asks for confirmation, sends through the same dispatcher, and updates the local CRM state. Gmail credentials stay in `.env`; they are never embedded in the page. If you only want previews, do not start the server or use the normal mail-client button.

The API layer is hardened for local use only: it pins the `Host` header against DNS rebinding, rejects cross-origin requests, blocks every dotfile path (`/.env` is never served), and requires an `X-LabCompass-Token` header whose value is injected into the page at serve-time rather than returned by `/api/health`.

## CRM metadata

For high-priority contacts, add a recent paper URL, evidence or portfolio URL, IANA timezone, funding/hosting status, and a reviewed research connection in the Add/Edit Professor dialog. These fields are used by the email preview and, once state is exported, by the dispatcher. The initial email asks only for a funded opportunity; funding details can be handled after a professor replies.
