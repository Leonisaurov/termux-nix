#!/usr/bin/env python3
"""GEN-001: normalización de PATH sin expansión de comodines.

`profile-d-zz-termux-nix.sh` se sourcea desde $PREFIX/etc/profile. Debe
partir PATH por ':' sin pathname expansion, conservando orden, duplicados,
espacios y caracteres literales, descartando las entradas filtradas y vacías,
y sin alterar IFS ni opciones del shell del llamador.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "profile-d-zz-termux-nix.sh"
PREFIX_BIN = "/data/data/com.termux/files/usr/bin"


class ProfilePathVariableTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.work = self.base / "work"
        self.work.mkdir()
        # Ficheros que harían expandir '*'/'?'/'[' si el script usara
        # expansión de nombres de ruta.
        for name in ("AA", "AB", "foo", "x"):
            (self.work / name).write_text("", encoding="utf-8")
        (self.work / "dir with spaces").mkdir()

    def shell_candidates(self):
        shells = []
        for name in ("bash", "dash", "sh"):
            path = shutil.which(name)
            if path and path not in shells:
                shells.append(path)
        return shells

    def run_profile(self, path_value, *, source=True, shell=None,
                     prelude="", unset_path=False):
        script = SCRIPT
        if unset_path:
            set_path = "unset PATH\n"
        else:
            set_path = f"PATH={self.shell_quote(path_value)}\n"
        body = (
            prelude
            + set_path
            + f". {self.shell_quote(str(script))}\n"
            + "printf '%s' \"$PATH\"\n"
        )
        proc = subprocess.run(
            [shell or "/bin/sh", "-c", body],
            cwd=str(self.work), capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    @staticmethod
    def shell_quote(value):
        return "'" + str(value).replace("'", "'\\''") + "'"

    def test_literal_wildcards_are_not_expanded(self):
        pattern_match = str(self.work / "*")
        pattern_question = str(self.work / "A?")
        pattern_bracket = str(self.work / "[A]A")
        pattern_nomatch = str(self.work / "no-match-*")
        path = ":".join([
            PREFIX_BIN,
            pattern_match,
            pattern_question,
            pattern_bracket,
            pattern_nomatch,
            "/usr/bin",
        ])
        for shell in self.shell_candidates():
            with self.subTest(shell=shell):
                got = self.run_profile(path, shell=shell)
                self.assertEqual(
                    got,
                    ":".join([
                        PREFIX_BIN,
                        pattern_match,
                        pattern_question,
                        pattern_bracket,
                        pattern_nomatch,
                        "/usr/bin",
                    ]))
                self.assertNotIn(str(self.work / "AA"), got)
                self.assertNotIn(str(self.work / "AB"), got)

    def test_spaces_duplicates_and_ordering_preserved(self):
        path = ":".join([
            "/first/bin",
            str(self.work / "dir with spaces"),
            "/first/bin",
            PREFIX_BIN,
            "/usr/bin",
            "/usr/bin",
        ])
        for shell in self.shell_candidates():
            with self.subTest(shell=shell):
                self.assertEqual(
                    self.run_profile(path, shell=shell),
                    ":".join([
                        PREFIX_BIN,
                        "/first/bin",
                        str(self.work / "dir with spaces"),
                        "/first/bin",
                        "/usr/bin",
                        "/usr/bin",
                    ]))

    def test_filters_profile_paths_and_empty_entries(self):
        path = (
            f":{PREFIX_BIN}:/keep/a::/user/.nix-profile/bin:"
            f"/user/nix/var/nix/profiles/default/bin:/keep/b:"
            f"/nix/var/nix/profiles/per-user/x/bin:"
        )
        for shell in self.shell_candidates():
            with self.subTest(shell=shell):
                self.assertEqual(
                    self.run_profile(path, shell=shell),
                    f"{PREFIX_BIN}:/keep/a:/keep/b")

    def test_unset_path_y_solo_prefix(self):
        expected = PREFIX_BIN
        for shell in self.shell_candidates():
            with self.subTest(shell=shell):
                self.assertEqual(
                    self.run_profile("", shell=shell, unset_path=True),
                    expected)
                self.assertEqual(self.run_profile("", shell=shell), expected)
                self.assertEqual(
                    self.run_profile(":::", shell=shell), expected)
                # '/' no es una entrada vacía: se conserva como directorio.
                self.assertEqual(
                    self.run_profile(":/::", shell=shell), expected + ":/")

    def test_repeated_sourcing_is_idempotent_and_preserves_shell_state(self):
        path = f"/keep/a:{PREFIX_BIN}:/keep/b"
        for shell in self.shell_candidates():
            for noglob in ("false", "true"):
                with self.subTest(shell=shell, noglob=noglob):
                    prelude = (
                        "IFS=':'\n"
                        + ("set -f\n" if noglob == "true" else "set +f\n")
                    )
                    body = (
                        prelude
                        + f"PATH={self.shell_quote(path)}\n"
                        + f"before_ifs=$IFS\n"
                        + f". {self.shell_quote(str(SCRIPT))}\n"
                        + "p1=$PATH\n"
                        + f". {self.shell_quote(str(SCRIPT))}\n"
                        + "p2=$PATH\n"
                        + "if [ \"$IFS\" = \"$before_ifs\" ]; then ifs_same=yes; else ifs_same=no; fi\n"
                        + "case $- in *f*) opt_f=on ;; *) opt_f=off ;; esac\n"
                        + "printf '%s|%s|%s|%s' \"$p1\" \"$p2\" \"$ifs_same\" \"$opt_f\"\n"
                    )
                    proc = subprocess.run(
                        ["/bin/sh", "-c", body], cwd=str(self.work),
                        capture_output=True, text=True, check=False)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(
                        proc.stdout.split("|"),
                        [f"{PREFIX_BIN}:/keep/a:/keep/b",
                         f"{PREFIX_BIN}:/keep/a:/keep/b",
                         "yes",
                         "on" if noglob == "true" else "off"])

    def test_works_with_set_u_and_leaves_no_helper_variables(self):
        for shell in self.shell_candidates():
            with self.subTest(shell=shell):
                body = (
                    "set -u\n"
                    + f"PATH={self.shell_quote(f'{PREFIX_BIN}:/keep/a')}\n"
                    + f". {self.shell_quote(str(SCRIPT))}\n"
                    + "printf '%s|%s|%s' \"$PATH\" "
                    + "\"${_np+x}\" \"${_rest+x}\"\n"
                )
                proc = subprocess.run(
                    [shell, "-c", body], cwd=str(self.work),
                    capture_output=True, text=True, check=False)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(
                    proc.stdout, f"{PREFIX_BIN}:/keep/a||")


if __name__ == "__main__":
    unittest.main()
