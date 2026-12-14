# The v1 tables

One YAML file per table: everything the bot knows about it, in one place, so
Triage and the Engine can't drift apart. The files in this folder are the v1
tables (`load_tables` in `ask_data_bot/triage/index.py`). To add a table, add a
file; the tests check it has every key below.

Each file is a PandasAI v3 schema (`name`, `description`, `source`, `columns`)
with our own keys, which PandasAI ignores:

- `table`: the full name, for example `public.payments`. Triage names it.
- `measures`: a `name` and a `definition` each. Triage and the Engine both
  see them.
- `rules`: the query rules and notes for the Engine, as text.
- `role: id` on a column: an ID, which a query may only count.

Triage shows each table's `table`, `description`, measures and columns. The
Engine builds the description PandasAI shows its LLM from `description`, a
Measures section and `rules` (`build_description` in
`ask_data_bot/engine/semantic_layer.py`).

No connection in the files: the Engine adds the read-only login from env vars.
No double quotes in `description`, `measures` or `rules`: PandasAI puts the
description inside a double-quoted attribute.

`description` says only what this one table can answer: Triage and the Engine
both read it, so it mustn't promise data that needs another table.

Written by hand from ai-analyst-start's `knowledge/beam/` (commits 2aee4fe and
c2e71f5; each file names its own). That project's `index.yaml` is not copied
here: a second copy of the tables would drift from these files.
