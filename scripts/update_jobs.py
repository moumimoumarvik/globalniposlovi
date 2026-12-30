"""
Daily job update for globalniposlovi.com

Pulls remote jobs from Jobicy and Remote OK (both allow republishing with
attribution), keeps only roles a person living in Serbia can take, sorts them
into categories, flags async-friendly roles, and writes data/jobs.json.

Uses only the Python standard library, so GitHub Actions needs no installs.

Source rules this script follows:
- Jobicy: credit Jobicy, keep the Jobicy job URL as the apply link, max 1
  request per second, remove listings marked closed.
- Remote OK: link back to the Remote OK listing and name Remote OK as source.
"""

import csv
import html
import io
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------- settings
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
OUT_FILE = DATA_DIR / "jobs.json"
COMPANIES_FILE = DATA_DIR / "companies.txt"
DISCOVERED_FILE = DATA_DIR / "discovered_boards.txt"   # written by scripts/discover_boards.py
REPORT_FILE = DATA_DIR / "sources_report.json"
DETAILS_DIR = DATA_DIR / "details"   # full job descriptions, loaded by the site only when a job is opened
DETAILS_SHARDS = 32
REMOTIVE_CACHE = DATA_DIR / "remotive_cache.json"   # last Remotive jobs, reused between fetches
MAX_PER_COMPANY = 40       # keeps one big employer from crowding out the rest
MAX_PER_DISCOVERED = 15    # lower cap for companies found automatically
MAX_AGE_DAYS = 30          # drop listings older than this
PICK_MAX_DAYS = 30         # your picks without an Expires date leave after this many days
JOBICY_MAX_ID_GAP = 4000   # about 4 weeks of Jobicy listings
REPORT_OLD_JOBICY = []     # Jobicy listings dropped as too old (shown in the report)
INCLUDE_UNCLEAR = False    # True = also show jobs with vague locations ("Remote")
USER_AGENT = "globalniposlovi.com job aggregator (contact via site)"

# Your own job picks: paste the "Publish to web" CSV link of your Google Sheet
# between the quotes. Leave empty to turn this off.
MY_JOBS_SHEET_CSV = ""
# Or simply edit data/my_jobs.csv on GitHub (same columns); both can be used together.

JOBICY_URL = "https://jobicy.com/api/v2/remote-jobs"
REMOTEOK_URL = "https://remoteok.com/api"
# We Work Remotely RSS. Turned off (Dec 2026): WWR's API terms bar storing their data and building a
# service that competes with them. Set WWR_ENABLED = True only if WWR confirms in writing that this use is allowed.
WWR_ENABLED = False
WWR_FEEDS = ["https://weworkremotely.com/remote-jobs.rss"] + [
    f"https://weworkremotely.com/categories/{c}.rss" for c in (
        "remote-customer-support-jobs", "remote-product-jobs", "remote-full-stack-programming-jobs",
        "remote-back-end-programming-jobs", "remote-front-end-programming-jobs", "remote-programming-jobs",
        "remote-sales-and-marketing-jobs", "remote-management-and-finance-jobs", "remote-design-jobs",
        "remote-devops-sysadmin-jobs", "all-other-remote-jobs")]
# Himalayas public API: jobs open to people in Serbia (country filter includes worldwide jobs).
# Terms: Apply button uses applicationLink unchanged, show a visible link to Himalayas, show the jobs only
# on our own site (never pass them to Google Jobs, LinkedIn or other job boards), remove expired jobs.
HIMALAYAS_URL = "https://himalayas.app/jobs/api/search?country=Serbia&sort=recent&page={page}"
HIMALAYAS_MAX_PAGES = 15
# Remotive's public API: free, but at most 4 requests a day, every job must link back to Remotive,
# and the jobs must not be passed on to Google Jobs or other job sites. This script makes 1 request a day.
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"

CATEGORY_RULES = [
    # (category id, patterns matched against the job title first, then its industry/tags).
    # Order matters: the first match wins, so specific phrases come before general words.
    ("support",   [r"support engineer", r"technical support", r"customer (support|service|success|care|experience)",
                   r"client (support|success|service)", r"help ?desk", r"call ?cent(er|re)", r"chat (agent|operator|support)",
                   r"\bsupport\b", r"\bcsm\b", r"community (manager|moderator)", r"moderat(or|ion)"]),
    ("sales",     [r"sales engineer", r"solutions? (engineer|consultant|architect)", r"\bsales\b", r"account (executive|manager)",
                   r"business development", r"\b(bdr|sdr|ae)\b", r"partnerships?", r"revenue", r"commercial (manager|lead|director)",
                   r"\bkey account", r"alliance", r"channel (manager|partner|lead|sales)", r"channels"]),
    ("engineering", [r"mechanical", r"\bhvac\b", r"\bmep\b", r"\bcad\b", r"autocad", r"solidworks", r"(?<!\| )revit",
                   r"architectural", r"(landscape|interior|building|project|licensed|design|junior|registered) architect|\barhitekt", r"\bbim\b", r"\bvdc\b", r"draft(er|ing|sman)", r"civil engineer", r"structural (engineer|design)",
                   r"electrical (engineer|design)", r"controls (engineer|design)", r"building automation", r"plumbing",
                   r"piping", r"fire protection", r"ventilation", r"\bict design", r"mechatronic", r"hardware engineer",
                   r"manufacturing engineer", r"process engineer", r"thermal engineer", r"energy engineer",
                   r"\bcatia\b", r"\bcreo\b", r"inventor\b", r"termotehni", r"mašin", r"masinsk",
                   r"engineering coordinator", r"construction (engineer|coordinator|technician|designer)",
                   r"site engineer", r"project engineer", r"quantity survey", r"cost estimat", r"\bestimator\b"]),
    ("software",  [r"engineer", r"developer", r"devops", r"\bsre\b", r"software", r"programm", r"back-?end", r"front-?end",
                   r"full[- ]?stack", r"\bqa\b", r"quality assurance", r"\btest(er|ing)\b", r"machine learning", r"\bml\b",
                   r"data scien", r"architect", r"pentest", r"security (analyst|researcher)", r"database administrator",
                   r"\bdba\b", r"tech lead", r"\bcto\b", r"\bit (support|specialist|admin)"]),
    ("marketing", [r"marketing", r"marketer", r"\bseo\b", r"\bsem\b", r"social media", r"growth", r"\bbrand", r"advertis",
                   r"media buy", r"user acquisition", r"\bua\b", r"\bcro\b", r"\bppc\b", r"paid (social|search|media)",
                   r"affiliate", r"public relations", r"\bpr\b", r"communications", r"influencer", r"evangelist", r"\bcrm\b"]),
    ("design",    [r"design", r"\bux\b", r"\bui\b", r"graphic", r"illustrat", r"artist", r"animator", r"creative",
                   r"video (editor|producer)", r"motion"]),
    ("writing",   [r"ai train", r"annotat", r"\b(serbian|croatian|bosnian|montenegrin)\b", r"(?<!under)writer", r"writing", r"copy", r"editor", r"translat", r"linguist", r"locali[sz]", r"proofread",
                   r"transcri", r"journalis", r"content (creator|specialist|manager|lead|producer)"]),
    ("hr",        [r"recruit", r"talent", r"\bhr\b", r"human resources", r"people (partner|operations|ops|lead|manager)",
                   r"sourcer", r"hiring", r"\bpeople\b"]),
    ("finance",   [r"financ", r"accountant", r"accounting", r"bookkeep", r"payroll", r"controller", r"\btax", r"legal",
                   r"counsel", r"lawyer", r"attorney", r"paralegal", r"compliance", r"\bmlro\b", r"\baml\b", r"\bkyc\b",
                   r"\brisk\b", r"audit", r"underwrit", r"treasury", r"billing", r"procurement", r"accounts (payable|receivable)", r"\bap\b", r"\bcfo\b", r"fp&a", r"licensing"]),
    ("product",   [r"product (manager|owner|lead|director|operations)", r"head of product", r"\bproduct\b", r"analyst",
                   r"analytics", r"\bdata\b(?! cent)", r"research", r"insights", r"\bbi\b", r"business intelligence"]),
    ("admin",     [r"assistant", r"administrat", r"\badmin\b", r"data entry", r"receptionist", r"secretar", r"office manager",
                   r"clerk"]),
    ("education", [r"teacher", r"tutor", r"instructor", r"trainer", r"teaching", r"educat", r"curriculum", r"coach"]),
    ("health",    [r"biostat", r"clinical", r"nurse", r"medical", r"physician", r"doctor", r"pharma", r"therap", r"health", r"patient"]),
    ("ops",       [r"operations", r"\bops\b", r"project (manager|coordinator|lead)", r"program manager", r"coordinator",
                   r"logistics", r"supply chain", r"data cent(er|re)", r"vice president", r"\bvp\b", r"scrum", r"delivery manager", r"chief", r"director", r"head of",
                   r"manager", r"specialist", r"lead\b"]),
]
GENERIC_POSTING = re.compile(r"don.?t see|general application|open application|spontaneous application|talent pool|expression of interest", re.I)
CATEGORY_PATTERNS = [(cat, [re.compile(p) for p in pats]) for cat, pats in CATEGORY_RULES]

