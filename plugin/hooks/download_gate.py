#!/usr/bin/env python3
"""Claude Code PreToolUse hook: block a data download that no ALLOW or DOWNLOAD_ONLY sheet covers.

Reads the hook input (JSON) on stdin. For a Bash command that downloads (wget, curl -o/-O,
aria2c, gdown, zenodo_get, hf/huggingface-cli download --repo-type dataset, git clone, gsutil
or aws s3 cp, rclone copy, kaggle datasets download, load_dataset/snapshot_download/
hf_hub_download/urlretrieve in inline Python), it collects the targets: data URLs (dataset
hosts, or paths ending in an archive or audio extension) and dataset ids. Every target must be
covered by sheets with verdict ALLOW or DOWNLOAD_ONLY (see provenance_check.py covers); otherwise the hook exits
2 and tells the agent how to run the check. Other commands pass untouched.

Sheets are looked up in $DATA_PROVENANCE_DIRS, <cwd>/provenance and ~/.data-provenance.
"""

import json
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from provenance_check import coverage, is_data_url, load_sheets, sheet_dirs  # noqa: E402

URL = re.compile(r"""https?://[^\s'"\\<>`)]+""")
VERB = re.compile(
    r"\b(wget|aria2c|axel|gdown|zenodo_get|snapshot_download|hf_hub_download|load_dataset|"
    r"urlretrieve|git\s+clone|git\s+lfs\s+(pull|fetch)|gsutil\s+(-m\s+)?(cp|rsync)|"
    r"aws\s+s3\s+(cp|sync)|rclone\s+(copy|sync)|kaggle\s+datasets\s+download|"
    r"(huggingface-cli|hf)\s+download)\b"
)
CURL_SAVES = re.compile(r"\bcurl\b[^|;&]*\s(-\w*[oO]\w*|--output|--remote-name)\b|\bcurl\b[^;&]*\|\s*(tar|unzip|bsdtar)\b")
HF_CLI = re.compile(r"\b(?:huggingface-cli|hf)\s+download\s+([^\s]+)([^|;&]*)")
HF_PY = re.compile(r"""(load_dataset|snapshot_download|hf_hub_download)\(\s*(?:repo_id\s*=\s*)?['"]([^'"]+)['"]([^)]*)""")
ZENODO_GET = re.compile(r"\bzenodo_get\s+(?:-\w+\s+)*([0-9.a-z/]+)")
HINT = (
    "Data downloads need a provenance sheet with verdict ALLOW or DOWNLOAD_ONLY first.\n"
    "1. python3 {script} collect <record URL or DOI> --dir provenance\n"
    "2. Follow {prompt}: trace each licence and upstream source to its origin, then\n"
    "   python3 {script} verdict provenance/<name>.json ALLOW|DOWNLOAD_ONLY|EXCLUDE|UNCLEAR --reason ... --by <person>\n"
    "   (--by is the person who decided; an agent never names a person who did not approve it)\n"
    "3. Run the download again. EXCLUDE or UNCLEAR stays blocked: ask the person in charge."
)


def targets(cmd):
    """Data URLs and dataset keys a download command fetches; [] when it does not download."""
    if not (VERB.search(cmd) or CURL_SAVES.search(cmd)):
        return []
    out = [u.rstrip(".,;") for u in URL.findall(cmd) if is_data_url(u)]
    for m in HF_CLI.finditer(cmd):
        if "dataset" in m.group(2):
            out.append(f"hf:{m.group(1).lower()}")
    for m in HF_PY.finditer(cmd):
        if m.group(1) == "load_dataset" or "dataset" in m.group(3):
            if "/" in m.group(2) and not m.group(2).startswith(("/", ".")):
                out.append(f"hf:{m.group(2).lower()}")
    for m in ZENODO_GET.finditer(cmd):
        rid = re.sub(r".*zenodo\.", "", m.group(1))
        if rid.isdigit():
            out.append(f"zenodo:{rid}")
    # git clone of a dataset repo
    for m in re.finditer(r"git\s+clone\s+(?:-\S+\s+)*(\S+)", cmd):
        if "huggingface.co/datasets/" in m.group(1):
            out.append(m.group(1))
    return list(dict.fromkeys(out))


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if data.get("tool_name") != "Bash":
        return 0
    cmd = (data.get("tool_input") or {}).get("command", "")
    found = targets(cmd)
    if not found:
        return 0
    sheets = load_sheets(sheet_dirs(cwd=data.get("cwd")))
    bad = [msg for ok, msg in (coverage(t, sheets) for t in found) if not ok]
    if not bad:
        return 0
    root = Path(__file__).resolve().parent.parent
    print("BLOCKED by data-provenance-check:\n  " + "\n  ".join(bad) + "\n" + HINT.format(
        script=root / "scripts" / "provenance_check.py",
        prompt=root / "skills" / "data-provenance" / "PROMPT.md"), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
