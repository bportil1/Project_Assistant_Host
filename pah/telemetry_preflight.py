"""Explicit, disposable producer-to-host protocol check; never activates apps."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from pah_jobs.exchange import WorkspaceJobReader
from .component_environments import ComponentEnvironmentError, inspect_environment

# Five audited applications already publish optional producer observations.
# Reference Manager has no audited publisher: do not invent telemetry for it.
TELEMETRY_OWNERS = frozenset({"pypique", "hsqa_dbn", "ml_lab", "code_analyzer", "tech_documents"})

_WORKER = r'''
import importlib.metadata as md, json, os, re, sys
from pathlib import Path
req = json.load(sys.stdin)
def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()
assert os.path.normcase(os.path.realpath(sys.prefix)) == os.path.normcase(req["prefix"])
assert os.path.normcase(os.path.abspath(sys.executable)) == os.path.normcase(req["interpreter"])
assert not any(canonical(d.metadata.get("Name") or "") == "project-assistant-host" for d in md.distributions())
from importlib.util import find_spec
assert find_spec("pah_jobs") is None and find_spec("pah") is None
from pah_shared import job_telemetry
from pah_shared.job_telemetry import exchange
assert job_telemetry.PRODUCER_PROTOCOL_VERSION == 1
assert os.environ["PAH_JOB_MONITOR_DIR"] == req["directory"]
with exchange.job_scope(req["owner"], "PAH telemetry protocol probe") as job:
    assert job is not None
    exchange.note(req["owner"], job, "Protocol probe output")
    exchange.heartbeat(req["owner"], job, progress=0.5)
assert exchange.monitor_root() == req["directory"]
print(json.dumps({"job_id": job, "protocol": job_telemetry.PRODUCER_PROTOCOL_VERSION}))
'''


def inspect_telemetry(root: Path, key: str) -> dict:
    """Observe a synthetic job in a staged interpreter and read its snapshot.

    This is an explicit trusted-code check, not a sandbox or proof that owner
    operations publish jobs. No owner adapter or scientific workload is run.
    """
    observation = inspect_environment(root, key)
    owner = observation["component_id"]
    result = {"schema": "pah-telemetry-preflight@1", "component_id": owner,
              "interpreter": observation["interpreter"], "producer_protocol_verified": False,
              "owner_telemetry_verified": False, "activation_enabled": False,
              "installation_verified": False, "diagnostics": [],
              "activation_blockers": ["dependency_and_asset_verification_pending",
                                      "owner_runtime_acceptance_pending",
                                      "instance_reader_activation_pending"]}
    if owner not in TELEMETRY_OWNERS:
        result["diagnostics"].append("no_audited_owner_publisher")
        return result
    if observation["metadata_status"] != "observed":
        result["diagnostics"].append("incomplete_environment_metadata")
        return result
    packages = observation["distributions"]
    if packages["pah-shared"]["status"] != "metadata_present":
        result["diagnostics"].append("shared_producer_distribution_unverified")
        return result
    if packages["project-assistant-host"]["status"] != "missing":
        result["diagnostics"].append("host_distribution_present_or_ambiguous")
        return result
    # The only monitor target is a disposable directory owned by this check.
    # Never publish probe records to an active workspace or existing instance.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PAH_"))
           and k not in {"VIRTUAL_ENV", "CONDA_PREFIX", "__PYVENV_LAUNCHER__"}}
    env.update(PAH_LOCAL_ONLY="1", PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="file")
    try:
        with tempfile.TemporaryDirectory(prefix="pah-telemetry-probe-") as scratch:
            directory = str(Path(scratch).resolve() / "probe-jobs")
            env["PAH_JOB_MONITOR_DIR"] = directory
            request = {"owner": owner, "interpreter": observation["interpreter"],
                       "prefix": observation["prefix"], "directory": directory}
            proc = subprocess.run([observation["interpreter"], "-I", "-c", _WORKER],
                                  input=json.dumps(request), cwd=scratch, env=env,
                                  text=True, encoding="utf-8", capture_output=True, timeout=30)
            if proc.returncode != 0:
                raise ValueError("Producer protocol failed")
            response = json.loads(proc.stdout)
            if (not isinstance(response, dict) or response.get("protocol") != 1
                    or not isinstance(response.get("job_id"), str) or not response["job_id"]):
                raise ValueError("Invalid protocol response")
            reader = WorkspaceJobReader(directory, owner)
            jobs = reader.snapshot()["jobs"]
            if len(jobs) != 1 or jobs[0].get("job_id") != response["job_id"]:
                raise ValueError("Incorrect probe job identity")
            job = jobs[0]
            if job.get("reported_state") != "succeeded" or job.get("state") != "succeeded" or job.get("progress") != 0.5:
                raise ValueError("Incorrect probe outcome")
            if not any(line.get("text") == "Protocol probe output" for line in reader.outputs(response["job_id"])):
                raise ValueError("Probe output missing")
            result["producer_protocol_verified"] = True
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        result["diagnostics"].append(f"producer_protocol_check_failed:{type(exc).__name__}")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Explicitly check isolated producer telemetry (does not activate)")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("component")
    args = parser.parse_args(argv)
    try:
        result = inspect_telemetry(args.root, args.component)
    except ComponentEnvironmentError as exc:
        print(f"Telemetry preflight failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0 if result["producer_protocol_verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
