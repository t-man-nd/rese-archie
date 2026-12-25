# Stage 7: Finalize and look back

Goal: files ready to submit, and a short record of how the paper was made.

## Export

1. `RP status` must show no changed files.
2. `RP export --to md`, `docx`, `tex` or `pdf`. All but `md` need pandoc; `pdf` also needs a LaTeX engine. For the venue's citation style, add `--csl <file.csl>`; for its Word template, add `--reference-doc <file.docx>`.
3. Open the result and look at it: tables, figure placement, accents and non-Latin names, equations, and the reference list.
4. For a venue's LaTeX class, move the exported `.tex` body into the template. Change layout only.

## Submission details & AI disclosure

Check against the venue's current author guidelines (read on their site, not from memory): length, anonymity, ethics/IRB statement, data and code availability, funding, conflicts of interest, author contributions (CRediT), and disclosure of AI use.

Draft the AI disclosure statement directly from `state.json` (`RP log`) and `audit.md`, stating which stages used AI assistance, which tools/models ran, and how the author verified results and citations. Note venue-specific disclosure rules (e.g., NeurIPS/ICLR checklist, Nature/Science methods disclosure, ICMJE/medical journal acknowledgment). The user confirms every statement about people, money, ethics, and approval.

## Process record (`process.md`, one page)

`RP log` prints all gates, searches, imports, reopenings and notes, so there is no need to reread old sessions. Write:

- key decisions, who made them and why
- 7-mode failure audit summary from `audit.md` (including any `OVERRIDDEN` items and why)
- where work had to be redone, and which earlier check would have caught it
- what the AI did, what the user did, and where the AI was wrong
- up to three changes for next time

Base it on the log, `audit.md`, and the user's own recollection. Do not grade the user.

## Gate 7

Give the user the file list, the items they must still do by hand, the AI disclosure draft, and the process record.