ASYNC_KEYWORDS = ["async", "asynchronous", "flexible hours", "no core hours", "flexible schedule",
                  "work whenever", "your own schedule", "set your own hours", "any time zone",
                  "any timezone"]

# Location wording that a person in Serbia can apply under
ANYWHERE_WORDS = ["anywhere", "worldwide", "global", "world wide"]
EUROPE_WORDS = ["europe", "emea", "serbia", "balkans", "eastern europe", "cet"]
# "EU" alone usually means EU work authorization, which Serbia does not have
EU_ONLY_PATTERN = re.compile(r"\b(eu|european union)\b(?!rope)", re.I)


# ---------------------------------------------------------------- helpers
def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def plain_text(value, limit=220):
    """Strip HTML and shorten. Listings are shown as text only, never as HTML."""
    if not value:
        return ""
    text = re.sub(r"<[^>]+>", " ", str(value))
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def as_text(value):
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v)
    return str(value or "")


from html.parser import HTMLParser

DESC_LIMIT = 20000   # characters of text kept per job description


class _SafeHTML(HTMLParser):
    """Keeps only simple formatting (paragraphs, lists, headings, bold, links) from a job description.
    Everything else - scripts, styles, images, attributes - is dropped, so the site can show it safely."""
    KEEP = {"p": "p", "br": "br", "ul": "ul", "ol": "ol", "li": "li", "strong": "strong", "b": "strong",
            "em": "em", "i": "em", "h1": "h3", "h2": "h3", "h3": "h3", "h4": "h4", "h5": "h4", "h6": "h4",
            "blockquote": "blockquote", "a": "a", "div": "p", "section": "p", "article": "p", "header": "p",
            "footer": "p"}
    DROP = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "form",
            "button", "input", "select", "textarea", "head", "title"}
    BLOCK = {"p", "ul", "ol", "li", "h3", "h4", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack, self.skip, self.used = [], [], 0, 0

    def handle_starttag(self, tag, attrs):
        if tag in self.DROP:
            self.skip += 1
            return
        if self.skip or self.used >= DESC_LIMIT or tag not in self.KEEP:
            return
        t = self.KEEP[tag]
        if t == "br":
            self.out.append("<br>")
            return
        if t == "p" and "p" in self.stack:   # nested divs: close the open paragraph first
            self._close_to("p")
        if t == "a":
            href = dict(attrs).get("href") or ""
            if not href.startswith("https://"):
                self.stack.append("a-skip")
                return
            self.out.append(f'<a href="{html.escape(href, quote=True)}" target="_blank" rel="noopener nofollow">')
        else:
            self.out.append(f"<{t}>")
        self.stack.append(t)

    def _close_to(self, t):
        while self.stack:
            top = self.stack.pop()
            if top != "a-skip":
                self.out.append(f"</{top}>")
            if top == t:
                break

    def handle_endtag(self, tag):
        if tag in self.DROP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in self.KEEP or self.KEEP[tag] == "br":
            return
        t = self.KEEP[tag]
        if t == "a" and "a-skip" in self.stack[-1:]:
            self.stack.pop()
            return
        if t in self.stack:
            self._close_to(t)

    def handle_data(self, data):
        if self.skip or self.used >= DESC_LIMIT:
            return
        data = re.sub(r"\s+", " ", data)
        if not data.strip() and (not self.out or self.out[-1].startswith("<")):
            return
        if self.used + len(data) > DESC_LIMIT:
            data = data[:DESC_LIMIT - self.used].rsplit(" ", 1)[0] + " …"
        self.used += len(data)
        self.out.append(html.escape(data, quote=False))

    def result(self):
        self._close_to(None) if self.stack else None
        text = "".join(self.out)
        text = re.sub(r"<(p|li|h3|h4|strong|em|blockquote)>\s*</\1>", "", text)   # empty elements
        text = re.sub(r"(<br>\s*){3,}", "<br><br>", text)
        return text.strip()


def safe_html(value):
    """Job description as safe, simple HTML ("" if there is none). Plain text becomes paragraphs."""
    if not value:
        return ""
    value = str(value)
    if "&lt;" in value[:400] and "<" not in value[:400]:
        value = html.unescape(value)   # Greenhouse sends its HTML escaped
    if not re.search(r"<[a-zA-Z/][^>]*>", value):
        parts = [p.strip() for p in re.split(r"\n\s*\n|\r\n\s*\r\n", value) if p.strip()]
        value = "".join("<p>" + html.escape(p).replace("\n", "<br>") + "</p>" for p in parts)
    try:
        parser = _SafeHTML()
        parser.feed(value)
        parser.close()
        return parser.result()
    except Exception:
        return "<p>" + html.escape(plain_text(value, DESC_LIMIT)) + "</p>"


def clean_tags(*groups):
    """Up to 6 short labels from a source's own tags or departments ("Engineering", "python")."""
    out, seen = [], set()
    for g in groups:
        items = g if isinstance(g, (list, tuple)) else re.split(r"\s*[,;|]\s*", str(g or ""))
        for t in items:
            if isinstance(t, dict):
                t = t.get("name") or t.get("text") or ""
            t = html.unescape(str(t or "")).replace("-", " ").replace("_", " ").strip()
            t = re.sub(r"\s+", " ", t)
            if not t or len(t) > 30 or t.lower() in seen:
                continue
            seen.add(t.lower())
            out.append(t)
            if len(out) == 6:
                return out
    return out


WORLDWIDE_BUT = re.compile(r"\b(worldwide|global|anywhere)\s*[-(,]?\s*(usa|us|u\.s\.|united states|apac|asia|latam|"
                           r"latin america|americas|north america|canada|india|africa|australia)\b", re.I)


def eligibility(location):
    """Return 'anywhere', 'europe', 'unclear' or None (not open to Serbia)."""
    loc = (location or "").lower().strip()
    bare = re.sub(r"[\W_]+", " ", loc).strip()
    if not bare or bare in {"remote", "remote job", "100 remote", "fully remote", "remote remote"}:
        return "unclear"
    if WORLDWIDE_BUT.search(loc):
        return None   # "Worldwide USA", "Global - APAC": a region, not the whole world
    m = re.search(r"anywhere (in|within|across) (?!the world)([^/;|()]+)", loc)
    if m and not re.search(r"\b(world|globe)\b", m.group(2)):
        return eligibility(m.group(2))   # "Anywhere in Belgium" means Belgium, not the world
    if any(w in loc for w in ANYWHERE_WORDS):
        return "anywhere"
    if any(w in loc for w in ("serbia", "srbija", "belgrade", "beograd", "novi sad")):
        return "serbia"
    if EU_ONLY_PATTERN.search(loc) and any(w in loc for w in ["only", "permit", "authori", "citizen"]):
        return None  # needs EU work rights, which Serbia does not have
    if any(re.search(rf"\b{re.escape(w)}\b", loc) for w in EUROPE_WORDS):
        # "Europe" or "EMEA" is fine; a bare "EU" is not
        if EU_ONLY_PATTERN.search(loc) and "europe" not in loc and "emea" not in loc:
            return None
        return "europe"
    return None


# Real estate, architecture & construction (shown with the "Nekretnine, arhitektura i građevina" switch on the site).
# Companies marked [nekretnine] in companies.txt get it for every job; others when the title says so.
REAL_ESTATE = re.compile(
    r"real[ -]?estate|\bproperty\b|\bproperties\b|proptech|prop-tech|\bleasing\b|\btenant|landlord|"
    r"\bmortgage|\brealtor|vacation rental|short[- ]term rental|holiday rental|"
    r"construction|contech|\bbuilding\b|data ?cent(er|re)|mission[- ]critical|colocation|hyperscale|\bestimator\b|cost estimat|quantity survey|pre-?construction|"
    r"\bsite manager\b|facilit(y|ies) manag|\bbim\b|\bvdc\b|\bmep\b|\bhvac\b|(?<!\| )revit|plumbing|fire protection|"
    r"architectural|(landscape|interior|building|project|licensed|design|junior|registered) architect|\barhitekt|interior design|urban plan|\bsurveyor\b|\bappraiser\b|\bvaluation analyst|"
    r"\bnekretnin|građevin|gradjevin", re.I)
NOT_REAL_ESTATE = re.compile(r"intellectual property|team building|building (ai|llm|products?|software|apps?|tools|agents)|"
                             r"property[- ]based test", re.I)


def is_real_estate(*texts):
    blob = " ".join(t for t in texts if t)
    blob = NOT_REAL_ESTATE.sub(" ", blob)
    return bool(REAL_ESTATE.search(blob))


# Words that mark a European country or city in a location list, e.g. "Vienna, Austria / Zagreb, Croatia"
EUROPE_PLACES = re.compile(
    r"albania|andorra|austria|belgium|bosnia|herzegovina|bulgaria|croatia|cyprus|czech|denmark|estonia|finland|"
    r"france|germany|greece|hungary|iceland|ireland|italy|kosovo|latvia|lithuania|luxembourg|malta|moldova|"
    r"montenegro|netherlands|macedonia|norway|poland|portugal|romania|serbia|slovakia|slovenia|spain|sweden|"
    r"switzerland|ukraine|united kingdom|\buk\b|england|scotland|wales|europe|emea", re.I)
# A title that itself says the job is remote across a region, e.g. "Engineer - 100% Remote - Europe",
# "Product Manager (USA/Europe - Remote)", "Support Specialist (Remote, EMEA)"
TITLE_REGION = re.compile(r"\bremote\b.{0,30}?\b(europe|emea|worldwide|anywhere)\b|"
                          r"\b(europe|emea|worldwide|anywhere)\b.{0,30}?\bremote\b", re.I)


def region_from_title(title):
    m = TITLE_REGION.search(title or "")
    if not m:
        return None
    word = (m.group(1) or m.group(2)).lower()
    return "anywhere" if word in ("worldwide", "anywhere") else "europe"


def only_european_places(location):
    """True when every place in a location list is in Europe (used for companies marked [evropa])."""
    parts = [p.strip() for p in re.split(r"[/;|]| · |\n", location or "") if p.strip()]
    parts = [p for p in parts if re.sub(r"[\W_]+|remote", "", p, flags=re.I)]   # drop bare "Remote"
    return bool(parts) and all(EUROPE_PLACES.search(p) for p in parts)


# Titles like "Design Engineer" or "Senior Engineer" say nothing about the field
VAGUE_ENGINEER = re.compile(r"^(senior|sr\.?|junior|jr\.?|lead|principal|staff|mid|design|project|engineer|ii|iii|[\W\d])+$", re.I)
ENGINEERING_TOOLS = re.compile(r"\b(hvac|mep|revit|autocad|bim|solidworks|navisworks|cad|plumbing|piping|catia|creo)\b", re.I)


def categorize_job(title, description=""):
    """Like categorize(), but a vague "... Engineer" title whose description is about CAD/BIM/HVAC is engineering."""
    cat = categorize(title)
    if cat == "software" and description and VAGUE_ENGINEER.match((title or "").strip()) \
            and ENGINEERING_TOOLS.search(re.sub(r"<[^>]+>", " ", description)):
        return "engineering"
    return cat


def categorize(title, *fallback):
    """Category from the job title; industry/tags are used only when the title gives no clue."""
    for text in (title, " ".join(t for t in fallback if t)):
        text = " " + (text or "").lower() + " "
        for cat, pats in CATEGORY_PATTERNS:
            if any(p.search(text) for p in pats):
                return cat
    return "other"


def is_async(*texts):
    blob = " ".join(t.lower() for t in texts if t)
    return any(w in blob for w in ASYNC_KEYWORDS)


def parse_date(value):
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)) or re.fullmatch(r"\d{9,10}", str(value).strip()):
            return datetime.fromtimestamp(int(float(value)), tz=timezone.utc)
        value = str(value).strip().replace(" UTC", "+00:00").replace("Z", "+00:00")
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OSError):
        pass
    try:   # RSS dates: "Tue, 22 Dec 2026 18:58:07 +0000"
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(str(value))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        return None


