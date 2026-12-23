"""Offline contract tests for the single-origin web UI in ``src/static/``.

These read the shipped files, so they cover the security, editorial, and API contracts but
not visual behaviour, which is checked in a browser.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import httpx
import pytest

from src.api import create_app
from src.api.routes import JUDGEABLE_RUN_STATUSES, STATIC_DIR
from src.core.assets import ADVOCATE_ORDER, JUDGE_ORDER, load_models_config
from src.core.gate_b import GATE_B_CHECK_IDS, GATE_B_LEDGER_SUFFIX
from src.core.orchestrator import ACTIVE_AGENT_STATUSES, TERMINAL_RUN_STATUSES
from src.core.schemas import JudgeRuling
from src.scripts.validate_assets import participant_selections

CSP_SAFE_ASSETS = ("index.html", "app.js", "styles.css")

# Rule name -> (files it applies to, pattern, planted violation the rule must catch).
SCAN_RULES: dict[str, tuple[tuple[str, ...], str, str]] = {
    "innerHTML": (("index.html", "app.js"), r"\binnerHTML\b", "node.innerHTML = text;"),
    "outerHTML": (("index.html", "app.js"), r"\bouterHTML\b", "node.outerHTML = text;"),
    "insertAdjacentHTML": (
        ("index.html", "app.js"),
        r"\binsertAdjacentHTML\b",
        "node.insertAdjacentHTML('beforeend', text);",
    ),
    "document.write": (
        ("index.html", "app.js"),
        r"\bdocument\s*\.\s*write(ln)?\b",
        "document.write(text);",
    ),
    "eval": (("index.html", "app.js"), r"\beval\s*\(", "eval(text);"),
    "Function constructor": (("app.js",), r"\bnew\s+Function\b", "new Function(text);"),
    "markup parsers": (
        ("app.js",),
        r"\b(DOMParser|createContextualFragment|setHTMLUnsafe|parseHTMLUnsafe)\b",
        "new DOMParser().parseFromString(text, 'text/html');",
    ),
    "string timers": (("app.js",), r"\bset(Timeout|Interval)\s*\(\s*[\"'`]", "setTimeout('go()')"),
    "inline handler": (
        ("index.html", "app.js"),
        r"(?<![\w.])on(click|load|error|input|change|submit|toggle|mouse\w+|key\w+|focus)\s*=",
        '<button onclick="go()">',
    ),
    "inline style": (
        ("index.html",),
        r"<style\b|<[^>]*\sstyle\s*=",
        '<p style="color: red">',
    ),
    "javascript URL": (CSP_SAFE_ASSETS, r"javascript\s*:", '<a href="javascript:go()">'),
    "absolute URL": (CSP_SAFE_ASSETS, r"https?://", '<script src="https://cdn.test/x.js">'),
    "CSS import": (("styles.css",), r"@import\b", "@import 'theme.css';"),
    "CSS remote url": (("styles.css",), r"url\(\s*[\"']?(https?:|//|data:)", "url(//cdn.test/f)"),
    "majority": (CSP_SAFE_ASSETS, r"majority", "Majority: JUSTIFIED"),
    "consensus": (CSP_SAFE_ASSETS, r"consensus", "Consensus reached"),
    "combined verdict": (CSP_SAFE_ASSETS, r"combined[\s_-]*verdict", "Combined verdict"),
    "tally": (("index.html", "app.js"), r"\btally\b|vote[\s_-]*count", "Vote count: 2"),
    "mean latency": (
        CSP_SAFE_ASSETS,
        r"mean[\s_-]*(latency|ms)\b|average[\s_-]*latency",
        "Mean latency",
    ),
}


def _read_asset(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def _violates(rule: str, text: str) -> bool:
    return re.search(SCAN_RULES[rule][1], text, re.IGNORECASE) is not None


def _js_string_list(name: str) -> list[str]:
    match = re.search(rf"^const {name} = (\[.*?\]);", _read_asset("app.js"), re.M | re.S)
    assert match is not None, f"app.js has no literal string list named {name}."
    values = json.loads(match.group(1))
    assert all(isinstance(value, str) for value in values)
    return list(values)


class _PageParser(HTMLParser):
    """Collect every tag with its attributes, plus any inline script text."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.script_text = ""
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        self._in_script = tag == "script"

    def handle_endtag(self, tag: str) -> None:
        self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.script_text += data


@pytest.fixture()
def page() -> _PageParser:
    parser = _PageParser()
    parser.feed(_read_asset("index.html"))
    return parser


async def _get(path: str) -> httpx.Response:
    # Static files need no app state, so the lifespan (database, client) stays unopened.
    transport = httpx.ASGITransport(app=create_app(configure_app_logging=False))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


