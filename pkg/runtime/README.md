# graphql_client

Use this Blood 0.0.20 package to execute a finalized, named GraphQL query or mutation. It needs only the standard library and requests no host grants.

## Operation ownership

An `Operation<T,R>` owns a checked `Request` and a concrete `R` implementing `Reader<T>`. Construct it with `graphql_client.operation(move request, move reader)`. The return type fixes the result type. A reader stores its own response keys, child readers and resolved selection conditions. Its `read` method borrows the JSON data for that call and returns an owned `T` or a `DecodeError`. A builder can leave scope before execution. A response remains usable after the reader, transport and source buffers leave scope.

The operation exposes `request()` and `reader()` as read-only views. Keep the operation alive while using either view. Read fields through their response aliases.

## Value states

| Position | Type | Meaning |
| --- | --- | --- |
| Required input without a default | `T` | Always supply a value. |
| Nullable input | `Input<T>` | `Omit` leaves out the key, `Null` writes JSON null and `Value(t)` writes the value. |
| Non-null input with a default | `Defaulted<T>` | Omit for the server default or supply a value. There is no null variant. |
| Nullable output or list element | `Option<T>` | `None` represents an explicit null. A missing selected key is an error. |
| Conditional output | `Presence<T>` | A skipped selection differs from `Present(.None)`. |
| Root of a response | `Payload<T>` | `Absent` means no data key, `Null` means root null and `Value(t)` holds decoded object data. |

For a query selecting one nullable user, a valid object containing `"user":null` can produce `Payload.Value(.None)`. This leaves the root present.

## Encode a request

Use the [standalone example](../../examples/encoder.blood.example) with an existing networking stack. The caller supplies the validated document, its declared kind and name, and its bindings. The runtime checks envelope shape and local limits. GraphQL syntax, variable compatibility and schema validation belong to the producer.

- Build variables and nested input objects with `std.json.object()`. Use `put_member` to transfer an owned JSON value. Use `put_input` and `put_defaulted` with an encoding callback for optional fields. Only a supplied value invokes the callback. `put_defaulted` fails if the callback returns JSON null.
- Use `float_value` for floating-point inputs. It rejects NaN and infinity before the standard JSON conversion could turn them into null.
- Call `encode_request` with `RequestParts`. The default kind is `Query`, the default variables are an empty object, and extensions are omitted by default. Variable keys exclude the dollar sign. Use `$$` in a Blood string literal for a single GraphQL dollar sign.
- Borrow the prepared UTF-8 envelope with `request.body()`. The `name()`, `kind()`, `document()`, `variables()`, `extensions()` and `limits()` accessors expose the corresponding request parts. Only the name, original document, variable bindings and supplied extensions appear on the wire.

The default request budget is 1 MiB after escaping, with 64 nested containers including the root. Set `RequestParts.limits` to override it. The maximum supported depth is 128. Zero permits zero units. No partial body escapes a failed encoder.

## Decode a reply

Call `graphql_client.decode_response(op, raw)?` with a `RawReply` containing a byte vector and optional `ResponseMeta`. Use `RawReply.json(text)` for a string. Decoding validates the entire document before calling the reader once for object data. Unknown fields still count toward the limits. The reader borrows the object under `data`, without the envelope. The [envelope tests](envelope_tests.blood) exercise these cases in both member orders where applicable.

| Example reply | Outcome |
| --- | --- |
| `{"errors":[{"message":"invalid"}]}` | `Absent`, one error and no read |
| `{"data":null,"errors":[{"message":"failed"}]}` | `Null`, one error and no read |
| `{"data":{"user":{"label":null}},"errors":[{"message":"no label","path":["user","label"]}]}` | With a nullable label selected, `Value` and the field error coexist |
| `{"data":{},"errors":[]}` | Protocol failure at `errors`, no read |

