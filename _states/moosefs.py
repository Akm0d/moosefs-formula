"""Reusable safety-focused MooseFS states.

These states deliberately do not initialize metadata or storage.  They only
recover an offline master from validated existing recovery inputs and validate
storage/mounts already configured by the administrator.
"""

import datetime
import glob
import os
import re
import shutil
import tempfile


def _ret(name):
    return {"name": name, "changes": {}, "result": True, "comment": ""}


def _run(argv, timeout):
    return __salt__["cmd.run_all"](
        argv,
        python_shell=False,
        timeout=timeout,
        redirect_stderr=True,
    )


def master_recovered(
    name,
    service="moosefs-master",
    data_path="/var/lib/mfs",
    backup_root="/var/backups",
    validate_timeout=60,
    restore_timeout=1800,
):
    """Recover only an offline master missing live metadata.

    ``data_path`` must match ``DATA_PATH`` in the effective mfsmaster
    configuration.  This state validates and snapshots files there, while the
    mfsmaster restore command follows its own configuration.

    A running service or an existing non-empty metadata.mfs is always left
    alone.  Automatic recovery requires the canonical metadata.mfs.back to be
    non-empty and parse successfully with mfsmetadump.  Alternate metalogger
    backups such as metadata_ml.mfs.back remain manual disaster-recovery inputs;
    this state fails closed rather than promoting one automatically.  Inputs are
    copied aside before restore.
    """
    ret = _ret(name)
    live = os.path.join(data_path, "metadata.mfs")
    backup = os.path.join(data_path, "metadata.mfs.back")

    if __salt__["service.status"](service):
        ret["comment"] = f"{service} is running; offline recovery is not applicable"
        return ret
    if os.path.isfile(live) and os.path.getsize(live) > 8:
        ret["comment"] = "Live metadata exists; normal service start may proceed"
        return ret
    if not os.path.isfile(backup) or os.path.getsize(backup) <= 8:
        ret["result"] = False
        ret["comment"] = (
            f"Refusing to initialize MooseFS: {service} is inactive, live metadata "
            f"is missing or empty, and no plausible canonical {backup} exists; "
            "alternate metalogger backups require manual disaster recovery"
        )
        return ret

    check = _run(["mfsmetadump", "-s", "HEAD", backup], validate_timeout)
    output = check.get("stdout", "")
    if check.get("retcode") != 0 or "# header: MFS" not in output or "# version:" not in output:
        ret["result"] = False
        ret["comment"] = f"Refusing MooseFS recovery: mfsmetadump rejected {backup}"
        return ret

    recovery_inputs = [backup]
    recovery_inputs.extend(
        path
        for path in sorted(glob.glob(os.path.join(data_path, "changelog*.mfs")))
        if os.path.isfile(path) and os.path.getsize(path) > 0
    )
    metadata_crc = os.path.join(data_path, "metadata.crc")
    if os.path.isfile(metadata_crc) and os.path.getsize(metadata_crc) > 0:
        recovery_inputs.append(metadata_crc)
    if __opts__.get("test"):
        ret["result"] = None
        ret["comment"] = (
            f"Would preserve {len(recovery_inputs)} validated recovery input(s) and run "
            "'mfsmaster -a restore' while the master is inactive"
        )
        return ret

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%f%z")
    snapshot = None
    try:
        snapshot = tempfile.mkdtemp(prefix=f"moosefs-metadata-recovery-{stamp}-", dir=backup_root)
        for source in recovery_inputs:
            shutil.copy2(source, os.path.join(snapshot, os.path.basename(source)))
    except OSError as exc:
        ret["result"] = False
        location = f"; partial snapshot: {snapshot}" if snapshot else ""
        ret["comment"] = f"Cannot preserve MooseFS recovery inputs: {exc}{location}"
        return ret

    restore = _run(["mfsmaster", "-a", "restore"], restore_timeout)
    if restore.get("retcode") != 0:
        ret["result"] = False
        ret["comment"] = (
            f"MooseFS offline restore failed (rc={restore.get('retcode')}); "
            f"recovery inputs were preserved in {snapshot}"
        )
        return ret
    if not os.path.isfile(live) or os.path.getsize(live) <= 8:
        ret["result"] = False
        ret["comment"] = (
            f"mfsmaster restore returned success but did not produce plausible {live}; "
            f"inputs are preserved in {snapshot}"
        )
        return ret
    ret["changes"] = {"recovered": live, "snapshot": snapshot}
    ret["comment"] = "MooseFS metadata was restored offline from validated recovery inputs"
    return ret


