"""
Weekly job alert email ("Novi poslovi za Srbiju").

Every Monday (see .github/workflows/weekly-digest.yml) this picks the best jobs that appeared on the
site in the last 7 days and creates one email in Kit through the Kit API. Each subscriber sees only the
categories they picked on the site (saved in the Kit custom field "kategorije", e.g. ",software,marketing,"),
using Kit's Liquid {% if %} blocks; subscribers who picked nothing see every category. Everyone also sees
the week's top 5 overall, so nobody gets an empty email.
  - DIGEST_MODE=draft (default): saved as a draft in Kit > Send > Broadcasts. You review it and click Send.
  - DIGEST_MODE=send: sent automatically 15 minutes after the run.

Needs the GitHub secret KIT_API_KEY (a Kit V4 API key: Kit > Settings > Developer).
Optional: KIT_TAG_ID to send only to subscribers with that tag (default: all confirmed subscribers).
Standard library only.
"""
import html
import json
import os
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBS_FILE = ROOT / "data" / "jobs.json"
SITE = "https://globalniposlovi.com"
MAX_PER_CATEGORY = 6
MAX_PER_COMPANY = 2
TOP_OVERALL = 5
FIELD = "kategorije"   # Kit custom field written by the site's sign-up form

CATEGORY_SR = {   # same names as the site's categories
    "support": "Korisnička podrška", "admin": "Administracija", "sales": "Prodaja", "marketing": "Marketing",
    "writing": "Pisanje i prevođenje", "design": "Dizajn", "hr": "HR i regrutacija", "finance": "Finansije i pravo",
    "product": "Proizvod i analitika", "ops": "Operacije i menadžment", "education": "Obrazovanje", "health": "Zdravstvo",
    "engineering": "Inženjerstvo (mašinstvo, CAD, HVAC)", "software": "Softver", "other": "Ostalo",
}
AGGREGATORS = {"Himalayas", "We Work Remotely", "Jobicy", "Remote OK", "Remotive"}
MAX_PER_SOURCE = 8   # keeps one job board from filling the whole email
ELIGIBLE_SR = {"serbia": "otvoreno za Srbiju", "anywhere": "ceo svet", "europe": "Evropa – proverite uslove"}


def score(j, now):
    s = {"serbia": 3, "anywhere": 2.5, "europe": 1.5}.get(j.get("eligible"), 0)
    s += 2 if j.get("async") else 0
    s += 1.5 if (j.get("salaryMin") or j.get("salaryText")) else 0
    s += 1 if j.get("featured") else 0
    s += 0.75 if j.get("source") not in AGGREGATORS else 0   # straight from the company's own job board
    age = (now - datetime.fromisoformat(j["published"])).days
    return s + max(0, 7 - age) * 0.3


