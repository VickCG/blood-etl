# Landing page

A static page for Blood ETL, rendered by a Blood program. It is a package of its own: the command line tool does not build it, depend on it or ship it.

Colors come from the shared Blood UI tokens (`ui.tokens`) and the markup from the official `html` package, both locked to Blood 0.0.28 in `package.lock`. The browser gets plain HTML, one stylesheet and a small script for the tabs and copy buttons. The page stays readable without the script.

## Build and preview

Needs Blood 0.0.28 and Clang 16 or later on Linux x86-64. Set `BLOOD` if the compiler is not on `PATH`. Run from the repository root.

```sh
site/build.sh
python3 tests/site_test.py site/dist
python3 -m http.server 8000 --bind 127.0.0.1 --directory site/dist
```

Open `http://127.0.0.1:8000/`. Another output directory can be given as `site/build.sh DIR`. The script replaces only the four files it generates, after a successful build. The site test needs git with the release tag.

Before handing over a change, run `blood lint` and `blood test` in `site`, and `python3 scripts/check_style.py` and `python3 scripts/check_layers.py` at the root.

## Hosting

Cloudflare serves the committed files in `dist` at `bloodetl.com` as a Worker with static assets, named `blood-etl`. The build machine has no Blood or Clang, so it compiles nothing: render the page locally, commit `dist` with the source change and push to `main`.

```sh
site/build.sh
python3 tests/site_test.py site/dist
git add site
```

The Worker is connected to the repository with root directory `/site/dist` and deploy command `npx wrangler deploy`, which finds `wrangler.jsonc` in the folder above. `dist/.assetsignore` keeps the temporary files of that run out of the upload. A change to the source without a new build leaves the published page unchanged.

## Content

The page advertises the release named in `src/links.blood`, not the working tree. When that tag changes, update the samples in `src/samples.blood`, run the commands shown on the page against the published archive and compare the output. `tests/site_test.py` names the same tag.

## Benchmark figures

The numbers live in `src/evidence.blood`. `published_evidence` returns one method and a list of comparisons with DuckDB. The stat row at the top, the charts, the ratios and the table are all computed from them, so no layout change is needed.

The current figures come from `docs/benchmarks.md` at commit `38b5628`, built from the `v0.1.0-alpha.2` source. To replace them:

1. Check the commit that was measured, that both tools did equivalent work, the machine limits and that every output matched.
2. Change `baseline_comparisons`, `baseline_method` and `EVIDENCE_COMMIT`. Keep `notes` honest about cases where Blood ETL ties or loses.
3. Change `EVIDENCE_COMMIT` in `tests/site_test.py`, which compares the page with the raw report.

A comparison with an empty field, a zero or unmatched outputs is left out. When none is left, or the method has no HTTPS link, the Performance section, its links and the measured figures disappear.

## What the page may claim

The system diagram shows what the release reads and writes. PDF, Word and API sources are drawn as needing an extraction step of your own, because Blood ETL does not read them.
