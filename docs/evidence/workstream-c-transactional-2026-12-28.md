# Workstream C — Transactional state & recovery (2026-12-28)

Baseline: `296fedf993bc6a180eed4ad15759d2a0d5e8280b`
Branch: `fix/audit-transactional-state-recovery` (separate worktree, not merged to
`main`; no release/cache/Pages changes).

## Disposition matrix

| ID | Disposition | Summary |
|---|---|---|
| REL-003 | FIXED (local) | `profile_links_restore` returns failure; transaction branches no longer discard rollback rc with `\|\| true` claiming "not modified": on restore failure cleanup is skipped, evidence kept, explicit diagnostic. Hook `restore_on_failure` returns 1 when nothing restored; activation branch falls back to previous generation. |
| H-001 | FIXED (patch; needs CI build) | `CmdProfileRollback` now acquires `<profile>.lock` before `switchGeneration` and holds it across hook activation (env flag avoids self-deadlock); hook skips fd7 when `TERMUX_NIX_PROFILE_LOCKED=1`. Native build pending in GitHub Actions. |
| H-002 | PARTIALLY FIXED | flock hierarchy preserved ($PROFILE.lock → state lock.flock → activate.lock). Legacy dir-lock fallback hardened: ownership-checked release, atomic stale reclaim via rename, empty/missing pid recovery, empty lockfile check. Dir mode still does not hold `$PROFILE.lock` (modern backend fails closed without flock; legacy kept for tests). |
| H-003 | PARTIALLY FIXED | maint-compat no longer mixes journal store paths when the active profile manifest is resolvable (journal fallback only for missing manifest/fresh postinst). `activation.current`/global `maintenance.migrated` marker not yet generation-bound (deferred; wrapper checks preserved). |
| H-004 | FIXED (local) | Manager writes atomic; pkg backup tmp+mv verified; switch verifies shim hash instead of manager+journal presence; interrupted apt-restore completes idempotently both directions; commit order pkg → manager → journal removal. |
| H-005 | FIXED (local) | `sync_own_tools` stages all payload files first, checks every copy/move, removes stale helpers only after staging succeeds, publishes nix/etc atomically, fails closed when profile exists but cannot load. Multi-file atomicity remains per-file rename after full staging (no generation swap). |
| H-007 | FIXED (local) | Compact refuses malformed (!=5 fields) lines leaving journal untouched (Python+bash parity); fsync temp+dir on compact/replace; torn final line sanitized before delta append; record writes fsynced. |
| H-008 | FIXED (local) | Pending tx journal (`tx.json`) under env lock with before link/links/spec/history; recovery on next entry; first-apply failure removes created profile; no-op spec change appends history; rollback mismatch restores prior link; parent-dir fsync. |
| PERF-005 | FIXED (local, narrow) | `write_maint_shims` skips rewriting identical executable shims. Hook remove+add intermediate generations retained (single visible generation cleanup already existed); broad activation perf deferred to Workstream E. |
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

## Not changed

Bootstrap artifact authentication/prefix replacement (Workstream A), dependency-selection semantics (B), canonical legacy-profile migration behavior, public releases/caches/Pages, `main`.
