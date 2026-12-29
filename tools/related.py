"""Build "Related terms" for every library word from the words already in the library.

A term is related when its name appears in another term's definition, identity or
mechanism (it "uses" it), or when another term's wording names it ("used in").
No AI is involved. Writes related.json (id -> list of ids) and refreshes the
"Related terms" list on each term page. Only files whose content changes are rewritten.
"""
import glob, json, os, re, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_REL = 8
MAX_N = 6            # longest name, in words
# One-word names too vague to be worth a link, whatever their entry says.
VAGUE = set("""system state structure value condition form function data behavior behaviour power analysis
influence pattern rule product meaning relationship property life substance distribution organization
organisation work integration right principle space object management new model number loss self agent
context sequence limit region representation boundary difference subject claim expression future
agreement reduction balance integrity reach feature economic linguistic production environment health
community process change level rate type term effect action quality unit point base range order part
group set field method practice role support use act area material source""".split())

SKIP_FILES = {"manifest.json", "related.json"}

# Collections whose terms may link to each other. Basic collections link everywhere.
CORE = {"stem.json", "fnd.json", "index.html"}
GROUPS = [
    {"stem.json", "fnd.json", "eng.json", "cve.json", "arc.json", "eas.json", "env.json", "agr.json", "vet.json", "geo.json"},
    {"stem.json", "fnd.json", "med.json", "hsc.json", "nur.json", "hw.json", "vet.json", "psy.json"},
    {"fnd.json", "bal.json", "acc.json", "eco.json", "law.json", "pol.json", "soc.json", "spc.json", "psy.json",
     "his.json", "phi.json", "lin.json", "cms.json", "eah.json", "geo.json"},
]


# Broad families of field names, so "Physics" and "Engineering Mechanics" count as close.
FAMILIES = {
    "phys": ("physic", "engineering", "mechanic", "astronom", "atmospher", "hydrolog", "robot", "energy",
             "concrete", "structur", "civil", "construct", "material", "geotech", "transport", "survey",
             "steel", "timber", "manufactur", "electric", "textile", "machin"),
    "math": ("mathemat", "statist"),
    "comp": ("computer", "comput", "software", "informat"),
    "bio": ("biolog", "ecolog", "environment", "genetic", "physiolog"),
    "chem": ("chemi",),
    "earth": ("geolog", "earth", "soil", "geograph", "hydrolog", "climat"),
    "health": ("medic", "health", "nurs", "clinic", "pharm", "patholog", "anatom", "physiolog", "veterin",
               "immun", "midwif", "epidemiol", "nutrition", "public health", "surg", "biolog"),
    "agri": ("agri", "crop", "soil", "animal", "veterin", "food", "forest", "horticult", "livestock"),
    "pol": ("politic", "govern", "law", "legal", "histor", "international", "public admin", "civic"),
    "soc": ("sociolog", "social", "anthropolog", "cultur", "histor", "religio", "gender", "communit"),
    "econ": ("econom", "business", "account", "financ", "manage", "market", "audit", "trade", "commerce"),
    "lang": ("linguist", "language", "literat", "writing", "grammar", "rhetoric", "phonet"),
    "mind": ("psycholog", "philosoph", "ethic", "logic", "cognit", "educat"),
    "media": ("media", "communicat", "journal", "broadcast", "digital"),
    "arts": ("art", "music", "theat", "perform", "design", "architect"),
}


def fam(domain):
    d = (domain or "").lower()
    return {f for f, keys in FAMILIES.items() if any(k in d for k in keys)} or {d}


def same_field(a, b):
    return bool(fam(a.get("domain")) & fam(b.get("domain")))


def near(a, b):
    """Can a term in collection a link to a term in collection b?"""
    if a == b or b in CORE or "added.json" in (a, b) or "index.html" in (a, b):
        return True
    return any(a in g and b in g for g in GROUPS)


def p(*a):
    return os.path.join(ROOT, *a)


