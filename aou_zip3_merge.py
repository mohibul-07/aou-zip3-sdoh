# Merge a ZIP3 area-level measures table (one CSV per ACS 5-year vintage) onto All of Us participants (CDR v9) and print aggregate QC.
#
# Before running: upload the eight files zip3_2017.csv ... zip3_2024.csv into a folder named "zip3" next to this
# notebook (Jupyter file browser -> Upload). Run on a standard Jupyter environment in the Controlled Tier workspace.
# Cost: one query reading about 13.6 GB of `observation` (about $0.08, capped at 20 GB) plus small lookups.
# Output: participant-level table saved inside the Workbench only; printed QC is aggregate, counts of 1-20 masked.
import glob
import os

import numpy as np
import pandas as pd
from google.cloud import bigquery

CDR = os.environ.get("WORKSPACE_CDR") or "<cdr-project>.C2025Q4R6"  # replace the placeholder if WORKSPACE_CDR is not set
assert not CDR.startswith("<"), "Set CDR to your CDR project and dataset first"
client = bigquery.Client()
GB = 1024**3
safe = lambda n: "<=20" if 0 < n <= 20 else f"{int(n):,}"

MEASURES = ["PNHW", "PNHB", "PNHA", "PNHO", "PHSP", "PPOV", "PLTHS", "PCOLL", "PLEP",
            "PUNEMP", "PNOVEH", "PNOHI", "MEANHHINC_2024D"]
OTHER = ["TP", "SVI2022_RPL_THEMES", "SVI2022_RPL_THEME1", "SVI2022_RPL_THEME2", "SVI2022_RPL_THEME3",
         "SVI2022_RPL_THEME4", "RUCA_PCT_URBAN_CORE", "RUCA_PCT_SUBURBAN", "RUCA_PCT_LARGE_RURAL",
         "RUCA_PCT_SMALL_RURAL", "RUCA_DOMINANT"]
CV_LIMIT = 30  # percent; estimates less precise than this are flagged

# ---- 1. Area table: eight vintages stacked, ZIP3 kept as text so leading zeros survive ----
files = sorted(glob.glob("zip3/zip3_20*.csv"))
assert len(files) == 8, f"expected 8 vintage files in ./zip3, found {len(files)}"
area = pd.concat([pd.read_csv(f, dtype={"ZIP3": str}) for f in files], ignore_index=True)
assert area["ZIP3"].str.len().eq(3).all(), "ZIP3 lost its leading zeros; re-upload the original CSVs"
assert not area.duplicated(["ZIP3", "VINTAGE"]).any()
print(f"Area table: {area['ZIP3'].nunique()} ZIP3s x vintages {sorted(int(v) for v in area['VINTAGE'].unique())}")

# ---- 2. Each participant's ZIP3 and the year it was recorded (survey answer, masked to 3 digits) ----
zip_sql = f"""
SELECT person_id, value_as_string AS zip_masked, observation_date
FROM `{CDR}.observation`
WHERE observation_source_value = 'StreetAddress_PIIZIP'
"""
job = client.query(zip_sql, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=20 * GB))
zips = job.to_dataframe()
print(f"ZIP query billed {job.total_bytes_billed / GB:.1f} GB")
assert not zips["person_id"].duplicated().any(), "expected one ZIP answer per participant"
zips["zip3"] = zips["zip_masked"].str[:3]
zips["year"] = pd.to_datetime(zips["observation_date"]).dt.year
zips["vintage"] = zips["year"].clip(2017, 2024)  # match the ACS window ending in the year the ZIP was recorded

# ---- 3. Merge on (ZIP3, vintage) ----
merged = zips.merge(area, left_on=["zip3", "vintage"], right_on=["ZIP3", "VINTAGE"], how="left")
is_000 = merged["zip3"].eq("000")
matched = merged["ZIP3"].notna()
for m in MEASURES:
    se = merged[f"{m}_MOE"] / 1.645
    merged[f"{m}_CV"] = np.where(merged[m] > 0, se / merged[m] * 100, np.nan)

participant_sdoh = merged.loc[matched, ["person_id", "zip3", "vintage"] + MEASURES + OTHER
                              + [f"{m}_MOE" for m in MEASURES] + [f"{m}_CV" for m in MEASURES]]
