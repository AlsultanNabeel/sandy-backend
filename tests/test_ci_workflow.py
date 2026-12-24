"""CI's workflow (.github/workflows/tests.yml) runs all of the gate, however it splits it."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts/gate"))

import checks  # noqa: E402


def test_cis_two_macs_run_every_check_of_the_app_between_them():
    workflow = yaml.safe_load((REPO / ".github/workflows/tests.yml").read_text(encoding="utf-8"))
    simulator, jobs = workflow["env"]["SIMULATOR_CHECK"], workflow["jobs"]
    assert simulator in {c.name for c in checks.CHECKS}, "renamed in checks.py only"
    runs = {name: " ".join(s.get("run", "") for s in jobs[name]["steps"]) for name in ("ios-app", "ios-code")}
    assert '--area app --check "$SIMULATOR_CHECK" --ci' in runs["ios-app"]
    assert '--area app --not-check "$SIMULATOR_CHECK" --ci' in runs["ios-code"]
    # The one name main's protection asks for: red when either Mac is not green.
    assert set(jobs["ios"]["needs"]) == {"ios-app", "ios-code"} and jobs["ios"]["if"] == "always()"
    said = jobs["ios"]["steps"][0]["run"]
    for app, code, passes in (("success", "success", True), ("failure", "success", False),
                              ("success", "cancelled", False)):
        ran = subprocess.run(["bash", "-e", "-c", said], capture_output=True,
                             env={**os.environ, "APP": app, "CODE": code})
        assert (ran.returncode == 0) is passes