def money(value):
    try:
        n = int(float(value))
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- sources
def jobicy_jobs():
    """Fetch Jobicy by industry to get past the 100-job cap, 1 request every 2 s."""
    raw = []
    try:
        industries = fetch_json(JOBICY_URL + "?get=industries")
        slugs = [i.get("industrySlug") or i.get("slug") for i in industries.get("industries", [])]
        slugs = [s for s in slugs if s]
    except Exception as exc:  # fall back to one general request
        print(f"Jobicy industries list unavailable ({exc}); using one request")
        slugs = []

    urls = [f"{JOBICY_URL}?count=100&industry={s}" for s in slugs] or [f"{JOBICY_URL}?count=100"]
    for url in urls:
        try:
            raw.extend(fetch_json(url).get("jobs", []))
        except Exception as exc:
            print(f"Jobicy request failed: {url} ({exc})")
        time.sleep(2)

    # Jobicy re-dates old listings as if they were new, and many of those are closed at the company.
    # Its listing numbers only go up (about 1,000 a week), so we drop listings far below the newest number.
    ids = [int(j["id"]) for j in raw if str(j.get("id", "")).isdigit()]
    newest = max(ids) if ids else 0
    out = []
    for j in raw:
        if str(j.get("status", "")).lower() == "closed" or j.get("closed") is True:
            continue
        if newest and str(j.get("id", "")).isdigit() and int(j["id"]) < newest - JOBICY_MAX_ID_GAP:
            REPORT_OLD_JOBICY.append(f'{j.get("jobTitle", "")} ({j.get("companyName", "")})')
            continue
        title, company = j.get("jobTitle", ""), j.get("companyName", "")
        industry = as_text(j.get("jobIndustry"))
        excerpt = plain_text(j.get("jobExcerpt") or j.get("jobDescription"))
        out.append({
            "id": f"jobicy-{j.get('id')}",
            "title": html.unescape(title),
            "company": html.unescape(company),
            "location": as_text(j.get("jobGeo")),
            "type": as_text(j.get("jobType")),
            "level": as_text(j.get("jobLevel")),
            "category": categorize(title, industry),
            "async": is_async(title, excerpt, plain_text(j.get("jobDescription"), 5000)),
            "salaryMin": money(j.get("annualSalaryMin")),
            "salaryMax": money(j.get("annualSalaryMax")),
            "currency": j.get("salaryCurrency") or None,
            "published": parse_date(j.get("pubDate")),
            "url": j.get("url"),
            "source": "Jobicy",
            "sourceUrl": "https://jobicy.com",
            "excerpt": excerpt,
            "realEstate": is_real_estate(title, industry),
            "_desc": j.get("jobDescription") or "",
            "tags": clean_tags(j.get("jobIndustry")),
        })
    return out