participant_sdoh.to_csv("participant_zip3_sdoh.csv", index=False)  # stays in the Workbench; never download or share

# ---- 4. QC summaries (aggregate only) ----
print("\n=== Coverage ===")
print(f"Participants with a ZIP answer:          {safe(len(merged))}")
print(f"  ZIP3 = 000 (no usable area, excluded):  {safe(is_000.sum())}")
print(f"  Matched to a ZIP3 row:                  {safe(matched.sum())}")
other_unmatched = merged.loc[~matched & ~is_000, "zip3"].value_counts()
print(f"  Unmatched, other ZIP3s:                 {safe(other_unmatched.sum())} across {len(other_unmatched)} ZIP3 values")
for z, n in other_unmatched.items():
    print(f"     {z}: {safe(n)}")
print(f"Distinct ZIP3s matched: {participant_sdoh['zip3'].nunique()} of {area['ZIP3'].nunique()}")
print(f"Years outside 2017-2024 moved to the nearest vintage: {safe((zips['year'] != zips['vintage']).sum())}")

print("\n=== Matched participants by vintage ===")
for v, n in participant_sdoh["vintage"].value_counts().sort_index().items():
    print(f"  {v}: {safe(n)}")

print("\n=== Per measure, across matched participants ===")
rows = []
for c in MEASURES + ["SVI2022_RPL_THEMES", "RUCA_PCT_URBAN_CORE"]:
    s = participant_sdoh[c]
    cv_flag = (participant_sdoh[f"{c}_CV"] > CV_LIMIT).sum() if c in MEASURES else np.nan
    rows.append({"measure": c, "missing": safe(s.isna().sum()) if s.isna().sum() else "0",
                 "mean": s.mean(), "sd": s.std(), "p10": s.quantile(.1), "median": s.median(), "p90": s.quantile(.9),
                 f"CV>{CV_LIMIT}%": "" if pd.isna(cv_flag) else (safe(cv_flag) if cv_flag else "0")})
qc_measures = pd.DataFrame(rows)
print(qc_measures.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

print("\n=== Urban/rural setting of matched participants (RUCA_DOMINANT) ===")
for k, n in participant_sdoh["RUCA_DOMINANT"].fillna("(blank)").value_counts().items():
    print(f"  {k}: {safe(n)}")

# ---- 5. Agreement with AoU's own ZIP3 measures, at the ZIP3 level ----
aou = client.query(f"SELECT * FROM `{CDR}.zip3_ses_map`",
                   job_config=bigquery.QueryJobConfig(maximum_bytes_billed=1 * GB)).to_dataframe()
aou["zip3"] = aou["zip3_as_string"].str[:3]
acs_years = sorted(int(v) for v in aou["acs"].dropna().unique())
print(f"\n=== Agreement with AoU zip3_ses_map (AoU 'acs' year values: {acs_years}) ===")
cmp_vintage = int(min(max(int(acs_years[-1]), 2017), 2024))
a = area[area["VINTAGE"] == cmp_vintage].merge(aou, left_on="ZIP3", right_on="zip3")
# Correlation does not depend on units; medians are printed as stored so the scale of each column is visible
pairs = [("PPOV", "fraction_poverty"), ("PNOHI", "fraction_no_health_ins"),
         ("PLTHS", "fraction_high_school_edu"), ("MEANHHINC_2024D", "median_income")]
print(f"Area table {cmp_vintage} vintage vs AoU, {len(a)} ZIP3s in both")
for ours, theirs in pairs:
    x, y = a[ours], a[theirs]
    ok = x.notna() & y.notna()
    print(f"  {ours:16} vs {theirs:24} n={ok.sum():3}  Pearson r={x[ok].corr(y[ok]):+.3f}  "
          f"Spearman r={x[ok].rank().corr(y[ok].rank()):+.3f}  medians {x[ok].median():,.3f} / {y[ok].median():,.3f}")

qc_measures.to_csv("zip3_qc_summary.csv", index=False)
print("\nSaved: participant_zip3_sdoh.csv (Workbench only) and zip3_qc_summary.csv (aggregate).")
