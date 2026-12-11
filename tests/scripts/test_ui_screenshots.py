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

from fab_sideboard_companion.ui.screens.startup import COPY_DB_BANNER, TEST_DB_BANNER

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
    {"do": "upload", "key_prefix": "import_box", "fixture": "deck1.txt"},
    {"do": "wait_for", "text": "Not started", "exact": False, "timeout": 5},
    {"do": "screenshot", "name": "first"},
    {"do": "click", "tab": "Matchups"},
    {"do": "screenshot", "name": "second_one-2", "key": "mlist_export"},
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

    def upload(self, target: object, path: Path) -> None:
        """Record the file."""
        self._record("upload", target, path)

    def wait_for(self, target: object, timeout: float) -> None:
        """Find the banner, if any."""
        if target == ui_screenshots.BANNER_TARGET:
            if not self.banner:
                msg = "timeout"
                raise ui_screenshots.DriverError(msg)
            self._record("banner", timeout)
            return
        self._record("wait_for", target, timeout)

    def is_visible(self, target: object) -> bool:
        """See nothing."""
        return False

    def is_enabled(self, target: object) -> bool:
        """Enable nothing."""
        return False

    def count(self, target: object) -> int:
        """Match nothing."""
        return 0

    def visible_alert_text(self) -> str:
        """Show no alert."""
        return ""

    def web_status(self) -> dict[str, Any] | None:
        """Be the app ``status`` says: Streamlit's without one."""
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
    assert steps[4].target == target("text", "Not started", exact=False)
    assert steps[4].timeout == 5
    assert steps[5].targets() == []
    assert steps[7].targets() == [target("key", "mlist_export")]


@pytest.mark.parametrize(
    "step",
    [
        {"do": "click"},
        {"do": "click", "button": "a", "tab": "b"},
        {"do": "fill", "value": "x"},
        {"do": "screenshot", "name": "x", "text": "a", "key": "b"},
    ],
)
def test_step_needs_exactly_one_target(step: dict[str, Any]) -> None:
    message = refusal({"do": "goto"}, step)
    assert message.startswith(f"step 2 ({step['do']})")
    assert "exactly one target" in message


