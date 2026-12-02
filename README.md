# Globalni Poslovi — setup guide

This folder is the complete site for **globalniposlovi.com**:

| File | What it does |
|---|---|
| `index.html` | The site: jobs board, guides, coaching page, Serbian and English |
| `data/jobs.json` | The job listings. Rewritten automatically every day |
| `scripts/update_jobs.py` | Pulls jobs from Jobicy and Remote OK, keeps only those open to people in Serbia |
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
- **Feedback forms and email:** in the same `EDIT HERE` block, fill in `FEEDBACK_FORM_URL`, `HIRED_FORM_URL` (can be the same form) and `CONTACT_EMAIL`. A free Google Form or Tally form works; responses go to your email or a spreadsheet.
- **About page text:** in `index.html`, search for `story:` (one in Serbian, one in English) and edit the paragraphs.
- **New guide:** in `index.html`, copy one entry in the `ARTS` list and change the text (Serbian and English).
- **Ads later:** in `index.html`, find `Ad slot`, paste the ad code into that box, and remove the word `hidden`.

## How jobs are chosen

- **Sources:** Jobicy and Remote OK, the two free feeds whose terms allow republishing. Every listing names its source and links to the original posting for applying.
- **Serbia filter:** kept if the location says Anywhere/Worldwide, or Europe/EMEA/Serbia/CET. Removed if it says EU-only or needs EU work rights, since Serbia isn't in the EU. Jobs with vague locations ("Remote") are left out; to include them, set `INCLUDE_UNCLEAR = True` in the script.
- **Async tag:** added when the listing mentions async work, flexible hours, or no core hours. Visitors can turn on "Async jobs only".
- **Freshness:** listings older than 30 days, and Jobicy listings marked closed, are removed.

The Europe label reads "check requirements" because some European roles still require residence in specific countries that the feed doesn't state.
