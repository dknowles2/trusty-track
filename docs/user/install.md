# Installing Trusty Track

**Most volunteers should use the [macOS App](install-mac.md) or [Windows App](install-windows.md).** They install like any normal desktop app and work right away on race day, with no command line required.

If you want a permanent home-server setup or a dedicated plug-in box, Docker and Raspberry Pi options are also available.

---

## Which method should I use?

| Method | Difficulty | Best for |
|--------|-----------|----------|
| [macOS App](install-mac.md) | Easy (Recommended) | Running a derby from a Mac laptop or desktop |
| [Windows App](install-windows.md) | Easy (Recommended) | Running a derby from a Windows laptop or desktop |
| [Docker](install-docker.md) | Technical | Running Trusty Track permanently on a home server or network storage box (NAS) |
| [Raspberry Pi](install-raspberry-pi.md) | Technical | Building a dedicated plug-in box that starts automatically when powered on |
| [From Source](install-from-source.md) | Developer | Developers who want to modify the code |

---

## Quick recommendations

**"I want to run a derby from my Mac or Windows laptop (recommended)"**
→ Download the [macOS app](install-mac.md) or [Windows app](install-windows.md).

**"I want to run it permanently on my home network"**
→ Use [Docker](install-docker.md) on a home server or network storage box (NAS), or set up a [Raspberry Pi](install-raspberry-pi.md).

**"I want a dedicated plug-in box for race day"**
→ Set up a [Raspberry Pi](install-raspberry-pi.md).

**"I'm a developer"**
→ [Run from source](install-from-source.md).

---

## System requirements

| Method | Operating System | Memory (RAM) | Disk Space |
|--------|------------------|--------------|------------|
| macOS App | macOS 12 (Monterey) or later | 512 MB | 200 MB |
| Windows App | Windows 10 or later (64-bit) | 512 MB | 200 MB |
| Docker | Any computer with Docker installed | 256 MB | 200 MB + race data |
| Raspberry Pi | Raspberry Pi OS Lite (64-bit) | 2 GB or more recommended | 8 GB SD card minimum |
| From Source | macOS, Linux, or Windows (using Windows Subsystem for Linux / WSL) | 512 MB | 500 MB |
