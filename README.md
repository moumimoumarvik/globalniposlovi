# Globalni Poslovi — setup guide

This folder is the complete site for **globalniposlovi.com**:

| File | What it does |
|---|---|
| `index.html` | The site: jobs board, guides, coaching page, Serbian and English |
| `data/jobs.json` | The job listings. Rewritten automatically every day |
| `scripts/update_jobs.py` | Pulls jobs from Jobicy, Remote OK, Remotive and company career pages, keeps only those open to people in Serbia |
| `.github/workflows/update-jobs.yml` | Runs that script every day at 05:17 Belgrade time |

Total cost: $0 for hosting and automation. The only cost is the domain.

---

## Step 1 — Put the files on GitHub (about 10 minutes)

1. Create a free account at **github.com**.
2. Click **+** (top right) → **New repository**. Name it `globalniposlovi`, choose **Public**, click **Create repository**.
3. On the next page, click **uploading an existing file**.
4. Drag in everything from this folder **except** the `.github` folder (browsers often hide it; it's handled in step 6). Click **Commit changes**.
5. Check that you see `index.html`, `README.md`, and the `data` and `scripts` folders.
6. Add the daily automation: click **Add file → Create new file**. In the name box type exactly
   `.github/workflows/update-jobs.yml`
   then paste in the contents of that file from this folder. Click **Commit changes**.

## Step 2 — Load the first jobs (2 minutes)

1. In your repository, open the **Actions** tab. If asked, click **I understand my workflows, enable them**.
2. Click **Update jobs** on the left → **Run workflow** → **Run workflow**.
3. Wait about a minute until it shows a green check. `data/jobs.json` now holds real listings.

From now on this runs by itself every day.

## Step 3 — Publish with Cloudflare Pages (about 10 minutes)

1. Create a free account at **dash.cloudflare.com**.
2. Go to **Workers & Pages → Create → Pages → Connect to Git**, and connect your GitHub account.
3. Pick the `globalniposlovi` repository.
4. Build settings: Framework preset **None**, build command **empty**, output directory **`/`**. Click **Save and Deploy**.
5. Your site is live at an address like `globalniposlovi.pages.dev`. Every daily job update republishes it automatically.

## Step 4 — Connect globalniposlovi.com (when you buy it)

1. Buy the domain from any registrar (Cloudflare sells domains too, which makes this step simplest).
2. In Cloudflare Pages, open your project → **Custom domains → Set up a custom domain** → enter `globalniposlovi.com` and follow the prompts.

---

## Everyday edits

All edits happen on GitHub: open a file, click the pencil icon, change it, click **Commit changes**. The site updates within a minute or two.

- **Prices and booking link:** in `index.html`, find `EDIT HERE` near the top of the script. Fill in `BOOKING_URL` and the three `PRICES`.
- **Contact form:** see "Contact form" below. `CONTACT_EMAIL` optionally shows your email address on the About page too.
- **About page text:** in `index.html`, search for `story:` (one in Serbian, one in English) and edit the paragraphs.
- **New guide:** in `index.html`, copy one entry in the `ARTS` list and change the text (Serbian and English).
- **Ads later:** in `index.html`, find `Ad slot`, paste the ad code into that box, and remove the word `hidden`.

## Adding jobs you hear about

Your own picks live in a Google Sheet and appear at the top of the board with a "★ Preporuka Globalnih Poslova" badge.

**One-time setup**
1. In Google Sheets, open a blank sheet and choose **File → Import → Upload**, then pick `my-jobs-template.csv`. Choose **Replace current sheet**.
2. Choose **File → Share → Publish to web**. Under "Link", pick the sheet and **Comma-separated values (.csv)**, then click **Publish** and copy the link.
3. On GitHub, open `scripts/update_jobs.py`, click the pencil, and paste the link between the quotes in `MY_JOBS_SHEET_CSV = ""`. Commit.

**No Google Sheet? Use `data/my_jobs.csv` instead.** It has the same columns. On GitHub, open the file, click the pencil, add a line, and commit. If a cell contains a comma, put the whole cell in "double quotes". Both the sheet and this file can be used at the same time.

**Adding a job:** add a row to the sheet (or the file). The board picks it up at the next daily update, or right away if you open GitHub's **Actions** tab and click **Update jobs → Run workflow**.

| Column | What to put |
|---|---|
| Title, Company | Job title and employer |
| Link | Where people apply. Must start with `https://` |
| Where | `Ceo svet` (open worldwide), `Evropa`, or `Srbija` (only for people in Serbia) |
| Category | Administracija, Korisnička podrška, Marketing, Dizajn, Operacije, Pisanje, Inženjerstvo, Softver or Ostalo. Blank = guessed from the title |
| Type | Full-time, Part-time, Contract… (optional) |
| Salary | Any text, e.g. `€1.200/mesec` (optional) |
| Async | `da` if the job is asynchronous (optional) |
| Expires | `31.12.2026`. The job disappears after this date. Blank = stays until you delete the row |
| Note | One or two sentences shown under the title (optional) |
| Hybrid | `da` if the job is hybrid with an office in Serbia (optional). Shows a "Hibridno, kancelarija u Srbiji" tag |
| Featured | `da` to pin the job at the top with the "★ Preporuka Globalnih Poslova" badge (optional; add this column only if you need it). Blank = the job is sorted in with all the others, by the day it first appeared |

Keep the first row (the column names) exactly as it is. Only publish jobs you know are open to people living in Serbia.

## Newsletter

1. Create a free account at **kit.com** (free for up to 10,000 subscribers).
2. In Kit, create a **landing page** for signups and publish it. Copy its link.
3. On GitHub, in `index.html`, find `EDIT HERE` and paste the link into `NEWSLETTER_URL`. Commit.

The signup box appears on the jobs page and the About page.

## Contact form

The About page ("O meni") has a "Javite se" form. Messages arrive in your email through Web3Forms (free for 250 messages a month, no account needed).

1. Go to **web3forms.com**, enter the email where you want to receive messages, and click to create an access key. Web3Forms emails you the key.
2. On GitHub, in `index.html`, find `EDIT HERE` and paste the key into `WEB3FORMS_KEY`. Commit.
3. Send yourself a test message from the live site.

Each email's subject shows the topic the person chose (for example "Globalni Poslovi: I got a job"), and replying goes straight to the sender. Until a key is added, the form shows "Kontakt forma uskoro."

The "Pošaljite utisak" and "Dobili ste posao?" buttons open this form with the right topic chosen, so you don't need separate Google Forms. If you'd rather use your own forms, `FEEDBACK_FORM_URL` and `HIRED_FORM_URL` still override this.

## How jobs are chosen

- **Job pages and descriptions:** each job opens on its own page (`#posao-<id>`). The job script saves full descriptions, cleaned of anything but simple formatting, in `data/details/0.json` to `31.json`; the site loads only the file a job needs. Jobs without a description show the short excerpt and send people to the original listing.
- **Saved and applied jobs** are kept in the visitor's browser only (no accounts). Clarity events: `posao_otvoren` (job opened), `prijavi_se` (clicked Apply on a job page), `posao_sacuvan` (saved), `prijavljen` (marked as applied), `job_alerts_signup` (with `alert_place`: `zaglavlje` = header strip, `lista` = inside the job list, `stranica_posla` = job page), `filter_kategorija` (with `filter_place`: `zaglavlje` = header buttons, `plocice` = area tiles).
- **Home page layout:** dark header with search and multi-select category buttons (top 8 by job count, "+ još" for the rest, "Ostalo" always last), the weekly email strip under it, area tiles, the job list grouped by day with a second sign-up after the first group, and a guides band with the three newest guides.
- **We Work Remotely** is turned off (`WWR_ENABLED = False` in `scripts/update_jobs.py`): its API terms bar storing its data and competing services. Turn it on only with written permission from WWR.
- **Sources:** Jobicy, Remote OK, Remotive, and Himalayas (public API filtered to jobs open to Serbia; the Apply button uses Himalayas' application link unchanged, each job links to Himalayas, and the jobs may only be shown on this site, never passed to Google Jobs, LinkedIn or other job boards). Remotive allows at most 4 requests a day; the script fetches it twice a day and reuses the saved jobs in between. Remotive also forbids passing its jobs to Google Jobs, so the site has no Google job markup, plus the career pages of the companies listed in `data/companies.txt`. Every listing names its source and links to the original posting for applying.
- **Adding or removing companies:** edit `data/companies.txt` on GitHub (instructions are at the top of that file). After the next update, `data/sources_report.json` shows which companies worked, how many jobs each had, and how many were shown. A company with an "error" line has a wrong board name or no longer uses that hiring system; fix or delete its line. Each company shows at most 40 jobs. Markers such as `[nekretnine]` (real estate & construction) and `[evropa]` (hires across Europe) are explained at the top of the file.
- **Real estate, architecture & construction switch:** jobs from companies marked `[nekretnine]`, and jobs whose title mentions real estate, property, construction, BIM, MEP and similar words, appear under the "Nekretnine, arhitektura i građevina" switch. The switch hides itself on days with no such jobs. `sources_report.json` shows how many were shown (`shown_real_estate_construction`) and how many engineering jobs (`shown_engineering`).
- **Left out because of the title:** `skipped_country_in_title` in `sources_report.json` lists jobs dropped because their title ties them to one country ("– Germany", "(USA – Remote)").
- **Serbia filter:** kept if the location says Anywhere/Worldwide, or Europe/EMEA/Serbia/CET. Removed if it says EU-only or needs EU work rights, since Serbia isn't in the EU. Jobs with vague locations ("Remote") are left out; to include them, set `INCLUDE_UNCLEAR = True` in the script.
- **Async tag:** added when the listing mentions async work, flexible hours, or no core hours. Visitors can turn on "Async jobs only".
- **Freshness:** listings older than 30 days are removed. Jobicy re-dates old listings, so Jobicy listings more than about 4 weeks older than its newest listing are removed too (`jobicy_too_old` in the report). A Jobicy, Remote OK or Remotive job from a company whose own board the site reads is shown only while it's still on that board (`closed_at_company`). Your picks without an Expires date leave after 30 days.
- **Companies found automatically:** the "Find new companies" workflow (`scripts/discover_boards.py`) runs twice a day. Each run checks the next 8,000 of about 33,000 public company job boards (Greenhouse, Lever, Ashby, Workable, Breezy, Recruitee) and keeps those with at least one job the site would show. They're saved in `data/discovered_boards.txt`, which the 6-hourly update reads together with `companies.txt`. The whole list is checked about every 2 days; a company is dropped when a check finds nothing to show. From these companies the site shows only jobs with a posting date in the last 30 days, at most 15 per company. `data/discovery_report.json` shows the latest run. To keep a company for good, copy its line into `companies.txt`.

**Credit:** the board catalog used by `discover_boards.py` is derived from [Brian's Job Search MCP](https://github.com/elearningplugins/briansjobsearch-mcp) by Brian Batt ([briansjobsearch.com](https://briansjobsearch.com)), licensed under [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/). Changes: filtered to six job-board systems and to boards that currently have jobs open to people in Serbia.

The Europe label reads "check requirements" because some European roles still require residence in specific countries that the feed doesn't state.


## Weekly job email ("Novi poslovi za Srbiju")

- **Sign-up:** the box above the job list (and a reminder card after the 3rd job) adds people to Kit with the job categories they tick, saved in the Kit custom field `kategorije` (for example `,software,marketing,`; empty = all categories). Set `KIT_FORM_ID` in `index.html` to your Kit form's number (from the form's HTML embed code: `https://app.kit.com/forms/NUMBER/subscriptions`). Until then the button opens the Kit sign-up page, without categories.
- **Email:** `scripts/weekly_digest.py`, run by the "Weekly job email" workflow every Monday at 05:13 UTC. It picks the best jobs from the last 7 days (up to 6 per category, 2 per company) and creates one broadcast in Kit. Each category section is wrapped in Kit Liquid (`{% if subscriber.kategorije ... %}`), so every subscriber sees only their categories; everyone also gets the week's top 5. The first run creates the `kategorije` custom field if it doesn't exist.
- **Setup:** create a Kit V4 API key (Kit → Settings → Developer) and save it in GitHub as the secret `KIT_API_KEY` (Settings → Secrets and variables → Actions → New repository secret).
- **Draft or send:** with `DIGEST_MODE: draft` (default) the email waits in Kit → Send → Broadcasts for you to check and send. Change it to `send` in `.github/workflows/weekly-digest.yml` to send automatically.
- Optional `KIT_TAG_ID`: send only to subscribers with that tag.
