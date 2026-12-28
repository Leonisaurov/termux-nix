# Workstream C — Transactional state & recovery (2026-12-28)

Baseline: `296fedf993bc6a180eed4ad15759d2a0d5e8280b`
Branch: `fix/audit-transactional-state-recovery` (separate worktree, not merged to
`main`; no release/cache/Pages changes).

## Disposition matrix

| ID | Disposition | Summary |
|---|---|---|
| REL-003 | FIXED (local) | `profile_links_restore` returns failure; transaction branches no longer discard rollback rc with `\|\| true` claiming "not modified": on restore failure cleanup is skipped, evidence kept, explicit diagnostic. Hook `restore_on_failure` returns 1 when nothing restored; activation branch falls back to previous generation. |
| H-001 | FIXED | `CmdProfileRollback` acquires `<profile>.lock` before `switchGeneration`, held across hook activation (env flag avoids self-deadlock); hook skips fd7 when already locked. Native build SUCCESS in CI (52250124940). Runtime contract tests (fake nix emulating the patched sequence, real hook+engine): completes without deadlock, competitor flock blocked during engine, lock free afterwards, fd7 fallback and external-flag routes covered (5 tests). |
| H-002 | FIXED | `$PROFILE.lock` is always flock-held when flock exists, including legacy dir mode (dir mode replaces only the state lock). Without flock, profile-mutating legacy ops fail closed instead of falsely exporting `TERMUX_NIX_PROFILE_LOCKED=1`; `pkg update` (non-mutating) may use dir state lock with flag=0. Dir-lock reclaim/release hardened (ownership-checked, rename-based). |
| H-003 | FIXED | Generation-consistency contract: missing engine fails after restoring previous generation (no silent success); `activation.current` and `maintenance.migrated` published atomically with checked errors; `cmd_activate` dies on profile/`activation.current` mismatch with active journal (explicit `--generation` overrides); post-activation profile==marker==generation verified in hook and wrapper; `TERMUX_NIX_PROFILE` exported to maintenance. maint-compat journal mixing fix retained. |
| H-004 | FIXED (local) | Manager writes atomic; pkg backup tmp+mv verified; switch verifies shim hash instead of manager+journal presence; interrupted apt-restore completes idempotently both directions; commit order pkg → manager → journal removal. |
| H-005 | FIXED | `sync_own_tools` stages all payload files first, checks every copy/move, removes stale helpers only after staging succeeds, publishes nix/etc atomically, fails closed when profile exists but cannot load. `install_self()` now follows the same staged/verified contract and preserves the live script on failure; secondary sync failure after auto-update reactivation dies instead of warning. Multi-file atomicity remains per-file rename after full staging (no generation swap). |
| H-007 | FIXED (local) | Compact refuses malformed (!=5 fields) lines leaving journal untouched (Python+bash parity); fsync temp+dir on compact/replace; torn final line sanitized before delta append; record writes fsynced. |
| H-008 | FIXED (local) | Pending tx journal (`tx.json`) under env lock with before link/links/spec/history; recovery on next entry; first-apply failure removes created profile; no-op spec change appends history; rollback mismatch restores prior link; parent-dir fsync. |
| PERF-005 | PARTIALLY FIXED / DEFERRED to Workstream E | Original mechanism (multiple intermediate Nix profile mutations during dependency reconciliation in the hook's closure plan: remove then add, intermediate generations cleaned up afterwards) is NOT corrected here — only the visible-generation cleanup that predated this branch exists. Shim-rewrite idempotence (`write_maint_shims` skips identical shims) is a separate small optimization, not the PERF-005 mechanism. Broad profile-mutation reduction owned by Workstream E. |
| TN-001 | FIXED | maint-compat skips inactive/non-dict manifest elements, guards non-list/str storePaths. |

H-006 (activation-cache index-validation bypass): not reopened, per instructions — refuted previously; no cache changes.

## Lock hierarchy / invariants

1. `termux-nix` (pkg): `$PROFILE.lock` (flock fd8, inode+empty check) → `$STATE_DIR/lock.flock` (fd9); exports `TERMUX_NIX_PROFILE_LOCKED=1`.
2. Native `nix profile add/remove/upgrade/rollback` (patch 0008): same `$PROFILE.lock` held across mutation + hook, unless caller already holds it.
3. Hook: state `lock.flock` (fd8); rollback fd7 `<profile>.lock` only when caller does not already hold it.
4. Activation engine: `activate.lock` (fd6) innermost.
5. Env profiles: per-env `ProfileLock` + `tx.json` pending journal.

Invariant: successful operation ⇒ profile generation == `activation.current` == materialized prefix == saved spec/history (env). Failed operation ⇒ previous generation restored, or explicit restore-failure diagnostic with evidence preserved (no intermediate-link cleanup, no journal removal before manager commit).

## Qualification (local, lightweight only)

- `bash -n` on termux-nix/hook/activate OK; `py_compile` env/maint-compat OK; `git diff --check` OK.
- `tests.test_m22_env test_maint_parity test_bootstrap_switch test_tools_payload HookTests ProfileLinksRestoreTests`: **92 OK**.
- `tests.test_activation test_activation_rollback_safety test_activation_fault_recovery test_activation_cache test_activation_cache_integrity test_activation_lifecycle test_m13_profile`: **224 OK**.
- C++ patch 0008 NOT compiled locally (no local native builds per policy).
- GitHub Actions: lint SUCCESS (`52250117880`); native build SUCCESS x86_64+aarch64
  (`52250124940`, patch 0008 compiles); `m22-declarative` AVD job (`52250128799`):
  all declarative checks PASS (apply A1/A2, rollback, GC, A/B coexistence); the
  single FAIL is a pre-existing pin divergence — published termuxpkgs tree
  `523ae931…` ≠ repo-tree hash `6eba6646…` computed by the workflow. This branch
  does not touch the workflow or `nix/termuxpkgs` (diff vs baseline = 0 there).
  MicroVM aarch64 job still running at PR creation (follow-up).
- PR: https://github.com/Leonisaurov/termux-nix/pull/6 (not merged; owner approval required).
- No physical Android validation this workstream yet; affected scenarios (switch interruption, env tx recovery, journal torn-tail) need device/AVD rerun coordinated with Workstream A/owner. Prior physical evidence preserved untouched.

## Completion round (2026-12-28)

- Local battery after H-001/H-002/H-003/H-005 closure: **309 tests OK**
  (m22_env, maint_parity, bootstrap_switch, tools_payload, m13_profile,
  activation*, lifecycle); `bash -n`, `git diff --check` OK.
- termuxpkgs pin failure: baseline run `51445981195` on `main` (2026-12-23,
  commit 296fedf lineage) was full SUCCESS incl. both jobs; the pin diverged
  afterwards because the published snapshot rotated (published `523ae931…` vs
  repo-tree hash `6eba6646…` computed by the workflow). Independent of
  Workstream C (no diff in the workflow or `nix/termuxpkgs`); does not
  invalidate the declarative checks in run 52250128799 (all PASS), but the
  run's overall conclusion stays failure — not suppressed. Fix belongs to the
  snapshot/publication owner (re-pin or regenerate), not to C; public assets
  untouched here.
- MicroVM aarch64 job of 52250128799: **failure, same single pin FAIL**
  (`termuxpkgs publicado 523ae931… != esperado 6eba6646…`, `FAILS=1`, all
  other declarative checks PASS inside the enforcing MicroVM). The run's
  overall conclusion therefore stays failure in both jobs, solely due to
  the pre-existing pin divergence; no C-attributable failure observed.
- Workstream A compatibility (`fix/audit-bootstrap-integrity-recovery` f946d63):
  `git merge-tree` A×C is clean (rc=0); only shared file is
  `tests/test_bootstrap_switch.py` with disjoint, compatible additions. No
  production overlap. Contracts are name-disjoint in the shared state dir.
  Risks for integration (owned by A/owner, not fixed here): A takes no locks
  during bootstrap swap/rollback (outside C's PROFILE.lock→lock.flock→
  activate.lock hierarchy — race if concurrent with C activation); A rollback
  over a post-bootstrap C-activated profile conserves the newer profile
  target by design, which can leave the profile pointing at the abandoned
  prefix's store after prefix rollback. Combined qualification list:
  full suite on merged tree; native build + bootstrap rebuild from merged
  scripts; microvm-swap-smoke on merged artifact; E2E bootstrap→switch→
  install→bootstrap-rollback coherence check; combined fault injection;
  lock concurrency in AVD; m22-declarative after pin reconciliation; single
  coordinated physical-device session for the merged artifact only.

## Not changed

Bootstrap artifact authentication/prefix replacement (Workstream A), dependency-selection semantics (B), canonical legacy-profile migration behavior, public releases/caches/Pages, `main`.
