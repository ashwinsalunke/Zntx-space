# Scientific vision fixtures

| File | Origin and terms | SHA-256 |
| --- | --- | --- |
| `methylxanthines-2016-fig1.png` | Figure 1 from J. P. Monteiro, M. G. Alves, P. F. Oliveira and B. M. Silva, *Molecules* 21, 974 (2016). Copyright the authors, CC BY 4.0. Original publisher PNG. [Article and figure](https://www.mdpi.com/1420-3049/21/8/974#fig1) · [License](https://creativecommons.org/licenses/by/4.0/) | `b82c6f981362ae3c618541bfd6ae471f5a36c4e71c11b5039320100376164078` |
| `caffeine-molecules-2024-fig1.jpg` | Figure 1 from T. Kupka et al., *Molecules* 29, 4382 (2024). Copyright the authors, CC BY 4.0. Original JPG of 3D molecular depictions for negative testing. [Article](https://www.mdpi.com/1420-3049/29/18/4382#fig1) · [License](https://creativecommons.org/licenses/by/4.0/) | `94a2caeb6902676b8c3b1c291579d6830f515a9ac377071ccb46e7ce58c8905d` |
| `gistemp-annual-mean.png` | NASA Goddard Institute for Space Studies, GISTEMP v4. Original public scientific chart, retrieved December 4, 2026. [Graph](https://data.giss.nasa.gov/gistemp/graphs_v4/graph_data/Global_Mean_Estimates_based_on_Land_and_Ocean_Data/graph.png) · [NASA media guidelines](https://www.nasa.gov/nasa-brand-center/images-and-media/) | `2238a7b78b22af8ea1e44951bc6b3d04da21b8324c3caa1e7ed71503576eb1ac` |
| `gistemp-annual-mean.csv` | Matching NASA GISS source data. The benchmark uses the annual mean column. [Underlying data](https://data.giss.nasa.gov/gistemp/graphs_v4/graph_data/Global_Mean_Estimates_based_on_Land_and_Ocean_Data/graph.csv) | `131b1904251cff3f95f5b7076f2394d0731bfadb5eac99c35bc5d51c68db058d` |
| `synthetic-calibration.pdf` | Repository-created vector calibration chart. The generator in `scientific-service/tests/test_vision.py` specifies the four points and printed axis ticks. | `8aa7f2b105f8d0e9794b4b5a388620b2224037171ea015eb3cb0bce9a5850037` |

The methylxanthine reference compares the four labeled compounds and the drawn methyl positions against these public identity records. The licensed panel contains no assigned stereocenters. The synthetic pair in `scientific-service/benchmark_vision.py` contains independently specified SMILES for aspirin and a stereospecified lactic-acid isomer.

| Panel | Reference InChIKey |
| --- | --- |
| [Caffeine](https://pubchem.ncbi.nlm.nih.gov/compound/2519) | `RYYVLZVUVIJVGH-UHFFFAOYSA-N` |
| [Theobromine](https://pubchem.ncbi.nlm.nih.gov/compound/5429) | `YAPQBXQYLJRXSA-UHFFFAOYSA-N` |
| [Theophylline](https://pubchem.ncbi.nlm.nih.gov/compound/2153) | `ZFXYFBGIUFBOJW-UHFFFAOYSA-N` |
| [Paraxanthine](https://pubchem.ncbi.nlm.nih.gov/compound/4687) | `QUNWUDVFRNGTCO-UHFFFAOYSA-N` |