@pytest.mark.parametrize(
    ("path", "content_type", "filename"),
    [
        ("/", "text/html", "index.html"),
        ("/static/styles.css", "text/css", "styles.css"),
        ("/static/app.js", "text/javascript", "app.js"),
        ("/static/favicon.svg", "image/svg+xml", "favicon.svg"),
    ],
)
async def test_ui_files_are_served_with_correct_types(
    path: str, content_type: str, filename: str
) -> None:
    response = await _get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] == content_type
    assert response.content == (STATIC_DIR / filename).read_bytes()


@pytest.mark.parametrize(
    "path",
    [
        "/static/missing.js",
        "/static/",
        "/static/%2e%2e/api/app.py",
        "/static/..%2f..%2f.env.example",
        "/static/..%5c..%5c.env.example",
    ],
)
async def test_static_mount_serves_nothing_outside_its_directory(path: str) -> None:
    assert (await _get(path)).status_code == 404


@pytest.mark.parametrize("rule", SCAN_RULES)
def test_ui_source_contains_no_forbidden_pattern(rule: str) -> None:
    filenames, _, planted = SCAN_RULES[rule]
    assert _violates(rule, planted), f"Rule {rule!r} misses its own planted violation."
    for filename in filenames:
        assert not _violates(rule, _read_asset(filename)), f"{rule!r} found in {filename}."


def test_page_loads_only_same_origin_external_assets(page: _PageParser) -> None:
    scripts = [attrs for tag, attrs in page.tags if tag == "script"]
    assert [attrs.get("src") for attrs in scripts] == ["/static/app.js"]
    assert page.script_text.strip() == ""

    static_urls = {"/static/app.js", "/static/styles.css", "/static/favicon.svg"}
    linked = {
        value
        for _, attrs in page.tags
        for name, value in attrs.items()
        if name in {"src", "href", "action", "srcset", "data"} and value is not None
    }
    assert {url for url in linked if not url.startswith("#")} == static_urls
    for url in static_urls:
        assert (STATIC_DIR / Path(url).name).is_file()
    assert not any(name.startswith("on") for _, attrs in page.tags for name in attrs)


def test_script_and_page_agree_on_element_ids(page: _PageParser) -> None:
    ids = [attrs["id"] for _, attrs in page.tags if attrs.get("id")]
    assert len(ids) == len(set(ids)), "index.html repeats an element id."

    script = _read_asset("app.js")
    created_by_script = set(re.findall(r'\bid: "([\w-]+)"', script))
    looked_up = set(re.findall(r'\bbyId\("([\w-]+)"\)', script))
    assert looked_up
    assert looked_up <= set(ids) | created_by_script


def test_script_constants_match_the_backend() -> None:
    assert _js_string_list("ADVOCATE_ROLE_IDS") == list(ADVOCATE_ORDER)
    assert _js_string_list("JUDGE_ROLE_IDS") == list(JUDGE_ORDER)
    assert set(_js_string_list("TERMINAL_RUN_STATUSES")) == TERMINAL_RUN_STATUSES
    assert set(_js_string_list("JUDGEABLE_RUN_STATUSES")) == JUDGEABLE_RUN_STATUSES
    assert set(_js_string_list("ACTIVE_AGENT_STATUSES")) == ACTIVE_AGENT_STATUSES
    assert f'const GATE_B_LEDGER_SUFFIX = "{GATE_B_LEDGER_SUFFIX}";' in _read_asset("app.js")


def test_script_subscribes_to_every_event_and_labels_every_status_the_server_sends() -> None:
    server = (STATIC_DIR.parent / "core" / "orchestrator.py").read_text(encoding="utf-8")
    script = _read_asset("app.js")
    published = set(re.findall(r'"(run_status|agent_status|gate_b_result|run_terminal)"', server))
    assert set(_js_string_list("RUN_STREAM_EVENTS")) == published
    for status in {*re.findall(r'"(RUNNING_[A-Z0-9_]+)"', server), *TERMINAL_RUN_STATUSES}:
        assert re.search(rf"^  {status}: \"", script, re.M), f"{status} has no label."