def test_exact_only_for_named_targets() -> None:
    assert "exact goes only with" in refusal(
        {"do": "click", "key": "a", "exact": False}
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


def test_url_from_issue_record(tmp_path: Path) -> None:
    apps = tmp_path / ".claude" / "apps"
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
    assert ui_screenshots.TEST_DB_BANNER == TEST_DB_BANNER
    web = SCRIPT.parents[1] / "web" / "src" / "frame" / "DatabaseBanner.tsx"
    assert f'"{TEST_DB_BANNER}"' in web.read_text(encoding="utf-8")
    assert f'"{COPY_DB_BANNER}"' in web.read_text(encoding="utf-8")


def test_the_copy_banner_is_refused_and_the_fallback_banner_accepted() -> None:
    """The review app's copy of the owner's data is never screenshotted."""
    assert ui_screenshots.TEST_DB_BANNER not in COPY_DB_BANNER
    fallback = f"**{TEST_DB_BANNER}** Your database was not used: x. File: y"
    assert ui_screenshots.TEST_DB_BANNER in fallback


def test_st_key_class_sanitizes() -> None:
    key = " pick_Head_Hope's End (red), 2 "
    assert ui_screenshots.st_key_class(key) == "pick_Head_Hope-s-End--red---2"


def test_target_locators() -> None:
    spec = ui_screenshots.LocatorSpec
    locate = ui_screenshots.target_locator
    assert locate(target("button", "Go", exact=False), "click") == spec(
        "role", "Go", role="button", exact=False
    )
    assert locate(target("tab", "Deck"), "click") == spec("role", "Deck", role="tab")
    assert locate(target("text", "Hi"), "show") == spec("text", "Hi")
    assert locate(target("label", "Name"), "fill") == spec("label", "Name")
    assert locate(target("label", "Drop"), "upload") == spec(
        "css",
        '[data-testid="stFileUploader"]',
        has_text="Drop",
        inner='input[type="file"]',
    )
    assert locate(target("key", "a b"), "click") == spec(
        "css", ".st-key-a-b", inner="button"
    )
    assert locate(target("key", "a"), "fill").inner == "input, textarea"
    assert locate(target("key", "a"), "show").inner is None
    assert locate(target("key_prefix", "mlist_create_"), "upload") == spec(
        "css", '[class*="st-key-mlist_create_"]', inner='input[type="file"]'
    )


class FakeElement:
    """A Playwright locator holding the controls that ``inner`` selects."""

    def __init__(self, name: str, inner: str = "") -> None:
        """Match one control for the selector ``inner``, none for others."""
        self.name = name
        self.inner = inner

    def locator(self, selector: str) -> FakeElement:
        """Return the controls ``selector`` finds."""
        return FakeElement(selector if selector == self.inner else "")

    def count(self) -> int:
        """Count a found control as one."""
        return 1 if self.name else 0

    @property
    def first(self) -> FakeElement:
        """Return the only match."""
        return self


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


def test_target_locators_inner_control_or_container() -> None:
    driver = ui_screenshots.PlaywrightDriver(cast("Any", FakePage()), 1)
    keyed = target("key", "a")
    container = FakeElement("container", inner="button")
    assert driver._control(container, keyed, "click").name == "button"
    empty = FakeElement("container")
    assert driver._control(empty, keyed, "click") is empty
    assert driver._control(container, target("text", "a"), "click") is container


class FakeField:
    """A matched control that records what is done with it."""

    def __init__(
        self,
        tag: str = "INPUT",
        wrapper: FakeField | None = None,
        *,
        in_form: bool = False,
        combobox: bool = False,
    ) -> None:
        """Be a ``tag`` element, a hidden choice input if it has a ``wrapper``."""
        self.tag = tag
        self.in_form = in_form
        self.combobox = combobox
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

    def evaluate(self, script: str) -> tuple[str, bool, bool]:
        """Answer with the tag name, whether in a form and whether a combobox."""
        return self.tag, self.in_form, self.combobox

    def focus(self) -> None:
        """Record the focus."""
        self.done.append("focus")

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


class FakeOptions:
    """The entries of a pretend dropdown, opened by typing or the arrow key."""

    def __init__(
        self,
        field: FakeField,
        entries: list[tuple[str | None, str, int]],
        opened_by: str,
    ) -> None:
        """Show ``entries`` once ``field`` has done ``opened_by``."""
        self.field = field
        self.entries = entries
        self.opened_by = opened_by

    @property
    def first(self) -> FakeOptions:
        """Wait on the list itself."""
        return self

    def wait_for(self, *, state: str, timeout: float | None = None) -> None:
        """Time out while the dropdown is closed."""
        if self.opened_by not in self.field.done:
            msg = "Timeout"
            raise ui_screenshots.PlaywrightError(msg)

    def evaluate_all(self, script: str) -> list[tuple[str | None, str, int]]:
        """Return the entries."""
        return self.entries

    def nth(self, index: int) -> FakeField:
        """Return an entry; clicking it is recorded on the field."""
        entry = FakeField("DIV")
        entry.click = lambda: self.field.done.append(f"pick {self.entries[index][1]}")
        return entry


def combobox_fill(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    entries: list[tuple[str | None, str, int]],
    opened_by: str,
) -> FakeField:
    field = FakeField(in_form=True, combobox=True)
    page = FakePage()
    options = FakeOptions(field, entries, opened_by)
    monkeypatch.setattr(page, "locator", lambda _selector: options, raising=False)
    driver = ui_screenshots.PlaywrightDriver(cast("Any", page), 1)
    monkeypatch.setattr(driver, "_element", lambda *_args: field)
    driver.fill(target("label", "Heroes"), value)
    return field


HEROES: list[tuple[str | None, str, int]] = [
    ("__select_matches__", "Select 2 matches", 3),
    ("1", "Bravo", 3),
]


@pytest.mark.parametrize(
    ("opened_by", "arrow"),
    [("fill Bravo", []), ("press ArrowDown", ["press ArrowDown"])],
)
def test_fill_combobox_opens_picks_and_closes(
    monkeypatch: pytest.MonkeyPatch, opened_by: str, arrow: list[str]
) -> None:
    entries = [*HEROES, ("2", "Bravo, Showstopper", 3)]
    field = combobox_fill(monkeypatch, "Bravo", entries, opened_by)
    assert field.done == [
        "focus",
        "fill ",
        "fill Bravo",
        *arrow,
        "pick Bravo",
        "blur",
    ]


def test_fill_combobox_fails_without_a_pick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ui_screenshots.DriverError) as error:
        combobox_fill(monkeypatch, "Kano", [(None, "No results", 0)], "fill Kano")
    assert str(error.value).startswith("label 'Heroes': no option matches 'Kano'")
    with pytest.raises(ui_screenshots.DriverError, match="label 'Heroes': Timeout"):
        combobox_fill(monkeypatch, "Kano", [], "never")


