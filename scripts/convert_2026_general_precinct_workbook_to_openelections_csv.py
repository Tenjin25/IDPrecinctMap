from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "2026" / "Results_067f36bf-917d-4ccc-bae4-b2ffea2bb348.xlsx"
PRIOR_SOURCE = ROOT / "data" / "Results_9ae9a038-2ca9-4c68-b1bc-f34335636024.xlsx"
OUTPUT = ROOT / "data" / "2026" / "20261103__id__general__precinct.csv"
FIELDS = ["county", "precinct", "office", "district", "party", "candidate", "votes"]
SPECIAL_CHOICES = {"Ballots Cast": None, "Over Votes": "Overvotes", "Under Votes": "Undervotes"}
PARTIES = {
    "Constitution": "CON", "Constitution Party": "CON",
    "Democratic": "DEM", "Democratic Party": "DEM",
    "Independent": "IND", "Independent Party": "IND",
    "Libertarian": "LIB", "Libertarian Party": "LIB",
    "Republican": "REP", "Republican Party": "REP",
    "Nonpartisan": "", "Yes": "", "No": "",
}


def office_and_district(source_office: str) -> tuple[str, str]:
    office = source_office.strip()
    if office == "United States Senator":
        return "United States Senate", "NA"
    patterns = (
        (r"United States Representative District (\d+)", "U.S. House"),
        (r"State Senator District (\d+)", "State Senate"),
        (r"State Representative District (\d+) Seat ([A-Z])", "State House"),
        (r"County Commissioner District (\d+)", "County Commissioner"),
    )
    for pattern, name in patterns:
        match = re.fullmatch(pattern, office)
        if match:
            district = "".join(match.groups()) if name == "State House" else match.group(1)
            return name, district
    return office, "NA"


def main() -> None:
    workbook = load_workbook(SOURCE, read_only=True, data_only=True)
    prior_workbook = load_workbook(PRIOR_SOURCE, read_only=True, data_only=True)
    try:
        sheet = workbook["Precinct Results"]
        headers = next(sheet.iter_rows(max_row=1, max_col=9, values_only=True))
        expected = ("Precinct", "County", "Office Name", "Contest ID", "Ballot Name", "Choice ID", "Party", "Total", "Votes Allowed")
        if headers != expected:
            raise ValueError(f"Unexpected source columns: {headers!r}")
        prior_votes = {
            tuple(value for index, value in enumerate(row) if index != 7): row[7]
            for row in prior_workbook["Precinct Results"].iter_rows(min_row=2, max_col=9, values_only=True)
        }

        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        counts: Counter[str] = Counter()
        summary_totals: Counter[tuple[object, ...]] = Counter()
        precincts: set[tuple[str, str]] = set()
        source_vote_sum = output_vote_sum = 0
        with OUTPUT.open("w", newline="", encoding="utf-8") as destination:
            writer = csv.DictWriter(destination, fieldnames=FIELDS)
            writer.writeheader()
            for line, row in enumerate(sheet.iter_rows(min_row=2, max_col=9, values_only=True), start=2):
                precinct, county, source_office, _, choice, _, source_party, votes, _ = row
                if not all((precinct, county, source_office, choice)):
                    raise ValueError(f"Missing required field on source row {line}")
                # The newer report has blank precinct cells even when its county
                # summary still includes those votes. Recover only those missing
                # cells from the earlier report, then reconcile every summary row.
                if votes is None:
                    prior_key = tuple(value for index, value in enumerate(row) if index != 7)
                    votes = prior_votes.get(prior_key) or 0
                    if votes:
                        counts["recovered_blank_cells"] += 1
                if not isinstance(votes, int) or isinstance(votes, bool) or votes < 0:
                    raise ValueError(f"Invalid votes on source row {line}: {votes!r}")
                if source_party not in PARTIES and source_party is not None:
                    raise ValueError(f"Unknown party on source row {line}: {source_party!r}")
                summary_totals[(county, source_office, row[3], choice, row[5])] += votes
                if choice == "Ballots Cast":
                    counts["ballots_cast_skipped"] += 1
                    continue

                county = re.sub(r"\s+County$", "", str(county).strip(), flags=re.I).upper()
                precinct = str(precinct).strip()
                office, district = office_and_district(str(source_office))
                candidate = SPECIAL_CHOICES.get(choice, str(choice).strip())
                party = "" if choice in SPECIAL_CHOICES else PARTIES.get(source_party, "")
                writer.writerow(dict(zip(FIELDS, (county, precinct, office, district, party, candidate, votes))))
                precincts.add((county, precinct))
                counts["written"] += 1
                source_vote_sum += votes
                output_vote_sum += votes
        for row in workbook["Summary Results"].iter_rows(min_row=2, max_col=8, values_only=True):
            key = tuple(row[:5])
            if summary_totals[key] != row[6]:
                raise ValueError(f"Precinct total differs from current county summary for {key}: {summary_totals[key]} != {row[6]}")
        assert source_vote_sum == output_vote_sum
        print(f"Wrote {counts['written']:,} rows across {len(precincts):,} county-precinct pairs to {OUTPUT}")
        print(f"Excluded {counts['ballots_cast_skipped']:,} Ballots Cast rows; retained vote sum {output_vote_sum:,}")
        print(f"Recovered {counts['recovered_blank_cells']:,} nonzero precinct cells left blank in the newer report")
    finally:
        workbook.close()
        prior_workbook.close()


if __name__ == "__main__":
    main()