Inspect `response.errors` for ordered server messages, one-based source locations, alias keys and zero-based list indexes. Per-error and envelope `extensions` retain their separate JSON objects. Only status, media type and correlation ID belong in `meta`. Status alone never determines whether GraphQL data is usable.

The default raw reply limit is 8 MiB. The walk counts up to 250,000 JSON values, including arrays and objects, and up to 100 entries in the root `errors` array. Object keys do not count as values. Depth shares the request setting. All limits are inclusive. Limit failures name the budget. Protocol failures identify malformed UTF-8 or JSON by byte offset when available and invalid envelope members by typed path. Duplicate decoded keys are invalid at any level. A model failure retains the operation name, expected type, actual kind or missing key, response path, validated server errors, extensions and metadata.

## Read fields and choose strictness

Implement `Reader<T>.read` with `field(data, key, reader)?`. A concrete return type or annotated local fixes `T`. Override `expected` with a safe schema type name such as `"Post!"` to replace the object default. For a wrong custom type, fail with `mismatch(reader.expected(), data)`. The field and list helpers prepend response keys and indexes to the path on failure.

- `StringReader`, `IdReader`, `BooleanReader`, `IntReader` and `FloatReader` read strings, string IDs, booleans, signed 32-bit integers and finite doubles. Numeric strings are never coerced.
- `nullable(child)` handles null before invoking the child. `list(nullable(child))` allows null items, while `nullable(list(child))` allows a null list. Compose both wrappers for a nullable list of nullable items.
- `conditional(data, key, included, child)?` returns `Skipped` when excluded. An included field uses the same lookup and type rules as `field`.

By default both `decode_response` and `execute` return valid partial data. For callers that require complete success, `graphql_client.require_data(response)?` borrows the result when the payload is `Value` and the error list is empty. This also succeeds for `Value(.None)`. A missing or null root or any GraphQL error returns `Error.Policy` and leaves the original response available for inspection.

## Supply a transport

The [adapter example](../../examples/adapter.blood.example) defines an application layer implementing `graphql_client.Transport`. Its `send` method receives a borrowed checked request and returns an owned `RawReply` or a `TransportError`. Wire the layer with Blood's `provide` and call `graphql_client.execute(op)?`. A network adapter should enforce the reply byte budget while receiving data, before buffering the whole body. The runtime has no default provider, endpoint, credential store or HTTP status policy.

An accepted query or mutation sends once. A declared subscription fails locally. A successful send follows the same validation, reading and error policy as standalone decoding. A failed send never calls a reader. After dispatch, a failed mutation may already have taken effect. The runtime neither retries nor sends a follow-up to determine the outcome.

### Migrating transport error matches

The `send` signature is unchanged. Add `Rejected` and `ReplyTooLarge` arms to exhaustive matches on `TransportError`, as in the [custom adapter](../../examples/adapter.blood.example). The enum remains copyable and comparable.

| Failure returned from `send` | Outcome of `execute` |
| --- | --- |
| `Rejected { reason, status }` | `Error.Transport` with that rejection. Local `Configuration`, `Method`, `Bindings` and `UrlLimit` have no status. `Status` and `Representation` can carry the received status. |
| `ReplyTooLarge` | `Error.Limit(.ReplyBytes)`, the same as a standalone reply over budget |
| `Cancelled`, `Timeout`, `Unavailable` or `Exhausted` | `Error.Transport` with the original reason |

For tests, supply `graphql_client.Recording(move script)` with a vector of `Result<RawReply, TransportError>`. Inside the provider, inspect `RecordingLog.request_count()` and `RecordingLog.requests()`. Each send records an owned snapshot before taking the next outcome. An empty script reports `Exhausted`. Each provider starts with a new log. Snapshots contain original variables, so keep them away from application logs.

Default error formatting includes the failure stage and available structural details. It omits documents, bindings, raw replies, metadata, server messages and extension contents. Keep custom reader type labels and response keys free of sensitive values. Inspect error details explicitly where appropriate.