def remoteok_jobs():
    try:
        data = fetch_json(REMOTEOK_URL)
    except Exception as exc:
        print(f"Remote OK request failed ({exc})")
        return []
    out = []
    for j in data:
        if not isinstance(j, dict) or "position" not in j:
            continue  # first item is Remote OK's legal notice
        title, company = j.get("position", ""), j.get("company", "")
        tags = as_text(j.get("tags"))
        desc = plain_text(j.get("description"), 5000)
        out.append({
            "id": f"remoteok-{j.get('id')}",
            "title": html.unescape(title),
            "company": html.unescape(company),
            "location": j.get("location") or "",
            "type": "",
            "level": "",
            "category": categorize(title, tags),
            "async": is_async(title, tags, desc),
            "salaryMin": money(j.get("salary_min")),
            "salaryMax": money(j.get("salary_max")),
            "currency": "USD" if money(j.get("salary_min")) else None,
            "published": parse_date(j.get("date")) or parse_date(j.get("epoch")),
            "url": j.get("url") or f"https://remoteok.com/remote-jobs/{j.get('slug', '')}",
            "source": "Remote OK",
            "sourceUrl": "https://remoteok.com",
            "excerpt": plain_text(desc),
            "realEstate": is_real_estate(title, tags),
            "_desc": j.get("description") or "",
            "tags": clean_tags(j.get("tags")),
        })
    return out


def wwr_jobs():
    import xml.etree.ElementTree as ET
    out, seen = [], set()
    for url in WWR_FEEDS:
        try:
            root = ET.fromstring(fetch_text(url).encode("utf-8"))
        except Exception as exc:
            print(f"We Work Remotely feed failed ({url}: {exc})")
            continue
        for item in root.iter("item"):
            f = {}
            for child in item:
                f.setdefault(child.tag.split("}")[-1].lower(), (child.text or "").strip())
            link = f.get("link") or f.get("guid") or ""
            if not link.startswith("https://") or link in seen:
                continue
            seen.add(link)
            company, _, title = (html.unescape(f.get("title", ""))).partition(": ")
            if not title:
                company, title = "", company
            desc = plain_text(f.get("description"), 5000)
            cat_text = f.get("category", "")
            out.append({
                "id": "wwr-" + re.sub(r"\W+", "-", link.rsplit("/", 1)[-1])[:80],
                "title": title.strip(),
                "company": company.strip(),
                "location": wwr_location(f.get("region", ""), title, plain_text(f.get("description"), 40000)),
                "type": f.get("type", ""),
                "level": "",
                "category": categorize(title, cat_text),
                "async": is_async(title, desc),
                "salaryMin": None, "salaryMax": None, "currency": None,
                "published": parse_date(f.get("pubdate")),
                "url": link,
                "source": "We Work Remotely",
                "sourceUrl": "https://weworkremotely.com",
                "excerpt": plain_text(desc),
                "realEstate": is_real_estate(title, cat_text),
            })
        time.sleep(1)
    return out


# WWR tags many US-only jobs from large companies as "Anywhere in the World", so for those we read the
# description: US/Canada signs mean not open to Serbia, a clear worldwide statement means anywhere,
# and anything else counts as unclear (not shown).
WWR_US = re.compile(r"\b(united states|u\.s\.|usa\b|us[- ]based|based in the us|within the us|in the us\b|us citizen|"
                    r"us time ?zones?|u\.s\. time|401\s?\(?k\)?|eastern time|pacific time|central time|\b[ep]st\b|\bcst\b|"
                    r"\bet\b hours|midwest|northeast|southeast|green card|authori[sz]ed to work in the (us|united states|u\.s\.)|"
                    r"canada|canadian|\bontario\b|california|new york|texas|florida|bay area|"
                    r"us (salary|pay|base pay|compensation)|(salary|pay) range for (this role|the us))", re.I)
# Only statements about where the person can work count ("customers worldwide" does not)
WWR_WORLD = re.compile(r"(anywhere in the world|from anywhere|work from anywhere|(hire|hiring|work|remote|candidates|"
                       r"open to applicants?) (from )?(world ?wide|globally|anywhere)|world ?wide remote|remote world ?wide|"
                       r"any country|any location|all countries|location[- ]independent|regardless of (your )?location)", re.I)


def wwr_location(region, title, desc):
    if "anywhere" not in (region or "").lower():
        return region
    text = f"{title} {desc}"
    if WWR_US.search(text) and not re.search(r"anywhere in the world|work from anywhere|regardless of (your )?location", desc, re.I):
        return "USA (from the description)"
    return "Worldwide" if WWR_WORLD.search(desc) else "Remote (unclear)"


SERBIA_OFFSETS = {"+1", "+2", "1", "2", "+01:00", "+02:00"}


def himalayas_jobs(now=None):
    now = now or datetime.now(timezone.utc)
    out, seen = [], set()
    for page in range(1, HIMALAYAS_MAX_PAGES + 1):
        try:
            data = fetch_json(HIMALAYAS_URL.format(page=page))
        except Exception as exc:
            print(f"Himalayas request failed on page {page} ({exc})")
            break
        jobs = data.get("jobs") or []
        if not jobs:
            break
        for j in jobs:
            guid = str(j.get("guid") or j.get("applicationLink") or "")
            link = j.get("applicationLink") or ""
            if not guid or guid in seen or not link.startswith("https://"):
                continue
            seen.add(guid)
            expiry = parse_date(j.get("expiryDate"))
            if expiry and expiry < now:
                continue
            places = [str(p).strip() for p in (j.get("locationRestrictions") or []) if str(p).strip()]
            if places and not any(p.lower() in ("serbia", "rs") for p in places):
                continue   # the API's country filter should already guarantee this
            zones = [str(z).replace("UTC", "").strip() for z in (j.get("timezoneRestrictions") or [])]
            if zones and not any(z in SERBIA_OFFSETS for z in zones):
                continue   # must work hours that don't include Serbia's time zone
            title, desc = j.get("title", ""), plain_text(j.get("description") or j.get("excerpt"), 5000)
            cats = as_text(j.get("categories")) + " " + as_text(j.get("parentCategories"))
            period = (j.get("salaryPeriod") or "annual").lower()
            lo, hi = money(j.get("minSalary")), money(j.get("maxSalary"))
            # Hourly/monthly pay is shown as it is ("USD 40–60/h"), not turned into a misleading yearly figure
            unit = {"hourly": "/h", "monthly": "/mes.", "weekly": "/ned.", "fortnightly": "/2 ned."}.get(period)
            pay_text = (f"{j.get('currency') or ''} {lo:,.0f}{'–' + format(hi, ',.0f') if hi and hi != lo else ''}{unit}".strip()
                        if lo and unit else "")
            out.append({
                "id": "himalayas-" + re.sub(r"\W+", "-", guid)[-80:],
                "title": html.unescape(title),
                "company": html.unescape(j.get("companyName") or ""),
                "location": ", ".join(places) if places else "Worldwide",
                "presetEligible": "serbia" if places else "anywhere",
                "type": j.get("employmentType") or "",
                "level": as_text(j.get("seniority")),
                "category": categorize(title, cats),
                "async": is_async(title, desc),
                "salaryMin": lo if lo and not unit else None,
                "salaryMax": hi if hi and not unit else None,
                "salaryText": pay_text,
                "currency": j.get("currency") if lo else None,
                "published": parse_date(j.get("pubDate")),
                "url": link,
                "source": "Himalayas",
                "sourceUrl": guid if guid.startswith("https://himalayas.app") else "https://himalayas.app",
                "excerpt": plain_text(j.get("excerpt") or desc),
                "realEstate": is_real_estate(title, cats),
                "_desc": j.get("description") or "",
                "tags": clean_tags(j.get("categories"), j.get("parentCategories")),
            })
        time.sleep(2)
    return out


def remotive_category(title, area, tags, desc):
    cat = categorize(title, area, tags)
    return categorize_job(title, desc) if cat == "software" else cat


