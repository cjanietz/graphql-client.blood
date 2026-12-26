# graphql_client_http

Supply an HTTP client and `graphql_client_http.Adapter` where you call the [runtime](../runtime/README.md). A named operation and a DSL projection use the same `graphql_client.execute(op)`. Construct and check `op` before installing the providers.

Place the `provide` blocks below in `main` or a `test`. To execute an operation in a helper, declare `needs { graphql_client.Transport }` on the helper and call it from inside the block. The helper can then use the same code for HTTP and recording.

Try the [runnable offline example](../../examples/http.blood.example) with `http.Client.Stub` and a synthetic bearer token. For a live call, the application also supplies the native network, clock, poll, random, TLS roots and host lookup services required by `ClientFetch`.

**Blood 0.0.20 warning.** The [upstream HTTP package](https://github.com/anomalyco/blood/blob/v0.0.20/pkg/http/README.md) describes native cryptography and TLS as early pre-alpha and unaudited. Do not use them in production. Supply a separately supported HTTP implementation for production TLS.

```blood
let options = graphql_client_http.Options { endpoint: "https://api.example.com/graphql" }
provide {
    http.ClientFetch(http.ClientFetchConfig.default()),
    http.Client.Bearer(token),
    graphql_client_http.Adapter(move options)
} {
    let response = graphql_client.execute(op)?
}
```

## Install

Use the [standalone package manifest](../../examples/http-package.blood.example).
Replace `CLIENT_URL` with the repository HTTPS URL and `CLIENT_REV` with
the same full commit for both client packages. Copy the [example](../../examples/http.blood.example)
to `http_tests.blood` in that package, then run `blood pkg lock`, `blood check`
and `blood --frozen test -k "sample.HTTP example"`. The HTTP example resolves
six packages. See [the installation checks](../../CONTRIBUTING.md#git-consumers)
for the exact dependency grants and offline replay.

## Requests

Use an absolute HTTP or HTTPS endpoint without user information or a fragment. The supplied provider's cleartext and private address restrictions still apply. The adapter rejects malformed escapes and existing `query`, `operationName`, `variables` or `extensions` parameters, including encoded names. It preserves unrelated endpoint parameters.

POST is the default for queries and mutations. The body is the exact prepared JSON from `op.request().body()`, sent once with `Content-Type: application/json`. Both methods send `Accept: application/graphql-response+json, application/json;q=0.9`.

Use a new provider scope to change credentials or destinations. Put authentication in an HTTP layer or the scoped `headers` list. Keep credentials out of the endpoint, document and bindings. The adapter validates application header names and values and rejects duplicate names ignoring case. It owns `Accept`, `Content-Type` and the configured GET preflight name. Leave `Host`, `Content-Length`, `Transfer-Encoding` and `Connection` to the provider. Configure middleware to respect those fields as well.

### GET exposes the document

GET is for declared queries only. URLs can appear in intermediary logs, including **literal values in the document**. For nonempty variables or any supplied extensions, even `{}`, explicitly allow their disclosure too.

```blood
let options = graphql_client_http.Options {
    endpoint: "https://api.example.com/graphql?tenant=public",
    method: .Get,
    allow_get_bindings: true,
    max_url_bytes: 8192,
    preflight: .{ name: "Apollo-Require-Preflight", value: "1" }
}
provide {
    std.tasks.PoolTasks,
    http.Client.Reactor(.{ max_idle_per_host: 0 }),
    http.Client.Bearer(token),
    graphql_client_http.Adapter(move options)
} {
    let response = graphql_client.execute(op)?
}
```

The last two settings show the defaults. The preflight value must be nonempty after trimming whitespace. The URL carries form-encoded `query`, `operationName`, JSON `variables` (including `{}`) and any JSON `extensions`. The body is empty. The inclusive byte limit covers the entire encoded URL. A method, binding or size rejection makes zero HTTP calls. There is no fallback to POST.

## Replies

The provider must return unfiltered HTTP responses. The adapter checks the final status and a single Content-Type before giving the original bytes to the runtime.

| Response | 2xx | 4xx or 5xx |
| --- | --- | --- |
| `application/graphql-response+json` | Decode | Decode |
| `application/json` | Decode | Reject with `Status` |
| Other, missing or ambiguous representation | Reject with `Representation` | Reject with `Representation` |

Informational, redirect and invalid statuses fail with `Status` before media checks. Media names and charset are case-insensitive. Charset may be omitted or appear once as UTF-8, including quoted UTF-8. Content-Encoding must be absent or identity. The adapter handles one complete response.

For example, `{"errors":[{"message":"invalid"}]}` on a modern 400 returns an absent payload, one GraphQL error and status 400. The same bytes on a legacy 401 return `Error.Transport(.Rejected { reason: .Status, status: .Some(401) })`. Neither runs the reader. A malformed eligible body still produces a runtime protocol failure.

`ResponseMeta` contains status, lowercase media type without parameters and at most one identifier. `id_header` selects `.RequestId` (the default, `X-Request-Id`), `.CorrelationId` (`X-Correlation-Id`) or `.Disabled`. After outer spaces and tabs are removed, the value must contain 1–128 visible ASCII bytes. Invalid or repeated IDs are omitted. No other headers are copied. Model failures retain this metadata. GraphQL extensions remain separate.

## One attempt and bounded acquisition

The adapter calls `http.Client.execute` once. Omit retry, redirect and status-filter middleware. Bearer or default-header middleware can supply credentials without replaying a request. A custom provider must respect deadlines, cancellation and the body cap. An interrupted or timed-out mutation **may have committed** even when no response arrived.

The provider controls actual wire attempts. Use `ClientFetch` for POST. Blood 0.0.20's [fetch implementation](https://github.com/anomalyco/blood/blob/v0.0.20/pkg/http/fetch.blood) can retry a GET after a reset or silent close before the first reply byte. For single-attempt GET, use the [reactor](https://github.com/anomalyco/blood/blob/v0.0.20/pkg/http/h1/outbound_reactor.blood) with `max_idle_per_host: 0` as above. That disables connection pooling and the retry associated with a stale pooled connection. Both examples assume the application's host services and `http.HostLookup` are already available.

- `timeout` uses `http.ClientTimeout` in milliseconds. Defaults are 10,000 for connect, 30,000 for headers, 30,000 for idle gaps between body reads and 60,000 total. Zero disables a phase ceiling. The total must be positive and covers all phases, including successive reads.
- The adapter checks for cancellation before preparation and again before dispatch. The provider handles in-flight cancellation. `Cancelled` and `Timeout` are distinct. DNS, connection, TLS, broken framing and failed reads report `Unavailable`. No partial body goes to the reader.
- The provider buffers at most the operation's `reply_bytes` (8 MiB by default), reduced by any smaller `max_response_bytes`. A zero ceiling allows zero bytes. Overflow produces `Error.Limit(.ReplyBytes)` before classification, even on an error status. The runtime still checks depth, value count and GraphQL error count. Provider buffers and the decoded JSON require additional memory.
- The HTTP client closes its body handle on every exit. The decoded response owns its data and metadata beyond the provider scope. Avoid logging provider traces and stub snapshots, which can retain real credentials and request data. The [runtime failure contract](../runtime/README.md#migrating-transport-error-matches) limits default diagnostics to safe categories, status and structural details.
