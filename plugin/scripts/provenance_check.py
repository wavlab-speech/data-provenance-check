#!/usr/bin/env python3
"""Licence and provenance evidence sheets for datasets, and the check that a download is covered.

    provenance_check.py collect <url or DOI>... [--dir provenance] [--name NAME]
    provenance_check.py verdict <sheet.json> ALLOW|EXCLUDE|UNCLEAR --reason TEXT --by NAME
        [--traced TEXT ...] [--page URL ...] [--key KEY ...]
    provenance_check.py covers <url or key>... [--dir DIR ...]

collect reads the record of each dataset (Zenodo, figshare, Mendeley Data, Hugging Face
datasets, Internet Archive, GitHub; a DOI is resolved first): its metadata and the small text
files in it (README, LICENSE, COPYING, NOTICE, *.md, *.txt, at most 1 MB each), never the data
itself. It writes <dir>/<name>.json and <name>.md with every licence statement and where it was
found, the class of each statement, conflicts, upstream mentions (other datasets, platforms or
generators the data may come from), content mentions (speech, music, broadcast), access terms,
the related identifiers the record declares, the record keys and the file URLs. The verdict is
left empty: PROMPT.md says how to trace each upstream mention to its origin and decide.

redistribution records whether the data may be republished (cut, resampled or mixed) in a
public corpus: YES, YES_WITH_CONDITIONS (attribution files, notices, files to leave out), NO
or UNCLEAR. covers --for release needs ALLOW and YES or YES_WITH_CONDITIONS.

verdict records the decision in a sheet. --by names the person who made or approved it.
DOWNLOAD_ONLY means the data may be fetched and kept with its licence manifest (to filter
later, or for research use) but must never enter training or release lists.

covers exits 0 when every given URL or key is covered by sheets whose verdict the purpose
accepts (--for download, the default: ALLOW or DOWNLOAD_ONLY; --for train: ALLOW only), and 1
otherwise, printing why for each one. Download scripts call it before fetching; the Claude Code
hook in this repository calls the same function. Sheets are searched in --dir (repeatable), then
in $DATA_PROVENANCE_DIRS (colon-separated), ./provenance and ~/.data-provenance.

Only the standard library is used.
"""

import argparse
import datetime
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

UA = {"User-Agent": "data-provenance-check/0.1"}
TEXT_FILE = re.compile(
    r"(^|/)(readme|licen[cs]e|copying|notice|terms|attribution)[^/]*$|\.(md|txt)$", re.I
)
MAX_TEXT = 1_000_000
VERDICTS = ("ALLOW", "DOWNLOAD_ONLY", "EXCLUDE", "UNCLEAR")
# Verdicts that let a download through, per purpose. DOWNLOAD_ONLY: may be fetched and kept
# (with its per-file licence manifest) but never enters training or release lists.
ACCEPTED = {
    "download": {"ALLOW", "DOWNLOAD_ONLY"},
    "train": {"ALLOW"},
    "release": {"ALLOW"},
}
# Redistribution answers: may the data (cut, resampled, mixed) be republished in a public corpus?
REDISTRIBUTION = ("YES", "YES_WITH_CONDITIONS", "NO", "UNCLEAR")
REDISTRIBUTABLE = {"YES", "YES_WITH_CONDITIONS"}
MD_ITEMS = 40  # entries per list in the .md; the .json keeps all

