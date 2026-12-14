# Beam knowledge

Copied from `ai-analyst-start/knowledge/beam/` (commit 2aee4fe). Don't edit these files here:
`index.yaml` is generated there by `helpers/build_index.py` from the table files. To update,
copy the file again and note the commit here.

- `index.yaml`: the knowledge index. Triage reads each table's name and description to decide
  whether the bot can answer a question (`ask_data_bot/triage/index.py`).

The bot answers only from the `public` base tables listed here (`V1_SCHEMA` in
`ask_data_bot/triage/index.py`); the marts and ml tables are left out in code, not in this file.
Each of those tables has a PandasAI schema file, written by hand, in
`ask_data_bot/engine/schemas/`. A public table added to the index needs a schema file too.
