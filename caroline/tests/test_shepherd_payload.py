"""Shepherd runtime must survive the actual release rsync filters."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Payload(unittest.TestCase):
    @unittest.skipUnless(shutil.which('rsync'), 'rsync required')
    def test_shepherd_runtime_and_pinned_sdk_lock_are_distributed(self):
        paths = subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard',
            'caroline/lib/shepherd','caroline/lib/engine_adapters/shepherd.py',
            'caroline/lib/engine_adapters/shepherd_recap.py',
            'caroline/lib/owned_process.py','caroline/bin/shepherd'], cwd=ROOT, text=True).splitlines()
        paths = sorted(set(path for path in paths if (ROOT/path).is_file()))
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder); listing = tmp/'paths'; listing.write_text('\n'.join(paths)+'\n')
            raw = tmp/'raw'; raw.mkdir(); payload = tmp/'payload'; payload.mkdir()
            subprocess.run(['rsync','-a',f'--files-from={listing}',str(ROOT)+'/',str(raw)+'/'],check=True)
            subprocess.run(['rsync','-a',f'--exclude-from={ROOT / "scripts/payload-excludes.txt"}',
                            str(raw)+'/',str(payload)+'/'],check=True)
            for relative in ('caroline/lib/shepherd/runners.py',
                             'caroline/lib/shepherd/recap.py',
                             'caroline/lib/shepherd/claude_recap.mjs',
                             'caroline/lib/engine_adapters/shepherd_recap.py',
                             'caroline/lib/shepherd/image_content.py',
                             'caroline/lib/shepherd/requests.py',
                             'caroline/lib/shepherd/runner_process.py',
                             'caroline/lib/shepherd/claude_runner.mjs',
                             'caroline/lib/shepherd/claude_sdk_options.mjs',
                             'caroline/lib/shepherd/claude_sqlite_store.mjs',
                             'caroline/lib/shepherd/pi_bridge.mjs',
                             'caroline/lib/shepherd/runtime/claude-agent-sdk-package-lock.json',
                             'caroline/lib/engine_adapters/shepherd.py',
                             'caroline/lib/owned_process.py',
                             'caroline/bin/shepherd'):
                self.assertTrue((payload/relative).is_file(), relative)
                self.assertEqual((payload/relative).read_bytes(), (ROOT/relative).read_bytes())


if __name__ == '__main__': unittest.main()
