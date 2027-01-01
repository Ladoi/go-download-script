"""Download and install Go on Linux, macOS or Windows, matched to this machine's CPU.

Needs Python 3.8+ and nothing else. Run `python3 script.py --help` for options.
"""
import argparse
import hashlib
import http.client
import json
import os
import platform
import re
import shlex
import shutil
import ssl
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from animations import UI

DOWNLOADS = "https://go.dev/dl/"
SYSTEM = {"Linux": "linux", "Darwin": "darwin", "Windows": "windows"}.get(platform.system())

# What platform.machine() may report -> the name Go uses for that CPU.
ARCHITECTURES = {
    "x86_64": "amd64", "amd64": "amd64", "x64": "amd64",
    "i386": "386", "i486": "386", "i586": "386", "i686": "386", "x86": "386",
    "arm64": "arm64", "aarch64": "arm64",
    "armv6l": "armv6l", "armv7l": "armv6l", "armv8l": "armv6l",
    "ppc64": "ppc64", "ppc64le": "ppc64le",
    "riscv64": "riscv64", "s390x": "s390x", "loongarch64": "loong64",
    "mips": "mips", "mips64": "mips64",
}

# (first Go release, oldest OS version it runs on), newest first.
# Source: https://go.dev/wiki/MinimumRequirements and the Go release notes.
MINIMUM_OS = {
    "darwin": [((1, 27), (13,)), ((1, 25), (12,)), ((1, 23), (11,)), ((1, 21), (10, 15)), ((1, 17), (10, 13))],
    "windows": [((1, 21), (10,))],
    "linux": [((1, 24), (3, 2))],
}
OS_LABEL = {"darwin": "macOS", "windows": "Windows", "linux": "Linux kernel"}

# Platforms where a full installation has been tested. Others still work on a best-effort basis, with a notice.
TESTED = {
    "linux": {"amd64", "386", "arm64", "armv6l", "ppc64le", "riscv64", "s390x"},
    "darwin": {"amd64", "arm64"},
    "windows": {"amd64", "arm64"},
}


class InstallError(Exception):
    """A problem worth explaining to the user in one line."""


# -- this machine ------------------------------------------------------------


def output_of(*command, **env):
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, **env})
    except OSError:
        return ""
    return result.stdout.decode(errors="replace").strip()


def numbers(version):
    """Major and minor version: "go1.27.5" -> (1, 27)."""
    return tuple(int(n) for n in re.findall(r"\d+", version)[:2])


