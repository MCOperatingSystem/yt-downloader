#!/usr/bin/bash
# Builds YT Downloader's .deb (Debian, Ubuntu) into out/.  Usage: build-deb.sh VERSION
set -euo pipefail
version=$1
root=$(mktemp -d)
chmod 755 "$root"
packaging/install.sh "$root" "$version"
install -Dm644 LICENSE "$root/usr/share/doc/yt-downloader/copyright"
mkdir -p "$root/DEBIAN"
cat > "$root/DEBIAN/control" <<CONTROL
Package: yt-downloader
Version: $version-1
Architecture: all
Maintainer: MC OS <noreply@github.com>
Depends: python3 (>= 3.11), python3-pyqt6, ffmpeg
Recommends: python3-brotli
Section: video
Priority: optional
Homepage: https://github.com/MCOperatingSystem/yt-downloader
Description: Download YouTube videos in full quality, up to 8K
 Paste a link, pick a quality the video really has (up to 8K, or just the
 sound) and download it. Playlists too. Keeps its YouTube part (yt-dlp) up
 to date by itself.
CONTROL
mkdir -p out
dpkg-deb --root-owner-group --build "$root" "out/yt-downloader_${version}-1_all.deb"
rm -rf "$root"