def remotive_jobs():
    try:
        data = fetch_json(REMOTIVE_URL)
    except Exception as exc:
        print(f"Remotive request failed ({exc})")
        return []
    out = []
    for j in data.get("jobs", []) if isinstance(data, dict) else []:
        title, company = j.get("title", ""), j.get("company_name", "")
        tags, area = as_text(j.get("tags")), j.get("category", "")
        desc = j.get("description") or ""
        job_type = (j.get("job_type") or "").replace("_", "")
        out.append({
            "id": f"remotive-{j.get('id')}",
            "title": html.unescape(title),
            "company": html.unescape(company),
            "location": j.get("candidate_required_location") or "",
            "type": JOB_TYPES.get(job_type.lower(), ""),
            "level": "",
            "category": remotive_category(title, area, tags, desc),
            "async": is_async(title, tags, plain_text(desc, 5000)),
            "salaryMin": None, "salaryMax": None, "currency": None,
            "published": parse_date(j.get("publication_date")),
            "url": j.get("url") or "",
            "source": "Remotive",
            "sourceUrl": "https://remotive.com",
            "excerpt": plain_text(desc),
            "realEstate": is_real_estate(title, area, tags, company),
            "_desc": desc,
            "tags": clean_tags(area, j.get("tags")),
        })
    return out


REMOTIVE_MODE = ["fetched"]


def remotive_due(now=None):
    """Remotive allows 4 requests a day; we use 2. Only the scheduled runs at about 04:17 and 16:17 UTC fetch
    (the hour windows allow for GitHub starting late). Manual runs and the other two runs reuse the saved jobs."""
    import os
    if os.environ.get("GITHUB_EVENT_NAME", "schedule") != "schedule":
        return False
    hour = (now or datetime.now(timezone.utc)).hour
    return 4 <= hour < 10 or 16 <= hour < 22


def remotive_jobs_limited():
    cached = []
    if REMOTIVE_CACHE.exists():
        try:
            cached = json.loads(REMOTIVE_CACHE.read_text(encoding="utf-8"))
            for j in cached:
                j["published"] = parse_date(j.get("published"))
        except Exception as exc:
            print(f"Remotive cache could not be read ({exc})")
            cached = []
    if cached and not remotive_due():
        REMOTIVE_MODE[0] = "reused saved jobs (fetches only at the 04:17 and 16:17 UTC runs)"
        return cached
    fresh = remotive_jobs()
    if not fresh:
        REMOTIVE_MODE[0] = "fetch failed or empty; reused saved jobs"
        return cached
    REMOTIVE_MODE[0] = "fetched"
    REMOTIVE_CACHE.write_text(json.dumps([dict(j, published=j["published"].isoformat() if j["published"] else None)
                                          for j in fresh], ensure_ascii=False), encoding="utf-8")
    return fresh


def fetch_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8-sig")


def parse_day(value):
    """Accept 2026-12-31 or 31.12.2026 (Serbian style). Returns a date or None."""
    value = (value or "").strip().rstrip(".")
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d. %m. %Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return None


CATEGORY_NAMES = {
    "admin": ["admin", "admin support", "administracija"],
    "support": ["support", "customer support", "korisnička podrška", "korisnicka podrska", "podrška", "podrska"],
    "marketing": ["marketing", "marketing & sales", "marketing i prodaja"],
    "design": ["design", "dizajn"],
    "ops": ["ops", "operations", "operations & management", "operacije", "operacije i menadžment", "menadžment"],
    "writing": ["writing", "writing & content", "pisanje", "pisanje i sadržaj", "sadržaj", "content",
                "pisanje i prevođenje", "prevođenje", "translation"],
    "software": ["software", "softver", "it", "programming", "programiranje"],
    "sales": ["sales", "prodaja"],
    "hr": ["hr", "hr i regrutacija", "regrutacija", "recruiting"],
    "finance": ["finance", "finansije", "finansije i pravo", "pravo", "legal"],
    "product": ["product", "proizvod", "proizvod i analitika", "analitika"],
    "education": ["education", "obrazovanje"],
    "health": ["health", "zdravstvo"],
    "engineering": ["engineering", "inženjerstvo", "inzenjerstvo", "mašinstvo", "masinstvo", "cad", "hvac"],
    "other": ["other", "ostalo"],
}


def my_jobs(today=None, text=None, prefix="mine"):
    """Jobs Maja adds herself, from a published Google Sheet (CSV)."""
    if not MY_JOBS_SHEET_CSV and text is None:
        return None
    today = today or datetime.now(timezone.utc).date()
    if text is None:
        try:
            text = fetch_text(MY_JOBS_SHEET_CSV)
        except Exception as exc:
            print(f"Your job sheet could not be read ({exc})")
            return None
    out = []
    for n, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        if None in row:   # more cells than column names: usually an unquoted comma
            print(f"Picks row {n}: too many commas; put quotes around text that contains a comma - skipped")
            continue
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items() if isinstance(v, str) or v is None}
        title, link = row.get("title", ""), row.get("link", "")
        if not title or not link:
            continue
        if not link.startswith("https://"):
            print(f"Sheet row {n}: link must start with https:// - skipped")
            continue
        expires = parse_day(row.get("expires", ""))
        if expires and expires < today:
            continue
        where = row.get("where", "").lower()
        if any(w in where for w in ["serbia", "srbija", "belgrade", "beograd", "novi sad"]):
            eligible = "serbia"
        elif any(w in where for w in ["europe", "evropa", "emea"]):
            eligible = "europe"
        else:
            eligible = "anywhere"
        cat_text = row.get("category", "").lower()
        category = next((c for c, names in CATEGORY_NAMES.items() if cat_text in names), None) \
            or categorize(title, cat_text)
        out.append({
            "id": f"{prefix}-{n}-{re.sub(r'[^a-z0-9]+', '-', title.lower())[:40]}",
            "title": title,
            "company": row.get("company", ""),
            "location": row.get("where", ""),
            "type": row.get("type", ""),
            "level": "",
            "category": category,
            "async": row.get("async", "").lower() in {"yes", "da", "y", "x", "true"},
            "salaryMin": None, "salaryMax": None, "currency": None,
            "salaryText": row.get("salary", ""),
            "published": None,
            "url": link,
            "source": "Globalni Poslovi",
            "sourceUrl": "",
            "excerpt": plain_text(row.get("note", ""), 300),
            "eligible": eligible,
            "featured": row.get("featured", "").lower() in {"yes", "da", "y", "x", "true"},
            "_hasExpiry": bool(expires),
            "hybrid": row.get("hybrid", "").lower() in {"yes", "da", "y", "x", "true"} or None,
            "serbian": bool(SERBIAN_LANG.search(title + " " + row.get("note", ""))),
            "realEstate": is_real_estate(title, row.get("company", ""), row.get("note", "")) or None,
            "_desc": row.get("note", ""),
        })
    return out


# ---------------------------------------------------------------- company career pages
REPORT = {}
SKIPPED_COUNTRY_TITLES = []   # jobs left out because the title names one country (see the report)


def read_companies(include_discovered=True):
    out, seen = [], set()
    files = [(COMPANIES_FILE, set())]
    if include_discovered:
        files.append((DISCOVERED_FILE, {"nova"}))
    for path, extra in files:
        for item in _read_company_file(path, extra):
            if (item[0], item[1].lower()) not in seen:
                seen.add((item[0], item[1].lower()))
                out.append(item)
    return out


def _read_company_file(path, extra_marks):
    out = []
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 2)
        if len(parts) < 2:
            continue
        system, board = parts[0].lower(), parts[1]
        name = parts[2].strip() if len(parts) > 2 else board
        name = name.split("  #")[0].strip()   # discovered_boards.txt keeps notes after "  #"
        marks = {m.lower() for m in re.findall(r"\[([^\]]+)\]", name)} | extra_marks
        name = re.sub(r"\s*\[[^\]]+\]\s*", " ", name).strip() or board
        if system in {"greenhouse", "greenhouse-eu", "ashby", "lever", "workable", "breezy", "recruitee"}:
            out.append((system, board, name, marks))
    return out


