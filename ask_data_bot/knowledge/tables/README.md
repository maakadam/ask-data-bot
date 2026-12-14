# The v1 tables

One YAML file per table: everything the bot knows about it, in one place, so
Triage and the Engine can't drift apart. The files in this folder are the v1
tables (`load_tables` in `ask_data_bot/triage/index.py`). To add a table, add a
file; the tests check it has every key below.

Each file is a PandasAI v3 schema (`name`, `description`, `source`, `columns`)
with our own keys, which PandasAI ignores:

- `table`: the full name, for example `public.payments`. Triage names it.
- `summary`: what the table is for. Triage matches questions on it.
- `measures`: a `name` and a `definition` each. Triage and the Engine both
  see them.
- `rules` (optional): this table's own query rules for the Engine, one line
  each. Rules for every table are given once with the question
  (`dated_question` in `ask_data_bot/engine/reasoner.py`), not here.
- `notes` (optional): facts for people, one line each. Not sent to any LLM.
- `role: id` on a column: an ID, which a query may only count.
- `joins` (optional): the joins from this table, each a `column` of this table,
  the column it joins `to` (`schema.table.column`) and its `kind`
  (`many_to_one` or `one_to_one`). Each join is written once, in the file of
  the table it starts from, as in ai-analyst-start's index `joins` list.
  Triage shows them under the table; the Engine gives the ones between the
  tables of a question with the question.

Triage shows each table's `table`, `summary`, measures and columns. The
Engine builds the description PandasAI shows its LLM from `description`, a
Measures section and the `rules` (`build_description` in
`ask_data_bot/engine/semantic_layer.py`).

No connection in the files: the Engine adds the read-only login from env vars.
No double quotes in `description`, `measures` or `rules`: PandasAI puts the
description inside a double-quoted attribute. Quote a rule or note that holds
`: `, or YAML reads it as a key and value.

`summary` mustn't promise data this table can't give alone (no other table's
measures, no trial days on sessions): Triage would match it and the Engine
would answer without the data. It may say a table's columns split other
measures, as users does, so Triage names both tables.

Written by hand from ai-analyst-start's `knowledge/beam/` (commits 2aee4fe and
c2e71f5; each file names its own). That project's `index.yaml` is not copied
here: a second copy of the tables would drift from these files.