# Licence classes, most restrictive first: the first pattern that matches a statement decides.
CLASSES = [
    (
        "restricted",
        r"research (use |purposes )?only|academic (use |purposes )?only|non[- ]?redistribut|"
        r"not (be )?redistribut|do not redistribute|end user licen[cs]e|\beula\b|"
        r"proprietary|all rights reserved|linguistic data consortium",
    ),
    ("NC", r"non[- ]?commercial|\bby-nc\b|cc-by-nc|\bnc\b"),
    ("ND", r"no[- ]?deriv|\bby-nd\b|cc-by-nd|\bnd\b"),
    ("SA", r"share[- ]?alike|\bby-sa\b|cc-by-sa|\bodbl\b|\bsa\b"),
    ("copyleft", r"\bgpl|\blgpl|\bagpl|gnu general public"),
    (
        "permissive",
        r"\bcc0\b|cc-zero|creative commons zero|public domain|\bpdm\b|"
        r"cc[- ]by\b|cc-by-\d|creative commons attribution|\bmit\b|apache|\bbsd\b|"
        r"odc-by|cdla-permissive|unlicense|isc licen",
    ),
]
LICENCE_WORDS = re.compile(
    r"licen[cs]|copyright|rights|terms of|permission|creative commons|public domain|"
    r"redistribut|commercial|\bcc[- ]?(by|0)\b|\bgpl|apache licen|\bmit licen",
    re.I,
)
UPSTREAM = re.compile(
    r"freesound|audioset|youtube|\btau\b|\btut\b|dcase|esc-?50|urbansound|librispeech|"
    r"librivox|common ?voice|voxceleb|musan|\bfma\b|jamendo|epidemic sound|bbc sound|"
    r"sound ?ideas|soundsnap|xeno-?canto|macaulay|inaturalist|wikimedia|internet archive|"
    r"spotify|soundcloud|audioldm|stable audio|musicgen|text-to-audio|\btts\b|"
    r"derived from|taken from|collected from|sourced from|subset of|excerpts? (of|from)|"
    r"re-?recorded|replay|played back|playback|generated (with|by|using)|synthesi[sz]ed|"
    r"scraped|crawled|downloaded from|obtained from",
    re.I,
)
CONTENT = re.compile(
    r"speech|speak|talk|conversation|voices?\b|vocal|singing|choir|crowd|babble|people|"
    r"person|participant|television|\btv\b|radio|broadcast|music|songs?\b|announcement",
    re.I,
)
ACCESS = re.compile(
    r"gated|request access|registration|register|sign[- ]?in|log ?in|you (must )?agree|"
    r"accept (the|these)|terms of (use|service)|data use agreement|upon request|"
    r"on request|contact the",
    re.I,
)
DOC_FILE = re.compile(
    r"(^|/)(readme|licen[cs]e|copying|notice|citation|datasheet)[^/]*$|\.(md|txt|pdf|html?|cff|bib)$",
    re.I,
)
DATA_EXT = re.compile(
    r"\.(zip|tar|tgz|tbz2?|txz|gz|bz2|xz|zst|7z|rar|wav|flac|mp3|ogg|opus|m4a|aac|aiff?|"
    r"sph|h5|hdf5|npy|npz|parquet|arrow|lmdb|pt)(\?|$)",
    re.I,
)


# ---------------------------------------------------------------- record keys


def record_keys(url):
    """Normalised keys of the record a URL belongs to (empty when the host is unknown).

    The same record reached through its landing page, API or file download URL gives the
    same key, e.g. zenodo:3956503 for https://zenodo.org/records/3956503 and for
    https://zenodo.org/api/records/3956503/files/a.zip/content.
    """
    u = url.strip()
    keys = []
    m = re.match(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,}/\S+)$", u, re.I)
    if m:
        doi = m.group(1).lower()
        keys.append(f"doi:{doi}")
        z = re.match(r"10\.5281/zenodo\.(\d+)$", doi)
        if z:
            keys.append(f"zenodo:{z.group(1)}")
        f = re.match(r"10\.6084/m9\.figshare\.(\d+)", doi)
        if f:
            keys.append(f"figshare:{f.group(1)}")
        d = re.match(r"10\.17632/([a-z0-9]+)", doi)
        if d:
            keys.append(f"mendeley:{d.group(1)}")
        return keys
    pats = [
        (r"zenodo\.org/(?:api/)?records?/(\d+)", "zenodo"),
        (r"figshare\.com/(?:articles/(?:[^/]+/)*?|v2/articles/)(\d{5,})", "figshare"),
        (r"data\.mendeley\.com/(?:public-api/)?datasets/([a-z0-9]+)", "mendeley"),
        (r"huggingface\.co/(?:api/)?datasets/([^/?#]+/[^/?#]+)", "hf"),
        (r"archive\.org/(?:details|download|metadata)/([^/?#]+)", "ia"),
        (
            r"(?:github\.com|raw\.githubusercontent\.com|api\.github\.com/repos)/([^/?#]+/[^/?#]+)",
            "gh",
        ),
    ]
    for pat, name in pats:
        m = re.search(pat, u)
        if m:
            keys.append(f"{name}:{m.group(1).removesuffix('.git').lower()}")
    return keys


