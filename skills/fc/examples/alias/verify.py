"""Check the two shipped FC examples, including the selected history depth."""
import argparse
import hashlib
import json
from pathlib import Path


def verify(case, report):
    here = Path(__file__).resolve().parent
    digest = hashlib.sha256((here / (case + ".py")).read_bytes()).hexdigest()
    if digest not in report.get("pins", {}).values():
        raise ValueError("Receipt does not pin this example")
    contract = report.get("alias_contract", {})
    required = {"version": 2, "history_depth": 2}
    for field, value in required.items():
        if type(contract.get(field)) is not int or contract[field] != value:
            raise ValueError(f"Missing or incompatible alias_contract.{field}, expected {value}")
    paths = {"inputs": [["sample"]], "final": [["normalized"], ["reference"]]}
    if contract.get("paths") != paths or report.get("seeds") != [17, 23]:
        raise ValueError("Unexpected observation paths or seeds")
    if case == "positive":
        if report.get("status") != "verified_for_cases":
            raise ValueError("Expected successful checks for the positive example")
    else:
        diff = report.get("first_difference") or {}
        if (report.get("status") != "failed" or diff.get("reason") != "alias_relation"
                or diff.get("path") != ["final", "normalized"]
                or diff.get("other") != ["before", "sample"]):
            raise ValueError("Expected storage conflict between normalized and sample")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["positive", "negative"])
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    verify(args.case, json.loads(args.receipt.read_text(encoding="utf-8")))
    print(args.case, "expected outcome confirmed, alias contract 2, history depth 2")
