---
license: cc-by-4.0
language:
- en
pretty_name: "Compact Index — U.S. Interstate Health-Profession Licensure Compacts"
size_categories:
- n<1K
tags:
- licensure
- interstate-compacts
- health-workforce
- united-states
- open-data
configs:
- config_name: default
  data_files:
  - split: compact_states
    path: compact-states.csv
  - split: endorsements
    path: endorsements.csv
---

# Compact Index — U.S. Interstate Health-Profession Licensure Compacts

Official-source reference data for six U.S. health-profession licensure compacts across the 50 states and the District of Columbia, plus verified state licensing board records for California, New York, Florida, Illinois, Massachusetts and Texas, including the Texas LPC record that states Texas does not offer licensure by endorsement for LPCs.

## Dataset contents

- `compact-states.csv` and `compact-states.jsonl`: 306 state-by-compact records (six compacts x 51 jurisdictions), each with status, dates, fees where published, a plain-English note, official source URL and exact official excerpt.
- `endorsements.csv` and `endorsements.json`: 26 verified state board licensing records for California (6), New York (6), Florida (3), Illinois (4), Massachusetts (6) and Texas (1). Twenty-five are endorsement or single-state application routes; the Texas LPC counseling record is an independent application with no endorsement route.
- `compacts.json`: six compact profiles with official commission sources, requirements, fees and territory reconciliation.
- `datapackage.json`: dataset descriptor with license, resource list and field schema.

## Status vocabulary

Every compact-state record uses exactly one of four statuses:

- `active`: the compact is in force and the state issues or accepts compact authority.
- `implementing`: the legislature has enacted the compact, but the state is not yet issuing or accepting compact authority.
- `pending_legislation`: a compact bill is pending and the state is not yet a member.
- `not_member`: the state is not participating in the compact.

Counts outside the 50 states and the District of Columbia (for example Guam, the U.S. Virgin Islands and the Northern Mariana Islands) are reconciled in the compact profile notes so each matrix total matches the official commission count.

## Data discipline

- Official commission and state licensing board sources only.
- Enacted legislation is never relabeled as active.
- Unpublished dates or fees are left null and labeled "Not published" rather than estimated.
- Public exports contain publication-ready fields only; working archive fields are excluded.
- Dataset currency: December 15, 2026 (version 0.1.0).

## License and attribution

Compact Index's original compilation (record structure, status classification, notes, summaries and documentation) is licensed under Creative Commons Attribution 4.0 International (CC BY 4.0). You may share and adapt that original compilation with appropriate credit. See `LICENSE-CC-BY-4.0.txt` and https://creativecommons.org/licenses/by/4.0/.

Third-party official excerpts, official documents, and commission or state board names and marks remain the property of their respective official commissions or state agencies and are not licensed under Compact Index's CC BY 4.0 license. When reusing official excerpts, keep the original official source attribution and follow that agency's terms of use.

## Citation

Compact Index. (2026). Compact Index open dataset: U.S. interstate health-profession licensure compacts (v0.1.0) [Data set]. https://compactindex.com/dataset/

Machine-readable citation metadata is provided in `CITATION.cff`. This dataset is an independent reference and is not affiliated with any compact commission or state licensing board. Always confirm final licensure decisions with the official state board or compact commission.
