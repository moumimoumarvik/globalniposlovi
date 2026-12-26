"""
Find companies whose job boards have jobs open to people in Serbia.

Each run reads the next slice of a catalog of about 33,000 public company job boards
(Greenhouse, Lever, Ashby, Workable, Breezy, Recruitee), keeps every board that has at least one
recent job the site would show (remote from Serbia, Europe or anywhere, or hybrid with an office
in Serbia), and writes them to data/discovered_boards.txt. update_jobs.py then reads those boards
every 6 hours, together with data/companies.txt.

A board is dropped again when its next check finds no job the site would show.

Board catalog derived from Brian's Job Search MCP by Brian Batt
https://github.com/elearningplugins/briansjobsearch-mcp
https://briansjobsearch.com
Licensed under CC-BY-4.0; changes: filtered to six job-board systems and to boards that currently
have jobs open to people in Serbia.
"""
import gzip
import io
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_jobs as u   # noqa: E402  (same readers and the same rules as the site)

CATALOG_URL = ("https://raw.githubusercontent.com/elearningplugins/briansjobsearch-mcp/"
               "main/data/catalog/boards-v1.json.gz")
STATE_FILE = u.DATA_DIR / "discovery_state.json"
REPORT_FILE = u.DATA_DIR / "discovery_report.json"
SYSTEMS = {"greenhouse", "lever", "ashby", "workable", "breezy", "recruitee"}
SLICE = 8000            # boards checked per run (the whole catalog takes about 4 runs)
TIME_LIMIT = 75 * 60    # stop early and save progress after this many seconds
WORKERS = 12

HEADER = """# Companies found automatically by scripts/discover_boards.py (do not edit by hand:
# the next run rewrites this file). To keep a company for good, add it to companies.txt.
# Format: system  board  name  # jobs shown at last check, date of last check
#
# Board catalog derived from Brian's Job Search MCP by Brian Batt
# https://github.com/elearningplugins/briansjobsearch-mcp  https://briansjobsearch.com
# Licensed under CC-BY-4.0 (https://creativecommons.org/licenses/by/4.0/); changes: filtered to
# six job-board systems and to boards that currently have jobs open to people in Serbia.
"""


def load_catalog():
    req = urllib.request.Request(CATALOG_URL, headers={"User-Agent": u.USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.load(gzip.GzipFile(fileobj=io.BytesIO(resp.read())))
    fields = data["fields"]
    i_src, i_tok, i_name = fields.index("source"), fields.index("token"), fields.index("name")
    boards = {(r[i_src], r[i_tok]): (r[i_name] or r[i_tok]).strip()
              for r in data["rows"] if r[i_src] in SYSTEMS and r[i_tok]}
    return sorted(boards.items())


def read_found():
    found = {}
    if u.DISCOVERED_FILE.exists():
        for line in u.DISCOVERED_FILE.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                parts = line.split(None, 2)
                if len(parts) >= 2:
                    found[(parts[0], parts[1])] = line.rstrip()
    return found


def check(item):
    (system, token), name = item
    try:
        return item, u.fetch_company(system, token, name), None
    except Exception as exc:
        return item, None, exc


def shown_count(jobs, now):
    for j in jobs:
        j["discovered"] = True
        j["fromCompany"] = None
    return len(u.build(jobs, now=now)["jobs"])


def main():
    started = time.time()
    now = datetime.now(timezone.utc)
    catalog = load_catalog()
    listed = {(s, b.lower()) for s, b, _, _ in u.read_companies(include_discovered=False)}
    catalog = [c for c in catalog if (c[0][0], c[0][1].lower()) not in listed]
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    offset = state.get("offset", 0) % max(len(catalog), 1)
    todo = (catalog[offset:] + catalog[:offset])[:SLICE]

    found = read_found()
    checked = errors = added = removed = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for start in range(0, len(todo), 400):          # in batches, so the time limit can stop it
            if time.time() - started > TIME_LIMIT:
                break
            for (key, name), jobs, error in pool.map(check, todo[start:start + 400]):
                checked += 1
                if error is not None:
                    errors += 1          # a board that can't be read keeps its current state
                    continue
                n = shown_count(jobs, now) if jobs else 0
                if n:
                    added += key not in found
                    clean = name.replace("#", "").replace("[", "(").replace("]", ")")
                    found[key] = f"{key[0]:<14} {key[1]:<30} {clean}  # {n} jobs, {now:%Y-%m-%d}"
                elif key in found:
                    del found[key]
                    removed += 1

    u.DISCOVERED_FILE.write_text(HEADER + "\n".join(found[k] for k in sorted(found)) + "\n", encoding="utf-8")
    STATE_FILE.write_text(json.dumps({"offset": offset + checked, "catalog_size": len(catalog),
                                      "last_run": now.isoformat()}, indent=1))
    REPORT_FILE.write_text(json.dumps({
        "last_run": now.isoformat(), "catalog_boards": len(catalog), "checked_this_run": checked,
        "could_not_read": errors, "added": added, "removed": removed, "companies_found_total": len(found),
        "minutes": round((time.time() - started) / 60, 1)}, indent=1))
    print(f"Checked {checked} boards ({errors} unreadable): {added} added, {removed} removed, "
          f"{len(found)} companies found in total")


if __name__ == "__main__":
    main()
