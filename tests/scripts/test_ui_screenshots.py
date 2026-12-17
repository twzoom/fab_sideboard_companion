"""Tests for the UI screenshot script: no download and no browser (both faked)."""

import contextlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

SCRIPT = Path(__file__).parents[2] / "scripts" / "ui_screenshots.py"
DOC = SCRIPT.parents[1] / "docs" / "ui_check.md"
_spec = importlib.util.spec_from_file_location("ui_screenshots", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
ui_screenshots = importlib.util.module_from_spec(_spec)
sys.modules["ui_screenshots"] = ui_screenshots  # pydantic and dataclass look here
_spec.loader.exec_module(ui_screenshots)

VARIABLE = "PLAYWRIGHT_BROWSERS_PATH"
TEST_DB_BANNER = ui_screenshots.TEST_DB_BANNER
COPY_DB_BANNER = "Copy of your database: changes are thrown away when the app stops."


class FakeRun:
    """Stands in for ``run_command``; records the calls."""

    def __init__(self, code: int = 0) -> None:
        """Return ``code`` for every call."""
        self.code = code
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, args: list[str], env: dict[str, str]) -> int:
        """Record the call and return the exit code."""
        self.calls.append((args, env))
        return self.code


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make a main checkout with a worktree the script runs from."""
    (tmp_path / ".git").mkdir()
    scripts = tmp_path / ".claude" / "worktrees" / "1" / "scripts"
    scripts.mkdir(parents=True)
    (scripts.parent / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    monkeypatch.setattr(ui_screenshots, "SCRIPT_DIR", scripts)
    monkeypatch.setenv(VARIABLE, "")  # so whatever a test sets is undone
    monkeypatch.delenv(VARIABLE)
    return tmp_path


def test_checkout_root_skips_worktree_git_file(checkout: Path) -> None:
    assert ui_screenshots.checkout_root(ui_screenshots.SCRIPT_DIR) == checkout
    assert ui_screenshots.checkout_root(checkout) == checkout


def test_checkout_root_none_outside_a_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The temp folder may itself sit below a checkout: see only tmp_path.
    is_dir = Path.is_dir
    monkeypatch.setattr(
        Path, "is_dir", lambda path: path.is_relative_to(tmp_path) and is_dir(path)
    )
    folder = tmp_path / "a" / "b"
    folder.mkdir(parents=True)
    (tmp_path / "a" / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    assert ui_screenshots.checkout_root(folder) is None


def test_browsers_path_prefers_environment(checkout: Path) -> None:
    chosen = checkout / "elsewhere"
    environ = {VARIABLE: str(chosen)}
    assert ui_screenshots.browsers_path(checkout, environ) == chosen


def test_browsers_path_in_main_checkout(checkout: Path) -> None:
    path = ui_screenshots.browsers_path(ui_screenshots.SCRIPT_DIR, {})
    assert path == checkout / ".tools" / "ms-playwright"


def test_outside_a_checkout_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.setattr(ui_screenshots, "checkout_root", lambda _start: None)
    run = FakeRun()
    assert ui_screenshots.main(["install"], run=run) == 2
    assert VARIABLE in capsys.readouterr().err
    assert run.calls == []


def test_install_runs_playwright_with_browsers_path(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = FakeRun()
    assert ui_screenshots.main(["install"], run=run) == 0
    [(args, env)] = run.calls
    assert args == [
        sys.executable,
        "-m",
        "playwright",
        "install",
        "chromium-headless-shell",
    ]
    browsers = str(checkout / ".tools" / "ms-playwright")
    assert env[VARIABLE] == browsers
    assert VARIABLE not in os.environ  # only the copy is changed
    assert browsers in capsys.readouterr().out


def test_install_force(checkout: Path) -> None:
    run = FakeRun()
    assert ui_screenshots.main(["install", "--force"], run=run) == 0
    [(args, _env)] = run.calls
    assert args[-2:] == ["chromium-headless-shell", "--force"]


def test_install_failure_reported(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ui_screenshots.main(["install"], run=FakeRun(code=3)) == 3
    output = capsys.readouterr()
    assert output.err.count("\n") == 1
    assert "exit code 3" in output.err
    assert output.out == ""


def test_install_marks_a_new_tools_folder(checkout: Path) -> None:
    assert ui_screenshots.main(["install"], run=FakeRun()) == 0
    marker = checkout / ".tools" / ".gitignore"
    assert marker.read_text(encoding="utf-8") == "*\n"  # setup_pango accepts it


def test_install_leaves_a_used_tools_folder_alone(checkout: Path) -> None:
    (checkout / ".tools" / "theirs").mkdir(parents=True)
    assert ui_screenshots.main(["install"], run=FakeRun()) == 0
    assert not (checkout / ".tools" / ".gitignore").exists()


def test_install_elsewhere_writes_no_marker(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, str(checkout / "other" / "browsers"))
    assert ui_screenshots.main(["install"], run=FakeRun()) == 0
    assert not (checkout / "other").exists()


def test_browser_installed(tmp_path: Path) -> None:
    assert not ui_screenshots.browser_installed(tmp_path / "missing")
    (tmp_path / "winldd-1").mkdir()
    assert not ui_screenshots.browser_installed(tmp_path)
    (tmp_path / "chromium_headless_shell-1234").mkdir()
    assert ui_screenshots.browser_installed(tmp_path)


def test_missing_browser_message_names_command(tmp_path: Path) -> None:
    message = ui_screenshots.missing_browser_message(tmp_path)
    assert str(tmp_path) in message
    assert "uv run python scripts/ui_screenshots.py install" in message


def test_install_empty_browsers_path_counts_as_unset(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "")
    run = FakeRun()
    assert ui_screenshots.main(["install"], run=run) == 0
    [(_args, env)] = run.calls
    assert env[VARIABLE] == str(checkout / ".tools" / "ms-playwright")
    assert (checkout / ".tools" / ".gitignore").is_file()


APP = "http://localhost:8501"
EVERY_KIND = [
    {"do": "goto"},
    {"do": "click", "button": "Import", "nth": 1},
    {"do": "fill", "label": "Format", "value": "text"},
    {"do": "wait_for", "text": "Not started", "exact": False, "timeout": 5},
    {"do": "screenshot", "name": "first"},
    {"do": "click", "tab": "Matchups"},
    {"do": "screenshot", "name": "second_one-2", "text": "Export"},
]


def load(*steps: dict[str, Any]) -> list[Any]:
    return ui_screenshots.load_steps(json.dumps({"steps": steps}))


def refusal(*steps: dict[str, Any]) -> str:
    with pytest.raises(ui_screenshots.UsageError) as error:
        load(*steps)
    return str(error.value)


def target(kind: str, value: str, *, exact: bool = True) -> object:
    return ui_screenshots.Target(kind, value, exact)


class FakeDriver:
    """A ``Driver`` that records the calls and pretends to be on the app."""

    def __init__(
        self, *, banner: bool = True, fail: str = "", leave_after: str = ""
    ) -> None:
        """Fail the action ``fail``; go to another site after ``leave_after``."""
        self.banner = banner
        self.fail = fail
        self.leave_after = leave_after
        self.url = "about:blank"
        self.status: dict[str, Any] | None = None
        self.calls: list[tuple[Any, ...]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, *args))
        if name == self.fail:
            msg = "it did not work"
            raise ui_screenshots.DriverError(msg)
        if name == self.leave_after:
            self.url = "https://example.com/page"

    def goto(self, url: str) -> None:
        """Go there."""
        self.url = url
        self._record("goto", url)

    def click(self, target: object, nth: int) -> None:
        """Record the click."""
        self._record("click", target, nth)

    def fill(self, target: object, value: str) -> None:
        """Record the text."""
        self._record("fill", target, value)

    def wait_for(self, target: object, timeout: float) -> None:
        """Find the banner, if any."""
        if target == ui_screenshots.BANNER_TARGET:
            if not self.banner:
                msg = "timeout"
                raise ui_screenshots.DriverError(msg)
            self._record("banner", timeout)
            return
        self._record("wait_for", target, timeout)

    def web_status(self) -> dict[str, Any] | None:
        """Be the app ``status`` says: not the web app without one."""
        return self.status

    def current_url(self) -> str:
        """Return where the driver is."""
        return self.url

    def wait_idle(self, timeout: float) -> None:
        """Record the wait."""
        self._record("wait_idle", timeout)

    def screenshot(self, path: Path, target: object) -> None:
        """Write a stand-in file."""
        self._record("screenshot", path.name, target)
        path.write_bytes(b"png")


class FakeLaunch:
    """Stands in for ``launch_driver``; records the environment it saw."""

    def __init__(self, driver: FakeDriver | None = None, error: str = "") -> None:
        """Yield ``driver``, or fail to start with ``error``."""
        self.driver = driver or FakeDriver()
        self.error = error
        self.calls: list[tuple[int, float, str | None]] = []

    @contextlib.contextmanager
    def __call__(self, width: int, timeout: float) -> Generator[FakeDriver]:
        """Record the call and yield the driver."""
        self.calls.append((width, timeout, os.environ.get(VARIABLE)))
        if self.error:
            raise ui_screenshots.DriverError(self.error)
        yield self.driver


def test_steps_parse_every_kind() -> None:
    steps = load(*EVERY_KIND)
    assert [step.do for step in steps] == [step["do"] for step in EVERY_KIND]
    assert steps[0].path == "/"
    assert steps[1].nth == 1
    assert steps[1].target == target("button", "Import")
    assert steps[3].target == target("text", "Not started", exact=False)
    assert steps[3].timeout == 5
    assert steps[4].targets() == []
    assert steps[6].targets() == [target("text", "Export")]


@pytest.mark.parametrize(
    "step",
    [
        {"do": "click"},
        {"do": "click", "button": "a", "tab": "b"},
        {"do": "fill", "value": "x"},
        {"do": "screenshot", "name": "x", "text": "a", "label": "b"},
    ],
)
def test_step_needs_exactly_one_target(step: dict[str, Any]) -> None:
    message = refusal({"do": "goto"}, step)
    assert message.startswith(f"step 2 ({step['do']})")
    assert "exactly one target" in message


def test_exact_only_for_named_targets() -> None:
    assert "exact goes only with" in refusal(
        {"do": "click", "label": "a", "exact": False}
    )


def test_unknown_field_fails_with_step_number() -> None:
    message = refusal({"do": "goto"}, {"do": "click", "button": "a", "nht": 1})
    assert message.startswith("step 2 (click): nht:")
    assert refusal({"do": "hover", "text": "a"}).startswith("step 1")
    assert "steps" in refusal()


def test_step_file_must_be_json() -> None:
    with pytest.raises(ui_screenshots.UsageError, match="not valid JSON"):
        ui_screenshots.load_steps("{")


def test_screenshot_names_unique_and_safe() -> None:
    shot = {"do": "screenshot", "name": "a"}
    assert "step 2: screenshot name 'a' is used twice" in refusal(shot, shot)
    for name in ("", "A", "a b", "../a", "a.png"):
        assert refusal({"do": "screenshot", "name": name}).startswith(
            "step 1 (screenshot): name:"
        )


def test_goto_path_must_be_local() -> None:
    assert load({"do": "goto", "path": "/page?x=1"})[0].path == "/page?x=1"
    for path in ("//host", "/\\host", "http://example.com", "page", ""):
        assert "single '/'" in refusal({"do": "goto", "path": path})


@pytest.fixture
def fixtures_root(tmp_path: Path) -> Path:
    folder = tmp_path / "root" / "tests" / "fixtures" / "fabrary"
    (folder / "cases").mkdir(parents=True)
    (folder / "cases" / "a.txt").write_text("a", encoding="utf-8")
    (folder.parent / "outside.txt").write_text("b", encoding="utf-8")
    return tmp_path / "root"


def test_fixture_path_inside_fixtures(fixtures_root: Path) -> None:
    path = ui_screenshots.fixture_path(fixtures_root, "cases/a.txt")
    assert path.read_text(encoding="utf-8") == "a"


def test_fixture_path_refuses_escape_and_absolute(fixtures_root: Path) -> None:
    inside = fixtures_root / "tests" / "fixtures" / "fabrary" / "cases" / "a.txt"
    for name in ("../outside.txt", "cases/../../outside.txt", str(inside), "/a.txt"):
        with pytest.raises(ui_screenshots.UsageError):
            ui_screenshots.fixture_path(fixtures_root, name)


def test_fixture_path_missing(fixtures_root: Path) -> None:
    for name in ("missing.txt", "cases"):
        with pytest.raises(ui_screenshots.UsageError, match="no fixture"):
            ui_screenshots.fixture_path(fixtures_root, name)


def test_out_dir_inside_checkout_refused(checkout: Path) -> None:
    scripts = ui_screenshots.SCRIPT_DIR
    worktree = scripts.parent
    for out in (worktree, worktree / "shots", checkout / "shots", scripts / "a"):
        with pytest.raises(ui_screenshots.UsageError, match="outside the repository"):
            ui_screenshots.check_out_dir(out, scripts)
    assert not (checkout / "shots").exists()


def test_out_dir_outside_created(
    checkout: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    out = tmp_path_factory.mktemp("out") / "a" / "b"
    assert ui_screenshots.check_out_dir(out, ui_screenshots.SCRIPT_DIR) == out
    assert out.is_dir()


def test_out_dir_old_pngs_removed(
    checkout: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    out = tmp_path_factory.mktemp("out")
    old = ["01-review.png", "12-a_b-c.png", "100-x.png", "error.png"]
    kept = ["photo.png", "1-a.png", "01-review.txt", "01-My Photo.png"]
    for name in old + kept:
        (out / name).write_bytes(b"x")
    ui_screenshots.check_out_dir(out, ui_screenshots.SCRIPT_DIR)
    assert sorted(path.name for path in out.iterdir()) == sorted(kept)


def test_duplicate_app_records(tmp_path: Path) -> None:
    for folder in (".claude", ".agents"):
        apps = tmp_path / folder / "apps"
        apps.mkdir(parents=True)
        (apps / "7.json").write_text('{"port": 4321}', encoding="utf-8")
    with pytest.raises(ui_screenshots.UsageError, match="conflicting app records"):
        ui_screenshots.url_from_record(tmp_path, 7)


@pytest.mark.parametrize("folder", [".agents", ".claude"])
def test_url_from_issue_record(tmp_path: Path, folder: str) -> None:
    apps = tmp_path / folder / "apps"
    apps.mkdir(parents=True)
    (apps / "7.json").write_text('{"pid": 1, "port": 4321}', encoding="utf-8")
    assert ui_screenshots.url_from_record(tmp_path, 7) == "http://127.0.0.1:4321"


@pytest.mark.parametrize("content", [None, "{", '{"pid": 1}', '{"port": 0}'])
def test_url_missing_record(tmp_path: Path, content: str | None) -> None:
    if content is not None:
        apps = tmp_path / ".claude" / "apps"
        apps.mkdir(parents=True)
        (apps / "7.json").write_text(content, encoding="utf-8")
    with pytest.raises(ui_screenshots.UsageError, match="pr-flow check 7"):
        ui_screenshots.url_from_record(tmp_path, 7)


def test_url_refuses_other_hosts() -> None:
    assert ui_screenshots.local_url("http://localhost:8501/") == APP
    assert ui_screenshots.local_url("http://127.0.0.1:1234") == (
        "http://127.0.0.1:1234"
    )
    for url in (
        "http://example.com",
        "http://example.com:8501",
        "http://localhost.example.com:8501",
        "http://localhost:8501@example.com",
        "http://user@localhost:8501",
        "https://localhost:8501",
        "http://localhost",
        "http://localhost:x",
        "http://localhost:99999",
        "http://localhost:8501/page",
        "http://localhost:8501?x=1",
        "localhost:8501",
    ):
        with pytest.raises(ui_screenshots.UsageError):
            ui_screenshots.local_url(url)


def test_banner_text_matches_app() -> None:
    web = SCRIPT.parents[1] / "web" / "src" / "frame" / "DatabaseBanner.tsx"
    assert f'"{TEST_DB_BANNER}"' in web.read_text(encoding="utf-8")
    assert f'"{COPY_DB_BANNER}"' in web.read_text(encoding="utf-8")


def test_the_copy_banner_is_refused_and_the_fallback_banner_accepted() -> None:
    """The review app's copy of the owner's data is never screenshotted."""
    assert ui_screenshots.TEST_DB_BANNER not in COPY_DB_BANNER
    fallback = f"**{TEST_DB_BANNER}** Your database was not used: x. File: y"
    assert ui_screenshots.TEST_DB_BANNER in fallback


def test_target_locators() -> None:
    spec = ui_screenshots.LocatorSpec
    locate = ui_screenshots.target_locator
    assert locate(target("button", "Go", exact=False)) == spec(
        "role", "Go", role="button", exact=False
    )
    assert locate(target("tab", "Deck")) == spec("role", "Deck", role="tab")
    assert locate(target("text", "Hi")) == spec("text", "Hi")
    assert locate(target("label", "Name")) == spec("label", "Name")


class FakePage:
    """What ``PlaywrightDriver`` calls on a new page."""

    def __init__(self, url: str = "", busy: Sequence[bool] = ()) -> None:
        """Be at ``url``; answer ``busy`` in turn, its last value from then on."""
        self.url = url
        self.busy = list(busy)
        self.now = 0.0
        self.handlers: dict[str, Callable[[object], None]] = {}

    def set_default_timeout(self, timeout: float) -> None:
        """Accept the timeout."""

    def on(self, event: str, handler: Callable[[object], None]) -> None:
        """Keep the handler."""
        self.handlers[event] = handler

    def evaluate(self, script: str) -> bool:
        """Say whether the app is busy."""
        return self.busy.pop(0) if len(self.busy) > 1 else self.busy[0]

    def wait_for_timeout(self, milliseconds: float) -> None:
        """Let the time pass."""
        self.now += milliseconds / 1000


class FakeField:
    """A matched control that records what is done with it."""

    def __init__(
        self,
        tag: str = "INPUT",
        wrapper: FakeField | None = None,
        *,
        in_form: bool = False,
    ) -> None:
        """Be a ``tag`` element, a hidden choice input if it has a ``wrapper``."""
        self.tag = tag
        self.in_form = in_form
        self.wrapper = wrapper
        self.done: list[str] = []

    def locator(self, selector: str) -> FakeField:
        """Return the wrapping label, or something that matches nothing."""
        return self.wrapper or FakeField(tag="")

    def count(self) -> int:
        """Count the wrapper as one match."""
        return 1 if self.tag else 0

    def click(self) -> None:
        """Record the click."""
        self.done.append("click")

    def fill(self, value: str) -> None:
        """Record the text."""
        self.done.append(f"fill {value}")

    def evaluate(self, script: str) -> tuple[str, bool]:
        """Answer with the tag name and whether in a form."""
        return self.tag, self.in_form

    def blur(self) -> None:
        """Record the blur."""
        self.done.append("blur")

    def press(self, key: str) -> None:
        """Record the key."""
        self.done.append(f"press {key}")


@pytest.mark.parametrize(
    ("field", "commit"),
    [
        (FakeField("TEXTAREA"), "blur"),
        (FakeField("TEXTAREA", in_form=True), "blur"),
        (FakeField(), "press Enter"),
        (FakeField(in_form=True), "blur"),  # Enter would submit the form
    ],
)
def test_fill_commits_the_value(
    monkeypatch: pytest.MonkeyPatch, field: FakeField, commit: str
) -> None:
    driver = ui_screenshots.PlaywrightDriver(cast("Any", FakePage()), 1)
    monkeypatch.setattr(driver, "_element", lambda *_args: field)
    driver.fill(target("label", "a"), "v")
    assert field.done == ["fill v", commit]


def test_click_on_a_hidden_choice_input_clicks_its_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    label = FakeField("LABEL")
    box = FakeField(wrapper=label)
    driver = ui_screenshots.PlaywrightDriver(cast("Any", FakePage()), 1)
    monkeypatch.setattr(driver, "_element", lambda *_args: box)
    driver.click(target("label", "Fat deck"), 0)
    assert (label.done, box.done) == (["click"], [])
    driver.click(target("text", "other"), 0)
    assert box.done == ["click"]


def settle(monkeypatch: pytest.MonkeyPatch, page: FakePage) -> None:
    """Run ``wait_idle`` against the page's own clock."""
    monkeypatch.setattr(ui_screenshots.time, "monotonic", lambda: page.now)
    # An eighth of a second adds up without rounding errors.
    monkeypatch.setattr(ui_screenshots, "POLL_MILLISECONDS", 125)
    ui_screenshots.PlaywrightDriver(cast("Any", page), 1).wait_idle(5)


