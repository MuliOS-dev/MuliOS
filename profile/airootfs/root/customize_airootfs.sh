#!/usr/bin/env bash
set -e

# Pre-create the live session account while building the ISO.
if ! id liveuser >/dev/null 2>&1; then
    useradd -m -G wheel,audio,video,render,network -s /bin/bash liveuser
fi

passwd -d liveuser

# cosmic-greeter.service uses cosmic-greeter.toml. Drop greetd's example
# config installed by the greetd package so only the MuliOS config remains.
rm -f /etc/greetd/config.toml

# Geoclue is used on demand by cosmic-settings-daemon; the demo agent is not
# needed at login.
rm -f /etc/xdg/autostart/geoclue-demo-agent.desktop

# Start the keyring only on demand through systemd sockets and D-Bus.
rm -f /etc/xdg/autostart/gnome-keyring-secrets.desktop \
    /etc/xdg/autostart/gnome-keyring-pkcs11.desktop

# D-Bus activation starts the daemon and exits cleanly. The package Exec
# lines use --foreground, which leaves a second lingering process, so remove
# the flag after pacstrap installs the unit files.
sed -i 's/ --foreground//g' \
    /usr/share/dbus-1/services/org.freedesktop.secrets.service \
    /usr/share/dbus-1/services/org.gnome.keyring.service \
    /usr/share/dbus-1/services/org.freedesktop.impl.portal.Secret.service

# Do not prestart the keyring daemon at session startup. It starts on demand
# through systemd sockets or D-Bus; keep only SSH_AUTH_SOCK discovery.
python3 - <<'PY'
from pathlib import Path

path = Path("/usr/bin/start-cosmic")
text = path.read_text()
old = '''# Start gnome keyring components if the daemon is active
# -> check if $XDG_RUNTIME_DIR/keyring exists
if [ -d "$XDG_RUNTIME_DIR/keyring" ]; then

    # Use PATH lookup instead of hardcoding /usr/bin
    if command -v gnome-keyring-daemon >/dev/null 2>&1; then
        eval "$(gnome-keyring-daemon --start --components=pkcs11,secrets,ssh > /dev/null 2>&1)"
    else
        echo "gnome-keyring-daemon not found in PATH" >&2
    fi
'''
new = '''# Keep SSH agent discovery for an existing keyring socket.
# The keyring daemon starts on demand via systemd sockets or D-Bus.
if [ -d "$XDG_RUNTIME_DIR/keyring" ]; then
'''
if old not in text:
    raise SystemExit("start-cosmic keyring block missing")
path.write_text(text.replace(old, new, 1))
PY

# NetworkManager owns networking. Drop the archiso networkd default so it
# does not run a second network manager or fail wait-online without a NIC.
systemctl disable systemd-networkd.service systemd-networkd.socket \
    systemd-networkd-wait-online.service 2>/dev/null || true
rm -f /etc/systemd/system/multi-user.target.wants/systemd-networkd.service \
    /etc/systemd/system/sockets.target.wants/systemd-networkd.socket \
    /etc/systemd/system/network-online.target.wants/systemd-networkd-wait-online.service

# Mask networkd too: NetworkManager owns networking and socket or D-Bus
# activation must not start networkd or fail wait-online without a NIC.
ln -sfn /dev/null /etc/systemd/system/systemd-networkd.service
ln -sfn /dev/null /etc/systemd/system/systemd-networkd.socket
ln -sfn /dev/null /etc/systemd/system/systemd-networkd-wait-online.service
# systemd-timesyncd still syncs time; do not block boot waiting for NTP on
# live systems without a network.
rm -f /etc/systemd/system/sysinit.target.wants/systemd-time-wait-sync.service

install -d /etc/systemd/system-preset
cat > /etc/systemd/system-preset/00-mulios-no-networkd.preset <<'EOF'
disable systemd-networkd.service
disable systemd-networkd.socket
disable systemd-networkd-wait-online.service
disable systemd-homed.service
disable systemd-homed-activate.service
disable systemd-nsresourced.socket
EOF

# cosmic-greeter ships a sysusers.d account and tmpfiles entries. systemd
# creates them during boot; no live overlay user is needed.

# Ensure core home & XDG directories exist with liveuser ownership before
# copying skeleton files.
install -d -o liveuser -g liveuser -m 0755 \
    /home/liveuser \
    /home/liveuser/.config \
    /home/liveuser/.local \
    /home/liveuser/.local/share \
    /home/liveuser/.local/state \
    /home/liveuser/.cache \
    /home/liveuser/Desktop

# useradd normally copies /etc/skel, but explicitly synchronize the desktop
# defaults so rebuilds remain deterministic if the account already exists.
if [ -d /etc/skel/.config ]; then
    cp -a /etc/skel/.config/. /home/liveuser/.config/
fi

if [ -d /etc/skel/.local ]; then
    cp -a /etc/skel/.local/. /home/liveuser/.local/
fi

if [ -d /etc/skel/Desktop ]; then
    cp -a /etc/skel/Desktop/. /home/liveuser/Desktop/
fi

# Force the canonical MuliOS Fastfetch configuration for the live user.
if [ -f /etc/fastfetch/config.jsonc ]; then
    install -d -o liveuser -g liveuser -m 0755 /home/liveuser/.config/fastfetch
    install -o liveuser -g liveuser -m 0644 /etc/fastfetch/config.jsonc /home/liveuser/.config/fastfetch/config.jsonc
fi
rm -f /home/liveuser/.config/fastfetch/config.conf /home/liveuser/.config/fastfetch/config.json

# Enable the sound server user units for every account (live and installed).
# PipeWire/WirePlumber are desktop-independent and used by COSMIC.
for unit in pipewire.service pipewire.socket pipewire-pulse.service pipewire-pulse.socket wireplumber.service; do
    systemctl --global enable "$unit" 2>/dev/null || true
done

# Final ownership sweep so no file created during customization remains root-owned.
chown -R liveuser:liveuser /home/liveuser 2>/dev/null || true

install -d -m 0750 /etc/sudoers.d
cat > /etc/sudoers.d/mulios-installer <<'EOF'
liveuser ALL=(ALL:ALL) NOPASSWD: SETENV: ALL
EOF
chmod 0440 /etc/sudoers.d/mulios-installer

# Guarantee live helpers are executable in the final airootfs.
for launcher in \
    /usr/local/bin/mulios-installer \
    /usr/local/bin/mulios-taskmanager \
    /usr/local/bin/mulios-credits \
    /usr/local/bin/mulios-polkit-agent \
    /usr/local/bin/mulios-first-pacman-sync \
    /usr/local/bin/mulios-live-session \
    /usr/local/bin/cosmic-launcher \
    /usr/local/bin/cosmic-app-library \
    /usr/local/bin/cosmic-workspaces \
    /usr/local/bin/cosmic-comp \
    /usr/local/bin/dbus-send \
    /etc/NetworkManager/dispatcher.d/90-mulios-first-sync
do
    if [ -f "$launcher" ]; then
        chmod 0755 "$launcher"
    fi
done

# Desktop shortcut files are executable .desktop launchers.
chmod 0755 /home/liveuser/Desktop/*.desktop /etc/skel/Desktop/*.desktop 2>/dev/null || true

# The menu entry's TryExec points to the compiled application.
if [ -f /usr/bin/mulios-taskmanager ]; then
    chmod 0755 /usr/bin/mulios-taskmanager
fi

# Keep the NetworkManager dispatcher running so the first-Internet pacman
# database sync fires immediately after a connection becomes active.
systemctl enable NetworkManager-dispatcher.service 2>/dev/null || true
