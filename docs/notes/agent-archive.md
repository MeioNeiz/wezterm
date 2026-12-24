# Archived worker tabs

Run `cc-fleet --archived` or `cc-restore archived` to see names, status, account,
workspace and exact session IDs. This list covers native Claude workers saved by
the MeioSim cleanup timer. It is separate from shutdown snapshots.

    cc-restore archived meiosim-druid-next --dry-run
    cc-restore archived meiosim-druid-next

Use the ID if a name is ambiguous. A warm restore opens the original conversation
without submitting a prompt. Assign the next task once the roster confirms the
session. A cold restore uses the normal Claude handover from the saved transcript.
Normal transfer acceptance and holds still apply. Neither path recreates a shell
job. The original checkout and transcript must still exist.

Pending launches are guarded against a second click. Check the roster, original
workspace and any pending transfer before using --retry after a failed launch.
T3 application threads remain managed in T3. The PC does not write to its database.

The ten-minute chat delay renews on direct prompts. A fleet message beginning
with the standard [from NAME] prefix no longer counts as typing by the owner.
Verify with hooks/cc-context-nag.sh --test and python3 -B tests/archive.py.
