#!/usr/bin/bash
# Puts YT Downloader's files under DESTDIR (shared by the .rpm, .deb and Arch builds).
#   install.sh DESTDIR VERSION
set -euo pipefail
dest=$1 version=$2
src=$(cd "$(dirname "$0")/.." && pwd)
install -Dm755 "$src/src/yt-downloader" "$dest/usr/bin/yt-downloader"
install -dm755 "$dest/usr/lib/yt-downloader/yt_downloader"
install -m644 "$src"/src/yt_downloader/*.py "$dest/usr/lib/yt-downloader/yt_downloader/"
install -Dm644 "$src/data/yt-downloader.desktop" "$dest/usr/share/applications/yt-downloader.desktop"
install -dm755 "$dest/usr/share/yt-downloader"
echo "$version" > "$dest/usr/share/yt-downloader/version"
