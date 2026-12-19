# Shared input matrices

Both launchers read this directory. Each workbook contains a single numeric sheet named `Data`. No class labels, outcomes, formulas, personal metadata from the source workbooks or auxiliary sheets are needed. The observation order and the feature scale are preserved. Names such as `A525_K3_cI_dD` are study identifiers.

## Provenance

- **Families A and B**. Fourteen study matrices of six variables are provided with the project lead's permission to distribute them. The family labels describe experimental designs documented by Trejos Zelaya, Villalobos Arias, Murillo Fernández, Chavarría Molina and Fallas (2014), [Evaluation of optimization metaheuristics in clustering](https://doi.org/10.1109/IWOBI.2014.6913956). The historical generator has not been fully reconstructed. The archived coordinates, rather than newly simulated replacements, define these inputs.
- **Iris**. R. Fisher (1936), [Iris](https://doi.org/10.24432/C56C76), UCI Machine Learning Repository. Four features, species labels removed. The campaign copy differs from the corrected `bezdekIris.data` in rows 6, 18, 91 and 106 (one-based). The campaign values are preserved.
- **Glass**. B. German (1987), [Glass Identification](https://doi.org/10.24432/C5WW2P), UCI Machine Learning Repository. The ID and glass type are omitted.
- **WhiteWine**. P. Cortez, A. Cerdeira, F. Almeida, T. Matos and J. Reis (2009), [Wine Quality](https://doi.org/10.24432/C56S3T), UCI Machine Learning Repository. The 11 white-wine predictors are used. The quality score is omitted.
- **S1**. P. Fränti and O. Virmajoki (2006), [Iterative shrinking method for clustering problems](https://doi.org/10.1016/j.patcog.2005.09.012). Two coordinates, 5,000 points, 15 clusters. See the [University of Eastern Finland benchmark collection](https://cs.uef.fi/sipu/datasets/) and [OpenML dataset 42110](https://www.openml.org/d/42110), listed there under CC BY. Ground truth is excluded.

The UCI datasets are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Credit the original authors and identify changes when redistributing them. The license of the upstream code does not govern these matrices.

## Integrity

The 18 numeric arrays loaded by AcoParallel were compared element by element to the original campaign arrays, including row order. The seven inputs used by the second study had the same original workbook hashes as the primary inputs. Repackaging into one clean sheet changes the workbook hash.

[Inventory](inventory.csv) fields are `dataset`, row count `n`, column count `d`, cluster count `k`, current workbook `sha256`, numeric `values_sha256` and archived input `original_sha256`. For numeric hashes, concatenate little-endian IEEE 754 binary64 values in row-major order, without dimensions, separators, headers or labels. Run the `check` action to verify this representation.
