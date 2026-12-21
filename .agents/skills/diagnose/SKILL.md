---
name: diagnose
description: Reproduce a difficult bug or slowdown, isolate its cause and prove the fix.
---

Start from the symptom the user described. Respect a diagnosis-only request.

1. Find one repeatable check that fails for that symptom. Try the closest
   existing test, replay captured input in a fixture or build a small harness.
   Pin time and seed where relevant. For intermittent failures report hits per
   run. For a slowdown measure a baseline. Show the failing observation.
2. Remove one input at a time until the remaining conditions explain when it
   fails. If reproduction is still missing, report what was tried and the
   smallest missing observation. Keep working on independent checks.
3. Share the leading explanations and a prediction that distinguishes each.
   Test the cheapest discriminating prediction first. Change one variable per
   probe. Keep temporary instrumentation identifiable and redact sensitive data.
4. When fixing is in scope, turn the reduced case into a regression test.
   See it fail before changing production code. After three unsuccessful fixes,
   revisit the assumptions and the test before patching again.
5. Rerun the original check and related cases. Remove probes, review the diff
   and look for the same failure elsewhere. Report before and after measurements,
   cause, and any outstanding cases. Keep unrelated fixes separate.
