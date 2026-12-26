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


CORPUS = ROOT / "tests/fixtures/reference"
REJECTIONS = {"aliasConflict": "FIELD_CONFLICT", "fragmentConflict": "FIELD_CONFLICT",
              "scalarWrappers": "FIELD_CONFLICT", "listWrappers": "FIELD_CONFLICT",
              "weakVariable": "VARIABLE_POSITION", "cycle": "FRAGMENT_CYCLE"}


def stage_corpus(work):
    from codegen import literal
    cases = read_json(CORPUS / "cases.json")
    schema = literal((CORPUS / "schema.graphqls").read_text())
    lines = ['namespace combined_export', '', 'test "observe GraphQL.js comparison cases" {',
             '    provide { std.sys.Host } {', f'        let schema = {schema}']
    for label, document in [*cases.items(), ("strict", cases["scalarLiteral"])]:
        allow = "true" if label == "scalarLiteral" else "false"
        lines.append(f'        std.sys.write_text("corpus/{label}", '
                     f'graphql_client_codegen.reference_result(schema,{literal(document)},{allow}))?')
    (work / "pkg/combined_export/reference_tests.blood").write_text("\n".join([*lines, "    }", "}", ""]))
    (work / "corpus").mkdir()


def compare_corpus(results, actual):
    require(len(results) == 14 and set(actual) == set(results) | {"strict"}, "Incomplete reference corpus")
    require(actual["strict"] == "rejected:INVALID_SCALAR_LITERAL", "Missing strict scalar rejection")
    for label, row in results.items():
        accepted = row["accepted"]
        require(type(accepted) is bool and accepted == (label not in REJECTIONS), f"{label}: acceptance differs")
        expected_result = row["structure"] if accepted else "rejected:" + REJECTIONS[label]
        require(actual[label] == expected_result, f"{label}: reference differs, observed {actual[label]}")


def verify_corpus(work, mode):
    reference = read_json(CORPUS / "graphql-js.json")
    require(reference["version"] == "17.1.0", "Unexpected reference revision")
    files = list((work / "corpus").iterdir())
    actual = {f.name: f.read_text() for f in files}
    rows = reference["results"]
    compare_corpus(rows, actual)
    with rejected("ordered: reference differs"):
        compare_corpus({**rows, "ordered": rows["distinctAliases"]}, actual)
    with rejected("cycle: acceptance differs"):
        compare_corpus({**rows, "cycle": {"accepted": True}}, actual)
    for path in files:
        path.unlink()
    print(f"GraphQL.js reference {mode}: 14 cases, strict scalar policy and changed expectations passed")
