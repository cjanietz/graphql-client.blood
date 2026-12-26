"""Read the independent wire expectations. Never derive them from test output."""

import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, CheckError, rejected, require

PROFILE = ROOT / "tests/fixtures/profile"


def read_json(path):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError) as error:
        raise CheckError(f"Cannot read {path}: {error}") from error


def sha256(query):
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


def expected(directory):
    request = read_json(directory / "request.json")
    response = read_json(directory / "response.json")
    digest_file = directory / "operation.sha256"
    require(digest_file.is_file(), f"Missing {digest_file}")
    digest = digest_file.read_text().strip()
    require(isinstance(request, dict) and request.keys() == {"operationName", "query", "variables"},
            "request.json: expected operationName, query and variables")
    require(request["operationName"] == "Profile", "request.json: unexpected operation name")
    variables = request["variables"]
    require(variables == {"id": "42", "first": 3} and type(variables["first"]) is int,
            "request.json: expected a string ID and integer page size")
    query = request["query"]
    require(len(query.encode("utf-8")) == 111 and not query.endswith(("\r", "\n")),
            "request.json: expected 111 UTF-8 bytes without a trailing newline")
    require(sha256(query) == digest, "operation.sha256: query digest differs")
    require(response == {"data": {"user": {"name": "Ada", "label": None, "posts": [{"title": "hello"}]}}},
            "response.json: expected Ada, a null label and one post titled hello")
    return request, digest, response


def verify_reference():
    request, digest, _ = expected(PROFILE / "expected")
    with TemporaryDirectory() as temp:
        copy = Path(temp) / "expected"
        shutil.copytree(PROFILE / "expected", copy)
        digest_file = copy / "operation.sha256"
        digest_file.unlink()
        with rejected("operation.sha256"):
            expected(copy)
        require(not digest_file.exists(), "Verifier repaired the missing digest")
        shutil.copyfile(PROFILE / "expected/operation.sha256", digest_file)
        reply = copy / "response.json"
        altered = reply.read_bytes().replace(b'"Ada"', b'"Eve"')
        reply.write_bytes(altered)
        with rejected("response.json"):
            expected(copy)
        require(reply.read_bytes() == altered, "Verifier rewrote the changed response")
    print(f"{request['operationName']} reference: {len(request['query'].encode())} bytes, SHA-256 {digest}")


if __name__ == "__main__":
    verify_reference()
