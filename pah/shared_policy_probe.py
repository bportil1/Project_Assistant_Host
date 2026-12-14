"""Trusted local interpreter probe shared by readiness and activation checks."""
from .external_policy import SCHEMA, OPERATIONS

CAPABILITY = 'runtime_policy_contract@1'


def contract_expectation():
    return {'schema': SCHEMA, 'operations': {k: list(v) for k, v in OPERATIONS.items()}}


# The target interpreter need not contain PAH. Always run under _offline_env.
PROBE = r'''
def verify_runtime_policy(expected):
    from pah_shared import runtime_policy as rp
    if (rp.SCHEMA != expected['schema'] or rp.RUNTIME_POLICY_CONTRACT_VERSION != 1
            or {k:list(v) for k,v in rp.OPERATIONS.items()} != expected['operations']
            or not issubclass(rp.ExternalPolicyError, PermissionError)):
        raise ValueError('Incompatible runtime policy contract')
    observed = rp.runtime_policy_snapshot(standalone_allow_external=True)
    if (observed['contract_version'] != 1 or observed['base_external_permitted'] is not False
            or rp.external_decision('application_service', standalone_allow_external=True)['permitted'] is not False):
        raise ValueError('Runtime policy does not preserve hard offline restrictions')
    try:
        rp.require_external('application_service', standalone_allow_external=True)
    except rp.ExternalPolicyError:
        pass
    else:
        raise ValueError('Runtime policy did not reject blocked operation')
    return rp.__file__
'''