def seed_entries():
    """The built-in words at the top of the app (their pages sit next to index.html)."""
    try:
        html = open(p("index.html"), encoding="utf-8").read()
        block = re.search(r"const SEED_ENTRIES = (\[.*?\n\]);", html, re.S).group(1)
        seeds = json.loads(block)
    except Exception:
        return []
    for e in seeds:
        # Count each built-in word as part of the collection it belongs with.
        e["_coll"] = "pol.json" if e.get("domain") in ("Political Science", "Law") or e["id"] in ("democracy", "constitution") else "stem.json"
        if os.path.exists(p(e["id"] + ".html")):
            e["page"] = e["id"] + ".html"
    return seeds


def load_entries():
    out, seen = [], set()
    for e in seed_entries():
        seen.add(e["id"])
        out.append(e)
    for f in sorted(glob.glob(p("*.json"))):
        name = os.path.basename(f)
        if name in SKIP_FILES:
            continue
        try:
            data = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
            continue
        for e in data["entries"]:
            if e.get("id") and e.get("definition") and e["id"] not in seen:
                seen.add(e["id"])
                e["_coll"] = name
                out.append(e)
    return out


def words(t):
    return re.findall(r"[a-z0-9]+", t.lower().replace("’", "'").replace("'s ", " "))


def base(term):
    return re.sub(r"\s*\([^)]*\)\s*$", "", term).strip()