# Jobs that need Serbian (or the closely related Bosnian, Croatian, Montenegrin)
SERBIAN_LANG = re.compile(r"serbian|srpsk|croatian|bosnian|montenegrin|\bbcs\b|serbo-?croat|ex-?yu", re.I)
# Non-EU neighbours, where a Serbian-language role may also be open to people in Serbia.
# Croatia and Slovenia are left out: roles there usually require living in the EU.
BALKAN_PLACES = ("bosnia", "herzegovina", "montenegro", "north macedonia", "balkan")


# A title that ends in a single-country tag, e.g. "Consultant - Germany", "Partner Manager (DACH)",
# "Engineer (Czechia - b2b contract)": the job requires living there, even when the location says "Europe".
ONE_COUNTRY = (r"germany|deutschland|dach|france|spain|italy|netherlands|poland|portugal|uk|united kingdom|"
               r"ireland|sweden|norway|denmark|finland|austria|switzerland|belgium|czechia|czech republic|romania|"
               r"bulgaria|greece|hungary|croatia|slovenia|slovakia|estonia|latvia|lithuania|ukraine|turkey|"
               r"israel|nordics|benelux|iberia|us|usa|united states|canada|latam|apac|india|"
               r"north america|americas|amer|latin america|anz|australia|japan|brazil|mexico|"
               r"london|berlin|paris|madrid|amsterdam|warsaw|lisbon|munich|dublin|prague")
# one place, or several joined by "/", "&", "and", "or": "UK / EU", "Spain or Portugal"
_PLACES = r"(?:%s)(?:\s*(?:[/&,]|\band\b|\bor\b)\s*(?:%s))*" % (ONE_COUNTRY + "|eu|european union",
                                                              ONE_COUNTRY + "|eu|european union")
_EXTRA = r"(?:\s*(?:[-–/,]|\b(?:remote|only|based|b2b|contract|contractor)\b))*"
COUNTRY_TAG = re.compile(
    r"(?:\s[-–—|]\s*|\(|,\s*)(?:remote\s*[-,]?\s*)?" + _PLACES + _EXTRA + r"\s*\)?\s*$"
    r"|\(" + _PLACES + _EXTRA + r"\s*\)", re.I)


def country_in_title(title):
    """True when the title limits the job to one country other than Serbia."""
    t = title or ""
    if re.search(r"serbia|srbija|balkan|anywhere|worldwide|global|europe|\bemea\b", t, re.I):
        return False
    # "Spanish (Spain)", "Portuguese (Portugal)", "English (UK)": a language variant, not a place
    t = re.sub(r"\b(english|spanish|portuguese|french|german|dutch|italian|chinese|norwegian|swedish)\s*\([^)]*\)", r"\1", t, flags=re.I)
    return bool(COUNTRY_TAG.search(t))


OFFICE_WORDS = ("office based", "office-based", "on-site", "onsite", "on site", "hybrid", "in-office", "in office")


def office_only(location, workplace=""):
    """"hybrid" or "onsite" when a company job is clearly not fully remote, else None."""
    w = (workplace or "").lower().replace("-", "").replace(" ", "")
    loc = (location or "").lower()
    if w == "hybrid" or (w == "onsite" and "hybrid" in loc):
        return "hybrid"
    if w == "onsite":
        return "onsite"
    if any(word in loc for word in OFFICE_WORDS):
        if any(r in loc for r in ("remote", "home based", "home-based", "anywhere", "worldwide")):
            return None
        return "hybrid" if "hybrid" in loc else "onsite"
    return None


# Hybrid jobs are shown only when the office is in Serbia (people elsewhere would need a work visa)
SERBIA_OFFICE = re.compile(r"serbia|srbija|belgrade|beograd|novi sad|ni[sš]|kragujevac|subotica", re.I)


JOB_TYPES = {"fulltime": "Full-time", "parttime": "Part-time", "contract": "Contract", "contractor": "Contract",
             "intern": "Internship", "internship": "Internship", "temporary": "Temporary", "freelance": "Freelance"}


def company_job(system, board, name, title, location, url, published, job_type="", text="", key="", workplace="",
                desc_html="", tags=()):
    return {
        "id": f"{system}-{board}-{key}",
        "title": html.unescape(title or "").strip(),
        "company": name,
        "location": location or "",
        "type": JOB_TYPES.get((job_type or "").replace("-", "").replace("_", "").replace(" ", "").lower(), job_type or ""),
        "level": "",
        "category": categorize_job(title or "", text or ""),
        "async": is_async(title or "", text or ""),
        "salaryMin": None, "salaryMax": None, "currency": None,
        "published": published,
        "url": url,
        "source": name,
        "sourceUrl": {"greenhouse": f"https://job-boards.greenhouse.io/{board}",
                      "greenhouse-eu": f"https://job-boards.eu.greenhouse.io/{board}",
                      "ashby": f"https://jobs.ashbyhq.com/{board}",
                      "lever": f"https://jobs.lever.co/{board}",
                      "workable": f"https://apply.workable.com/{board}/",
                      "breezy": f"https://{board}.breezy.hr/",
                      "recruitee": f"https://{board}.recruitee.com/"}[system],
        "excerpt": plain_text(text) if text else "",
        "fromCompany": f"{system}/{board}",
        "officeOnly": office_only(location, workplace),
        "realEstate": is_real_estate(title or "", name or ""),
        "_desc": desc_html or text or "",
        "tags": clean_tags(list(tags)),
    }


