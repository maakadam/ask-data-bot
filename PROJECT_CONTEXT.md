# Project context

## Project overview

Ask data bot is a Slackbot for teammates who want answers about company data without
writing SQL or opening dashboards. It is built for analysts, product managers and marketers.

They ask a question in plain words in Slack and get the answer in the thread. A good answer:

- comes back fast,
- is in plain words,
- says what it's based on: the data source, the assumptions and the query,
- says "we don't have that data" when that's the case, instead of guessing.

## System scope

### Full design

This file describes the full design. What v1 (the MVP) builds of it, the user stories and
when v1 is done are in [docs/MVP.md](docs/MVP.md).

| Part | Full design |
|---|---|
| Flow | Intake → Triage → Engine **or** Metrics → Output |
| Triage paths | Answer, ask back, refuse |
| Exploratory lane (Engine) | PandasAI with the semantic layer, after the user confirms what will be counted |
| Verified lane (Metrics) | Stored query for a defined metric, no LLM |
| Data | All semantic layer views, with joins |
| Thread context | Used |
| Labels | ✅ verified or 🔍 "check before sharing" |

### Always blocked by guardrails

These are hard safety rules, not choices about scope. The guardrails block them in every
version:

- **No writes to the database.** The database is reached through read-only access.
- **No personal data in answers.** Only aggregates are returned.
- **No access outside the semantic layer views.** Raw tables and other schemas can't be
  reached.

The Intake, Engine and Metrics guardrails enforce these rules, together with the read-only
database access.

## Architecture summary

Diagram: [docs/slackbot-system-design-v2.png](docs/slackbot-system-design-v2.png). It shows the full design.

| # | Subsystem | Components | Package |
|---|---|---|---|
| 1 | Intake | Input parser, guardrails | `ask_data_bot/intake` |
| 2 | Triage | Router, knowledge index | `ask_data_bot/triage` |
| 3a | Engine (exploratory) | Reasoner (PandasAI), semantic layer, guardrails | `ask_data_bot/engine` |
| 3b | Metrics (verified) | Metric runner, guardrails | `ask_data_bot/verified` |
| 4 | Output (Responder in the diagram) | Output formatter | `ask_data_bot/output` |

How they work together:

1. **Intake** reads the Slack mention and its thread. Its guardrails block people without
   access and messages that are empty or too long.
2. **Triage** checks the question against a short index of the data we have, using the LLM
   for the decision. It answers, asks back or refuses. For an answer it picks the data
   source and tags the question exploratory or verified.
3. Next comes one of two lanes:
   - **3a Engine:** PandasAI turns the question and the semantic layer definitions into a
     query through the LLM. The query runs read-only against the database. Its guardrails
     keep it to semantic layer views and aggregates only.
   - **3b Metrics:** runs the stored query for a defined metric, with no LLM. Its guardrails
     apply the same rules.
4. **Output** fills a template with the result, labels it ✅ or 🔍, lists the assumptions
   and puts the query one click away. If the Engine couldn't answer, it says so.

Intake and Triage can also send an **early reply** to the thread: blocked, no data, clarify,
confirm the question, or "working on it…".

The external systems are the **LLM** (used by Triage and the Engine), the **database** (read
only) and the **log**. Every step writes its decision, input, output and timestamp to the log
under one question ID.

## Key inputs and outputs

**Inputs**

- The Slack mention and its thread: the question, who asked it, and the thread context.
- The knowledge index: the short list of the data we have, used by Triage.
- The semantic layer views and definitions, used by the Engine.
- Stored queries for defined metrics, used by Metrics (later).

**Outputs**

- An answer in the Slack thread with:
  - a label: ✅ verified, or 🔍 "check before sharing",
  - the assumptions it made,
  - the query, one click away.
- Early replies: blocked, no data, not in the bot yet, clarify, confirm, working on it.
- Log entries for every step, under one question ID.
- An entry in the assumptions list for every assumption the bot made.

## Design rationale

- **Triage comes before PandasAI.** PandasAI is built to answer, not to refuse. In earlier
  tests it answered a near match instead of saying the data wasn't there. A separate Triage
  step keeps the bot from guessing.
- **Two lanes and two labels.** Users can tell how much to trust a number: ✅ comes from a
  stored, checked query, and 🔍 means check before sharing.
- **No LLM in the output step.** A template can't change a number after it has been checked.
- **Guardrails block unsafe access.** Read-only access, semantic layer views only and
  aggregates only. No answer can change data or expose personal data. These are enforced
  rules, not conventions.
- **Answers are honest about their basis.** The assumptions and the query come with every
  answer, so users can check the work.
- **Every step is logged under one question ID.** Any question can be traced from the moment it
  arrives to the reply, blocked and refused ones included.
- **One simple assumptions list.** Reviewing it shows which silent choices keep coming back,
  so the semantic layer and prompts can be tightened.
- **Every version works end to end and grows by adding.** The first version has the whole
  flow in a simple form; later versions add parts rather than removing limits.
