#!/bin/bash
# Puts ffmpeg and ffprobe for this Mac in the folder "tools": the FFmpeg of PyPI's imageio-ffmpeg
# (with x264) and the ffprobe of npm's @ffprobe-installer.
set -euo pipefail
mkdir -p tools
python -m pip install --disable-pip-version-check -q imageio-ffmpeg
cp "$(python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')" tools/ffmpeg
if [[ $(uname -m) == arm64 ]]; then
  chip=arm64 version=5.0.1 sum=27069fc32879761968823c3ce5353d3c6573f5df7d83d40b60bc2d878e886d39
else
  chip=x64 version=5.1.0 sum=efe50b1fc86deb59a0263013a3f2c08ad5771ad1258a436e117e44b75ec8bd47
fi
file=$(mktemp)
curl -fsSL --retry 5 "https://registry.npmjs.org/@ffprobe-installer/darwin-$chip/-/darwin-$chip-$version.tgz" -o "$file"
echo "$sum  $file" | shasum -a 256 -c -
tar -xzf "$file" -C tools --strip-components 1 package/ffprobe
chmod +x tools/ffmpeg tools/ffprobe
tools/ffmpeg -hide_banner -version | head -1
tools/ffprobe -hide_banner -version | head -1
