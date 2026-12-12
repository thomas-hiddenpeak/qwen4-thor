"""Publication and archive behavior for the optional offline shell."""
import os
import unittest
from unittest import mock

from tools.serve_host import native
from tools.serve_recovery import publication_archive as archive
from tools.serve_recovery import publication_files as files
from tools.serve_recovery import test_publication as fixture


class HostedShellPublication(unittest.TestCase):
    def test_only_owned_relative_link_survives_generation_and_archive_checks(self):
        deployed = fixture.PublicationTests()
        deployed.setUp()
        self.addCleanup(deployed.doCleanups)
        original = files.accepted
        asset_dir = deployed.target / 'engine/hosted-shell'
        asset_dir.mkdir()
        (asset_dir / 'shell.js').write_bytes(b'publication fixture')

        def qualified(*args, **kwargs):
            manifest, base = original(*args, **kwargs)
            return manifest, dict(base, hosted_shell={'profile': 'qualified-fixture'})

        with mock.patch.object(files, 'accepted', side_effect=qualified):
            choice = files.snapshot(deployed.root, deployed.state, deployed.desc,
                                    deployed.target, deployed.digest, deployed.release)
            path = files.generation(deployed.root, choice)
            link = path / 'hosted-shell'
            self.assertEqual(os.readlink(link), 'service/engine/hosted-shell')
            self.assertTrue((link / 'shell.js').samefile(asset_dir / 'shell.js'))
            row = dict(identity=native.inode(path), selected=choice)

            def verify_live():
                files.verify(deployed.root, deployed.state, deployed.desc, choice)

            def verify_archive():
                archive.verify_copy(path, row, deployed.root, deployed.state, deployed.desc)

            verify_live()
            verify_archive()
            link.unlink()
            verify_live()
            verify_archive()
            link.symlink_to('/tmp/external')
            for operation in (verify_live, verify_archive):
                with self.assertRaisesRegex(ValueError, 'unexpected generation shell asset'):
                    operation()
            link.unlink()
            link.symlink_to('service/engine/hosted-shell')
            extra = path / 'extra'
            extra.touch()
            for operation in (verify_live, verify_archive):
                with self.assertRaisesRegex(ValueError, 'generation inventory changed'):
                    operation()
            extra.unlink()

        # A generation that declared only the client shell cannot acquire this link.
        with self.assertRaisesRegex(ValueError, 'unexpected generation shell asset'):
            verify_live()


if __name__ == '__main__':
    unittest.main()
