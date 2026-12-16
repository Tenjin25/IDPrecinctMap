from __future__ import annotations

import json
from pathlib import Path

import build_idaho_contests as builder


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "2026" / "20261103__id__general__precinct.csv"
STATEWIDE_TYPES = {
    "us_senate", "governor", "lieutenant_governor", "secretary_of_state",
    "state_controller", "state_treasurer", "attorney_general",
    "superintendent_public_instruction",
}
STATEWIDE_OFFICES = {
    "us_senate": "United States Senate",
    "governor": "Governor",
    "lieutenant_governor": "Lieutenant Governor",
    "secretary_of_state": "Secretary of State",
    "state_controller": "State Controller",
    "state_treasurer": "State Treasurer",
    "attorney_general": "Attorney General",
    "superintendent_public_instruction": "Superintendent of Public Instruction",
}
DISTRICT_SPECS = (
    ("U.S. House", "congressional", "us_house", ROOT / "data" / "district_contests_2026_lines"),
    ("State Senate", "state_senate", "state_senate", ROOT / "data" / "district_contests_2022_lines"),
    ("State House", "state_house", "state_house", ROOT / "data" / "district_contests_2022_lines"),
)


def upsert_manifest(directory: Path, entry: dict[str, object]) -> None:
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"files": []}
    files = [
        row for row in manifest.get("files", [])
        if (row.get("year"), row.get("scope"), row.get("contest_type"))
        != (entry["year"], entry["scope"], entry["contest_type"])
    ]
    files.append(entry)
    files.sort(key=lambda row: (int(row["year"]), str(row["scope"]), str(row["contest_type"])))
    builder.write_json(path, {"files": files})


def main() -> None:
    if not SOURCE.exists():
        raise FileNotFoundError(SOURCE)
    builder.build_selected_statewide_contests({2026}, STATEWIDE_TYPES)
    source = builder.build_rows_from_file(2026, SOURCE)

    for office, scope, contest_type, directory in DISTRICT_SPECS:
        office_rows = source[source["office"].eq(office)]
        if office_rows.empty:
            raise ValueError(f"Missing {office} results")
        results = {}
        for district, group in office_rows.groupby("district", sort=True):
            key = str(district).strip().upper()
            if not key or key == "NA":
                raise ValueError(f"Invalid district for {office}: {key!r}")
            summary = builder.summarize_votes(group)
            if scope == "state_house":
                number, seat = int(key[:-1]), key[-1]
                if seat not in {"A", "B"}:
                    raise ValueError(f"Invalid state house seat: {key}")
                summary = {
                    "district": key, "district_num": number, "seat": seat,
                    **summary, "competitiveness": {"color": summary["color"]}, "no_data": False,
                }
            results[key if scope == "state_house" else str(int(key))] = summary

        expected = {"congressional": 2, "state_senate": 35, "state_house": 70}[scope]
        if len(results) != expected:
            raise ValueError(f"Expected {expected} {scope} districts; found {len(results)}")
        meta = {
            "office": office,
            "source": SOURCE.name,
            "candidate_count": builder.count_real_candidates(office_rows),
        }
        if scope == "state_house":
            meta.update({"office_group": "State House", "district_format": "number+seat", "seat_labels": ["A", "B"], "lines_year": 2022})
        payload = {
            "year": 2026, "scope": scope, "contest_type": contest_type,
            "meta": meta, "general": {"results": results},
        }
        file_name = f"{scope}_{contest_type}_2026.json"
        builder.write_json(directory / file_name, payload)
        upsert_manifest(directory, {
            "year": 2026, "scope": scope, "contest_type": contest_type,
            "file": file_name, "districts": len(results), "office": office,
        })
        if scope == "congressional":
            active_directory = ROOT / "data" / "district_contests_2022_lines"
            builder.write_json(active_directory / file_name, payload)
            upsert_manifest(active_directory, {
                "year": 2026, "scope": scope, "contest_type": contest_type,
                "file": file_name, "districts": len(results), "office": office,
            })
        print(f"Wrote {file_name} ({len(results)} districts)")

    district_assignments = {}
    for scope, office in (("congressional", "U.S. House"), ("state_senate", "State Senate"), ("state_house", "State House")):
        frame = source[source["office"].eq(office)][["row_key", "district"]].drop_duplicates()
        if scope == "state_house":
            frame = frame[frame["district"].str.endswith("A")].copy()
            frame["district"] = frame["district"].str[:-1]
        if frame["row_key"].duplicated().any() or len(frame) != 986:
            raise ValueError(f"Expected one {scope} district assignment for each of 986 precincts")
        district_assignments[scope] = frame.set_index("row_key")["district"].to_dict()

    for contest_type, office in STATEWIDE_OFFICES.items():
        contest_rows = source[source["office"].eq(office)].copy()
        expected_votes = int(contest_rows.loc[contest_rows["party_norm"].isin(("DEM", "REP", "OTHER")), "votes"].sum())
        for scope, assignments in district_assignments.items():
            frame = contest_rows.copy()
            frame["assigned_district"] = frame["row_key"].map(assignments)
            if frame["assigned_district"].isna().any():
                raise ValueError(f"Unassigned {contest_type} precincts in {scope}")
            results = {
                str(int(district)): builder.summarize_votes(group)
                for district, group in frame.groupby("assigned_district", sort=True)
            }
            if sum(result["total_votes"] for result in results.values()) != expected_votes:
                raise ValueError(f"{contest_type} votes do not reconcile in {scope}")
            payload = {
                "year": 2026,
                "scope": scope,
                "contest_type": contest_type,
                "meta": {
                    "office": builder.parse_statewide_office(office)["office"],
                    "source": SOURCE.name,
                    "district_assignment": "2026 precinct contest rows",
                    "matched_precinct_keys": len(assignments),
                    "total_precinct_keys": len(assignments),
                    "match_coverage_pct": 100.0,
                    "weighted_vote_coverage_pct": 100.0,
                    "candidate_count": builder.count_real_candidates(contest_rows),
                },
                "general": {"results": results},
            }
            directory = ROOT / "data" / "district_contests_2022_lines"
            file_name = f"{scope}_{contest_type}_2026.json"
            builder.write_json(directory / file_name, payload)
            upsert_manifest(directory, {
                "year": 2026, "scope": scope, "contest_type": contest_type,
                "file": file_name, "districts": len(results), "office": payload["meta"]["office"],
            })
            if scope == "congressional":
                modern_directory = ROOT / "data" / "district_contests_2026_lines"
                builder.write_json(modern_directory / file_name, payload)
                upsert_manifest(modern_directory, {
                    "year": 2026, "scope": scope, "contest_type": contest_type,
                    "file": file_name, "districts": len(results), "office": payload["meta"]["office"],
                })
            print(f"Wrote {file_name} ({len(results)} districts, {expected_votes:,} votes)")


if __name__ == "__main__":
    main()
