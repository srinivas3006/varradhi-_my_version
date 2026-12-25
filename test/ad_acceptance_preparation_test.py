import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('preparation', Path(__file__).resolve().parents[1]/'tools/prepare_ad_acceptance.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PreparationTest(unittest.TestCase):
    def setUp(self):
        self.evidence = dict(api_origin='https://acceptance.invalid:8443',
            isolation_verified=True, approved_by='synthetic test approver',
            isolation_evidence='synthetic isolated environment fixture',
            backend_revision='synthetic revision', migration_evidence='synthetic fixture',
            migration='0013_four_face_creatives',
            approved_hosts=['spotlight_inline', 'search_inline', 'splash_single'])

    def test_exact_origin_and_four_face_only(self):
        result = module.prepare(self.evidence)
        self.assertEqual(result['ADS_ACCEPTANCE_API_ORIGIN'], self.evidence['api_origin'])
        self.assertTrue(result['ADS_FOUR_FACE_3D_VERIFIED'])
        self.assertFalse(result['ADS_HOST_CAPABILITY_V1_VERIFIED'])

    def test_reject_production_insecure_and_ambiguous_origins(self):
        for origin in ['', 'http://acceptance.invalid', 'https://api.vaaradhinews.com',
                       'https://API.VAARADHINEWS.COM:443/', 'https://api.vaaradhinews.com./',
                       'https://acceptance.invalid/api',
                       'https://x@y.invalid', 'https://acceptance.invalid?x=y']:
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                module.prepare(dict(self.evidence, api_origin=origin))

    def test_approval_isolation_and_migration_required(self):
        for key, value in [('isolation_verified', False), ('approved_by', ''),
                           ('isolation_evidence', ''), ('migration_evidence', ''),
                           ('backend_revision', ''), ('migration', 'wrong'),
                           ('approved_hosts', ['global_corner'])]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                module.prepare(dict(self.evidence, **{key: value}))


if __name__ == '__main__':
    unittest.main()
