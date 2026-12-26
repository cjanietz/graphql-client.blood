"""Check both sides of the public type contracts in a downstream package."""

from pathlib import Path
from tempfile import TemporaryDirectory

from checks import rejected, run
from workspace import runtime_workspace

CONSUMER = """namespace sample

struct Local { id: str }
struct LocalReader {}
impl graphql_client.Reader<Local> for LocalReader {
    fn read(reader: Self, data: std.json.Value) -> Local fails { graphql_client.DecodeError } {
        Local { id: "42" }
    }
}

fn make(move req: graphql_client.Request) -> graphql_client.Operation<Local, LocalReader> {
    graphql_client.operation(move req, LocalReader {})
}

fn notify(omit: bool) -> graphql_client.Defaulted<bool> {
    if omit { .Omit } else { .Value(false) }
}

fn checked(move req: graphql_client.Request) -> graphql_client.Request {
    let _ = req.body()
    move req
}
"""


def verify_types(dest):
    app = runtime_workspace(dest)
    app.mkdir(parents=True)
    (app / "package.blood").write_text(
        'Package { name: "sample", caps: [], deps: [Dep { name: "graphql_client", caps: [] }] }\n')
    source = app / "lib.blood"
    source.write_text(CONSUMER)
    run(dest, "blood", "check")
    for valid, invalid, diagnostic in (
        ("Operation<Local,", "Operation<str,", "type_mismatch (sample.make)"),
        (".Value(false)", ".Null", "no variant `Null` on graphql_client.Defaulted"),
        ("let _ = req.body()", 'req.body = "forged"', "sealed_field_write: body (sample.checked)"),
        ("let _ = req.body()\n    move req", 'graphql_client.Request { body: "forged", ..req }',
         "privacy_violation: priv struct literal (sample.checked)"),
    ):
        source.write_text(CONSUMER.replace(valid, invalid))
        with rejected(diagnostic):
            run(dest, "blood", "check")
    print("Runtime types: downstream reader and negative compilation checks passed")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_types(Path(temp))
