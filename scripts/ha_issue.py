"""Ärendet om att AttentionSpan inte fungerar i en ny Home Assistant: ett per versionslinje.

    scripts/ha_issue.py lines     skriv ut versionslinjerna som har ett öppet ärende
    scripts/ha_issue.py report    öppna, uppdatera eller stäng ärendet efter en körning

Ärendet känns igen på en dold märkning i texten, och bara om arbetsflödet självt skrev det.
report läser körningen ur miljövariablerna i .github/workflows/ha-nightly.yml.
"""

import json
import os
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass

AUTHOR = "github-actions[bot]"
LABEL = "needs-triage"
CORE = "https://github.com/home-assistant/core"
MARKER = re.compile(r"<!-- ha-nightly line=(\S+)(?: first=(\S+) previous=(\S+))? -->")
NOTES = re.compile(r"https://(?:rc\.home-assistant\.io/|www\.home-assistant\.io/blog/)[^\s)]+")
MYPY_ERROR = re.compile(r"^([^:\n]+):(\d+): error: (.+)$", re.MULTILINE)
# Pytests rad när den slutar i förtid, som testpaketet gör när en omstart inte stängs av rent.
ABORTED = re.compile(r"^!+ (.+?) !+$", re.MULTILINE)
# GitHub tar emot 65536 tecken. Texten har högst två listor, och resten av den är kort.
MAX_LIST = 25_000
MAX_MESSAGE = 250
TAIL_LINES = 30


@dataclass
class Run:
    version: str
    previous: str
    repo: str
    sha: str
    url: str
    tests_passed: bool
    mypy_passed: bool
    output: pathlib.Path

    @property
    def line(self) -> str:
        return ".".join(self.version.split(".")[:2])

    @property
    def passed(self) -> bool:
        return self.tests_passed and self.mypy_passed

    def read(self, name: str) -> str:
        path = self.output / name
        return path.read_text(errors="replace") if path.exists() else ""


def gh(*args: str, body: dict | None = None) -> str:
    command = ["gh", *args, *(["--input", "-"] if body is not None else [])]
    return subprocess.run(
        command,
        input=None if body is None else json.dumps(body),
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    ).stdout


def our_issues(repo: str, state: str) -> dict[str, dict]:
    """Arbetsflödets ärenden per versionslinje."""
    # Filtrera på upphovet här och inte i frågan: vem som helst kan skriva märkningen.
    pages = json.loads(
        gh("api", "--paginate", "--slurp", f"repos/{repo}/issues?state={state}&per_page=100")
    )
    found: dict[str, dict] = {}
    for issue in (issue for page in pages for issue in page):
        marker = MARKER.search(issue["body"] or "")
        if marker and issue["user"]["login"] == AUTHOR:
            known = found.get(marker[1])
            # Listan börjar med det nyaste; ett öppet går före ett stängt.
            if known is None or (known["state"] == "closed" and issue["state"] == "open"):
                found[marker[1]] = issue
    return found


def code(text: str) -> str:
    """Texten som kod på en rad, så att inget i den blir en länk eller nämner någon."""
    text = " ".join(text.replace("`", "'").split())
    return f"`{text[: MAX_MESSAGE - 1]}…`" if len(text) > MAX_MESSAGE else f"`{text}`"


def rows(items: list[str]) -> list[str]:
    shown: list[str] = []
    size = 0
    for item in items:
        size += len(item) + 1
        if size > MAX_LIST:
            return [*shown, f"- … och {len(items) - len(shown)} till, se körningen."]
        shown.append(item)
    return shown


def tail(text: str) -> list[str]:
    lines = [line[:MAX_MESSAGE] for line in text.replace("```", "'''").splitlines()]
    return ["```text", *(lines[-TAIL_LINES:] or ["(ingen utskrift)"]), "```"]


def failing_tests(run: Run) -> list[str]:
    if run.tests_passed:
        return ["Alla tester går igenom. Det är typkontrollen (mypy) som faller, se ovan."]
    interrupted = "Testerna avbröts innan något test hann falla."
    try:
        cases = list(ET.fromstring(run.read("junit.xml")).iter("testcase"))
    except ET.ParseError:
        cases = []
        interrupted = "Testerna avbröts, och därför saknas listan över vilka som faller."
    failed = []
    for case in cases:
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is not None:
            name = ".".join(filter(None, (case.get("classname"), case.get("name"))))
            failed.append(f"- {code(name)}: {code(problem.get('message') or 'fel')}")
    if failed:
        summary = f"{len(failed)} av {len(cases)} tester faller."
        if aborted := ABORTED.search(run.read("pytest.txt")):
            summary = (
                f"{len(failed)} tester faller, och fler kan göra det: körningen avbröts i "
                f"förtid med {code(aborted[1])}."
            )
        return [summary, "", *rows(failed)]
    return [f"{interrupted} Slutet av utskriften:", "", *tail(run.read("pytest.txt"))]


