"""Tests for the Pango setup script (no network, no MSYS2: both are faked)."""

import hashlib
import importlib.util
import io
import stat
import sys
import tarfile
from pathlib import Path

import httpx
import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "setup_pango.py"
_spec = importlib.util.spec_from_file_location("setup_pango", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
setup_pango = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(setup_pango)

BASH = "msys64/usr/bin/bash.exe"
DLL = "msys64/ucrt64/bin/libpango-1.0-0.dll"


def _archive(*names: str) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as tar:
        for name in names:
            member = tarfile.TarInfo(name)
            member.size = 4
            tar.addfile(member, io.BytesIO(b"stub"))
    return buffer.getvalue()


class FakeGet:
    """Stands in for ``download``; writes a canned archive."""

    def __init__(self, content: bytes) -> None:
        """Serve ``content`` for every URL."""
        self.content = content
        self.urls: list[str] = []

    def __call__(self, url: str, target: Path) -> None:
        """Record ``url`` and write the canned content to ``target``."""
        self.urls.append(url)
        target.write_bytes(self.content)


class FakeRun:
    """Stands in for ``run_command``; records the calls."""

    def __init__(self, failing_call: int | None = None) -> None:
        """Fail the call with the 1-based number ``failing_call``."""
        self.failing_call = failing_call
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, args: list[str], env: dict[str, str]) -> int:
        """Record the call and return its exit code."""
        self.calls.append((args, env))
        return 1 if len(self.calls) == self.failing_call else 0


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")


@pytest.fixture
def get(monkeypatch: pytest.MonkeyPatch) -> FakeGet:
    content = _archive(BASH)
    monkeypatch.setattr(setup_pango, "SHA256", hashlib.sha256(content).hexdigest())
    return FakeGet(content)


