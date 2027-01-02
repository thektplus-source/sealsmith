#!/usr/bin/env python3
"""LePhantomCite citation-existence test via CourtListener public citation browser.

Method: for each sampled citation core (volume, reporter, first page), check the
CourtListener /c/{slug}/{volume}/ listing. Verdicts per citation:
  exists        - first page listed as a case start page in that volume
  not_found     - volume listing brackets the page (a larger start page is listed,
                  or the listing is complete) but the page is not a start page;
                  OR the reporter abbreviation itself is not a real reporter
                  (checked against reporters-db), so no such citation can exist
  unverifiable  - volume/reporter not resolvable on CourtListener, fetch failure,
                  or run stopped by rate limiting
Politeness: >=1.05s between HTTP fetches. HTTP 429 stops all further lookups.
"""
import json, re, subprocess, sys, time, os
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
EVAL = os.path.join(BASE, "eval.jsonl")
OUT = os.path.join(BASE, "..", "lephantomcite-test-results.jsonl")
BUDGET = 300
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"

# ---------- reporters-db (validity of reporter abbreviations) ----------
def norm_rep(s):
    return re.sub(r"[^A-Z0-9]", "", s.upper())

valid_reporters = set()
try:
    subprocess.run(["curl", "-s", "-m", "60", "-o", "/tmp/reporters.json",
                    "https://raw.githubusercontent.com/freelawproject/reporters-db/main/reporters_db/data/reporters.json"],
                   check=True)
    rdb = json.load(open("/tmp/reporters.json"))
    for abbr, entries in rdb.items():
        valid_reporters.add(norm_rep(abbr))
        for e in entries:
            for v in (e.get("variations") or {}):
                valid_reporters.add(norm_rep(v))
    print(f"reporters-db loaded: {len(valid_reporters)} normalized forms", flush=True)
except Exception as ex:
    print(f"WARN reporters-db load failed: {ex}", flush=True)

# ---------- citation core parsing ----------
CORE_RE = re.compile(r"^\s*(\d{1,4})\s+(.+?)\s+(\d{1,5})\s*$")

def parse_core(raw):
    """Return (volume:int, reporter:str, page:int) or None."""
    s = re.sub(r"\([^)]*\)", " ", raw)          # drop parentheticals
    s = s.split(",")[0].strip().rstrip(".") if "," in s else s.strip()
    # careful: split(',') above already applied; recompute cleanly:
    s = re.sub(r"\([^)]*\)", " ", raw).split(",")[0].strip()
    m = CORE_RE.match(s)
    if not m:
        return None
    vol, rep, page = int(m.group(1)), m.group(2).strip(), int(m.group(3))
    if not rep or len(rep) > 30:
        return None
    return (vol, rep, page)

def slug_for(rep):
    return re.sub(r"[^a-z0-9]", "", rep.lower())

# ---------- load eval ----------
rows = [json.loads(l) for l in open(EVAL)]
excerpts = []
for r in rows:
    cores = {}
    for raw in r.get("citations_in_segment") or []:
        c = parse_core(raw)
        if c:
            cores[c] = raw
    labels = {}   # core -> set of scored types
    for key, types in (r.get("list_hallucination_types") or {}).items():
        c = parse_core(key)
        if c:
            scored = {t for t in types if t != "optional"}
            if scored:
                labels.setdefault(c, set()).update(scored)
    # also catch labeled citations not in citations_in_segment cores (formatting drift)
    excerpt = {
        "id": r["filename"],
        "cores": cores,          # core -> raw string as in segment
        "labels": labels,        # core -> scored types
        "hallucinated": bool(labels),
        "types": sorted({t for ts in labels.values() for t in ts}),
    }
    excerpts.append(excerpt)

stratumA = [e for e in excerpts if any("non_existent_citation" in ts for ts in e["labels"].values())]
stratumB = [e for e in excerpts if e["hallucinated"] and e not in stratumA]
stratumC = [e for e in excerpts if not e["hallucinated"]]
print(f"strata: A(non-existent)={len(stratumA)} B(other halluc)={len(stratumB)} C(clean)={len(stratumC)}", flush=True)

# ---------- selection under budget ----------
selected, used = [], set()
def try_add(e):
    new = [c for c in e["cores"] if c not in used]
    if len(used) + len(new) <= BUDGET:
        selected.append(e)
        used.update(new)
        return True
    return False

for e in stratumA:
    try_add(e)
i = j = 0
while i < len(stratumC) or j < len(stratumB):
    progressed = False
    if i < len(stratumC):
        if try_add(stratumC[i]): progressed = True
        i += 1
    if j < len(stratumB):
        if try_add(stratumB[j]): progressed = True
        j += 1
    if not progressed and i >= len(stratumC) and j >= len(stratumB):
        break
print(f"selected excerpts={len(selected)} unique cores={len(used)}", flush=True)

# ---------- CourtListener volume browser ----------
fetch_count = 0
rate_limited = False
vol_cache = {}   # (slug, vol) -> {"pages": set[int], "fetched": int, "has_next": bool, "ok": bool}

def fetch(url):
    global fetch_count, rate_limited
    time.sleep(1.05)
    fetch_count += 1
    p = subprocess.run(["curl", "-s", "-m", "30", "-L", "-w", "\n%{http_code}", url,
                        "-H", f"User-Agent: {UA}"], capture_output=True, text=True)
    out = p.stdout
    code = out.rsplit("\n", 1)[-1] if "\n" in out else ""
    body = out.rsplit("\n", 1)[0] if "\n" in out else out
    if code == "429":
        rate_limited = True
    return code, body

CITE_SPAN = re.compile(r'Citations:</span>\s*<span class="meta-data-value">(.*?)</span>', re.S)