def options(*entries: tuple[str | None, str]) -> list[Any]:
    return [ui_screenshots.Option(key, text, len(entries)) for key, text in entries]


MATCHES = ("__select_matches__", "Select 2 matches")
ADD = ("__creatable__", "Add: agg")


@pytest.mark.parametrize(
    ("value", "entries", "picked"),
    [
        # The exact text wins over other matches.
        ("Bravo", [MATCHES, ("1", "Bravo, Showstopper"), ("2", "Bravo")], 2),
        # The only option containing the value, whatever its case.
        ("showstop", [("1", "Bravo, Showstopper")], 0),
        ("pitch:1", [("1", "pitch:1 · 12 cards"), ("2", "pitch:2 · 1 card")], 0),
        # New input, where the widget takes it: part of an option is not it.
        ("agg", [("__creatable__", "Add: agg")], 0),
        ("agg", [("1", "control"), ADD], 1),
        ("agg", [("1", "aggro"), ADD], 1),
        ("agg", [ADD, ("1", "aggro"), ("2", "aggressive")], 0),
        ("agg", [ADD, ("1", "aggro"), ("2", "agg")], 2),
        ("agg", [ADD, ("1", "aggro"), ("2", "Agg")], 2),  # only the case differs
        ("agg", [ADD, ("1", "Agg"), ("2", "agg")], 2),  # the exact text first
        # Never the entry that selects several, even by its own text.
        ("Select 2 matches", [MATCHES, ("1", "Select 2 matches")], 1),
    ],
)
def test_choose_option(
    value: str, entries: list[tuple[str | None, str]], picked: int
) -> None:
    assert ui_screenshots.choose_option(value, options(*entries)) == picked


@pytest.mark.parametrize(
    ("value", "entries", "message"),
    [
        ("a", [MATCHES, ("1", "Azalea"), ("2", "Aurora")], "(Azalea; Aurora)"),
        ("Kano", [(None, "No results")], "no option matches 'Kano'"),
        ("Select", [("__select_all__", "Select all")], "no option matches"),
        ("zzz", [("1", "Azalea")], "no option matches 'zzz'"),
    ],
)
def test_choose_option_refuses(
    value: str, entries: list[tuple[str | None, str]], message: str
) -> None:
    with pytest.raises(ui_screenshots.DriverError) as error:
        ui_screenshots.choose_option(value, options(*entries))
    assert message in str(error.value)


def test_choose_option_in_a_partly_shown_list() -> None:
    shown = [ui_screenshots.Option("1", "Azalea", 40)]
    with pytest.raises(ui_screenshots.DriverError, match="several options"):
        ui_screenshots.choose_option("Aza", shown)
    assert ui_screenshots.choose_option("Azalea", shown) == 0


