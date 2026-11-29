"""Line budget: every module <= 700 lines, the package <= 3,500.

`law.py` and `outline.py` predate the per-file rule and are carried as a ratchet: they
may not grow, and the next change that touches one splits it. Any other overrun fails.
"""

import pathlib
import sys

FILE_BUDGET, PACKAGE_BUDGET = 700, 3_500
RATCHET = {"law.py": 1_300, "outline.py": 1_001}  # 2026-10-11 sizes; must not increase

root = pathlib.Path(__file__).resolve().parents[1] / "src" / "belegwerk_cutter"
sizes = {
    p.name: len(p.read_text(encoding="utf-8").splitlines())
    for p in sorted(root.rglob("*.py"))
}

failed = False
for name, n in sorted(sizes.items(), key=lambda kv: -kv[1]):
    cap = RATCHET.get(name, FILE_BUDGET)
    over = n > cap
    failed |= over
    mark = "OVER" if over else ("ratchet" if name in RATCHET else "ok")
    print(f"{name:<20}{n:>6} / {cap:>5} {mark}")

total = sum(sizes.values())
print(
    f"{'package total':<20}{total:>6} / {PACKAGE_BUDGET:>5} {'OVER' if total > PACKAGE_BUDGET else 'ok'}"
)
sys.exit(1 if failed or total > PACKAGE_BUDGET else 0)