def is_data_url(url):
    """True when a URL is on a dataset host or names a data file (archive or audio)."""
    path = urllib.parse.urlsplit(url).path
    if DOC_FILE.search(path.removesuffix("/content")):
        return False  # documentation is read during the check itself
    return bool(
        DATA_EXT.search(path)
        or re.search(
            r"zenodo\.org/(api/)?records?/\d+/files|ndownloader\.figshare\.com|"
            r"figshare\.com/ndownloader|data\.mendeley\.com/.*(files|zip)|"
            r"huggingface\.co/datasets/|archive\.org/download/|kaggle\.com/.*download",
            url,
        )
    )


# ---------------------------------------------------------------- reading records


def http(url, as_json=True, limit=None):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(limit) if limit else r.read()
        return (
            json.loads(data) if as_json else data.decode("utf-8", "replace")
        ), r.geturl()


def strip_html(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()


def resolve(url):
    """Landing URL of a DOI (follows redirects); other URLs are returned as they are."""
    if re.match(r"^(doi:)?10\.\d{4,}/", url, re.I):
        url = "https://doi.org/" + re.sub(r"^doi:", "", url, flags=re.I)
    if "doi.org/" not in url:
        return url
    try:
        req = urllib.request.Request(url, headers=UA, method="HEAD")
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.geturl()
    except Exception:  # noqa: BLE001 - some hosts refuse HEAD
        return http(url, as_json=False, limit=1)[1]


def rec_zenodo(url):
    rid = re.search(r"records?/(\d+)", url).group(1)
    d, _ = http(f"https://zenodo.org/api/records/{rid}")
    m = d.get("metadata", {})
    lic = m.get("license") or {}
    files = [(f["key"], f["links"]["self"], f["size"]) for f in d.get("files", [])]
    return dict(
        host="zenodo",
        record=f"https://zenodo.org/records/{rid}",
        doi=d.get("doi", ""),
        title=m.get("title", ""),
        creators=[c.get("name", "") for c in m.get("creators", [])],
        date=m.get("publication_date", ""),
        description=strip_html(m.get("description")),
        licences=[("record licence field", lic.get("id", "") or json.dumps(lic))],
        access=m.get("access_right", ""),
        related=[
            f"{r.get('relation')}: {r.get('identifier')}"
            for r in m.get("related_identifiers", [])
        ],
        files=files,
    )


def rec_figshare(url):
    aid = re.search(r"(\d{5,})", url.split("figshare")[-1]).group(1)
    d, _ = http(f"https://api.figshare.com/v2/articles/{aid}")
    files = [(f["name"], f["download_url"], f["size"]) for f in d.get("files", [])]
    return dict(
        host="figshare",
        record=d.get("url_public_html", url),
        doi=d.get("doi", ""),
        title=d.get("title", ""),
        creators=[a.get("full_name", "") for a in d.get("authors", [])],
        date=d.get("published_date", ""),
        description=strip_html(d.get("description")),
        licences=[("record licence field", (d.get("license") or {}).get("name", ""))],
        access="open" if files else "no public files",
        related=list(d.get("references", [])),
        files=files,
    )


def rec_mendeley(url):
    m = re.search(r"datasets/([a-z0-9]+)(?:/(\d+))?", url)
    ds, ver = m.group(1), m.group(2) or "1"
    base = f"https://data.mendeley.com/public-api/datasets/{ds}"
    d, _ = http(f"{base}?version={ver}")
    files = []
    try:
        for f in http(f"{base}/files?folder_id=root&version={ver}")[0]:
            c = f.get("content_details", {})
            files.append(
                (f["filename"], c.get("download_url", ""), int(c.get("size", 0)))
            )
    except Exception:  # noqa: BLE001 - the file list is optional evidence
        pass
    lic = d.get("data_licence") or {}
    return dict(
        host="mendeley",
        record=f"https://data.mendeley.com/datasets/{ds}/{ver}",
        doi=(
            (d.get("doi") or {}).get("id", "") if isinstance(d.get("doi"), dict) else ""
        ),
        title=d.get("name", ""),
        creators=[c.get("name", "") for c in d.get("contributors", [])],
        date=d.get("publish_date", ""),
        description=strip_html(d.get("description")),
        licences=[
            (
                "record licence field",
                lic.get("short_name") or lic.get("full_name") or "",
            )
        ],
        access="open",
        related=[str(x) for x in d.get("related_links", [])],
        files=files,
    )


def hf_tree(repo):
    """All files of a Hugging Face dataset repo (the tree API pages via Link: rel=next)."""
    url = f"https://huggingface.co/api/datasets/{repo}/tree/main?recursive=true"
    out = []
    while url:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=60) as r:
            out += [x for x in json.loads(r.read()) if x.get("type") == "file"]
            m = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get("Link", ""))
            url = m.group(1) if m else None
    return out


