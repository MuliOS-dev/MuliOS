"""Tests for the mulios-profile and Essential-DE installer integration.

Run: python -m unittest discover tests
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from backend import native_installer_worker as nw  # noqa: E402
from config.settings import SUPPORTED_PROFILES  # noqa: E402
from pages.desktop_page import DesktopPage  # noqa: E402
from pages.profile_page import ProfilePage  # noqa: E402
from pages.summary_page import SummaryPage  # noqa: E402

APP = QApplication.instance() or QApplication([])
SIX = ("gaming", "code", "ai", "study", "privacy", "casual")
LIST_OUTPUT = "gaming code ai study privacy casual\n"


def _write_executable(path: Path, body: str, mode=0o755):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(mode)


class ProfilePageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        _write_executable(
            self.bin / "mulios-profile",
            f'if [ "$1" = "list" ]; then printf "%s" "{LIST_OUTPUT}"; exit 0; fi\n'
            "exit 1\n",
        )
        self.calls = Path(self.tmp.name) / "calls"
        self.old_path = os.environ["PATH"]
        os.environ["PATH"] = f"{self.bin}:{self.old_path}"
        self.addCleanup(lambda: os.environ.__setitem__("PATH", self.old_path))

    def _page(self):
        page = ProfilePage()
        self.addCleanup(page.deleteLater)
        self.addCleanup(lambda: APP.processEvents())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            APP.processEvents()
            if page._refresh_thread is None and page.available_profiles():
                break
            time.sleep(0.01)
        APP.processEvents()
        self.assertIsNone(page._refresh_thread)
        self.assertEqual(tuple(page.available_profiles()), SIX)
        return page

    @staticmethod
    def _card(page, slug):
        for button, name in page._slug_by_button.items():
            if name == slug:
                return button
        raise AssertionError(f"no card for {slug}")

    def test_six_profiles_one_selected(self):
        page = self._page()
        self.assertEqual(tuple(page.available_profiles()), SIX)
        self.assertEqual(sum(b.isChecked() for b in page.button_group.buttons()), 1)
        self.assertEqual(page.selected_profile(), "casual")
        self.assertEqual(page.selected_profile_name(), "Casual")

    def test_click_selects_exactly_one(self):
        page = self._page()
        self._card(page, "ai").click()
        self.assertEqual(page.selected_profile(), "ai")
        self.assertEqual(sum(b.isChecked() for b in page.button_group.buttons()), 1)

    def test_keyboard_navigation(self):
        page = self._page()
        page.show()
        APP.processEvents()
        first = self._card(page, "gaming")
        first.setChecked(True)
        first.setFocus()
        APP.processEvents()
        QTest.keyClick(first, Qt.Key_Right)
        self.assertEqual(page.selected_profile(), "code")
        QTest.keyClick(self._card(page, "code"), Qt.Key_Down)
        self.assertEqual(page.selected_profile(), "privacy")
        QTest.keyClick(self._card(page, "privacy"), Qt.Key_End)
        self.assertEqual(page.selected_profile(), "casual")
        QTest.keyClick(self._card(page, "casual"), Qt.Key_Right)  # edge: stay
        self.assertEqual(page.selected_profile(), "casual")
        QTest.keyClick(self._card(page, "casual"), Qt.Key_Home)
        self.assertEqual(page.selected_profile(), "gaming")

    def test_no_network_code(self):
        root = Path(__file__).resolve().parent.parent
        for rel in ("pages/profile_page.py", "backend/native_installer_worker.py",
                    "config/settings.py", "main.py"):
            text = (root / rel).read_text(encoding="utf-8")
            self.assertNotIn("MuliOS-dev/update", text, rel)
            self.assertNotIn("api.github.com", text, rel)
            self.assertNotIn("urllib", text, rel)


class DesktopPageTests(unittest.TestCase):
    def test_fixed_essential_desktop(self):
        page = DesktopPage()
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.selected_desktop(), "essential")
        labels = [label.text() for label in page.findChildren(QLabel)]
        self.assertTrue(any("Essential-DE" in text for text in labels))
        joined = "\n".join(labels).lower()
        for removed in ("kwin", "plasma", "sddm", "dolphin"):
            self.assertNotIn(removed, joined)

    def test_summary_names_essential_and_has_no_desktop_effect(self):
        page = SummaryPage()
        self.addCleanup(page.deleteLater)
        page.set_state({"desktop_environment": "essential", "disk": "/dev/vda"}, False)
        text = page.summary_box.toPlainText()
        self.assertIn("Essential-DE (niri Wayland)", text)
        self.assertNotIn("Desktop effect", text)
        self.assertNotIn("KWin", text)


class FakeChrootTests(unittest.TestCase):
    """Run the real subprocess path with a fake arch-chroot and fake command."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.calls = tmp / "calls"
        _write_executable(self.bin / "arch-chroot", 'shift\nexec "$@"\n')
        _write_executable(self.bin / "sudo", 'exec "$@"\n')
        self.old_path = os.environ["PATH"]
        os.environ["PATH"] = f"{self.bin}:/usr/bin:/bin"
        self.addCleanup(lambda: os.environ.__setitem__("PATH", self.old_path))
        self.old_log = nw.LOG_PATH
        nw.LOG_PATH = tmp / "install.log"
        self.addCleanup(lambda: setattr(nw, "LOG_PATH", self.old_log))

    def _exe(self, name, body, mode=0o755):
        _write_executable(self.bin / name, body, mode)

    def _profile_command(self, apply_body):
        _write_executable(
            self.bin / "mulios-profile",
            f'if [ "$1" = "list" ]; then printf "%s" "{LIST_OUTPUT}"; exit 0; fi\n'
            + apply_body,
        )

    def worker(self, profile):
        w = nw.InstallWorker({"profile": profile})
        w.target = Path(self.tmp.name)
        return w

    def test_success_runs_apply_with_exact_argv(self):
        self._profile_command(f'echo "$@" > {self.calls}\n')
        self.worker("gaming").apply_live_profile()
        self.assertEqual(self.calls.read_text().strip(), "apply gaming")

    def test_uses_sudo_when_present(self):
        sudo_log = Path(self.tmp.name) / "sudo_calls"
        self._exe("sudo", f'echo "$@" > {sudo_log}\nexec "$@"\n')
        self._profile_command(f'echo "$@" > {self.calls}\n')
        self.worker("study").apply_live_profile()
        self.assertEqual(sudo_log.read_text().strip(), "mulios-profile apply study")
        self.assertEqual(self.calls.read_text().strip(), "apply study")

    def test_all_six_profiles_apply(self):
        self._profile_command(f'echo "$@" >> {self.calls}\n')
        for p in SIX:
            self.worker(p).apply_live_profile()
        self.assertEqual(self.calls.read_text().split("\n")[:6],
                         [f"apply {p}" for p in SIX])

    def test_missing_command(self):
        with self.assertRaises(nw.InstallError) as cm:
            self.worker("code").apply_live_profile()
        self.assertIn("not installed", str(cm.exception))

    def test_not_executable(self):
        self._exe("mulios-profile", "exit 0\n", mode=0o644)
        with self.assertRaises(nw.InstallError) as cm:
            self.worker("code").apply_live_profile()
        self.assertIn("not executable", str(cm.exception))

    def test_nonzero_exit_reports_failure(self):
        self._profile_command("echo boom >&2; exit 3\n")
        with self.assertRaises(nw.InstallError) as cm:
            self.worker("ai").apply_live_profile()
        msg = str(cm.exception)
        self.assertIn("apply ai", msg)
        self.assertIn("exit code 3", msg)
        self.assertIn("boom", nw.LOG_PATH.read_text())

    def test_permission_error_exit_is_reported(self):
        self._profile_command("echo 'permission denied' >&2; exit 1\n")
        with self.assertRaises(nw.InstallError):
            self.worker("study").apply_live_profile()

    def test_unsupported_profile_never_runs_command(self):
        self._profile_command(f"echo ran > {self.calls}\n")
        for bad in ("generic", "server", "", "gaming; rm -rf /", "../x"):
            with self.assertRaises(nw.InstallError, msg=bad):
                self.worker(bad).apply_live_profile()
        self.assertFalse(self.calls.exists())

    def test_profile_applied_even_when_mupdate_skipped(self):
        self._profile_command(f'echo "$@" > {self.calls}\n')
        w = self.worker("privacy")
        w.state["skip_mupdate"] = True
        w.configure_mupdate()
        w.apply_live_profile()
        self.assertEqual(self.calls.read_text().strip(), "apply privacy")

    def test_kernel_independent_of_profile(self):
        for p in SIX:
            self.assertEqual(self.worker(p).kernel_paths()[0], "vmlinuz-linux-mulios")

    def test_supported_matches(self):
        self.assertEqual(tuple(SUPPORTED_PROFILES), SIX)

    def test_profiles_with_unavailable_selection_are_rejected(self):
        _write_executable(
            self.bin / "mulios-profile",
            'if [ "$1" = "list" ]; then printf "%s" "gaming code\\n"; exit 0; fi\n'
            "exit 1\n",
        )
        with self.assertRaises(nw.InstallError) as cm:
            self.worker("ai").apply_live_profile()
        self.assertIn("not available", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
