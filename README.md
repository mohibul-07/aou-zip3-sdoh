# Link ZIP3 area-level SDOH measures to All of Us participants

`aou_zip3_merge.py` attaches neighborhood socioeconomic measures to All of Us participants through their 3-digit ZIP code, matching each participant to the ACS 5-year period of the year their ZIP code was recorded.
It then prints aggregate QC: coverage, per-measure summaries with a margin-of-error check, urban/rural mix, and agreement with All of Us's own `zip3_ses_map`.

Tested on the All of Us Researcher Workbench, Controlled Tier, CDR v9 (C2025Q4R6).

## What it needs

- A Controlled Tier workspace (participant ZIP3 is Controlled Tier data).
- A folder `zip3/` next to the notebook holding eight files, `zip3_2017.csv` through `zip3_2024.csv`, one per ACS 5-year period (2013-2017 through 2020-2024).
- Each file needs a text `ZIP3` column with leading zeros (`006`, not `6`), a `VINTAGE` column (the period's end year), and the measure columns listed in `MEASURES` and `OTHER` at the top of the script, each measure with a 90% margin of error in `<measure>_MOE`.

The area table itself is not in this repository.
To use your own measures, edit `MEASURES`, `OTHER` and the `pairs` list in step 5.

## How to run

1. Upload the eight CSVs into `zip3/` with the Jupyter file browser.
   Do not open them in Excel first: saving in Excel strips the leading zeros, and the script will stop with an assertion error.
2. Run `aou_zip3_merge.py` in a notebook cell (`%run aou_zip3_merge.py`).
   It reads `WORKSPACE_CDR`; if that is not set, replace the `<cdr-project>` placeholder.
3. Cost: one query reading about 13.6 GB of `observation` (about $0.08 at $6.25 per TiB, capped at 20 GB billed) plus two small lookups.

## How it works

1. Stacks the eight vintages, keeping ZIP3 as text.
2. Reads each participant's ZIP code survey answer (`observation_source_value = 'StreetAddress_PIIZIP'`), masked as `XXX**`, and the year it was recorded.
3. Merges on ZIP3 and vintage; years outside 2017-2024 use the nearest vintage.
   ZIP3 `000` identifies no area and is excluded.
4. Computes the coefficient of variation for each estimate, `CV = (MOE / 1.645) / estimate x 100`, and flags estimates above 30%.
5. Compares the matching vintage with `zip3_ses_map` at the ZIP3 level (Pearson and Spearman correlation).
   The `fraction_` columns in `zip3_ses_map` hold percentages despite their names; correlation does not depend on the scale.

## Outputs and privacy

- `participant_zip3_sdoh.csv`: one row per linked participant. It stays in the Workbench; never download or share it.
- `zip3_qc_summary.csv` and the printed QC: aggregate only, with every count from 1 to 20 shown as `<=20`, per the All of Us Data and Statistics Dissemination Policy.

These are area measures, not participant characteristics: a participant linked to 15% poverty lives in an area where 15% of residents are in poverty.
Use them as neighborhood context, and the participant's own survey answers for individual income or education.


## License

MIT, see [LICENSE](LICENSE).
