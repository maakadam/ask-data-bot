# The v1 tables

One YAML file per table: everything the bot knows about it, in one place, so
Triage and the Engine can't drift apart. The files in this folder are the v1
tables (`load_tables` in `ask_data_bot/triage/index.py`). To add a table, add a
file; the tests check it has every key below.

Each file is a PandasAI v3 schema (`name`, `description`, `source`, `columns`)
with our own keys, which PandasAI ignores:

- `table`: the full name, for example `public.payments`. Triage names it.
- `summary`: what the table is for. Triage matches questions on it.
- `measures`: a `name` and a `definition` each. Triage sees the names; the
  Engine gets the definitions.
- `rules`: the query rules and notes for the Engine, as text.
- `role: id` on a column: an ID, which a query may only count.

Triage shows each table's `table`, `summary`, measure names and columns. The
Engine builds the description PandasAI shows its LLM from `description`, a
Measures section and `rules` (`build_description` in
`ask_data_bot/engine/semantic_layer.py`).

No connection in the files: the Engine adds the read-only login from env vars.
No double quotes in `description`, `measures` or `rules`: PandasAI puts the
description inside a double-quoted attribute.

Written by hand from ai-analyst-start's `knowledge/beam/` (commits 2aee4fe and
c2e71f5; each file names its own). The summaries are the table descriptions
in that project's `index.yaml` at 2aee4fe. That index is no longer copied
here: a second copy of the tables would drift from these files.
