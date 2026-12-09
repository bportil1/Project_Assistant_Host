"""Required Shared source bootstrap for the initial setup CLI.

Uses the same reviewed acquisition service as Environment. No owner guessing,
implicit network grant, or replacement of an existing checkout.
"""
from __future__ import annotations

from pathlib import Path

from .acquisition_actions import execute_acquisition, review_acquisition
from .source_locations import resolve_source, SourceLocationError

KEY = 'pah_shared'


def _request(method='git', *, remote=None, path=None, branch=None, destination=None):
    return {'key': KEY, 'method': method, 'remote': remote, 'branch': branch,
            'path': path, 'destination': destination}


def _ask(prompt):
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        return ''


def _absolute(text):
    return str(Path(text).expanduser().absolute()) if text else None


def bootstrap_shared_source(root: Path, *, allow_network=False, remote=None,
                            archive=None, source=None, interactive=False) -> str | None:
    """Return a diagnostic on failure/defer; None means an eligible source exists.

    Local configured remotes may be acquired by default during setup. Network
    remotes require a CLI grant or a terminal confirmation for this exact plan.
    An invalid authoritative source is never silently replaced.
    """
    current = resolve_source(root, KEY)
    if current.standalone_eligible:
        if any(x is not None for x in (remote, archive, source)):
            print('Eligible PAH_Shared source already exists; requested acquisition skipped. Relocate explicitly in Environment if needed.')
        return None
    print('\n== Required infrastructure: PAH_Shared ==')
    print(f'{current.status}: {current.diagnostic}')
    try:
        prompted = False
        if source is not None:
            request = _request('locate', path=_absolute(source))
        elif archive is not None:
            request = _request('zip', path=_absolute(archive))
        else:
            request = _request(remote=remote)
        # When no explicit method was supplied, see whether a previously
        # configured remote is usable. Missing settings are not a clone URL.
        plan = None
        if remote is None and archive is None and source is None:
            try:
                plan = review_acquisition(root, request)
            except (ValueError, OSError, RuntimeError):
                if not interactive:
                    raise
            if interactive:
                prompted = True
                if plan:
                    print(f"Configured remote: {plan['clone']['remote']}")
                print('Choose a source: [g] Git clone, [z] local ZIP, [l] existing directory, [d] defer.')
                choice = _ask('Source method [d]: ').lower()
                if choice == 'g':
                    entered = _ask('Exact repository remote (blank uses configured remote): ')
                    branch = _ask('Branch or tag (blank uses configured/default HEAD): ')
                    request = _request(remote=entered or None, branch=branch or None)
                elif choice in ('z', 'l'):
                    path = _absolute(_ask('Local path: '))
                    if not path:
                        return 'PAH_Shared acquisition deferred; no path selected.'
                    request = _request('zip' if choice == 'z' else 'locate', path=path)
                else:
                    return 'PAH_Shared acquisition deferred.'
                if request['method'] != 'locate':
                    destination = _absolute(_ask('Destination (blank uses canonical location): '))
                    request['destination'] = destination
                plan = None
        if plan is None:
            plan = review_acquisition(root, request)
        print(f"Reviewed Shared source: {plan['method']} -> {plan['destination']}")
        if plan['method'] == 'git':
            print(f"Remote: {plan['clone']['remote']}; branch/tag: {plan['clone']['requested_branch_or_tag'] or 'remote HEAD'}")
        elif plan['method'] == 'zip':
            print(f"Archive: {plan['archive']}")
        if plan['network_blocked']:
            return 'PAH_Shared acquisition blocked by offline policy.'
        if plan['network_required'] and not allow_network:
            if not interactive or _ask('Authorize this Git network acquisition? [y/N]: ').lower() != 'y':
                return 'PAH_Shared network acquisition not authorized; use --allow-network or approve the reviewed terminal request.'
            allow_network = True
        elif prompted and _ask('Apply reviewed source action? [y/N]: ').lower() != 'y':
            return 'PAH_Shared acquisition deferred.'
        result = execute_acquisition(root, {'request': request, 'plan_token': plan['plan_token'],
                                            'allow_network': plan['network_required'] and allow_network})
        observed = resolve_source(root, KEY)
        if not observed.standalone_eligible or observed.resolved_path != result['destination']:
            raise SourceLocationError('Acquired source is not the selected eligible PAH_Shared source.')
        print(f"PAH_Shared source ready: {observed.resolved_path}")
        return None
    except (ValueError, OSError, RuntimeError) as exc:
        return f'PAH_Shared acquisition incomplete: {exc}'


def repair_guidance():
    print('Required PAH_Shared is not ready. Core-only diagnostic mode is not a complete installation.')
    print('Rerun ./scripts/setup.sh to acquire Shared, or use --shared-source PATH, --shared-zip PATH, or --shared-remote REMOTE.')
    print('If Core installed successfully, start it with .venv/bin/python run.py and use Tools > Environment > Required infrastructure.')
    print('No optional application can be considered ready until required infrastructure is verified.')
