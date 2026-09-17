#!/usr/bin/env python3
"""Turn a custom-build request into validated build flags.

Request format (v2, produced by the web configurator):

    oc-build/2 target=T32 apps=+CALIBR8OR,+PIQUED groups=+SEQUENCING feats=+NO_HEMISPHERE

Every token is looked up in build_manifest.json and the emitted defines come
only from the manifest, so a request cannot inject arbitrary compiler flags.

The settings-memory (EEPROM) budget is checked *here*, before we spend two
minutes compiling something that cannot fit. That budget is a hard limit on
the module: every enabled app reserves space in one small shared pool.

Output:
  stdout line 1: the CUSTOM_BUILD_FLAGS string
  If $GITHUB_OUTPUT is set, also writes CUSTOM_BUILD_FLAGS and BUILD_ENV.
  On invalid input: human-readable error on stdout, exit code 2.
"""

import json
import os
import re
import sys
from pathlib import Path

MANIFEST = Path(__file__).resolve().parent / "build_manifest.json"


def fail(msg):
    print(f"ERROR: {msg}")
    sys.exit(2)


def emit(env, flags):
    line = " ".join(flags)
    print(line)
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as f:
            f.write(f"CUSTOM_BUILD_FLAGS={line}\n")
            f.write(f"BUILD_ENV={env}\n")
    sys.exit(0)


def check_eeprom(selected_apps, manifest, no_hemisphere):
    """Reject over-budget selections with a precise, actionable message."""
    limits = manifest["limits"]
    pool = (limits["eeprom_pool_no_hemisphere"] if no_hemisphere
            else limits["eeprom_pool"])
    baseline = limits.get("baseline_eeprom") or 0
    available = pool - baseline

    unknown = [a["id"] for a in selected_apps if a.get("eeprom") is None]
    used = sum(a["eeprom"] or 0 for a in selected_apps)
    if used <= available:
        return
    over = used - available
    listing = ", ".join(f"{a['name']} {a['eeprom']}B" for a in
                        sorted(selected_apps, key=lambda a: -(a["eeprom"] or 0)))
    note = ("\n(Costs unknown for: " + ", ".join(unknown) + ")") if unknown else ""
    fail(
        f"this selection needs {used} bytes of settings memory but only "
        f"{available} are available.\n"
        f"Over budget by {over} bytes. Remove an app or two and try again.\n\n"
        f"Cost of what you picked: {listing}{note}\n\n"
        f"Settings memory is a single small pool on the Teensy 3.2 that every "
        f"enabled app reserves a slice of. It is separate from flash, so "
        f"removing applet groups will not help with this particular limit."
    )


def parse(line, m):
    targets = {t["id"].upper(): t for t in m["targets"]}
    apps = {a["id"].upper(): a for a in m["apps"]}
    groups = {g["id"].upper(): g for g in m["applet_groups"]}
    feats = {f["id"].upper(): f for f in m["features"]}

    flags = ["-DCUSTOM_BUILD"]
    target = targets["T32"]
    chosen_apps = []
    no_hemi = False

    body = line.split(None, 1)[1] if len(line.split(None, 1)) > 1 else ""
    if not re.fullmatch(r"[\w+,=\s-]*", body):
        fail("request contains invalid characters")

    for field in body.split():
        if "=" not in field:
            fail(f"malformed field '{field}' (expected key=value)")
        key, _, val = field.partition("=")
        if key == "target":
            t = targets.get(val.upper())
            if not t:
                fail(f"unknown target '{val}' (valid: {', '.join(targets)})")
            target = t
        elif key in ("apps", "groups", "feats"):
            for tok in filter(None, val.split(",")):
                sign, name = tok[0], tok[1:].upper()
                if sign not in "+-":
                    fail(f"token '{tok}' must start with + or -")
                if sign != "+":
                    continue  # v2 is purely additive; '-' is a no-op
                if key == "apps":
                    a = apps.get(name)
                    if not a:
                        fail(f"unknown app '{tok[1:]}'")
                    if a.get("available") is False:
                        fail(f"app {a['name']} isn't available on this firmware "
                             f"branch ({a.get('unavailable_reason', 'unavailable')})")
                    flags.append(f"-D{a['define']}")
                    chosen_apps.append(a)
                elif key == "groups":
                    g = groups.get(name)
                    if not g:
                        fail(f"unknown applet group '{tok[1:]}' "
                             f"(valid: {', '.join(groups)})")
                    flags.append(f"-D{g['define']}")
                else:
                    ft = feats.get(name)
                    if not ft:
                        fail(f"unknown option '{tok[1:]}'")
                    flags.append(f"-D{ft['define']}")
                    if ft["define"] == "NO_HEMISPHERE":
                        no_hemi = True
        else:
            fail(f"unknown field '{key}'")

    check_eeprom(chosen_apps, m, no_hemi)

    flags += [f"-D{d}" for d in target["defines"]]

    seen, out = set(), []
    for f in flags:
        if f not in seen:
            seen.add(f)
            out.append(f)
    emit(target.get("env", "custom"), out)


def main():
    text = os.environ.get("ISSUE_BODY") or os.environ.get("GH_COMMENT") or ""
    m = json.loads(MANIFEST.read_text())

    for line in text.splitlines():
        line = line.strip()
        if line.startswith("oc-build/2"):
            return parse(line, m)
        if line.startswith("oc-build/1"):
            fail("that build code came from the old configurator, which "
                 "produced firmware that did not work on Teensy 3.2. Please "
                 "open the configurator again and rebuild your selection: "
                 "https://naturarum.github.io/O_C-Phazerville/")

    fail("no `oc-build/2 ...` line found. Compose your build with the "
         "configurator at https://naturarum.github.io/O_C-Phazerville/ and "
         "use the button there to open the request.")


if __name__ == "__main__":
    main()