def test_click_on_a_hidden_choice_input_clicks_its_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    label = FakeField("LABEL")
    box = FakeField(wrapper=label)
    driver = ui_screenshots.PlaywrightDriver(cast("Any", FakePage()), 1)
    monkeypatch.setattr(driver, "_element", lambda *_args: box)
    driver.click(target("label", "Fat deck"), 0)
    assert (label.done, box.done) == (["click"], [])
    driver.click(target("key", "other"), 0)
    assert box.done == ["click"]


class FakeChips:
    """File chip names, each a pair of the shown text and the title."""

    def __init__(self, chips: list[tuple[str, str]]) -> None:
        """Match ``chips``."""
        self.chips = chips

    def and_(self, other: FakeChips) -> FakeChips:
        """Keep the chips that ``other`` matches too."""
        return FakeChips([chip for chip in self.chips if chip in other.chips])

    def filter(
        self, *, has_text: str | None = None, visible: bool | None = None
    ) -> FakeChips:
        """Keep the chips showing ``has_text``; every chip is visible."""
        if has_text is None:
            return self
        return FakeChips([chip for chip in self.chips if has_text in chip[0]])

    @property
    def first(self) -> FakeChips:
        """Wait on the matches themselves."""
        return self

    def wait_for(self, *, state: str) -> None:
        """Time out when nothing matches."""
        if not self.chips:
            msg = "Timeout 1000ms exceeded."
            raise ui_screenshots.PlaywrightError(msg)


class FakeSpinner:
    """The upload spinners, recording what is waited for."""

    def __init__(self) -> None:
        """Have waited for nothing."""
        self.waited: list[str] = []

    @property
    def first(self) -> FakeSpinner:
        """Return the only spinner."""
        return self

    def wait_for(self, *, state: str) -> None:
        """Record the awaited state."""
        self.waited.append(state)


class FakeUploader:
    """A matched uploader: no drop box inside."""

    @property
    def first(self) -> FakeUploader:
        """Return the only match."""
        return self

    def wait_for(self, *, state: str) -> None:
        """Be visible."""

    def locator(self, selector: str) -> FakeUploader:
        """Look inside."""
        return self

    def count(self) -> int:
        """Find no drop box."""
        return 0


class FakeUploadPage(FakePage):
    """A page showing the chips of uploaded files."""

    def __init__(self, *chips: tuple[str, str]) -> None:
        """Show ``chips``."""
        super().__init__()
        self.chips = list(chips)
        self.spinner = FakeSpinner()
        self.given: list[Path] = []

    def locator(self, selector: str) -> FakeChips | FakeSpinner:
        """Return the chip names or the spinners."""
        found = {
            ui_screenshots.FILE_NAME: FakeChips(self.chips),
            ui_screenshots.UPLOAD_SPINNER: self.spinner,
        }
        return found[selector]

    def get_by_title(self, text: str, *, exact: bool = False) -> FakeChips:
        """Match titles whole if ``exact``, else any part, ignoring case."""
        return FakeChips(
            [
                chip
                for chip in self.chips
                if (chip[1] == text if exact else text.lower() in chip[1].lower())
            ]
        )

    def set_input_files(self, path: Path) -> None:
        """Record the file given to the uploader."""
        self.given.append(path)


def upload(monkeypatch: pytest.MonkeyPatch, page: FakeUploadPage, path: Path) -> None:
    driver = ui_screenshots.PlaywrightDriver(cast("Any", page), 1)
    monkeypatch.setattr(driver, "_element", lambda *_args: page)
    monkeypatch.setattr(driver, "_matches", lambda *_args: FakeUploader())
    driver.upload(target("label", "Drop"), path)


def test_upload_waits_for_a_shortened_file_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakeUploadPage(("zyggy_d...t_only.pdf", "zyggy_decklist_only.pdf"))
    path = Path("zyggy_decklist_only.pdf")
    upload(monkeypatch, page, path)
    assert page.given == [path]
    assert page.spinner.waited == ["hidden"]


def test_upload_ignores_a_chip_of_another_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakeUploadPage(("old_deck1.pdf", "old_deck1.pdf"))
    with pytest.raises(ui_screenshots.DriverError, match="Timeout"):
        upload(monkeypatch, page, Path("deck1.pdf"))


