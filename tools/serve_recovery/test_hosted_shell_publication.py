"""Publication and archive behavior for the optional offline shell."""
import os
import unittest
from unittest import mock

from tools.serve_host import native
from tools.serve_recovery import profile_migration as migration
from tools.serve_service import package
from tools.serve_recovery import publication_archive as archive
from tools.serve_recovery import publication_files as files
from tools.serve_recovery import test_publication as fixture


class HostedShellPublication(unittest.TestCase):
    def test_qualified_program_caller_is_an_additive_one_way_migration(self):
        direct = package.SHELL_CAPABILITY
        def capabilities(hosted):
            return dict(responses=dict(shell=dict(direct, hosted=hosted),
                                       output_items=["shell_call", "shell_call_output"]))

        old = capabilities(direct["hosted"])
        both = dict(direct["hosted"], allowed_callers=["direct", "programmatic"])
        new = capabilities(both)
        self.assertTrue(package.declares_hosted_shell(old))
        self.assertTrue(package.declares_hosted_shell(new))
        before, after = map(migration.semantic_capabilities, (old, new))
        self.assertNotEqual(before, after)
        self.assertTrue(migration.explicit_extension(before, after))
        self.assertFalse(migration.explicit_extension(after, before))
        controlled = capabilities(dict(both, network='allowlist', resource_reader=package.SHELL_RESOURCE_READER))
        self.assertTrue(package.declares_hosted_shell(controlled))
        for accepted in (old, new, controlled):
            package.check_shell_policy_selection(accepted, True)
        package.check_shell_policy_selection(old, False)
        with self.assertRaisesRegex(RuntimeError, 'needs its deployment policy'):
            package.check_shell_policy_selection(controlled, False)
        with self.assertRaisesRegex(RuntimeError, 'qualified interpreter'):
            package.check_shell_policy_selection({}, True)
        projected = migration.semantic_capabilities(controlled)
        self.assertTrue(migration.explicit_extension(after, projected))
        self.assertFalse(migration.explicit_extension(projected, after))
        for incorrect in (dict(method='POST'), dict(redirects=True), dict(max_reads_per_action=True)):
            changed = capabilities(dict(both, network='allowlist',
                resource_reader=dict(package.SHELL_RESOURCE_READER, **incorrect)))
            with self.assertRaises(RuntimeError):
                package.declares_hosted_shell(changed)
        for delta in (dict(allowed_callers=["programmatic"]), dict(allowed_callers=["direct", "other"]),
                      dict(network="allowlist"), dict(max_action_output_characters=True)):
            invalid = capabilities(dict(both, **delta))
            with self.subTest(delta=delta):
                with self.assertRaisesRegex(RuntimeError, "invalid offline hosted shell declaration"):
                    package.declares_hosted_shell(invalid)
                with self.assertRaisesRegex(ValueError, "invalid hosted shell capability"):
                    migration.semantic_capabilities(invalid)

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
