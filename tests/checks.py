"""Common checks for the isolated Blood workspaces (Python standard library only)."""

import json
import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
GRAPHQL = "f5f2c9b95fd5315c3f3ade92e078b600c3786c38"
GRAPHQL_HASH = "blake3:f595100009a08b7903a093cd1a425aa065728d92e88451640a7cbb1dafca27af"
SERVER_GRAPHQL = "95299a033f2f51950d8b1d82413a66bfbc24420e"
BLOOD_REV = "aca318dd3399d2e5fd63f1c4ac201eb34419c615"
HTTP_HASHES = {
    "http": "blake3:2bba78ea0e5668219b7c3b3cf3ec53b2b4b722baf3abffbf81cb9bfa3f2c4ba2",
    "schedule": "blake3:55e17b3475c7b70dd1545d79f9794cc14362ebdd2c1f3b3d2cac5577b8d0fa9a",
    "tls": "blake3:2197276542d1a673e59b91ff6c6868edadd8310c4cd2d654ce5e3e87b24f7def",
    "tls.io": "blake3:388f5e9fff997bec8a75a5bb8b56e900a03917fae84067d6526769357aa29368",
}


class CheckError(RuntimeError):
    """A failed acceptance check or external command."""


def require(condition, message):
    if not condition:
        raise CheckError(message)


def check_http_dep(package, label):
    name = package["name"]
    require(name in HTTP_HASHES and package["rev"] == BLOOD_REV and
            package["path"] == "pkg/" + name.replace(".", "/") and package["hash"] == HTTP_HASHES[name],
            f"{label}: wrong HTTP dependency {name}")


@contextmanager
def rejected(message):
    """Negative controls must fail for the intended reason."""
    try:
        yield
    except CheckError as error:
        if message not in str(error):
            raise
    else:
        raise CheckError(f"Expected rejection containing {message!r}")


def diagnostics(output):
    """Keep failures readable amid compiler advice and passing test cases."""
    try:
        report = json.loads(output)
    except ValueError:
        return output
    messages = [f"{f['def_name']}: {f['message']}" for f in report.get("findings", [])
                if f["severity"] != "advice"]
    messages.extend(f"{r['name']}: {r['why']}" for r in report.get("refusals", []))
    for choice in report.get("choices", []):
        observation = choice.get("observation") or {}
        if observation.get("detail"):
            messages.append(f"{choice['name']}: {observation['detail'].strip()}")
    return "\n".join(messages) or output


def run(directory, *args, env=None):
    # Blood leaves publication locks in TMPDIR even for disposable workspaces.
    with TemporaryDirectory() as temp:
        environment = dict(os.environ if env is None else env, TMPDIR=temp)
        result = subprocess.run(args, cwd=directory, env=environment, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        output = result.stdout
        if args[:2] == ("blood", "--json"):
            output = diagnostics(output)
        raise CheckError(f"{directory.name} / {' '.join(args)} failed\n{output}{result.stderr}")
    return result.stdout


def blood_json(directory, *args, env=None):
    output = run(directory, "blood", "--json", *args, env=env)
    result = json.loads(output)
    if result.get("ok") is False:
        raise CheckError(f"{directory.name} / {' '.join(args)} failed: {output}")
    return result


def fetch_locked(directory, label):
    """Prime the Git mirrors too. A shallow mirror can lack the server's older blobs."""
    lock = directory / "package.lock"
    original = lock.read_bytes()
    try:
        run(directory, "blood", "pkg", "fetch", "--offline")
    except CheckError:
        print(f"Fetching {label} packages", flush=True)
        run(directory, "blood", "pkg", "fetch")
    require(lock.read_bytes() == original, f"{label}: fetch changed the lockfile")


def cache_packages(directory, cache):
    # Blood's content-addressed files are read-only. Add only missing hashes.
    for package in (directory / ".blood/pkgs").iterdir():
        target = cache / package.name
        if not target.exists():
            shutil.copytree(package, target)


def offline_lock(directory, env=None):
    """Run only on disposable copies. Even an unsuccessful relock can write a file."""
    lock = directory / "package.lock"
    original = lock.read_bytes()
    result = blood_json(directory, "pkg", "lock", "--offline", env=env)
    require(lock.read_bytes() == original, f"{directory.name}: offline lockfile drift")
    return result["deps"]


def check_and_lint(directory, label, env=None):
    run(directory, "blood", "check", env=env)
    lint = blood_json(directory, "--frozen", "lint", env=env)
    if lint["warnings"]:
        warnings = [f for f in lint["findings"] if f["severity"] != "advice"]
        raise CheckError(f"{label}: lint warnings: {warnings}")
    print(f"{label}: compilation and frozen lint passed", flush=True)


def test_suite(directory, label, mode, selection, env=None):
    # A cached filesystem test would pass without writing this run's observations.
    environment = dict(os.environ if env is None else env, BLOOD_NO_VERDICT_CACHE="1")
    environment.setdefault("BLOOD_TEST_TIMEOUT_MS", "90000")
    build = "--release" if mode == "release" else "--dev"
    try:
        result = blood_json(directory, "--frozen", "test", build, "-k", selection, env=environment)
    except CheckError as error:
        raise CheckError(f"{label} {mode}: {error}") from error
    require(result["release"] == (mode == "release"), f"{label} {mode}: wrong build mode")
    count = result["passed"]
    require(count > 0 and result["executed"] == result["picked"] == count,
            f"{label} {mode}: empty or incomplete test selection {selection!r}")
    print(f"{label} {mode}: {count} passed", flush=True)
    return [choice["name"] for choice in result["choices"]]


def required_suite(dest, name, mode, selection, minimum, env=None):
    tests = test_suite(dest, name, mode, selection, env)
    require(len(tests) >= minimum, f"{name} {mode}: missing required cases")
    # Blood 0.0.20 refuses a zero-match filter before it returns suite counts.
    try:
        test_suite(dest, name, mode, selection + "intentionally absent case", env)
    except CheckError as error:
        require(f"{name} {mode}:" in str(error) and
                ("no matching tests" in str(error) or "empty or incomplete test selection" in str(error)),
                f"Unexpected empty-selection failure: {error}")
    else:
        raise CheckError(f"{name} {mode}: an empty selection passed")
    return tests


def test_members(directory, label, members, env=None):
    """A passing dependency's tests must not mask a missing package check."""
    for mode in ("debug", "release"):
        tests = test_suite(directory, label, mode, "workspace ", env=env)
        actual = {name.split(".", 1)[0] for name in tests}
        require(actual == set(members),
                f"{label} {mode}: tested {sorted(actual)}, expected {sorted(members)}")