class FakeNames:
    """The visible texts a drop box page shows, matched as a locator does."""

    def __init__(self, texts: list[str]) -> None:
        """Match ``texts``."""
        self.texts = texts

    def or_(self, other: FakeNames) -> FakeNames:
        """Match either."""
        return FakeNames([*self.texts, *other.texts])

    def filter(self, *, visible: bool = True, has_text: str | None = None) -> FakeNames:
        """Keep the texts holding ``has_text``; every text is visible."""
        if has_text is None:
            return self
        return FakeNames([text for text in self.texts if has_text in text])

    @property
    def first(self) -> FakeNames:
        """Wait on the matches themselves."""
        return self

    def wait_for(self, *, state: str) -> None:
        """Time out when nothing matches."""
        if not self.texts:
            msg = "Timeout 1000ms exceeded."
            raise ui_screenshots.PlaywrightError(msg)

    def count(self) -> int:
        """Count the matches."""
        return len(self.texts)

    def all_inner_texts(self) -> list[str]:
        """Return the matches."""
        return self.texts


class FakeBoxPage(FakePage):
    """A page with the drop box: it names items, or alerts about a file."""

    def __init__(self, items: list[str], alerts: list[str]) -> None:
        """Show ``items`` and ``alerts`` after a file is given."""
        super().__init__()
        self.items = items
        self.alerts = alerts
        self.given: list[Path] = []

    def locator(self, selector: str) -> FakeBoxPage | FakeNames:
        """Return the alerts, or itself as the box and its parts."""
        if selector == ui_screenshots.ERROR_ALERT:
            return FakeNames(self.alerts)
        return self

    def get_by_text(self, text: str, *, exact: bool = False) -> FakeNames:
        """Return the items named ``text``."""
        return FakeNames([item for item in self.items if item == text])

    def count(self) -> int:
        """Say the box has its zone."""
        return 1

    def wait_for(self, *, state: str) -> None:
        """Be visible."""

    @property
    def first(self) -> FakeBoxPage:
        """Return the only box."""
        return self

    def set_input_files(self, path: Path) -> None:
        """Record the file given to the box."""
        self.given.append(path)


def give_box(monkeypatch: pytest.MonkeyPatch, page: FakeBoxPage, path: Path) -> None:
    driver = ui_screenshots.PlaywrightDriver(cast("Any", page), 1)
    monkeypatch.setattr(driver, "_matches", lambda *_args: page)
    driver.upload(target("key", "import_box"), path)


def test_upload_to_the_drop_box_waits_for_the_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakeBoxPage(["deck1.pdf"], [])
    give_box(monkeypatch, page, Path("deck1.pdf"))
    assert page.given == [Path("deck1.pdf")]


def test_upload_to_the_drop_box_fails_with_its_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakeBoxPage([], ["deck1.pdf is empty."])
    with pytest.raises(ui_screenshots.DriverError, match="is empty"):
        give_box(monkeypatch, page, Path("deck1.pdf"))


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
        *("upload", "wait_idle"),
        *("wait_for", "wait_idle"),
        "screenshot",
        *("click", "wait_idle"),
        "screenshot",
    ]
    assert driver.calls[0] == ("goto", f"{APP}/")
    assert ("click", target("button", "Import"), 1) in driver.calls
    assert ("fill", target("label", "Format"), "text") in driver.calls
    uploaded = next(call for call in driver.calls if call[0] == "upload")
    assert uploaded[2] == (fixtures / "deck1.txt").resolve()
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


