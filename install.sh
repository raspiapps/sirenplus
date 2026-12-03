#!/bin/bash
set -e

sudo apt-get update
sudo apt-get install -y python3 python3-numpy python3-gi gir1.2-gtk-3.0 pipewire-bin alsa-utils ffmpeg wget

TEMP_DEB="/tmp/sirenplus_1.0.0_all.deb"
wget -q --show-progress "https://github.com/raspiapps/sirenplus/releases/download/v1.0.0/sirenplus_1.0.0_all.deb" -O "$TEMP_DEB"
sudo apt-get install -y "$TEMP_DEB"
rm -f "$TEMP_DEB"
