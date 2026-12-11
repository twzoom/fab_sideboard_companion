"""Browser screenshots of the app for the agent UI check.

``install`` downloads the headless Chromium pinned by the locked Playwright
version into the main checkout's git-ignored ``.tools/ms-playwright/``, which
issue worktrees share (``PLAYWRIGHT_BROWSERS_PATH``, when set, names another
folder). Run it once with
``uv run python scripts/ui_screenshots.py install``.

``run`` drives a local app on a test database through a JSON step file and
saves screenshots to a folder outside the repository:
``uv run python scripts/ui_screenshots.py run --issue N --steps FILE --out DIR``
(``--url http://localhost:PORT`` instead of ``--issue``). The file is
``{"steps": [...]}``. Each step's ``do`` is ``goto``, ``click``, ``fill``,
``upload`` (a fixture of ``tests/fixtures/fabrary/``), ``wait_for``,
``screenshot`` or ``import_fixture``, which creates a deck in the empty test
database through the app, from fixtures. The widget steps name their widget by
``button``, ``tab``, ``label``, ``text``, ``key`` or ``key_prefix``. The step
file is described in ``docs/ui_check.md``.
"""

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal, Protocol, Self
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from contextlib import AbstractContextManager

    from playwright.sync_api import Locator, Page

BROWSERS_VARIABLE = "PLAYWRIGHT_BROWSERS_PATH"
BROWSERS_SUBDIR = Path(".tools", "ms-playwright")
"""Where the browser is, below the main checkout."""
BROWSER = "chromium-headless-shell"
BROWSER_PATTERN = "chromium_headless_shell-*"
"""The folder Playwright makes for ``BROWSER``, one per build."""
INSTALL_COMMAND = "uv run python scripts/ui_screenshots.py install"
SCRIPT_DIR = Path(__file__).resolve().parent
FIXTURES_SUBDIR = Path("tests", "fixtures", "fabrary")

TEST_DB_BANNER = "Test database: emptied every time the app starts."
"""The app's own text (``ui/screens/startup.py``); a test keeps them equal."""
NOT_A_TEST_APP_REASON = "not an app on a test database (use pr-flow check <n>, or start it with `-- --test-db`)"
NOT_A_TEST_APP = f"{NOT_A_TEST_APP_REASON}; nothing was done"
"""The refusal of the first load; a later one names its step instead."""
LOCAL_HOSTS = ("localhost", "127.0.0.1")
NO_EXECUTABLE = "Executable doesn't exist"
"""Playwright's launch error when the pinned browser build is missing."""
OLD_SCREENSHOT = re.compile(r"\d{2,}-[a-z0-9_-]+\.png|error\.png")

DEFAULT_WIDTH = 1280
VIEWPORT_HEIGHT = 900
DEFAULT_TIMEOUT = 30.0
SETTLE_SECONDS = 0.5
"""How long the app must stay idle to count as settled."""
POLL_MILLISECONDS = 100
RESIZE_ATTEMPTS = 3
LOADOUT_ROWS = ("hands", "head", "chest", "arms", "legs", "modular")
"""The pending groups in the loadout's button keys (``ui/screens/loadout.py``)."""
WEB_APP = "html[data-busy]"
"""Only the web app marks its page so."""
STATUS_SCRIPT = "async () => (await fetch('/api/status')).json()"
NO_IMPORT_BOX = "open the import box first"
NO_FORMAT = (
    "the app asks for the new deck's format: give the step a 'format' field with "
    "the option to pick"
)

UPLOADER = '[data-testid="stFileUploader"]'
FILE_NAME = '[data-testid="stFileChipName"]'
UPLOAD_SPINNER = '[data-testid="stFileChipIconSpinner"]'
ERROR_ALERT = '[data-testid="stAlertContentError"]'
DROP_BOX = ".drop-box"
"""The zone of the Import Deck page's drop box (``ui/screens/drop_box.py``)."""
DROPDOWN_OPTION = '[role="listbox"] [role="option"]'
"""The entries of an open selectbox or multiselect (only those scrolled to)."""
OPTION_SCRIPT = """elements => elements.map(element => [
    element.dataset.key ?? null,
    element.innerText.trim(),
    Number(element.getAttribute('aria-setsize') ?? 0),
])"""
SELECT_KEY_PREFIX = "__select"
"""The multiselect's "Select all" and "Select N matches" entries."""
NEW_OPTION_KEY = "__creatable__"
"""The "Add: ..." entry of a widget that accepts new input."""
OPEN_MILLISECONDS = 1000
"""How long typing may take to open a dropdown before the arrow key is tried."""
SHOWN_MATCHES = 5
CHOICE_LABEL = "xpath=self::input[@type='checkbox' or @type='radio']/ancestor::label[1]"
BUSY_SCRIPT = """() => {
    const app = document.querySelector('[data-testid="stApp"]');
    // The web app marks itself (web/src/frame/Busy.tsx).
    if (!app) return document.documentElement.dataset.busy !== 'false';
    const busy = ['initial', 'running', 'rerunRequested', 'stopRequested'];
    return busy.includes(app.getAttribute('data-test-script-state'));
}"""
FIELD_SCRIPT = """element => [
    element.tagName,
    !!element.closest('[data-testid="stForm"]'),
    element.getAttribute('role') === 'combobox',
]"""
HIDDEN_HEIGHT_SCRIPT = """() => {
    const areas = document.querySelectorAll('[data-testid="stMain"], [data-scroll]');
    const hidden = [...areas].map(area => area.scrollHeight - area.clientHeight);
    return Math.max(0, ...hidden);
}"""


