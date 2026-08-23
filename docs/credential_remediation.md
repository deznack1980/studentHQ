# Credential remediation: ODDS_API_KEY exposure

Status as of this pass. No credential values are printed anywhere in this
document or in any command output produced while writing it. Rotation itself
is the operator's action (per your instruction) and is not performed here.

## What happened (recap)

An Odds-API-style key was hardcoded in three places across this repo's
history:

1. `API_KEY.txt` (root), added in commit `1bb6670`, removed from tracking in
   `78b611e "Stop tracking API credentials"`.
2. `SportsModel/API_KEY.txt`, added in commit `a74dbe0`, also removed by `78b611e`.
3. `task_scheduler_setup.txt`, which — unlike the two files above — was
   **still tracked and committed with the literal key** until this session.

Redacted fingerprints (first 6 / last 4 characters only) tie #1 and #3 to the
same real key. All three are reachable from the current branch's history
(`git merge-base --is-ancestor` confirmed true for both `API_KEY.txt` commits).

## Remediation performed this session

- `task_scheduler_setup.txt`: the literal key was replaced with a
  `<your-odds-api-key>` placeholder and a comment pointing here. **This edit
  is in your working tree but not committed** — review and commit it
  yourself so you control exactly when the redacted version enters history.
- Re-scanned the entire current working tree (tracked and untracked files,
  excluding `.venv`/`.git`) for the same credential-literal pattern plus
  OpenAI-style (`sk-...`) and AWS-style (`AKIA...`) key shapes. **No hits.**
- Confirmed `config.py::_load_odds_api_key` is the only code path that
  produces an odds-API credential, and it exclusively reads
  `os.environ.get("ODDS_API_KEY")` — no file fallback, no default value, and
  it raises `ValueError` rather than proceeding if the variable is unset or
  contains whitespace. `odds_api.py` and everywhere else in the pipeline
  receive the key only via the `AppConfig` object this function produces.
- Added `tests/test_no_hardcoded_secrets.py` (4 tests, all passing):
  - scans every `git ls-files`-tracked file for the same credential-literal
    regex used to find the original two incidents, failing the build if one
    reappears anywhere in the repo, not just in the file that leaked it;
  - a direct regression test that `task_scheduler_setup.txt` specifically
    contains no 32-character hex string;
  - confirms `_load_odds_api_key`'s source never calls `open(...)` or
    `yaml.safe_load`, i.e. it structurally cannot read a credential from a file;
  - confirms calling it with `ODDS_API_KEY` unset raises, instead of silently
    falling back to something baked in.

## What was intentionally NOT done

- **Git history was not rewritten.** The two `API_KEY.txt` commits and the
  pre-redaction `task_scheduler_setup.txt` commits still contain the leaked
  key in history. Per your instruction, that's a separate, approval-gated step.
- **The key was not rotated by this session** — you said the operator will
  handle that.
- No attempt was made to validate whether the leaked key is still active
  (would require making a live request with an extracted credential; not
  done).

## Recommended git-history remediation procedure (documented, not executed)

Only do this **after** the key has been rotated — purging history is about
hygiene at that point, not urgency, since a rotated key makes the old value
worthless. Rewriting history is destructive and rewrites commit hashes for
every commit after the earliest affected one, so:

1. **Coordinate first.** If anyone else has cloned this repo, they will need
   to re-clone or hard-reset to the rewritten history after this runs — their
   existing clones will diverge irreconcilably otherwise.
2. **Back up first.** `git clone --mirror` the repo to a separate location
   before doing anything destructive, independent of your normal remote.
3. **Use `git filter-repo`** (the tool git itself now recommends over the
   older `filter-branch`/BFG combination) to strip the two known blobs:
   ```
   git filter-repo --invert-paths --path API_KEY.txt --path SportsModel/API_KEY.txt
   ```
   For `task_scheduler_setup.txt`, since the file must survive (only the one
   line should go), use `git filter-repo --replace-text` with a rules file
   containing the literal key value (kept locally, never committed) so the
   string is redacted from every historical blob rather than deleting the
   file outright.
4. **Verify** with a fresh `git log --all -p | grep` sweep (the same
   technique used to find these in the first place) that no historical blob
   still contains the old key.
5. **Force-push** the rewritten history only after steps 1–4, and only with
   explicit approval — this is exactly the kind of `push --force` action
   that needs your sign-off, not mine.
6. **Rotate again** if there's any doubt the first rotation happened before
   this cleanup — belt and suspenders, since the whole point of the cleanup
   is moot if the key is still live.

None of step 3–5 has been run. I'm stopping at the documentation step as
instructed.
