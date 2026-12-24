"""Disposable archive, transcript, roster and launchers. No desktop access."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
import uuid


class Archive(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cc = self.home / ".claude"
        self.folder = self.cc / "fleet/archived"
        self.folder.mkdir(parents=True)
        bin_dir = self.cc / "bin"
        bin_dir.mkdir()
        self.tool = bin_dir / "cc-restore"
        self.tool.symlink_to(Path(__file__).resolve().parents[1] / "bin/cc-restore")
        self.calls = self.home / "calls"
        self.roster = self.home / "roster"
        self.roster.touch()
        for tool in ["cc-spawn", "cc-roster", "cc-handover"]:
            path = bin_dir / tool
            body = ('cat "$HOME/roster"' if tool == "cc-roster"
                    else 'printf "%s\\n" "$0" "$@" >> "$HOME/calls"')
            path.write_text("#!/bin/sh\n" + body + "\n")
            path.chmod(0o700)
        self.sid = str(uuid.uuid4())
        self.record = dict(sid=self.sid, name="meiosim-one", account="personal",
                           cwd="/tmp", workspace="my space", saved=1000,
                           cold=int(time.time()) + 600)
        self.log = self.cc / "projects/-tmp" / (self.sid + ".jsonl")
        self.log.parent.mkdir(parents=True)
        self.log.write_text("fixture")
        self.write()

    def write(self):
        (self.folder / (self.record["sid"] + ".json")).write_text(json.dumps(self.record))

    def cli(self, *args, ok=True):
        proc = subprocess.run([self.tool, "archived", *args], capture_output=True,
                              text=True, env=dict(HOME=str(self.home), PATH="/usr/bin:/bin"))
        self.assertEqual(proc.returncode == 0, ok, proc.stderr + proc.stdout)
        return proc.stdout + proc.stderr

    def test_list_resume_and_duplicate(self):
        self.assertIn(self.sid, self.cli())
        self.cli("meiosim-one")
        argv = self.calls.read_text().splitlines()
        self.assertTrue(argv[0].endswith("cc-spawn"))
        self.assertEqual(argv[argv.index("--resume") + 1], self.sid)
        self.assertEqual(argv[argv.index("--workspace") + 1], "my space")
        self.assertNotIn("--", argv)
        self.assertIn("already requested", self.cli(self.sid, ok=False))
        self.assertEqual(argv, self.calls.read_text().splitlines())

    def test_cold_handover(self):
        self.record["cold"] = 1
        self.write()
        self.cli(self.sid, "--dry-run")
        argv = self.calls.read_text().splitlines()
        self.assertTrue(argv[0].endswith("cc-handover"))
        self.assertIn("--dry-run", argv)
        self.assertIn("--new", argv)
        self.assertNotIn("--resume", argv)

    def test_live_or_held_or_missing(self):
        self.roster.write_text(self.sid + "\tmeiosim-one\tidle\t\t1\t/tmp\t2\t3\n")
        self.assertNotIn(self.sid, self.cli())
        self.cli(self.sid, ok=False)
        self.roster.write_text("")
        hold = self.cc / "fleet/hold" / self.sid
        hold.parent.mkdir()
        hold.touch()
        self.cli(self.sid, ok=False)
        hold.unlink()
        self.log.unlink()
        self.cli(self.sid, ok=False)
        self.assertFalse(self.calls.exists())

    def test_follow_accepted_handover_without_reopening_original(self):
        directory = self.home / ".codex/fleet/transfers"
        directory.mkdir(parents=True)
        second, third = str(uuid.uuid4()), str(uuid.uuid4())
        for old, new in [(self.sid, second), (second, third)]:
            (directory/old).write_text(json.dumps(dict(source=old, sources=[old],
                state="accepted", receiver=new, provider="claude", cwd="/tmp")))
        self.assertIn("replaced by " + third, self.cli())
        self.assertIn("replaced by " + third, self.cli(self.sid, ok=False))
        (directory/second).write_text('{"state":"pending"}')
        self.assertIn("held or transferring", self.cli())
        (directory/second).write_text((directory/self.sid).read_text())
        self.assertIn("held or transferring", self.cli())
        self.assertFalse(self.calls.exists())

    def test_hold_flag_without_reason(self):
        (self.cc / "fleet/notes.tsv").write_text(self.sid+"\t1\thold\t-\t-\n")
        self.assertIn("held or transferring", self.cli(self.sid, ok=False))
        self.assertFalse(self.calls.exists())

    def test_ambiguous_name(self):
        self.record["sid"] = str(uuid.uuid4())
        self.write()
        self.assertIn("no unique match", self.cli("meiosim-one", ok=False))
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
