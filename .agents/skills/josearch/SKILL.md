---
name: josearch
description: Research a project decision with the josearch CLI, reusing existing findings and recording sources, limitations and evidence.
---

Start before external research in a project with a research store. Run
`josearch status`, read `research/index.md` and the relevant area page, then
`josearch find "topic"` and `josearch show SLUG`. Check `josearch seen URL`
before fetching. Reuse current evidence and identify the gaps.

For a lookup, report the answer with sources. For new research in the store:

1. Choose the question and decision it informs. For a new one run
   `josearch new question SLUG "Question?" --area AREA`. List what would
   disprove the leading answer. Use the project's declared areas and tags.
2. Log each search with `josearch search "query" --where web --for SLUG --new N`.
   Use `lead` or `skip` with reasons for deferred or rejected sources.
   Change angle when repeated searches stop finding independent evidence.
3. Capture permitted evidence before quoting. Check the actual source, version
   and date. Use `josearch add-raw SOURCE FILE --url URL` for a saved extract,
   or `snap` for scoped code. Check command help before using network or browser
   integrations. Keep secrets, private sessions and unrelated files out.
4. Scaffold with `josearch new source SOURCE "Title" --url URL --kind docs --for SLUG`
   using the appropriate kind. Fill the template. Give each finding a stable
   ID, a declared tag and a short verifiable excerpt where permitted. Separate
   observations, vendor claims and inference. Record common origins, limitations
   and what remains unread. Save each source as you go.
5. Revise the answer and disagreements. Cite individual findings such as
   `[[source#^f1]]`. Preserve prior claim IDs and mark superseded claims.
   Run `josearch build`, resolve errors and inspect `josearch show SLUG`.
   Put the adopted decision in the project notes. Link primary sources in chat.

Use `josearch init` only when creating a store is in scope. If the CLI is
unavailable, use the existing index and plain files, report the missing check
and leave generated files alone.
