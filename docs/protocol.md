# Measurement protocol

## What the two programs share

Each row of [the schedule](../plans/schedule.csv) represents one trial. Read it in file order. For a given profile include its own rows and all `both` rows. There are 7,448 distinct schedule rows, 2,244 of which appear in both campaigns. The main block of the replication profile uses A105_K3_cI_dI, Iris, A525_K3_cI_dI, A525_K7_cI_dI, B1050_K7_cD_dD and S1. Affinity tests add B2100_K7_cD_dD.

| Block | Stage | Primary | Replica | Design |
| --- | --- | ---: | ---: | --- |
| V2 | Calibration | 540 | 0 | Sequential, seeds 5001–5030 |
| V2 | Main | 6,300 | 2,100 | Seven modes, seeds 1001–1050 |
| R1 | Resources and controls | 84 | 0 | Three matrices, seven modes, seeds 1001 and 1002, monitoring on/off |
| H1 | Affinity and controls | 144 | 144 | Four matrices, three placements, 10 traced seeds plus two control seeds per placement |
| Q1 | Paired reruns | 300 | 0 | Three matrices, sequential and one parallel mode, 50 paired seeds |
| HT | Sibling threads | 0 | 80 | Four matrices, two placements, 10 paired seeds, eligible systems only |

`p=0` uses SequentialACO. Positive values (1, 3, 6, 8, 12, 24) specify the number of worker processes in ParallelCoordinator, excluding the coordinator. Even one worker uses the parallel API. Process count is not a count of physical cores. Each trial starts a fresh interpreter and uses the Windows spawn method. Numerical libraries are limited to one thread.

Both profiles use 48 ants, alpha 0.25, beta 2.5, Q 250, rho 0.5, ten consecutive iterations without strict improvement, and no k-means refinement. The remaining parameters are explicit in [trial.py](../campaigns/trial.py). The wall timer surrounds the public `run` call. Pool creation, shutdown and in-call instrumentation are included. Input loading, launcher progress, recomputation of inertia and the final export are excluded.

## Warm-up and order

Before the first pending V2 or R1 run per dataset and stage, time a sequential warm-up. If it takes less than 10 seconds, perform five warm-ups in total. From 10 to less than 120 seconds perform two. Otherwise perform one. The decision interval starts after input loading and ends after inertia verification. Calibration uses sequential runs with seeds from 4999 downwards. Main and R1 use p = 0, 1, 3, 6, 8 with seeds from 999 downwards. R1 profiles and controls share the warm-up sequence. Resuming repeats warm-ups for the pending group. H1, Q1 and HT have no dedicated warm-ups.

The timing analysis of the main stage uses the 49 balanced seeds 1002–1050, in seven consecutive cycles of seven seeds. The compactness analysis retains all 50 seeds. The plans preserve seed 1001. The trials and warm-ups are separate. Reusing a seed across machines or blocks does not increase the number of independent observations.

## Affinity and resources

Windows must expose a single logical processor group, two efficiency classes, unrestricted affinity and at least seven available P and six available E cores. The first P core hosts the sequential run or pinned coordinator. Main parallel runs remain unpinned. H1 and HT reserve both threads of that coordinator core when present.

- `6p` places six workers on six distinct P cores.
- `6e` places them on six distinct E cores.
- `6free` makes the other logical processors available to all six workers.
- `6ht` places them on paired threads of three P cores. The two sets of three P cores alternate according to the seed. Each set is used five times across ten seeds. The HT comparison keeps Hyper-Threading enabled.

Worker identity and affinity are checked before dispatch. Traces record pool startup, task execution and the observed logical processors. R1 targets 50 ms between samples. Windows Job Objects provide CPU accounting where available. Otherwise the sampled process tree yields a lower bound. R1 controls disable this sampling. Q1 reruns the original pairs for S1 (24), A525_K7_cI_dI (12) and Glass (8).

## Generated files

Each campaign writes to its own `formal` or `smoke` subdirectory. Every successful trial has an immutable attempt directory and a completion marker. `runs.csv` is rebuilt on exit, pause and resume. The CSV includes dataset, seed, configuration, elapsed time, iterations, inertia, recomputed inertia and resource fields where applicable.

The `sessions` directory records CPU topology, initial power state, memory and idle-sleep requests. `protocol.json` identifies the software, machine, source variant and plan. `runs/<run_id>/<attempt>/` contains requests, partitions, labels, measurements and any traces. Raw requests contain local paths. Keep generated output private unless separately reviewed. This distribution contains no historical observations or fitted thresholds.
