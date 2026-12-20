import json
import re
import subprocess

from PySide6.QtCore import QEvent, QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QGridLayout, QLabel, QButtonGroup, QPushButton,
)

from widgets.select_card import ProfileCard
from config.settings import DEFAULT_PROFILE_SLUG

PROFILE_ORDER = ("gaming", "code", "ai", "study", "privacy", "casual")


def _fallback_name(slug: str) -> str:
    return "AI" if slug == "ai" else slug.capitalize()


def _available_profiles():
    """Read profile list, previews, and status from the local MuliOS profile tool."""
    result = subprocess.run(
        ["mulios-profile", "list"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    output = f"{result.stdout}\n{result.stderr}".lower()
    available = [
        slug for slug in PROFILE_ORDER
        if re.search(rf"\b{re.escape(slug)}\b", output)
    ]
    if not available:
        raise RuntimeError(
            "mulios-profile list did not return any recognized profiles."
        )

    profiles = []
    for slug in available:
        preview = {}
        preview_error = ""
        try:
            preview_result = subprocess.run(
                ["mulios-profile", "preview", slug, "--json"],
                check=True,
                capture_output=True,
                text=True,
                timeout=15,
            )
            parsed = json.loads(preview_result.stdout)
            if isinstance(parsed, dict):
                preview = parsed
            else:
                preview_error = "preview was not a JSON object"
        except Exception as exc:
            preview_error = str(exc)
        name = str(preview.get("name", "")).strip() or _fallback_name(slug)
        description = str(preview.get("description", "")).strip()
        if not description:
            description = "Profile preview is unavailable from mulios-profile."
        profiles.append(
            {
                "slug": slug,
                "name": name,
                "description": description,
                "preview": preview,
                "preview_error": preview_error,
            }
        )

    status = {}
    try:
        status_result = subprocess.run(
            ["mulios-profile", "status", "--json"],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        parsed_status = json.loads(status_result.stdout)
        if isinstance(parsed_status, dict):
            status = parsed_status
    except Exception:
        status = {}
    return {"profiles": profiles, "status": status}


class _ProfileFetchWorker(QObject):
    loaded = Signal(object)
    failed = Signal(str)

    def run(self):
        try:
            self.loaded.emit(_available_profiles())
        except Exception as exc:
            self.failed.emit(str(exc))


class ProfilePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(12)

        title = QLabel("How will you primarily use this computer?")
        title.setObjectName("TitleLabel")
        title.setWordWrap(True)
        layout.addWidget(title)

        self.subtitle = QLabel(
            "Available profiles are read from mulios-profile. "
            "Custom is configured after installation with mulios-profile."
        )
        self.subtitle.setObjectName("SubtitleLabel")
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)

        self.refresh_button = QPushButton("Refresh profiles")
        self.refresh_button.setObjectName("SecondaryButton")
        self.refresh_button.clicked.connect(self.refresh_profiles)
        layout.addWidget(self.refresh_button)

        self.grid = QGridLayout()
        self.grid.setSpacing(14)
        layout.addLayout(self.grid)

        self.preview_label = QLabel("")
        self.preview_label.setObjectName("SubtitleLabel")
        self.preview_label.setWordWrap(True)
        layout.addWidget(self.preview_label)
        layout.addStretch()

        self.button_group = QButtonGroup(self)
        self.button_group.setExclusive(True)
        self._slug_by_button = {}
        self._name_by_slug = {}
        self._preview_by_slug = {}
        self._preview_error_by_slug = {}
        self._status = {}
        self._available_slugs = []
        self._refresh_thread = None
        self._refresh_worker = None
        self.refresh_profiles(initial=True)

    def _render_profiles(self, profiles):
        profiles = [item for item in profiles if isinstance(item, dict) and "slug" in item]
        slugs = [item["slug"] for item in profiles]
        if self._slug_by_button:
            previous = self.selected_profile()
        else:
            status_profile = str(self._status.get("active_profile", "")).strip().lower()
            previous = (
                status_profile if status_profile in slugs else DEFAULT_PROFILE_SLUG
            )

        for button in self.button_group.buttons():
            self.button_group.removeButton(button)
            self.grid.removeWidget(button)
            button.deleteLater()

        self._slug_by_button = {}
        self._name_by_slug = {}
        self._preview_by_slug = {}
        self._preview_error_by_slug = {}
        self._available_slugs = [item["slug"] for item in profiles]

        for i, item in enumerate(profiles):
            slug = item["slug"]
            name = item.get("name") or _fallback_name(slug)
            description = item.get("description", "")
            card = ProfileCard("", name, description)
            row, col = divmod(i, 3)
            self.grid.addWidget(card, row, col)
            self.button_group.addButton(card)
            card.installEventFilter(self)
            card.toggled.connect(
                lambda checked, card_slug=slug: self._update_preview(card_slug)
                if checked
                else None
            )
            self._slug_by_button[card] = slug
            self._name_by_slug[slug] = name
            self._preview_by_slug[slug] = item.get("preview") or {}
            self._preview_error_by_slug[slug] = item.get("preview_error", "")

        selected = previous if previous in self._available_slugs else self._available_slugs[0]
        for button, slug in self._slug_by_button.items():
            button.setChecked(slug == selected)
        self._update_preview(selected)

    def _update_preview(self, slug):
        name = self._name_by_slug.get(slug, _fallback_name(slug))
        preview = self._preview_by_slug.get(slug) or {}
        if not preview:
            error = self._preview_error_by_slug.get(slug, "")
            self.preview_label.setText(
                f"Preview unavailable for {name} from mulios-profile."
                + (f" ({error})" if error else "")
            )
            return
        lines = []
        active = self._status.get("active_profile")
        kernel = self._status.get("kernel_release")
        if active or kernel:
            active_text = (
                "No profile active yet"
                if active in (None, "", "none")
                else f"Active profile: {active}"
            )
            lines.append(
                active_text + (f" · Kernel {kernel}" if kernel else "")
            )
        packages = preview.get("packages") or {}
        repo = packages.get("repo") or []
        aur = packages.get("aur") or []
        groups = packages.get("optional_groups") or {}
        lines.append("Packages: " + (" ".join(repo) or "none"))
        if aur:
            lines.append("AUR (manual): " + " ".join(aur))
        if groups:
            lines.append(
                "Optional groups: "
                + ", ".join(
                    f"{group} ({' '.join(items) or 'empty'})"
                    for group, items in groups.items()
                )
            )
        scheduler = preview.get("scheduler") or {}
        scheduler_text = scheduler.get("profile") or "kernel default (EEVDF)"
        command = scheduler.get("command") or []
        if command:
            scheduler_text += " (" + " ".join(command) + ")"
        lines.append("Scheduler: " + scheduler_text)
        services = preview.get("services") or {}
        enable = services.get("enable") or []
        disable = services.get("disable") or []
        if enable or disable:
            lines.append(
                f"Services: enable {' '.join(enable) or 'none'}; "
                f"disable {' '.join(disable) or 'none'}"
            )
        for warning in preview.get("warnings") or []:
            lines.append(f"Warning: {warning}")
        self.preview_label.setText("\n".join(lines))

    def eventFilter(self, watched, event):
        # Home and End jump to the first or last available profile card.
        if (
            event.type() == QEvent.KeyPress
            and event.key() in (Qt.Key_Home, Qt.Key_End)
            and self._available_slugs
        ):
            target_slug = (
                self._available_slugs[0]
                if event.key() == Qt.Key_Home
                else self._available_slugs[-1]
            )
            for button, slug in self._slug_by_button.items():
                if slug == target_slug:
                    button.setChecked(True)
                    button.setFocus()
                    return True
        return super().eventFilter(watched, event)

    def refresh_profiles(self, initial=False):
        if self._refresh_thread is not None:
            return

        self.refresh_button.setEnabled(False)
        self.refresh_button.setText("Checking..." if initial else "Refreshing...")
        self.subtitle.setText("Running mulios-profile list and preview...")

        thread = QThread(self)
        worker = _ProfileFetchWorker()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.loaded.connect(self._profiles_loaded)
        worker.failed.connect(self._profiles_failed)
        worker.loaded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._refresh_finished)
        thread.finished.connect(thread.deleteLater)
        self._refresh_thread = thread
        self._refresh_worker = worker
        thread.start()

    def _profiles_loaded(self, payload):
        if isinstance(payload, dict):
            profiles = payload.get("profiles") or []
            self._status = payload.get("status") or {}
        else:
            profiles = []
            self._status = {}
        self._render_profiles(profiles)
        self.subtitle.setText(
            f"Loaded {len(profiles)} profiles from mulios-profile. "
            "Custom is configured after installation with mulios-profile."
        )
        self.refresh_button.setText("Refresh profiles")
        self.refresh_button.setEnabled(True)

    def _profiles_failed(self, error):
        self.subtitle.setText(f"Could not list MuliOS profiles: {error}")
        self.refresh_button.setText("Retry profiles")
        self.refresh_button.setEnabled(True)

    def _refresh_finished(self):
        self._refresh_thread = None
        self._refresh_worker = None

    def selected_profile(self) -> str:
        checked = self.button_group.checkedButton()
        return self._slug_by_button.get(checked, DEFAULT_PROFILE_SLUG)

    def selected_profile_name(self) -> str:
        slug = self.selected_profile()
        return self._name_by_slug.get(slug, _fallback_name(DEFAULT_PROFILE_SLUG))

    def selected_profile_preview(self) -> dict:
        return self._preview_by_slug.get(self.selected_profile(), {})

    def available_profiles(self):
        return list(self._available_slugs)
