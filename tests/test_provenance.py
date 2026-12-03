"""Offline tests of provenance_check.py and the download hook (no network).

    python3 -m pytest tests
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "plugin"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "hooks"))

import provenance_check as pc  # noqa: E402
from download_gate import targets  # noqa: E402


def record(**kw):
    rec = dict(
        host="zenodo",
        record="https://zenodo.org/records/123",
        input="10.5281/zenodo.123",
        doi="10.5281/zenodo.123",
        title="T",
        creators=["A"],
        date="2020",
        description="Field recordings in parks.",
        licences=[("record licence field", "cc-by-4.0")],
        access="open",
        related=[],
        files=[("a.zip", "https://zenodo.org/api/records/123/files/a.zip/content", 10)],
    )
    rec.update(kw)
    return rec


def test_classify_most_restrictive_wins():
    assert pc.classify("cc-by-4.0") == "permissive"
    assert pc.classify("Creative Commons Attribution-NonCommercial 4.0") == "NC"
    assert pc.classify("CC BY-SA 4.0") == "SA"
    assert pc.classify("for research purposes only, CC BY") == "restricted"
    assert pc.classify("see the website") == "unknown"


def test_record_keys_same_record_any_url():
    k = {"zenodo:123"}
    assert k <= set(pc.record_keys("https://zenodo.org/records/123"))
    assert k <= set(
        pc.record_keys("https://zenodo.org/api/records/123/files/a.zip/content")
    )
    assert k <= set(pc.record_keys("10.5281/zenodo.123"))
    assert pc.record_keys(
        "https://huggingface.co/datasets/Org/Set/resolve/main/x.tar"
    ) == ["hf:org/set"]
    assert pc.record_keys("https://figshare.com/articles/dataset/name/5886532") == [
        "figshare:5886532"
    ]
    assert pc.record_keys("https://example.org/x") == []


def test_analyse_flags_conflict_and_upstream():
    texts = {
        "README.md": "Clips were taken from Freesound.\nLicense: CC BY-NC 4.0.\nPeople talking in the street."
    }
    s = pc.analyse(record(), texts)
    assert s["conflict"] and s["licence_classes"] == ["NC", "permissive"]
    assert any("Freesound" in x for x in s["upstream_mentions"])
    assert any("talking" in x for x in s["content_mentions"])
    assert {"zenodo:123", "doi:10.5281/zenodo.123"} <= set(s["keys"])
    assert "CONFLICT between licence statements" in pc.flags(s)


def test_no_licence_flag():
    s = pc.analyse(record(licences=[("record licence field", "")]), {})
    assert s["no_licence"] and s["licence_classes"] == ["unknown"]


def test_verdict_and_covers(tmp_path):
    s = pc.analyse(record(), {})
    path = tmp_path / "t.json"
    pc.write_sheet(path, s)
    url = "https://zenodo.org/api/records/123/files/a.zip/content"
    assert pc.main(["covers", url, "--dir", str(tmp_path)]) == 1  # no verdict yet
    assert (
        pc.main(["verdict", str(path), "ALLOW", "--reason", "CC BY", "--by", "P"]) == 0
    )
    assert pc.main(["covers", url, "zenodo:123", "--dir", str(tmp_path)]) == 0
    assert (
        pc.main(["covers", "https://zenodo.org/records/999", "--dir", str(tmp_path)])
        == 1
    )
    assert "verdict: ALLOW" in path.with_suffix(".md").read_text()
    # a second sheet on the same record that says EXCLUDE wins
    s2 = dict(s, verdict="EXCLUDE", verdict_reason="NC upstream")
    pc.write_sheet(tmp_path / "t2.json", s2)
    assert pc.main(["covers", url, "--dir", str(tmp_path)]) == 1


def test_verdict_allow_on_conflict_needs_trace(tmp_path):
    s = pc.analyse(record(), {"LICENSE": "CC BY-NC 4.0"})
    path = tmp_path / "t.json"
    pc.write_sheet(path, s)
    try:
        pc.main(["verdict", str(path), "ALLOW", "--reason", "x", "--by", "P"])
        raise AssertionError("expected exit")
    except SystemExit as e:
        assert "conflict" in str(e)


def test_prefix_key(tmp_path):
    s = pc.analyse(record(), {})
    s.update(
        keys=["prefix:https://www.openslr.org/resources/12/"],
        file_urls=[],
        verdict="ALLOW",
    )
    pc.write_sheet(tmp_path / "slr.json", s)
    assert (
        pc.main(
            [
                "covers",
                "https://www.openslr.org/resources/12/dev-clean.tar.gz",
                "--dir",
                str(tmp_path),
            ]
        )
        == 0
    )


def test_hook_targets():
    assert targets("wget https://zenodo.org/records/1/files/a.zip") == [
        "https://zenodo.org/records/1/files/a.zip"
    ]
    assert targets("curl -L -o x.tar.gz https://example.org/x.tar.gz") == [
        "https://example.org/x.tar.gz"
    ]
    assert targets("curl -s https://zenodo.org/api/records/1") == []
    assert targets("hf download Org/Set --repo-type dataset") == ["hf:org/set"]
    assert targets("hf download Org/model") == []
    assert targets(
        "python -c \"from datasets import load_dataset; load_dataset('Org/Set')\""
    ) == ["hf:org/set"]
    assert targets("zenodo_get 10.5281/zenodo.42") == ["zenodo:42"]
    assert targets("git clone https://github.com/espnet/espnet") == []
    assert targets("pip install torch") == []
    assert (
        targets("curl -L -o r.md https://zenodo.org/records/1/files/README.md/content")
        == []
    )
    assert (
        targets("curl -o d.pdf https://zenodo.org/records/1/files/datasheet.pdf") == []
    )
    assert targets("ssh host 'wget -q https://archive.org/download/item/a.flac'") == [
        "https://archive.org/download/item/a.flac"
    ]


def test_hook_blocks_and_allows(tmp_path):
    hook = ROOT / "hooks" / "download_gate.py"
    cmd = "wget https://zenodo.org/records/123/files/a.zip"

    def run(c):
        inp = json.dumps(
            {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": str(tmp_path)}
        )
        return subprocess.run(
            [sys.executable, str(hook)],
            input=inp,
            capture_output=True,
            text=True,
            env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        )

    r = run(cmd)
    assert r.returncode == 2 and "no provenance sheet" in r.stderr
    (tmp_path / "provenance").mkdir()
    s = dict(pc.analyse(record(), {}), verdict="ALLOW")
    pc.write_sheet(tmp_path / "provenance" / "t.json", s)
    assert run(cmd).returncode == 0
    assert run("ls -l").returncode == 0


def test_download_only_is_not_for_training(tmp_path):
    s = pc.analyse(record(), {})
    path = tmp_path / "t.json"
    pc.write_sheet(path, s)
    assert pc.main(["verdict", str(path), "DOWNLOAD_ONLY", "--reason", "NC kept", "--by", "P"]) == 0
    assert pc.main(["covers", "zenodo:123", "--dir", str(tmp_path)]) == 0
    assert pc.main(["covers", "zenodo:123", "--for", "train", "--dir", str(tmp_path)]) == 1


def test_release_needs_redistribution(tmp_path):
    s = pc.analyse(record(), {})
    path = tmp_path / "t.json"
    pc.write_sheet(path, s)
    pc.main(["verdict", str(path), "ALLOW", "--reason", "CC BY", "--by", "P"])
    assert pc.main(["covers", "zenodo:123", "--for", "release", "--dir", str(tmp_path)]) == 1
    try:
        pc.main(["redistribution", str(path), "YES_WITH_CONDITIONS", "--reason", "CC BY", "--by", "P"])
        raise AssertionError("expected exit")
    except SystemExit as e:
        assert "--condition" in str(e)
    pc.main(["redistribution", str(path), "YES_WITH_CONDITIONS", "--reason", "CC BY",
             "--by", "P", "--condition", "ship ATTRIBUTION"])
    assert pc.main(["covers", "zenodo:123", "--for", "release", "--dir", str(tmp_path)]) == 0
    assert "condition: ship ATTRIBUTION" in path.with_suffix(".md").read_text()