class ImportDriver(FakeDriver):
    """A driver on a pretend app that walks through the import screens."""

    def __init__(
        self,
        *,
        screen: str = "import",
        after_read: str = "deck",
        pending: dict[str, list[bool]] | None = None,
        review_alert: str = "",
        dropdown: bool = False,
    ) -> None:
        """Go from ``screen`` to ``after_read``; ``pending`` rows await a pick.

        Each row lists its candidates: whether the app lets it be worn.
        """
        super().__init__()
        self.screen = screen
        self.after_read = after_read
        self.pending = dict(pending or {})
        self.alert = ""
        self.review_alert = review_alert
        self.dropdown = dropdown
        """The target choice screen asks for the new deck's format."""
        self.read_disabled = False
        self.create_fails = False
        """Creating the deck ends on the failure page, which shows the alert."""
        self.picked = False
        self.save_fails = False

    def _shown(self) -> set[tuple[str, str]]:
        buttons = {
            "import": [],
            "create_button": ["Create a new deck"],
            "import_button": ["Import as a new deck"],
            "radio": ["Continue"],
        }
        shown = {("button", name) for name in buttons.get(self.screen, [])}
        if self.screen == "import":
            shown.add(("key", "import_run"))
        if self.screen == "radio":
            shown.add(("text", "Create a new deck"))
        if self.dropdown and self.screen in ("create_button", "radio"):
            shown.add(("label", "Format"))
        if self.screen == "deck":
            shown.add(("tab", "Matchups"))
            if self.pending:
                shown.add(("text", "need the pick"))
            if self.pending or self.picked:
                shown |= {("key", f"leave_empty_{row}") for row in self.pending}
                shown.add(("key", "deck_edit_save"))
        return shown

    def is_visible(self, target: object) -> bool:
        """See what the screen has."""
        wanted = cast("Any", target)
        return (wanted.kind, wanted.value) in self._shown()

    def is_enabled(self, target: object) -> bool:
        """Enable what is shown; "Save" once nothing is pending."""
        value = cast("Any", target).value
        if value == "deck_edit_save" and self.pending:
            return False
        if value == "import_run" and self.read_disabled:
            return False
        return self.is_visible(target)

    def count(self, target: object) -> int:
        """Count a row's candidates."""
        value = cast("Any", target).value
        row = value.removeprefix("eq__").removesuffix("__")
        return len(self.pending.get(row, []))

    def click(self, target: object, nth: int) -> None:
        """Move on as the app would."""
        super().click(target, nth)
        match cast("Any", target).value:
            case "import_run":
                self.screen = self.after_read
                self.alert = self.review_alert
                if self.screen == "deck":
                    self._create()
            case "Create a new deck" if self.screen == "radio":
                pass
            case "Create a new deck" | "Import as a new deck" | "Continue":
                self._create()
            case "deck_edit_save" if self.save_fails:
                self.alert = "The deck changed."
            case "deck_edit_save":
                self.picked = False
            case value:
                row = value.removeprefix("eq__").removesuffix("__")
                if self.pending[row][nth]:
                    del self.pending[row]
                    self.picked = True
                    self.alert = ""
                else:
                    self.alert = f"{row} item {nth}\ndoesn't fit"

    def _create(self) -> None:
        """Create the new deck, or stay on its failure page."""
        self.screen = "failed" if self.create_fails else "deck"

    def wait_for(self, target: object, timeout: float) -> None:
        """Find only what the screen has."""
        if target != ui_screenshots.BANNER_TARGET and not self.is_visible(target):
            msg = "timeout"
            raise ui_screenshots.DriverError(msg)
        super().wait_for(target, timeout)

    def visible_alert_text(self) -> str:
        """Show the current alert."""
        return self.alert

    def actions(self) -> list[tuple[Any, ...]]:
        """Return the calls that act on the app, after the first load."""
        quiet = ("goto", "banner", "wait_idle", "screenshot")
        return [call for call in self.calls if call[0] not in quiet]


@pytest.fixture
def import_fixtures(checkout: Path) -> Path:
    folder = ui_screenshots.SCRIPT_DIR.parent / "tests" / "fixtures" / "fabrary"
    folder.mkdir(parents=True)
    (folder / "deck1.txt").write_bytes(b"line one\r\nline two\r\n")
    (folder / "deck1.pdf").write_bytes(b"pdf")
    (folder / "binary.pdf").write_bytes(b"\xff\x00")
    return folder.resolve()


