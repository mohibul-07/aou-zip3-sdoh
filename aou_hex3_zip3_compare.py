# Link participants to Hex3 area measures and compare with ZIP3 on the same people.
# People in the same ZIP3 and Hex3 share the same values, so statistics run on area pairs weighted by people, not on people.
# Prints aggregates only; counts of 1-20 are shown as <=20.
import glob

import numpy as np
import pandas as pd
from google.cloud import bigquery

CDR = "<cdr-project>.C2025Q4R6"  # write your CDR here: project.dataset
assert "<" not in CDR and CDR.count(".") == 1, "Write your CDR first, as project.dataset"
CHEL = CDR.split(".")[0] + ".C_v9_R2_clad_chel_hex_offcycle"
client = bigquery.Client()
run = lambda sql: client.query(sql, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=1024**3)).to_dataframe()
safe = lambda n: "<=20" if 0 < n <= 20 else f"{int(n):,}"

# ---- 1. Area tables: only the columns used, -999 read as missing ----
ACS = ["NOHSDP", "UNINSUR", "UNEMP", "LIMENG", "POV200"]
RACE = ["AFAM", "AIAN", "ASIAN", "HISP", "NHPI", "OTHERRACE", "TWOMORE"]  # population counts, CHEL 2024 only


def chel(table, prefix, extra=()):
    cols = {**{m: prefix + m for m in ACS}, "POP": "E_TOTPOP", **{c: c for c in extra}}
    picks = ", ".join(f"NULLIF(SAFE_CAST({c} AS FLOAT64), -999) AS {name}" for name, c in cols.items())
    return run(f"SELECT h3_id AS h3, {picks} FROM `{CHEL}.{table}`").dropna(subset=["POP"])


hex22 = chel("clad_chel_2022_20261020", "EP_")
hex24 = chel("clad_chel_2024_20261020", "E_", [*RACE, "RPL_SVM"])
hex24[RACE] = hex24[RACE].div(hex24["POP"].where(hex24["POP"] > 0), axis=0) * 100
hex24["WHITE"] = 100 - hex24[RACE].sum(axis=1, min_count=len(RACE))

zip3 = pd.concat([pd.read_csv(f, dtype={"ZIP3": str}) for f in glob.glob("zip3/zip3_20*.csv")])
zip3 = zip3.rename(columns={"ZIP3": "zip3", "VINTAGE": "vintage"})

# ---- 2. One Hex3 per person: latest address started by the ZIP year, else the earliest one after it ----
people = pd.read_csv("participant_zip3_sdoh.csv", dtype={"zip3": str}, usecols=["person_id", "zip3", "vintage"])
loc = run(f"""SELECT DISTINCT research_id AS person_id, h3_id AS h3, SAFE_CAST(SUBSTR(start_date, 1, 4) AS INT64) AS yr
              FROM `{CHEL}.clad_location_history_hex3`""")
loc = loc.astype({"person_id": "int64", "yr": "float64"}).merge(people, on="person_id")
gap = loc["vintage"] - loc["yr"]
loc["rank"] = gap.where(gap >= 0, 1000 - gap)  # missing years stay NaN and sort last
loc = loc.sort_values(["person_id", "rank", "h3"]).drop_duplicates("person_id")
people = people.merge(loc[["person_id", "h3"]], on="person_id", how="left")

# ---- 3. Collapse people to area pairs ----
pairs = people.fillna({"h3": "none"}).groupby(["zip3", "vintage", "h3"]).size().rename("n").reset_index()
pairs = pairs.merge(zip3[zip3["vintage"] == 2022][["zip3", "RUCA_DOMINANT"]], on="zip3", how="left")
both = pairs[pairs["h3"].isin(hex24["h3"])]

print("=== ZIP3-linked people, and how many also link to Hex3 ===")
for g, k in [("All", pairs), *pairs.groupby("RUCA_DOMINANT")]:
    total, kept_n = k["n"].sum(), k.loc[k["h3"].isin(hex24["h3"]), "n"].sum()
    print(f"  {g:12} {safe(total):>8}  linked {safe(kept_n):>8}  lost {safe(total - kept_n):>7}"
          + (f" ({100 * (1 - kept_n / total):.1f}%)" if total - kept_n > 20 else ""))
