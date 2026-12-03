# PAH fresh installation — standalone source ownership

## Guaranteed Core setup boundary

An archive or clone containing only `Project_Assistant_Host` is a supported
starting point. `./scripts/setup.sh` creates or reuses the root `.venv`,
prepares build tooling, and installs `project-assistant-host` and Flask.
Setup never initializes Git submodules, clones repositories, or runs `git pull`.
It does not edit any standalone module checkout or its scientific outputs.

Scientific modules are optional sibling checkouts named
`Code_Repository_Cataloguer`, `pyPIQUE`, `HSQA_DBN`, `ML_Lab`,
`Research_Document_Workbench`, and `Research_Paper_Repository_Manager`.
When a sibling repository is present and installable, setup attempts an
editable install using that module's published extras. A missing source is
skipped; a failing optional install is reported without aborting Core.
Module code, datasets, models, projects, and results remain module-owned.

## PAH_Shared and browser feature limitations

`pah-shared>=0.4,<0.5` is optional **for PAH Core**, not a replacement for
scientific modules' own requirements. A compatible standalone
`../PAH_Shared` source is needed for local shared-graph bootstrapping when
modules declare that requirement. PAH will not substitute the checked-in
`vendor/PAH_Shared` version 0.3.x, which is incompatible with graph 0.4.
Missing shared assets disable the relevant graph integration rather than
prevent PAH Core from starting.

Browser assets and OS package installations are **not** attempted by ordinary
setup; opt in explicitly using `--with-assets` and/or `--with-system-tools`.
These flags may need network access; they are not part of the Core guarantee.
A fresh offline environment still requires a compatible local Python wheel
cache and build backend. In a PAH-only archive with no optional dependencies,
only PAH Core is installed; do not interpret a successful setup as a guarantee
that an absent scientific module is available.

## Local commands

```bash
./scripts/setup.sh
.venv/bin/python -m pah.lifecycle --root . doctor
.venv/bin/python run.py
```

If any sibling module is later added, rerun `./scripts/setup.sh`. No module
Git history or branch is modified by the setup command.

Optional provisioning:

```bash
./scripts/setup.sh --with-assets
./scripts/setup.sh --with-system-tools
```

## Historical embedded submodules

The host Git no longer owns a `.gitmodules` file or embedded modules.
Do not run `git submodule update`. The existing
`scripts/retire_embedded_modules.py` is a separate, explicitly invoked
migration utility for older worktrees; never point setup into `PAH/modules/`.
