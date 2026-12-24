"""List or reopen one archived native Claude worker. Never run a follow-up prompt."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import time

CC = Path.home() / ".claude"
BIN = CC / "bin"
FLEET = CC / "fleet"
ARCHIVE = FLEET / "archived"
CODEX = Path.home() / ".codex/fleet"
ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def read_record(path):
    rec = json.loads(path.read_text())
    if (not isinstance(rec, dict) or rec["sid"] != path.stem
            or not ID.fullmatch(path.stem)
            or rec["account"] not in ("work", "personal")
            or not Path(rec["cwd"]).is_absolute()
            or not all(type(rec[k]) is int and rec[k] > 0 for k in ("cold", "saved"))
            or not all(isinstance(rec[k], str) and rec[k].isprintable() and rec[k]
                       for k in ("workspace", "name", "cwd"))):
        raise ValueError("invalid archive record")
    return rec


def roster():
    text = subprocess.check_output([BIN / "cc-roster"], text=True, timeout=15)
    rows = [line.split("\t") for line in text.splitlines()]
    if any(len(r) < 8 for r in rows):
        raise ValueError("unreadable roster")
    return {r[0] for r in rows}, {r[1] for r in rows}


def replacement(rec):
    """Identify the current receiver for display only. Never resume both sides."""
    sid = rec["sid"]
    seen = set()
    while (CODEX / "transfers" / sid).exists():
        if sid in seen:
            return None
        seen.add(sid)
        transfer = json.loads((CODEX / "transfers" / sid).read_text())
        if (not isinstance(transfer, dict) or transfer.get("state") != "accepted"
                or transfer.get("source") != sid or transfer.get("sources") != [sid]
                or transfer.get("cwd") != rec["cwd"] or transfer.get("provider") != "claude"
                or not isinstance(transfer.get("receiver"), str)
                or not ID.fullmatch(transfer["receiver"])):
            return None
        sid = transfer["receiver"]
    return sid if seen else None


def status(rec, live):
    sid = rec["sid"]
    if sid in live[0]:
        return "open"
    if (CODEX / "transfers" / sid).exists():
        target = replacement(rec)
        return "replaced by " + target if target else "held or transferring"
    if rec.get("reason") == "accepted predecessor":
        return "replacement record unavailable"
    notes = FLEET / "notes.tsv"
    if notes.exists():
        for line in notes.read_text().splitlines():
            fields = line.split("\t")
            if fields[0] == sid and (len(fields) < 3 or "hold" in fields[2].split(",")):
                return "held or transferring"
    if rec["name"] in live[1]:
        return "name in use"
    if any((folder / sid).exists() for folder in (
            FLEET / "hold", CODEX / "transfers", CODEX / "claude-stop", FLEET / "switch")
           ) or (FLEET / "switch" / (sid + ".then")).exists():
        return "held or transferring"
    cwd = Path(rec["cwd"])
    if not cwd.is_dir():
        return "checkout missing"
    log = CC / "projects" / re.sub("[^a-zA-Z0-9]", "-", str(cwd)) / (sid + ".jsonl")
    if not log.is_file() or not log.stat().st_size:
        return "transcript missing"
    return "warm" if time.time() < rec["cold"] else "cold"


def open_one(rec, dry, retry):
    sid, name = rec["sid"], rec["name"]
    state = status(rec, roster())
    if state not in ("warm", "cold"):
        raise ValueError(f"{name} is {state}")
    args = ["--workspace", rec["workspace"], "--account", rec["account"]]
    if state == "warm":
        cmd = [BIN / "cc-spawn", "--resume", sid, "--cwd", rec["cwd"], *args]
        if name.startswith("meiosim-"):
            cmd += ["--model", "claude-opus-5-6", "--effort", "medium"]
    else:
        # Cold sessions can only continue from a brief. Let cc-handover enforce
        # its own identity, workspace, hold and transfer rules.
        cmd = [BIN / "cc-handover", sid, "--new", "--window", "--claude",
               "--name", name, *args, "--why", "Continue from archived worker notes"]
    if dry:
        cmd.append("--dry-run")
    else:
        # A second request can arrive before the first pane appears on the roster.
        pending = ARCHIVE / f".opening-{sid}-{rec['saved']}"
        if retry and pending.is_dir():
            pending.rmdir()
        try:
            pending.mkdir()
        except FileExistsError:
            raise ValueError("launch already requested, check the roster before --retry")
        if read_record(ARCHIVE / (sid + ".json")) != rec or status(rec, roster()) != state:
            raise ValueError("archive or roster changed, recheck before --retry")
    print(f"{name}   {state}   {rec['account']}   {rec['workspace']}", flush=True)
    subprocess.run(cmd, cwd=rec["cwd"], stdin=subprocess.DEVNULL, check=True)


def main():
    parser = argparse.ArgumentParser(prog="cc-restore archived")
    parser.add_argument("worker", nargs="?", help="exact archived name or session ID")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    live = roster()
    records = []
    for file in ARCHIVE.glob("*.json"):
        try:
            record = read_record(file)
        except (OSError, ValueError, TypeError, KeyError):
            print(f"Cannot read {file.name}")
            continue
        if args.worker in (record["sid"], record["name"]) or (
                not args.worker and record["sid"] not in live[0]):
            records.append(record)
    if args.worker:
        if len(records) != 1:
            parser.error("no unique match, use a session ID from cc-restore archived")
        open_one(records[0], args.dry_run, args.retry)
        return
    if not records:
        print("No archived workers")
    for rec in sorted(records, key=lambda r: r["saved"], reverse=True):
        at = datetime.fromtimestamp(rec["saved"]).strftime("%d %b %H:%M")
        print(f"{at}  {rec['name']}  {status(rec, live)}  {rec['account']}  "
              f"{rec['workspace']}  {rec['sid']}")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"cc-restore archived failed: {exc}")
