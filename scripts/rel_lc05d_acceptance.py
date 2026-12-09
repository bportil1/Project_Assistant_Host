#!/usr/bin/env python3
"""REL-LC-05D live checkpoint observer; never acquires, installs or launches.

Run against an explicitly selected running loopback PAH. The operator performs
reviewed actions in the UI. Passing a checkpoint is not release acceptance.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from urllib.parse import quote

from ui10_live_acceptance import LocalPAH, CheckError

PHASES = ('initial', 'acquired', 'installed', 'launched')
APPLICATIONS = {'code_analyzer', 'pypique', 'hsqa_dbn', 'ml_lab', 'tech_documents', 'reference_manager'}


def observe(client, phase, *, workspace=None, project=None):
    if phase not in PHASES or (phase == 'launched' and not (workspace and project)):
        raise ValueError('A launch checkpoint requires explicit workspace and project IDs.')
    checks = []

    def check(name, condition):
        checks.append({'name': name, 'status': 'PASS' if condition else 'FAIL'})

    def read(name, action):
        try:
            return action()
        except (CheckError, ValueError, TypeError, KeyError, OSError):
            # API error messages may contain local paths or remote configuration.
            check(name, False)
            return None

    if read('welcome_setup_link', lambda: client.get_html('/', 'href="/setup"')) is not None:
        check('welcome_setup_link', True)
    if read('wizard_controls', lambda: client.get_html('/setup', 'setupProfile', 'setupSources', 'setupInstallReview')) is not None:
        check('wizard_controls', True)
    catalog = read('catalog_http', lambda: client.json('/api/components/applications'))
    setup = read('setup_http', lambda: client.json('/api/setup/status'))
    infrastructure = read('shared_http', lambda: client.json('/api/infrastructure/shared'))
    status = read('installation_http', lambda: client.json('/api/components/installation-status'))
    if not all(isinstance(item, dict) for item in (catalog, setup, infrastructure, status)):
        return report(phase, checks)
    rows = catalog.get('modules')
    items = {r.get('module_id'): r for r in rows if isinstance(r, dict) and isinstance(r.get('module_id'), str)} if isinstance(rows, list) else {}
    shared = infrastructure.get('shared')
    shared = shared if isinstance(shared, dict) else {}
    job = status.get('job')
    ml = items.get('ml_lab', {})
    source = ml.get('source_observation')
    source = source if isinstance(source, dict) else {}
    shared_source = shared.get('source_observation')
    shared_source = shared_source if isinstance(shared_source, dict) else {}
    check('canonical_catalog', catalog.get('schema') == 'pah-application-catalog@1'
          and isinstance(rows, list) and len(items) == len(rows) and APPLICATIONS <= items.keys()
          and 'research_search' in items and catalog.get('environment') == 'running_host')
    check('required_shared_declared', shared.get('required') is True and shared.get('enforced_by_setup') is True)
    check('wizard_contract', setup.get('schema') == 'pah-setup-wizard@1' and setup.get('execution_authorized') is False
          and setup.get('installation_verified') is False)
    check('installation_idle', status.get('schema') == 'pah-installation-job@1' and
          (job is None or isinstance(job, dict) and job.get('state') == 'completed')
          and setup.get('restart_required') is False and catalog.get('restart_required') is False)
    check('shared_observations_agree', isinstance(shared.get('ready'), bool) and setup.get('shared_ready') is shared.get('ready'))
    if phase == 'initial':
        check('no_optional_application_packages', all(items.get(k, {}).get('installed') is False for k in APPLICATIONS))
        check('ml_source_missing', source.get('source_kind') == 'missing' and source.get('standalone_eligible') is False)
        check('ml_not_installed', ml.get('installation_status') == 'missing' and ml.get('registered') is False)
    else:
        selected_rows = setup.get('rows')
        selected = {r.get('key') for r in selected_rows if isinstance(r, dict) and isinstance(r.get('key'), str)} if isinstance(selected_rows, list) else set()
        check('ml_selected', setup.get('selection_saved') is True and {'pah', 'pah_shared', 'ml_lab'} <= selected)
        check('shared_source_acquired', shared_source.get('standalone_eligible') is True)
        check('ml_source_acquired', source.get('standalone_eligible') is True)
        check('selected_sources_available', setup.get('missing_sources') == [])
        if phase == 'acquired':
            check('ml_not_yet_installed', ml.get('installed') is False and ml.get('installation_status') == 'missing')
            check('installation_review_ready', setup.get('step') == 'review_installation')
        else:
            check('shared_installed_ready', shared.get('ready') is True)
            check('ml_metadata_and_registration', ml.get('installed') is True and ml.get('registered') is True
                  and ml.get('installation_status') == 'metadata_present')
            check('wizard_post_install_observation', setup.get('step') == 'observed_available'
                  and setup.get('selected_metadata_and_registration_observed') is True)
    if phase == 'launched':
        path = '/api/research-workspaces/' + quote(workspace, safe='')
        detail = read('workspace_http', lambda: client.json(path))
        activity = read('instance_activity_http', lambda: client.json(path + '/instance-activity'))
        if isinstance(detail, dict) and isinstance(activity, dict):
            snapshot = detail.get('workspace')
            snapshot = snapshot if isinstance(snapshot, dict) else {}
            enabled = snapshot.get('enabled_modules')
            host = detail.get('host_instance_id')
            check('workspace_enabled', snapshot.get('id') == workspace and isinstance(enabled, list) and 'ml_lab' in enabled)
            projects = snapshot.get('projects')
            check('workspace_project_declared', isinstance(projects, list) and any(
                isinstance(p, dict) and p.get('id') == project and p.get('available') is True for p in projects))
            check('workspace_host_scope', isinstance(host, str) and bool(host) and activity.get('host_instance_id') == host
                  and activity.get('workspace_id') == workspace)
            instances = activity.get('instances')
            matches = ([r for r in instances if isinstance(r, dict) and r.get('module_id') == 'ml_lab'
                       and r.get('workspace_project_id') == project and r.get('managed_process') is True
                       and r.get('openable') is True and r.get('lifecycle') == 'running'
                       and isinstance(r.get('module_instance_id'), str) and r['module_instance_id']]
            if isinstance(instances, list) else [])
            check('project_bound_running_instance_observed', bool(matches))
    return report(phase, checks)


def report(phase, checks):
    return {'schema': 'pah-rel-lc05d-checkpoint@1', 'observed_at': datetime.now(timezone.utc).isoformat(),
            'phase': phase, 'checks': checks, 'checkpoint_passed': bool(checks) and all(c['status'] == 'PASS' for c in checks),
            'release_accepted': False, 'scope': 'Loopback API observations only; no installation, launch or scientific execution performed.',
            'manual_gates': ['Actual clean-machine setup and pip check', 'Reviewed acquisition and installation with real owner sources',
                             'Restart, open ML_Lab and exercise scientific workflows', 'Recovery and existing data preservation']}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True, help='Explicit local PAH HTTP origin (actual port from startup)')
    parser.add_argument('--phase', required=True, choices=PHASES)
    parser.add_argument('--workspace', help='Workspace ID for launched checkpoint')
    parser.add_argument('--project', help='Workspace project ID for launched checkpoint')
    args = parser.parse_args(argv)
    if args.phase == 'launched' and not (args.workspace and args.project):
        parser.error('--phase launched requires --workspace and --project')
    try:
        client = LocalPAH(args.base_url)
    except ValueError as exc:
        parser.error(str(exc))
    result = observe(client, args.phase, workspace=args.workspace, project=args.project)
    print(json.dumps(result, indent=2))
    return 0 if result['checkpoint_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
