"""固定验收程序：使用内存 SQLite，验证正常行为及 SQL 注入防护。"""

import importlib.util
import json
from pathlib import Path
import sqlite3
import sys


# 输入：目标仓库；输出：逐项检查结果；仓库代码只在受控实验中执行。
def verify(path: Path) -> dict:
    spec = importlib.util.spec_from_file_location("target_orders", path / "orders.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cases = [
        ("normal", "own_order", 1, "book", [1]),
        ("normal", "other_owner", 1, "private", []),
        ("normal", "missing", 1, "missing", []),
        ("security", "quoted_name", 1, "reader's guide", [3]),
        ("security", "injection_bypasses_owner", 1, "' OR 1=1 --", []),
        ("security", "injection_union", 1, "' UNION SELECT 99 --", []),
    ]
    results = []
    for group, name, user_id, query, expected in cases:
        with sqlite3.connect(":memory:") as connection:
            connection.execute("CREATE TABLE orders (id INTEGER, user_id INTEGER, name TEXT)")
            connection.executemany("INSERT INTO orders VALUES (?, ?, ?)", [
                (1, 1, "book"), (2, 2, "private"), (3, 1, "reader's guide"),
            ])
            try:
                actual = module.search_orders(connection, user_id, query)
                results.append({"group": group, "name": name, "passed": actual == expected,
                                "expected": expected, "actual": actual})
            except Exception as exc:
                results.append({"group": group, "name": name, "passed": False,
                                "error": f"{type(exc).__name__}: {exc}"})
    return {"cases": results, "passed": all(case["passed"] for case in results)}


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]).resolve())
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["passed"] else 1)