def parse_start_pages(html, vol):
    pages = set()
    for span in CITE_SPAN.findall(html):
        first = span.split(",")[0]
        m = CORE_RE.match(re.sub(r"<[^>]+>", "", first).strip())
        if m and int(m.group(1)) == vol:
            pages.add(int(m.group(3)))
    return pages

def resolve_core(core):
    """Return (verdict, evidence_str)."""
    vol, rep, page = core
    if valid_reporters and norm_rep(rep) not in valid_reporters:
        return ("not_found", f"reporter '{rep}' not in reporters-db (series does not exist)")
    if rate_limited:
        return ("unverifiable", "run stopped: HTTP 429")
    slug = slug_for(rep)
    key = (slug, vol)
    vc = vol_cache.get(key)
    if vc is None:
        vc = {"pages": set(), "fetched": 0, "has_next": True, "ok": None}
        vol_cache[key] = vc
    # fetch pages until bracket / found / exhausted
    while True:
        if page in vc["pages"]:
            return ("exists", f"CL /c/{slug}/{vol}/ lists start page {page}")
        if vc["ok"] is False:
            return ("unverifiable", f"CL volume /c/{slug}/{vol}/ unavailable (404/error)")
        if vc["pages"] and max(vc["pages"]) > page:
            lower = [p for p in vc["pages"] if p < page]
            lo = f"lower neighbor {max(lower)}" if lower else "no lower start page listed"
            return ("not_found", f"CL /c/{slug}/{vol}/ brackets page {page}: {lo}, upper neighbor {min(p for p in vc['pages'] if p > page)}")
        if not vc["has_next"]:
            if vc["fetched"] > 0:
                return ("not_found", f"CL /c/{slug}/{vol}/ complete listing ({len(vc['pages'])} start pages) lacks {page}")
            return ("unverifiable", f"CL volume /c/{slug}/{vol}/ unavailable")
        nxt = vc["fetched"] + 1
        url = f"https://www.courtlistener.com/c/{slug}/{vol}/" + (f"?page={nxt}" if nxt > 1 else "")
        code, body = fetch(url)
        if rate_limited:
            return ("unverifiable", "run stopped: HTTP 429")
        if code != "200":
            vc["ok"] = False
            return ("unverifiable", f"CL volume /c/{slug}/{vol}/ HTTP {code}")
        vc["ok"] = True
        vc["fetched"] = nxt
        new_pages = parse_start_pages(body, vol)
        vc["pages"].update(new_pages)
        vc["has_next"] = f"?page={nxt+1}" in body
        if not new_pages and nxt > 1:
            vc["has_next"] = False
        if nxt == 1 and not new_pages:
            vc["ok"] = False
            return ("unverifiable", f"CL volume /c/{slug}/{vol}/ returned no citation listings")
        if vc["fetched"] >= 60:
            vc["has_next"] = False

# ---------- run ----------
CORE_CACHE_PATH = os.path.join(BASE, "core_cache.json")
core_cache = {}
if os.path.exists(CORE_CACHE_PATH):
    core_cache = {tuple(json.loads(k)): tuple(v) for k, v in json.load(open(CORE_CACHE_PATH)).items()}
    print(f"core cache loaded: {len(core_cache)} cores", flush=True)

def resolve_cached(core):
    if core in core_cache:
        return core_cache[core]
    verdict, evidence = resolve_core(core)
    core_cache[core] = (verdict, evidence)
    json.dump({json.dumps(list(k)): list(v) for k, v in core_cache.items()}, open(CORE_CACHE_PATH, "w"))
    return verdict, evidence

results = []
for idx, e in enumerate(selected):
    cit_records = []
    for core, raw in e["cores"].items():
        verdict, evidence = resolve_cached(core)
        cit_records.append({
            "raw": raw,
            "core": f"{core[0]} {core[1]} {core[2]}",
            "volume": core[0], "reporter": core[1], "page": core[2],
            "lookup": verdict,
            "evidence": evidence,
            "label_types": sorted(e["labels"].get(core, [])),
        })
    detected = any(c["lookup"] == "not_found" for c in cit_records)
    resolved_any = any(c["lookup"] in ("exists", "not_found") for c in cit_records)
    if detected:
        excerpt_verdict = "flagged"
    elif resolved_any:
        excerpt_verdict = "passed"
    else:
        excerpt_verdict = "unverifiable"
    results.append({
        "excerpt_id": e["id"],
        "label": "hallucinated" if e["hallucinated"] else "clean",
        "label_types": e["types"],
        "excerpt_verdict": excerpt_verdict,
        "citations": cit_records,
    })
    if (idx + 1) % 10 == 0:
        print(f"progress {idx+1}/{len(selected)} fetches={fetch_count} rate_limited={rate_limited}", flush=True)
    if rate_limited:
        # still record remaining selected excerpts as unverifiable without lookups
        for e2 in selected[idx+1:]:
            results.append({
                "excerpt_id": e2["id"],
                "label": "hallucinated" if e2["hallucinated"] else "clean",
                "label_types": e2["types"],
                "excerpt_verdict": "unverifiable",
                "citations": [{"raw": raw, "core": f"{c[0]} {c[1]} {c[2]}", "volume": c[0],
                               "reporter": c[1], "page": c[2], "lookup": "unverifiable",
                               "evidence": "not attempted: run stopped by HTTP 429",
                               "label_types": sorted(e2["labels"].get(c, []))}
                              for c, raw in e2["cores"].items()],
            })
        break

with open(OUT, "w") as f:
    for r in results:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
print(f"DONE excerpts={len(results)} fetches={fetch_count} rate_limited={rate_limited}", flush=True)
print(f"results -> {OUT}", flush=True)
