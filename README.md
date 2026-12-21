# ACOParallel

[MIT License for software](LICENSE) · [Data sources and terms](data/README.md)

This repository is a product of our joint research on ant colony optimization (ACO) for data clustering. We studied how the number of processes affects execution time and cluster compactness on hybrid CPUs.

The research team affiliated with the **School of Mathematics at the Instituto Tecnológico de Costa Rica (TEC)** and **Julio Josué Varela Venegas**, a student research assistant on the project, jointly publish this repository.

The team provided the sequential ACO algorithm for data clustering. Varela Venegas was responsible for its parallel implementation in [AcoParallel](https://github.com/Jjvv21/AcoParallel).

## Reproducing the experiments

This repository provides the experimental protocols, 18 shared input matrices and an English edition of AcoParallel 0.1.0. The two Windows campaigns use one [dataset inventory](data/inventory.csv), one execution engine and one [ordered schedule](plans/schedule.csv). Measurements are generated on your computer and are excluded from this repository.

| Entry point | Reference system | Matrices | Scheduled runs |
| --- | --- | ---: | ---: |
| [Primary.cmd](Primary.cmd) | Intel Core Ultra 9 275HX, 8 P + 16 E | 18 | 7,368 |
| [Replica.cmd](Replica.cmd) | Intel Core i7-14700, 8 P + 12 E, two logical threads per P core | 7 | 2,324 |

The replication profile uses a subset of the primary matrices. It runs 2,244 trials when the processor lacks the six required pairs of logical threads. The program reports the omission and never substitutes other cores for the HT block.

**Verifying the R9 supplement?** Download the [repository ZIP for revision `b8e682f`](https://github.com/MateAplicada-TEC-CR/ACOParallel/archive/b8e682fb62e8c366220c3bf77ac3ffe28446097e.zip) and pass it to `Verificar.py --repo`. The verifier checks the exact files cited in the article, including the README.

## Quick start on Windows

1. Install 64-bit CPython 3.12 with the Python launcher. Download the repository as a ZIP and extract it to a short local path outside any synchronized directory.
2. Double-click **Primary.cmd** or **Replica.cmd**. The first launch creates a local virtual environment and installs packages from the pinned, hash-checked requirements. If the launcher is unavailable, set `PYTHON312` to your Python executable.
3. Choose **1** to check the code, inputs and hardware, then **2** for the short test. Smoke tests have their own output directories.
4. Choose **3** to start or resume the formal campaign. To pause, open the same launcher a second time and choose **4**. Allow the current trial to finish. To resume, choose **3** again.
5. Choose **6** to open the output directory. Find the completed measurements in `formal/runs.csv`, the raw records under `formal/runs/` and the excluded warm-ups under `formal/warmups/`.

Use one campaign at a time on a machine reserved for timing. Stay on external power, record the selected power plan and keep the lid open. Allow sufficient disk space. The reference platforms used Windows 11, Python 3.12.11 and the Turbo plan on the primary machine, and Python 3.12.10 and the Balanced plan on the replication machine.

## Command line

Run these commands from the repository root. Use the same environment for each resume.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B run.py primary check
.\.venv\Scripts\python.exe -B run.py primary smoke
.\.venv\Scripts\python.exe -B run.py primary run
```

Replace `primary` with `replica` for the other design. Actions are `check`, `smoke`, `run`, `pause` and `pause-smoke`. To run a bounded batch, add `--limit 2`. Use `--output D:\AcoRuns` for a fresh output root and supply the same root to pause or resume. Launching a completed plan verifies existing records and does not repeat them.

## Software provenance

Julio Josué Varela Venegas published [AcoParallel](https://github.com/Jjvv21/AcoParallel) under the [MIT license](upstream/LICENSE). The study used [commit cd13ddc3ed3b](https://github.com/Jjvv21/AcoParallel/tree/cd13ddc3ed3bccad21b05f38aab75912d4379f93). The bundled [English source tree](upstream/src/acoparallel) contains all 18 Python package modules. Comments, docstrings and human-readable messages were translated. The search, seeding, stopping rule and numerical operations were retained. The external campaign runner implements the measurement protocol.

To use the **unmodified upstream source**, extract the [exact upstream revision](https://github.com/Jjvv21/AcoParallel/archive/cd13ddc3ed3bccad21b05f38aab75912d4379f93.zip) outside this repository. Pass the extracted directory containing `src` to `--original`. Both profiles support this option. An archive avoids Git's automatic line-ending conversion.

```powershell
.\.venv\Scripts\python.exe -B run.py replica check --original D:\AcoSource
.\.venv\Scripts\python.exe -B run.py replica smoke --original D:\AcoSource --output D:\OriginalRuns
```

Each module is checked against [source.json](upstream/source.json). The package's own CLI uses other defaults. Use `run.py` or the Windows launchers for the study protocols.

- [Experimental design and output fields](docs/protocol.md)
- [Data provenance and numeric checks](data/README.md)
- [Verification and recovery](docs/verification.md)

## License

The [MIT License](LICENSE) covers all software in this repository, including the AcoParallel implementation, the two campaign runners, the Windows launchers and the tests. The bundled AcoParallel library retains [Julio Josué Varela Venegas’s original MIT notice](upstream/LICENSE).

The software license excludes the data, including the 18 input matrices, their inventory and the campaign schedule. See [data sources, attribution and terms of use](data/README.md) for the conditions that apply to each dataset.
