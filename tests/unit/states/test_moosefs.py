"""Unit tests for reusable guarded MooseFS convergence states."""

import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

import pytest

MODULE_PATH = Path(__file__).parents[3] / "_states" / "moosefs.py"
SPEC = importlib.util.spec_from_file_location("moosefs_state", MODULE_PATH)
MOOSEFS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOOSEFS)


@pytest.fixture(autouse=True)
def salt_dunders():
    MOOSEFS.__opts__ = {"test": False}
    MOOSEFS.__salt__ = {"service.status": lambda service: False}


def _metadata(path, name, content=b"MFSM 2.0 metadata"):
    target = path / name
    target.write_bytes(content)
    return target


def test_running_master_never_inspects_or_recovers(tmp_path):
    MOOSEFS.__salt__ = {
        "service.status": lambda service: True,
        "cmd.run_all": lambda *args, **kwargs: pytest.fail("must not run a command"),
    }
    ret = MOOSEFS.master_recovered("preflight", data_path=str(tmp_path))
    assert ret["result"] is True
    assert ret["changes"] == {}


def test_stopped_master_with_live_metadata_does_nothing(tmp_path):
    _metadata(tmp_path, "metadata.mfs")
    ret = MOOSEFS.master_recovered("preflight", data_path=str(tmp_path))
    assert ret["result"] is True
    assert ret["changes"] == {}


def test_missing_or_invalid_backup_fails_safely(tmp_path):
    ret = MOOSEFS.master_recovered("preflight", data_path=str(tmp_path))
    assert ret["result"] is False
    assert "Refusing to initialize" in ret["comment"]

    _metadata(tmp_path, "metadata.mfs.back")
    MOOSEFS.__salt__["cmd.run_all"] = lambda *args, **kwargs: {"retcode": 1, "stdout": "bad"}
    ret = MOOSEFS.master_recovered("preflight", data_path=str(tmp_path))
    assert ret["result"] is False
    assert "rejected" in ret["comment"]


def test_metalogger_backup_alone_does_not_trigger_automatic_recovery(tmp_path):
    _metadata(tmp_path, "metadata_ml.mfs.back")
    MOOSEFS.__salt__["cmd.run_all"] = lambda *args, **kwargs: pytest.fail(
        "alternate backup must not be inspected or restored automatically"
    )
    ret = MOOSEFS.master_recovered("preflight", data_path=str(tmp_path))
    assert ret["result"] is False
    assert "metadata.mfs.back" in ret["comment"]


def test_valid_backup_selects_recovery_in_test_mode(tmp_path):
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    _metadata(tmp_path, "metadata.mfs.back")
    _metadata(tmp_path, "changelog_ml.0.mfs")
    calls = []
    MOOSEFS.__opts__["test"] = True
    MOOSEFS.__salt__["cmd.run_all"] = lambda argv, **kwargs: (
        calls.append(argv)
        or {
            "retcode": 0,
            "stdout": "# header: MFSM 2.0\n# version: 42",
        }
    )
    ret = MOOSEFS.master_recovered(
        "preflight", data_path=str(tmp_path), backup_root=str(backup_root)
    )
    assert ret["result"] is None
    assert calls == [["mfsmetadump", "-s", "HEAD", str(tmp_path / "metadata.mfs.back")]]
    assert not list(backup_root.iterdir())


def test_restore_preserves_inputs_and_post_recovery_is_idempotent(tmp_path):
    backup_root = tmp_path / "backups"
    data = tmp_path / "data"
    data.mkdir()
    backup_root.mkdir()
    _metadata(data, "metadata.mfs.back")
    _metadata(data, "changelog_ml.0.mfs", b"1: test")
    _metadata(data, "metadata.crc", b"recovery checksum")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[0] == "mfsmaster":
            _metadata(data, "metadata.mfs")
        return {"retcode": 0, "stdout": "# header: MFSM 2.0\n# version: 42"}

    MOOSEFS.__salt__["cmd.run_all"] = run
    ret = MOOSEFS.master_recovered("preflight", data_path=str(data), backup_root=str(backup_root))
    assert ret["result"] is True
    assert calls[-1] == ["mfsmaster", "-a", "restore"]
    snapshot = Path(ret["changes"]["snapshot"])
    assert (snapshot / "metadata.mfs.back").exists()
    assert (snapshot / "changelog_ml.0.mfs").exists()
    assert (snapshot / "metadata.crc").exists()

    calls.clear()
    rerun = MOOSEFS.master_recovered("preflight", data_path=str(data))
    assert rerun["result"] is True
    assert rerun["changes"] == {}
    assert calls == []


