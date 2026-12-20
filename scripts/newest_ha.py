"""Skriv ut vilka Home Assistant som natten ska testa mot, som JSON.

Alltid den nyaste, betor inräknade, och dessutom den senaste i varje versionslinje som
anges som argument (linjerna med ett öppet ärende, så att de kan stängas när det fungerar):

    scripts/newest_ha.py 2026.12
    [{"version": "2027.1.0b0", "previous": "2026.12.4"}, {"version": "2026.12.4", ...}]

previous är den nyaste lägre versionen som redan fanns vid nattkörningen innan versionen
kom, så att ändringarna emellan täcker även betor som ingen natt hann testa. NIGHTLY är
tiden i .github/workflows/ha-nightly.yml.

Avbryter om testpaketet har slutat följa med Home Assistant: då är «nyast» inte nyast.
"""

import json
import sys
import urllib.request
from datetime import UTC, datetime, time, timedelta

from packaging.version import Version

GRACE = timedelta(days=3)
NIGHTLY = time(4, 17)

type Releases = dict[Version, datetime]


def releases(package: str) -> Releases:
    """Paketets versioner på PyPI och när de kom, utan tillbakadragna."""
    with urllib.request.urlopen(f"https://pypi.org/pypi/{package}/json", timeout=30) as resp:
        data = json.load(resp)["releases"]
    return {
        Version(version): datetime.fromisoformat(files[0]["upload_time_iso_8601"])
        for version, files in data.items()
        if files and not files[0]["yanked"]
    }


def line(version: Version) -> str:
    return f"{version.major}.{version.minor}"


def previous(tests: Releases, version: Version) -> Version:
    """Den nyaste lägre versionen som en natt kan ha testat innan den här kom."""
    uploaded = tests[version]
    night = datetime.combine(uploaded, NIGHTLY, UTC)
    if night > uploaded:
        night -= timedelta(days=1)
    return max(v for v in tests if v < version and tests[v] < night)


def to_test(tests: Releases, core: Releases, now: datetime, lines: list[str]) -> list[dict]:
    """Versionerna att testa, var och en med den version den ska jämföras med."""
    newest = max(tests)
    missed = [v for v, uploaded in core.items() if v > newest and now - uploaded > GRACE]
    if missed:
        sys.exit(
            f"pytest-homeassistant stannade på {newest}, men Home Assistant {max(missed)} finns"
        )
    versions = {newest}
    for wanted in lines:
        versions.add(max(v for v in tests if line(v) == wanted))
    return [
        {"version": str(v), "previous": str(previous(tests, v))}
        for v in sorted(versions, reverse=True)
    ]


if __name__ == "__main__":
    print(
        json.dumps(
            to_test(
                releases("pytest-homeassistant"),
                releases("homeassistant"),
                datetime.now(UTC),
                sys.argv[1:],
            )
        )
    )
