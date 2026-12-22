#!/usr/bin/env python3
"""Tests de scripts/audit-maintenance.py (auditoría offline P0.1)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "audit-maintenance.py"


class AuditMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.store = self.base / "store"
        self.store.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def pkg(self, name, scripts, meta_name=None):
        pkg = self.store / name
        control = pkg / "nix-support" / "control"
        control.mkdir(parents=True)
        for script, body in scripts.items():
            (control / script).write_text(body)
        (pkg / "nix-support" / "termux-meta").write_text(
            f"pkg={meta_name or name}\nversion=1.0\narch=x86_64\n")
        return pkg

    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *args],
            capture_output=True, text=True, check=False)

    def test_clasifica_scripts_y_tokens(self):
        self.pkg("compat-1.0", {
            "postinst": (
                "#!/bin/sh\n"
                "update-alternatives --install /x editor /y 10\n"
                "LD_PRELOAD='' py3compile -p compat || exit 1\n"
                "dpkg -L compat >/dev/null\n"
                "command -v dpkg >/dev/null && true\n"
            ),
        }, meta_name="compat")
        self.pkg("adapt-1.0", {
            "postinst": (
                "#!/bin/sh\n"
                "apt-get -y install foo || true\n"
                "dpkg-divert --local --rename --add /etc/foo\n"
            ),
        }, meta_name="adapt")
        self.pkg("incompat-1.0", {
            "prerm": (
                "#!/bin/sh\n"
                "dpkg --purge foo\n"
                "systemctl stop foo.service\n"
                "cat /var/lib/dpkg/info/foo.list\n"
            ),
        }, meta_name="incompat")
        res = self.run_tool("--root", str(self.store), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["scripts_total"], 3)
        by_pkg = {}
        for item in data["scripts"]:
            by_pkg.setdefault(item["package"], []).append(item)
        compat = by_pkg["compat"][0]
        self.assertEqual(compat["class"], "native-compat")
        tokens = {t["token"]: t["class"] for t in compat["tokens"]}
        self.assertEqual(tokens["update-alternatives"], "native-compat")
        self.assertEqual(tokens["py3compile-py3clean"], "native-compat")
        self.assertEqual(tokens["dpkg-query-readonly"], "native-compat")
        self.assertEqual(tokens["guard-dpkg-apt"], "unnecessary-justified")
        self.assertEqual(by_pkg["adapt"][0]["class"], "adaptation-needed")
        self.assertEqual(by_pkg["incompat"][0]["class"],
                         "real-incompatibility")
        # --fail-on hace fallar el gate con la clase indicada y pasa si no está
        bad = self.run_tool("--root", str(self.store), "--fail-on",
                            "real-incompatibility")
        self.assertEqual(bad.returncode, 1)
        ok = self.run_tool("--root", str(self.store), "--fail-on",
                           "adaptation-needed")
        self.assertEqual(ok.returncode, 1)
        # Un store solo con paquete compatible pasa el gate estricto
        only = self.base / "only"
        pkg = only / "p" / "nix-support" / "control"
        pkg.mkdir(parents=True)
        (pkg / "postinst").write_text(
            "#!/bin/sh\nupdate-alternatives --set editor /x\n")
        ok2 = self.run_tool("--root", str(only), "--fail-on",
                            "real-incompatibility,adaptation-needed")
        self.assertEqual(ok2.returncode, 0, ok2.stdout + ok2.stderr)

    def test_clase_inexistente_en_fail_on_es_error(self):
        res = self.run_tool("--root", str(self.store), "--fail-on", "otra")
        self.assertEqual(res.returncode, 2)

    def test_lee_journal_de_activacion(self):
        pkg = self.pkg("abc123-python-3.14", {
            "postinst": "#!/bin/sh\npy3compile -p python\n",
        }, meta_name="python")
        info = pkg / "lib" / "python3.14"
        info.mkdir(parents=True)
        (info / "mod.py").write_text("x = 1\n")
        journal = self.base / "activation.tsv"
        journal.write_text(
            "kind\tpath\tsource\tsha256\tbackup\n"
            f"symlink\t/data/data/com.termux/files/usr/lib/python3.14/mod.py"
            f"\t{pkg}/lib/python3.14/mod.py\t-\t-\n")
        res = self.run_tool("--journal", str(journal), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["scripts_total"], 1)
        item = data["scripts"][0]
        self.assertEqual(item["package"], "python")
        self.assertEqual(item["class"], "native-compat")

    def test_sin_comentarios_ni_shebang(self):
        self.pkg("clean-1.0", {
            "postinst": "# apt-get install foo\n#!/bin/sh\necho ok\n",
        })
        res = self.run_tool("--root", str(self.store), "--json")
        data = json.loads(res.stdout)
        self.assertEqual(data["scripts"][0]["class"], "none")


if __name__ == "__main__":
    unittest.main()