def pick(jobs, now):
    fresh = [j for j in jobs if j.get("published") and str(j.get("url", "")).startswith("https://")
             and now - datetime.fromisoformat(j["published"]) <= timedelta(days=7)]
    fresh.sort(key=lambda j: score(j, now), reverse=True)
    by_cat, per_co, per_src = {}, Counter(), Counter()
    for j in fresh:
        c, co = j.get("category", "other"), j.get("company", "").lower()
        src = j.get("source") if j.get("source") in AGGREGATORS else "company"
        lst = by_cat.setdefault(c, [])
        if len(lst) >= MAX_PER_CATEGORY or per_co[(c, co)] >= MAX_PER_COMPANY or \
                (src != "company" and per_src[(c, src)] >= max(2, MAX_PER_CATEGORY // 2)):
            continue
        lst.append(j); per_co[(c, co)] += 1; per_src[(c, src)] += 1
    top, seen_co = [], set()
    for j in fresh:
        if j.get("company", "").lower() not in seen_co:
            top.append(j); seen_co.add(j.get("company", "").lower())
        if len(top) >= TOP_OVERALL:
            break
    return by_cat, top, len(fresh)


def salary(j):
    if j.get("salaryText"):
        return j["salaryText"]
    if j.get("salaryMin"):
        cur = (j.get("currency") or "") + " "
        hi = f"–{j['salaryMax']:,.0f}" if j.get("salaryMax") and j["salaryMax"] != j["salaryMin"] else ""
        return f"{cur}{j['salaryMin']:,.0f}{hi} godišnje".replace(",", ".").strip()
    return ""


def job_li(j):
    e = html.escape
    extra = " · ".join(x for x in (ELIGIBLE_SR.get(j.get("eligible"), ""), salary(j),
                                   "asinhrono" if j.get("async") else "",
                                   "hibridno, kancelarija u Srbiji" if j.get("hybrid") else "") if x)
    return (f"<li style=\"margin-bottom:10px\"><a href=\"{e(j['url'])}\"><strong>{e(j['title'])}</strong></a><br>"
            f"{e(j.get('company', ''))}{' · ' + e(extra) if extra else ''}"
            f"<br><span style=\"color:#5b6672;font-size:13px\">Izvor: {e(j.get('source', ''))}</span></li>")


def build_email(by_cat, top, total_new, now):
    e = html.escape
    parts = [f"<p>Zdravo,</p><p>Ove nedelje je na sajt stiglo <strong>{total_new}</strong> novih poslova na daljinu "
             f"za koje mogu da se prijave ljudi iz Srbije. Evo izbora iz kategorija koje pratite.</p>"]
    for cat in sorted(by_cat, key=lambda c: list(CATEGORY_SR).index(c) if c in CATEGORY_SR else 99):
        # Liquid: shown to subscribers who picked this category, or who picked none
        parts.append(f"{{% if subscriber.{FIELD} == blank or subscriber.{FIELD} contains \",{cat},\" %}}"
                     f"<h3 style=\"margin:22px 0 6px\">{e(CATEGORY_SR.get(cat, cat))}</h3>"
                     f"<ul style=\"padding-left:18px;margin:0\">{''.join(job_li(j) for j in by_cat[cat])}</ul>"
                     f"{{% endif %}}")
    parts.append("<h3 style=\"margin:26px 0 6px\">Najbolji poslovi ove nedelje, iz svih kategorija</h3>"
                 f"<ul style=\"padding-left:18px;margin:0\">{''.join(job_li(j) for j in top)}</ul>")
    parts.append(f"<p style=\"margin-top:24px\">Svi poslovi, sa filterima po kategoriji i lokaciji: "
                 f"<a href=\"{SITE}\">globalniposlovi.com</a> (ažurira se 4 puta dnevno).</p>"
                 f"<p>Želite druge kategorije? Prijavite se ponovo na sajtu sa istom adresom i izaberite nove.</p>"
                 f"<p>Pre prijave na posao proverite uslove u samom oglasu, posebno kod poslova označenih sa „Evropa“.</p>"
                 f"<p>Srdačno,<br>Globalni Poslovi</p>")
    return "\n".join(parts)


def kit_request(method, path, body):
    req = urllib.request.Request("https://api.kit.com" + path, method=method, data=json.dumps(body).encode(),
                                 headers={"X-Kit-Api-Key": os.environ["KIT_API_KEY"], "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        sys.exit(f"Kit API error {exc.code}: {exc.read().decode(errors='replace')[:1000]}")


def kit_get(path):
    req = urllib.request.Request("https://api.kit.com" + path, headers={"X-Kit-Api-Key": os.environ["KIT_API_KEY"],
                                                                         "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"{}")


def ensure_field():
    """Create the custom field the sign-up form writes to, if it doesn't exist yet."""
    try:
        fields = kit_get("/v4/custom_fields?per_page=1000").get("custom_fields", [])
    except Exception as exc:
        print(f"Could not list custom fields ({exc})"); return
    if any(f.get("key") == FIELD for f in fields):
        return
    kit_request("POST", "/v4/custom_fields", {"label": FIELD})
    print(f'Created the Kit custom field "{FIELD}".')


def main():
    now = datetime.now(timezone.utc)
    data = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
    by_cat, top, total_new = pick(data.get("jobs", []), now)
    shown = sum(len(v) for v in by_cat.values())
    if len(top) < 3:
        print(f"Only {total_new} new jobs this week; no email created.")
        return
    mode = os.environ.get("DIGEST_MODE", "draft").strip().lower()
    subject = "Novi poslovi za Srbiju ove nedelje"
    body = {
        "subject": subject,
        "preview_text": f"{total_new} novih poslova na daljinu za koje mogu da se prijave ljudi iz Srbije",
        "description": f"Nedeljni poslovi {now:%Y-%m-%d}",
        "content": build_email(by_cat, top, total_new, now),
        "public": False,
        "published_at": None,
        "send_at": (now + timedelta(minutes=15)).isoformat() if mode == "send" else None,
    }
    if os.environ.get("KIT_TAG_ID", "").strip():
        body["subscriber_filter"] = [{"all": [{"type": "tag", "ids": [int(os.environ["KIT_TAG_ID"])]}]}]
    if not os.environ.get("KIT_API_KEY"):
        out = ROOT / "data" / "digest_preview.html"
        out.write_text(f"<h2>{html.escape(subject)}</h2>" + body["content"], encoding="utf-8")
        print(f"KIT_API_KEY not set: wrote a preview to {out} instead ({shown} jobs in {len(by_cat)} categories).")
        return
    ensure_field()
    result = kit_request("POST", "/v4/broadcasts", body)
    b = result.get("broadcast", result)
    print(f"Kit broadcast {b.get('id')} created ({'scheduled' if body['send_at'] else 'draft'}): "
          f"{shown} jobs in {len(by_cat)} categories, {total_new} new this week.")


if __name__ == "__main__":
    main()
