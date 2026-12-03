---
name: data-provenance
description: Trace a dataset's licence and provenance to its origin before downloading, adding or sharing it — every licence statement, every upstream source (Freesound, YouTube, AudioSet, DCASE, generated audio, ...), content and access terms — and record an ALLOW / DOWNLOAD_ONLY / EXCLUDE / UNCLEAR verdict in a provenance sheet. Use whenever a task downloads, adds, mirrors, shares or audits a dataset or its attribution, or when the download hook blocks a command.
---

# Dataset provenance check

1. Read `PROMPT.md` in this directory and follow it step by step.
2. Evidence: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/provenance_check.py collect <URL or DOI> --dir provenance`
   (one sheet per record; several URLs at once are fine).
3. Open every page the sheet points to that matters (LICENSE, README, card, data article,
   each upstream source) and trace each upstream mention to its origin. List every page
   opened. Never fill a gap from memory.
4. Propose the verdict to the person in charge with the evidence. Record it with
   `provenance_check.py verdict ... --by <that person>` only after they decide; record
   UNCLEAR yourself when you could not establish something.
5. Download only what `provenance_check.py covers <URL>` accepts (ALLOW or DOWNLOAD_ONLY);
   put into training or release lists only what `covers --for train` accepts (ALLOW). The PreToolUse hook of this
   plugin blocks other data downloads; do not route around it (other tools, renamed commands,
   scripts that hide the URL). Batch download scripts call `covers` themselves.

Large audits: one subagent per batch of about five datasets, each given PROMPT.md and the
sheets of its batch, returning the table of step 7.