def test_wait_idle_needs_a_whole_settle_period(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakePage(busy=[False])
    settle(monkeypatch, page)
    assert page.now == pytest.approx(ui_screenshots.SETTLE_SECONDS)


def test_wait_idle_starts_over_after_a_busy_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakePage(busy=[False, False, False, True, False])
    settle(monkeypatch, page)
    busy_until = 4 * ui_screenshots.POLL_MILLISECONDS / 1000
    assert page.now == pytest.approx(busy_until + ui_screenshots.SETTLE_SECONDS)


def test_wait_idle_gives_up_on_a_busy_app(monkeypatch: pytest.MonkeyPatch) -> None:
    page = FakePage(busy=[True])
    with pytest.raises(ui_screenshots.DriverError, match="still busy after 5 s"):
        settle(monkeypatch, page)
    assert page.now == pytest.approx(5, abs=0.2)


def test_current_url_follows_a_popup() -> None:
    page = FakePage(url=APP)
    driver = ui_screenshots.PlaywrightDriver(cast("Any", page), 1)
    assert driver.current_url() == APP
    page.handlers["popup"](FakePage(url="https://example.com/"))
    assert driver.current_url() == "https://example.com/"


def run(driver: FakeDriver, out: Path, *steps: dict[str, Any]) -> list[Path]:
    return ui_screenshots.run_steps(load(*steps), driver, out, 9, url=APP)


def names(driver: FakeDriver) -> list[str]:
    return [call[0] for call in driver.calls]


def test_run_steps_in_order(checkout: Path, tmp_path: Path) -> None:
    fixtures = ui_screenshots.SCRIPT_DIR.parent / "tests" / "fixtures" / "fabrary"
    fixtures.mkdir(parents=True)
    (fixtures / "deck1.txt").write_text("deck", encoding="utf-8")
    driver = FakeDriver()
    run(driver, tmp_path, *EVERY_KIND)
    load_calls = ["goto", "banner", "wait_idle"]
    assert names(driver) == [
        *load_calls,  # the first load
        *load_calls,  # the goto step
        *("click", "wait_idle"),
        *("fill", "wait_idle"),
        *("wait_for", "wait_idle"),
        "screenshot",
        *("click", "wait_idle"),
        "screenshot",
    ]
    assert driver.calls[0] == ("goto", f"{APP}/")
    assert ("click", target("button", "Import"), 1) in driver.calls
    assert ("fill", target("label", "Format"), "text") in driver.calls
    waited = next(call for call in driver.calls if call[0] == "wait_for")
    assert waited[2] == 5  # the step's own timeout wins
    assert ("wait_idle", 9) in driver.calls


def test_screenshot_files_numbered(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    driver = FakeDriver()
    shots = run(
        driver,
        tmp_path,
        {"do": "screenshot", "name": "b"},
        {"do": "click", "text": "x"},
        {"do": "screenshot", "name": "a", "text": "y"},
    )
    assert shots == [tmp_path / "01-b.png", tmp_path / "02-a.png"]
    assert capsys.readouterr().out.splitlines() == [str(shot) for shot in shots]
    assert ("screenshot", "02-a.png", target("text", "y")) in driver.calls


def test_failed_step_saves_error_png_and_names_step(tmp_path: Path) -> None:
    driver = FakeDriver(fail="fill")
    with pytest.raises(ui_screenshots.RunError) as error:
        run(
            driver,
            tmp_path,
            {"do": "click", "text": "x"},
            {"do": "fill", "label": "y", "value": "z"},
            {"do": "click", "text": "never"},
        )
    assert str(error.value) == "step 2 (fill): it did not work"
    assert driver.calls[-1] == ("screenshot", "error.png", None)
    assert names(driver).count("click") == 1


def test_failed_first_load(tmp_path: Path) -> None:
    with pytest.raises(ui_screenshots.RunError, match="loading http://localhost"):
        run(FakeDriver(fail="goto"), tmp_path, {"do": "goto"})


def test_leaving_origin_fails_step(tmp_path: Path) -> None:
    driver = FakeDriver(leave_after="click")
    with pytest.raises(ui_screenshots.RunError) as error:
        run(
            driver,
            tmp_path,
            {"do": "click", "text": "a link"},
            {"do": "click", "text": "never"},
        )
    assert str(error.value).startswith("step 1 (click): the browser left the app")
    assert names(driver).count("click") == 1


def test_origin_checked_before_every_action(tmp_path: Path) -> None:
    # Nothing checks after a screenshot: the next step's own check must.
    driver = FakeDriver(leave_after="screenshot")
    with pytest.raises(ui_screenshots.RunError, match=r"step 2 .*left the app"):
        run(
            driver,
            tmp_path,
            {"do": "screenshot", "name": "a"},
            {"do": "click", "text": "never"},
        )
    assert "click" not in names(driver)


def test_refuses_app_without_banner(tmp_path: Path) -> None:
    driver = FakeDriver(banner=False)
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, {"do": "click", "text": "x"})
    assert str(error.value) == ui_screenshots.NOT_A_TEST_APP
    assert names(driver) == ["goto"]  # nothing done, no screenshot of that app


def test_goto_without_banner_names_its_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = FakeDriver()

    def lose_banner(*_args: object) -> None:
        driver.banner = False

    monkeypatch.setattr(driver, "click", lose_banner)
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, {"do": "click", "text": "x"}, {"do": "goto"})
    assert str(error.value) == f"step 2 (goto): {ui_screenshots.NOT_A_TEST_APP_REASON}"
    assert "screenshot" not in names(driver)  # no error.png of that app


