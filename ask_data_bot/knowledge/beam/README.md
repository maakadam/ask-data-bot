# Beam knowledge

Copied from `ai-analyst-start/knowledge/beam/` (commit 2aee4fe). Don't edit these files here:
`index.yaml` is generated there by `helpers/build_index.py` from the table files. To update,
copy the file again and note the commit here.

- `index.yaml`: the knowledge index. Triage reads each table's name and description to decide
  whether the bot can answer a question (`ask_data_bot/triage/index.py`).

Which tables v1 answers from is set in code (`V1_VIEWS` in `ask_data_bot/triage/index.py`),
not in this folder.
