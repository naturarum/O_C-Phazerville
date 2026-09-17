#!/usr/bin/env python3
"""Verify build_manifest.json still matches the firmware it builds.

The manifest is generated from the T32 firmware source by gen_manifest_t32.py.
This check regenerates it from a firmware checkout and fails if the committed
copy has drifted, which is what would happen if the T32-builds branch were
updated without refreshing the manifest. A stale manifest means the
configurator would offer apps that no longer exist, or quote costs that are
no longer true.

  python3 res/check_manifest.py --firmware <path/to/T32/software>

Without --firmware it only checks the manifest is internally consistent,
which is the most CI can do without the firmware checkout.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "build_manifest.json"
COSTS = HERE / "costs_t32.json"


def structural_checks(m):
    errors = []
    if m.get("schema") != 2:
        errors.append(f"expected schema 2, found {m.get('schema')}")

    lim = m.get("limits", {})
    for key in ("flash", "eeprom_pool", "eeprom_pool_no_hemisphere",
                "baseline_flash", "baseline_eeprom"):
        if not isinstance(lim.get(key), int):
            errors.append(f"limits.{key} missing or not an integer")

    if isinstance(lim.get("baseline_eeprom"), int) and isinstance(lim.get("eeprom_pool"), int):
        if lim["baseline_eeprom"] >= lim["eeprom_pool"]:
            errors.append("baseline EEPROM use exceeds the pool — nothing would fit")

    ids = set()
    for a in m.get("apps", []):
        if a["id"] in ids:
            errors.append(f"duplicate app id {a['id']}")
        ids.add(a["id"])
        offered = a.get("available") is not False and not a.get("hidden")
        if offered and (a.get("eeprom") is None or a.get("flash") is None):
            errors.append(f"app {a['id']} is offered but has no measured cost")

    if not m.get("applet_groups"):
        errors.append("no applet groups in manifest")
    for g in m.get("applet_groups", []):
        if not g.get("applets"):
            errors.append(f"applet group {g['id']} lists no applets")
        if g.get("flash") is None:
            errors.append(f"applet group {g['id']} has no measured flash cost")

    if not any(t["id"] == "T32" for t in m.get("targets", [])):
        errors.append("no default T32 target")
    return errors


def drift_check(firmware: Path):
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "regenerated.json"
        cmd = [sys.executable, str(HERE / "gen_manifest_t32.py"),
               "--firmware", str(firmware), "-o", str(out)]
        if COSTS.exists():
            cmd += ["--costs", str(COSTS)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            return [f"could not regenerate manifest: {r.stderr.strip()}"]
        if json.loads(out.read_text()) != json.loads(MANIFEST.read_text()):
            return ["build_manifest.json is out of date with the firmware source. "
                    "Re-run res/gen_manifest_t32.py (and res/measure_t32.py if the "
                    "app list changed)."]
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--firmware", type=Path)
    args = ap.parse_args()

    m = json.loads(MANIFEST.read_text())
    errors = structural_checks(m)
    if args.firmware:
        errors += drift_check(args.firmware)

    if errors:
        print("manifest problems:")
        for e in errors:
            print(f"  - {e}")
        return 1

    offered = [a for a in m["apps"] if a.get("available") is not False and not a.get("hidden")]
    room = m["limits"]["eeprom_pool"] - m["limits"]["baseline_eeprom"]
    print(f"manifest OK: {len(offered)} apps offered, "
          f"{len(m['applet_groups'])} applet groups, {room}B settings memory available"
          + ("" if args.firmware else " (structural checks only — pass --firmware for drift check)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
