#!/usr/bin/env python3
"""Manage Lucid's opt-in NetworkManager dnsmasq filter."""

import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


STATE_HOME = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
STATE_PATH = STATE_HOME / "lucid/dns-blocker.json"
HOSTS_PATH = Path("/etc/hosts")
NM_CONFIG_PATH = Path("/etc/NetworkManager/conf.d/zzzz-lucid-dns.conf")
DNSMASQ_CONFIG_PATH = Path("/etc/NetworkManager/dnsmasq.d/zzzz-lucid-youtube.conf")
NM_CONFIG = "[main]\ndns=dnsmasq\n"
LEGACY_DNSMASQ_CONFIG = "\n".join(
    f"address=/{domain}/0.0.0.0\naddress=/{domain}/::"
    for domain in (
        "youtube.com", "youtu.be", "youtube-nocookie.com",
        "youtubei.googleapis.com", "youtube.googleapis.com",
        "youtubeembeddedplayer.googleapis.com", "ytimg.com", "googlevideo.com",
    )
) + "\n"
DNSMASQ_CONFIG = (
    "server=/#/94.140.14.15\n"
    "server=/#/94.140.15.16\n"
    + LEGACY_DNSMASQ_CONFIG
)
DNS4 = "94.140.14.15,94.140.15.16"
DNS6 = "2a10:50c0::bad1:ff,2a10:50c0::bad2:ff"
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")


class BlockerError(Exception):
    def __init__(self, message, *, recovery_required=False):
        super().__init__(message)
        self.recovery_required = recovery_required


