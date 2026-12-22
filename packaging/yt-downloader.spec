Name:           yt-downloader
Version:        %{?app_version}%{!?app_version:0.1.0}
Release:        1%{?dist}
Summary:        Download YouTube videos in full quality, up to 8K
License:        GPL-3.0-or-later
URL:            https://github.com/MCOperatingSystem/yt-downloader
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
BuildRequires:  desktop-file-utils
Requires:       python3 >= 3.11
Requires:       python3-pyqt6
Requires:       /usr/bin/ffmpeg
Recommends:     python3-brotli

%description
Paste a link, pick a quality the video really has (up to 8K, or just the
sound) and download it. Playlists too. Keeps its YouTube part (yt-dlp) up to
date by itself.

%prep
%autosetup

%build

%install
packaging/install.sh %{buildroot} %{version}

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/yt-downloader.desktop

%files
%license LICENSE
%doc README.md
%{_bindir}/yt-downloader
%{_prefix}/lib/yt-downloader/
%{_datadir}/applications/yt-downloader.desktop
%{_datadir}/yt-downloader/
