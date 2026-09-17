#!/usr/bin/env python3
"""How wrong is 'just add the sizes up'?

Picks random valid configurations, predicts flash by simple addition of the
measured per-item deltas, then actually builds each one and compares.
"""
import json
import os
import random
import re
import subprocess
from pathlib import Path

SW = Path("/private/tmp/claude-501/-Users-naturarum-Documents-Claude-OC/"
          "8f21b48e-91ff-4bd0-aeca-4d056fecd516/scratchpad/t32-test/software")
MAN = json.loads(Path("/Users/naturarum/Documents/Claude/OC/O_C-Phazerville/"
                      "software/res/build_manifest.json").read_text())

apps = [a for a in MAN["apps"] if a.get("available") is not False]
groups = MAN["applet_groups"]
base_flash = MAN["limits"]["baseline_flash"]
eeprom_room = MAN["limits"]["eeprom_pool"] - MAN["limits"]["baseline_eeprom"]
FLASH_MAX = MAN["limits"]["flash"]

random.seed(7)
results = []

def build(flags):
    p = subprocess.run(["pio", "run", "-e", "custom"], cwd=SW, capture_output=True,
                       text=True, timeout=900,
                       env={**os.environ, "CUSTOM_BUILD_FLAGS": " ".join(flags)})
    log = p.stdout + p.stderr
    m = re.search(r"Flash:.*?\(used (\d+) bytes", log)
    if m:
        return int(m.group(1))
    return None

trials = 0
while len(results) < 14 and trials < 60:
    trials += 1
    na = random.randint(1, 5)
    ng = random.randint(0, 3)
    pick_a = random.sample(apps, na)
    pick_g = random.sample(groups, ng)
    if sum(a["eeprom"] for a in pick_a) > eeprom_room:
        continue
    predicted = base_flash + sum(a["flash"] for a in pick_a) + sum(g["flash"] for g in pick_g)
    if predicted > FLASH_MAX * 1.05:
        continue
    flags = (["-DCUSTOM_BUILD"] + [f"-D{a['define']}" for a in pick_a]
             + [f"-D{g['define']}" for g in pick_g])
    actual = build(flags)
    if actual is None:
        continue
    err = predicted - actual
    results.append({
        "apps": [a["id"] for a in pick_a],
        "groups": [g["id"] for g in pick_g],
        "predicted": predicted, "actual": actual,
        "err": err, "pct": 100.0 * err / actual,
    })
    r = results[-1]
    print(f"{len(results):2}. {len(pick_a)}app+{len(pick_g)}grp  "
          f"pred {predicted:>7,}  actual {actual:>7,}  "
          f"err {err:>+6,} ({r['pct']:+.2f}%)", flush=True)

pcts = [r["pct"] for r in results]
errs = [r["err"] for r in results]
print("\n--- summary over", len(results), "real builds ---")
print(f"error range   : {min(errs):+,} to {max(errs):+,} bytes")
print(f"percent range : {min(pcts):+.2f}% to {max(pcts):+.2f}%")
print(f"mean          : {sum(pcts)/len(pcts):+.2f}%")
print(f"always over?  : {all(e >= 0 for e in errs)}  (over-prediction is the safe direction)")
print(f"worst under   : {min(errs):+,} bytes")
Path(__file__).with_name("error_results.json").write_text(json.dumps(results, indent=1))
