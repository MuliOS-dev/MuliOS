from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class DesktopPage(QWidget):
    """Fixed COSMIC desktop with MuliOS Essential defaults."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(12)

        title = QLabel("Desktop environment")
        title.setObjectName("TitleLabel")
        layout.addWidget(title)

        subtitle = QLabel(
            "MuliOS uses the COSMIC desktop with our Essential defaults, "
            "MuliOS icons and MuliOS wallpapers."
        )
        subtitle.setObjectName("SubtitleLabel")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        desktop_card = QLabel("COSMIC with Essential DE")
        desktop_card.setObjectName("FixedChoiceCard")
        layout.addWidget(desktop_card)

        details = QLabel(
            "COSMIC Wayland session\n"
            "COSMIC panel, launcher, files and settings\n"
            "MuliOS 27 icon theme and MuliOS wallpapers\n"
            "COSMIC Greeter login"
        )
        details.setObjectName("SubtitleLabel")
        details.setWordWrap(True)
        layout.addWidget(details)
        layout.addStretch()

    def selected_desktop(self):
        return "essential"