def rec_hf(url):
    repo = re.search(r"huggingface\.co/datasets/([^/?#]+/[^/?#]+)", url).group(1)
    d, _ = http(f"https://huggingface.co/api/datasets/{repo}")
    card = d.get("cardData") or {}
    base = f"https://huggingface.co/datasets/{repo}/resolve/main/"
    files = [
        (f["path"], base + urllib.parse.quote(f["path"]), f.get("size", 0))
        for f in hf_tree(repo)
    ]
    return dict(
        host="huggingface",
        record=f"https://huggingface.co/datasets/{repo}",
        doi="",
        title=repo,
        creators=[d.get("author", "")],
        date=d.get("lastModified", ""),
        description=str(card.get("pretty_name", "")),
        licences=[("dataset card metadata", str(card.get("license", "")))],
        access=f"gated: {d.get('gated')}" if d.get("gated") else "open",
        related=[str(x) for x in card.get("source_datasets", []) or []],
        files=files,
    )


def rec_archive(url):
    item = re.search(
        r"archive\.org/(?:details|download|metadata)/([^/?#]+)", url
    ).group(1)
    d, _ = http(f"https://archive.org/metadata/{item}")
    m = d.get("metadata", {})
    files = [
        (
            f["name"],
            f"https://archive.org/download/{item}/{urllib.parse.quote(f['name'])}",
            int(f.get("size", 0) or 0),
        )
        for f in d.get("files", [])
    ]
    return dict(
        host="archive.org",
        record=f"https://archive.org/details/{item}",
        doi="",
        title=str(m.get("title", "")),
        creators=[str(m.get("creator", ""))],
        date=str(m.get("date", "")),
        description=strip_html(str(m.get("description", ""))),
        licences=[
            ("licenseurl field", str(m.get("licenseurl", ""))),
            ("rights field", str(m.get("rights", ""))),
        ],
        access="open",
        related=[],
        files=files,
    )


def rec_github(url):
    repo = (
        re.search(r"github\.com/([^/?#]+/[^/?#]+)", url).group(1).removesuffix(".git")
    )
    d, _ = http(f"https://api.github.com/repos/{repo}")
    lic = (d.get("license") or {}).get("spdx_id", "")
    branch = d.get("default_branch", "main")
    files = [
        (n, f"https://raw.githubusercontent.com/{repo}/{branch}/{n}", 0)
        for n in ("README.md", "README", "LICENSE", "LICENSE.md", "LICENCE", "COPYING")
    ]
    return dict(
        host="github",
        record=f"https://github.com/{repo}",
        doi="",
        title=repo,
        creators=[(d.get("owner") or {}).get("login", "")],
        date=d.get("pushed_at", ""),
        description=d.get("description") or "",
        licences=[("repository licence (GitHub)", lic)],
        access="open",
        related=[],
        files=files,
    )


READERS = [
    ("zenodo.org", rec_zenodo),
    ("figshare", rec_figshare),
    ("data.mendeley.com", rec_mendeley),
    ("huggingface.co/datasets", rec_hf),
    ("archive.org/", rec_archive),
    ("github.com", rec_github),
]


def read_record(url):
    landing = resolve(url)
    for host, reader in READERS:
        if host in landing:
            rec = reader(landing)
            rec["input"] = url
            return rec
    raise ValueError(
        f"no reader for {landing}; write the sheet by hand (see PROMPT.md, 'Hosts without a reader')"
    )


def read_texts(rec):
    """{file name: text} of the record's small text files; files that cannot be read are skipped."""
    out = {}
    for name, url, size in rec["files"]:
        if TEXT_FILE.search(name) and (size or 0) <= MAX_TEXT:
            try:
                out[name] = http(url, as_json=False, limit=MAX_TEXT)[0]
            except (
                Exception
            ):  # noqa: BLE001 - e.g. a README name the repo does not have
                continue
    return out


