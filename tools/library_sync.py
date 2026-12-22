"""WiseDefine library sync.

Reads approved and verified definitions from Supabase (public function library_sync)
and makes them permanent in the static library:
  * approved definitions of terms already in the library replace their wording
    (collection JSON + the term's page);
  * new terms (approved, or verified by the filter) are added to added.json,
    get their own page in terms/, a place on the library index and in the sitemap.
Verified definitions never overwrite an existing library term; only approvals do.

Run:  python tools/library_sync.py                 (reads from Supabase)
      python tools/library_sync.py --input x.json  (reads a saved export, for testing)
"""
import glob, html, json, os, re, sys, urllib.parse, urllib.request
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://wisedefine.wisdompro.tech/"
TODAY = date.today().isoformat()
ADDED_FILE = "added.json"
# Date of the hand review of the whole library. Approvals older than this never replace library wording.
LIBRARY_REVIEWED = "2026-12-16T15:00:00"


def p(*parts):
    return os.path.join(ROOT, *parts)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


# ---------- input ----------
def fetch_items():
    if "--input" in sys.argv:
        return json.loads(read(sys.argv[sys.argv.index("--input") + 1]))
    page = read(p("index.html"))
    url = re.search(r'SUPABASE_URL\s*=\s*["`\']([^"`\']+)', page).group(1)
    key = re.search(r'SUPABASE_ANON_KEY\s*=\s*["`\']([^"`\']+)', page).group(1)
    req = urllib.request.Request(
        url.rstrip("/") + "/rest/v1/rpc/library_sync", data=b"{}", method="POST",
        headers={"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------- helpers ----------
def norm(t):
    return re.sub(r"\s+", " ", (t or "").strip().lower())


def slug(t):
    s = re.sub(r"[^a-z0-9]+", "-", (t or "").lower()).strip("-")
    return s or "term"


def esc(t):
    return html.escape(t or "", quote=True)


def short(t, n=155):
    t = (t or "").strip()
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def clean_term(ans):
    """The term to file it under: the spelling correction if there was one, else the term."""
    t = (ans.get("corrected") or "").strip() or (ans.get("term") or "").strip()
    t = re.sub(r"\s*\(.*\)\s*$", "", t).strip()  # drop "(context)" typed by the student
    return t[:1].upper() + t[1:] if t else ""


def cap(t):
    t = re.sub(r"\s+", " ", (t or "").strip())
    return t[:1].upper() + t[1:]


def label(t):
    """Category, identity, mechanism: capital first letter, no full stop."""
    return cap(t).rstrip(" .;")


def sentence(t):
    """Resolved row: capital first letter, ends with a full stop."""
    t = cap(t)
    return t if not t or t[-1] in ".?!" else t + "."


def same_meaning(entry, ans):
    a = norm(ans.get("domain") or "")
    if not a or a == "general":
        return True
    b = " ".join(norm(entry.get(k) or "") for k in ("domain", "field", "engineDomain"))
    wa = {w for w in re.findall(r"[a-z]+", a) if len(w) > 3}
    wb = {w for w in re.findall(r"[a-z]+", b) if len(w) > 3}
    return bool(wa & wb)


def fields_of(ans):
    f = {
        "category": label(ans.get("category")),
        "identity": label(ans.get("identity")),
        "mechanism": label(ans.get("mechanism")),
        "problem": sentence(ans.get("problem")),
        "status": "verified",
    }
    if ans.get("core_label"):
        f["coreLabel"] = ans["core_label"]
    return f


# ---------- page parts ----------
def box_html(fields):
    rows = [("Category", fields.get("category")), ("Identity", fields.get("identity")),
            (fields.get("coreLabel") or "Mechanism", fields.get("mechanism"))]
    out = ['<div class="box">']
    for lab, val in rows:
        if val:
            out.append(f'  <div class="row"><div class="lab">{esc(lab)}</div><div class="val">{esc(val)}</div></div>')
    if fields.get("problem") and fields["problem"].lower() != "none":
        out.append(f'  <div class="row"><div class="lab r">Resolved</div><div class="val">{esc(fields["problem"])}</div></div>')
    out.append("</div>")
    return "\n".join(out)


def share_html(term, definition, page_url):
    q = urllib.parse.quote
    text = f"{term}: {definition}\n\nDefined by WiseDefine"
    tg = f"https://t.me/share/url?url={q(page_url, safe='')}&amp;text={q(text, safe='')}"
    wa = f"https://wa.me/?text={q(text + chr(10) + page_url, safe='')}"
    fb = f"https://www.facebook.com/sharer/sharer.php?u={q(page_url, safe='')}"
    return ('<div class="share"><span>Share:</span>'
            f'<a href="{tg}" target="_blank" rel="noopener">Telegram</a>'
            f'<a href="{wa}" target="_blank" rel="noopener">WhatsApp</a>'
            f'<a href="{fb}" target="_blank" rel="noopener">Facebook</a>'
            '<button type="button" onclick="navigator.clipboard.writeText(location.href).then(()=>{this.textContent=\'Link copied\'},()=>prompt(\'Copy this link:\',location.href))">Copy link</button></div>')


def ld_json(term, definition, page_url):
    return json.dumps({"@context": "https://schema.org", "@type": "DefinedTerm", "name": term,
                       "description": definition, "url": page_url,
                       "inDefinedTermSet": {"@type": "DefinedTermSet", "name": "WiseDefine Library",
                                            "url": SITE + "terms/"}}, ensure_ascii=False)


def update_page(path, term, definition, fields):
    """Replace the wording on an existing term page; keep everything else."""
    s = read(path)
    page_url = SITE + "terms/" + os.path.basename(path)
    d = esc(short(definition))
    s = re.sub(r'(<meta name="description" content=")[^"]*(")', lambda m: m.group(1) + d + m.group(2), s, count=1)
    s = re.sub(r'(<meta property="og:description" content=")[^"]*(")', lambda m: m.group(1) + d + m.group(2), s, count=1)
    s = re.sub(r'(<script type="application/ld\+json">).*?(</script>)',
               lambda m: m.group(1) + ld_json(term, definition, page_url) + m.group(2), s, count=1, flags=re.S)
    s = re.sub(r'<p class="def">.*?</p>', lambda m: f'<p class="def">{esc(definition)}</p>', s, count=1, flags=re.S)
    s = re.sub(r'<div class="box">.*?\n</div>', lambda m: box_html(fields), s, count=1, flags=re.S)
    s = re.sub(r'<div class="share">.*?</div>', lambda m: share_html(term, definition, page_url), s, count=1, flags=re.S)
    write(path, s)


def new_page(template, entry, related):
    """Build a page for a new term from an existing page's layout."""
    s = template
    term, definition, pid = entry["term"], entry["definition"], entry["id"]
    page_url = SITE + "terms/" + pid + ".html"
    t_old = re.search(r"<h1>(.*?)</h1>", s).group(1)
    d = esc(short(definition))
    s = re.sub(r"<title>.*?</title>", lambda m: f"<title>{esc(term)} — Definition | WiseDefine</title>", s, count=1)
    s = re.sub(r'(<meta property="og:title" content=")[^"]*(")', lambda m: m.group(1) + esc(term) + " — Definition | WiseDefine" + m.group(2), s, count=1)
    s = re.sub(r'(<link rel="canonical" href=")[^"]*(")', lambda m: m.group(1) + page_url + m.group(2), s, count=1)
    s = re.sub(r'(<meta property="og:url" content=")[^"]*(")', lambda m: m.group(1) + page_url + m.group(2), s, count=1)
    s = re.sub(r'<div class="crumb">.*?</div>',
               lambda m: f'<div class="crumb"><a href="./">WiseDefine Library</a> › New additions › {esc(entry["domain"])}</div>', s, count=1)
    s = re.sub(r"<h1>.*?</h1>", lambda m: f"<h1>{esc(term)}</h1>", s, count=1)
    s = re.sub(r'<div class="domain">.*?</div>', lambda m: f'<div class="domain">{esc(entry["domain"])}</div>', s, count=1)
    # "Usually defined as" line: only if we know the usual definition.
    std = (entry.get("standard") or "").strip()
    s = re.sub(r'<p style="[^"]*"><strong>Usually defined as:</strong>.*?</p>\n?',
               lambda m: (m.group(0).split("<strong>")[0] + f"<strong>Usually defined as:</strong> {esc(std)}</p>\n") if std else "", s, count=1, flags=re.S)
    s = re.sub(r'(<a class="cta" href="\.\./\?q=)[^"]*(">Open “).*?(” in the WiseDefine app</a>)',
               lambda m: m.group(1) + urllib.parse.quote(term) + m.group(2) + esc(term) + m.group(3), s, count=1)
    rel_items = "".join(f'<li><a href="{esc(r["page"].split("/")[-1])}">{esc(r["term"])}</a> · {esc(r.get("domain") or r.get("field") or "")}</li>' for r in related)
    s = re.sub(r"<h2>Related terms in .*?</h2>\s*<ul class=\"rel\">.*?</ul>",
               lambda m: (f'<h2>Related terms in {esc(entry["domain"])}</h2>\n<ul class="rel">{rel_items}</ul>') if related else "", s, count=1, flags=re.S)
    assert t_old  # template sanity
    write(p("terms", pid + ".html"), s)
    update_page(p("terms", pid + ".html"), term, definition, entry["fields"])


# ---------- main ----------
def main():
    items = fetch_items()
    if items:
        # Field names only (no content), to show what the database sends.
        print("Fields sent:", ", ".join(sorted(items[0].keys())), "| approved items:", sum(1 for x in items if x.get("approved")))
    mapping = {k: v for k, v in json.loads(read(p("tools", "library_map.json"))).items() if not k.startswith("_")}

    collections = {}
    for f in sorted(glob.glob(p("*.json"))):
        name = os.path.basename(f)
        if name in ("manifest.json", ADDED_FILE):
            continue
        collections[name] = json.loads(read(f))
    added = json.loads(read(p(ADDED_FILE))) if os.path.exists(p(ADDED_FILE)) else {
        "name": "WiseDefine new additions", "version": TODAY, "count": 0, "entries": []}

    by_term, by_id = {}, {}
    for cname, data in collections.items():
        for e in data["entries"]:
            by_term.setdefault(norm(e["term"]), (cname, e))
            by_id[e["id"]] = (cname, e)
    added_by_term = {norm(e["term"]): e for e in added["entries"]}
    pages = {f[:-5] for f in os.listdir(p("terms")) if f.endswith(".html")}
    template = read(p("terms", "osmosis.html"))

    updated, created, skipped, held_back = [], [], [], []
    changed = set()
    for it in items:
        ans = it.get("answer") or {}
        term = clean_term(ans)
        definition = (ans.get("definition") or "").strip()
        if not term or not definition or ans.get("error"):
            continue
        k = norm(term)
        approved = bool(it.get("approved"))
        fields = fields_of(ans)
        domain = (ans.get("domain") or "").strip() or "General"

        # 1. Existing library term: only approvals change it.
        hit = by_id.get(mapping[k]) if k in mapping else by_term.get(k)
        if hit:
            cname, e = hit
            if not approved:
                continue
            # The whole library was reviewed by hand; an older approval must not undo that review.
            when = str(it.get("at") or it.get("approved_at") or it.get("updated_at") or it.get("created_at") or "")
            if not when or when < LIBRARY_REVIEWED:
                held_back.append(f"{e['term']} (approved before the library review; library wording kept)")
                continue
            # A different meaning of the same word must never overwrite this entry.
            if not same_meaning(e, ans):
                held_back.append(f"{e['term']} (approved meaning is {ans.get('domain') or '?'}; library entry is {e.get('domain')})")
                continue
            if e.get("definition") == definition and (e.get("fields") or {}).get("identity") == fields["identity"]:
                continue
            e["definition"] = definition
            e["fields"] = {**(e.get("fields") or {}), **fields}
            e["definedBy"] = "WiseDefine"
            e["approved"] = True
            changed.add(cname)
            if e.get("page") and os.path.exists(p(e["page"])):
                update_page(p(e["page"]), e["term"], definition, e["fields"])
            updated.append(e["term"])
            continue

        # 2. Already added earlier: refresh it if the wording changed.
        if k in added_by_term:
            e = added_by_term[k]
            if e["definition"] == definition and e["fields"].get("identity") == fields["identity"]:
                continue
            if e.get("approved") and not approved:
                continue  # never let a filter result replace an approved one
            e.update({"definition": definition, "fields": fields, "domain": domain, "field": domain,
                      "engineDomain": domain, "approved": approved})
            update_page(p(e["page"]), e["term"], definition, fields)
            updated.append(e["term"])
            continue

        # 3. New term.
        pid = slug(term)
        if pid in pages or pid in by_id:
            n = 2
            while f"{pid}-{n}" in pages or f"{pid}-{n}" in by_id:
                n += 1
            if pid in pages and pid not in by_id:
                skipped.append(f"{term} (a page named {pid}.html already exists: add it to tools/library_map.json)")
                continue
            pid = f"{pid}-{n}"
        entry = {"id": pid, "term": term, "domain": domain, "field": domain, "definition": definition,
                 "pair": None, "page": f"terms/{pid}.html", "fields": fields,
                 "standard": (ans.get("standard") or "").strip(), "engineDomain": domain,
                 "definedBy": "WiseDefine", "approved": approved, "added": TODAY}
        related = [e for _, e in by_term.values() if (e.get("domain") or e.get("field")) == domain and e.get("page")][:6]
        new_page(template, entry, related)
        added["entries"].append(entry)
        added_by_term[k] = entry
        pages.add(pid)
        created.append(term)

    for h in held_back:
        print("Not applied: " + h)
    if not (updated or created):
        print("Nothing to change.", *(["Skipped: " + s for s in skipped]), sep="\n")
        return

    # Same compact style as the existing library files; only files that changed are rewritten.
    dump = lambda d: json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    for cname in changed:
        write(p(cname), dump(collections[cname]))
    added["entries"].sort(key=lambda e: e["term"].lower())
    added["count"] = len(added["entries"])
    added["version"] = TODAY
    write(p(ADDED_FILE), dump(added))

    # Library index: one "New additions" section, rebuilt each time.
    idx = read(p("terms", "index.html"))
    idx = re.sub(r"<!-- additions-start -->.*?<!-- additions-end -->", "", idx, flags=re.S)
    items_html = "".join(f'<li><a href="{esc(e["id"])}.html">{esc(e["term"])}</a></li>' for e in added["entries"])
    section = (f'<!-- additions-start --><h2>New additions <span class="tag">({len(added["entries"])})</span></h2>'
               f'<ul class="rel">{items_html}</ul><!-- additions-end -->')
    idx = idx.replace("\n</main>", section + "\n</main>", 1)
    write(p("terms", "index.html"), idx)

    # Sitemap: add new pages, refresh the date of changed ones.
    sm = read(p("sitemap.xml"))
    for e in added["entries"]:
        loc = SITE + e["page"]
        if f"<loc>{loc}</loc>" not in sm:
            sm = sm.replace("</urlset>", f"  <url><loc>{loc}</loc><lastmod>{TODAY}</lastmod><priority>0.6</priority></url>\n</urlset>")
    write(p("sitemap.xml"), sm)

    print("Updated:", ", ".join(updated) or "none")
    print("Added:", ", ".join(created) or "none")
    for s in skipped:
        print("Skipped:", s)


if __name__ == "__main__":
    main()