def command(args, *, input_text=None, elevated=False):
    if elevated:
        if os.geteuid() != 0:
            raise BlockerError("Privileged system changes must run in the authorized system worker.")
    try:
        result = subprocess.run(
            args, input=input_text, capture_output=True, text=True, timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BlockerError(f"Could not run {Path(args[0]).name}: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip()
        if elevated and result.returncode in (126, 127):
            detail = detail or "Authorization was cancelled or denied."
        raise BlockerError(detail or f"{Path(args[0]).name} exited with status {result.returncode}.")
    return result.stdout


def nmcli(args):
    return command(["/usr/bin/nmcli"] + args)


def profiles():
    if not Path("/usr/bin/nmcli").is_file():
        raise BlockerError("NetworkManager's nmcli is not installed.")

    active = {}
    for line in nmcli(["-t", "--escape", "no", "-f", "UUID,DEVICE", "connection", "show", "--active"]).splitlines():
        fields = line.split(":", 1)
        if len(fields) == 2 and UUID_RE.fullmatch(fields[0]):
            active[fields[0]] = fields[1]

    result = []
    for line in nmcli(["-t", "--escape", "no", "-f", "UUID,TYPE", "connection", "show"]).splitlines():
        fields = line.split(":", 1)
        if len(fields) != 2 or not UUID_RE.fullmatch(fields[0]):
            continue
        uuid, kind = fields
        if kind not in ("802-11-wireless", "802-3-ethernet"):
            continue
        profile = {
            "uuid": uuid,
            "device": active.get(uuid, ""),
            "ipv4Dns": nmcli(["-g", "ipv4.dns", "connection", "show", uuid]).strip(),
            "ipv4IgnoreAutoDns": nmcli(["-g", "ipv4.ignore-auto-dns", "connection", "show", uuid]).strip() or "no",
            "ipv6Dns": nmcli(["-g", "ipv6.dns", "connection", "show", uuid]).strip(),
            "ipv6IgnoreAutoDns": nmcli(["-g", "ipv6.ignore-auto-dns", "connection", "show", uuid]).strip() or "no",
        }
        validate_profile(profile)
        result.append(profile)
    return result


def validate_profile(profile):
    if not isinstance(profile, dict) or not UUID_RE.fullmatch(str(profile.get("uuid", ""))):
        raise BlockerError("The saved DNS settings contain an invalid connection.")
    for key, version in (("ipv4Dns", 4), ("ipv6Dns", 6)):
        validate_dns(profile.get(key), version)
    for key in ("ipv4IgnoreAutoDns", "ipv6IgnoreAutoDns"):
        if profile.get(key) not in ("yes", "no"):
            raise BlockerError("The saved DNS settings contain an invalid option.")


def validate_dns(value, version):
    if not isinstance(value, str) or value == "":
        return
    for item in value.split(","):
        try:
            address = ipaddress.ip_address(item.strip())
        except ValueError as exc:
            raise BlockerError("Saved DNS settings are invalid; refusing to restore them.") from exc
        if address.version != version:
            raise BlockerError("Saved DNS settings do not match their address family.")


def read_state():
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        raise BlockerError(f"Could not read the saved DNS settings: {exc}") from exc

    if not isinstance(state, dict) or state.get("version") not in (1, 2) or not isinstance(state.get("profiles"), list):
        raise BlockerError("The saved DNS settings are not valid; refusing to change system settings.")
    if not state["profiles"]:
        raise BlockerError("The saved DNS settings contain no connections to restore.")
    for profile in state["profiles"]:
        validate_profile(profile)
    return state


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".dns-blocker-", suffix=".tmp", dir=STATE_PATH.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
            handle.write("\n")
        os.replace(temporary, STATE_PATH)
    except OSError as exc:
        try:
            os.close(fd)
        except OSError:
            pass
        Path(temporary).unlink(missing_ok=True)
        raise BlockerError(f"Could not save the DNS backup: {exc}") from exc


def hosts_content():
    try:
        if HOSTS_PATH.is_symlink() or not HOSTS_PATH.is_file():
            raise BlockerError("/etc/hosts is not a regular file; refusing to modify it.")
        return HOSTS_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise BlockerError(f"Could not read /etc/hosts: {exc}") from exc


def owned_config(path, expected):
    try:
        if path.is_symlink():
            raise BlockerError(f"{path} is a symlink; refusing to replace it.")
        if not path.exists():
            return False
        if not path.is_file() or path.read_text(encoding="utf-8") != expected:
            raise BlockerError(f"{path} has changed since Lucid enabled filtering; refusing to overwrite it.")
        return True
    except OSError as exc:
        raise BlockerError(f"Could not inspect {path}: {exc}") from exc


def dnsmasq_config_version():
    try:
        if DNSMASQ_CONFIG_PATH.is_symlink():
            raise BlockerError(f"{DNSMASQ_CONFIG_PATH} is a symlink; refusing to replace it.")
        if not DNSMASQ_CONFIG_PATH.exists():
            return ""
        if not DNSMASQ_CONFIG_PATH.is_file():
            raise BlockerError(f"{DNSMASQ_CONFIG_PATH} is not a regular file.")
        current = DNSMASQ_CONFIG_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise BlockerError(f"Could not inspect {DNSMASQ_CONFIG_PATH}: {exc}") from exc
    if current == DNSMASQ_CONFIG:
        return "current"
    if current == LEGACY_DNSMASQ_CONFIG:
        return "legacy"
    raise BlockerError(f"{DNSMASQ_CONFIG_PATH} has changed since Lucid enabled filtering; refusing to overwrite it.")


def write_root_file(path, contents):
    command(["/usr/bin/tee", "--", str(path)], input_text=contents, elevated=True)


def remove_root_file(path):
    command(["/usr/bin/rm", "--", str(path)], elevated=True)


def restart_network_manager():
    command(["/usr/bin/systemctl", "restart", "NetworkManager.service"], elevated=True)


def run_system_action(action):
    try:
        result = subprocess.run(
            [
                "/usr/bin/pkexec", sys.executable, str(Path(__file__).resolve()),
                "--system", action, str(STATE_PATH),
            ],
            capture_output=True, text=True, timeout=300, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BlockerError(f"Could not request administrator authorization: {exc}") from exc
    try:
        response = json.loads(result.stdout)
    except json.JSONDecodeError:
        detail = result.stderr.strip()
        if not detail:
            detail = "Administrator authorization was cancelled or the system worker did not respond."
        raise BlockerError(detail) from None
    if result.returncode != 0 or response.get("error"):
        raise BlockerError(
            response.get("error") or result.stderr.strip() or "The privileged DNS operation failed.",
            recovery_required=response.get("recoveryRequired") is True,
        )
    return response


def set_profile(profile, *, restore):
    uuid = profile["uuid"]
    if not UUID_RE.fullmatch(uuid):
        raise BlockerError("Refusing to modify an invalid NetworkManager connection.")
    if restore:
        ipv4_dns = profile["ipv4Dns"]
        ipv4_ignore = profile["ipv4IgnoreAutoDns"]
        ipv6_dns = profile["ipv6Dns"]
        ipv6_ignore = profile["ipv6IgnoreAutoDns"]
    else:
        ipv4_dns = DNS4
        ipv4_ignore = "yes"
        ipv6_dns = DNS6
        ipv6_ignore = "yes"
    command([
        "/usr/bin/nmcli", "connection", "modify", uuid,
        "ipv4.dns", ipv4_dns,
        "ipv4.ignore-auto-dns", ipv4_ignore,
        "ipv6.dns", ipv6_dns,
        "ipv6.ignore-auto-dns", ipv6_ignore,
    ], elevated=True)


def apply_enable():
    state = read_state()
    if state is None or state.get("phase") not in ("applying", "partial"):
        raise BlockerError("No pending DNS-filter enable operation was found.")
    if not Path("/usr/bin/dnsmasq").is_file():
        raise BlockerError("YouTube blocking needs dnsmasq. Install it with 'sudo pacman -S dnsmasq', then try again.")
    owned_config(NM_CONFIG_PATH, NM_CONFIG)
    owned_config(DNSMASQ_CONFIG_PATH, DNSMASQ_CONFIG)
    saved_profiles = state["profiles"]
    changed = []
    wrote_nm_config = False
    wrote_dnsmasq_config = False
    try:
        command(["/usr/bin/install", "-d", "-m", "755", str(DNSMASQ_CONFIG_PATH.parent)], elevated=True)
        write_root_file(NM_CONFIG_PATH, NM_CONFIG)
        wrote_nm_config = True
        write_root_file(DNSMASQ_CONFIG_PATH, DNSMASQ_CONFIG)
        wrote_dnsmasq_config = True
        for profile in saved_profiles:
            set_profile(profile, restore=False)
            changed.append(profile)
        restart_network_manager()
    except BlockerError as exc:
        rollback_errors = []
        for profile in reversed(changed):
            try:
                set_profile(profile, restore=True)
            except BlockerError as rollback_exc:
                rollback_errors.append(str(rollback_exc))
        config_changed = wrote_dnsmasq_config or wrote_nm_config
        for path, contents, was_written in (
            (DNSMASQ_CONFIG_PATH, DNSMASQ_CONFIG, wrote_dnsmasq_config),
            (NM_CONFIG_PATH, NM_CONFIG, wrote_nm_config),
        ):
            try:
                if was_written or owned_config(path, contents):
                    config_changed = True
                    remove_root_file(path)
            except BlockerError as rollback_exc:
                rollback_errors.append(str(rollback_exc))
        if config_changed:
            try:
                restart_network_manager()
            except BlockerError as rollback_exc:
                rollback_errors.append(str(rollback_exc))
        if rollback_errors:
            raise BlockerError(
                f"{exc} Rollback was incomplete: {'; '.join(rollback_errors)}",
                recovery_required=True,
            ) from exc
        raise
    return {
        "enabled": True,
        "profiles": len(saved_profiles),
        "warning": "NetworkManager was restarted; if this connection did not recover, reconnect to your network.",
    }


def enable():
    if read_state() is not None:
        raise BlockerError("The DNS blocker is already enabled or needs recovery; turn it off first.")
    if not Path("/usr/bin/dnsmasq").is_file():
        raise BlockerError("YouTube blocking needs dnsmasq. Install it with 'sudo pacman -S dnsmasq', then try again.")
    owned_config(NM_CONFIG_PATH, NM_CONFIG)
    owned_config(DNSMASQ_CONFIG_PATH, DNSMASQ_CONFIG)
    saved_profiles = profiles()
    if not saved_profiles:
        raise BlockerError("No saved Wi-Fi or wired NetworkManager connections were found.")

    state = {"version": 2, "phase": "applying", "profiles": saved_profiles}
    save_state(state)
    try:
        result = run_system_action("enable")
    except BlockerError as exc:
        if exc.recovery_required:
            state["phase"] = "partial"
            save_state(state)
        else:
            STATE_PATH.unlink(missing_ok=True)
        raise
    state["phase"] = "active"
    save_state(state)
    return result


def apply_disable():
    state = read_state()
    if state is None:
        raise BlockerError("No saved DNS backup was found; nothing can be restored.")
    if state.get("version") == 2:
        owned_config(NM_CONFIG_PATH, NM_CONFIG)
        dnsmasq_config_version()
    available = {
        profile["uuid"]: profile for profile in profiles()
    }
    errors = []
    restored = []
    for saved in state["profiles"]:
        profile = available.get(saved["uuid"])
        if profile is None:
            continue
        try:
            set_profile(saved, restore=True)
            restored.append(profile)
        except BlockerError as exc:
            errors.append(str(exc))
    if errors:
        raise BlockerError(
            "Some saved connections could not be restored: " + "; ".join(errors),
            recovery_required=True,
        )

    config_removed = []
    if state.get("version") == 2:
        try:
            for path, contents in (
                (NM_CONFIG_PATH, NM_CONFIG),
            ):
                if owned_config(path, contents):
                    remove_root_file(path)
                    config_removed.append((path, contents))
            dnsmasq_version = dnsmasq_config_version()
            if dnsmasq_version:
                remove_root_file(DNSMASQ_CONFIG_PATH)
                config_removed.append((DNSMASQ_CONFIG_PATH, DNSMASQ_CONFIG if dnsmasq_version == "current" else LEGACY_DNSMASQ_CONFIG))
            restart_network_manager()
        except BlockerError as exc:
            rollback_errors = []
            for path, contents in config_removed:
                try:
                    write_root_file(path, contents)
                except BlockerError as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            for saved in state["profiles"]:
                if saved["uuid"] in available:
                    try:
                        set_profile(saved, restore=False)
                    except BlockerError as rollback_exc:
                        rollback_errors.append(str(rollback_exc))
            if config_removed:
                try:
                    restart_network_manager()
                except BlockerError as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            detail = f"Could not turn off DNS filtering: {exc}"
            if rollback_errors:
                detail += " Recovery was incomplete: " + "; ".join(rollback_errors)
            raise BlockerError(detail, recovery_required=bool(rollback_errors)) from exc

    remove_legacy_hosts_block()
    return {
        "enabled": False,
        "profiles": len(restored),
        "warning": "NetworkManager was restarted; if this connection did not recover, reconnect to your network.",
    }


def disable():
    if read_state() is None:
        raise BlockerError("No saved DNS backup was found; nothing can be restored.")
    result = run_system_action("disable")
    STATE_PATH.unlink(missing_ok=True)
    return result


def remove_legacy_hosts_block():
    content = hosts_content()
    begin = "# BEGIN LUCID DNS BLOCKER"
    end = "# END LUCID DNS BLOCKER"
    if content.count(begin) != content.count(end):
        raise BlockerError("/etc/hosts has an incomplete old Lucid DNS blocker section; remove it manually before turning off.")
    if content.count(begin) > 1:
        raise BlockerError("/etc/hosts has duplicate old Lucid DNS blocker sections; remove them manually before turning off.")
    if content.count(begin) == 1:
        command([
            "/usr/bin/sed", "-i",
            r"/^# BEGIN LUCID DNS BLOCKER$/,/^# END LUCID DNS BLOCKER$/d",
            str(HOSTS_PATH),
        ], elevated=True)


def status():
    state = read_state()
    available = Path("/usr/bin/nmcli").is_file() and Path("/usr/bin/pkexec").is_file()
    available = available and Path("/usr/bin/dnsmasq").is_file()
    profile_count = len(state["profiles"]) if state else (len(profiles()) if Path("/usr/bin/nmcli").is_file() else 0)
    warning = ""
    if state and state.get("version") == 2:
        if not owned_config(NM_CONFIG_PATH, NM_CONFIG):
            warning = "The DNS filter configuration is missing. Turn the filter off to restore DNS, then turn it on again."
        else:
            dnsmasq_version = dnsmasq_config_version()
            if dnsmasq_version == "legacy":
                warning = "Adult-site filtering is not active with this older DNS configuration. Turn the filter off, then on again to update it."
            elif not dnsmasq_version:
                warning = "The DNS filter configuration is missing. Turn the filter off to restore DNS, then turn it on again."
    reason = "" if available else "Install NetworkManager, pkexec and dnsmasq to enable DNS filtering."
    return {
        "enabled": state is not None,
        "profiles": profile_count,
        "available": available,
        "warning": warning,
        "reason": reason,
    }


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--system":
        global STATE_PATH
        try:
            if os.geteuid() != 0:
                raise BlockerError("The system DNS worker must run as root.")
            if sys.argv[2] not in ("enable", "disable"):
                raise BlockerError("Invalid system DNS operation.")
            STATE_PATH = Path(sys.argv[3])
            if not STATE_PATH.is_absolute() or STATE_PATH.is_symlink() or not STATE_PATH.is_file():
                raise BlockerError("The saved DNS backup is missing or invalid.")
            try:
                caller_uid = int(os.environ["PKEXEC_UID"])
                state_info = STATE_PATH.stat()
                directory_info = STATE_PATH.parent.stat()
            except (KeyError, ValueError, OSError) as exc:
                raise BlockerError("Could not verify ownership of the saved DNS backup.") from exc
            if (
                caller_uid <= 0
                or state_info.st_uid != caller_uid
                or stat.S_IMODE(state_info.st_mode) & 0o077
                or directory_info.st_uid != caller_uid
                or stat.S_IMODE(directory_info.st_mode) & 0o022
            ):
                raise BlockerError("The saved DNS backup is not safely owned by the requesting user.")
            result = apply_enable() if sys.argv[2] == "enable" else apply_disable()
            code = 0
        except BlockerError as exc:
            result = {
                "error": str(exc),
                "recoveryRequired": exc.recovery_required,
            }
            code = 1
        except OSError as exc:
            result = {"error": f"System operation failed: {exc}"}
            code = 1
        print(json.dumps(result))
        return code

    if len(sys.argv) != 2 or sys.argv[1] not in ("status", "enable", "disable"):
        result = {"error": "Expected one action: status, enable, or disable."}
        code = 2
    else:
        try:
            action = sys.argv[1]
            result = status() if action == "status" else (enable() if action == "enable" else disable())
            code = 0
        except BlockerError as exc:
            result = {"error": str(exc)}
            if sys.argv[1] != "status":
                try:
                    state = read_state()
                    result.update({
                        "enabled": state is not None,
                        "profiles": len(state["profiles"]) if state else 0,
                        "available": (
                            Path("/usr/bin/nmcli").is_file()
                            and Path("/usr/bin/pkexec").is_file()
                            and Path("/usr/bin/dnsmasq").is_file()
                        ),
                    })
                except BlockerError:
                    pass
            code = 1
        except OSError as exc:
            result = {"error": f"System operation failed: {exc}"}
            code = 1
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
