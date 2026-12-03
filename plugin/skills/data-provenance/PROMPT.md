# Dataset provenance check

Use this before downloading, adding or sharing a dataset (audio, text, images, labels,
pretrained weights trained on data). It is written for an AI agent but works the same for a
person. The goal is one question: **may we use and redistribute this data for the intended
purpose, and who must be credited?** The answer is ALLOW, DOWNLOAD_ONLY, EXCLUDE or UNCLEAR, backed by pages
you actually opened.

Never fabricate. A licence you did not read on a page you can cite does not exist. When a
page cannot be opened, say so; do not fill the gap from memory.

## 0. Decide what the policy is

Write down, before looking at the dataset, which licence classes the project accepts. A
common policy for training data that will be released with models:

- accept: public domain / CC0, CC BY, MIT, Apache-2.0, BSD, ODC-By, CDLA-Permissive;
- exclude: NC (non-commercial), ND (no derivatives), SA (share-alike) when the output is
  released under another licence, GPL for data, "research only", "academic only", custom
  terms you cannot satisfy, gated access you have not been granted, and no licence at all.

The policy is the project's decision, not the agent's. If none is given, ask.

## 1. Collect the evidence

    python3 scripts/provenance_check.py collect <record URL or DOI> --dir provenance

This writes `provenance/<name>.json` and `.md`: licence statements and where each was
found, conflicts, upstream mentions, content mentions, access terms, related identifiers.
It reads metadata and small text files only. Hosts with a reader: Zenodo, figshare, Mendeley
Data, Hugging Face datasets, Internet Archive, GitHub. For other hosts see the last section.

## 2. Identify the dataset

Make sure the record is the one meant: title, creators, version, size, file list. Several
records often share a name (a challenge's dev and eval sets, a re-upload, a mirror on Hugging
Face). Prefer the original distributor over a mirror; note the mirror if that is what you
will download.

## 3. Read the licence in every place it is stated

- the record's licence field;
- LICENSE / README / COPYING / NOTICE files in the record;
- the dataset card (Hugging Face: the YAML `license:` and the prose; they often differ);
- the paper or data article that introduces the dataset (data articles often carry a
  different licence from the repository);
- the project web page or challenge page.

Every statement goes in the sheet. **When two places disagree, the most restrictive one
applies** until the authors resolve it; record the conflict. "MIT" in card metadata with no
LICENSE file and no prose is weak evidence; say so.

Licences on labels, annotations, transcripts and metadata can differ from the audio. Check
them separately.

## 4. Trace every upstream source to its origin

For each upstream mention in the sheet, and for anything else the documentation says the data
was made from, follow the chain until you reach audio that someone recorded or created
themselves:

- "clips from Freesound" → each clip has its own licence on Freesound; the dataset's licence
  cannot grant more than the clips allow. Look for a per-file licence list.
- "from YouTube / AudioSet / TV / radio / films" → the uploader's or broadcaster's copyright
  applies; such data is EXCLUDE unless the rights holder licensed it.
- "subset of / derived from / re-recorded / replayed / mixed with X" → X's licence and
  content apply too (a re-recording of copyrighted music is still that music).
- "generated with model M" → M's output terms and M's training data may restrict use.
- "TAU / TUT / DCASE" → each DCASE task set has its own licence; many are non-commercial.
- Another dataset of the same lab → repeat steps 1-4 for it.

Write each step in `traced_upstream` as "A → B: licence, URL". Stop when a step reaches the
creators' own recordings or a licence that already excludes the data.

## 5. Check content and access

- Content: speech, singing, music, broadcast audio, identifiable people. Even with a good
  licence, these may not fit the purpose (a noise corpus must not contain intelligible
  speech; recordings of people may need consent terms). Note which parts would need
  filtering.
- Access: gated repositories, registration, "you agree to", data use agreements. Accepting
  terms is a decision for the person in charge, never for an agent.

## 6. Record the verdict

    python3 scripts/provenance_check.py verdict provenance/<name>.json ALLOW \
        --reason "CC BY 4.0 in record and LICENSE; own field recordings" \
        --traced "record → authors' own recordings (data article, sec. 2)" \
        --page https://... --by "<person who decided>"

- **ALLOW**: every statement is in an accepted class, every upstream step is traced to an
  accepted licence, conditions (filters, attribution files to ship) written in the reason.
- **EXCLUDE**: any statement or upstream step in an excluded class, or content that cannot be
  filtered out.
- **UNCLEAR**: anything you could not establish. UNCLEAR is a valid result; it goes to a
  person, it does not become ALLOW because the data is useful.
- **DOWNLOAD_ONLY**: the data may be fetched and kept, with its per-file licence manifest,
  but never enters training or release lists: NC/SA data kept for research or for filtering
  later, or UNCLEAR data a project decides to keep without resolving. Use it only when the
  project's policy says to download broadly and filter at use; obtaining the data must
  itself be allowed (no terms you have not accepted).

`--by` names the person who made or approved the decision. An agent proposes a verdict and
asks; it never puts a person's name on a decision that person did not make.

The download hook (`hooks/download_gate.py`) and `provenance_check.py covers` let a download
through when a sheet says ALLOW or DOWNLOAD_ONLY. Building a training or release list must
call `provenance_check.py covers --for train <url or key>`, which accepts ALLOW only.

## 6b. Redistribution (when the project will publish data)

A licence that allows use does not always allow republishing. Answer separately: may the
audio, cut, resampled or mixed, be republished in a public corpus, and on what conditions?

- The licence itself: CC BY / CC0 / MIT / Apache allow it (with attribution and notices);
  "research use", "do not redistribute", "available on request", "link to the original"
  do not. Read the terms page of the distributor too, not only the licence field.
- Per-file licences (Freesound, Wikimedia, per-contributor uploads): every republished file
  needs its own licence and credit, and the per-file list must be complete.
- Third-party rights inside the recording that the uploader could not license: background
  music, radio or TV, announcements, other people's recordings replayed in the room.
- People: identifiable voices or names, photos, video. Consent for collection does not
  always cover republication; look for a consent or privacy statement.
- Attribution mechanics: what exactly must be shipped (citation text, NOTICE, LICENSE copy,
  list of changes for CC BY "indicate if changes were made").

    python3 scripts/provenance_check.py redistribution provenance/<name>.json YES_WITH_CONDITIONS \
        --reason "CC BY 4.0, own recordings" --condition "ship ATTRIBUTION with authors and DOI" \
        --condition "drop files flagged for speech" --by "<person who decided>"

`covers --for release` accepts a source only when its verdict is ALLOW and redistribution
is YES or YES_WITH_CONDITIONS.

## 7. Report

For each dataset: name, record URL, verdict, one-line reason, conditions, credits needed
(authors, licence, URL), and the list of pages opened. Keep the sheets with the project
(e.g. commit `provenance/` next to the download script) so others can check the decision.

## Hosts without a reader

Write the sheet by hand: copy the fields of an existing `.json`, set `keys` to the URL
prefix the data is downloaded from (`"prefix:https://www.openslr.org/resources/12/"`), fill
`licence_statements` from the pages you read, and record the verdict with the `verdict`
command so the same checks apply.
