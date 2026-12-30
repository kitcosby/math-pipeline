# math-pipeline

The mathematical pipeline: a staged calculation queue between the
workstation (this VM) and the Lampy host, used for all of Kit Cosby's
mathematics compute — R Theory verification work in particular.

Jobs are staged as rows in a PostgreSQL queue (`calc_jobs`) on the host,
executed there by a small runner, and read back verbatim. Nothing is
computed locally on the workstation side; the client only stages and
collects.

## Pieces

- **pipeline_client.py** — the client. Stages jobs (kinds: `wolfram`,
  `python`, `sage`, `sql`), waits on them, and returns results. Staging
  is idempotent via a per-job `stage_token`. Every job carries a
  `requested_by` attribution. Exit code 3 from the transport means
  TRANSPORT_ERROR — the route failed; it is never a result.
- **runner.py** — the host-side worker (runs under supervisord in the
  Lampy distro). Claims queued jobs FIFO, executes each on the local
  engine for its kind — WolframScript (licensed Wolfram Engine),
  Python 3 (sympy), SageMath 9.5, or psql against a named database —
  and lands the full output back on the job row.
- **wolfram_dispatch.py** — direct Wolfram Language dispatch to the
  licensed engine on the host, for work that doesn't need the queue.
- **lie_dispatch.py** — the LiE leg. LiE is deliberately not a queue
  kind: proof-grade LiE results run on both LiE engines (desktop and
  native) and count only when both outputs agree verbatim.

## Rules of the road

- Results are reported exactly as the engines return them; a transport
  failure is reported as a failure, never substituted with a local
  computation.
- Statuses in the research program are scoped PROVED / CHECKED /
  ASSERTED / INCOMPLETE / FAILED, and a pipeline result is evidence for
  a status — never the status itself.