# ---------------------------------------------------------------- analysis


def classify(text):
    """Licence class of one statement: the most restrictive class whose pattern matches."""
    t = (text or "").lower()
    for name, pat in CLASSES:
        if re.search(pat, t):
            return name
    return "unknown"


def sentences(text, pattern):
    """Sentences or lines of text that match pattern, at most 300 characters each, deduplicated."""
    out = []
    for s in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        s = s.strip(" \t#*-|")
        if s and pattern.search(s) and s[:300] not in out:
            out.append(s[:300])
    return out


def analyse(rec, texts):
    """Evidence sheet (a dict) of one record and the text files read from it."""
    statements = [
        (where, s) for where, s in rec["licences"] if s and s not in ("{}", "None")
    ]
    for s in sentences(rec["description"], LICENCE_WORDS):
        statements.append(("record description", s))
    for name, text in texts.items():
        found = sentences(text, LICENCE_WORDS)
        if re.search(r"licen[cs]e|copying|notice", name, re.I):
            first = next((x.strip() for x in text.splitlines() if x.strip()), "")
            if first and first[:300] not in found:
                found.insert(0, first[:300])
        for s in found:
            statements.append((f"file {name}", s))
    lic = [dict(where=w, text=s, cls=classify(s)) for w, s in statements]
    decided = sorted({x["cls"] for x in lic if x["cls"] != "unknown"})
    corpus = "\n".join([rec["description"], *texts.values()])
    keys = record_keys(rec["record"]) + record_keys(rec["input"])
    if rec.get("doi"):
        keys += record_keys(rec["doi"])
    return dict(
        checked=datetime.date.today().isoformat(),
        input=rec["input"],
        host=rec["host"],
        record=rec["record"],
        doi=rec.get("doi", ""),
        title=rec["title"],
        creators=rec["creators"],
        date=rec["date"],
        access=rec["access"],
        licence_statements=lic,
        licence_classes=decided or ["unknown"],
        conflict=len(decided) > 1,
        no_licence=not decided,
        upstream_mentions=sentences(corpus, UPSTREAM),
        content_mentions=sentences(corpus, CONTENT),
        access_mentions=sentences(corpus, ACCESS),
        related_identifiers=rec["related"],
        text_files_read=sorted(texts),
        keys=sorted(set(keys)),
        file_urls=[u for _, u, _ in rec["files"] if u],
        verdict="",
        verdict_reason="",
        decided_by="",
        redistribution="",
        redistribution_reason="",
        redistribution_conditions=[],
        redistribution_by="",
        traced_upstream=[],
        pages_opened=[rec["record"]],
    )


def flags(sheet):
    out = []
    if sheet["conflict"]:
        out.append("CONFLICT between licence statements")
    if sheet["no_licence"]:
        out.append("NO LICENCE FOUND")
    other = sorted(set(sheet["licence_classes"]) - {"permissive", "unknown"})
    if other:
        out.append("restrictive class: " + ", ".join(other))
    if sheet["upstream_mentions"]:
        out.append(f"{len(sheet['upstream_mentions'])} upstream mention(s) to trace")
    if sheet["access_mentions"] or str(sheet["access"]).startswith("gated"):
        out.append("access terms to read")
    return out


