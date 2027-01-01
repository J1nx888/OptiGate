# Safety scanning models

The models safety scanning runs on the phone (design note 4.9 and section 6): where
each comes from, how it's converted, and how a set ships. The model files
never go into git: they live as the assets of a release (`models-N`), and
`shipped.json` pins each one by size and SHA-256. Public installs download
them from the public repository's release; the models' licences
and what was changed in each are in
`android/app/src/main/assets/safety/models-licenses.txt`, which the app
carries and the release attaches as `MODEL-LICENSES.txt`.

| File | Role |
|---|---|
| `sources.txt` | Every upstream file, pinned to a revision and a SHA-256 |
| `convert.py` | Downloads the sources, converts them to ONNX, checks each conversion against the original, and writes the phone's files with a manifest (needs PyTorch) |
| `signs.txt` | The conversation filter's warning signs: general descriptions, embedded once by `convert.py` |
| `ship.txt` | Which converted files ship, and where: `apk` (inside the app) or `box` (served by the box to the phone) |
| `shipped.json` | The release that holds the files that ship, with each file's size and SHA-256 (written by `release.py`) |
| `release.py` | Uploads a converted set as a new release and writes `shipped.json` |
| `fetch.py` | Downloads the files that ship from the release, refusing any that doesn't match `shipped.json` (CI uses it for the APK; `setup.sh` for the box). The public repository's release unless `--repo` or `GITHUB_REPOSITORY` names another; a token only when there is one |
| `install_box.py` | Puts the box's files into the running dashboard's models volume, each named by its SHA-256 |
| `words.py` | Builds the app's word list (`android/app/src/main/assets/safety/words.txt`) from the open lists pinned in `word-sources.txt`, without the entries in `word-drops.txt` |
| `check_upstream.py` | Says which models have a newer version upstream than `sources.txt` pins |

## Where each file goes

- **The APK** carries the `apk` files: CI runs `fetch.py --where apk` before
  Gradle, and the build refuses to run without them.
- **The box** serves the `box` files from its `optigate_models` volume
  (`GET /managed/api/v1/safety/models/<sha256>`), only the ones the
  volume's own `shipped.json` names (`install_box.py` writes it there after
  the files), only as shipped, and only to an enrolled phone with scanning
  on. The phone checks each file against the SHA-256 its own app
  pins, so a wrong file is refused even if it comes from the box.

## Updating a model

When a maintainer publishes a new version, the update goes through these
steps; nothing changes on a phone until the last ones.

1. **See what's new:** `python -I safety-models/check_upstream.py` lists
   each source with the newest upstream version.
2. **Pin the new version:** in `sources.txt`, change the revision and set
   the SHA-256 to `-`. `convert.py` prints the hash it got; write it in.
   Check the new version's license and card (design note section 6), and
   update `models-licenses.txt` (`tests/test_safety_models_scripts.py`
   checks every shipped model's source and revision are named there).
3. **Convert:** in a venv with the conversion's packages (Python 3.12,
   `torch` and the list in the internal experiment notes),
   `python -I safety-models/convert.py --out <folder outside the repo>`.
   It stops if a conversion drifts from the original. Read its `check`
   lines, and run the phone self-check against the new `golden.json`.
   `--golden-only` rewrites just `golden.json` and its manifest line, for
   the files already built (a model newly shipped, or new test texts).
4. **Release:** `python -I safety-models/release.py --tag models-<next> --built <out>/phone --repo <owner/name>`
   uploads the files in `ship.txt` as a new release (signed in to `gh` as
   the owner) and rewrites `shipped.json`. An older release is never
   replaced. A release in a private repository reaches the public one
   with the next public code release, which copies the set it names.
5. **Pull request** with `sources.txt`, `shipped.json` and anything the app
   needs for the new model; CI builds the APK with the new `apk` files.
6. **Box first, then the app.** `./setup.sh` does this step when the box's
   set isn't the checkout's and the release is in the public repository.
   By hand: on a PC, `python -I safety-models/fetch.py --where box --out <folder>`
   (`--repo` for a release not yet public);
   copy the folder to the box; there, from the checkout,
   `python3 safety-models/install_box.py --from <folder>`; the box serves
   the new set at once, no rebuild needed. Only then sign and upload
   the new app: a phone that updates downloads the new `box` files at once.
   On the test VM first, as always.

## Notes

- `install_box.py` removes files the current set no longer names: the box
  serves only what it ships.
- The box reads its set from the volume, so a running box doesn't need
  this folder; only building, publishing and installing a set do. The model
  files themselves live in a release, not in git.
- A converted file differs from its upstream source, so a model's release
  file has its own SHA-256 (in `shipped.json`), not the source's.
- The spike's phone run (the internal experiment notes) pushes the same files
  over adb.