def sing(w):
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("ses", "xes", "ches", "shes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def key(ws):
    return " ".join(ws[:-1] + [sing(ws[-1])]) if ws else ""


def text_of(e):
    f = e.get("fields") or {}
    return " . ".join(x for x in (e.get("definition"), f.get("identity"), f.get("mechanism")) if x)


def build(entries):
    names = defaultdict(list)          # key -> entries
    for e in entries:
        ks = {key(words(base(e["term"])))}
        for a in e.get("aliases") or []:
            if isinstance(a, str) and len(a) >= 3 and not a.isupper():
                ks.add(key(words(a)))
        for k in ks:
            if k and len(k) >= 3:
                names[k].append(e)

    def scan(e):
        ws = words(text_of(e))
        found, i = [], 0
        while i < len(ws):
            for n in range(min(MAX_N, len(ws) - i), 0, -1):
                k = key(ws[i:i + n])
                if k in names:
                    found.append(k)
                    i += n
                    break
            else:
                i += 1
        return found

    scans = {e["id"]: scan(e) for e in entries}
    df = defaultdict(int)
    for ks in scans.values():
        for k in set(ks):
            df[k] += 1
    common = VAGUE

    def pick(k, e):
        one = " " not in k
        def ok(c):
            if c["id"] == e["id"]:
                return False
            if one and "(" in c["term"]:  # "restoration" may not mean Restoration (conservation)
                qual = c["term"][c["term"].rfind("(") + 1:].rstrip(")")
                return same_field(c, e) and bool(fam(qual) & fam(e.get("domain")))
            if c["_coll"] == e["_coll"]:
                return True
            # Across collections the two fields must be close, and a single word goes only to a basic term.
            if not (near(e["_coll"], c["_coll"]) and same_field(c, e)):
                return False
            return c["_coll"] in CORE if one else True
        cands = [c for c in names[k] if ok(c)]
        if len(cands) <= 1:
            return cands[0] if cands else None
        for test in (lambda c: c["_coll"] == e["_coll"], lambda c: c.get("domain") == e.get("domain")):
            m = [c for c in cands if test(c)]
            if len(m) == 1:
                return m[0]
        return None

    own = {e["id"]: key(words(base(e["term"]))) for e in entries}
    uses = {}
    for e in entries:
        lst = []
        for k in scans[e["id"]]:
            if k in common or k == own[e["id"]]:
                continue
            c = pick(k, e)
            if c and c["id"] not in [x[0] for x in lst]:
                lst.append((c["id"], df[k]))
        # Rarer, more specific names first: they say more about the term.
        uses[e["id"]] = [i for i, _ in sorted(lst, key=lambda x: x[1])]

    used_in = defaultdict(list)
    by_id = {e["id"]: e for e in entries}
    for src, lst in uses.items():
        for t in lst:
            used_in[t].append(src)

    rel = {}
    for e in entries:
        out = []
        add = lambda i: (i in by_id and i != e["id"] and i not in out and out.append(i))
        if e.get("pair"):
            add(e["pair"])
        for i in uses[e["id"]][:6]:
            add(i)
        # "Used in" links stay inside the term's own collection. A one-word basic term
        # (Element, Speed) is named in many senses, so it takes them only from its own field.
        single_core = " " not in own[e["id"]] and e["_coll"] in CORE
        back = [i for i in used_in[e["id"]] if by_id[i]["_coll"] == e["_coll"]
                and (not single_core or same_field(by_id[i], e))]
        back.sort(key=lambda i: (by_id[i]["_coll"] != e["_coll"], len(uses[i]), by_id[i]["term"].lower()))
        room = MAX_REL if len(out) < 3 else min(MAX_REL, len(out) + 3)
        for i in back:
            if len(out) >= room:
                break
            add(i)
        if out:
            rel[e["id"]] = out[:MAX_REL]
    return rel, by_id


def esc(t):
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def page_file(e):
    pg = e.get("page") or ""
    if pg and pg.endswith(".html") and os.path.exists(p(pg)):
        return p(pg)
    return None


REL_RE = re.compile(r"<h2>Related terms[^<]*</h2>\s*<ul class=\"rel\">.*?</ul>\n?", re.S)


def refresh_pages(rel, by_id):
    changed = 0
    for e in by_id.values():
        path = page_file(e)
        if not path:
            continue
        items = []
        for i in rel.get(e["id"], []):
            r = by_id[i]
            rp = page_file(r)
            if not rp:
                continue
            href = os.path.relpath(rp, os.path.dirname(path)).replace(os.sep, "/")
            items.append(f'<li><a href="{esc(href)}">{esc(r["term"])}</a> · {esc(r.get("domain") or r.get("field") or "")}</li>')
        block = (f'<h2>Related terms</h2>\n<ul class="rel">{"".join(items)}</ul>\n') if items else ""
        s = open(path, encoding="utf-8").read()
        if block and ("ul.rel" not in s or "<style>ul.rel{" in s):  # the older built-in pages have no list style of their own
            block = ('<style>ul.rel{list-style:none;padding:0;margin:0;font-family:ui-sans-serif,system-ui,sans-serif;font-size:14px}'
                     'ul.rel li{padding:7px 0;border-bottom:1px solid #e4dfd0}ul.rel a{color:#A6363C;text-decoration:none;font-weight:600}</style>\n') + block
        if REL_RE.search(s) or "<style>ul.rel{" in s:
            new = re.sub(r"(<style>ul\.rel\{[^<]*</style>\n)?" + REL_RE.pattern, lambda m: block, s, count=1, flags=re.S)
        elif block and "\n</main>" in s:
            new = s.replace("\n</main>", "\n" + block.rstrip("\n") + "\n</main>", 1)
        elif block and "\n  <footer>" in s:
            new = s.replace("\n  <footer>", "\n" + block.rstrip("\n") + "\n  <footer>", 1)
        else:
            new = s
        if new != s:
            open(path, "w", encoding="utf-8").write(new)
            changed += 1
    return changed


def main():
    entries = load_entries()
    rel, by_id = build(entries)
    data = json.dumps(rel, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    old = open(p("related.json"), encoding="utf-8").read() if os.path.exists(p("related.json")) else ""
    if data != old:
        open(p("related.json"), "w", encoding="utf-8").write(data)
    n = refresh_pages(rel, by_id) if "--no-pages" not in sys.argv else 0
    have = sum(1 for v in rel.values() if v)
    print(f"Related terms: {have} of {len(entries)} words linked; {n} pages refreshed.")


if __name__ == "__main__":
    main()
