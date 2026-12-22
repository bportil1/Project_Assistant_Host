# Installation and lifecycle recovery

## What PAH checks

The managed host uses `modules/<repository>` for application and Shared
sources, and `.venv` for installed packages. Workspace enablement is a
separate setting. A source directory, a built-in manifest, and a registered
runtime each provide different evidence.

The Environment and workspace application views show the managed readiness
result and the reason for a blocked launch. A host surface fallback does not
count as a registered native runtime. Restart the host after setup so it loads
the reconciled registrations. Run Doctor for the detailed dependency and source
checks.

PAH_Shared 0.4.2 satisfies both `>=0.4.0,<0.5` and `>=0.4.2,<0.5`.
The host requires the latter. An exact `==0.4.0` requirement or a newer
incompatible requirement would still need correction in the consuming source.
The UI now reports the selected requirements. The old vendored
`vendor/PAH_Shared` copy is not a managed installation source.

## Local-only setup or repair

Stop PAH and its application processes first. Run the commands from the PAH
root. Paths below identify files already on your machine.

For a missing Shared source, import the standalone ZIP once.

```bash
python3 -m pah.source_locations acquire-zip pah_shared /absolute/path/to/PAH_Shared.zip
```

For an existing **extracted** Shared source, refresh it from the new ZIP.

```bash
python3 -m pah.source_refresh pah_shared /absolute/path/to/PAH_Shared.zip
```

The refresh retains the previous tree under `modules/.pah-source-backups/`.
It refuses Git checkouts. For Git sources, use the existing managed Git
update workflow and its host-wide external communication policy. Import other
missing application ZIPs with `acquire-zip COMPONENT /absolute/path.zip`.
Review the saved installation profile before changing it.

If build tools or runtime dependencies are already installed, reconcile the
existing selected sources locally.

```bash
PAH_LOCAL_ONLY=1 PIP_NO_INDEX=1 ./scripts/setup.sh --no-shared-acquisition
```

For a fresh environment or missing dependencies, prepare a trusted local
wheelhouse containing compatible wheels for pip's selected platform, packaging,
setuptools, wheel, Flask and the selected applications' dependencies. Python
3.10 also needs tomli. No indexes are contacted by the following command.

```bash
python3 -m pah.local_environment --wheelhouse /absolute/path/to/wheelhouse
```

For an explicit selection, append `--profile code_data_lab` or
`--profile custom --component code_analyzer --component ml_lab`.
The selected sources must already be present. This command reconciles the
existing `.venv` in place and may change installed packages. A failed pip
operation can leave partial package changes. Correct the reported dependency
or source issue and rerun. It does not delete the environment or source trees.

## Verify and launch

```bash
.venv/bin/python -m pah.lifecycle doctor
.venv/bin/python run.py --no-browser
```

On Windows use `.venv\\Scripts\\python.exe`. The Doctor result checks the
managed environment and recorded startup evidence. Actual browser interaction
and application-specific workflows require separate acceptance testing.

If an old environment contains conflicting or orphaned packages, rebuild it
while preserving the previous environment. Run this with a system Python
outside the PAH virtual environment and with all PAH processes stopped.

```bash
python3 -m pah.local_environment --rebuild --wheelhouse /absolute/path/to/wheelhouse
```

The previous environment is retained under `.pah/environment-backups/`.
If preparation fails, the previous environment is restored and the incomplete
replacement is retained. Verification evidence may need refreshing afterward.
