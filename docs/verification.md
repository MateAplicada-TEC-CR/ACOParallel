# Verification and recovery

- `python -B run.py primary check` and `python -B run.py replica check` validate the bundled sources, workbooks, numeric values, schedule and local hardware. No optimizer is run by these commands.
- `python -m unittest discover -s tests -v` checks schedule sizes, common row order, seed grids, the warm-up boundaries, sibling assignments on synthetic CPU maps, invalid masks, inertia and atomic state replacement.
- `python -B run.py primary smoke` exercises 14 scheduled trials across V2, R1, H1 and Q1. The replica smoke test uses nine trials plus two HT trials when available. Warm-ups are additional.
- To compare the bundled source with an exact upstream checkout, run two smoke tests in different output roots using the same profile. Pass `--original` to the second command. Match runs by `run_id` and compare iterations, inertia and labels. Time, process IDs, system metrics and session identifiers vary.
- A completed trial is accepted only after checking its labels, cluster count, process count and independently recomputed inertia. Compare `inertia` with `recomputed_inertia` using tolerance 1e-12 times the maximum of one and the absolute recomputed value. The original algorithm reports the mean within-cluster sum of squares per point.
- Upon resuming, the launcher checks protocol consistency, completion record hashes and label hashes. Failed or interrupted attempts are preserved. The next attempt gets a new directory. If an existing checkpoint is corrupt, preserve that output for inspection and use a fresh output root.
- Protect the measurements from competing workloads and synchronized writes. Never run both profiles concurrently for formal measurements. Power and sleep requests are recorded at startup. They do not continuously monitor thermal conditions or prevent user-initiated sleep.

## Which revision is being measured?

`upstream/source.json` records the exact public revision and the SHA-256 hashes of the 18 upstream and English source modules. Use the unmodified upstream option for literal source identity. The native Git field can describe a containing checkout or be unknown when the code was extracted from a ZIP. Use the verified package manifest and the selected source variant recorded in `protocol.json` for provenance.

`SHA256SUMS` covers the runner, instrumentation, plan, inputs, Python package, provenance manifest and dependency lock. It excludes generated output, tests, documentation and convenience launchers. To create a separate experimental design, preserve this release intact and identify the modifications as a new protocol.
