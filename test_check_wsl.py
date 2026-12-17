import unittest
from contextlib import contextmanager
from unittest.mock import patch

import check_wsl


class TestIsolationCheck(unittest.TestCase):
    def simulate(self, boots, marker):
        @contextmanager
        def fake_session():
            yield next(boots)
        with patch.object(check_wsl, "session", fake_session), patch.object(
            check_wsl, "shell", side_effect=["test", marker]
        ), patch("builtins.print"):
            check_wsl.check()

    def test_reused_boot(self):
        with self.assertRaisesRegex(RuntimeError, "boot ID"):
            self.simulate(iter(["one", "one"]), "clean")

    def test_retained_file(self):
        with self.assertRaisesRegex(RuntimeError, "storage"):
            self.simulate(iter(["one", "two"]), "")

    def test_clean(self):
        self.simulate(iter(["one", "two"]), "clean")
