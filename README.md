# data-provenance-check

Check where a dataset really comes from, and under which licence, **before** you download it.

Licences of research datasets are often wrong one level down: a CC BY record built from
Freesound clips that are partly CC BY-NC, a Zenodo licence that differs from the data
article, an "MIT" tag on a Hugging Face card with no LICENSE file, a re-recording of
copyrighted music. This repository makes the check a routine step:

- `plugin/scripts/provenance_check.py`: collects the evidence of a record (Zenodo, figshare,
  Mendeley Data, Hugging Face datasets, Internet Archive, GitHub, or a DOI) into a
  provenance sheet: every licence statement and where it was found, conflicts, upstream
  sources to trace, speech/music/broadcast mentions, access terms. Metadata and small text
  files only; no data is downloaded. Standard library only.
- `plugin/skills/data-provenance/PROMPT.md`: the procedure that turns a sheet into a
  verdict (ALLOW / DOWNLOAD_ONLY / EXCLUDE / UNCLEAR) by tracing each upstream source to its origin. Written
  for an AI agent, readable by people.
- `plugin/hooks/download_gate.py`: a Claude Code hook that blocks data downloads (wget,
  curl -o, aria2c, `hf download --repo-type dataset`, `load_dataset`, zenodo_get, gsutil,
  aws s3, ...) that no sheet with verdict ALLOW or DOWNLOAD_ONLY covers.

## Install in Claude Code

```
/plugin marketplace add wavlab-speech/data-provenance-check
/plugin install data-provenance@data-provenance-check
```

The plugin adds the `data-provenance` skill and the download hook. From then on, a data
download in Claude Code stops with instructions until the dataset has an ALLOW sheet.

## Use without Claude Code

```
python3 plugin/scripts/provenance_check.py collect https://zenodo.org/records/3956503 --dir provenance
# read provenance/<name>.md, follow PROMPT.md, then
python3 plugin/scripts/provenance_check.py verdict provenance/<name>.json ALLOW \
    --reason "CC BY 4.0 in record; authors' own recordings" --by "Your Name"
python3 plugin/scripts/provenance_check.py covers https://zenodo.org/records/3956503/files/x.zip
```

DOWNLOAD_ONLY is for data that may be kept but not trained on (NC/SA kept for research, or an
unresolved licence). `covers` exits 0 only when every URL is covered by an ALLOW or
DOWNLOAD_ONLY sheet (`covers --for train`: ALLOW only, for building training lists); call it at the top of a
batch download script so the rule holds on clusters too, where no hook runs.

Before publishing a corpus built from the data, record whether each source may be
republished (`redistribution` subcommand, PROMPT.md 6b); `covers --for release` checks it.

Sheets are searched in `--dir`, `$DATA_PROVENANCE_DIRS` (colon-separated), `./provenance`
and `~/.data-provenance`. Keep them in the project (e.g. next to the download script) so
others can see why a dataset was accepted.

## What it does not do

It does not decide. The script finds statements and flags; the verdict is a person's
decision, recorded with `--by`. It does not read licences of individual files inside
archives, and its classification of a statement is a regular expression: read the
statements yourself. It is not legal advice.

## Tests

```
python3 -m pytest tests
```

The tests run offline.

## Licence

Apache-2.0.
