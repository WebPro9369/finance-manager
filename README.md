# Team Hub

A small web app for a team: a shared money ledger (who paid or received what, for
which calc cycle, with a running balance and a screenshot as proof) and a daily
report from each person. The app calls itself Team Hub; the name is one line in
`auth.py`. It is written
in Python with [Streamlit](https://streamlit.io) and stores everything in one
SQLite file.

## What it does

- **Ledger edited like a spreadsheet.** Type in the bottom row to add an entry,
  double-click a cell to change it. Changes save themselves, and a note tells you
  when something is missing or refused.
- **Running balance.** Calculated from a starting balance plus every income and
  outcome, in date order. It is never typed in.
- **Calc cycles** in `MM/YYYY` form. The admin sets the active cycle; team
  managers can only add or change records in it.
- **Screenshots.** Click the Screenshot cell of an entry to pick an image or paste
  one from the clipboard.
- **Filters and sorting** on every column. The table opens on the active cycle,
  scrolled to the newest entry.
- **Merged cells.** Rows that follow each other with the same cycle, date and
  content show those three as one cell.
- **Excel import.** Reads `.xlsx` files with flexible column names and date
  formats, handles merged cells, skips rows already in the ledger, and asks
  before adding a name or content that looks like a typo of an existing one.
- **Summary tables.** A summary per person and cycle, and a breakdown of one cycle
  by content, both filterable by team.
- **Daily reports.** Each user and team manager hands in one report a day and can
  change it until the day ends. It has three parts: hours and a summary for each of their jobs,
  hours and a summary of other work under topics from the admin's list, and a note only the admin
  reads. Team managers read their team's reports and the admin reads everyone's,
  with a list of who has not handed one in. The admin approves reports; an
  approved report can no longer be changed. Everyone picks a day to read the
  reports of that day.
- **Jobs.** People keep their own list of jobs (title, platform, tech stack, salary, start date). The
  admin sees everyone's; team managers see job titles in reports, not salaries.
- **Logins with three roles**, each account tied to one device.

## Roles

| Role | Sees | Can change |
| --- | --- | --- |
| Admin | Everything | Everything: ledger, users, teams, contents, settings |
| Team manager | Their own team's records, members and daily reports | Their team's records in the active cycle, their own daily report |
| User | Only their own daily reports, nothing of the finances | Their own daily report and password |

The first device an account logs in from becomes its only device. The admin can
reset this on the Users page when someone changes phone or computer.

## Getting started

You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

```bash
uv run streamlit run app.py
```

Then open <http://localhost:8501> **on the computer that runs the app**. The first
visit asks you to create the admin account, and that step only works from that
computer. After that:

1. Add teams on the **Teams** page and people on the **Users** page.
2. Give people a password on the Users page so they can log in.
3. Add the things an entry can be for on the **Contents** page.
4. Set the starting balance and the active cycle on the **Settings** page.
5. Start entering records on the **Finances** page, or import them from Excel.

## Rules for an entry

- **Date** and **Content** are required.
- **Income or Outcome** must be more than 0.
- **Name** is required, unless the content is marked "Name can be empty" on the
  Contents page.
- A new entry goes in the active cycle or the one after it.
- Names and contents come from their lists. To merge two that are really the same
  (a typo, say), rename one to the exact name of the other.

## Importing from Excel

Use **Import from Excel** on the Finances page. The sheet needs a row of column
names; their order does not matter.

| Column | Required | Notes |
| --- | --- | --- |
| Date | Yes | Any common format: `03/05/2026`, `2026-05-03`, `3 May 2026`… |
| Content | Yes | New values are added to the Contents list |
| Name | Depends | Not needed for contents that allow an empty name |
| Income, Outcome | One of them | Must be more than 0 |
| Cycle | No | Left empty, the month of the date is used |
| Extra | No | Free text |
| Balance | Ignored | The balance is calculated |

Nothing is imported until every row is valid; rows with problems are listed with
their Excel row number.

## Where the data lives

Everything is in the `data/` folder next to the code, which Git ignores:

- `data/finance.db` — the SQLite database
- `data/screenshots/` — the uploaded images

A copy of the database is made automatically on the first use of the app each
day, in `data/backups/daily/`, and the last 14 are kept. The Settings page lists
the copies, lets you download one, and has a **Back up now** button. To go back
to a copy, stop the app, replace `data/finance.db` with it and start the app
again. These copies sit on the same disk and do not include screenshots, so
still copy the whole `data/` folder somewhere else from time to time. To point the app at another database
file, for example a copy to try things on, set `FINANCE_DB`:

```bash
FINANCE_DB=/path/to/copy.db uv run streamlit run app.py
```

## Using it from other devices

Streamlit listens on your network by default, so other people can reach the app at
`http://<your-computer's-address>:8501`. Passwords are stored hashed, sessions
last 30 days, and repeated wrong passwords lock a login for a while. The app
itself speaks plain HTTP, so put it behind HTTPS (a reverse proxy or a tunnel)
before exposing it to the internet.

To let only certain computers in, the admin lists their network addresses under
**Settings → Allowed computers**: single addresses (`192.168.1.20`) or ranges
(`192.168.1.0/24`). Any other computer is refused before the login screen. An empty
list lets every computer in, and the computer that runs the app is always let in, so
a wrong list can be fixed from there. Behind a reverse proxy the app sees the proxy's
address, so apply the restriction in the proxy instead.

A single person can also be tied to a computer: give them an address in the
**Address** column of the Users page, and they can log in and work only from it.
This adds to the one-device rule; someone with no address can use any computer on
the allowed list. An admin can always log in on the computer that runs the app.

## Development

```bash
uv run pytest
```

| Path | What is in it |
| --- | --- |
| `app.py` | Entry point: login and the pages for each role |
| `db.py` | Storage and all the rules for entries, users, teams and contents |
| `access.py` | What each role may see and change |
| `auth.py` | Login, sessions and device registration |
| `backup.py` | Daily and manual copies of the database |
| `network.py` | The list of network addresses allowed to open the app |
| `reports.py` | Daily reports, people's jobs and the report topics |
| `excel_import.py` | Reading and checking Excel sheets |
| `filters.py` | Ledger filters and sorting |
| `summary.py` | The numbers behind the two report pages |
| `ui.py` | Shared styles and helpers |
| `views/` | One file per page |
| `tests/` | Tests for everything outside the pages |