IMPORT = {"do": "import_fixture", "text": "deck1.txt"}


def clicked(name: str, nth: int = 0) -> tuple[str, object, int]:
    return ("click", target("button", name), nth)


def imported() -> tuple[str, object, int]:
    return ("click", target("key", "import_run"), 0)


def picked(row: str, nth: int) -> tuple[str, object, int]:
    return ("click", target("key_prefix", f"eq__{row}__"), nth)


def saved() -> tuple[str, object, int]:
    return ("click", target("key", "deck_edit_save"), 0)


def test_import_fixture_sequence(import_fixtures: Path, tmp_path: Path) -> None:
    driver = ImportDriver(pending={"head": [True, True], "modular": [True]})
    run(driver, tmp_path, {**IMPORT, "pdf": "deck1.pdf"})
    assert driver.actions() == [
        ("upload", target("key", "import_box"), import_fixtures / "deck1.txt"),
        ("upload", target("key", "import_box"), import_fixtures / "deck1.pdf"),
        imported(),
        ("wait_for", target("tab", "Matchups"), 9),
        picked("head", 0),
        picked("modular", 0),
        saved(),
    ]
    # Every action is followed by a wait for the app.
    for number, call in enumerate(driver.calls[:-1]):
        if call[0] in ("fill", "upload", "click"):
            assert driver.calls[number + 1][0] == "wait_idle"


def test_import_fixture_pdf_alone(import_fixtures: Path, tmp_path: Path) -> None:
    driver = ImportDriver()
    run(driver, tmp_path, {"do": "import_fixture", "pdf": "deck1.pdf"})
    assert [call[0] for call in driver.actions()] == ["upload", "click", "wait_for"]


def test_import_fixture_choice_radio_shape(
    import_fixtures: Path, tmp_path: Path
) -> None:
    driver = ImportDriver(after_read="radio")
    run(driver, tmp_path, IMPORT)
    assert driver.actions()[2:4] == [
        ("click", target("text", "Create a new deck"), 0),
        clicked("Continue"),
    ]


@pytest.mark.parametrize(
    ("screen", "button"),
    [
        ("create_button", "Create a new deck"),
        ("import_button", "Import as a new deck"),
    ],
)
def test_import_fixture_choice_button_shapes(
    import_fixtures: Path, tmp_path: Path, screen: str, button: str
) -> None:
    driver = ImportDriver(after_read=screen)
    run(driver, tmp_path, IMPORT)
    assert driver.actions()[2] == clicked(button)
    assert driver.screen == "deck"


@pytest.mark.parametrize(
    ("screen", "before", "button"),
    [
        ("create_button", [], "Create a new deck"),
        ("radio", [("click", target("text", "Create a new deck"), 0)], "Continue"),
    ],
)
def test_import_fixture_picks_the_format(
    import_fixtures: Path,
    tmp_path: Path,
    screen: str,
    before: list[tuple[str, object, int]],
    button: str,
) -> None:
    driver = ImportDriver(after_read=screen, dropdown=True)
    run(driver, tmp_path, {**IMPORT, "format": "Living Legend"})
    expected = [
        *before,
        ("fill", target("label", "Format"), "Living Legend"),
        clicked(button),
    ]
    assert driver.actions()[2 : 2 + len(expected)] == expected


@pytest.mark.parametrize("screen", ["create_button", "radio"])
def test_import_fixture_format_dropdown_needs_the_field(
    import_fixtures: Path, tmp_path: Path, screen: str
) -> None:
    driver = ImportDriver(after_read=screen, dropdown=True)
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, IMPORT)
    message = ui_screenshots.NO_FORMAT
    assert str(error.value) == f"step 1 (import_fixture): {message}"
    assert driver.screen == screen


def test_import_fixture_format_without_a_dropdown_is_unused(
    import_fixtures: Path, tmp_path: Path
) -> None:
    driver = ImportDriver()
    run(driver, tmp_path, {**IMPORT, "format": "Living Legend"})
    assert "Living Legend" not in [call[-1] for call in driver.actions()]
    assert driver.screen == "deck"


