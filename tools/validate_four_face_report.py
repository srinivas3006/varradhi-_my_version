import hashlib
import json
from pathlib import Path
import re

report=Path('build/reports/ads-four-face-integration-20261202')
summary=json.loads((report/'implementation-summary.json').read_text())
page=(report/'implementation-report.html').read_text(encoding='utf-8')
missing=[name for name in re.findall(r'href="([^"]+)"',page) if not (report/name).exists()]
assert not missing, missing
release=summary['release']
assert release['version']=='1.8.6+30'
assert hashlib.sha256(Path(release['apk']).read_bytes()).hexdigest()==release['sha256']
assert summary['tests']['final-source-tests.log']['passed']==61
assert summary['tests']['final-source-tests.log']['all_passed']
assert summary['protected_artifacts']['prior_release_backup_matches_baseline']
result={'report_links_missing':missing,'final_source_tests_passed':61,
    'backend_tests_passed':summary['tests']['backend-tests.log']['passed'],
    'https_test_passed':summary['tests']['backend-network-tests.log']['all_passed'],
    'release':release['version'],'signed':release['signature_verified'],
    'physical_acceptance':summary['physical_device_acceptance'],
    'prior_release_backup_matches':summary['protected_artifacts']['prior_release_backup_matches_baseline']}
(report/'final-artifact-validation.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
