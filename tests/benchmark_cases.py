"""Independent requests, replies and typed callers shared by the benchmark and CI."""

import json
import re
import shutil
from dataclasses import dataclass

from checks import ROOT, require
from cli import configure, target
from codegen import literal
from operations import sources
from reference import PROFILE, expected

MODES = ("operations", "dsl", "both")
WORKLOADS = {0: ("Profile",), 8: ("WalkOne", "WalkEight"), 128: ("WalkOne", "WalkEight")}
DEPTH = {"WalkOne": 1, "WalkEight": 8}


def compact(value):
    return json.dumps(value, separators=(",", ":"))


@dataclass(frozen=True)
class Case:
    key: str
    wire: str
    reply: str
    value: str
    build: str
    verify: str


def walk(name):
    depth = DEPTH[name]
    return "query " + name + " { start { " + "next { " * depth + "id" + " }" * (depth + 2)


def case(name, kind):
    factory = kind == "factory"
    if name == "Profile":
        request, _, response = expected(PROFILE / "expected")
        if factory:
            build = 'shop.profile(.{ id: "42", first: 3 })'
            user, title, label, posts = "data.user", "user.posts[0].title", "user.label", "user.posts"
            field = "user.name"
        else:
            build = '''api.query("Profile") { q => q.user(.{ id: "42" }) { u =>
                shop.select3(u.name(),u.nickname("label"),u.posts(.{ first: 3 }) { p => p.title() })
            } }'''
            user, field, title, label, posts = "data", "user.0", "user.2[0]", "user.1", "user.2"
        result = "Ada:hello"
        verify = f'''let .Some(user) = {user} else {{ return 8 }}
            if {field} != "Ada" || !{label}.is_none() || {posts}.len() != 1 || {title} != "hello" {{ return 8 }}
            decoded += {field}.len() + 1 + {title}.len()'''
    else:
        depth = DEPTH[name]
        result = f"id-{depth}"
        request = dict(operationName=name, query=walk(name), variables={})
        node = {"id": result}
        for _ in range(depth):
            node = {"next": node}
        response = {"data": {"start": node}}
        if factory:
            build = "shop.walk_" + name[4:].lower() + "()"
            field = "data.start" + ".next" * depth + ".id"
        else:
            body = f"n{depth}.id()"
            for i in reversed(range(depth)):
                body = f"n{i}.next {{ n{i+1} => {body} }}"
            build = f'api.query("{name}") {{ q => q.start {{ n0 => {body} }} }}'
            field = "data"
        verify = f'''if {field} != "{result}" {{ return 8 }}
            decoded += {field}.len()'''
    return Case(f"{kind}/{name}", compact(request), compact(response), result, build, verify)


def cases(nodes, mode):
    kinds = {"operations": ["factory"], "dsl": ["selector"], "both": ["factory", "selector"]}[mode]
    return [case(name, kind) for kind in kinds for name in WORKLOADS[nodes]]


def program(nodes, mode):
    text = (ROOT / "tests/dsl_benchmark/main.blood").read_text()
    top, rest = text.split("    // BEGIN CASE\n")
    body, end = rest.split("    // END CASE\n")
    init = r'''let start_init = std.sys.Clock.now()
    let api = shop.Api.new() ?? return 1
    let ready = std.sys.Clock.now()
    std.sys.Stdio.write_out("init ${ready-start_init}\n") ?? return 9'''
    out = top.replace("@INIT@", "" if mode == "operations" else init)
    for c in cases(nodes, mode):
        out += (body.replace("@KEY@", c.key).replace("@WIRE@", literal(c.wire))
                .replace("@REPLY@", literal(c.reply)).replace("@BUILD@", c.build).replace("@VERIFY@", c.verify))
    require("@" not in out, "Unexpanded benchmark fixture")
    return out + end


def prepare(project, nodes, mode):
    schema = project / "schema"
    shutil.copytree(PROFILE / "schema", schema, ignore=shutil.ignore_patterns("*.json"))
    if nodes:
        types = ["extend type Query { start: Node0! }"]
        for i in range(nodes):
            types.append(f"type Node{i} {{ id: ID! next: Node{(i+1) % nodes}! children: [Node{i}!]! }}")
        (schema / "nodes.graphqls").write_text("\n".join(types) + "\n")
    item = target(namespace="sample.shop", schema=["schema/*.graphqls"], mode=mode)
    if mode == "dsl":
        require(not list(project.rglob("*.graphql")) and "documents" not in item, "DSL saw executable files")
    else:
        if nodes:
            text = "\n".join(map(walk, WORKLOADS[nodes])) + "\n"
        else:
            text = (PROFILE / "operations/profile.graphql").read_text()
        (project / "queries.graphql").write_text(text)
        item["documents"] = ["queries.graphql"]
    configure(project, item)
    return item


def inspect_outputs(directory, nodes, mode):
    files = sources(directory)
    scopes = [name.decode() for content in files.values()
              for name in re.findall(rb"^pub struct (\w+)Fields \{", content, re.MULTILINE)]
    expected_scopes = {"Query", "User", "Post", *(f"Node{i}" for i in range(nodes))} if mode != "operations" else set()
    require(set(scopes) == expected_scopes and len(scopes) == len(expected_scopes),
            f"{nodes}/{mode}: missing or expanded recursive scope")
    totals = {role: dict(files=0, bytes=0) for role in ("shared", "operations", "dsl", "fragments")}
    for path, content in files.items():
        role = path.split("/")[0] if "/" in path else "shared"
        require(role in totals and content, f"Unexpected generated output {path}")
        totals[role]["files"] += 1
        totals[role]["bytes"] += len(content)
    require(totals["operations"]["files"] == (0 if mode == "dsl" else len(WORKLOADS[nodes])),
            f"{nodes}/{mode}: wrong operation count")
    require(bool(totals["dsl"]["files"]) == (mode != "operations"), f"{nodes}/{mode}: wrong DSL output")
    return {"scopes": len(scopes), "output": totals}
