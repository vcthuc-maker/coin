"""Reproduce the real updater staging layout, with no installed non-Python files.

The pinned download is emulated from the repository checkout; the updater still
checks manifest hashes, and the full staged subprocess runs unmocked.
"""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import UPDATE_PAPER_V152 as updater


class V152InstallerTests(unittest.TestCase):
    def test_checksum_verified_stage_has_seed_and_passes_tests(self):
        repo=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as td:
            install=Path(td)/'install';install.mkdir()
            stage=Path(td)/'stage';stage.mkdir()
            # A V15.1 installation contains code, but the staging loop copies
            # only Python. Do not accidentally test against the repo checkout.
            for source in repo.glob('*.py'):
                if source.name not in updater.FILES:shutil.copy2(source,install/source.name)
            self.assertFalse((install/'mexc_gainer_seed.json').exists())
            def pinned_download(args,**kwargs):
                self.assertEqual(args[0],'curl.exe')
                destination=Path(args[args.index('--output')+1])
                url=args[-1]
                self.assertTrue(url.startswith(updater.BASE))
                self.assertEqual(url.split('?sha256=')[1],updater.FILES[destination.name])
                raw=(repo/destination.name).read_bytes()
                # A Windows checkout may normalize line endings; curl returns
                # the pinned raw Git blob, which must match the manifest.
                import hashlib
                if hashlib.sha256(raw).hexdigest()!=updater.FILES[destination.name]:
                    raw=raw.replace(b'\r\n',b'\n')
                destination.write_bytes(raw)
            with patch.object(updater,'ROOT',install),patch.object(updater.subprocess,'run',side_effect=pinned_download):
                updater.prepare_stage(stage)
            self.assertEqual(updater.sha(stage/'mexc_gainer_seed.json'),updater.FILES['mexc_gainer_seed.json'])
            updater.run_staged_tests(stage)


if __name__=='__main__':unittest.main()