class CheckoutError(Exception):
    """There is no main checkout to hold the browser."""


class UsageError(Exception):
    """The command line, step file, output folder or target app can't be used."""


class DriverError(Exception):
    """The browser could not do what was asked."""


class RunError(Exception):
    """A run stopped; the message is the one line to show."""


# Step files

type TargetKind = Literal["button", "tab", "label", "text", "key", "key_prefix"]
type Action = Literal["click", "fill", "upload", "show"]

TARGET_KINDS: tuple[TargetKind, ...] = (
    "button",
    "tab",
    "label",
    "text",
    "key",
    "key_prefix",
)
EXACT_KINDS = ("button", "tab", "text")


@dataclass(frozen=True)
class Target:
    """A widget or text on the page, as a step names it."""

    kind: TargetKind
    value: str
    exact: bool = True

    def __str__(self) -> str:
        """Name the target in messages."""
        return f"{self.kind} {self.value!r}"


BANNER_TARGET = Target("text", TEST_DB_BANNER, exact=False)
PICK_NEEDED = Target("text", "need the pick", exact=False)
"""The saved deck's warning while its default loadout needs a pick."""


class _Step(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _TargetStep(_Step):
    """A step that names exactly one target."""

    button: str | None = Field(default=None, min_length=1)
    tab: str | None = Field(default=None, min_length=1)
    label: str | None = Field(default=None, min_length=1)
    text: str | None = Field(default=None, min_length=1)
    key: str | None = Field(default=None, min_length=1)
    key_prefix: str | None = Field(default=None, min_length=1)
    exact: bool | None = None

    def targets(self) -> list[Target]:
        """Return the targets the step names."""
        return [
            Target(kind, value, exact=self.exact is not False)
            for kind in TARGET_KINDS
            if (value := getattr(self, kind)) is not None
        ]

    @property
    def target(self) -> Target:
        """Return the step's one target."""
        return self.targets()[0]

    def target_count_allowed(self, count: int) -> bool:
        """Return whether the step may name ``count`` targets."""
        return count == 1

    @model_validator(mode="after")
    def _check_targets(self) -> Self:
        targets = self.targets()
        if not self.target_count_allowed(len(targets)):
            msg = (
                f"needs exactly one target of {', '.join(TARGET_KINDS)}; "
                f"got {len(targets)}"
            )
            raise ValueError(msg)
        if self.exact is not None and not any(t.kind in EXACT_KINDS for t in targets):
            msg = f"exact goes only with {', '.join(EXACT_KINDS)}"
            raise ValueError(msg)
        return self


class GotoStep(_Step):
    """Load a page of the app: a new Streamlit session."""

    do: Literal["goto"]
    path: str = "/"

    @model_validator(mode="after")
    def _check_path(self) -> Self:
        # Browsers read a backslash after the first slash like a second slash.
        if not self.path.startswith("/") or self.path.startswith(("//", "/\\")):
            msg = f"path must start with a single '/': {self.path!r}"
            raise ValueError(msg)
        return self


class ClickStep(_TargetStep):
    """Click the ``nth`` visible match of the target."""

    do: Literal["click"]
    nth: int = Field(default=0, ge=0)


class FillStep(_TargetStep):
    """Type ``value`` into a field and commit it."""

    do: Literal["fill"]
    value: str


class UploadStep(_TargetStep):
    """Give a file uploader one of the redacted fixtures."""

    do: Literal["upload"]
    fixture: str = Field(min_length=1)


class WaitForStep(_TargetStep):
    """Wait until the target is visible."""

    do: Literal["wait_for"]
    timeout: float | None = Field(default=None, gt=0)


class ScreenshotStep(_TargetStep):
    """Save the whole page, scrolled to the target first if there is one."""

    do: Literal["screenshot"]
    name: str = Field(pattern=r"^[a-z0-9_-]+$")

    def target_count_allowed(self, count: int) -> bool:
        """Return whether the step may name ``count`` targets: at most one."""
        return count <= 1


class ImportFixtureStep(_Step):
    """Create a deck from redacted fixtures, through the app's import box."""

    do: Literal["import_fixture"]
    text: str | None = Field(default=None, min_length=1)
    """The card list txt fixture given to the drop box."""
    pdf: str | None = Field(default=None, min_length=1)
    """The registration pdf fixture given to the drop box."""
    format: str | None = Field(default=None, min_length=1)
    """The option to pick when the app asks for the new deck's format."""

    def fixtures(self) -> list[str]:
        """Return the fixtures the step names."""
        return [name for name in (self.text, self.pdf) if name is not None]

    @model_validator(mode="after")
    def _check_fixtures(self) -> Self:
        if not self.fixtures():
            msg = "needs a text or a pdf fixture, or both"
            raise ValueError(msg)
        return self


type Step = (
    GotoStep
    | ClickStep
    | FillStep
    | UploadStep
    | WaitForStep
    | ScreenshotStep
    | ImportFixtureStep
)


class StepFile(BaseModel):
    """The content of a step file."""

    model_config = ConfigDict(extra="forbid")

    steps: list[Annotated[Step, Field(discriminator="do")]] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_names(self) -> Self:
        names: set[str] = set()
        for number, step in enumerate(self.steps, 1):
            if not isinstance(step, ScreenshotStep):
                continue
            if step.name in names:
                msg = f"step {number}: screenshot name {step.name!r} is used twice"
                raise ValueError(msg)
            names.add(step.name)
        return self


def load_steps(text: str) -> list[Step]:
    """Parse a step file; raise ``UsageError`` naming the first bad step."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        msg = f"the step file is not valid JSON: {error}"
        raise UsageError(msg) from error
    try:
        return StepFile.model_validate(data).steps
    except ValidationError as error:
        first = error.errors()[0]
        location = list(first["loc"])
        parts = []
        match location:  # ("steps", index, kind, field...)
            case ["steps", int(index), *rest]:
                kind = f" ({rest[0]})" if rest else ""
                parts.append(f"step {index + 1}{kind}")
                location = rest[1:]
        parts.extend(str(item) for item in location)
        parts.append(first["msg"].removeprefix("Value error, "))
        raise UsageError(": ".join(parts)) from error


# Files and the target app


def fixture_path(root: Path, name: str) -> Path:
    """Return the fixture ``name`` of the checkout ``root``.

    Raise ``UsageError`` for a path outside the fixtures or a missing file.
    """
    folder = (root / FIXTURES_SUBDIR).resolve()
    if Path(name).anchor:
        msg = f"fixture must be a name inside {folder}, not {name!r}"
        raise UsageError(msg)
    path = (folder / name).resolve()
    if not path.is_relative_to(folder):
        msg = f"fixture {name!r} is outside {folder}"
        raise UsageError(msg)
    if not path.is_file():
        msg = f"no fixture {name!r} in {folder}"
        raise UsageError(msg)
    return path


def check_out_dir(out: Path, script_dir: Path) -> Path:
    """Make ``out`` ready for screenshots and return it resolved.

    It must lie outside every git checkout at or above ``script_dir``. Earlier
    screenshots of this script in it are deleted, nothing else.
    """
    folder = out.resolve()
    for root in (script_dir, *script_dir.parents):
        if (root / ".git").exists() and folder.is_relative_to(root.resolve()):
            msg = f"--out must be outside the repository: {folder} is inside {root}"
            raise UsageError(msg)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.iterdir():
            if OLD_SCREENSHOT.fullmatch(old.name) and old.is_file():
                old.unlink()
    except OSError as error:
        msg = f"--out can't be used: {error}"
        raise UsageError(msg) from error
    return folder


class _AppRecord(BaseModel):
    """What ``pr-flow review`` records about a running app."""

    port: int = Field(gt=0, lt=65536)


def url_from_record(root: Path, number: int) -> str:
    """Return the URL of the issue's review app, from the main checkout ``root``."""
    record = root / ".claude" / "apps" / f"{number}.json"
    try:
        port = _AppRecord.model_validate_json(record.read_bytes()).port
    except (OSError, ValidationError) as error:
        msg = (
            f"no usable review app record {record}; "
            f"use pr-flow check {number}, or start the app with `-- --test-db`"
        )
        raise UsageError(msg) from error
    return f"http://127.0.0.1:{port}"


def local_url(url: str) -> str:
    """Return ``url`` as ``http://<local host>:<port>``; refuse anything else."""
    msg = f"--url must be http://localhost:<port> or http://127.0.0.1:<port>: {url!r}"
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise UsageError(msg) from error
    if (
        parts.scheme != "http"
        or parts.hostname not in LOCAL_HOSTS
        or not port
        or "@" in parts.netloc
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise UsageError(msg)
    return f"http://{parts.hostname}:{port}"


def origin(url: str) -> tuple[str, str | None, int]:
    """Return the scheme, host and port of an http ``url``."""
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or 80


# The browser


@dataclass(frozen=True)
class Option:
    """An entry of an open dropdown."""

    key: str | None
    """``None`` for an entry that is only a message ("No results")."""
    text: str
    total: int = 0
    """How many entries the list holds, also those not shown; 0 if unsaid."""


def choose_option(value: str, options: Sequence[Option]) -> int:
    """Return the index of the entry to pick for ``value``.

    That is the option whose text is ``value``. Else, in a list with an entry
    adding ``value`` as new input, the option equal to it ignoring case, or that
    entry; in any other list, the only option containing it (ignoring case).
    Never the entry selecting several options. Raise ``DriverError`` when none or
    several could be meant.
    """
    offered = [
        (index, option)
        for index, option in enumerate(options)
        if option.key is not None
        and option.key != NEW_OPTION_KEY
        and not option.key.startswith(SELECT_KEY_PREFIX)
    ]
    for index, option in offered:
        if option.text == value:
            return index
    for new_index, new in enumerate(options):
        if new.key == NEW_OPTION_KEY:  # a part of an option's text may be new
            wanted = value.casefold()
            equal = (i for i, option in offered if option.text.casefold() == wanted)
            return next(equal, new_index)
    matches = [
        (index, option)
        for index, option in offered
        if value.casefold() in option.text.casefold()
    ]
    # A long list is only partly shown: an unseen option may match too.
    partly = any(option.total > len(options) for option in options)
    if len(matches) == 1 and not partly:
        return matches[0][0]
    if matches or partly:
        shown = "; ".join(
            option.text for _, option in (matches or offered)[:SHOWN_MATCHES]
        )
        msg = (
            f"several options match {value!r} and none is exactly it ({shown}); "
            "give the option's whole text"
        )
        raise DriverError(msg)
    msg = f"no option matches {value!r} (not offered, or already picked)"
    raise DriverError(msg)


@dataclass(frozen=True)
class LocatorSpec:
    """How to find a target: the matched element, then a control inside it."""

    by: Literal["role", "label", "text", "css"]
    value: str
    role: Literal["button", "tab"] = "button"
    """Only for ``by="role"``."""
    exact: bool = True
    has_text: str | None = None
    """For ``css``: only elements holding exactly this text."""
    inner: str | None = None
    """The control to act on inside the element; the element if it has none."""


INNER_CONTROLS: dict[Action, str] = {
    "click": "button",
    "fill": "input, textarea",
    "upload": 'input[type="file"]',
}


def st_key_class(key: str) -> str:
    """Return ``key`` as Streamlit writes it in the class ``st-key-...``."""
    return re.sub(r"[^a-zA-Z0-9_-]", "-", key.strip())


def target_locator(target: Target, action: Action) -> LocatorSpec:
    """Describe how to find ``target`` for ``action``."""
    match target.kind:
        case "button" | "tab":
            return LocatorSpec(
                "role", target.value, role=target.kind, exact=target.exact
            )
        case "text":
            return LocatorSpec("text", target.value, exact=target.exact)
        case "label" if action == "upload":
            return LocatorSpec(
                "css", UPLOADER, has_text=target.value, inner=INNER_CONTROLS[action]
            )
        case "label":
            return LocatorSpec("label", target.value)
        case "key":
            css = f".st-key-{st_key_class(target.value)}"
        case "key_prefix":
            css = f'[class*="st-key-{st_key_class(target.value)}"]'
    return LocatorSpec("css", css, inner=INNER_CONTROLS.get(action))


class Driver(Protocol):
    """What a run needs of a browser. Failures raise ``DriverError``."""

    def goto(self, url: str) -> None:
        """Load ``url``."""
        ...

    def click(self, target: Target, nth: int) -> None:
        """Click the ``nth`` visible match."""
        ...

    def fill(self, target: Target, value: str) -> None:
        """Type ``value`` and commit it."""
        ...

    def upload(self, target: Target, path: Path) -> None:
        """Give an uploader or the drop box ``path``; wait until it shows it."""
        ...

    def wait_for(self, target: Target, timeout: float) -> None:
        """Wait until the target is visible."""
        ...

    def is_visible(self, target: Target) -> bool:
        """Return whether a match is visible now."""
        ...

    def is_enabled(self, target: Target) -> bool:
        """Return whether the first visible match is enabled now."""
        ...

    def count(self, target: Target) -> int:
        """Return the number of visible matches now."""
        ...

    def visible_alert_text(self) -> str:
        """Return the text of the visible error alerts, "" without one."""
        ...

    def web_status(self) -> dict[str, Any] | None:
        """Return the web app's status; `None` on the Streamlit app."""
        ...

    def current_url(self) -> str:
        """Return the page's URL, or that of a window it opened."""
        ...

    def wait_idle(self, timeout: float) -> None:
        """Wait until the app has stopped running for a moment."""
        ...

    def screenshot(self, path: Path, target: Target | None) -> None:
        """Save the whole page, scrolled to ``target`` first if given."""
        ...


@contextlib.contextmanager
def driver_errors(subject: str = "") -> Generator[None]:
    """Turn a Playwright error into a one-line ``DriverError``."""
    try:
        yield
    except PlaywrightError as error:
        reason = error.message.strip().partition("\n")[0]
        raise DriverError(f"{subject}: {reason}" if subject else reason) from error


class PlaywrightDriver:
    """The ``Driver`` of a Playwright page."""

    def __init__(self, page: Page, timeout: float) -> None:
        """Drive ``page``; ``timeout`` (seconds) bounds each wait."""
        self._page = page
        self._popups: list[Page] = []
        page.set_default_timeout(timeout * 1000)
        page.on("popup", self._opened)

    def _opened(self, popup: Page) -> None:
        self._popups.append(popup)

    def _matches(self, target: Target, action: Action) -> Locator:
        """Return the visible matches (``st.tabs`` keeps hidden ones around)."""
        spec = target_locator(target, action)
        match spec.by:
            case "role":
                found = self._page.get_by_role(
                    spec.role, name=spec.value, exact=spec.exact
                )
            case "label":
                found = self._page.get_by_label(spec.value, exact=spec.exact)
            case "text":
                found = self._page.get_by_text(spec.value, exact=spec.exact)
            case "css":
                found = self._page.locator(spec.value)
                if spec.has_text is not None:
                    found = found.filter(
                        has=self._page.get_by_text(spec.has_text, exact=True)
                    )
        return found.filter(visible=True)

    def _control(self, element: Locator, target: Target, action: Action) -> Locator:
        inner = target_locator(target, action).inner
        if inner is None:
            return element
        controls = element.locator(inner)
        return controls.first if controls.count() else element

    def _element(self, target: Target, action: Action, nth: int = 0) -> Locator:
        element = self._matches(target, action).nth(nth)
        element.wait_for(state="visible")
        return self._control(element, target, action)

    def goto(self, url: str) -> None:
        """Load ``url``."""
        with driver_errors():
            self._page.goto(url)

    def click(self, target: Target, nth: int) -> None:
        """Click the ``nth`` visible match."""
        with driver_errors(str(target)):
            element = self._element(target, "click", nth)
            if target.kind == "label":
                # Streamlit hides a checkbox's or radio's input: click its label.
                wrapper = element.locator(CHOICE_LABEL)
                if wrapper.count():
                    element = wrapper
            element.click()

    def fill(self, target: Target, value: str) -> None:
        """Type ``value`` and commit it, so the app sees it before the next step."""
        with driver_errors(str(target)):
            field = self._element(target, "fill")
            tag, in_form, combobox = field.evaluate(FIELD_SCRIPT)
            if combobox:
                try:
                    self._pick(field, value)
                except DriverError as error:
                    msg = f"{target}: {error}"
                    raise DriverError(msg) from error
                return
            field.fill(value)
            if tag == "TEXTAREA" or in_form:
                field.blur()  # (Ctrl+)Enter would also submit a surrounding form
            else:
                field.press("Enter")

    def _pick(self, field: Locator, value: str) -> None:
        """Pick the option for ``value`` in the dropdown of ``field``, close it."""
        options = self._page.locator(DROPDOWN_OPTION)
        # Typing opens the dropdown only in a field that has the focus already.
        field.focus()
        field.fill("")
        field.fill(value)
        try:
            options.first.wait_for(state="attached", timeout=OPEN_MILLISECONDS)
        except PlaywrightError:
            field.press("ArrowDown")
            options.first.wait_for(state="attached")
        self._page.wait_for_timeout(SETTLE_SECONDS * 1000)  # the list is filtered
        found = [Option(*entry) for entry in options.evaluate_all(OPTION_SCRIPT)]
        options.nth(choose_option(value, found)).click()
        # An open dropdown hides the rest of the page from the next step.
        field.blur()

    def upload(self, target: Target, path: Path) -> None:
        """Give an uploader or the drop box ``path``; wait until it shows it."""
        with driver_errors(str(target)):
            matched = self._matches(target, "upload").first
            matched.wait_for(state="visible")
            if matched.locator(DROP_BOX).count():
                self._give_box(matched, path)
                return
            self._element(target, "upload").set_input_files(path)
            # A long name is shown shortened; the title holds it whole.
            titled = self._page.get_by_title(path.name, exact=True)
            shown = self._page.locator(FILE_NAME).and_(titled)
            shown.filter(visible=True).first.wait_for(state="visible")
            self._page.locator(UPLOAD_SPINNER).first.wait_for(state="hidden")

    def _give_box(self, box: Locator, path: Path) -> None:
        """Give the drop box ``path``; fail with its message if it refuses it.

        The box lists no files itself: the app shows an item named after the
        file, or an error naming it.
        """
        box.locator(INNER_CONTROLS["upload"]).set_input_files(path)
        item = self._page.get_by_text(path.name, exact=True)
        refused = self._page.locator(ERROR_ALERT).filter(has_text=path.name)
        item.or_(refused).filter(visible=True).first.wait_for(state="visible")
        shown = refused.filter(visible=True)
        if shown.count():
            raise DriverError("\n".join(shown.all_inner_texts()))

    def wait_for(self, target: Target, timeout: float) -> None:
        """Wait until the target is visible."""
        with driver_errors(str(target)):
            self._matches(target, "show").first.wait_for(
                state="visible", timeout=timeout * 1000
            )

    def is_visible(self, target: Target) -> bool:
        """Return whether a match is visible now."""
        return self.count(target) > 0

    def is_enabled(self, target: Target) -> bool:
        """Return whether the first visible match is enabled now."""
        with driver_errors(str(target)):
            matches = self._matches(target, "click")
            if not matches.count():
                return False
            return self._control(matches.first, target, "click").is_enabled()

    def count(self, target: Target) -> int:
        """Return the number of visible matches now."""
        with driver_errors(str(target)):
            return self._matches(target, "show").count()

    def visible_alert_text(self) -> str:
        """Return the text of the visible error alerts, "" without one."""
        with driver_errors():
            alerts = self._page.locator(ERROR_ALERT).filter(visible=True)
            return "\n".join(alerts.all_inner_texts())

    def web_status(self) -> dict[str, Any] | None:
        """Return the web app's status; `None` on the Streamlit app."""
        with driver_errors():
            if not self._page.locator(WEB_APP).count():
                return None
            return self._page.evaluate(STATUS_SCRIPT)

    def current_url(self) -> str:
        """Return the page's URL, or that of a window it opened."""
        return (self._popups[-1] if self._popups else self._page).url

    def wait_idle(self, timeout: float) -> None:
        """Wait until the script has not been running for a settle period.

        The period matters: right after an action the run may not have started.
        """
        deadline = time.monotonic() + timeout
        idle_since: float | None = None
        while True:
            try:
                busy = self._page.evaluate(BUSY_SCRIPT)
            except PlaywrightError:  # the page is navigating
                busy = True
            now = time.monotonic()
            if busy:
                idle_since = None
            elif idle_since is None:
                idle_since = now
            elif now - idle_since >= SETTLE_SECONDS:
                return
            if now >= deadline:
                msg = f"the app was still busy after {timeout:g} s"
                raise DriverError(msg)
            with driver_errors():
                self._page.wait_for_timeout(POLL_MILLISECONDS)

    def screenshot(self, path: Path, target: Target | None) -> None:
        """Save the whole page: the viewport grows to the main area's height.

        Both apps scroll inner containers, so a full-page screenshot alone
        would stop at the viewport.
        """
        with driver_errors("" if target is None else str(target)):
            if target is not None:
                self._element(target, "show").scroll_into_view_if_needed()
            original = self._page.viewport_size or {
                "width": DEFAULT_WIDTH,
                "height": VIEWPORT_HEIGHT,
            }
            height = original["height"]
            try:
                for _ in range(RESIZE_ATTEMPTS):
                    hidden = self._page.evaluate(HIDDEN_HEIGHT_SCRIPT)
                    if hidden <= 0:
                        break
                    height += hidden
                    self._page.set_viewport_size(
                        {"width": original["width"], "height": height}
                    )
                    self._page.wait_for_timeout(SETTLE_SECONDS * 1000)
                self._page.screenshot(path=path, full_page=True, animations="disabled")
            finally:
                self._page.set_viewport_size(original)


@contextlib.contextmanager
def launch_driver(width: int, timeout: float) -> Generator[Driver]:
    """Start the headless browser and yield its driver."""
    with driver_errors():
        playwright = sync_playwright().start()
    try:
        with driver_errors():
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(
                viewport={"width": width, "height": VIEWPORT_HEIGHT}
            )
        yield PlaywrightDriver(page, timeout)
    finally:
        playwright.stop()  # closes the browser too


# Running the steps


def _check_origin(driver: Driver, url: str) -> None:
    current = driver.current_url()
    if origin(current) != origin(url):
        msg = f"the browser left the app: it is at {current}"
        raise DriverError(msg)


def _settle(driver: Driver, url: str, timeout: float) -> None:
    try:
        driver.wait_idle(timeout)
    except DriverError:
        _check_origin(driver, url)  # the better reason, when it applies
        raise
    _check_origin(driver, url)


def _load(driver: Driver, url: str, path: str, timeout: float) -> None:
    """Load a page of the app and refuse one without the test-database banner."""
    driver.goto(url + path)
    _check_origin(driver, url)
    try:
        driver.wait_for(BANNER_TARGET, timeout)
    except DriverError as error:
        raise RunError(NOT_A_TEST_APP) from error
    _settle(driver, url, timeout)


def _alert_failure(driver: Driver, otherwise: str) -> DriverError:
    """Return the error of an import: the visible alert's text, if there is one."""
    return DriverError(" ".join(driver.visible_alert_text().split()) or otherwise)


def _press(
    driver: Driver, url: str, timeout: float, target: Target, nth: int = 0
) -> None:
    driver.click(target, nth)
    _settle(driver, url, timeout)


def _pick_format(driver: Driver, url: str, timeout: float, option: str | None) -> None:
    """Pick the new deck's format, when the screen has the dropdown for it."""
    dropdown = Target("label", "Format")
    if not driver.is_visible(dropdown):
        return
    if option is None:
        raise DriverError(NO_FORMAT)
    driver.fill(dropdown, option)
    _settle(driver, url, timeout)


def _take_new_deck(
    driver: Driver, url: str, timeout: float, option_format: str | None
) -> None:
    """On the target choice screen, in any of its shapes, choose a new deck."""
    for name in ("Create a new deck", "Import as a new deck"):
        button = Target("button", name)
        if driver.is_visible(button):
            _pick_format(driver, url, timeout, option_format)
            _press(driver, url, timeout, button)
            return
    option = Target("text", "Create a new deck")
    go_on = Target("button", "Continue")
    if driver.is_visible(option) and driver.is_visible(go_on):
        _press(driver, url, timeout, option)
        _pick_format(driver, url, timeout, option_format)
        _press(driver, url, timeout, go_on)


def _resolve_loadout(driver: Driver, url: str, timeout: float) -> None:
    """Wear a candidate of each pending loadout group; never "Leave empty"."""
    for row in LOADOUT_ROWS:
        pending = Target("key", f"leave_empty_{row}")
        if not driver.is_visible(pending):
            continue
        candidates = Target("key_prefix", f"eq__{row}__")
        for nth in range(driver.count(candidates)):
            _press(driver, url, timeout, candidates, nth)
            if not driver.is_visible(pending):
                break
        else:
            raise _alert_failure(driver, f"no candidate of {row} can be worn")


def _pick_loadout(driver: Driver, url: str, timeout: float) -> None:
    """Answer the new deck's open loadout pick on its Deck tab and save."""
    _resolve_loadout(driver, url, timeout)
    save = Target("key", "deck_edit_save")
    if not driver.is_enabled(save):
        raise _alert_failure(driver, "'Save' is disabled")
    _press(driver, url, timeout, save)
    if driver.is_visible(save):
        raise _alert_failure(driver, "the loadout pick was not saved")


def _import_behind_the_app(step: ImportFixtureStep, status: dict[str, Any]) -> None:
    """Create a deck in the web app's test database (``scripts/import_fixture.py``)."""
    if status.get("database") != "test" or not status.get("path"):
        raise DriverError(NOT_A_TEST_APP_REASON)
    command = [sys.executable, str(SCRIPT_DIR / "import_fixture.py")]
    command += ["--db", status["path"]]
    for option, name in (("--text", step.text), ("--pdf", step.pdf)):
        if name is not None:
            command += [option, str(fixture_path(SCRIPT_DIR.parent, name))]
    if step.format is not None:
        command += ["--format", step.format]
    done = subprocess.run(
        command, check=False, capture_output=True, encoding="utf-8", errors="replace"
    )
    if done.returncode != 0:
        raise DriverError(" ".join(done.stderr.split()))


def _import_fixture(
    step: ImportFixtureStep, driver: Driver, url: str, timeout: float
) -> None:
    """Create a deck from the step's fixtures.

    In Streamlit through its import box, which must be open; behind the web
    app, which then shows its deck list.
    """
    status = driver.web_status()
    if status is not None:
        _import_behind_the_app(step, status)
        _load(driver, url, "/", timeout)
        return
    box = Target("key", "import_box")
    run = Target("key", "import_run")
    if not driver.is_visible(run):
        raise DriverError(NO_IMPORT_BOX)
    for name in step.fixtures():
        driver.upload(box, fixture_path(SCRIPT_DIR.parent, name))
        _settle(driver, url, timeout)
    if not driver.is_enabled(run):
        raise _alert_failure(driver, "'Import' is disabled")
    _press(driver, url, timeout, run)
    deck = Target("tab", "Matchups")
    if not driver.is_visible(deck):
        _take_new_deck(driver, url, timeout, step.format)
    try:
        driver.wait_for(deck, timeout)
    except DriverError as error:
        raise _alert_failure(driver, f"no deck page: {error}") from error
    if driver.is_visible(PICK_NEEDED):
        _pick_loadout(driver, url, timeout)


def _act(step: Step, driver: Driver, url: str, timeout: float) -> None:
    """Do a step that is not a screenshot, and wait for the app to settle."""
    match step:
        case GotoStep():
            _load(driver, url, step.path, timeout)
            return
        case ClickStep():
            driver.click(step.target, step.nth)
        case FillStep():
            driver.fill(step.target, step.value)
        case UploadStep():
            path = fixture_path(SCRIPT_DIR.parent, step.fixture)
            driver.upload(step.target, path)
        case WaitForStep():
            driver.wait_for(step.target, step.timeout or timeout)
        case ImportFixtureStep():
            _import_fixture(step, driver, url, timeout)
    _settle(driver, url, timeout)


def _failure(driver: Driver, out: Path, message: str) -> RunError:
    """Save ``error.png`` if the browser still can; return the error to raise."""
    with contextlib.suppress(DriverError, OSError):
        driver.screenshot(out / "error.png", None)
    return RunError(message)


def run_steps(
    steps: Sequence[Step], driver: Driver, out: Path, timeout: float, *, url: str
) -> list[Path]:
    """Load the app at ``url``, run ``steps`` and return the screenshots' paths.

    Raise ``RunError`` for an app that isn't on a test database, and for a
    failed step (after saving ``error.png``).
    """
    try:
        _load(driver, url, "/", timeout)
    except DriverError as error:
        raise _failure(driver, out, f"loading {url}: {error}") from error
    shots: list[Path] = []
    for number, step in enumerate(steps, 1):
        try:
            _check_origin(driver, url)
            if isinstance(step, ScreenshotStep):
                shot = out / f"{len(shots) + 1:02}-{step.name}.png"
                targets = step.targets()
                driver.screenshot(shot, targets[0] if targets else None)
                shots.append(shot)
                sys.stdout.write(f"{shot}\n")
            else:
                _act(step, driver, url, timeout)
        except RunError as error:  # a goto without the banner: no error.png of it
            msg = f"step {number} ({step.do}): {NOT_A_TEST_APP_REASON}"
            raise RunError(msg) from error
        except (DriverError, UsageError, OSError) as error:
            message = f"step {number} ({step.do}): {error}"
            raise _failure(driver, out, message) from error
    return shots


# Commands


def run_command(args: list[str], env: dict[str, str]) -> int:
    """Run ``args`` with ``env``, output inherited; return the exit code."""
    return subprocess.run(args, env=env, check=False).returncode


def checkout_root(start: Path) -> Path | None:
    """Return the nearest of ``start`` and its ancestors that is a main checkout.

    Its ``.git`` is a directory; an issue worktree's ``.git`` is a file, so a
    worktree below the main checkout finds that one.
    """
    for folder in (start, *start.parents):
        if (folder / ".git").is_dir():
            return folder
    return None


def browsers_path(start: Path, environ: Mapping[str, str]) -> Path:
    """Return the browser folder: from ``environ``, else the main checkout's.

    Raise ``CheckoutError`` when neither exists.
    """
    if value := environ.get(BROWSERS_VARIABLE):
        return Path(value)
    root = checkout_root(start)
    if root is None:
        msg = (
            f"no main checkout (a folder with a .git directory) at or above {start}; "
            f"set {BROWSERS_VARIABLE} to the browser folder"
        )
        raise CheckoutError(msg)
    return root / BROWSERS_SUBDIR


def browser_installed(path: Path) -> bool:
    """Return whether ``path`` holds an installed headless Chromium."""
    return any(folder.is_dir() for folder in path.glob(BROWSER_PATTERN))


def missing_browser_message(path: Path) -> str:
    """Say that ``path`` has no usable browser and how to install it."""
    return f"no browser in {path}; install it with: {INSTALL_COMMAND}"


def mark_tools_folder(directory: Path) -> None:
    """Give a new or empty ``.tools/`` its self-ignoring ``.gitignore``.

    ``setup_pango.py`` refuses a ``.tools/`` that holds files but not this
    marker, so a browser installed first must not leave it out.
    """
    if directory.is_dir() and any(directory.iterdir()):
        return
    directory.mkdir(parents=True, exist_ok=True)
    (directory / ".gitignore").write_text("*\n", encoding="utf-8")


def install(
    path: Path, *, force: bool, run: Callable[[list[str], dict[str, str]], int]
) -> int:
    """Install the browser into ``path``; return Playwright's exit code."""
    args = [sys.executable, "-m", "playwright", "install", BROWSER]
    if force:
        args.append("--force")
    code = run(args, {**os.environ, BROWSERS_VARIABLE: str(path)})
    if code != 0:
        sys.stderr.write(
            f"ui_screenshots: playwright install failed with exit code {code}\n"
        )
        return code
    sys.stdout.write(f"The browser is installed in {path}\n")
    return 0


def _report(message: str, code: int) -> int:
    sys.stderr.write(f"ui_screenshots: {message}\n")
    return code


def _read_steps(path: Path) -> list[Step]:
    """Load the step file and check its fixtures, before any browser starts."""
    try:
        steps = load_steps(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError) as error:
        msg = f"the step file can't be read: {error}"
        raise UsageError(msg) from error
    for number, step in enumerate(steps, 1):
        match step:
            case UploadStep():
                fixtures = [step.fixture]
            case ImportFixtureStep():
                fixtures = step.fixtures()
            case _:
                continue
        try:
            for name in fixtures:
                fixture_path(SCRIPT_DIR.parent, name)
        except UsageError as error:
            msg = f"step {number} ({step.do}): {error}"
            raise UsageError(msg) from error
    return steps


def _app_url(args: argparse.Namespace) -> str:
    """Return the URL of the app named by ``--url`` or ``--issue``."""
    if args.url is not None:
        return local_url(args.url)
    root = checkout_root(SCRIPT_DIR)
    if root is None:
        msg = f"no main checkout at or above {SCRIPT_DIR}; use --url"
        raise UsageError(msg)
    return url_from_record(root, args.issue)


def run_app(
    args: argparse.Namespace,
    launch: Callable[[int, float], AbstractContextManager[Driver]],
) -> int:
    """Handle ``run``; return a process exit code.

    Raise ``UsageError`` or ``CheckoutError`` for what stops it before the
    browser starts.
    """
    steps = _read_steps(args.steps)
    url = _app_url(args)
    browsers = browsers_path(SCRIPT_DIR, os.environ)
    if not browser_installed(browsers):
        return _report(missing_browser_message(browsers), 2)
    out = check_out_dir(args.out, SCRIPT_DIR)
    os.environ[BROWSERS_VARIABLE] = str(browsers)  # read when Playwright starts
    try:
        with launch(args.width, args.timeout) as driver:
            shots = run_steps(steps, driver, out, args.timeout, url=url)
    except DriverError as error:  # the browser itself did not start
        if NO_EXECUTABLE in str(error):
            return _report(missing_browser_message(browsers), 2)
        return _report(f"the browser failed: {error}", 1)
    except RunError as error:
        return _report(str(error), 1)
    sys.stdout.write(f"Done: {len(steps)} steps, {len(shots)} screenshots in {out}\n")
    return 0


def positive_int(value: str) -> int:
    """Parse a positive whole number for argparse."""
    number = int(value)
    if number <= 0:
        raise ValueError(value)
    return number


def positive_float(value: str) -> float:
    """Parse a positive number for argparse."""
    number = float(value)
    if not number > 0:
        raise ValueError(value)
    return number


def main(
    argv: list[str] | None = None,
    *,
    run: Callable[[list[str], dict[str, str]], int] = run_command,
    launch: Callable[[int, float], AbstractContextManager[Driver]] = launch_driver,
) -> int:
    """Run a command; return a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    install_parser = commands.add_parser("install", help="install the browser")
    install_parser.add_argument("--force", action="store_true", help="reinstall")
    run_parser = commands.add_parser("run", help="run a step file against the app")
    app = run_parser.add_mutually_exclusive_group(required=True)
    app.add_argument("--issue", type=positive_int, help="the issue's review app")
    app.add_argument("--url", help="a local app on a test database")
    run_parser.add_argument("--steps", type=Path, required=True, help="step file")
    run_parser.add_argument(
        "--out", type=Path, required=True, help="screenshot folder, outside the repo"
    )
    run_parser.add_argument("--width", type=positive_int, default=DEFAULT_WIDTH)
    run_parser.add_argument(
        "--timeout",
        type=positive_float,
        default=DEFAULT_TIMEOUT,
        help="seconds to wait per step",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run_app(args, launch)
        path = browsers_path(SCRIPT_DIR, os.environ)
    except (CheckoutError, UsageError) as error:
        return _report(str(error), 2)
    if not os.environ.get(BROWSERS_VARIABLE):
        mark_tools_folder(path.parent)
    return install(path, force=args.force, run=run)


if __name__ == "__main__":
    sys.exit(main())
