"""Regression checks for the infrastructure repair entry point."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InfrastructureNavigationTest(unittest.TestCase):
    def test_shared_panels_remain_in_infrastructure(self):
        js = (ROOT / 'pah/web/static/pah.js').read_text()
        for start, end in [('async function openAcquisitionPanel', 'function acquisitionPayload'),
                           ('function openInstallationPanel', 'async function startInstallationAction')]:
            section = js[js.index(start):]
            # The opening function places its panel inside the selected tab.
            opening = section[:section.index('appendChild')]
            self.assertIn("key === 'pah_shared' ? 'infrastructure' : 'applications'", opening)
            self.assertIn('pahEnvInfrastructurePanel', opening)
        self.assertIn("request.key === 'pah_shared' ? 'pahEnvInfrastructurePanel'", js)
        self.assertIn("installState.key === 'pah_shared' ? 'infrastructure' : 'applications'", js)

    def test_missing_source_is_reported_before_version(self):
        source = (ROOT / 'pah/shared_infrastructure.py').read_text()
        self.assertLess(source.index('if not observation.standalone_eligible:\n            result.update(status="source_missing"'),
                        source.index('elif not shared_bootstrap.satisfies_all(installed, constraints)'))


if __name__ == '__main__':
    unittest.main()
