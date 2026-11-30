#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo 'Run with sudo on the Raspberry Pi.' >&2
    exit 1
fi
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
for tool in python3 dig smartctl unbound-control curl chromium; do
    command -v "$tool" >/dev/null || { echo "Missing prerequisite: $tool" >&2; exit 1; }
done
python3 -c 'import yaml'

if ! getent passwd rack-panel >/dev/null; then
    useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin rack-panel
fi
install -d -m 0755 /opt/rack-panel /opt/rack-panel/web /opt/rack-panel/web/fonts /etc/rack-panel /var/lib/rack-panel \
    /usr/local/lib/systemd/user
install -m 0644 "$source_dir/panel.py" /opt/rack-panel/panel.py
for name in index.html panel.js panel.css fonts/doto.woff2 fonts/martian-mono.woff2 fonts/OFL-Doto.txt \
    fonts/OFL-Martian-Mono.txt; do
    install -m 0644 "$source_dir/web/$name" "/opt/rack-panel/web/$name"
done
# Optional personal artwork from the ignored local folder. The server checks the file type itself.
for candidate in "$source_dir/local/artwork.webp" "$source_dir/local/artwork.gif" "$source_dir/local/artwork.png"; do
    if [ -f "$candidate" ]; then
        install -m 0644 "$candidate" /var/lib/rack-panel/artwork
        break
    fi
done
if [ ! -e /etc/rack-panel/config.json ]; then
    install -m 0644 "$source_dir/config.example.json" /etc/rack-panel/config.json
fi
for name in rack-panel.service rack-panel-facts.service rack-panel-facts.timer; do
    install -m 0644 "$source_dir/systemd/$name" "/etc/systemd/system/$name"
done
install -m 0644 "$source_dir/systemd/rack-panel-kiosk.service" /usr/local/lib/systemd/user/
install -m 0644 "$source_dir/systemd/rack-panel-kiosk.desktop" /opt/rack-panel/
systemctl daemon-reload
systemctl start rack-panel-facts.service
systemctl enable --now rack-panel-facts.timer rack-panel.service
systemctl restart rack-panel.service
