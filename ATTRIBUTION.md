# Attribution

The sample corpus is not stored in this repository. `scripts/fetch_corpus.py`
downloads it into `data/corpus/` (git-ignored) using the manifests in
`samples/`. The ten contracts in `samples/contracts/` are original to this
project, with fictional parties.

## CUAD v1 (80 contracts)

Contract Understanding Atticus Dataset (CUAD) v1, by The Atticus Project, Inc.
https://www.atticusprojectai.org/cuad — licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Hendrycks, Burns, Chen and Ball, "CUAD: An Expert-Annotated NLP Dataset for
Legal Contract Review", 2021. https://arxiv.org/abs/2103.06268

- Used: 80 of the 510 plain-text contracts (`full_contract_txt/`) and their
  clause labels, chosen by `scripts/select_cuad.py` and listed in
  `samples/cuad_manifest.json`.
- Changes: none. Files are copied byte for byte (checked by sha256).
- The Atticus Project makes no representations about the license status of
  the underlying contracts, which are public filings on SEC EDGAR.

## Common Paper standard agreements (10 agreements)

Standard agreements by Common Paper, Inc. https://commonpaper.com/standards/ —
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Cloud Service Agreement, Mutual Non-Disclosure Agreement, Service Level
Agreement, Data Processing Agreement, Design Partner Agreement, Professional
Services Agreement, Partnership Agreement, Business Associate Agreement,
Software License Agreement, Pilot Agreement. Each is taken from its
repository at `github.com/CommonPaper/` at the commit pinned in
`samples/commonpaper_manifest.json`.

- Changes: converted from Markdown to plain text. HTML tags, bold marks,
  heading marks, link targets and indentation are removed; subsection numbers
  implied by list nesting are written out (for example "1.2"); the Mutual NDA,
  whose file starts with "Standard Terms", gets its title as a first line.
  The wording of the agreements is unchanged.
- These are modified copies, not the official Common Paper standard terms,
  and Common Paper does not endorse this project.
