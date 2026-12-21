#!/usr/bin/env bash
set -e

# Pre-create the live session account while building the ISO.
if ! id liveuser >/dev/null 2>&1; then
    useradd -m -G wheel,audio,video,render,network -s /bin/bash liveuser
fi

passwd -d liveuser

# greetd runs Essential Greeter as the unprivileged greeter user. The
# package ships a sysusers.d entry; create it explicitly so offline builds stay
# deterministic.
if ! id greeter >/dev/null 2>&1; then
    useradd -r -d /var/lib/greetd -s /bin/bash greeter
fi
install -d -o greeter -g greeter -m 0700 /var/lib/greetd
install -d -o greeter -g greeter -m 0755 /var/log/greetd
for group in video render input; do
    if getent group "$group" >/dev/null 2>&1; then
        usermod -aG "$group" greeter 2>/dev/null || true
    fi
done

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
# PipeWire/WirePlumber are desktop-independent and used by Essential-DE.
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
    /usr/local/bin/essential-session \
    /usr/local/bin/mulios-session \
    /usr/local/bin/mulios-polkit-agent \
    /usr/local/bin/mulios-logout \
    /usr/local/bin/mulios-first-pacman-sync \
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
