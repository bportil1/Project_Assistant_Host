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
    remotes require the persisted host policy; interactive selection still requires review.
    An invalid authoritative source is never silently replaced.
    """
    current = resolve_source(root, KEY)
    if current.standalone_eligible:
        if any(x is not None for x in (remote, archive, source)):
            print('Eligible PAH_Shared source already exists; requested acquisition skipped. Existing managed checkout is preserved.')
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
                print('Choose a source: [g] Git clone, [z] local ZIP, [l] clean local Git checkout, [d] defer.')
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
                plan = None
        if plan is None:
            plan = review_acquisition(root, request)
        print(f"Reviewed Shared source: {plan['method']} -> {plan['destination']}")
        if plan['method'] == 'git':
            print(f"Remote: {plan['clone']['remote']}; branch/tag: {plan['clone']['requested_branch_or_tag'] or 'remote HEAD'}")
        elif plan['method'] == 'zip':
            print(f"Archive: {plan['archive']}")
        if plan['network_blocked']:
            return 'PAH_Shared acquisition blocked by host external communication policy: ' + ' '.join(plan['network_policy']['blockers'])
        if prompted and _ask('Apply reviewed source action? [y/N]: ').lower() != 'y':
            return 'PAH_Shared acquisition deferred.'
        result = execute_acquisition(root, {'request': request, 'plan_token': plan['plan_token'],
                                            'allow_network': plan['network_required']})
        observed = resolve_source(root, KEY)
        if not observed.standalone_eligible or observed.resolved_path != result['destination']:
            raise SourceLocationError('Acquired source is not the selected eligible PAH_Shared source.')
        print(f"PAH_Shared source ready: {observed.resolved_path}")
        return None
    except (ValueError, OSError, RuntimeError) as exc:
        return f'PAH_Shared acquisition incomplete: {exc}'


def import_local_repositories(root: Path, base: Path, keys, *, strict: bool) -> None:
    """One explicit migration action: clone selected repos, leave originals alone.

    Review all candidates before acquiring any. Each publication is atomic, not
    the whole set; an interrupted import retains already completed clones.
    """
    from .source_locations import SOURCE_NAMES
    base = base.expanduser().resolve(strict=True)
    if not base.is_dir():
        raise SourceLocationError("Local import base must be a directory.")
    reviewed = []
    for key in keys:
        if key not in SOURCE_NAMES:
            continue
        existing = resolve_source(root, key)
        if existing.standalone_eligible:
            continue
        if existing.source_kind != 'missing':
            raise SourceLocationError(f"{key}: {existing.diagnostic}")
        seed = base / SOURCE_NAMES[key]
        if not seed.exists() and not seed.is_symlink() and not strict and key != KEY:
            continue
        if seed.is_symlink() or not seed.resolve().is_relative_to(base):
            raise SourceLocationError(f"{key}: local import candidate must not redirect outside the selected base.")
        request = {'key': key, 'method': 'locate', 'remote': None, 'branch': None,
                   'path': str(seed), 'destination': None}
        reviewed.append((request, review_acquisition(root, request)))
    for request, plan in reviewed:
        result = execute_acquisition(root, {'request': request, 'plan_token': plan['plan_token'], 'allow_network': False})
        print(f"{request['key']}: imported independent clone at {result['destination']}")



def review_selected_acquisitions(root: Path, keys, *, shared_remote=None,
                             shared_zip=None, shared_source=None):
    """Review only missing selected managed sources without mutation.

    Validate all acquisition requests before publishing any clone. A later Git
    failure can still leave earlier successful clones; no package installation
    starts until the selected source set is complete. No URL is inferred.
    """
    reviewed = []
    errors = []
    for key in keys:
        if key == 'pah':
            continue
        current = resolve_source(root, key)
        if current.standalone_eligible:
            continue
        if current.source_kind != 'missing':
            errors.append(f'{key}: {current.diagnostic}')
            continue
        request = dict(key=key, method='git', remote=None, branch=None,
                       path=None, destination=None)
        if key == KEY:
            if shared_source is not None:
                request.update(method='locate', path=_absolute(shared_source))
            elif shared_zip is not None:
                request.update(method='zip', path=_absolute(shared_zip))
            elif shared_remote is not None:
                request.update(remote=shared_remote)
        try:
            plan = review_acquisition(root, request)
            reviewed.append((request, plan))
        except (ValueError, OSError, RuntimeError) as exc:
            errors.append(f'{key}: {exc}')
    if errors:
        raise SourceLocationError('Selected managed source acquisition blocked:\n  - ' + '\n  - '.join(errors))
    return reviewed


def execute_selected_acquisitions(root, reviewed):
    # Check the whole set before writing any managed source.
    for request, plan in reviewed:
        if plan['network_blocked']:
            raise SourceLocationError('Host external communication policy: ' +
                                      ' '.join(plan['network_policy']['blockers']))
        if review_acquisition(root, request) != plan:
            raise SourceLocationError(f"{request['key']}: source review changed; review again.")
    for request, plan in reviewed:
        result = execute_acquisition(root, {'request': request, 'plan_token': plan['plan_token'],
                                            'allow_network': plan['network_required']})
        yield result


def acquire_selected_sources(root: Path, keys, *, shared_remote=None,
                             shared_zip=None, shared_source=None) -> None:
    reviewed = review_selected_acquisitions(root, keys, shared_remote=shared_remote,
                                            shared_zip=shared_zip, shared_source=shared_source)
    for result in execute_selected_acquisitions(root, reviewed):
        print(f"{result['component_id']}: acquired {result['destination']}")


def review_selected_updates(root: Path, keys, *, refresh: bool = False):
    """Read-only complete update plan for both CLI and reviewed GUI jobs."""
    from .repository_updates import plan_update, review_refresh
    return [review_refresh(root, key) if refresh else
            {'update': plan_update(root, key), 'network_policy': None}
            for key in keys if key != 'pah']


def execute_selected_updates(root: Path, reviewed, *, refresh: bool = False):
    """Verify the entire set before any branch advance; refresh only on request."""
    from .repository_updates import plan_update, refresh_upstream, apply_update
    keys = [item['update']['key'] for item in reviewed]
    if review_selected_updates(root, keys, refresh=refresh) != reviewed:
        raise SourceLocationError('Repository update review changed; review again.')
    for item in reviewed:
        decision = item['network_policy']
        if decision is not None and not decision['permitted']:
            raise SourceLocationError('Host external communication policy: ' + ' '.join(decision['blockers']))
    if refresh:
        for item in reviewed:
            update = item['update']
            refresh_upstream(root, update['key'], plan_token=update['plan_token'])
        reviewed = review_selected_updates(root, keys)
    for item in reviewed:
        update = item['update']
        if plan_update(root, update['key']) != update:
            raise SourceLocationError('Repository update review changed; review again.')
    for item in reviewed:
        update = item['update']
        yield apply_update(root, update['key'], plan_token=update['plan_token'])


def update_selected_sources(root: Path, keys, *, refresh: bool = False) -> None:
    """Fast-forward managed sources, then let setup reconcile packages."""
    reviewed = review_selected_updates(root, keys, refresh=refresh)
    for result in execute_selected_updates(root, reviewed, refresh=refresh):
        print(f"{result['key']}: {'fast-forwarded' if result['changed'] else 'already current'} "
              f"({result['new'][:10]}); installation reconciliation follows")


def repair_guidance():
    print('Required PAH_Shared is not ready. Core-only diagnostic mode is not a complete installation.')
    print('Rerun ./scripts/setup.sh to acquire Shared, or use --shared-source PATH, --shared-zip PATH, or --shared-remote REMOTE.')
    print('If Core installed successfully, start it with .venv/bin/python run.py and use Tools > Environment > Required infrastructure.')
    print('No optional application can be considered ready until required infrastructure is verified.')
