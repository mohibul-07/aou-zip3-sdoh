# Check the CHEL tables and the participant-to-Hex3 link before merging anything.
# Prints aggregate counts only (1-20 shown as <=20). Saves nothing. Each query is capped at 1 GB billed.
from google.cloud import bigquery

CDR = "<cdr-project>.C2025Q4R6"  # write your CDR here: project.dataset
assert "<" not in CDR and CDR.count(".") == 1, "Write your CDR first, as project.dataset"
client = bigquery.Client()
GB = 1024**3
safe = lambda n: "<=20" if 0 < n <= 20 else f"{int(n):,}"

CHEL = CDR.split(".")[0] + ".C_v9_R2_clad_chel_hex_offcycle"
TABLES = {"location": f"{CHEL}.clad_location_history_hex3",
          "chel2022": f"{CHEL}.clad_chel_2022_20261020",
          "chel2024": f"{CHEL}.clad_chel_2024_20261020"}
NEEDED = {"location": {"research_id", "start_date", "state", "h3_id"},
          "chel2022": {"h3_id", "e_totpop"},
          "chel2024": {"h3_id", "e_totpop"}}

# ---- 1. Sizes and columns (free); report every missing column at once ----
problems = []
for k, name in TABLES.items():
    t = client.get_table(name)
    cols = {f.name.lower() for f in t.schema}
    print(f"{t.table_id}: {t.num_rows:,} rows, {t.num_bytes / GB:.3f} GB, {len(cols)} columns")
    if k == "location" or NEEDED[k] - cols:
        print("   columns:", [(f.name, f.field_type) for f in t.schema])
    if NEEDED[k] - cols:
        problems.append(f"{t.table_id} has no {sorted(NEEDED[k] - cols)}")
assert not problems, problems


# ---- 2. The participant link: people, moves, usable Hex3 IDs, and matches to each area table ----
def run(sql):
    job = client.query(sql, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=1 * GB))
    return job.to_dataframe()


# -999 marks a missing area value, so only cells with a population of 0 or more count as having data
BASE = f"""
WITH loc AS (
  SELECT research_id AS pid, CAST(h3_id AS STRING) AS h3,
         SUBSTR(CAST(start_date AS STRING), 1, 4) AS yr
  FROM `{TABLES['location']}`
),
c22 AS (
  SELECT DISTINCT CAST(h3_id AS STRING) AS h3 FROM `{TABLES['chel2022']}`
  WHERE SAFE_CAST(E_TOTPOP AS FLOAT64) >= 0
),
c24 AS (
  SELECT DISTINCT CAST(h3_id AS STRING) AS h3 FROM `{TABLES['chel2024']}`
  WHERE SAFE_CAST(E_TOTPOP AS FLOAT64) >= 0
)
"""
# research_id should be the CDR person_id; count how many are found in the person table before relying on it
s = run(BASE + f"""
SELECT COUNT(*) AS address_rows,
       COUNT(DISTINCT pid) AS people,
       COUNT(DISTINCT per.person_id) AS people_in_cdr,
       COUNT(DISTINCT IF(STARTS_WITH(loc.h3, '000'), pid, NULL)) AS people_masked_000,
       COUNT(DISTINCT IF(loc.h3 IS NULL OR loc.h3 = '', pid, NULL)) AS people_blank_hex,
       COUNT(DISTINCT IF(c22.h3 IS NOT NULL, pid, NULL)) AS people_linked_2022,
       COUNT(DISTINCT IF(c24.h3 IS NOT NULL, pid, NULL)) AS people_linked_2024,
       COUNT(DISTINCT c22.h3) AS hexes_used_2022,
       COUNT(DISTINCT c24.h3) AS hexes_used_2024
FROM loc LEFT JOIN c22 ON loc.h3 = c22.h3 LEFT JOIN c24 ON loc.h3 = c24.h3
LEFT JOIN `{CDR}.person` AS per ON loc.pid = per.person_id
""").iloc[0]
print("\n=== Participant to Hex3 link ===")
for c in s.index:
    print(f"  {c:20} {safe(s[c])}")

print("\n=== Per person: address rows, and different Hex3 cells ===")
pp = run(BASE + """
, p AS (SELECT pid, COUNT(*) AS n_rows, COUNT(DISTINCT h3) AS n_hex FROM loc GROUP BY pid)
SELECT 'address rows' AS what, LEAST(n_rows, 3) AS k, COUNT(*) AS people FROM p GROUP BY 1, 2
UNION ALL
SELECT 'Hex3 cells', LEAST(n_hex, 3), COUNT(*) FROM p GROUP BY 1, 2
ORDER BY 1, 2
""")
for what, k, n in pp.itertuples(index=False):
    print(f"  {what:12} {'3+' if k == 3 else k}: {safe(n)}")

print("\n=== Address rows by start year ===")
years = run(BASE + "SELECT IFNULL(yr, '(blank)') AS yr, COUNT(*) AS n FROM loc GROUP BY 1 ORDER BY 1")
for y, n in years.itertuples(index=False):
    print(f"  {y}: {safe(n)}")
