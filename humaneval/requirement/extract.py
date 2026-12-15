"""Extract agent inputs separately from private HumanEval acceptance records."""

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / "test-00000-of-00001.parquet"


def write_text(path: Path, content: str) -> None:
    """Write UTF-8 content to path, creating its parent directories; return None."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def extract() -> None:
    """Read the source rows, export isolated inputs and private records, then verify them."""
    rows = pq.read_table(SOURCE).to_pylist()
    names = set()
    index = []
    for row in rows:
        language, number = row["task_id"].split("/")
        if language != "CPP" or not number.isdecimal():
            raise ValueError(f"Unsupported task ID: {row['task_id']}")
        name = f"CPP_{int(number):03d}"
        if name in names:
            raise ValueError(f"Duplicate task ID: {row['task_id']}")
        names.add(name)
        case_dir = ROOT / "cases" / name
        # Keep only the candidate implementation in the agent's code directory.
        code = row["declaration"] + row["buggy_solution"]
        write_text(case_dir / "code" / "solution.cpp", code)
        write_text(case_dir / "requirement.txt", row["instruction"])
        # Preserve every original field, including reference code and hidden tests.
        private_path = ROOT / "acceptance" / f"{name}.json"
        write_text(private_path, json.dumps(row, ensure_ascii=False, indent=2) + "\n")
        index.append({
            "task_id": row["task_id"],
            "requirement": f"cases/{name}/requirement.txt",
            "code": f"cases/{name}/code/solution.cpp",
            "acceptance": f"acceptance/{name}.json",
        })
        assert json.loads(private_path.read_text(encoding="utf-8")) == row
        assert (case_dir / "code" / "solution.cpp").read_text(encoding="utf-8") == code
        assert (case_dir / "requirement.txt").read_text(encoding="utf-8") == row["instruction"]
        assert sorted(p.relative_to(case_dir).as_posix() for p in case_dir.rglob("*") if p.is_file()) == [
            "code/solution.cpp", "requirement.txt"
        ]

    manifest = {
        "source_file": SOURCE.name,
        "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "sample_count": len(rows),
        "candidate_construction": "declaration + buggy_solution",
        "reference_construction": "declaration + canonical_solution",
        "requirement_field": "instruction",
        "samples": index,
    }
    write_text(ROOT / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    assert len(list((ROOT / "cases").iterdir())) == len(rows)
    assert len(list((ROOT / "acceptance").glob("*.json"))) == len(rows)
    print(f"Exported and verified {len(rows)} samples (all original fields preserved).")


if __name__ == "__main__":
    extract()