def markdown(sheet):
    lines = [
        f"# {sheet['title']}",
        "",
        f"- record: {sheet['record']} ({sheet['host']}), checked {sheet['checked']}",
        f"- creators: {', '.join(sheet['creators'])}; date {sheet['date']}; access: {sheet['access']}",
        f"- keys: {', '.join(sheet['keys'])}; {len(sheet['file_urls'])} file(s)",
        f"- flags: {'; '.join(flags(sheet)) or 'none'}",
        "",
        "## Licence statements",
        "",
    ]
    lines += [
        f"- [{x['cls']}] {x['where']}: {x['text']}" for x in sheet["licence_statements"]
    ] or ["- none"]
    for key, head in (
        ("upstream_mentions", "Upstream mentions (trace each one)"),
        ("content_mentions", "Content mentions"),
        ("access_mentions", "Access mentions"),
        ("related_identifiers", "Related identifiers"),
    ):
        items = sheet[key]
        more = (
            [f"- ... {len(items) - MD_ITEMS} more in the .json"]
            if len(items) > MD_ITEMS
            else []
        )
        lines += ["", f"## {head}", ""] + (
            [f"- {s}" for s in items[:MD_ITEMS]] + more or ["- none"]
        )
    lines += [
        "",
        "## Verdict",
        "",
        f"- verdict: {sheet['verdict'] or '(not decided)'}",
        f"- decided by: {sheet['decided_by']}",
        f"- redistribution: {sheet.get('redistribution') or '(not decided)'}"
        f" ({sheet.get('redistribution_by', '')}) {sheet.get('redistribution_reason', '')}",
        *[f"  - condition: {c}" for c in sheet.get("redistribution_conditions", [])],
        f"- reason: {sheet['verdict_reason']}",
        "- traced upstream:",
        *[f"  - {t}" for t in sheet["traced_upstream"]],
        "- pages opened:",
        *[f"  - {p}" for p in sheet["pages_opened"]],
    ]
    return "\n".join(lines) + "\n"


def write_sheet(path_json, sheet):
    path_json.write_text(json.dumps(sheet, indent=1, ensure_ascii=False) + "\n")
    path_json.with_suffix(".md").write_text(markdown(sheet))


# ---------------------------------------------------------------- coverage


def sheet_dirs(extra=(), cwd=None):
    dirs = [Path(d) for d in extra]
    dirs += [
        Path(d) for d in os.environ.get("DATA_PROVENANCE_DIRS", "").split(":") if d
    ]
    dirs += [Path(cwd or ".") / "provenance", Path.home() / ".data-provenance"]
    return [d for d in dirs if d.is_dir()]


def load_sheets(dirs):
    out = []
    for d in dirs:
        for p in sorted(d.glob("*.json")):
            try:
                s = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(s, dict) and ("keys" in s or "file_urls" in s):
                s["_path"] = str(p)
                out.append(s)
    return out


def match(target, sheet):
    """True when a sheet is about the URL or key target."""
    if target in sheet.get("file_urls", []):
        return True
    keys = set(sheet.get("keys", []))
    tkeys = set(record_keys(target)) | (
        {target.lower()} if re.match(r"^\w+:[^/]", target) else set()
    )
    if keys & tkeys:
        return True
    return any(k.startswith("prefix:") and target.startswith(k[7:]) for k in keys)


def coverage(target, sheets, purpose="download"):
    """(ok, message) for one URL or key and a purpose ("download" or "train").

    ok only when a sheet is about the target and every such sheet has a verdict that the
    purpose accepts: ALLOW or DOWNLOAD_ONLY to download, ALLOW alone to train.
    """
    hits = [s for s in sheets if match(target, s)]
    if not hits:
        return False, f"{target}: no provenance sheet"
    bad = [s for s in hits if s.get("verdict") not in ACCEPTED[purpose]]
    if purpose == "release" and not bad:
        bad = [s for s in hits if s.get("redistribution") not in REDISTRIBUTABLE]
        if bad:
            s = bad[0]
            r = s.get("redistribution") or "redistribution not decided"
            return False, f"{target}: {r} in {s['_path']} ({s.get('redistribution_reason', '')[:120]})"
    if bad:
        s = bad[0]
        v = s.get("verdict") or "no verdict yet"
        return (
            False,
            f"{target}: {v} in {s['_path']} ({s.get('verdict_reason', '')[:120]})",
        )
    return True, f"{target}: {hits[0]['verdict']} in {hits[0]['_path']}"


# ---------------------------------------------------------------- CLI


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_")[:80] or "record"


def cmd_collect(a):
    a.dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    for url in a.urls:
        try:
            rec = read_record(url)
            sheet = analyse(rec, read_texts(rec))
        except Exception as e:  # noqa: BLE001 - reported per record
            print(f"FAILED {url}: {type(e).__name__}: {e}", file=sys.stderr)
            failed += 1
            continue
        name = a.name if a.name and len(a.urls) == 1 else safe_name(sheet["title"])
        path = a.dir / f"{name}.json"
        if path.exists():
            old = json.loads(path.read_text())
            for k in ("verdict", "verdict_reason", "decided_by", "traced_upstream"):
                sheet[k] = old.get(k, sheet[k])
            sheet["pages_opened"] = sorted(
                set(old.get("pages_opened", [])) | set(sheet["pages_opened"])
            )
        write_sheet(path, sheet)
        print(f"{path.with_suffix('.md')}: {'; '.join(flags(sheet)) or 'no flags'}")
    return 1 if failed else 0