def test_missing_metadata_crc_does_not_prevent_recovery(tmp_path):
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    _metadata(tmp_path, "metadata.mfs.back")

    def run(argv, **kwargs):
        if argv[0] == "mfsmaster":
            _metadata(tmp_path, "metadata.mfs")
        return {"retcode": 0, "stdout": "# header: MFSM 2.0\n# version: 42"}

    MOOSEFS.__salt__["cmd.run_all"] = run
    ret = MOOSEFS.master_recovered(
        "preflight", data_path=str(tmp_path), backup_root=str(backup_root)
    )
    assert ret["result"] is True
    snapshot = Path(ret["changes"]["snapshot"])
    assert (snapshot / "metadata.mfs.back").exists()
    assert not (snapshot / "metadata.crc").exists()


def test_snapshot_copy_failure_prevents_restore(tmp_path):
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    _metadata(tmp_path, "metadata.mfs.back")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return {"retcode": 0, "stdout": "# header: MFSM 2.0\n# version: 42"}

    MOOSEFS.__salt__["cmd.run_all"] = run
    with patch.object(MOOSEFS.shutil, "copy2", side_effect=OSError("disk full")):
        ret = MOOSEFS.master_recovered(
            "preflight", data_path=str(tmp_path), backup_root=str(backup_root)
        )
    assert ret["result"] is False
    assert "Cannot preserve" in ret["comment"]
    assert ["mfsmaster", "-a", "restore"] not in calls


def test_snapshot_creation_failure_prevents_restore(tmp_path):
    _metadata(tmp_path, "metadata.mfs.back")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return {"retcode": 0, "stdout": "# header: MFSM 2.0\n# version: 42"}

    MOOSEFS.__salt__["cmd.run_all"] = run
    with patch.object(MOOSEFS.tempfile, "mkdtemp", side_effect=OSError("read-only")):
        ret = MOOSEFS.master_recovered("preflight", data_path=str(tmp_path))
    assert ret["result"] is False
    assert "Cannot preserve" in ret["comment"]
    assert ["mfsmaster", "-a", "restore"] not in calls


def test_restore_failure_propagates(tmp_path):
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    _metadata(tmp_path, "metadata.mfs.back")

    def run(argv, **kwargs):
        if argv[0] == "mfsmaster":
            return {"retcode": 7, "stdout": "restore failed"}
        return {"retcode": 0, "stdout": "# header: MFSM 2.0\n# version: 42"}

    MOOSEFS.__salt__["cmd.run_all"] = run
    ret = MOOSEFS.master_recovered(
        "preflight", data_path=str(tmp_path), backup_root=str(backup_root)
    )
    assert ret["result"] is False
    assert "rc=7" in ret["comment"]


def test_restore_success_without_live_metadata_fails(tmp_path):
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    _metadata(tmp_path, "metadata.mfs.back")
    MOOSEFS.__salt__["cmd.run_all"] = lambda *args, **kwargs: {
        "retcode": 0,
        "stdout": "# header: MFSM 2.0\n# version: 42",
    }
    ret = MOOSEFS.master_recovered(
        "preflight", data_path=str(tmp_path), backup_root=str(backup_root)
    )
    assert ret["result"] is False
    assert "did not produce plausible" in ret["comment"]


def test_chunkserver_rejects_configured_path_that_is_not_mounted(tmp_path):
    config = tmp_path / "mfshdd.cfg"
    config.write_text("# storage\n*/mnt/chunk/removing\n~/mnt/chunk/active -5GiB\n")
    with patch.object(os.path, "ismount", side_effect=lambda path: path.endswith("removing")):
        ret = MOOSEFS.chunk_storage_mounted("storage", config=str(config))
    assert ret["result"] is False
    assert "/mnt/chunk/active" in ret["comment"]


def test_chunkserver_accepts_supported_prefixes_options_and_mounts(tmp_path):
    config = tmp_path / "mfshdd.cfg"
    config.write_text("*/mnt/remove\n<>~/mnt/move 1.5TiB\n/mnt/plain -5GiB\n")
    with patch.object(os.path, "ismount", return_value=True) as ismount:
        ret = MOOSEFS.chunk_storage_mounted("storage", config=str(config))
    assert ret["result"] is True
    assert [call.args[0] for call in ismount.call_args_list] == [
        "/mnt/remove",
        "/mnt/move",
        "/mnt/plain",
    ]


def test_chunkserver_rejects_empty_config(tmp_path):
    config = tmp_path / "mfshdd.cfg"
    config.write_text("# no active storage\n")
    ret = MOOSEFS.chunk_storage_mounted("storage", config=str(config))
    assert ret["result"] is False
    assert "No active storage paths" in ret["comment"]


def _mountinfo(tmp_path, line="147 31 0:50 / /mnt/mfs rw - fuse mfs\\043mfsmaster:9421 rw\n"):
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(line)
    return str(mountinfo)


def test_client_health_missing_mount_skips_stat_probe(tmp_path):
    MOOSEFS.__salt__["cmd.run_all"] = lambda *args, **kwargs: pytest.fail(
        "missing mount must not run stat"
    )
    ret = MOOSEFS.client_usable("/mnt/mfs", mountinfo=_mountinfo(tmp_path, ""))
    assert ret["result"] is False
    assert "not present" in ret["comment"]