def test_gate_b_control_states_its_cost_and_every_state_has_a_rendering(
    page: _PageParser,
) -> None:
    html = " ".join(_read_asset("index.html").split())
    assert "does not run yet" not in html
    assert "adds up to 7 model calls" in html
    assert "never changes a verdict" in html
    # The auditor shares a model with agents on every preset but diverse_panel.
    assert "a separate call (on most presets it uses the same model as some or all agents)" in html
    toggle = next(attrs for tag, attrs in page.tags if attrs.get("id") == "gate-b-toggle")
    assert toggle["aria-describedby"] == "gate-b-help"
    assert "checked" not in toggle  # The free preset is the default, and it starts with audits off.

    script = _read_asset("app.js")
    assert 'byId("gate-b-toggle").checked = byId("preset-select").value !== FREE_PRESET;' in script
    assert 'byId("preset-select").addEventListener("change", handlePresetChange);' in script
    assert "if (!state.gateBTouched) {" in script
    states = script[script.index("function gateBState") : script.index("function gateBSection")]
    named = set(re.findall(r'"(\w+)"(?=;| :)', states))
    assert {"off", "skipped", "failed", "passed", "flagged", "running", "waiting"} <= named
    # Rendered on passed judge and advocate cards, and on failed cards.
    assert script.count("gateBSection(session, card)") == 4
    for check_id in GATE_B_CHECK_IDS:
        assert re.search(rf"^  {check_id}: \"", script, re.M), f"{check_id} has no label."


def _js_function(name: str) -> str:
    match = re.search(rf"^(?:async )?function {name}\(.*?^}}", _read_asset("app.js"), re.M | re.S)
    assert match is not None, f"app.js has no function named {name}."
    return match.group(0)


def test_header_pill_and_past_runs_badge_show_gate_b_without_touching_verdicts() -> None:
    summary = _js_function("gateBSummary")
    for text in ("Gate B: OFF", "Gate B: auditing ${", " clean`", " flagged`", " unaudited`"):
        assert text in summary, f"The pill never shows {text!r}."
    # Counts of audits only: nothing about a verdict, and no single combined figure.
    assert not re.search(r"verdict|ruling|score|%|percent", summary, re.I)
    assert "gateBSummary(detail)" in _js_function("renderRunHeader")
    archive = _js_function("openArchive")
    assert "run.gate_b_enabled ?" in archive
    assert "gate_b_result" not in archive


def test_retry_audit_button_is_offered_only_for_a_failed_audit() -> None:
    script = _read_asset("app.js")
    # Everything after this guard is unreachable for passed and flagged audits.
    assert _js_function("auditRetryState").splitlines()[1].strip() == (
        'if (gateBState(detail, card) !== "failed") {'
    )
    assert script.count("{ audit: true }") == 1
    failed_branch = _js_function("gateBSection").split('if (status === "failed") {')[1]
    assert "{ audit: true }" in failed_branch.split("const flagged")[0]
    assert '"retry-audit"' in _js_function("requestRetry")
    paths = create_app(configure_app_logging=False).openapi()["paths"]
    assert "/api/runs/{run_id}/retry-audit/{role_id}" in paths


def test_judge_columns_follow_ruling_field_order_with_analysis_before_verdict() -> None:
    order = _js_string_list("JUDGE_SECTION_ORDER")
    assert order == list(JudgeRuling.model_fields)
    assert order.index("question_analysis") < order.index("verdict")


def test_judges_grid_has_three_equal_columns() -> None:
    rules = re.findall(r"\.judges-grid \{([^}]*)\}", _read_asset("styles.css"))
    assert any("repeat(3, minmax(0, 1fr))" in rule for rule in rules)


def test_two_versions_are_named_in_config_picker_header_and_past_runs(page: _PageParser) -> None:
    presets = load_models_config().data.presets
    assert presets["economy"].label == "Version 1 — Same LLM for all 7 participants"
    assert presets["diverse_panel"].label == "Version 2 — 7 Different LLMs, 1 per participant"

    declared = re.search(r"^const PRESET_VERSIONS = \{.*?^\};", _read_asset("app.js"), re.M | re.S)
    assert declared is not None
    rows = re.findall(r'(\w+): \{ name: "(Version \d)", llms: (\d) \}', declared.group(0))
    assert {name: (version, int(llms)) for name, version, llms in rows} == {
        name: (
            presets[name].label.split(" — ")[0],
            len({s.primary for s in participant_selections(presets[name]).values()}),
        )
        for name in ("economy", "diverse_panel")
    }
    # openrouter/free picks a model per call, so the free preset must not claim a single LLM.
    assert "neither version" in presets["free"].description
    assert "neither version" in presets["frontier_judges"].description

    ids = {attrs.get("id") for _, attrs in page.tags}
    assert "preset-version" in ids
    assert "versionCue(detail.preset_name, detail)" in _js_function("renderRunHeader")
    assert "versionCue(run.preset_name)" in _js_function("openArchive")
    assert "versionCue(name)" in _js_function("renderPresetDescription")
    # The cue counts models. It must never say anything about a verdict.
    assert not re.search(r"verdict|ruling|score|%|percent", _js_function("versionCue"), re.I)
