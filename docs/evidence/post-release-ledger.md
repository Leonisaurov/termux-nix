# POST-RELEASE ledger

## POST-RELEASE-001 — partial cross-source broken closure

- **State:** fixed on a dedicated branch; focused CI pending. No release or catalog was changed.
- **Starting point:** authenticated `Leonisaurov/termux-nix`, clean `main` at `0e6b689d757985cc84cf03f33d6fa2ef6a730006`.
- **Observed failure:** scheduled `repo-sync` run `51324933075` (2026-12-23, `1d0752dd21984e018985982a60a285fda37442c0`) failed at `repo-pilot plan` for `termux-tur/libllvm-classic-flang`, whose dependency was outside allowed sources. Its `--partial` filter covered only the target source, so an unrelated cross-source broken closure aborted the whole plan.
- **Correction:** `scripts/repo-pilot.py` preflights each requested seed in partial mode and excludes a seed whose transitive dependency graph reaches a broken cross-source package or a target-source package already isolated. Independent seeds continue. Other invalid closures still fail closed.
- **Reproduction and checks:** synthetic `termux-root -> termux-x11/xapp-wrapper -> broken termux-x11/xapp`; strict plan fails; `repo-pilot.py plan --partial --json` succeeds with only the independent root seed and no `repo_deps`. `python3 -m unittest tests.test_repo_pilot -v` → 28 OK.
- **Next action:** observe the next ordinary `repo-sync` schedule and inspect the `tur-on-device` plan. Do not dispatch the publishing workflow or run a TUR drain as part of this fix.

## POST-RELEASE-002 — fresh Pacman comparison

- **Run:** `m22-pacman` workflow `52211616271` on reviewed ref `f63fac9e`, one metadata-only dispatch; both architectures succeeded and all 10 signed sources verified. No production secrets, package publication, or conversion/build/install occurred.
- **Result:** union Pacman-only packages: none (x86_64 `apt_only=148`; aarch64 `apt_only=147`). `v4l-utils` is Pacman-main-only but APT-root-present on both architectures. Selective-import plan empty (`selected_packages=0`, `reused_catalog_refs=0`); the earlier `wireshark-qt` candidate is no longer union-exclusive.
- **Evidence:** artifacts `18017285372` (x86_64) and `18016631304` (aarch64); detailed digests and scope in `docs/M22-PACMAN-16K-REPORT.md` §3.
- **Next:** no Pacman import now. On a later index refresh, only inspect and stage a package when it is genuinely union-exclusive; check verified dependency closure/ABI and reuse catalog references before any separately authorized package qualification.