def test_client_health_wrong_mount_type_skips_stat_probe(tmp_path):
    MOOSEFS.__salt__["cmd.run_all"] = lambda *args, **kwargs: pytest.fail(
        "wrong mount type must not run stat"
    )
    mountinfo = _mountinfo(tmp_path, "147 31 8:1 / /mnt/mfs rw - xfs /dev/sda1 rw\n")
    ret = MOOSEFS.client_usable("/mnt/mfs", mountinfo=mountinfo)
    assert ret["result"] is False
    assert "not present" in ret["comment"]


def test_client_health_is_bounded_and_detects_unusable_mount(tmp_path):
    calls = []
    MOOSEFS.__salt__["cmd.run_all"] = lambda argv, **kwargs: (
        calls.append((argv, kwargs))
        or {
            "retcode": 124,
            "stdout": "",
        }
    )
    ret = MOOSEFS.client_usable("/mnt/mfs", timeout=7, mountinfo=_mountinfo(tmp_path))
    assert ret["result"] is False
    assert calls[0][0] == ["timeout", "7", "stat", "-t", "/mnt/mfs/."]
    assert calls[0][1]["timeout"] == 9


def test_client_health_accepts_responsive_mount(tmp_path):
    MOOSEFS.__salt__["cmd.run_all"] = lambda *args, **kwargs: {"retcode": 0, "stdout": "ok"}
    ret = MOOSEFS.client_usable("/mnt/mfs", mountinfo=_mountinfo(tmp_path))
    assert ret["result"] is True


def test_client_health_missing_mount_in_test_mode(tmp_path, monkeypatch):
    MOOSEFS.__opts__["test"] = True

    def unexpected_probe(*args, **kwargs):
        raise AssertionError("Unmounted filesystem must not be probed")

    monkeypatch.setattr(MOOSEFS, "_run", unexpected_probe)

    ret = MOOSEFS.client_usable(
        "/mnt/mfs",
        mountinfo=_mountinfo(tmp_path, ""),
    )

    assert ret["result"] is None
    assert ret["changes"] == {}
    assert "would be checked" in ret["comment"]


def test_client_health_accepts_native_fuse3_mount(tmp_path):
    mountinfo = _mountinfo(
        tmp_path,
        "303 25 0:49 / /mnt/mfs rw - fuse.mfs mfsmaster:9421 rw\\n",
    )
    MOOSEFS.__salt__["cmd.run_all"] = lambda *args, **kwargs: {
        "retcode": 0,
        "stdout": "ok",
    }
    ret = MOOSEFS.client_usable("/mnt/mfs", mountinfo=mountinfo)
    assert ret["result"] is True


def test_client_health_rejects_unrelated_fuse_mount(tmp_path):
    mountinfo = _mountinfo(
        tmp_path,
        "303 25 0:49 / /mnt/mfs rw - fuse.sshfs mfsmaster:9421 rw\\n",
    )
    ret = MOOSEFS.client_usable("/mnt/mfs", mountinfo=mountinfo)
    assert ret["result"] is False


@pytest.mark.parametrize(
    "status",
    [
        "ActiveState=active\nSubState=running\nMainPID=123\n",
        "ActiveState=inactive\nSubState=dead\nMainPID=0\n",
        "ActiveState=activating\nSubState=start\nMainPID=0\n",
        "ActiveState=activating\nSubState=start-pre\nMainPID=123\n",
        "",
    ],
)
def test_boot_recovery_refuses_unsafe_service_state(status):
    import subprocess

    response = subprocess.CompletedProcess([], 0, stdout=status)

    with patch("subprocess.run", return_value=response):
        with patch.object(MOOSEFS, "master_recovered") as recover:
            assert MOOSEFS.boot_recovery_main([]) == 1
            recover.assert_not_called()


@pytest.mark.parametrize("success", [True, False])
def test_boot_recovery_propagates_recovery_result(success):
    import subprocess

    response = subprocess.CompletedProcess(
        [],
        0,
        stdout=(
            "ActiveState=activating\n"
            "SubState=start-pre\n"
            "MainPID=0\n"
        ),
    )

    result = {
        "result": success,
        "changes": {},
        "comment": "Recovery result",
    }

    with patch("subprocess.run", return_value=response):
        with patch.object(
            MOOSEFS, "master_recovered", return_value=result
        ) as recover:
            assert MOOSEFS.boot_recovery_main([]) == (
                0 if success else 1
            )
            recover.assert_called_once()


def test_boot_recovery_refuses_failed_systemctl_query():
    import subprocess

    response = subprocess.CompletedProcess(
        [], 1, stdout="systemctl failed"
    )

    with patch("subprocess.run", return_value=response):
        with patch.object(MOOSEFS, "master_recovered") as recover:
            assert MOOSEFS.boot_recovery_main([]) == 1
            recover.assert_not_called()
