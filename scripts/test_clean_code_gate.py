"""Unit tests for scripts/clean_code_gate.py (rules CC01..CC08 and CLI/baseline)."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean_code_gate as gate  # noqa: E402


def _write(root: Path, rel: str, text: str) -> Path:
    dest = root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    return dest


def _rules_for(root: Path, rel: str, text: str) -> list[str]:
    _write(root, rel, text)
    _, violations = gate.run_gate(["--root", str(root), "--no-baseline", "--paths", rel])
    return [v.rule for v in violations]


class ClassificationAndDiscoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_test_strategy_is_classified_as_production(self) -> None:
        stages = {"stages": [{"id": "test-strategy", "script": "skills/test-strategy/scripts/test_strategy.py"}]}
        _write(self.root, "skills/change/stages.json", json.dumps(stages))
        _write(self.root, "skills/test-strategy/scripts/test_strategy.py", "CACHE = {}\n")
        _write(self.root, "skills/test-strategy/scripts/test_test_strategy.py", "CACHE = {}\n")
        files = {f.rel_path: f for f in gate.discover_files(self.root)}
        owner = files["skills/test-strategy/scripts/test_strategy.py"]
        tester = files["skills/test-strategy/scripts/test_test_strategy.py"]
        self.assertEqual(owner.kind, "production")
        self.assertFalse(owner.is_stage_sibling)
        self.assertEqual(tester.kind, "test")
        self.assertEqual([v.rule for v in gate.check_file(owner)], ["CC07"])
        self.assertEqual(gate.check_file(tester), [])

    def test_walk_skips_ignored_dirs_and_git_uses_tracked_files(self) -> None:
        _write(self.root, "pkg/clean.py", "X = 1\n")
        _write(self.root, ".venv/bad.py", "CACHE = {}\n")
        _write(self.root, ".worktrees/bad.py", "CACHE = {}\n")
        _write(self.root, ".verify/bad.py", "CACHE = {}\n")
        _write(self.root, "__pycache__/bad.py", "CACHE = {}\n")
        rels = [f.rel_path for f in gate.discover_files(self.root)]
        self.assertEqual(rels, ["pkg/clean.py"])

        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "pkg/clean.py"], cwd=self.root, check=True)
        _write(self.root, "pkg/untracked.py", "CACHE = {}\n")
        tracked = [f.rel_path for f in gate.discover_files(self.root)]
        self.assertEqual(tracked, ["pkg/clean.py"])


class CC01ModuleSizeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        stages = {"stages": [{"id": "demo", "script": "skills/demo/scripts/demo.py"}]}
        _write(self.root, "skills/change/stages.json", json.dumps(stages))

    def test_prod_and_test_max_lines(self) -> None:
        self.assertEqual(_rules_for(self.root, "pkg/ok.py", "X = 1\n" * 600), [])
        self.assertEqual(_rules_for(self.root, "pkg/big.py", "X = 1\n" * 601), ["CC01"])
        self.assertEqual(_rules_for(self.root, "pkg/test_ok.py", "X = 1\n" * 800), [])
        self.assertEqual(_rules_for(self.root, "pkg/test_big.py", "X = 1\n" * 801), ["CC01"])

    def test_inline_waivers_are_not_honored(self) -> None:
        rows = "".join(f"    ({i}, 'v{i}'),\n" for i in range(610))
        big_table = f"# cc-waive: CC01 static-table\nRULES = (\n{rows})\n"
        self.assertEqual(_rules_for(self.root, "pkg/rules.py", big_table), ["CC01"])

        short_sibling = "# cc-waive: CC01 external-boundary\n" + "X = 1\n" * 10
        self.assertEqual(_rules_for(self.root, "skills/demo/scripts/wrapper.py", short_sibling), ["CC01"])

        shim = "def shim(a, b, c, d):  # cc-waive: CC03 transitional-shim\n    return a + b + c + d\n"
        self.assertEqual(_rules_for(self.root, "pkg/spoof.py", shim), ["CC03"])

    def test_stage_helper_sibling_floor_and_syntax_error(self) -> None:
        self.assertEqual(_rules_for(self.root, "skills/demo/scripts/demo.py", "X = 1\n" * 5), [])
        self.assertEqual(_rules_for(self.root, "skills/demo/scripts/test_helper.py", "X = 1\n" * 5), [])
        self.assertEqual(_rules_for(self.root, "skills/demo/scripts/helper.py", "X = 1\n" * 79), ["CC01"])
        self.assertEqual(_rules_for(self.root, "skills/demo/scripts/helper_ok.py", "X = 1\n" * 80), [])
        self.assertEqual(_rules_for(self.root, "pkg/broken.py", "def bad(:\n"), ["CC01"])

    def test_pep263_non_utf8_encoding_parses_cleanly(self) -> None:
        latin = self.root / "pkg" / "clean.py"
        latin.parent.mkdir(parents=True, exist_ok=True)
        latin.write_bytes(b'# coding: latin-1\nLABEL = "\xe9"\n')
        code, violations = gate.run_gate(["--root", str(self.root), "--no-baseline", "--paths", "pkg/clean.py"])
        self.assertEqual((code, violations), (0, []))


class CC02ToCC04FunctionRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_cc02_lengths_docstrings_comments_and_nested_defs(self) -> None:
        body20 = "".join(f"    x = {i}\n" for i in range(20))
        ok_prod = f"def ok():\n    '''doc\n    line2'''\n    # comment\n\n{body20}"
        self.assertEqual(_rules_for(self.root, "pkg/cc02_ok.py", ok_prod), [])

        bad_prod = f"def bad():\n{body20}    return x\n"
        self.assertEqual(_rules_for(self.root, "pkg/cc02_bad.py", bad_prod), ["CC02"])

        inner12 = "".join(f"        y = {i}\n" for i in range(12))
        tail8 = "".join(f"    z = {i}\n" for i in range(8))
        outer = f"def outer():\n    async def inner():\n{inner12}        return y\n{tail8}"
        self.assertEqual(_rules_for(self.root, "pkg/cc02_nested.py", outer), ["CC02"])

        body40 = "".join(f"    x = {i}\n" for i in range(40))
        self.assertEqual(_rules_for(self.root, "pkg/test_cc02.py", f"def test_ok():\n{body40}"), [])
        bad_test = f"def test_bad():\n{body40}    assert x\n"
        self.assertEqual(_rules_for(self.root, "pkg/test_cc02_bad.py", bad_test), ["CC02"])

    def test_cc03_param_counts_without_waivers(self) -> None:
        src_ok = (
            "def f(a, b, c):\n    return a + b + c\n"
            "class C:\n    def m(self, a, b, c):\n        return a + b + c\n"
            "    @classmethod\n    def k(cls, a, *, b, **kw):\n        return a, b, kw\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc03_ok.py", src_ok), [])

        src_bad = (
            "def f1(a, b, c, d):\n    return a\n"
            "def f2(a, b, *, c, d):\n    return a\n"
            "def f3(a, b, *args, **kwargs):\n    return a\n"
            "class C:\n    def m(self, a, b, c, d):\n        return a\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc03_bad.py", src_bad), ["CC03", "CC03", "CC03", "CC03"])

    def test_cc04_public_bool_flags_vs_private_and_tests(self) -> None:
        src_bad = (
            "from typing import Optional\n"
            "def f1(flag: bool):\n    return flag\n"
            "def f2(flag: Optional[bool] = None):\n    return flag\n"
            "def f3(flag: bool | None = None):\n    return flag\n"
            "def f4(flag=True):\n    return flag\n"
            "async def f5(*, strict=False):\n    return strict\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc04_bad.py", src_bad), ["CC04"] * 5)

        src_ok = (
            "def _priv(flag: bool = False):\n    return flag\n"
            "def pub(count: int = 1, mode: str = 'fast'):\n    return count, mode\n"
            "class C:\n    def __init__(self, flag: bool = True):\n        self.flag = flag\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc04_ok.py", src_ok), [])
        test_src = "def helper(flag: bool = True):\n    return flag\n"
        self.assertEqual(_rules_for(self.root, "pkg/test_cc04.py", test_src), [])


class CC05ToCC08SafetyRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_cc05_bare_and_silent_except(self) -> None:
        src_bad = (
            "def f1():\n    try:\n        return 1\n    except:\n        return 2\n"
            "def f2():\n    try:\n        return 1\n    except KeyError:\n        pass\n"
            "def f3():\n    try:\n        return 1\n    except KeyError:\n        ...\n"
            "def f4():\n    try:\n        return 1\n    except Exception:\n        return None\n"
            "def f5():\n    for _ in (1,):\n        try:\n            return 1\n"
            "        except (ValueError, BaseException):\n            continue\n"
            "def f6():\n    try:\n        return 1\n    except Exception:\n        return\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc05_bad.py", src_bad), ["CC05"] * 6)
        test_bad = "try:\n    x = 1\nexcept:\n    x = 2\n"
        self.assertEqual(_rules_for(self.root, "pkg/test_cc05_bad.py", test_bad), ["CC05"])

        src_ok = (
            "def f1():\n    try:\n        return 1\n    except (OSError, ValueError):\n        return None\n"
            "def f2(items):\n    for x in items:\n        try:\n            return int(x)\n"
            "        except KeyError:\n            continue\n"
            "def f3(log):\n    try:\n        return 1\n"
            "    except Exception as exc:\n        log(exc)\n        return None\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc05_ok.py", src_ok), [])

    def test_cc06_unmanaged_vs_managed_open(self) -> None:
        src_bad = (
            "import builtins, io\nfrom pathlib import Path\n"
            "def f1(p):\n    return open(p)\n"
            "def f2(p):\n    return builtins.open(p).read()\n"
            "def f3(p):\n    return io.open(p)\n"
            "def f4(p):\n    return Path(p).open()\n"
            "def f5(archive, p):\n    return archive.open(p)\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc06_bad.py", src_bad), ["CC06"] * 5)
        self.assertEqual(_rules_for(self.root, "pkg/test_cc06_bad.py", "f = open('x')\n"), ["CC06"])

        src_ok = (
            "import builtins, contextlib, io, urllib, webbrowser\nfrom pathlib import Path\n"
            "def f1(p):\n    with open(p) as fh:\n        return fh.read()\n"
            "def f2(p):\n    with builtins.open(p) as a, io.open(p) as b:\n        return a, b\n"
            "def f3(p):\n    with contextlib.ExitStack() as st:\n        return st.enter_context(open(p))\n"
            "def f4(p):\n    with Path(p).open() as fh:\n        return fh.read()\n"
            "def f5(url):\n    return webbrowser.open(url), urllib.open(url)\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc06_ok.py", src_ok), [])

    def test_cc07_mutable_globals_vs_immutable_and_contextvar(self) -> None:
        src_bad = (
            "import json\n"
            "A = {}\nB = []\nC = {1}\nD = dict()\nE = list()\nF = set()\nG = bytearray()\n"
            "H = [x for x in (1, 2)]\nU1, U2 = {}, []\n"
            "J = json.loads('{}')\nS = sorted((2, 1))\n"
            "match 1:\n    case 1:\n        M = []\n"
            "def mut():\n    global A\n    A = 1\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc07_bad.py", src_bad), ["CC07"] * 14)

        src_ok = (
            "from contextvars import ContextVar\n"
            "from dataclasses import dataclass\n"
            "import re\n"
            "from types import MappingProxyType\n"
            "import types\n"
            "@dataclass(frozen=True)\nclass Cfg:\n    n: int\n"
            "T = (1, 2)\nFS = frozenset({'a'})\nMP1 = MappingProxyType({'a': 1})\n"
            "MP2 = types.MappingProxyType({'b': 2})\nPAT = re.compile(r'\\d+')\n"
            "CFG = Cfg(1)\nCV = ContextVar('cv', default=None)\nSCALAR = 'ok'\n"
            "if __name__ == '__main__':\n    LOCAL_ONLY = {}\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc07_ok.py", src_ok), [])
        test_src = "STATE = {}\ndef f():\n    global STATE\n    STATE = 1\n"
        self.assertEqual(_rules_for(self.root, "pkg/test_cc07.py", test_src), [])

    def test_cc08_library_system_exit_vs_main_entrypoints(self) -> None:
        src_bad = (
            "import os, sys\n"
            "def f1():\n    sys.exit(1)\n"
            "def f2():\n    exit(1)\n"
            "def f3():\n    quit()\n"
            "def f4():\n    raise SystemExit(1)\n"
            "def f5():\n    raise SystemExit\n"
            "def f6():\n    os._exit(1)\n"
            "class C:\n    def main(self):\n        sys.exit(2)\n"
            "def main():\n    def helper():\n        raise SystemExit(1)\n    helper()\n"
            "if __name__ == '__main__':\n    x = 1\nelse:\n    sys.exit(3)\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc08_bad.py", src_bad), ["CC08"] * 9)

        src_ok = (
            "import sys\n"
            "def main():\n    if False:\n        raise SystemExit(1)\n    sys.exit(0)\n"
            "if __name__ == '__main__':\n    sys.exit(main())\n"
        )
        self.assertEqual(_rules_for(self.root, "pkg/cc08_ok.py", src_ok), [])
        self.assertEqual(_rules_for(self.root, "pkg/test_cc08.py", "import sys\ndef t():\n    sys.exit(0)\n"), [])


class BaselineAndCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_baseline_write_filter_shift_and_regression(self) -> None:
        _write(self.root, "pkg/mod.py", "CACHE = {}\ndef bad(a, b, c, d):\n    return a\n")
        baseline_file = self.root / "scripts" / "clean-code-baseline.json"
        code, out = gate.run_gate(["--root", str(self.root), "--write-baseline", str(baseline_file)])
        self.assertEqual((code, out), (0, []))
        payload = json.loads(baseline_file.read_text(encoding="utf-8"))
        self.assertEqual(payload["_schema"], gate.BASELINE_SCHEMA)
        self.assertEqual(len(payload["entries"]), 2)
        self.assertNotIn("line", payload["entries"][0])

        self.assertEqual(gate.run_gate(["--root", str(self.root)]), (0, []))

        _write(self.root, "pkg/mod.py", "\n\n# shifted\nCACHE = {}\ndef bad(a, b, c, d):\n    return a\n")
        self.assertEqual(gate.run_gate(["--root", str(self.root), "--baseline", str(baseline_file)]), (0, []))

        code, out = gate.run_gate(["--root", str(self.root), "--no-baseline"])
        self.assertEqual((code, len(out)), (1, 2))

        _write(self.root, "pkg/mod.py", "CACHE = {}\nEXTRA = []\ndef bad(a, b, c, d):\n    return a\n")
        code, out = gate.run_gate(["--root", str(self.root), "--baseline", str(baseline_file)])
        self.assertEqual(code, 1)
        self.assertEqual([(v.rule, v.symbol) for v in out], [("CC07", "EXTRA")])

    def test_baseline_count_regression_within_same_symbol(self) -> None:
        _write(self.root, "pkg/mod.py", "def f(p):\n    return open(p)\n")
        bfile = self.root / "base.json"
        self.assertEqual(gate.main(["--root", str(self.root), "--write-baseline", str(bfile)]), 0)
        _write(self.root, "pkg/mod.py", "def f(p):\n    a = open(p)\n    return a, open(p)\n")
        code, out = gate.run_gate(["--root", str(self.root), "--baseline", str(bfile)])
        self.assertEqual((code, len(out), out[0].rule), (1, 1, "CC06"))

    def test_cli_subprocess_output_and_exit_codes(self) -> None:
        script = str(Path(gate.__file__).resolve())
        _write(self.root, "pkg/bad.py", "CACHE = {}\n")
        fail = subprocess.run(
            [sys.executable, script, "--root", str(self.root), "--no-baseline"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(fail.returncode, 1)
        self.assertIn("pkg/bad.py:1 CC07", fail.stdout)

        bad_cli = subprocess.run(
            [sys.executable, script, "--root", str(self.root), "--paths", "missing.py"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_cli.returncode, 2)

    def test_bad_cli_inputs_return_exit_2(self) -> None:
        self.assertEqual(gate.main(["--root", str(self.root), "--paths", "missing.py"]), 2)
        self.assertEqual(gate.main(["--root", str(self.root), "--baseline", str(self.root / "no.json")]), 2)
        bad_json = _write(self.root, "bad.json", "{not-json")
        self.assertEqual(gate.main(["--root", str(self.root), "--baseline", str(bad_json)]), 2)
        bad_schema = _write(self.root, "bad_schema.json", json.dumps({"entries": [{"path": "a", "count": True}]}))
        self.assertEqual(gate.main(["--root", str(self.root), "--baseline", str(bad_schema)]), 2)
        with self.assertRaises(SystemExit) as ctx:
            gate.main(["--root", str(self.root), "--baseline", "a.json", "--no-baseline"])
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
