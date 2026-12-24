"""Run the WSL updater with a private home and a fake release server."""

from pathlib import Path
import subprocess
import tempfile
import unittest


UPDATE = Path(__file__).resolve().parents[1] / 'wsl/codex-update'
RELEASE = '0.179.0-x86_64-unknown-linux-musl'


class CodexUpdate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        root = self.home / '.codex/packages/standalone'
        (root / 'releases' / RELEASE / 'bin').mkdir(parents=True)
        (root / 'current').symlink_to(root / 'releases' / RELEASE)
        self.marker = root / 'auto-update-version'
        self.marker.write_text(RELEASE)
        self.cli = self.home / '.local/bin/codex'
        self.cli.parent.mkdir(parents=True)
        self.cli.symlink_to(root / 'current/bin/codex')
        self.log = self.home / 'installed'
        curl = self.home / 'curl'
        curl.write_text('''#!/bin/bash
touch "$HOME/request"
if [[ $4 == */channels/latest ]]; then
    printf '{"tag_name":"rust-v%s"}' "$VERSION"
else
    cat > "$6" <<'SH'
test "$CODEX_INSTALL_IF_LATEST" = 1 && test "$CODEX_NON_INTERACTIVE" = 1 || exit 1
echo "$CODEX_UPDATE_FROM_RELEASE" > "$HOME/installed"
SH
    exit "$DOWNLOAD_STATUS"
fi
''')
        curl.chmod(0o755)

    def check_update(self, version='0.180.0', download=0, success=True):
        env = dict(HOME=str(self.home), PATH=f'{self.home}:/usr/bin:/bin',
                   VERSION=version, DOWNLOAD_STATUS=str(download))
        result = subprocess.run([UPDATE], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)

    def test_new_stable(self):
        self.check_update()
        self.assertEqual(self.log.read_text().strip(), RELEASE)

    def test_same_or_older(self):
        for version in ('0.179.0', '0.99.0'):
            self.check_update(version)
            self.assertFalse(self.log.exists())

    def test_no_prerelease_or_partial_installer(self):
        self.check_update('0.181.0-alpha.1', success=False)
        self.check_update(download=18, success=False)
        self.assertFalse(self.log.exists())

    def test_pin_or_changed_launcher(self):
        self.marker.unlink()
        self.check_update()
        self.marker.write_text(RELEASE)
        self.cli.unlink()
        self.cli.symlink_to(self.home / 'other')
        self.check_update()
        self.assertFalse((self.home / 'request').exists())


if __name__ == '__main__':
    unittest.main()