print(f"  Lost because Hex3 is masked to 000: {safe(pairs.loc[pairs['h3'].str.startswith('000'), 'n'].sum())}")

# ---- 4. Resolution: how many areas the same people are spread over ----
print("\n=== Resolution, same people (effective = equal-sized areas giving the same spread) ===")
rows = []
for g, k in [("All", both), *both.groupby("RUCA_DOMINANT")]:
    r = {"setting": g, "people": safe(k["n"].sum())}
    for name, col in [("ZIP3", "zip3"), ("Hex3", "h3")]:
        n = k.groupby(col)["n"].sum()
        r |= {f"{name} areas": len(n), f"{name} effective": round(n.sum() ** 2 / (n**2).sum()), f"{name} median people": safe(n.median())}
    rows.append(r)
print(pd.DataFrame(rows).to_string(index=False))


# ---- 5. Agreement, weighted by people ----
def wrank(v, w):  # weighted average rank, 0 to 1
    s = w.groupby(v).sum()
    return v.map((s.cumsum() - s / 2) / s.sum())


def wcorr(x, y, w):
    c = np.cov(x, y, aweights=w)
    return c[0, 1] / np.sqrt(c[0, 0] * c[1, 1])


def kept(v, w, area):  # % of the variation in v left after averaging it within the other method's areas
    mean = (v * w).groupby(area).transform("sum") / w.groupby(area).transform("sum")
    return 100 * np.cov(mean, aweights=w) / np.cov(v, aweights=w)


def compare(t, measures, version):
    out = []
    for label, z, h, same in measures:
        k = t.dropna(subset=[z, h])
        x, y, w = k[z], k[h], k["n"]
        rx, ry = wrank(x, w), wrank(y, w)
        out.append({"version": version, "measure": label, "same definition": same, "people %": round(100 * w.sum() / t["n"].sum(), 1),
                    "ZIP3 mean": np.average(x, weights=w), "Hex3 mean": np.average(y, weights=w),
                    "Pearson r": wcorr(x, y, w), "Spearman r": wcorr(rx, ry, w),
                    "same fifth %": 100 * np.average(np.ceil(5 * rx) == np.ceil(5 * ry), weights=w),
                    "ZIP3 detail kept by Hex3 %": kept(x, w, k["h3"]), "Hex3 detail kept by ZIP3 %": kept(y, w, k["zip3"])})
    return pd.DataFrame(out)


MAIN = [("No HS diploma", "PLTHS", "NOHSDP", "yes"), ("Uninsured", "PNOHI", "UNINSUR", "yes"), ("Unemployed", "PUNEMP", "UNEMP", "yes"),
        ("Limited English", "PLEP", "LIMENG", "no"), ("Poverty", "PPOV", "POV200", "no")]
MORE = [("Black, non-Hispanic", "PNHB", "AFAM", "yes"), ("Asian, non-Hispanic", "PNHA", "ASIAN", "yes"), ("Hispanic", "PHSP", "HISP", "yes"),
        ("White, non-Hispanic", "PNHW", "WHITE", "yes"), ("Vulnerability rank", "SVI2022_RPL_THEMES", "RPL_SVM", "no")]
Z = ["zip3", "vintage", *[m[1] for m in MAIN + MORE]]
same_acs = both.assign(vintage=2022).merge(zip3[Z], on=["zip3", "vintage"]).merge(hex24, on="h3")
hexes = pd.concat([hex22.assign(early=True), hex24.assign(early=False)])
by_year = both.assign(early=both["vintage"] <= 2018).merge(zip3[Z], on=["zip3", "vintage"]).merge(hexes, on=["h3", "early"])
assert same_acs["n"].sum() == by_year["n"].sum() == both["n"].sum(), "people lost in a merge"

result = pd.concat([compare(same_acs, MAIN + MORE, "same ACS years"), compare(by_year, MAIN, "matched by year")])
print("\n=== Agreement (same ACS years: 2018-2022 in both; matched by year: CHEL 2022 through 2018, CHEL 2024 after) ===")
print(result.to_string(index=False, float_format=lambda v: f"{v:.2f}"))

result.to_csv("hex3_zip3_agreement.csv", index=False)  # aggregate
people.to_csv("participant_hex3.csv", index=False)  # person_id, zip3, vintage, h3: stays in the Workbench