def _mark(directory: Path) -> None:
    """Write the ``.gitignore`` of a folder the script made."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / ".gitignore").write_text("*\n", encoding="utf-8")


def _install(directory: Path) -> Path:
    _mark(directory)
    dll = directory / DLL
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"old")
    return dll


def test_imports() -> None:
    assert setup_pango.URL.endswith("/" + setup_pango.ARCHIVE)
    assert len(setup_pango.SHA256) == 64
    assert SCRIPT.resolve().parents[1] / ".tools" == setup_pango.DEFAULT_DIR
    assert Path("msys64", "ucrt64", "bin") == setup_pango.DLL_DIR


def test_not_windows_does_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, get: FakeGet
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    run = FakeRun()
    target = tmp_path / "tools"
    assert setup_pango.main(["--dir", str(target)], get=get, run=run) == 0
    assert get.urls == []
    assert run.calls == []
    assert not target.exists()


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize("installed", [False, True])
def test_writes_self_ignoring_gitignore(
    tmp_path: Path, get: FakeGet, *, installed: bool
) -> None:
    target = tmp_path / "tools"
    if installed:
        _install(target)
    assert setup_pango.main(["--dir", str(target)], get=get, run=FakeRun()) == 0
    assert (target / ".gitignore").read_text(encoding="utf-8") == "*\n"


@pytest.mark.usefixtures("windows")
def test_install_unpacks_and_deletes_the_archive(tmp_path: Path, get: FakeGet) -> None:
    assert setup_pango.main(["--dir", str(tmp_path)], get=get, run=FakeRun()) == 0
    assert get.urls == [setup_pango.URL]
    assert (tmp_path / BASH).read_bytes() == b"stub"
    assert not (tmp_path / "downloads" / setup_pango.ARCHIVE).exists()


@pytest.mark.usefixtures("windows")
def test_already_installed_skips(tmp_path: Path, get: FakeGet) -> None:
    dll = _install(tmp_path)
    run = FakeRun()
    assert setup_pango.main(["--dir", str(tmp_path)], get=get, run=run) == 0
    assert get.urls == []
    assert run.calls == []
    assert dll.read_bytes() == b"old"


@pytest.mark.usefixtures("windows")
def test_force_reinstalls(tmp_path: Path, get: FakeGet) -> None:
    dll = _install(tmp_path)
    run = FakeRun()
    argv = ["--dir", str(tmp_path), "--force"]
    assert setup_pango.main(argv, get=get, run=run) == 0
    assert len(get.urls) == 1
    assert len(run.calls) == 4
    assert not dll.exists()  # the old install was removed first
    assert (tmp_path / BASH).is_file()


@pytest.mark.usefixtures("windows")
def test_force_removes_read_only_files(tmp_path: Path, get: FakeGet) -> None:
    _install(tmp_path)
    locked = tmp_path / "msys64" / "ucrt64" / "lib" / "read-only.msg"
    locked.parent.mkdir()
    locked.write_bytes(b"old")
    locked.chmod(stat.S_IREAD)  # as MSYS2 unpacks many of its files
    argv = ["--dir", str(tmp_path), "--force"]
    assert setup_pango.main(argv, get=get, run=FakeRun()) == 0
    assert not locked.exists()


@pytest.mark.usefixtures("windows")
def test_partial_install_is_removed_first(tmp_path: Path, get: FakeGet) -> None:
    _mark(tmp_path)
    leftover = tmp_path / "msys64" / "leftover"
    leftover.parent.mkdir()
    leftover.write_bytes(b"old")
    assert setup_pango.main(["--dir", str(tmp_path)], get=get, run=FakeRun()) == 0
    assert not leftover.exists()


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize("gitignore", [None, "*.pyc\n"])
@pytest.mark.parametrize("force", [False, True])
def test_foreign_folder_is_refused(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    get: FakeGet,
    gitignore: str | None,
    *,
    force: bool,
) -> None:
    theirs = tmp_path / "msys64" / "theirs"
    theirs.parent.mkdir()
    theirs.write_bytes(b"theirs")
    if gitignore is not None:
        (tmp_path / ".gitignore").write_text(gitignore, encoding="utf-8")
    run = FakeRun()
    argv = ["--dir", str(tmp_path), *(["--force"] if force else [])]
    assert setup_pango.main(argv, get=get, run=run) == 1
    assert str(tmp_path.resolve()) in capsys.readouterr().err
    assert theirs.read_bytes() == b"theirs"
    if gitignore is None:
        assert not (tmp_path / ".gitignore").exists()
    else:
        assert (tmp_path / ".gitignore").read_text(encoding="utf-8") == gitignore
    assert get.urls == []
    assert run.calls == []


@pytest.mark.usefixtures("windows")
def test_hash_mismatch_fails_before_extracting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    get: FakeGet,
) -> None:
    monkeypatch.setattr(setup_pango, "SHA256", "0" * 64)
    dll = _install(tmp_path)
    run = FakeRun()
    argv = ["--dir", str(tmp_path), "--force"]
    assert setup_pango.main(argv, get=get, run=run) == 1
    assert "SHA-256 mismatch" in capsys.readouterr().err
    assert not (tmp_path / BASH).exists()
    assert not (tmp_path / "downloads" / setup_pango.ARCHIVE).exists()
    assert dll.read_bytes() == b"old"  # the old install is untouched
    assert run.calls == []


def test_extract_refuses_unsafe_member(tmp_path: Path) -> None:
    archive = tmp_path / "unsafe.tar.xz"
    archive.write_bytes(_archive("../x"))
    target = tmp_path / "target"
    target.mkdir()
    with pytest.raises(setup_pango.SetupError, match="could not extract"):
        setup_pango.extract(archive, target)
    assert not (tmp_path / "x").exists()


@pytest.mark.usefixtures("windows")
def test_commands_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, get: FakeGet
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    run = FakeRun()
    assert setup_pango.main(["--dir", str(tmp_path)], get=get, run=run) == 0
    bash = str(tmp_path.resolve() / BASH)
    assert [args for args, _env in run.calls] == [
        [bash, "--login", "-c", command]
        for command in (
            "true",
            "pacman -Syuu --noconfirm",
            "pacman -Syuu --noconfirm",
            f"pacman -S --noconfirm --needed {setup_pango.PACKAGE}",
        )
    ]
    for _args, env in run.calls:
        assert env["MSYSTEM"] == "UCRT64"
        assert env["CHERE_INVOKING"] == "1"
        assert "HOME" not in env  # else MSYS2 skips its first-start setup


@pytest.mark.usefixtures("windows")
def test_failing_step_names_it(
    tmp_path: Path, get: FakeGet, capsys: pytest.CaptureFixture[str]
) -> None:
    run = FakeRun(failing_call=2)
    assert setup_pango.main(["--dir", str(tmp_path)], get=get, run=run) == 1
    assert "system update, first pass" in capsys.readouterr().err
    assert len(run.calls) == 2


def test_download_wraps_http_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_client: httpx.Client, method: str, url: str) -> httpx.Response:
        msg = "offline"
        raise httpx.ConnectError(msg, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx.Client, "stream", fail)
    with pytest.raises(setup_pango.SetupError, match="could not download"):
        setup_pango.download("https://example.invalid/a.tar.xz", tmp_path / "a")
