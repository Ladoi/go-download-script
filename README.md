# Go Download Script

[![Platform tests](https://github.com/Ladoi/go-download-script/actions/workflows/platform-tests.yml/badge.svg?branch=main)](https://github.com/Ladoi/go-download-script/actions/workflows/platform-tests.yml)

Install [Go](https://go.dev) on **Linux, macOS or Windows** with one command. The script finds out which system and CPU you have, downloads the matching official build, checks it, installs it and puts it on your `PATH`.

![The installer running in a terminal](assets/demo.gif)

<sub>A real run on Ubuntu. The download and unpack steps are sped up 4×.</sub>

- **Right build for your hardware:** Intel, AMD, Apple Silicon, ARM, RISC-V and more.
- **Safe:** every download is verified with SHA-256, and the new Go is tested before it replaces the old one.
- **Nothing extra to install:** only Python is needed. No `wget`, `tar` or pip packages.

## Supported platforms

| System | CPUs | Tested on |
| --- | --- | --- |
| macOS 15 and 26 | `arm64` (Apple Silicon), `amd64` (Intel) | GitHub's Macs |
| Windows 11 | `amd64`, `arm64` | A PC and GitHub's ARM machines |
| Windows Server 2025 | `amd64` | GitHub's machines |
| Linux | `amd64`, `arm64` | Ubuntu 24.04. On `amd64` also Debian 12, Fedora and Arch |
| Linux | `386`, `armv6l` (also used for ARMv7), `riscv64`, `ppc64le`, `s390x` | Alpine, with emulated CPUs |

The [platform tests](.github/workflows/platform-tests.yml) repeat the macOS, Windows and Ubuntu installations whenever the code changes.

Python does not always know the real CPU. You still get the native `arm64` build when Python runs under Rosetta on an Apple Silicon Mac, or is an emulated x86 build on Windows on ARM.

### 🚧 Currently working on

These are not tested yet. The script already contains code for them and shows a notice on untested CPUs, but don't rely on it.

- **macOS 14** and older
- **Windows 10** and older, and **32-bit Windows**
- **32-bit Raspberry Pi OS on a 64-bit Raspberry Pi**
- **Linux on `ppc64`, `loong64` and MIPS**, and Linux kernels older than 3.2

## Requirements

- Python 3.8 or newer
- An internet connection
- About 400 MB of free disk space during the installation (Go itself uses about 250 MB)

## Step by step

### Linux

1. **Check that you have Python and Git.**

   ```bash
   python3 --version
   git --version
   ```

   If one is missing, install both:

   | Distribution | Command |
   | --- | --- |
   | Ubuntu, Debian | `sudo apt update && sudo apt install python3 git` |
   | Fedora | `sudo dnf install python3 git` |
   | Arch | `sudo pacman -Syu python git` |

2. **Download this repository.**

   ```bash
   git clone https://github.com/Ladoi/go-download-script.git
   cd go-download-script
   ```

3. **Run the script.**

   ```bash
   python3 script.py
   ```

   Don't put `sudo` in front. The script asks for your password itself, just before it writes to `/usr/local/go`.

4. **Open a new terminal and check the result.**

   ```bash
   go version
   ```

### macOS

1. **Check that you have Python and Git.** Open **Terminal** and run:

   ```bash
   python3 --version
   git --version
   ```

   If macOS offers to install the *Command Line Developer Tools*, accept. They include both.

2. **Download this repository.**

   ```bash
   git clone https://github.com/Ladoi/go-download-script.git
   cd go-download-script
   ```

3. **Run the script.**

   ```bash
   python3 script.py
   ```

   Don't put `sudo` in front. The script asks for your password itself, just before it writes to `/usr/local/go`.

4. **Open a new terminal window and check the result.**

   ```bash
   go version
   ```

   The end of the line shows your CPU: `darwin/arm64` on Apple Silicon (M1 and later), `darwin/amd64` on Intel.

### Windows

1. **Check that you have Python and Git.** Open **PowerShell** or **Windows Terminal** and run:

   ```powershell
   python --version
   git --version
   ```

   If one is missing, install it with `winget`, then open a new terminal:

   ```powershell
   winget install Python.Python.3.13
   winget install Git.Git
   ```

2. **Download this repository.**

   ```powershell
   git clone https://github.com/Ladoi/go-download-script.git
   cd go-download-script
   ```

3. **Run the script.** Administrator rights are not needed.

   ```powershell
   python script.py
   ```

4. **Open a new terminal and check the result.**

   ```powershell
   go version
   ```

> No Git? On the GitHub page choose **Code → Download ZIP**, unpack it, open a terminal in that folder and continue with step 3.

## Options

| Option | What it does |
| --- | --- |
| `--dry-run` | Shows what would be installed and changes nothing |
| `--version 1.26` | Installs the newest 1.26 release. An exact version such as `1.26.3` also works |
| `--dir FOLDER` | Installs into another folder |
| `--arch ARCH` | Overrides the detected CPU, for example `--arch arm64` |
| `--no-path` | Leaves your `PATH` alone |
| `--no-animation` | Prints plain progress lines |

Examples:

```bash
# See what the script detects, without installing
python3 script.py --dry-run

# Install without administrator rights on Linux or macOS
python3 script.py --dir ~/.local/go
```

To preview only the animations, run `python3 animations.py`. They switch off by themselves when the output goes to a file or a CI log, and the colours respect [`NO_COLOR`](https://no-color.org).

## What the script changes

| | Linux | macOS | Windows |
| --- | --- | --- | --- |
| **Go folder** | `/usr/local/go` | `/usr/local/go` | `%LOCALAPPDATA%\Programs\Go` |
| **PATH for you** | `~/.bashrc`, `~/.zshrc`, fish config or `~/.profile`, depending on your shell | `~/.zshrc`, or the file your shell uses | Your user `Path` variable |
| **PATH for everyone** | `/etc/profile.d/go.sh` | `/etc/paths.d/go` | – |

With a `--dir` you can write to yourself, only your own `PATH` is changed.

An existing Go in the same folder is **replaced**. The old version is put back if anything goes wrong, and a folder that holds something other than Go is never touched.

## Updating

Run the script again. It installs the newest version, or tells you that you already have it.

```bash
git pull
python3 script.py
```

## Uninstalling

**Linux**

```bash
sudo rm -rf /usr/local/go /etc/profile.d/go.sh
```

**macOS**

```bash
sudo rm -rf /usr/local/go /etc/paths.d/go
```

On both, also delete the `# Go` line and the `export PATH=…` line below it from your shell file, for example `~/.bashrc` or `~/.zshrc`.

**Windows**

```powershell
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\Programs\Go"
```

Then search the Start menu for *Edit environment variables for your account* and remove the `Programs\Go\bin` entry from `Path`.

## Troubleshooting

**`go` is not found after installing.**
Open a new terminal. Editors such as VS Code need a full restart.

**Windows still shows an old Go version.**
Another Go, usually from the official `.msi` installer, comes first in the system `Path`. The script warns you about this. Uninstall that one in **Settings → Apps**, then open a new terminal.

**"… is in use".**
Close editors and terminals that are using Go, then run the script again.

**"The new Go does not run on this system".**
Your old Go is still in place. Run with `--dry-run` to see what was detected, and use `--arch` if it is wrong. On Windows, use WSL 2 rather than WSL 1, which Go does not support.

**"Could not download from go.dev".**
Check your connection. Behind a proxy, set the `HTTPS_PROXY` environment variable first.

## License

[MIT](LICENSE)
