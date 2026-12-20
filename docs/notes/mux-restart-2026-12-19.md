# GUI restart on 19 December, 02:51 UTC

The 02:45 snapshot for run `1797632793` lists 14 agents. All 14 transcripts
are on disk. GUI 8956 logged a 134-second WSL share read and stopped logging
at 02:47:51. The reason it exited is unknown. GUI 30640 started around 02:48
with a fresh SSH connection. Its CLI responds. WSL-SSH uses the GUI mux
with SSH multiplexing disabled to preserve pane IDs.

Only `meiosim-review-host` matched a previous thread in the live roster.
`wezterm-coord` completed its turn at 02:47:33. Three absent MeioSim threads
had no recorded completion, `codex-9e305e`, `meiosim-judge-check` and
`meiosim-reach-check`. Verify current ownership and any replacement work
before authorised recovery. No sessions were changed.

## MEIO-RECOVERY follow-up

The shared-server thread `01a28c11-c10d-7932-8e8b-003e25bbcf40` continued
after pane 29 disappeared. Its transcript records the message to pane 9.
Pane loss alone cannot establish that a thread stopped. The accepted lead
resumed on the same UUID in pane 18 and owns worker reconciliation. Leave
those sessions and assignments alone. The reported review files are
`review.html` and `review.pdf` in
`/home/jmu/Projects/MeioSimEngine/docs/notes/meiosim-hunter-audit/`.

For recovery testing, reproduce the reported 69-second status refresh,
check inherited pane 35 against actual pane 29 and test the `ESC(B`
sequence on a dim placeholder in the `--idle` check. Keep draft protection.

At 02:51 the peer pasted the message with automatic submission. It remained
in the editor through a second send and a separate Enter attempt. The turn
arrived at 02:55:17. With two GUI sockets, Windows interop consumed piped
Enter during tasklist discovery. Redirected both Windows probes from
/dev/null. The regression failed before the fix and passed afterwards.
All 14 bridge checks and the messaging and prompt guard cases passed.
Read-only Windows discovery with a substitute receiver also preserved
Enter and arrow bytes. No live pane was used for testing.

## Resume check at 03:29 UTC

Run `1797648484` saved this thread idle in pane 9 after the Enter fix.
The same UUID registered in pane 34. Both installed wrapper links still
resolve to this checkout. All 14 bridge checks, messaging and prompt guard
passed again, along with Bash syntax, ShellCheck and diff checks.
No background job needed restarting. The read-only host bridge check
timed out after two seconds. Live delivery remains unverified. Leave
fleet recovery to the existing owners.
