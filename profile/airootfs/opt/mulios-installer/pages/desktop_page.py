from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class DesktopPage(QWidget):
    """Fixed Essential-DE desktop on the niri Wayland compositor."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(12)

        title = QLabel("Desktop environment")
        title.setObjectName("TitleLabel")
        layout.addWidget(title)

        subtitle = QLabel(
            "MuliOS uses Essential-DE on the niri Wayland compositor with "
            "Aluminium Liquid Glass rendering."
        )
        subtitle.setObjectName("SubtitleLabel")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        desktop_card = QLabel("Essential-DE")
        desktop_card.setObjectName("FixedChoiceCard")
        layout.addWidget(desktop_card)

        details = QLabel(
            "Native Wayland session\n"
            "niri scrollable-tiling window management\n"
            "Essential-DE panel, launcher and settings\n"
            "Aluminium Liquid Glass with graphics fallback\n"
            "greetd + tuigreet login and Essential lock screen"
        )
        details.setObjectName("SubtitleLabel")
        details.setWordWrap(True)
        layout.addWidget(details)
        layout.addStretch()

    def selected_desktop(self):
        return "essential"
