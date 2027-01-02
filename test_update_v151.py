"""Reproduce the real updater staging layout, with no installed non-Python files.

The pinned download is emulated from the repository checkout; the updater still
checks manifest hashes, and the full staged subprocess runs unmocked.
"""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import UPDATE_PAPER_V151 as updater


class V151InstallerTests(unittest.TestCase):
    def test_checksum_verified_stage_has_seed_and_passes_tests(self):
        repo=Path(__file__).resolve().parent
        # The historical manifest remains immutable. A later release cannot
        # emulate its pinned download from the newer checkout; current-release
        # test_update_v152 performs the equivalent staging test.
        if any(not (repo/name).is_file() or updater.sha(repo/name)!=expected for name,expected in updater.FILES.items()):
            self.skipTest('V15.1 pinned files differ from newer checkout; use current updater staging test')
        with tempfile.TemporaryDirectory() as td:
            install=Path(td)/'install';install.mkdir()
            stage=Path(td)/'stage';stage.mkdir()
            # A V15 installation contains code, but the staging loop copies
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
                shutil.copyfile(repo/destination.name,destination)
            with patch.object(updater,'ROOT',install),patch.object(updater.subprocess,'run',side_effect=pinned_download):
                updater.prepare_stage(stage)
            self.assertEqual(updater.sha(stage/'mexc_gainer_seed.json'),updater.FILES['mexc_gainer_seed.json'])
            updater.run_staged_tests(stage)


if __name__=='__main__':unittest.main()