def fetch_company(system, board, name):
    jobs = []
    if system in ("greenhouse", "greenhouse-eu"):
        host = "boards-api.eu.greenhouse.io" if system == "greenhouse-eu" else "boards-api.greenhouse.io"
        data = fetch_json(f"https://{host}/v1/boards/{board}/jobs?content=true")
        for j in data.get("jobs", []):
            jobs.append(company_job(system, board, name, j.get("title"),
                                    (j.get("location") or {}).get("name", ""), j.get("absolute_url"),
                                    parse_date(j.get("first_published") or j.get("updated_at")), key=j.get("id"),
                                    desc_html=j.get("content") or "", tags=j.get("departments") or ()))
    elif system == "ashby":
        data = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            locs = [j.get("location") or ""] + [
                (x.get("location") if isinstance(x, dict) else str(x)) or "" for x in (j.get("secondaryLocations") or [])]
            loc = " / ".join(l for l in locs if l)
            jobs.append(company_job(system, board, name, j.get("title"), loc, j.get("jobUrl") or j.get("applyUrl"),
                                    parse_date(j.get("publishedAt")), j.get("employmentType", ""),
                                    j.get("descriptionPlain", ""), key=j.get("id"),
                                    workplace=j.get("workplaceType") or "",
                                    desc_html=j.get("descriptionHtml") or "",
                                    tags=[t for t in (j.get("department"), j.get("team")) if t]))
    elif system == "lever":
        data = fetch_json(f"https://api.lever.co/v0/postings/{board}?mode=json")
        for j in data if isinstance(data, list) else []:
            cats = j.get("categories") or {}
            loc = " / ".join(cats.get("allLocations") or []) or cats.get("location") or ""
            jobs.append(company_job(system, board, name, j.get("text"), loc, j.get("hostedUrl") or j.get("applyUrl"),
                                    parse_date((j.get("createdAt") or 0) / 1000 or None), cats.get("commitment", ""),
                                    j.get("descriptionPlain", ""), key=j.get("id"),
                                    workplace=j.get("workplaceType") or "",
                                    desc_html=(j.get("description") or "") + "".join(
                                        f"<h3>{html.escape(x.get('text') or '')}</h3><ul>{x.get('content') or ''}</ul>"
                                        for x in (j.get("lists") or []) if isinstance(x, dict)) + (j.get("additional") or ""),
                                    tags=[t for t in (cats.get("department"), cats.get("team")) if t]))
    elif system == "workable":
        data = fetch_json(f"https://apply.workable.com/api/v1/widget/accounts/{board}?details=true")
        for j in data.get("jobs", []):
            places = j.get("locations") or [{"city": j.get("city"), "country": j.get("country")}]
            loc = " / ".join(", ".join(x for x in (p.get("city"), p.get("country")) if x) for p in places if isinstance(p, dict))
            remote = bool(j.get("telecommuting")) or "remote" in (j.get("title") or "").lower()
            if remote:
                loc = (loc + " (Remote)").strip()
            jobs.append(company_job(system, board, name, j.get("title"), loc,
                                    j.get("url") or j.get("shortlink") or j.get("application_url"),
                                    parse_date(j.get("published_on") or j.get("created_at")), j.get("employment_type", ""),
                                    key=j.get("shortcode") or j.get("code") or j.get("title"),
                                    workplace="" if remote else "onsite",
                                    desc_html=j.get("description") or "", tags=[j["department"]] if j.get("department") else ()))
    elif system == "breezy":
        data = fetch_json(f"https://{board}.breezy.hr/json")
        for j in data if isinstance(data, list) else []:
            places = j.get("locations") or [j.get("location") or {}]
            names, remote = [], False
            for p in places:
                if not isinstance(p, dict):
                    continue
                country = p.get("country") or {}
                country = country.get("name", "") if isinstance(country, dict) else str(country)
                names.append(p.get("name") or ", ".join(x for x in (p.get("city"), country) if x))
                if country and country.lower() not in (p.get("name") or "").lower():
                    names.append(country)
                remote = remote or bool(p.get("is_remote"))
            loc = " / ".join(n for n in names if n)
            work = (j.get("workplace_type") or j.get("location_type") or "").lower()
            remote = remote or work == "remote" or "remote" in (j.get("name") or "").lower()
            if remote and "remote" not in loc.lower():
                loc = (loc + " (Remote)").strip()
            jtype = j.get("type") or {}
            jobs.append(company_job(system, board, name, j.get("name"), loc, j.get("url"),
                                    parse_date(j.get("published_date")),
                                    jtype.get("name", "") if isinstance(jtype, dict) else str(jtype),
                                    key=j.get("id") or j.get("friendly_id"),
                                    workplace="" if remote else (work or "onsite"),
                                    desc_html=j.get("description") or "",
                                    tags=[(j.get("department") or {}).get("name", "") if isinstance(j.get("department"), dict)
                                          else str(j.get("department") or "")]))
    elif system == "recruitee":
        data = fetch_json(f"https://{board}.recruitee.com/api/offers/")
        for j in data.get("offers", []):
            if j.get("status") not in (None, "published"):
                continue
            places = [", ".join(x for x in (p.get("city"), p.get("state"), p.get("country")) if x)
                      for p in (j.get("locations") or []) if isinstance(p, dict)]
            loc = " / ".join(x for x in places if x) or j.get("location") or \
                ", ".join(x for x in (j.get("city"), j.get("country")) if x)
            remote = bool(j.get("remote"))
            if remote and "remote" not in loc.lower():
                loc = (loc + " (Remote)").strip()
            work = "" if remote else ("hybrid" if j.get("hybrid") else "onsite")
            jobs.append(company_job(system, board, name, j.get("title"), loc, j.get("careers_url") or j.get("careers_apply_url"),
                                    parse_date(j.get("published_at") or j.get("created_at")),
                                    j.get("employment_type_code", ""), j.get("description", ""),
                                    key=j.get("id") or j.get("slug"), workplace=work,
                                    desc_html=(j.get("description") or "") + (
                                        "<h3>Requirements</h3>" + j["requirements"] if j.get("requirements") else ""),
                                    tags=[j.get("department") or ""] + list(j.get("tags") or [])))
    return jobs


def company_jobs():
    from concurrent.futures import ThreadPoolExecutor
    boards = read_companies()

    def fetch_one(item):
        system, board, name, _ = item
        try:
            return fetch_company(system, board, name), None
        except Exception as exc:
            return None, exc

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(fetch_one, boards))
    out = []
    found = {"company": "(found automatically)", "boards": 0, "fetched": 0, "errors": 0}
    for (system, board, name, marks), (jobs, error) in zip(boards, results):
        if "nova" in marks:   # one summary line for these instead of one per company
            found["boards"] += 1
            if error:
                found["errors"] += 1
                continue
            found["fetched"] += len(jobs)
            for j in jobs:
                j["discovered"] = True
                j["fromCompany"] = None
            out.extend(jobs)
            continue
        try:
            if error:
                raise error
            REPORT[f"{system}/{board}"] = {"company": name, "fetched": len(jobs)}
            for j in jobs:
                if "nekretnine" in marks:
                    j["realEstate"] = True
                if "evropa" in marks:
                    j["plainRemote"] = "europe"
                elif "ceo-svet" in marks:
                    j["plainRemote"] = "anywhere"
            if "srpski" in marks:
                jobs = [j for j in jobs if SERBIAN_LANG.search(j["title"])]
                REPORT[f"{system}/{board}"]["serbian_language_jobs"] = len(jobs)
            out.extend(jobs)
        except Exception as exc:
            REPORT[f"{system}/{board}"] = {"company": name, "error": str(exc)[:200]}
            print(f"{name} ({system}/{board}) could not be read: {exc}")
    if found["boards"]:
        REPORT["discovered"] = found
    return out


# ---------------------------------------------------------------- main
DISCOVERED_SHOWN = [0]


def write_details(jobs):
    """Full descriptions go to data/details/<n>.json (32 files), not jobs.json, so the job list stays small.
    Each job gets "d": the file number, only if it has a description. Old files are rewritten every run,
    so descriptions of jobs no longer shown are removed."""
    import zlib
    shards = [{} for _ in range(DETAILS_SHARDS)]
    for j in jobs:
        desc = safe_html(j.pop("_desc", ""))
        if not j.get("tags"):
            j.pop("tags", None)
        if len(re.sub(r"<[^>]+>", "", desc)) < 40:   # nothing more than the excerpt
            continue
        n = zlib.crc32(j["id"].encode("utf-8")) % DETAILS_SHARDS
        shards[n][j["id"]] = desc
        j["d"] = n
    DETAILS_DIR.mkdir(parents=True, exist_ok=True)
    for n, shard in enumerate(shards):
        (DETAILS_DIR / f"{n}.json").write_text(json.dumps(shard, ensure_ascii=False, separators=(",", ":")),
                                               encoding="utf-8")
    REPORT["descriptions"] = {"jobs_with_description": sum(len(s) for s in shards),
                              "total_kb": sum(len(json.dumps(s, ensure_ascii=False)) for s in shards) // 1024}


def build(jobs, now=None, featured=()):
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=MAX_AGE_DAYS)
    seen = {dedupe_key(j) for j in featured}
    kept, per_company = [], {}
    for job in jobs:
        src = job.pop("fromCompany", None)
        stats = REPORT.get(src) if src else None
        if stats is not None:
            locs = stats.setdefault("_locs", {})
            locs[job["location"] or "(none)"] = locs.get(job["location"] or "(none)", 0) + 1
        if not job.get("url", "").startswith("https://"):
            continue
        if GENERIC_POSTING.search(job["title"]):
            continue
        office = job.pop("officeOnly", None)
        if office == "hybrid" and SERBIA_OFFICE.search(job["location"] or ""):
            job["hybrid"] = True
        elif office:
            if stats is not None:
                stats["skipped_office"] = stats.get("skipped_office", 0) + 1
            continue
        preset = job.pop("presetEligible", None)
        elig = "serbia" if job.get("hybrid") else preset or eligibility(job["location"])
        plain_remote = job.pop("plainRemote", None)
        if elig in (None, "unclear"):
            # The title can say it: "... - 100% Remote - Europe", "(USA/EMEA - Remote)"
            elig = region_from_title(job["title"]) or elig
        if elig in (None, "unclear") and plain_remote:
            # [evropa]: a bare "Remote", or a list of only European places, means all of Europe.
            # [ceo-svet]: the company says every remote job is open worldwide and any city shown is
            # only for job-board listings (office jobs, and hybrid jobs outside Serbia, were already left out above).
            loc_l = (job["location"] or "").lower()
            if elig == "unclear" or (plain_remote == "anywhere" and "remote" in loc_l) or \
                    (plain_remote == "europe" and only_european_places(job["location"])):
                elig = plain_remote
        if elig != "serbia" and country_in_title(job["title"]):
            if stats is not None:
                stats["skipped_country_in_title"] = stats.get("skipped_country_in_title", 0) + 1
            SKIPPED_COUNTRY_TITLES.append(f'{job["title"]} ({job["company"]})')
            continue
        job["serbian"] = bool(SERBIAN_LANG.search(job["title"]))
        if job["serbian"] and elig in (None, "unclear"):
            # Serbian-language roles listed under a neighbouring country or a vague "Remote":
            # show them, labelled "check requirements"
            loc = (job["location"] or "").lower()
            if elig == "unclear" or any(p in loc for p in BALKAN_PLACES):
                elig = "europe"
        if elig is None or (elig == "unclear" and not INCLUDE_UNCLEAR):
            if stats is not None:
                stats["skipped_location"] = stats.get("skipped_location", 0) + 1
            continue
        discovered = job.pop("discovered", False)
        if discovered and (not job["published"] or job["published"] < cutoff):
            continue   # automatically found companies: only jobs with a recent posting date
        if job["published"] and job["published"] < cutoff:
            if src:
                job["published"] = None   # company pages list open roles; just don't show an old date
            else:
                continue
        key = dedupe_key(job)
        if key in seen:
            continue
        per_company[job["company"]] = per_company.get(job["company"], 0) + 1
        if per_company[job["company"]] > (MAX_PER_DISCOVERED if discovered else MAX_PER_COMPANY):
            continue
        seen.add(key)
        if discovered:
            DISCOVERED_SHOWN[0] += 1
        job["eligible"] = elig
        if job.pop("realEstate", False) or is_real_estate(job["title"]):
            job["realEstate"] = True
        job["published"] = job["published"].isoformat() if job["published"] else None
        kept.append(job)
    # Picks marked Featured=Da come first with a badge; the other picks are sorted in with everything else
    top = [j for j in featured if j.get("featured")]
    kept += [j for j in featured if not j.get("featured")]
    kept.sort(key=lambda j: j["published"] or "", reverse=True)
    kept = top + kept
    return {"updated": now.isoformat(), "count": len(kept), "jobs": kept}


