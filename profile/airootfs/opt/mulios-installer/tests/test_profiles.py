"""Tests for the mulios-profile and Essential-DE installer integration.

Run: python -m unittest discover tests
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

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
from pages.welcome_page import WelcomePage  # noqa: E402

APP = QApplication.instance() or QApplication([])
SIX = ("gaming", "code", "ai", "study", "privacy", "casual")
LIST_OUTPUT = "gaming code ai study privacy casual\n"


def _write_executable(path: Path, body: str, mode=0o755):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(mode)


class ProfilePageTests(unittest.TestCase):
    def _write_profile_tool(self, active="none", list_output=LIST_OUTPUT, fail_previews=()):
        previews = {}
        for slug in SIX:
            previews[slug] = {
                "profile": slug,
                "name": "AI" if slug == "ai" else slug.capitalize(),
                "description": f"Preview description for {slug}.",
                "packages": {
                    "repo": [f"repo-{slug}"],
                    "aur": ["aur-gaming"] if slug == "gaming" else [],
                    "optional_groups": {},
                },
                "services": {
                    "enable": ["docker.service"] if slug == "code" else [],
                    "disable": [],
                },
                "scheduler": {
                    "profile": (
                        "scx_lavd"
                        if slug == "gaming"
                        else (None if slug == "privacy" else "scx_bpfland")
                    ),
                    "command": (
                        ["scxctl", "switch", "--sched", "lavd", "--mode", "gaming"]
                        if slug == "gaming"
                        else None
                    ),
                },
                "warnings": [f"Warning for {slug}"] if slug == "gaming" else [],
            }
        status = {
            "active_profile": active,
            "kernel_release": "7.2.3-MULIOS",
            "scheduler": {
                "active": None,
                "profile": None,
                "scxctl_available": False,
            },
            "unavailable_keys": [],
            "conflicts": {},
        }
        body = f'printf "%s\\n" "$*" >> {self.calls}\n'
        body += f'if [ "$1" = "list" ]; then printf "%s" "{list_output}"; exit 0; fi\n'
        body += f"if [ \"$1\" = \"status\" ]; then printf '%s' '{json.dumps(status)}'; exit 0; fi\n"
        body += 'if [ "$1" = "preview" ]; then\n  case "$2" in\n'
        for slug, preview in previews.items():
            if slug in fail_previews:
                continue
            body += f"    {slug}) printf '%s' '{json.dumps(preview)}'; exit 0 ;;\n"
        body += '  esac\nfi\nexit 1\n'
        _write_executable(self.bin / "mulios-profile", body)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        self.calls = Path(self.tmp.name) / "calls"
        self._write_profile_tool()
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

    def test_custom_profile_is_hidden_even_if_list_returns_it(self):
        self._write_profile_tool(
            list_output="gaming code ai study privacy casual custom\n"
        )
        page = self._page()
        self.assertEqual(tuple(page.available_profiles()), SIX)
        self.assertNotIn("custom", page.available_profiles())
        self.assertNotIn("custom", [
            slug for slug in page._slug_by_button.values()
        ])
        self.assertIn("Custom is configured after installation", page.subtitle.text())

    def test_cards_use_preview_json_and_status_json(self):
        page = self._page()
        self.assertEqual(page.selected_profile_name(), "Casual")
        casual_text = "\n".join(
            label.text()
            for label in self._card(page, "casual").findChildren(QLabel)
        )
        self.assertIn("Preview description for casual.", casual_text)
        self.assertNotIn("For everyday computing", casual_text)
        self.assertIn("Packages: repo-casual", page.preview_label.text())
        self.assertIn("Scheduler: scx_bpfland", page.preview_label.text())
        self.assertIn("No profile active yet", page.preview_label.text())
        self._card(page, "gaming").click()
        APP.processEvents()
        self.assertEqual(page.selected_profile(), "gaming")
        preview_text = page.preview_label.text()
        self.assertIn("Packages: repo-gaming", preview_text)
        self.assertIn("AUR (manual): aur-gaming", preview_text)
        self.assertIn(
            "Scheduler: scx_lavd (scxctl switch --sched lavd --mode gaming)",
            preview_text,
        )
        self.assertIn("Warning: Warning for gaming", preview_text)
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertIn("preview gaming --json", calls)
        self.assertIn("preview casual --json", calls)
        self.assertIn("status --json", calls)
        self.assertFalse(any("preview custom" in call for call in calls))
        code_preview = page._preview_by_slug["code"]
        self.assertEqual(code_preview["services"]["enable"], ["docker.service"])

    def test_preview_failure_has_no_local_description_fallback(self):
        self._write_profile_tool(fail_previews=("gaming",))
        page = self._page()
        gaming_text = "\n".join(
            label.text()
            for label in self._card(page, "gaming").findChildren(QLabel)
        )
        self.assertIn("Profile preview is unavailable from mulios-profile.", gaming_text)
        self.assertNotIn("low-latency gaming", gaming_text)
        self._card(page, "gaming").click()
        APP.processEvents()
        self.assertIn("Preview unavailable for Gaming", page.preview_label.text())

    def test_status_active_profile_selects_initial_profile(self):
        self._write_profile_tool(active="gaming")
        page = self._page()
        self.assertEqual(page.selected_profile(), "gaming")
        self.assertIn("Active profile: gaming", page.preview_label.text())

    def test_welcome_about_does_not_claim_mupdate_profile_setup(self):
        page = WelcomePage()
        self.addCleanup(page.deleteLater)
        with mock.patch("pages.welcome_page.QMessageBox.information") as info:
            page._show_about()
        message = info.call_args.args[2]
        self.assertNotIn("mupdate and update", message.lower())
        self.assertIn("mulios-profile", message)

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

    def test_summary_warns_that_offline_profile_packages_are_deferred(self):
        page = SummaryPage()
        self.addCleanup(page.deleteLater)
        page.set_state(
            {
                "desktop_environment": "essential",
                "disk": "/dev/vda",
                "profile": "gaming",
                "profile_name": "Gaming",
            },
            False,
        )
        text = page.summary_box.toPlainText()
        self.assertIn("MuliOS profile:       Gaming", text)
        self.assertIn("profile packages requiring the network", text)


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

    def _profile_preview_command(self, preview, apply_body="exit 0\n"):
        payload = json.dumps(preview)
        _write_executable(
            self.bin / "mulios-profile",
            f'if [ "$1" = "list" ]; then printf "%s" "{LIST_OUTPUT}"; exit 0; fi\n'
            f'if [ "$1" = "preview" ]; then echo preview >> {self.calls}; '
            f"printf \"%s\" '{payload}'; exit 0; fi\n"
            + apply_body,
        )

    def worker(self, profile):
        w = nw.InstallWorker({"profile": profile})
        w.target = Path(self.tmp.name)
        return w

    def test_success_runs_apply_with_exact_argv(self):
        self._profile_command(f'echo "$@" > {self.calls}\n')
        self.worker("gaming").apply_live_profile()
        self.assertEqual(
            self.calls.read_text().strip(),
            "apply gaming --no-packages --no-services --no-scheduler",
        )

    def test_uses_sudo_when_present(self):
        sudo_log = Path(self.tmp.name) / "sudo_calls"
        self._exe("sudo", f'echo "$@" > {sudo_log}\nexec "$@"\n')
        self._profile_command(f'echo "$@" > {self.calls}\n')
        self.worker("study").apply_live_profile()
        self.assertEqual(
            sudo_log.read_text().strip(),
            "mulios-profile apply study --no-packages --no-services --no-scheduler",
        )
        self.assertEqual(
            self.calls.read_text().strip(),
            "apply study --no-packages --no-services --no-scheduler",
        )

    def test_all_six_profiles_apply(self):
        self._profile_command(f'echo "$@" >> {self.calls}\n')
        for p in SIX:
            self.worker(p).apply_live_profile()
        self.assertEqual(self.calls.read_text().split("\n")[:6],
                         [f"apply {p} --no-packages --no-services --no-scheduler" for p in SIX])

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
        self.assertEqual(
            self.calls.read_text().strip(),
            "apply privacy --no-packages --no-services --no-scheduler",
        )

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

    def test_profile_preview_is_parsed_and_cached(self):
        self._profile_preview_command(
            {"packages": {"repo": ["base-devel", "git"], "aur": []}}
        )
        worker = self.worker("code")
        self.assertEqual(
            worker.profile_preview("code")["packages"]["repo"],
            ["base-devel", "git"],
        )
        worker.profile_preview("code")
        self.assertEqual(self.calls.read_text().splitlines(), ["preview"])

    def test_install_profile_packages_online_and_aur_note(self):
        self._profile_preview_command(
            {
                "packages": {
                    "repo": ["steam", "gamemode"],
                    "aur": ["protonup-qt"],
                }
            }
        )
        worker = self.worker("gaming")
        worker.network_available = True
        with mock.patch.object(worker, "pacman_install") as pacman_install:
            worker.install_profile_packages()
        pacman_install.assert_called_once_with(["steam", "gamemode"])
        log = nw.LOG_PATH.read_text(encoding="utf-8")
        self.assertIn("AUR packages are not installed automatically", log)
        self.assertIn("protonup-qt", log)
        self.assertIn("Installing profile packages: steam gamemode", log)

    def test_install_profile_packages_offline_is_clear_and_not_fatal(self):
        self._profile_preview_command(
            {"packages": {"repo": ["steam", "gamemode"], "aur": []}}
        )
        worker = self.worker("gaming")
        worker.network_available = False
        with mock.patch.object(worker, "pacman_install") as pacman_install:
            worker.install_profile_packages()
        pacman_install.assert_not_called()
        log = nw.LOG_PATH.read_text(encoding="utf-8")
        self.assertIn("Offline mode: profile packages are not installed now", log)
        self.assertIn("pacman -S --needed steam gamemode", log)

    def test_install_profile_packages_failure_is_a_warning(self):
        self._profile_preview_command(
            {"packages": {"repo": ["base-devel", "git", "docker"], "aur": []}}
        )
        worker = self.worker("code")
        worker.network_available = True
        with mock.patch.object(
            worker, "pacman_install", side_effect=nw.InstallError("network broke")
        ):
            worker.install_profile_packages()
        log = nw.LOG_PATH.read_text(encoding="utf-8")
        self.assertIn("Profile packages could not be installed: network broke", log)
        self.assertIn("pacman -S --needed base-devel git docker", log)

    def test_install_profile_packages_handles_missing_preview_command(self):
        _write_executable(self.bin / "mulios-profile", "exit 1\n")
        worker = self.worker("gaming")
        worker.network_available = True
        with mock.patch.object(worker, "pacman_install") as pacman_install:
            worker.install_profile_packages()
        pacman_install.assert_not_called()

    def test_enable_profile_services_in_target_chroot(self):
        services_log = Path(self.tmp.name) / "services_calls"
        self._exe("systemctl", f'echo "$@" >> {services_log}\nexit 0\n')
        self._profile_preview_command(
            {"services": {"enable": ["docker.service"], "disable": []}}
        )
        worker = self.worker("code")
        worker.enable_profile_services()
        self.assertEqual(
            services_log.read_text().strip(), "enable docker.service"
        )
        log = nw.LOG_PATH.read_text(encoding="utf-8")
        self.assertIn("Enabled profile services: docker.service", log)

    def test_enable_profile_services_failure_is_a_warning(self):
        self._exe("systemctl", "echo failed >&2; exit 1\n")
        self._profile_preview_command(
            {"services": {"enable": ["docker.service"], "disable": []}}
        )
        worker = self.worker("code")
        worker.enable_profile_services()
        log = nw.LOG_PATH.read_text(encoding="utf-8")
        self.assertIn("Could not enable profile services", log)

    def test_live_iso_packages_stay_lean(self):
        repo_root = Path(__file__).resolve().parents[4]
        packages = {
            line.strip()
            for line in (repo_root / "packages.x86_64").read_text(
                encoding="utf-8"
            ).splitlines()
            if line.strip() and not line.startswith("#")
        }
        self.assertIn("linux-mulios-profiles", packages)
        for forbidden in (
            "steam",
            "gamemode",
            "mangohud",
            "lutris",
            "wine",
            "vulkan-tools",
            "base-devel",
            "docker",
            "libreoffice-fresh",
            "zotero",
            "firewalld",
            "dnscrypt-proxy",
            "rocm-hip-sdk",
            "cuda",
            "scx-scheds",
        ):
            self.assertNotIn(forbidden, packages)


if __name__ == "__main__":
    unittest.main()
