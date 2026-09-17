#!/usr/bin/env python3
"""Generate build_manifest.json for the T32-builds firmware branch.

Reads the firmware source as the source of truth (app table, applet groups)
and merges in measured flash/EEPROM costs, so the configurator can show a
real budget instead of guessing.

  python3 res/gen_manifest_t32.py --firmware <path/to/T32/software> \
      [--costs costs.json] [-o res/build_manifest.json]

Regenerate whenever the T32-builds branch is updated from upstream, then
re-run res/measure_t32.py to refresh the costs.
"""

import argparse
import json
import re
from pathlib import Path

# Hardware variants, keyed to the defines T32's own envs use.
TARGETS = [
    ("T32", [], "Teensy 3.2 — standard o_C"),
    ("T32_VOR", ["VOR"], "Teensy 3.2 — VOR (Plum Audio OCP / 1uO_c / 4Robots)"),
    ("T32_NLM", ["NORTHERNLIGHT"], "Northern Light 4U Buchla"),
    ("T32_NLM_HOC", ["NORTHERNLIGHT", "NLM_hOC"], "Northern Light horizontal O_C"),
    ("T32_NLM_CARDOC", ["NORTHERNLIGHT", "NLM_cardOC"], "Northern Light Easel card"),
    ("T32_NLM_2OC_L", ["NORTHERNLIGHT", "NORTHERNLIGHT_2OC_LEFTSIDE"], "Northern Light 2OC, left side"),
    ("T32_NLM_DIY", ["NORTHERNLIGHT", "NLM_DIY"], "Northern Light DIY"),
]

GROUP_INFO = {
    "APPLETS_SEQUENCING": ("Sequencing & clocks",
                           "Sequencers, clock dividers, Euclidean and probability rhythm tools."),
    "APPLETS_QUANTIZERS": ("Quantizers",
                           "Scale quantizers, chord tools and tuning helpers."),
    "APPLETS_MODULATION": ("Modulation",
                           "Envelopes, LFOs, random walks and CV recorders."),
    "APPLETS_LOGIC_UTILITY": ("Logic & utility",
                              "Logic gates, attenuverters, switches, MIDI in/out, scope and tuner."),
    "APPLETS_WEIRDSTUFF": ("Weird stuff",
                           "Drum synths, bitcrushers, bytebeats and other noisemakers."),
    "APPLETS_CRAZYTOWN": ("Crazytown",
                          "The experimental corner: MIDI looper, Game of Life, wavetable VCO."),
}

FEATURES = [
    ("NO_HEMISPHERE", "NO_HEMISPHERE", "Drop Hemisphere entirely",
     "Removes the dual-applet system. Frees a large amount of space if you only want full apps."),
    ("PEWPEWPEW", "PEWPEWPEW", "Every applet (advanced)",
     "Ignores the groups below and compiles every applet. Usually will not fit alongside apps."),
]


def parse_apps(src: Path):
    """flag -> display name, from the app registration table."""
    txt = (src / "src" / "OC_apps.cpp").read_text()
    apps, cur = [], None
    for line in txt.splitlines():
        m = re.search(r"#ifdef\s+(ENABLE_APP_\w+)", line)
        if m:
            cur = m.group(1)
            continue
        m = re.search(r'DECLARE_APP\([^,]+,\s*[^,]+,\s*"([^"]+)"', line)
        if m and cur:
            apps.append((cur, m.group(1)))
            cur = None
    return apps


def parse_groups(src: Path):
    """group define -> [applet class names]."""
    lines = (src / "src" / "hemisphere_config.h").read_text().splitlines()
    groups, stack = {}, []
    for line in lines:
        s = line.strip()
        m = re.match(r"#ifdef\s+(\w+)", s)
        if m:
            stack.append(m.group(1))
            continue
        if re.match(r"#(endif|else)", s):
            if s.startswith("#endif") and stack:
                stack.pop()
            elif s.startswith("#else") and stack:
                stack[-1] = "!" + stack[-1]
            continue
        m = re.search(r"DeclareApplet<(\w+)>", s)
        if m and stack and stack[-1] in GROUP_INFO:
            groups.setdefault(stack[-1], []).append(m.group(1))
    return groups


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--firmware", required=True, type=Path)
    ap.add_argument("--costs", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True)
    args = ap.parse_args()

    costs = json.loads(args.costs.read_text()) if args.costs and args.costs.exists() else {}
    cost_apps = costs.get("apps", {})
    cost_groups = costs.get("groups", {})
    base = costs.get("baseline", {})

    apps = []
    for flag, name in parse_apps(args.firmware):
        c = cost_apps.get(flag, {})
        entry = {
            "id": flag.replace("ENABLE_APP_", ""),
            "define": flag,
            "name": name,
            "eeprom": c.get("eeprom_delta"),
            "flash": c.get("flash_delta"),
        }
        # Safety property: if we could not measure it, it does not get offered.
        # An unmeasurable app is one that failed to build on its own, so
        # selecting it could only ever waste someone's time.
        if entry["eeprom"] is None or entry["flash"] is None:
            entry["available"] = False
            entry["unavailable_reason"] = c.get("flash_fail", "does not build on this branch")
        apps.append(entry)

    groups = []
    for define, applets in parse_groups(args.firmware).items():
        label, desc = GROUP_INFO[define]
        c = cost_groups.get(define, {})
        groups.append({
            "id": define.replace("APPLETS_", ""),
            "define": define,
            "name": label,
            "desc": desc,
            "applets": applets,
            "count": len(applets),
            "flash": c.get("flash_delta"),
            "eeprom": c.get("eeprom_delta"),
        })

    manifest = {
        "schema": 2,
        "firmware": {
            "branch": "T32-builds",
            "note": "Pristine mirror of upstream djphazer/O_C-Phazerville branch T32.",
        },
        "limits": {
            # Teensy 3.2: 2048B EEPROM. App-settings pool is what's left after
            # calibration + global settings, minus a 92-byte reserve.
            "flash": base.get("flash_total", 262144),
            "eeprom_pool": 2048 - 1060 - 92,          # 896, Hemisphere builds
            "eeprom_pool_no_hemisphere": 2048 - 960 - 92,  # 996
            "baseline_flash": base.get("flash"),
            "baseline_eeprom": base.get("eeprom"),
            # Adding per-item flash costs always OVER-estimates, because apps
            # share code that gets counted once by the linker. Measured over 14
            # random real builds (res/flash_estimate_error.json): mean +1.19%,
            # worst +6.86%, never under. So a config predicted at or under the
            # limit definitely fits; one predicted slightly over may still fit,
            # and only the real build can say. EEPROM has no such slack: that
            # figure is exact.
            "flash_overestimate_pct": 7,
        },
        "targets": [{"id": i, "defines": d, "label": l} for i, d, l in TARGETS],
        "features": [{"id": i, "define": d, "name": n, "desc": s}
                     for i, d, n, s in FEATURES],
        "apps": apps,
        "applet_groups": groups,
    }

    args.out.write_text(json.dumps(manifest, indent=2) + "\n")
    missing = [a["id"] for a in apps if a["eeprom"] is None]
    print(f"wrote {args.out}: {len(apps)} apps, {len(groups)} applet groups")
    print(f"  eeprom pool {manifest['limits']['eeprom_pool']}B, "
          f"baseline {manifest['limits']['baseline_eeprom']}B")
    if missing:
        print(f"  WARNING: no measured cost for: {', '.join(missing)}")


if __name__ == "__main__":
    main()
