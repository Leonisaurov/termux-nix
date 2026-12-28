# POST-RELEASE ledger

## POST-RELEASE-001 — partial cross-source broken closure

- **State:** fixed on a dedicated branch; focused CI pending. No release or catalog was changed.
- **Starting point:** authenticated `Leonisaurov/termux-nix`, clean `main` at `0e6b689d757985cc84cf03f33d6fa2ef6a730006`.
- **Observed failure:** scheduled `repo-sync` run `51324933075` (2026-12-23, `1d0752dd21984e018985982a60a285fda37442c0`) failed at `repo-pilot plan` for `termux-tur/libllvm-classic-flang`, whose dependency was outside allowed sources. Its `--partial` filter covered only the target source, so an unrelated cross-source broken closure aborted the whole plan.
- **Correction:** `scripts/repo-pilot.py` preflights each requested seed in partial mode and excludes a seed whose transitive dependency graph reaches a broken cross-source package or a target-source package already isolated. Independent seeds continue. Other invalid closures still fail closed.
- **Reproduction and checks:** synthetic `termux-root -> termux-x11/xapp-wrapper -> broken termux-x11/xapp`; strict plan fails; `repo-pilot.py plan --partial --json` succeeds with only the independent root seed and no `repo_deps`. `python3 -m unittest tests.test_repo_pilot -v` → 28 OK.
- **Next action:** observe the next ordinary `repo-sync` schedule and inspect the `tur-on-device` plan. Do not dispatch the publishing workflow or run a TUR drain as part of this fix.