def cmd_verdict(a):
    sheet = json.loads(a.sheet.read_text())
    if not a.reason.strip() or not a.by.strip():
        sys.exit("verdict needs --reason and --by")
    if (
        a.verdict == "ALLOW"
        and (sheet.get("conflict") or sheet.get("no_licence"))
        and not a.traced
    ):
        sys.exit(
            "ALLOW on a sheet with a conflict or no licence needs --traced saying how it was resolved"
        )
    sheet.update(verdict=a.verdict, verdict_reason=a.reason, decided_by=a.by)
    sheet["traced_upstream"] = sheet.get("traced_upstream", []) + a.traced
    sheet["pages_opened"] = sorted(set(sheet.get("pages_opened", [])) | set(a.page))
    sheet["keys"] = sorted(set(sheet.get("keys", [])) | set(a.key))
    write_sheet(a.sheet, sheet)
    print(f"{a.sheet}: {a.verdict}")
    return 0


def cmd_redistribution(a):
    sheet = json.loads(a.sheet.read_text())
    if not a.reason.strip() or not a.by.strip():
        sys.exit("redistribution needs --reason and --by")
    if a.answer == "YES_WITH_CONDITIONS" and not a.condition:
        sys.exit("YES_WITH_CONDITIONS needs at least one --condition")
    sheet.update(
        redistribution=a.answer,
        redistribution_reason=a.reason,
        redistribution_conditions=a.condition,
        redistribution_by=a.by,
    )
    sheet["pages_opened"] = sorted(set(sheet.get("pages_opened", [])) | set(a.page))
    write_sheet(a.sheet, sheet)
    print(f"{a.sheet}: redistribution {a.answer}")
    return 0


def cmd_covers(a):
    sheets = load_sheets(sheet_dirs(a.dir))
    ok = True
    for t in a.targets:
        good, msg = coverage(t, sheets, a.purpose)
        ok &= good
        print(("ok   " if good else "NO   ") + msg)
    return 0 if ok else 1


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="write evidence sheets for records")
    c.add_argument("urls", nargs="+")
    c.add_argument("--dir", type=Path, default=Path("provenance"))
    c.add_argument("--name", help="file name of the sheet (one URL only)")
    v = sub.add_parser("verdict", help="record the decision in a sheet")
    v.add_argument("sheet", type=Path)
    v.add_argument("verdict", choices=VERDICTS)
    v.add_argument("--reason", required=True)
    v.add_argument(
        "--by", required=True, help="person who made or approved the decision"
    )
    v.add_argument(
        "--traced", action="append", default=[], help="one traced upstream step"
    )
    v.add_argument("--page", action="append", default=[], help="a page opened")
    v.add_argument(
        "--key",
        action="append",
        default=[],
        help="extra key, e.g. prefix:https://host/path/",
    )
    r = sub.add_parser("redistribution", help="record whether the data may be republished")
    r.add_argument("sheet", type=Path)
    r.add_argument("answer", choices=REDISTRIBUTION)
    r.add_argument("--reason", required=True)
    r.add_argument("--by", required=True, help="person who made or approved the decision")
    r.add_argument("--condition", action="append", default=[], help="one condition of reuse")
    r.add_argument("--page", action="append", default=[], help="a page opened")
    k = sub.add_parser("covers", help="exit 0 when ALLOW sheets cover every URL or key")
    k.add_argument("targets", nargs="+")
    k.add_argument(
        "--for",
        dest="purpose",
        choices=sorted(ACCEPTED),
        default="download",
        help="download: ALLOW or DOWNLOAD_ONLY; train: ALLOW; release: ALLOW and redistribution YES*",
    )
    k.add_argument("--dir", action="append", default=[])
    a = p.parse_args(argv)
    return {"collect": cmd_collect,
        "redistribution": cmd_redistribution, "verdict": cmd_verdict, "covers": cmd_covers}[
        a.cmd
    ](a)


if __name__ == "__main__":
    sys.exit(main())