def causes(run: Run) -> list[str]:
    if run.mypy_passed:
        return [
            "Typkontrollen (mypy) hittar inget borttaget eller ändrat namn. Då har troligen "
            "beteendet ändrats, se testerna och ändringarna."
        ]
    output = run.read("mypy.txt")
    errors = [
        f"- [`{path}:{number}`](https://github.com/{run.repo}/blob/{run.sha}/{path}#L{number}): "
        f"{code(message)}"
        for path, number, message in MYPY_ERROR.findall(output)
        if path.startswith("custom_components/")
    ]
    if errors:
        return [
            "Här stämmer integrationen inte längre med Home Assistant, enligt typkontrollen "
            "(mypy):",
            "",
            *rows(errors),
        ]
    return ["Typkontrollen (mypy) avbröts. Slutet av utskriften:", ""] + tail(output)


def release_notes(version: str) -> str:
    """Länkarna till versionens egna anteckningar, även om de inte går att läsa just nu."""
    page = f"[{version} på GitHub]({CORE}/releases/tag/{version})"
    try:
        text = gh("api", f"repos/home-assistant/core/releases/tags/{version}", "--jq", ".body")
    except subprocess.CalledProcessError:
        return page
    notes = NOTES.search(text)
    return f"{page}, [release notes]({notes[0]})" if notes else page


def changes(version: str, previous: str) -> list[str]:
    return [
        f"- Nyheter: {release_notes(version)}",
        f"- Alla ändringar: [{previous} → {version}]({CORE}/compare/{previous}...{version})",
    ]


def issue_body(run: Run, first: str, previous: str) -> str:
    """Ärendets text. first är versionen som först föll och previous den som den jämförs med."""
    parts = [
        f"<!-- ha-nightly line={run.line} first={first} previous={previous} -->",
        f"AttentionSpan klarar inte testerna mot Home Assistant {run.version}. "
        f"[Körningen]({run.url})",
        "",
        "## Trolig orsak",
        "",
        *causes(run),
        "",
        f"## Det här kom efter {previous}, till och med {first}",
        "",
        *changes(first, previous),
    ]
    if run.version != first:
        parts += [
            "",
            f"Felet finns kvar i {run.version}:",
            "",
            *changes(run.version, run.previous),
        ]
    parts += [
        "",
        "## Tester som faller",
        "",
        *failing_tests(run),
        "",
        "---",
        "Texten uppdateras varje natt, och ärendet stängs av sig självt när testerna går igenom.",
    ]
    return "\n".join(parts)


def report(run: Run) -> str:
    """Öppna, uppdatera eller stäng linjens ärende och berätta vad som gjordes."""
    issues = f"repos/{run.repo}/issues"
    issue = our_issues(run.repo, "all").get(run.line)
    is_open = issue is not None and issue["state"] == "open"

    if run.passed:
        if issue is None:
            return "Allt går igenom."
        number = issue["number"]
        body = MARKER.sub(f"<!-- ha-nightly line={run.line} -->", issue["body"], count=1)
        if not is_open:
            if body != issue["body"]:
                gh("api", "-X", "PATCH", f"{issues}/{number}", body={"body": body})
            return "Allt går igenom."
        comment = f"Testerna går igenom med Home Assistant {run.version}. [Körningen]({run.url})"
        gh("api", f"{issues}/{number}/comments", body={"body": comment})
        gh(
            "api",
            "-X",
            "PATCH",
            f"{issues}/{number}",
            body={"body": body, "state": "closed", "state_reason": "completed"},
        )
        return f"Allt går igenom. Stängde #{number}."

    title = f"AttentionSpan fungerar inte med Home Assistant {run.version}"
    if issue is None:
        body = {
            "title": title,
            "body": issue_body(run, run.version, run.previous),
            "assignees": [run.repo.split("/")[0]],
            "labels": [LABEL],
        }
        created = json.loads(gh("api", issues, body=body))
        return f"Öppnade #{created['number']}."

    number = issue["number"]
    first, previous = run.version, run.previous
    if (marker := MARKER.search(issue["body"])) and marker[2]:
        first, previous = marker[2], marker[3]
    gh(
        "api",
        "-X",
        "PATCH",
        f"{issues}/{number}",
        body={"title": title, "body": issue_body(run, first, previous), "state": "open"},
    )
    return f"Uppdaterade #{number}." if is_open else f"Öppnade #{number} igen."


def main() -> None:
    env = os.environ
    repo = env["GITHUB_REPOSITORY"]
    if sys.argv[1:] == ["lines"]:
        print(*our_issues(repo, "open"))
    elif sys.argv[1:] == ["report"]:
        run = Run(
            version=env["HA"],
            previous=env["HA_PREVIOUS"],
            repo=repo,
            sha=env["GITHUB_SHA"],
            url=f"{env['GITHUB_SERVER_URL']}/{repo}/actions/runs/{env['GITHUB_RUN_ID']}",
            tests_passed=env["TESTS"] == "success",
            mypy_passed=env["MYPY"] == "success",
            output=pathlib.Path(env["RUNNER_TEMP"]),
        )
        done = report(run)
        print(done if run.passed else f"::warning title=Home Assistant {run.version}::{done}")
    else:
        sys.exit("Användning: scripts/ha_issue.py lines|report")


if __name__ == "__main__":
    main()
