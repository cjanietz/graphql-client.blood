# Health and UpdateUser

Review the two SDL files and the saved strict introspection result as equivalent
inputs. The patch follows the shared input fixture and adds a list of tags.
Only schema and operation buffers enter the generator.

The hand-written expectations under `expected/` pair variables with standalone
replies. Health has no variables. UpdateUser clears the nickname, explicitly
sets a blank note and disables notification. The nested patch's own notify
default remains omitted. Supplying only the ID must send `{"patch":{"id":"42"}}`.
An explicit null note overrides its default. Zero counts, false flags and empty
lists have to survive as supplied values. Review these examples independently
of the generated code. Verification never regenerates them.