def chunk_storage_mounted(name, config="/etc/mfs/mfshdd.cfg"):
    """Require every active mfshdd.cfg path to be a distinct mountpoint."""
    ret = _ret(name)
    try:
        with open(config, encoding="utf-8") as stream:
            lines = stream.readlines()
    except OSError as exc:
        ret.update(result=False, comment=f"Cannot read {config}: {exc}")
        return ret

    paths = []
    for line in lines:
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        path = value.split()[0].lstrip("*<>~")
        if path:
            paths.append(path)
    if not paths:
        ret.update(result=False, comment=f"No active storage paths are configured in {config}")
        return ret
    missing = [path for path in paths if not os.path.ismount(path)]
    if missing:
        ret.update(
            result=False,
            comment="Configured MooseFS storage is not mounted: " + ", ".join(missing),
        )
        return ret
    ret["comment"] = f"All {len(paths)} configured MooseFS storage paths are mountpoints"
    return ret


def _mountinfo_unescape(value):
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), value)


def _moosefs_mount(path, mountinfo="/proc/self/mountinfo"):
    """Read the kernel mount table without issuing operations against the mount."""
    target = os.path.abspath(path)
    with open(mountinfo, encoding="utf-8") as stream:
        for line in stream:
            fields = line.split()
            try:
                separator = fields.index("-")
            except ValueError:
                continue
            if separator + 2 >= len(fields) or _mountinfo_unescape(fields[4]) != target:
                continue
            fstype = _mountinfo_unescape(fields[separator + 1])
            source = _mountinfo_unescape(fields[separator + 2])
            # Legacy MooseFS FUSE mount representation.
            if fstype in {"fuse", "fuse.moosefs"} and source.startswith("mfs#"):
                return True

            # Native FUSE3 MooseFS mount representation.
            if fstype == "fuse.mfs":
                return bool(re.fullmatch(r".+:\d+", source))

            return False
    return False


def client_usable(name, timeout=15, mountinfo="/proc/self/mountinfo"):
    """Boundedly verify that the named MooseFS FUSE mount answers an operation."""
    ret = _ret(name)
    try:
        mounted = _moosefs_mount(name, mountinfo)
    except OSError as exc:
        ret.update(result=False, comment=f"Cannot inspect kernel mount table: {exc}")
        return ret
    if not mounted:
        if __opts__.get("test", False):
            ret.update(
                result=None,
                comment=f"MooseFS mount {name} would be checked after mounting",
            )
            return ret
        ret.update(result=False, comment=f"MooseFS FUSE mount is not present at {name}")
        return ret
    check = _run(["timeout", str(timeout), "stat", "-t", os.path.join(name, ".")], timeout + 2)
    if check.get("retcode") != 0:
        ret.update(
            result=False,
            comment=f"MooseFS mount {name} is unusable or timed out (rc={check.get('retcode')})",
        )
        return ret
    ret["comment"] = f"MooseFS mount {name} is responsive"
    return ret


def boot_recovery_main(argv=None):
    """Run guarded recovery from the systemd master pre-start phase."""
    import argparse
    import subprocess
    import sys

    parser = argparse.ArgumentParser(
        description="Guarded MooseFS master boot recovery"
    )
    parser.add_argument("--service", default="moosefs-master")
    parser.add_argument("--data-path", default="/var/lib/mfs")
    parser.add_argument("--backup-root", default="/var/backups")
    parser.add_argument("--validate-timeout", type=int, default=60)
    parser.add_argument("--restore-timeout", type=int, default=1800)
    args = parser.parse_args(argv)

    def run_all(command, timeout, **kwargs):
        executable = {
            "mfsmaster": "/usr/sbin/mfsmaster",
            "mfsmetadump": "/usr/sbin/mfsmetadump",
        }
        command = [
            executable.get(command[0], command[0]),
            *command[1:],
        ]

        try:
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=timeout,
                check=False,
            )
            return {
                "retcode": result.returncode,
                "stdout": result.stdout,
            }
        except subprocess.TimeoutExpired:
            return {"retcode": 124, "stdout": "Command timed out"}
        except OSError as exc:
            return {"retcode": 1, "stdout": str(exc)}

    status = run_all(
        [
            "/usr/bin/systemctl",
            "show",
            args.service,
            "--property=ActiveState,SubState,MainPID",
        ],
        timeout=10,
    )

    properties = dict(
        line.split("=", 1)
        for line in status["stdout"].splitlines()
        if "=" in line
    )

    if (
        status["retcode"] != 0
        or properties.get("ActiveState") != "activating"
        or properties.get("SubState") != "start-pre"
        or properties.get("MainPID") != "0"
    ):
        print(
            "Refusing recovery outside the master pre-start phase",
            file=sys.stderr,
        )
        return 1

    global __salt__, __opts__

    __salt__ = {
        "service.status": lambda service: False,
        "cmd.run_all": run_all,
    }
    __opts__ = {"test": False}

    result = master_recovered(
        "systemd-master-recovery",
        service=args.service,
        data_path=args.data_path,
        backup_root=args.backup_root,
        validate_timeout=args.validate_timeout,
        restore_timeout=args.restore_timeout,
    )

    print(result["comment"])

    if result["changes"]:
        print(result["changes"])

    return 0 if result["result"] is True else 1


if __name__ == "__main__":
    raise SystemExit(boot_recovery_main())
