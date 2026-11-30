#!/usr/bin/env bash
# Ubuntu/Debian sunucuda botu kurar ve systemd servisi olarak 7/24 çalıştırır.
# Kullanım: bu klasörde  sudo bash kurulum-linux.sh
set -euo pipefail
KLASOR="$(cd "$(dirname "$0")" && pwd)"
KULLANICI="${SUDO_USER:-$(whoami)}"

apt-get update
apt-get install -y python3 python3-venv ffmpeg

sudo -u "$KULLANICI" python3 -m venv "$KLASOR/.venv"
sudo -u "$KULLANICI" "$KLASOR/.venv/bin/pip" install --upgrade pip
sudo -u "$KULLANICI" "$KLASOR/.venv/bin/pip" install -r "$KLASOR/requirements.txt"
[ -f "$KLASOR/.env" ] || sudo -u "$KULLANICI" cp "$KLASOR/.env.example" "$KLASOR/.env"

cat > /etc/systemd/system/muzik-botu.service <<UNIT
[Unit]
Description=Discord muzik botu
After=network-online.target
Wants=network-online.target

[Service]
User=$KULLANICI
WorkingDirectory=$KLASOR
ExecStart=$KLASOR/.venv/bin/python $KLASOR/muzik_botu.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable muzik-botu
echo
echo "Kuruldu. Şimdi:  nano $KLASOR/.env   (DISCORD_TOKEN satırını doldur)"
echo "Sonra:          sudo systemctl start muzik-botu"
echo "Kayıtlar:       journalctl -u muzik-botu -f"
