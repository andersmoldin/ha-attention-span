"""Nattens kontroll mot nya Home Assistant: vilka versioner den testar och ärendet den sköter."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from packaging.version import Version

from scripts import ha_issue, newest_ha

NOW = datetime(2026, 12, 20, tzinfo=UTC)
REPO = "owner/repo"


def _releases(*versions: str, age: timedelta = timedelta(days=10)) -> newest_ha.Releases:
    return {Version(version): NOW - age for version in versions}


def test_a_beta_is_newest_and_is_compared_with_the_release_before_it():
    tests = _releases("2026.11.0", "2026.11.3", age=timedelta(days=20))
    tests |= _releases("2026.12.0b0")

    assert newest_ha.to_test(tests, tests, NOW, []) == [
        {"version": "2026.12.0b0", "previous": "2026.11.3"}
    ]


def test_a_line_with_an_open_issue_is_tested_too():
    tests = {
        Version(version): NOW - timedelta(days=days)
        for version, days in {
            "2026.12.0": 9,
            "2026.12.4": 7,
            "2027.1.0b0": 5,
            "2027.1.0b1": 3,
        }.items()
    }

    assert newest_ha.to_test(tests, tests, NOW, ["2026.12", "2027.1"]) == [
        {"version": "2027.1.0b1", "previous": "2027.1.0b0"},
        {"version": "2026.12.4", "previous": "2026.12.0"},
    ]


@pytest.mark.parametrize("nights_later", [0, 1, 5])
def test_betas_that_no_night_could_test_are_part_of_the_changes(nights_later):
    tests = {
        Version("2026.12.0b4"): datetime(2026, 12, 1, 4, 16, tzinfo=UTC),
        Version("2026.12.0b5"): datetime(2026, 12, 2, 4, 16, tzinfo=UTC),
        Version("2026.12.0b6"): datetime(2026, 12, 2, 12, 2, tzinfo=UTC),
        Version("2026.12.0b7"): datetime(2026, 12, 2, 16, 36, tzinfo=UTC),
        Version("2026.12.0"): datetime(2026, 12, 3, 4, 10, tzinfo=UTC),
    }
    now = datetime(2026, 12, 3, 4, 17, tzinfo=UTC) + timedelta(days=nights_later)

    assert newest_ha.to_test(tests, tests, now, []) == [
        {"version": "2026.12.0", "previous": "2026.12.0b5"}
    ]


def test_a_test_package_that_lags_more_than_three_days_stops_the_run():
    tests = _releases("2026.11.0", age=timedelta(days=20)) | _releases("2026.12.0")

    fresh = tests | _releases("2026.12.1", age=timedelta(days=2))
    assert newest_ha.to_test(tests, fresh, NOW, [])[0]["version"] == "2026.12.0"

    stale = tests | _releases("2026.12.1", age=timedelta(days=4))
    with pytest.raises(SystemExit, match="stannade på 2026.12.0"):
        newest_ha.to_test(tests, stale, NOW, [])


class FakeGitHub:
    """GitHubs ärenden, så långt scripts/ha_issue.py använder dem genom gh."""

    def __init__(self) -> None:
        self.issues: list[dict] = []
        self.comments: list[str] = []

    def add(self, login: str, fields: dict) -> dict:
        issue = {
            "number": len(self.issues) + 1,
            "state": "open",
            "user": {"login": login},
            **fields,
        }
        self.issues.insert(0, issue)
        return issue

    def __call__(self, *args: str, body: dict | None = None) -> str:
        path = next(arg for arg in args if arg.startswith("repos/"))
        if "/releases/tags/" in path:
            return "Notes: https://rc.home-assistant.io/latest-release-notes\n"
        if path.endswith("/comments"):
            assert body is not None
            self.comments.append(body["body"])
            return "{}"
        if body is None:
            state = "open" if "state=open" in path else "all"
            return json.dumps([[i for i in self.issues if state in ("all", i["state"])]])
        if path.endswith("/issues"):
            return json.dumps(self.add(ha_issue.AUTHOR, body))
        (issue,) = (i for i in self.issues if path.endswith(f"/{i['number']}"))
        issue.update(body)
        return "{}"


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(ha_issue, "gh", fake)
    return fake


@pytest.fixture
def run(tmp_path):
    (tmp_path / "junit.xml").write_text(
        '<testsuites><testsuite><testcase classname="tests.test_rule" name="test_ok"/>'
        '<testcase classname="tests.test_rule" name="test_bad">'
        '<failure message="AttributeError: gone for @someone"/></testcase>'
        "</testsuite></testsuites>"
    )
    (tmp_path / "mypy.txt").write_text(
        "custom_components/attention_span/evaluation.py:147: error: Module has no attribute "
        '"gone"  [attr-defined]\nFound 1 error in 1 file (checked 12 source files)\n'
    )

    def make(version: str, previous: str, passed: bool) -> ha_issue.Run:
        return ha_issue.Run(version, previous, REPO, "abc", "RUN", passed, passed, tmp_path)

    return make


def test_the_issue_points_at_the_tests_the_code_and_the_changes(github, run):
    ha_issue.report(run("2026.12.0b0", "2026.11.3", False))

    (issue,) = github.issues
    assert issue["title"] == "AttentionSpan fungerar inte med Home Assistant 2026.12.0b0"
    assert issue["assignees"] == ["owner"]
    assert issue["labels"] == ["needs-triage"]
    body = issue["body"]
    assert "1 av 2 tester faller" in body
    assert "`tests.test_rule.test_bad`: `AttributeError: gone for @someone`" in body
    assert "/blob/abc/custom_components/attention_span/evaluation.py#L147" in body
    assert "https://github.com/home-assistant/core/releases/tag/2026.12.0b0" in body
    assert "https://rc.home-assistant.io/latest-release-notes" in body
    assert "https://github.com/home-assistant/core/compare/2026.11.3...2026.12.0b0" in body
    assert "## Det här kom efter 2026.11.3, till och med 2026.12.0b0" in body
    assert "(RUN)" in body


def test_a_line_keeps_one_issue_until_the_tests_pass(github, run):
    assert ha_issue.report(run("2026.12.0b0", "2026.11.3", True)) == "Allt går igenom."
    assert github.issues == []

    ha_issue.report(run("2026.12.0b0", "2026.11.3", False))
    ha_issue.report(run("2026.12.0b1", "2026.12.0b0", False))

    (issue,) = github.issues
    assert issue["title"].endswith("2026.12.0b1")
    # Ändringarna som kom med den första trasiga betan är kvar när en senare beta faller.
    assert "compare/2026.11.3...2026.12.0b0" in issue["body"]
    assert "compare/2026.12.0b0...2026.12.0b1" in issue["body"]

    # En annan linje rör inte ärendet, varken när den faller eller när den fungerar.
    ha_issue.report(run("2027.1.0b0", "2026.12.1", False))
    ha_issue.report(run("2027.1.0b0", "2026.12.1", True))
    assert [i["state"] for i in github.issues] == ["closed", "open"]
    github.comments.clear()

    for _ in range(2):
        ha_issue.report(run("2026.12.0", "2026.12.0b1", True))
    assert issue["state"] == "closed"
    assert len(github.comments) == 1


def test_a_reopened_issue_keeps_the_first_failure_until_the_tests_pass(github, run):
    ha_issue.report(run("2026.12.0b0", "2026.11.3", False))
    (issue,) = github.issues

    issue.update(state="closed", state_reason="completed")
    ha_issue.report(run("2026.12.0b1", "2026.12.0b0", False))
    assert issue["state"] == "open"
    assert "## Det här kom efter 2026.11.3, till och med 2026.12.0b0" in issue["body"]
    assert "compare/2026.11.3...2026.12.0b0" in issue["body"]

    issue.update(state="closed", state_reason="completed")
    ha_issue.report(run("2026.12.0b2", "2026.12.0b1", True))
    assert github.comments == []
    ha_issue.report(run("2026.12.0b3", "2026.12.0b2", False))
    assert "## Det här kom efter 2026.12.0b2, till och med 2026.12.0b3" in issue["body"]
    assert "2026.11.3" not in issue["body"]
    assert len(github.issues) == 1


def test_the_text_fits_in_an_issue_when_everything_fails(github, run, tmp_path):
    long = "x" * 1000
    case = f'<testcase classname="{long}" name="t"><failure message="{long}"/></testcase>'
    (tmp_path / "junit.xml").write_text(f"<testsuite>{case * 500}</testsuite>")
    error = f"custom_components/attention_span/evaluation.py:1: error: {long}\n"
    (tmp_path / "mypy.txt").write_text(error * 500)

    ha_issue.report(run("2026.12.0b0", "2026.11.3", False))
    ha_issue.report(run("2026.12.0b1", "2026.12.0b0", False))

    (issue,) = github.issues
    assert len(issue["body"]) < 65536
    assert "500 av 500 tester faller." in issue["body"]
    assert issue["body"].count(" till, se körningen.") == 2
    assert "compare/2026.11.3...2026.12.0b0" in issue["body"]


def test_a_closed_issue_is_opened_again_however_it_was_closed(github, run):
    ha_issue.report(run("2026.12.0b0", "2026.11.3", False))
    ha_issue.report(run("2026.12.0b1", "2026.12.0b0", True))
    ha_issue.report(run("2026.12.0b2", "2026.12.0b1", False))

    (issue,) = github.issues
    assert issue["state"] == "open"
    assert "## Det här kom efter 2026.12.0b1, till och med 2026.12.0b2" in issue["body"]

    issue.update(state="closed", state_reason="not_planned")
    ha_issue.report(run("2026.12.0b3", "2026.12.0b2", False))
    assert len(github.issues) == 1
    assert issue["state"] == "open"
    assert issue["title"].endswith("2026.12.0b3")


def test_an_issue_someone_else_wrote_is_left_alone(github, run):
    marker = "<!-- ha-nightly line=2026.12 first=2026.12.0b0 previous=2026.11.3 -->"
    foreign = github.add("someone", {"body": marker})

    ha_issue.report(run("2026.12.0b0", "2026.11.3", True))
    assert foreign["state"] == "open"

    ha_issue.report(run("2026.12.0b0", "2026.11.3", False))
    assert foreign["body"] == marker
    assert len(github.issues) == 2


def test_an_interrupted_run_shows_the_end_of_the_output(github, run, tmp_path):
    (tmp_path / "junit.xml").unlink()
    (tmp_path / "pytest.txt").write_text("ImportError while loading conftest\n")
    (tmp_path / "mypy.txt").write_text("INTERNAL ERROR\n")

    ha_issue.report(run("2026.12.0b0", "2026.11.3", False))

    (issue,) = github.issues
    assert "därför saknas listan över vilka som faller" in issue["body"]
    assert "innan något test hann falla" not in issue["body"]
    assert "ImportError while loading conftest" in issue["body"]
    assert "INTERNAL ERROR" in issue["body"]


def test_a_run_that_stopped_early_does_not_claim_to_have_run_every_test(github, run, tmp_path):
    (tmp_path / "pytest.txt").write_text("FAILED x\n!!!! Exit: aborting test run !!!!\n1 failed\n")

    ha_issue.report(run("2026.12.0b0", "2026.11.3", False))

    (issue,) = github.issues
    assert "1 tester faller, och fler kan göra det" in issue["body"]
    assert "`Exit: aborting test run`" in issue["body"]