@pytest.mark.parametrize("value", ["", 1])
def test_import_fixture_format_must_be_an_option_text(value: object) -> None:
    text = json.dumps({"steps": [{**IMPORT, "format": value}]})
    with pytest.raises(ui_screenshots.UsageError, match="format"):
        ui_screenshots.load_steps(text)


def test_import_fixture_tries_next_candidate(
    import_fixtures: Path, tmp_path: Path
) -> None:
    driver = ImportDriver(pending={"hands": [False, True, True]})
    run(driver, tmp_path, IMPORT)
    assert driver.actions()[-3:] == [picked("hands", 0), picked("hands", 1), saved()]
    refused = ImportDriver(pending={"hands": [False, False]})
    with pytest.raises(ui_screenshots.RunError) as error:
        run(refused, tmp_path, IMPORT)
    assert str(error.value) == "step 1 (import_fixture): hands item 1 doesn't fit"
    assert refused.actions()[-2:] == [picked("hands", 0), picked("hands", 1)]


@pytest.mark.parametrize(
    ("driver", "message"),
    [
        (ImportDriver(after_read="import"), "no deck page: timeout"),
        (
            ImportDriver(after_read="import", review_alert="Line 3: no such card"),
            "Line 3: no such card",
        ),
        (ImportDriver(pending={"elsewhere": [True]}), "'Save' is disabled"),
    ],
)
def test_import_fixture_fails_on_the_way(
    import_fixtures: Path, tmp_path: Path, driver: ImportDriver, message: str
) -> None:
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, IMPORT)
    assert str(error.value) == f"step 1 (import_fixture): {message}"
    assert saved() not in driver.actions()


def test_import_fixture_pick_not_saved(import_fixtures: Path, tmp_path: Path) -> None:
    driver = ImportDriver(pending={"hands": [True]})
    driver.save_fails = True
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, IMPORT)
    assert str(error.value) == "step 1 (import_fixture): The deck changed."


@pytest.mark.parametrize("alert", ["", "The file is too big."])
def test_import_fixture_import_disabled(
    import_fixtures: Path, tmp_path: Path, alert: str
) -> None:
    driver = ImportDriver()
    driver.read_disabled = True
    driver.alert = alert
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, IMPORT)
    message = alert or "'Import' is disabled"
    assert str(error.value) == f"step 1 (import_fixture): {message}"
    assert imported() not in driver.actions()


@pytest.mark.parametrize(
    ("alert", "message"),
    [("", "no deck page: timeout"), ("The review is stale.", "The review is stale.")],
)
def test_import_fixture_no_deck_page(
    import_fixtures: Path, tmp_path: Path, alert: str, message: str
) -> None:
    driver = ImportDriver(review_alert=alert)
    driver.create_fails = True
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, IMPORT)
    assert str(error.value) == f"step 1 (import_fixture): {message}"
    assert driver.actions()[-1] == imported()


def test_import_fixture_fails_outside_import_box(
    import_fixtures: Path, tmp_path: Path
) -> None:
    driver = ImportDriver(screen="deck")
    with pytest.raises(ui_screenshots.RunError) as error:
        run(driver, tmp_path, IMPORT)
    assert str(error.value) == "step 1 (import_fixture): open the import box first"
    assert driver.actions() == []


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
        json.dumps(
            {"steps": [{"do": "upload", "text": "x", "fixture": "../secret.pdf"}]}
        ),
        encoding="utf-8",
    )
    launch = FakeLaunch()
    assert ui_screenshots.main(run_args, launch=launch) == 2
    assert "step 1 (upload):" in capsys.readouterr().err
    assert launch.calls == []


@pytest.mark.parametrize("app", [[], ["--issue", "1", "--url", APP], ["--issue", "0"]])
def test_run_needs_exactly_one_app(app: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        ui_screenshots.main(["run", *app, "--steps", "s", "--out", "o"])
    assert stop.value.code == 2
