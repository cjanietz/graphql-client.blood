# Directory with generated GraphQL data

Build the example from the client checkout with Blood 0.0.20. No server
process, token or sibling repository is required.

```sh
blood pkg fetch
python3 -B tests/directory.py --fetch
python3 -B tests/directory.py
```

The [runner](../../tests/directory.py) creates a disposable workspace from
the client's runtime and [application](directory.blood). The example lock
belongs at that workspace's root. Only the application depends on
`html_dsl` 1.0.0. Its [manifest](package.blood) and [lock](package.lock)
pin the same HTTPS commit. The server uses a separate workspace and lock.
After acquisition the application and server checks run offline.

The [configuration](graphql-client.json) turns [the query](directory.graphql)
and [schema](schema.graphqls) into `generated/people/operations/directory.blood`.
The application calls `people.directory()`, executes the typed operation and
requires complete data before it renders. Search and profile selection stay
local. The HTML builder escapes text in both the list and the heading.

The [recorded cases](directory_tests.blood) cover ordering, filtering, empty
results, missing profiles, escaping and failure handling. A separate test
host records the actual operation and passes it to the isolated GraphQL
server. Its replies exercise both escaped markup and a private error. Only
this test host uses filesystem access.

Adapted from [the HTML library's GraphQL example](https://github.com/cjanietz/html.blood/blob/efd3496f52cb9e13389539e2801ebef62eeca510/examples/graphql.blood.example),
copyright 2026 Christopher Janietz, under the [MIT license](../../LICENSE).
