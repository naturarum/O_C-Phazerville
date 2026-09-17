#!/usr/bin/env python3
"""Measure per-app EEPROM and flash cost on the T32 branch.

EEPROM: a temporary template probe makes the compiler print the constexpr
`totalsize` in an error message, so we read the exact pool usage.
Flash: a normal build, parsed from PlatformIO's size line.

Output: costs.json — the data the configurator needs to show a real budget.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

SW = Path("/private/tmp/claude-501/-Users-naturarum-Documents-Claude-OC/"
          "8f21b48e-91ff-4bd0-aeca-4d056fecd516/scratchpad/t32-test/software")
SRC = SW / "src" / "OC_apps.cpp"
BAK = SW / "src" / "OC_apps.cpp.measure-bak"
OUT = Path(__file__).parent / "costs.json"

PROBE = """
template<size_t N> struct EepromProbe;
static EepromProbe<totalsize> _eeprom_probe;
template<size_t N> struct PoolProbe;
static PoolProbe<OC::AppData::kAppDataSize> _pool_probe;
"""
ANCHOR = 'static_assert(totalsize < OC::AppData::kAppDataSize, "EEPROM Allocation Exceeded");'


def app_flags():
    """flag -> display name, straight from the app registration table."""
    txt = (SW / "src" / "OC_apps.cpp").read_text()
    out = {}
    cur = None
    for line in txt.splitlines():
        m = re.search(r"#ifdef\s+(ENABLE_APP_\w+)", line)
        if m:
            cur = m.group(1)
            continue
        m = re.search(r'DECLARE_APP\([^,]+,\s*[^,]+,\s*"([^"]+)"', line)
        if m and cur:
            out[cur] = m.group(1)
            cur = None
    return out


def run(flags, probe):
    if probe:
        s = SRC.read_text()
        SRC.write_text(s.replace(ANCHOR, ANCHOR + PROBE))
    try:
        p = subprocess.run(["pio", "run", "-e", "custom"], cwd=SW,
                           capture_output=True, text=True, timeout=900,
                           env={**__import__("os").environ,
                                "CUSTOM_BUILD_FLAGS": " ".join(flags)})
        return p.stdout + p.stderr
    finally:
        if probe:
            shutil.copy(BAK, SRC)


def measure(flags):
    res = {}
    log = run(flags, probe=True)
    m = re.search(r"EepromProbe<(\d+)>", log)
    res["eeprom"] = int(m.group(1)) if m else None
    m = re.search(r"PoolProbe<(\d+)>", log)
    if m:
        res["pool"] = int(m.group(1))
    log = run(flags, probe=False)
    m = re.search(r"Flash:.*?\(used (\d+) bytes from (\d+) bytes\)", log)
    if m:
        res["flash"] = int(m.group(1))
        res["flash_total"] = int(m.group(2))
    else:
        res["flash"] = None
        res["flash_fail"] = ("FLASH overflow" if "overflowed" in log
                             else "EEPROM exceeded" if "EEPROM Alloc" in log
                             else "build failed")
    return res


def main():
    shutil.copy(SRC, BAK)
    apps = app_flags()
    groups = ["APPLETS_SEQUENCING", "APPLETS_QUANTIZERS", "APPLETS_MODULATION",
              "APPLETS_LOGIC_UTILITY", "APPLETS_WEIRDSTUFF", "APPLETS_CRAZYTOWN"]
    base = ["-DCUSTOM_BUILD"]
    data = {"apps": {}, "groups": {}, "app_names": apps}

    print(f"measuring baseline...", flush=True)
    data["baseline"] = measure(base)
    print(f"  baseline: {data['baseline']}", flush=True)

    for i, (flag, name) in enumerate(sorted(apps.items()), 1):
        r = measure(base + [f"-D{flag}"])
        b = data["baseline"]
        r["eeprom_delta"] = (r["eeprom"] - b["eeprom"]) if r["eeprom"] and b["eeprom"] else None
        r["flash_delta"] = (r["flash"] - b["flash"]) if r["flash"] and b["flash"] else None
        data["apps"][flag] = r
        print(f"[{i}/{len(apps)}] {flag} ({name}): "
              f"eeprom+{r['eeprom_delta']} flash+{r['flash_delta']}", flush=True)
        OUT.write_text(json.dumps(data, indent=1))

    for g in groups:
        r = measure(base + [f"-D{g}"])
        b = data["baseline"]
        r["eeprom_delta"] = (r["eeprom"] - b["eeprom"]) if r["eeprom"] and b["eeprom"] else None
        r["flash_delta"] = (r["flash"] - b["flash"]) if r["flash"] and b["flash"] else None
        data["groups"][g] = r
        print(f"[group] {g}: eeprom+{r['eeprom_delta']} flash+{r['flash_delta']}", flush=True)
        OUT.write_text(json.dumps(data, indent=1))

    OUT.write_text(json.dumps(data, indent=1))
    print("done ->", OUT, flush=True)


if __name__ == "__main__":
    main()