COMPANY_SUFFIX = re.compile(r"\b(inc|ltd|llc|gmbh|corp|corporation|co|limited|plc|ag|sa|bv|doo|group|technologies|technology)\b")


def norm_company(c):
    c = " ".join(re.sub(r"[^a-z0-9]+", " ", html.unescape(c or "").lower()).split())
    return " ".join(COMPANY_SUFFIX.sub(" ", c).split()) or c


def dedupe_key(j):
    """Same job from several sources: same title and company, ignoring punctuation, "Remote" and company suffixes."""
    t = re.sub(r"\b(remote|100 remote|fully remote|full time|contract)\b", " ", norm_title(j["title"]))
    return " ".join(t.split()), norm_company(j["company"])


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", html.unescape(t or "").lower()).strip()


def main():
    mine = my_jobs()
    if mine is None and MY_JOBS_SHEET_CSV and OUT_FILE.exists():
        # Sheet unreachable today: keep yesterday's picks instead of dropping them
        old = json.loads(OUT_FILE.read_text(encoding="utf-8")).get("jobs", [])
        mine = [j for j in old if j.get("source") == "Globalni Poslovi" and not j["id"].startswith("local-")]
    mine = mine or []
    local_file = DATA_DIR / "my_jobs.csv"
    if local_file.exists():
        try:
            mine += my_jobs(text=local_file.read_text(encoding="utf-8-sig"), prefix="local") or []
        except Exception as exc:
            print(f"data/my_jobs.csv could not be read ({exc})")
    # A pick keeps the date it first appeared on the site, so it ages like any other job
    first_seen = {}
    if OUT_FILE.exists():
        try:
            for j in json.loads(OUT_FILE.read_text(encoding="utf-8")).get("jobs", []):
                if j.get("source") == "Globalni Poslovi" and j.get("published"):
                    first_seen[(j["title"].lower(), j["company"].lower())] = j["published"]
        except Exception:
            pass
    today_iso = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    for j in mine:
        if not j.get("published"):
            j["published"] = first_seen.get((j["title"].lower(), j["company"].lower()), today_iso)
    # A pick with no Expires date leaves the site 30 days after it first appeared
    cutoff = datetime.now(timezone.utc) - timedelta(days=PICK_MAX_DAYS)
    kept_mine = []
    for j in mine:
        has_expiry = j.pop("_hasExpiry", False)
        if not has_expiry and parse_date(j["published"]) and parse_date(j["published"]) < cutoff:
            print(f"Pick expired after {PICK_MAX_DAYS} days: {j['title']} ({j['company']})")
            continue
        kept_mine.append(j)
    mine = kept_mine
    jobicy, remoteok, remotive, companies = jobicy_jobs(), remoteok_jobs(), remotive_jobs_limited(), company_jobs()
    wwr, himalayas = (wwr_jobs() if WWR_ENABLED else []), himalayas_jobs()
    if WWR_ENABLED:
        REPORT["weworkremotely"] = {"fetched": len(wwr)}
    REPORT["himalayas"] = {"fetched": len(himalayas)}
    REPORT["jobicy"] = {"fetched": len(jobicy)}
    REPORT["remoteok"] = {"fetched": len(remoteok)}
    REPORT["remotive"] = {"fetched": len(remotive), "mode": REMOTIVE_MODE[0]}
    # When we read a company's own job board, a job-board listing from that company that is not on
    # its board any more is closed. Company boards list only open jobs.
    open_titles = {}
    for j in companies:
        open_titles.setdefault(j["company"].lower(), set()).add(norm_title(j["title"]))
    closed = []
    def still_open(j):
        titles = open_titles.get(j["company"].lower())
        t = norm_title(j["title"])
        if titles is None or t in titles or any(t in o or o in t for o in titles if len(o) > 10):
            return True
        closed.append(f'{j["title"]} ({j["company"]}, {j["source"]})')
        return False
    jobicy, remoteok, remotive, wwr, himalayas = ([j for j in src if still_open(j)]
                                                  for src in (jobicy, remoteok, remotive, wwr, himalayas))
    REPORT["closed_at_company"] = {"count": len(closed), "jobs": closed[:100]}
    REPORT["jobicy_too_old"] = {"count": len(REPORT_OLD_JOBICY), "jobs": REPORT_OLD_JOBICY[:100]}
    # Company boards first: when the same job is on several sites, the direct company link wins
    jobs = companies + wwr + himalayas + remotive + remoteok + jobicy
    if not jobs:
        # Both sources failed: keep yesterday's file rather than publish an empty board
        print("No jobs fetched; keeping existing jobs.json")
        return
    result = build(jobs, featured=mine)
    write_details(result["jobs"])
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    shown = {}
    for j in result["jobs"]:
        shown[j["source"]] = shown.get(j["source"], 0) + 1
    for k, v in REPORT.items():
        locs = v.pop("_locs", None)
        if locs:
            v["top_locations"] = dict(sorted(locs.items(), key=lambda x: -x[1])[:15])
        v["shown"] = shown.get(v.get("company") or {"jobicy": "Jobicy", "remoteok": "Remote OK",
                                                    "remotive": "Remotive", "weworkremotely": "We Work Remotely",
                                                    "himalayas": "Himalayas"}.get(k, k), 0)
    real_estate = sum(1 for j in result["jobs"] if j.get("realEstate"))
    REPORT_FILE.write_text(json.dumps({"updated": result["updated"], "shown_total": result["count"],
                                       "shown_real_estate_construction": real_estate,
                                       "shown_engineering": sum(1 for j in result["jobs"] if j["category"] == "engineering"),
                                       "shown_hybrid_serbia": sum(1 for j in result["jobs"] if j.get("hybrid")),
                                       "shown_from_found_companies": DISCOVERED_SHOWN[0],
                                       "skipped_country_in_title": SKIPPED_COUNTRY_TITLES,
                                       "sources": REPORT},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Fetched {len(jobs)} jobs plus {len(mine)} of your own; showing {result['count']}")


if __name__ == "__main__":
    main()