def windows_native_machine():
    """The real CPU, even when this Python is an x86 build emulated on ARM."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    process, native = wintypes.USHORT(), wintypes.USHORT()
    try:
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.IsWow64Process2.argtypes = [wintypes.HANDLE, wintypes.LPWORD, wintypes.LPWORD]
        if kernel32.IsWow64Process2(kernel32.GetCurrentProcess(), ctypes.byref(process), ctypes.byref(native)):
            return {0x8664: "amd64", 0xAA64: "arm64", 0x014C: "x86"}.get(native.value)
    except AttributeError:  # Windows older than 10
        pass
    return os.environ.get("PROCESSOR_ARCHITEW6432")


def detect_arch():
    """Return (Go architecture, note). The CPU Python reports is not always the real one."""
    reported = platform.machine().lower()
    arch, note = ARCHITECTURES.get(reported), ""

    if SYSTEM == "darwin" and output_of("sysctl", "-n", "hw.optional.arm64") == "1":
        if arch != "arm64":
            note = "this Python runs under Rosetta"
        arch = "arm64"
    elif SYSTEM == "windows":
        native = ARCHITECTURES.get((windows_native_machine() or reported).lower())
        if native != arch:
            note = "this Python is emulated"
        arch = native
    elif SYSTEM == "linux":
        if struct.calcsize("P") == 4 and arch in ("amd64", "arm64"):
            # 64-bit kernel, 32-bit system: common on Raspberry Pi OS and in containers.
            arch, note = {"amd64": "386", "arm64": "armv6l"}[arch], "32-bit system on a 64-bit CPU"
        elif arch in ("mips", "mips64") and sys.byteorder == "little":
            arch += "le"

    if not arch:
        raise InstallError("Go has no ready-made build for this CPU ({}).".format(reported or "unknown"))
    return arch, note


def detect_os():
    """Return (version tuple, readable name)."""
    if SYSTEM == "darwin":
        # Without this variable, old Python builds are told macOS 11+ is "10.16".
        version = output_of("sw_vers", "-productVersion", SYSTEM_VERSION_COMPAT="0") or platform.mac_ver()[0]
        return numbers(version), "macOS " + version
    if SYSTEM == "windows":
        info = sys.getwindowsversion()
        return (info.major, info.minor), "Windows " + ("11" if info.build >= 22000 else platform.release())
    name = "Linux"
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if line.startswith("PRETTY_NAME="):
                name = shlex.split(line.split("=", 1)[1])[0]
    except (OSError, ValueError, IndexError):
        pass
    return numbers(platform.release()), name


# -- choosing and fetching a release -----------------------------------------


def fetch(url):
    context = ssl.create_default_context()
    # Python from python.org ships without certificates on macOS; use the system's own.
    if SYSTEM == "darwin" and not context.get_ca_certs() and os.path.exists("/etc/ssl/cert.pem"):
        context.load_verify_locations("/etc/ssl/cert.pem")
    return urllib.request.urlopen(url, timeout=30, context=context)


def release_feed(everything=False):
    with fetch(DOWNLOADS + "?mode=json" + ("&include=all" if everything else "")) as response:
        try:
            return json.loads(response.read().decode())
        except ValueError:
            raise InstallError("go.dev sent an unexpected answer. Check your proxy or network login page.")


def minimum_os(version):
    for first_release, oldest in MINIMUM_OS[SYSTEM]:
        if numbers(version) >= first_release:
            return oldest
    return (0,)


def find_build(releases, arch):
    for release in releases:
        for file in release["files"]:
            if (file["os"], file["arch"], file["kind"]) == (SYSTEM, arch, "archive"):
                return file
    return None


def choose_build(wanted, arch, os_version):
    """Newest build that runs here, or the newest match for the version the user asked for."""
    if wanted:
        wanted = wanted[2:] if wanted.startswith("go") else wanted
        name = "go" + wanted
        matches = [r for r in release_feed(True) if r["version"] == name or r["version"].startswith(name + ".")]
        if not matches:
            raise InstallError("There is no Go release called {}. See https://go.dev/dl/".format(wanted))
        build = find_build(matches, arch)
        if not build:
            raise InstallError("Go {} has no build for {}/{}.".format(wanted, SYSTEM, arch))
        oldest = minimum_os(build["version"])
        if os_version < oldest:
            raise InstallError("Go {} needs {} {} or newer.".format(
                build["version"][2:], OS_LABEL[SYSTEM], ".".join(map(str, oldest))))
        return build

    # The short feed lists current releases only; older systems need the full history.
    for everything in (False, True):
        usable = [r for r in release_feed(everything) if r["stable"] and os_version >= minimum_os(r["version"])]
        build = find_build(usable, arch)
        if build:
            return build
    raise InstallError("No Go release supports this system ({}/{}).".format(SYSTEM, arch))


def download(build, target, step):
    digest = hashlib.sha256()
    step.unit = "MB"
    with fetch(DOWNLOADS + build["filename"]) as response, open(str(target), "wb") as out:
        for chunk in iter(lambda: response.read(1 << 17), b""):
            out.write(chunk)
            digest.update(chunk)
            step.count += len(chunk)
    if digest.hexdigest() != build["sha256"]:
        raise InstallError("The download is damaged (checksum mismatch). Please try again.")
    step.detail = "{:.1f} MB in {:.1f}s, checksum verified".format(step.count / 1e6, step.elapsed)


def unpack(archive, folder, step):
    if archive.suffix == ".zip":
        with zipfile.ZipFile(str(archive)) as bundle:
            for member in bundle.infolist():
                bundle.extract(member, str(folder))
                step.count += member.compress_size
    else:
        # The safety filter is missing from older Pythons, such as the 3.9 Apple ships.
        options = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        with open(str(archive), "rb") as raw, tarfile.open(fileobj=raw) as bundle:
            for member in bundle:
                bundle.extract(member, str(folder), **options)
                step.count = raw.tell()
    step.detail = "done in {:.1f}s".format(step.elapsed)


# -- installing --------------------------------------------------------------


def default_folder():
    if SYSTEM == "windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return os.path.join(base, "Programs", "Go")
    return "/usr/local/go"


def writable(path):
    """Whether we can create files at `path`, or where it would be created."""
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        with tempfile.TemporaryDirectory(dir=str(path)):
            return True
    except OSError:
        return False


def probe(go_root):
    """What the Go in this folder says it is, e.g. "go1.27.5 linux/amd64"; "" if it won't run."""
    env = {k: v for k, v in os.environ.items() if k != "GOROOT"}
    env["GOTOOLCHAIN"] = "local"
    binary = go_root / "bin" / ("go.exe" if SYSTEM == "windows" else "go")
    try:
        result = subprocess.run([str(binary), "version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env=env, cwd=str(go_root), timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.decode(errors="replace").replace("go version", "").strip()


def check_replaceable(folder):
    """Refuse to replace a folder that holds something other than Go."""
    if not os.path.lexists(str(folder)):
        return
    if folder.is_dir():
        version = folder / "VERSION"
        if not any(folder.iterdir()) or (version.is_file() and version.read_bytes().startswith(b"go")):
            return
    raise InstallError("{} exists and is not a Go installation. Pick another folder with --dir.".format(folder))


def rename(source, target):
    """Rename, giving Windows antivirus scanners a moment to let go of new files."""
    for attempt in range(10):
        try:
            return os.rename(str(source), str(target))
        except PermissionError:
            if SYSTEM != "windows" or attempt == 9:
                raise
            time.sleep(0.5)


def replace_folder(new, folder, spare):
    """Put `new` in place of `folder`, restoring the old one if anything goes wrong."""
    had_old = os.path.lexists(str(folder))
    if had_old:
        try:
            rename(folder, spare)
        except PermissionError:
            raise InstallError("{} is in use. Close programs that use Go and try again.".format(folder))
    try:
        rename(new, folder)
    except BaseException:
        if had_old:
            rename(spare, folder)
        raise


# The same swap for folders that need administrator rights: $1 = new, $2 = target.
REPLACE_AS_ROOT = """
set -e
old="$2.old-$$"
mkdir -p "$(dirname "$2")"
if [ -e "$2" ] || [ -L "$2" ]; then mv "$2" "$old"; fi
if ! { mv "$1" "$2" && chown -R 0:0 "$2" && chmod -R go-w "$2"; }; then
    rm -rf "$2"
    if [ -e "$old" ] || [ -L "$old" ]; then mv "$old" "$2"; fi
    exit 1
fi
if command -v restorecon >/dev/null; then restorecon -R "$2" || true; fi
rm -rf "$old"
"""


def unlock_sudo(ui):
    """Ask for the password now, so the prompt never lands in the middle of an animation."""
    if subprocess.run(["sudo", "-n", "true"], stderr=subprocess.DEVNULL).returncode:
        ui.write("    Administrator rights are needed for the next step.\n")
        if subprocess.run(["sudo", "-v"]).returncode:
            raise InstallError("No administrator rights. Use --dir ~/.local/go to install without them.")


def as_root(*command, **options):
    prefix = [] if os.geteuid() == 0 else ["sudo"]
    if subprocess.run([*prefix, *command], stdout=subprocess.DEVNULL, **options).returncode:
        raise InstallError("A step that needs administrator rights failed.")


def install(build, expected, folder, needs_root, ui):
    """Download, unpack and test the new Go in a temporary folder, then swap it in."""
    if not needs_root:
        folder.parent.mkdir(parents=True, exist_ok=True)
    # Next to the destination when possible: /tmp is often a small RAM disk on single-board computers.
    parent = Path.home() if needs_root else folder.parent
    stage = Path(tempfile.mkdtemp(prefix=".go-install-", dir=str(parent)))
    try:
        needed = build["size"] * 5
        if shutil.disk_usage(str(stage)).free < needed:
            raise InstallError("Not enough free disk space in {}: {:.0f} MB needed.".format(parent, needed / 1e6))

        archive = stage / build["filename"]
        with ui.step("Download", total=build["size"]) as step:
            download(build, archive, step)
        with ui.step("Unpack", total=build["size"]) as step:
            unpack(archive, stage, step)
        if needs_root:
            unlock_sudo(ui)
        with ui.step("Install") as step:
            step.detail = "testing the new version"
            if probe(stage / "go") != expected:
                raise InstallError("The new Go does not run on this system. Nothing was changed.")
            step.detail = "moving into place"
            if needs_root:
                as_root("sh", "-c", REPLACE_AS_ROOT, "sh", str(stage / "go"), str(folder))
            else:
                replace_folder(stage / "go", folder, stage / "old")
            step.detail = "cleaning up"
            shutil.rmtree(str(stage), ignore_errors=True)
            step.detail = str(folder)
    finally:
        shutil.rmtree(str(stage), ignore_errors=True)
        if stage.exists():
            ui.warn("Could not delete the temporary folder {}. You can remove it.".format(stage))


# -- PATH --------------------------------------------------------------------


def export_line(bin_folder):
    return 'export PATH={}:"$PATH"\n'.format(shlex.quote(bin_folder))


def system_path_file(bin_folder):
    """(file, content) that puts Go on every user's PATH, or None if there is nothing to do."""
    if SYSTEM == "darwin":
        target, text = Path("/etc/paths.d/go"), bin_folder + "\n"
    else:
        target, text = Path("/etc/profile.d/go.sh"), export_line(bin_folder)
    if not target.parent.is_dir() or (target.is_file() and target.read_text() == text):
        return None
    return str(target), text


def shell_profile():
    home, shell = Path.home(), Path(os.environ.get("SHELL", "")).name
    if shell == "zsh":
        return Path(os.environ.get("ZDOTDIR") or home) / ".zshrc"
    if shell == "fish":
        return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "fish" / "conf.d" / "go.fish"
    if shell == "bash" and SYSTEM == "linux":
        return home / ".bashrc"
    if shell == "bash":
        # Bash reads only the first of these that exists, so never create one that hides another.
        candidates = [home / name for name in (".bash_profile", ".bash_login", ".profile")]
        return next((p for p in candidates if p.exists()), candidates[0])
    return home / ".profile"


def add_to_shell_profile(bin_folder):
    profile = shell_profile()
    line = export_line(bin_folder)
    if profile.suffix == ".fish":
        line = "set -gx PATH {} $PATH\n".format(shlex.quote(bin_folder))
    current = profile.read_text(encoding="utf-8", errors="replace") if profile.exists() else ""
    if line not in current:
        profile.parent.mkdir(parents=True, exist_ok=True)
        gap = "" if not current else "\n" if current.endswith("\n") else "\n\n"
        with open(str(profile), "a", encoding="utf-8") as out:
            out.write(gap + "# Go\n" + line)
    return str(profile).replace(str(Path.home()), "~", 1)


def same_folder(a, b):
    return os.path.normcase(os.path.normpath(os.path.expandvars(a))) == os.path.normcase(os.path.normpath(b))


def add_to_windows_path(bin_folder):
    import ctypes
    import winreg
    from ctypes import wintypes

    # Edit the registry directly: `setx` cuts PATH off at 1024 characters.
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            value, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            value, kind = "", winreg.REG_EXPAND_SZ
        others = [p for p in value.split(";") if p and not same_folder(p, bin_folder)]
        updated = ";".join([bin_folder, *others])
        if updated != value:
            winreg.SetValueEx(key, "Path", 0, kind, updated)

    # Tell running programs, so new terminals see the change without signing out.
    notify = ctypes.WinDLL("user32").SendMessageTimeoutW
    notify.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR,
                       wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
    notify(0xFFFF, 0x001A, 0, "Environment", 0x0002, 1000, None)
    return "your user PATH"


def other_go_first(bin_folder):
    """Windows searches the system PATH before the user's; find a Go there that would win."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment") as key:
        system_path = os.path.expandvars(winreg.QueryValueEx(key, "Path")[0])
    for entry in system_path.split(";"):
        candidate = os.path.join(entry.strip('"'), "go.exe")
        if entry and os.path.isfile(candidate):
            return None if same_folder(entry, bin_folder) else candidate
    return None


# -- main --------------------------------------------------------------------


def run(options, ui):
    if not SYSTEM:
        raise InstallError("{} is not supported.".format(platform.system() or "This system"))

    with ui.step("System") as step:
        arch, note = (options.arch, "") if options.arch else detect_arch()
        os_version, os_name = detect_os()
        step.detail = "{}, {}{}".format(os_name, arch, " ({})".format(note) if note else "")
    if arch not in TESTED.get(SYSTEM, ()):
        ui.warn("Support for this platform is still being worked on and has not been tested yet.")

    with ui.step("Release") as step:
        step.detail = "asking go.dev"
        build = choose_build(options.version, arch, os_version)
        version = build["version"]
        step.detail = "Go {} ({:.0f} MB)".format(version[2:], build["size"] / 1e6)

    folder = Path(os.path.abspath(os.path.expanduser(options.dir or default_folder())))
    bin_folder = str(folder / "bin")
    check_replaceable(folder)
    needs_root = not (writable(folder) and writable(folder.parent))
    if needs_root and SYSTEM == "windows":
        raise InstallError("{} needs administrator rights. Pick another folder with --dir.".format(folder))
    if needs_root and not shutil.which("sudo"):
        raise InstallError("{} needs root. Run as root, or use --dir ~/.local/go".format(folder))

    if options.dry_run:
        ui.finale("Dry run, nothing changed", "{} would go to {}".format(build["filename"], folder))
        return

    expected = "{} {}/{}".format(version, SYSTEM, "arm" if arch == "armv6l" else arch)
    if probe(folder) == expected:
        with ui.step("Install") as step:
            step.detail = "already up to date in {}".format(folder)
    else:
        install(build, expected, folder, needs_root, ui)

    if options.no_path:
        ui.finale("Go {} is ready".format(version[2:]), "Run it from {}".format(bin_folder))
        return

    shadow = None
    if SYSTEM == "windows":
        with ui.step("PATH") as step:
            step.detail = "added to " + add_to_windows_path(bin_folder)
        shadow = other_go_first(bin_folder)
    else:
        system_file = system_path_file(bin_folder) if needs_root or os.geteuid() == 0 else None
        if system_file and needs_root:
            unlock_sudo(ui)
        with ui.step("PATH") as step:
            if system_file:
                as_root("tee", system_file[0], input=system_file[1].encode())
            step.detail = "added to " + add_to_shell_profile(bin_folder)

    if shadow:
        ui.warn("Windows will still find {} first.\n"
                "    Uninstall that Go in Settings > Apps to use the new one.".format(shadow))
    if os.environ.get("GOROOT") and not same_folder(os.environ["GOROOT"], str(folder)):
        ui.warn("GOROOT points to {}. Remove that variable; Go finds its own folder.".format(os.environ["GOROOT"]))
    ui.finale("Go {} is ready".format(version[2:]), "Open a new terminal and run: go version")


def main():
    parser = argparse.ArgumentParser(description="Download and install Go for this computer.")
    parser.add_argument("--version", metavar="X.Y.Z", help="Go version to install (default: the newest that runs here)")
    parser.add_argument("--dir", metavar="FOLDER", help="install folder (default: {})".format(default_folder().replace("%", "%%")))
    parser.add_argument("--arch", choices=sorted({*ARCHITECTURES.values(), "mipsle", "mips64le"}),
                        help="override the detected CPU architecture")
    parser.add_argument("--dry-run", action="store_true", help="show what would be installed, change nothing")
    parser.add_argument("--no-path", action="store_true", help="leave PATH alone")
    parser.add_argument("--no-animation", action="store_true", help="print plain progress lines")
    options = parser.parse_args()

    ui = UI(animate=not options.no_animation)
    ui.intro("Go installer for Linux, macOS and Windows")
    try:
        run(options, ui)
    except KeyboardInterrupt:
        ui.fail("Cancelled.")
        return 130
    except InstallError as error:
        ui.fail(str(error))
        return 1
    except (urllib.error.URLError, http.client.HTTPException) as error:
        ui.fail("Could not download from go.dev: {}".format(getattr(error, "reason", error)))
        return 1
    except OSError as error:
        ui.fail(str(error))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
