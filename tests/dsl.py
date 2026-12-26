"""Check the DSL in a separate grant-free Git installation."""

import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, check_and_lint, offline_lock, required_suite, run
from consumers import check_deps, compile_control, install, snapshot

CONTROL = '''namespace sample
fn probe() -> graphql_client_dsl.Key<graphql_client.StringReader> {
    graphql_client_dsl.key("User", "name", graphql_client.StringReader {})
}
'''
GROUP = '''namespace sample
fn probe() {
    let _ = graphql_client_dsl.select2(shop.User {}.name(), shop.User {}.nickname())
}
'''
RESULT = '''namespace sample
test "probe" {
    let api = shop.Api {}
    let op = api.query("Profile") { q =>
        q.user(.{ id: "42" }) { u =>
            shop.select3(u.name(), u.nickname("label"), u.posts(.{ first: 3 }) { p => p.title() })
        }
    }
    let value: Option<(str,Option<str>,Vec<str>)> = op.reader().read(std.json.Value.Null)?
}
'''


def verify_dsl(work, workspace=None):
    if workspace is None:
        workspace = ROOT
        run(workspace, "blood", "check")
    env = dict(os.environ, BLOOD_PKG_ALLOW_LOCAL="1")
    app = work / "app"
    url, revision = snapshot(work / "packages")
    install(app, "dsl", url, revision, env)
    compile_control(app, env, CONTROL, CONTROL.replace(".key(", ".missing_key("),
                    "unbound_name: graphql_client_dsl.missing_key")
    shutil.copytree(ROOT / "tests/dsl", app, dirs_exist_ok=True)
    for wrong in ("shop.Post {}.title()", "admin.User {}.name()"):
        compile_control(app, env, GROUP, GROUP.replace("shop.User {}.nickname()", wrong),
                        "type_mismatch (sample.probe)")
    compile_control(app, env, RESULT, RESULT.replace("Option<(str,Option<str>,Vec<str>)>", "Option<str>"),
                    "type_mismatch (sample.probe)")
    check_and_lint(app, "DSL composition", env)
    check_deps("dsl", offline_lock(app, env), revision)
    for mode in ("debug", "release"):
        required_suite(workspace, "DSL library", mode, "graphql_client_dsl.dsl ", 6)
        required_suite(app, "DSL composition", mode, "sample.dsl composition ", 2, env)


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_dsl(Path(temp))
