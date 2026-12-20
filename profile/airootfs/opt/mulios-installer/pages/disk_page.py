from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QComboBox,
)

from backend.disk_plan import describe_layout, plan_alongside_install
from backend.system_info import list_disks


class DiskPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(12)

        title = QLabel("Select installation disk")
        title.setObjectName("TitleLabel")
        layout.addWidget(title)

        subtitle = QLabel(
            "Choose the disk and how MuliOS should use it. Erase-disk mode "
            "replaces the whole disk; dual-boot mode keeps existing systems, "
            "reuses their EFI System Partition, and creates MuliOS in "
            "unallocated free space."
        )
        subtitle.setObjectName("SubtitleLabel")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        warning = QLabel(
            "WARNING: Erase-disk mode destroys all data on the selected disk. "
            "Dual-boot mode never erases existing partitions, but creating a "
            "new partition cannot be undone."
        )
        warning.setObjectName("WarningLabel")
        warning.setWordWrap(True)
        layout.addWidget(warning)

        self.disk_list = QListWidget()
        self.disk_list.setSelectionMode(
            QListWidget.SingleSelection
        )
        self.disk_list.currentItemChanged.connect(self._update_details)
        layout.addWidget(self.disk_list, stretch=1)

        mode_row = QHBoxLayout()
        mode_label = QLabel("Installation mode")
        mode_label.setObjectName("SectionLabel")
        mode_row.addWidget(mode_label)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Erase disk and install MuliOS", "erase")
        self.mode_combo.addItem(
            "Install alongside existing systems (dual-boot)", "alongside"
        )
        self.mode_combo.currentIndexChanged.connect(self._update_details)
        mode_row.addWidget(self.mode_combo, stretch=1)
        layout.addLayout(mode_row)

        self.details_label = QLabel(
            "Select a disk to see its partitions and unallocated space."
        )
        self.details_label.setObjectName("SubtitleLabel")
        self.details_label.setWordWrap(True)
        layout.addWidget(self.details_label)

        refresh_row = QHBoxLayout()

        refresh_btn = QPushButton("Rescan disks")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self.refresh_disks)

        refresh_row.addWidget(refresh_btn)
        refresh_row.addStretch()

        layout.addLayout(refresh_row)

        self.refresh_disks()

    def refresh_disks(self):
        self.disk_list.blockSignals(True)
        self.disk_list.clear()

        disks = list_disks()

        if not disks:
            self.disk_list.addItem(
                "No disks detected - is this running as root?"
            )
            self.disk_list.blockSignals(False)
            self._update_details()
            return

        for disk in disks:
            path = disk["path"]
            size = disk.get("size", "?")
            model = disk.get("model", "Unknown")
            transport = disk.get("transport", "")
            removable = disk.get("removable", False)
            mountpoints = disk.get("mountpoints", [])
            partitions = disk.get("partitions", [])
            free_gib = float(disk.get("free_bytes", 0)) / (1024 ** 3)

            details = [
                path,
                str(size),
                model,
            ]

            if transport:
                details.append(transport)

            if removable:
                details.append("REMOVABLE")

            if mountpoints:
                details.append(
                    "MOUNTED: " +
                    ", ".join(mountpoints)
                )

            label = "   -   ".join(details)
            if partitions:
                label += (
                    f"\n   {len(partitions)} existing partition(s), "
                    f"{free_gib:.1f} GiB unallocated"
                )
            else:
                label += "\n   No existing partitions"

            item = QListWidgetItem(label)
            item.setData(1000, path)
            item.setData(1001, disk)
            if mountpoints:
                item.setToolTip(
                    "This disk currently has mounted filesystems. Erase mode "
                    "cannot use it until they are unmounted; dual-boot mode "
                    "leaves them untouched."
                )
            self.disk_list.addItem(item)

        # Do not automatically select a destructive target.
        self.disk_list.clearSelection()
        self.disk_list.setCurrentItem(None)
        self.disk_list.blockSignals(False)
        self._update_details()

    def _selected_item(self):
        return self.disk_list.currentItem()

    def selected_disk(self):
        item = self._selected_item()

        if item is None:
            return None

        return item.data(1000)

    def _selected_data(self):
        item = self._selected_item()
        if item is None:
            return None
        data = item.data(1001)
        if isinstance(data, dict):
            return data
        path = item.data(1000)
        if path:
            return {"path": path, "layout": None}
        return None

    def selected_mode(self) -> str:
        mode = self.mode_combo.currentData()
        return str(mode or "erase")

    def selected_layout(self) -> dict | None:
        data = self._selected_data()
        if not data:
            return None
        layout = data.get("layout")
        if isinstance(layout, dict):
            return layout
        return None

    def plan(self) -> dict | None:
        layout = self.selected_layout()
        if layout is None:
            return None
        return plan_alongside_install(layout)

    def mode_summary(self) -> str:
        if self.selected_mode() == "alongside":
            plan = self.plan()
            if not plan:
                return "Install alongside existing systems"
            if not plan.get("ok"):
                return "Install alongside existing systems (not ready)"
            esp = plan["esp"]["path"]
            return (
                "Install alongside existing systems "
                f"(reuse ESP {esp}, new root {plan['root_size'] / (1024 ** 3):.1f} GiB)"
            )
        return "Erase disk"

    def validate(self) -> tuple[bool, str]:
        if not self.selected_disk():
            return False, "Select a disk to continue."
        if self.selected_mode() == "alongside":
            layout = self.selected_layout()
            if layout is None:
                return False, "Could not read the selected disk layout."
            plan = plan_alongside_install(layout)
            if not plan.get("ok"):
                return False, plan.get("error", "Dual-boot layout is not possible.")
        return True, ""

    def _update_details(self, *_args):
        data = self._selected_data()
        if not data:
            self.details_label.setText(
                "Select a disk to see its partitions and unallocated space."
            )
            return
        layout = data.get("layout")
        if not isinstance(layout, dict):
            self.details_label.setText(
                "Disk layout information is unavailable; rescan the disks."
            )
            return
        summary = describe_layout(layout)
        if self.selected_mode() == "alongside":
            plan = plan_alongside_install(layout)
            if plan.get("ok"):
                extra = (
                    f" Ready to install alongside existing systems using "
                    f"{plan['esp']['path']} and a new "
                    f"{plan['root_size'] / (1024 ** 3):.1f} GiB root partition."
                )
            else:
                extra = f" Cannot use dual-boot mode: {plan.get('error', '')}"
        else:
            extra = " Erase mode will destroy all data on this disk."
        self.details_label.setText(summary + "." + extra)