@pytest.fixture
def import_fixtures(checkout: Path) -> Path:
    folder = ui_screenshots.SCRIPT_DIR.parent / "tests" / "fixtures" / "fabrary"
    folder.mkdir(parents=True)
    (folder / "deck1.txt").write_bytes(b"line one\r\nline two\r\n")
    (folder / "deck1.pdf").write_bytes(b"pdf")
    (folder / "binary.pdf").write_bytes(b"\xff\x00")
    return folder.resolve()


IMPORT = {"do": "import_fixture", "text": "deck1.txt"}


@pytest.mark.parametrize("value", ["", 1])
def test_import_fixture_format_must_be_an_option_text(value: object) -> None:
    text = json.dumps({"steps": [{**IMPORT, "format": value}]})
    with pytest.raises(ui_screenshots.UsageError, match="format"):
        ui_screenshots.load_steps(text)


@pytest.fixture
def web_imports(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Record the runs of ``import_fixture.py``; a fixture ``deck1.pdf`` fails."""
    calls: list[list[str]] = []

    def fake(command: list[str], **_kwargs: object) -> SimpleNamespace:
        calls.append(command)
        failed = any(word.endswith("deck1.pdf") for word in command)
        return SimpleNamespace(returncode=int(failed), stderr="it\ndid not work")

    monkeypatch.setattr(ui_screenshots.subprocess, "run", fake)
    return calls


def test_import_fixture_goes_behind_the_web_app(
    import_fixtures: Path, tmp_path: Path, web_imports: list[list[str]]
) -> None:
    driver = FakeDriver()
    driver.status = {"database": "test", "path": "test.db"}
    run(driver, tmp_path, {**IMPORT, "format": "CC"})
    (command,) = web_imports
    assert command[1].endswith("import_fixture.py")
    assert command[2:] == [
        *("--db", "test.db"),
        *("--text", str(import_fixtures / "deck1.txt")),
        *("--format", "CC"),
    ]
    # The app then shows the new deck, and is still checked for its banner.
    assert [call[0] for call in driver.calls].count("banner") == 2


def test_import_fixture_shows_why_the_import_failed(
    import_fixtures: Path, tmp_path: Path, web_imports: list[list[str]]
) -> None:
    driver = FakeDriver()
    driver.status = {"database": "test", "path": "test.db"}
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, {**IMPORT, "pdf": "deck1.pdf"})
    assert str(error.value) == "step 1 (import_fixture): it did not work"


@pytest.mark.parametrize("database", ["library", "copy"])
def test_import_fixture_refuses_another_database(
    import_fixtures: Path,
    tmp_path: Path,
    web_imports: list[list[str]],
    database: str,
) -> None:
    driver = FakeDriver()
    driver.status = {"database": database, "path": "library.db"}
    with pytest.raises(ui_screenshots.RunError, match="not an app on a test database"):
        run(driver, tmp_path, IMPORT)
    assert web_imports == []


def test_import_fixture_needs_a_fixture() -> None:
    message = refusal({"do": "import_fixture"})
    assert message.startswith("step 1 (import_fixture):")
    assert "a text or a pdf fixture" in message


def test_run_checks_import_fixtures_before_the_browser(
    run_args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    Path(run_args[4]).write_text(
        json.dumps({"steps": [{"do": "import_fixture", "pdf": "../secret.pdf"}]}),
        encoding="utf-8",
    )
    launch = FakeLaunch()
    assert ui_screenshots.main(run_args, launch=launch) == 2
    assert "step 1 (import_fixture):" in capsys.readouterr().err
    assert launch.calls == []


def test_docs_example_parses() -> None:
    text = DOC.read_text(encoding="utf-8")
    example = text.split("```json\n", 1)[1].split("```", 1)[0]
    steps = ui_screenshots.load_steps(example)
    assert steps[0].do == "import_fixture"
    for name in steps[0].fixtures():
        ui_screenshots.fixture_path(SCRIPT.parents[1], name)
    assert steps[-1].do == "screenshot"
    assert steps[-1].targets() == []


@pytest.fixture
def run_args(checkout: Path, tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    """``run`` arguments for a checkout with the browser installed."""
    (checkout / ".tools" / "ms-playwright" / "chromium_headless_shell-1").mkdir(
        parents=True
    )
    work = tmp_path_factory.mktemp("work")
    steps = work / "steps.json"
    steps.write_text(
        json.dumps({"steps": [{"do": "screenshot", "name": "home"}]}), encoding="utf-8"
    )
    return ["run", "--url", APP, "--steps", str(steps), "--out", str(work / "out")]


def test_run_saves_screenshots(
    run_args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    launch = FakeLaunch()
    assert ui_screenshots.main(run_args, launch=launch) == 0
    assert launch.calls[0][:2] == (1280, 30)
    out = Path(run_args[-1])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == str(out / "01-home.png")
    assert lines[1] == f"Done: 1 steps, 1 screenshots in {out}"


def test_run_width_and_timeout(run_args: list[str]) -> None:
    launch = FakeLaunch()
    extra = ["--width", "400", "--timeout", "2.5"]
    assert ui_screenshots.main([*run_args, *extra], launch=launch) == 0
    assert launch.calls[0][:2] == (400, 2.5)


def test_run_failure_exits_1(
    run_args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    launch = FakeLaunch(FakeDriver(banner=False))
    assert ui_screenshots.main(run_args, launch=launch) == 1
    assert "not an app on a test database" in capsys.readouterr().err


def test_run_missing_browser_exits_2(
    checkout: Path, run_args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    message = ui_screenshots.missing_browser_message(
        checkout / ".tools" / "ms-playwright"
    )
    stale = FakeLaunch(error="BrowserType.launch: Executable doesn't exist at x")
    assert ui_screenshots.main(run_args, launch=stale) == 2
    assert message in capsys.readouterr().err
    (checkout / ".tools" / "ms-playwright" / "chromium_headless_shell-1").rmdir()
    launch = FakeLaunch()
    assert ui_screenshots.main(run_args, launch=launch) == 2
    assert message in capsys.readouterr().err
    assert launch.calls == []


def test_run_other_launch_error_exits_1(
    run_args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert ui_screenshots.main(run_args, launch=FakeLaunch(error="crash")) == 1
    assert "the browser failed: crash" in capsys.readouterr().err


def test_run_sets_browsers_path_before_launch(
    checkout: Path, run_args: list[str]
) -> None:
    launch = FakeLaunch()
    assert ui_screenshots.main(run_args, launch=launch) == 0
    assert launch.calls[0][2] == str(checkout / ".tools" / "ms-playwright")


def test_run_keeps_existing_browsers_path(
    run_args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    browsers = tmp_path / "elsewhere"
    (browsers / "chromium_headless_shell-1").mkdir(parents=True)
    monkeypatch.setenv(VARIABLE, str(browsers))
    launch = FakeLaunch()
    assert ui_screenshots.main(run_args, launch=launch) == 0
    assert launch.calls[0][2] == str(browsers)


def test_run_checks_fixtures_before_the_browser(
    run_args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    Path(run_args[4]).write_text(
        json.dumps({"steps": [{"do": "import_fixture", "text": "../secret.txt"}]}),
        encoding="utf-8",
    )
    launch = FakeLaunch()
    assert ui_screenshots.main(run_args, launch=launch) == 2
    assert "step 1 (import_fixture):" in capsys.readouterr().err
    assert launch.calls == []


@pytest.mark.parametrize("app", [[], ["--issue", "1", "--url", APP], ["--issue", "0"]])
def test_run_needs_exactly_one_app(app: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        ui_screenshots.main(["run", *app, "--steps", "s", "--out", "o"])
    assert stop.value.code == 2
