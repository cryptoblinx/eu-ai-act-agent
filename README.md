<h1 align="center">Welcome to eu-ai-act-agent 👋</h1>
<p>
  <a href="https://github.com/cryptoblinx/eu-ai-act-agent/actions/workflows/test.yml" target="_blank">
    <img alt="Tests" src="https://github.com/cryptoblinx/eu-ai-act-agent/actions/workflows/test.yml/badge.svg" />
  </a>
  <a href="https://github.com/cryptoblinx/eu-ai-act-agent/graphs/commit-activity" target="_blank">
    <img alt="Maintenance" src="https://img.shields.io/badge/Maintained%3F-yes-green.svg" />
  </a>
  <a href="LICENSE" target="_blank">
    <img alt="License: AGPL-3.0" src="https://img.shields.io/github/license/cryptoblinx/eu-ai-act-agent" />
  </a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.10%2B-blue.svg" />
</p>

> An open-source compliance information agent for the EU AI Act. It answers with citations from the official texts. Not legal advice.

[Versión en español](docs/README.es.md)

You ask it a question about Regulation (EU) 2024/1689, as amended by the Digital Omnibus on AI (Regulation (EU) 2026/1744). It searches a library of official sources on your own machine and answers with the article, the source, the date of the version it read and the link. If the library does not cover the question, it says so and stops there.

It runs from the command line and is meant for people who are comfortable there: consultants, in-house teams and developers who prepare AI Act reviews and want every statement tied to a text they can open.

## What it is and what it is not

Its scope today is the EU AI Act as it applies in Spain: the Regulation and the Commission's guidance, which are the same in every member state, plus the guides of AESIA, the Spanish supervisory agency. It knows nothing about the national rules or the authorities of other countries.

It is a research aid. It reads official texts and tells you which obligation seems to apply and in what state it is. A lawyer validates the conclusions.

It never says a company is "compliant". The word is on a blocklist, together with "complies", "is legal" and their Spanish equivalents. An answer that uses one is sent back to the model with the reason and rejected if the model insists.

This project is independent. It is not affiliated with, sponsored by or endorsed by the European Union, the European Commission or AESIA, the Spanish AI supervisory agency.

## What it does

- `ask` answers a question with citations. Each conclusion carries a state: applies and is covered, applies and is missing, unsure (for the lawyer), does not apply, or accepted risk.
- `report` drafts a review report for one company from a notes file you write: a summary, a table per AI system, a plan by priority, the data it relied on, the versions it read and the notice. A person reviews the draft before it goes anywhere.
- `exam` runs 20 cases with known answers and grades the agent, so you can measure it before you trust it.
- `library` downloads the official sources, indexes them locally and warns you when EUR-Lex publishes a newer consolidated version of the Regulation. `library check` measures the search without calling a model.

## Quick start

You need Python 3.10 or later and access to the Claude API.

```bash
git clone https://github.com/cryptoblinx/eu-ai-act-agent
cd eu-ai-act-agent
python -m venv .venv
.venv/bin/pip install -e .          # Windows: .venv\Scripts\pip install -e .
```

Sign in to the Claude API with `ant auth login`, or set `ANTHROPIC_API_KEY` in your environment.

```bash
bin/eu-ai-act-agent library refresh
bin/eu-ai-act-agent ask "Who has to tell people they are talking to a chatbot, the provider or the deployer?"
bin/eu-ai-act-agent report "Example Dental Clinic" docs/examples/clinic-notes.md --date 2026-12-10
bin/eu-ai-act-agent exam
```

On Windows use `bin\eu-ai-act-agent`. After `pip install -e .` the command `eu-ai-act-agent` is also on your path.

The first refresh downloads 51 documents and takes several minutes. It pauses between downloads because EUR-Lex throttles fast clients. If EUR-Lex still blocks a document, the refresh names it, loads the rest and exits with code 1. Run it again a few minutes later.

Answers come in the language of the question. Reports come in English unless you pass `--lang es`.

Search by meaning is optional. If you have [Ollama](https://ollama.com) running, pull the embedding model before the first refresh and the agent will use it:

```bash
ollama pull bge-m3
```

Without Ollama the agent searches by keywords and works the same as before. [Search by meaning](#search-by-meaning) has the details.

## How it reasons

Every answer follows the same eight steps, skipping the ones a question does not need:

1. Is there an AI system (Article 3(1) and the Commission guidelines on the definition)?
2. Does the law apply (Article 2)?
3. What role does the company have for each system (Articles 3 and 25)?
4. Are there prohibited practices (Article 5)?
5. Is it high risk (Annexes I and III, Article 6(3))?
6. Transparency (Article 50).
7. AI literacy (Article 4).
8. Overlaps with other laws such as the GDPR. These are flagged and left to the lawyer.

The model only sees chunks of the library. Before an answer reaches you, the code checks it:

- Every cited source has to be one of the chunks the model received.
- An article named in a conclusion has to appear in the chunk cited for it.
- Every conclusion needs a source and one of the five states.
- No expression from the blocklist may appear.

A failed check sends the answer back to the model with the reason. If the answer still fails after the retries, you get an error and no answer.

## The library

The repository holds a list of sources. The texts themselves are downloaded to your machine when you run `library refresh`.

The list in [`etc/laws/ai-act/sources.yaml`](etc/laws/ai-act/sources.yaml) has 51 documents. Fifty were checked on 7 December 2026 and one draft was added on 15 December 2026:

- The Regulation consolidated with the Omnibus, and the Omnibus itself, in English and Spanish.
- The Commission guidelines on Article 50, on the definition of an AI system, on prohibited practices and on general-purpose AI models.
- The Commission questions and answers on Article 50 and on AI literacy, and the AI Act Service Desk FAQ.
- The Code of Practice on Transparency of AI-generated Content, the Commission opinion on it and the EU labelling icons.
- The General-Purpose AI Code of Practice and the template for the public summary of training content.
- The compilation of AI literacy practices from the AI Office.
- The Commission decision that publishes the first harmonised standard.
- The 16 practical guides from AESIA, in Spanish.

A draft can be listed only if it is marked as one. The list has one: the Commission's draft addendum to the guidelines on prohibited practices, about AI systems that generate non-consensual intimate material and child sexual abuse material. It is in public consultation until 8 January 2027. It is listed because the two prohibitions it explains have applied since 2 December 2026 and the final guidelines on Article 5 are older than them.

The agent treats a draft differently from final guidance. Every chunk of it carries a warning that the text is not final, it weighs less in the search, and its line in the sources of an answer says "draft in consultation, not final". The rules tell the model to say that it is a draft whenever it uses one and never to rest a conclusion on a draft alone. When the Commission adopts the final text, the entry is replaced. The Commission's draft guidelines on high-risk classification and its draft guidance on serious incidents are not in the list.

Search is keyword search over a local SQLite file, stemmed in English and Spanish. It needs no server. The playbook gives the text of the law more weight than the long technical guides, which otherwise crowd the results. [`docs/sources.md`](docs/sources.md) gives the reuse terms of each publisher.

To add a source, add one entry to `sources.yaml` and refresh. You can also load your own written decisions with `--notes`; the agent uses them as examples and always marks them as not law.

## Search by meaning

Keyword search finds a passage only if it shares words with the question. A question that says "transcribe" does not find a guideline that says "transcription tools", and a question in Spanish does not find a passage that exists only in English.

Search by meaning covers part of that gap. An embedding model turns every chunk of the library into a vector, and each question into another. Chunks whose vectors lie close to the question's come back even when they share no word with it. The agent then merges that ranking with the keyword ranking by reciprocal rank fusion. The weight of each source and the cap of four chunks per source apply to the merged list as they do to keywords alone.

The model runs in Ollama on your machine. The call is plain HTTP to `127.0.0.1`, so the agent needs no extra Python package and no key.

How it behaves:

- `library refresh` makes the vectors after it updates the index. The first time it embeds every chunk, which took about five minutes for 3,583 chunks on a laptop with a GPU. After that it embeds only the sources that changed. They are stored in `var/<law>/vectors.db`, next to the index.
- A search uses meaning only when Ollama answers and every source in the library has vectors from the model you configured. Otherwise it uses keywords.
- Every command that searches prints one line on standard error that says which search it used and why, for example `search: keywords and meaning (bge-m3)` or `search: keywords only (Ollama does not answer at http://127.0.0.1:11434)`. The exam saves the same line with its score. Two runs are comparable only if that line matches.
- Set `EU_AI_ACT_AGENT_EMBEDDINGS=off` to never use it, or `on` to make a command stop when it cannot.

The default model is `bge-m3` because it is multilingual. An English-only model, `nomic-embed-text`, was measured on the same questions and found nothing the keywords had not found. If you already had a library before you installed Ollama, run `library refresh` once to make the vectors.

`library check` runs the question of every exam case through the search and reports whether the passages a correct answer has to cite are in the first ten results. It calls no model and costs nothing. [`etc/laws/ai-act/retrieval.yaml`](etc/laws/ai-act/retrieval.yaml) lists what each case needs.

```bash
bin/eu-ai-act-agent library check --detail
```

## The exam

[`etc/laws/ai-act/exam.yaml`](etc/laws/ai-act/exam.yaml) has 20 cases. The expected answers come only from what the Commission or AESIA have answered in writing, or from the text of the Regulation for dates and wording. Sixteen cases are in Spanish and four in English, because the library holds both languages. Two are traps whose correct answer is "this is not in the library".

A separate grader compares each answer with the expected one. The pass mark is 18 of 20.

### Where it stands

Since the first fixes, four full runs have scored **17, 16, 16 and 16 of 20**. The pass mark is 18, so the agent does not pass its own exam yet.

| Run | Date | Result | Notes |
|---|---|---|---|
| First full run | 7 December 2026 | 11 of 20 | Seven of the nine misses were faults in this tool: answers cut by a low output limit, and a citation check that misread lists such as "points 3 and 4". Both were fixed. |
| After those fixes | 7 December 2026 | 17 of 20 | No answer was cut or rejected. |
| With search by meaning | 11 December 2026 | 16 of 20 | Keywords and meaning (`bge-m3`), before the application dates were always included. Cases 2, 6, 7 and 13 were graded partial. |
| With the application dates always included | 14 December 2026 | 16 of 20, twice | Keywords only. The cases that depend on a date now cite Article 113. Other cases missed. |

Every run used `claude-opus-5-5` at effort `high`, against the same 50 sources. None had the draft addendum, which was added on 15 December. Results move by a case between runs, so read them as a range of 16 to 17.

The cases still missed are graded partial, and the cause is the same in all of them. The passage that answers them is in the library and the keyword search does not bring it up:

- Cases 4, 6 and 7 missed in both runs of 14 December, and cases 6 and 7 in the run of 11 December as well. Case 7 asks about a tool that "transcribes" consultations; the guidelines on Article 50 speak of "transcription tools".
- Cases 2, 11 and 13 missed in one or two runs each.

No article was pinned to win an exam case. Article 113 is always included because every obligation needs its date, whatever the question.

Search by meaning and the always-included dates have not been run through the exam together. `library check`, which looks only at the first search of each case and is stricter than the exam, gives these figures for the code as it is now, measured on 15 December 2026:

| Search | Cases with every passage in the first ten results | Passages found |
|---|---|---|
| Keywords only | 12 of 18 | 21 of 29 |
| Keywords and meaning (`bge-m3`) | 14 of 18 | 24 of 29 |

The one exam run with search by meaning scored 16, the same as the keyword runs of 14 December, so the exam does not show a gain. In that run case 19 went from partial to correct, because the agent received the text of the new prohibition in Article 5. With meaning the first search also brings the Annex III entry on the administration of justice (case 6) and Article 50 itself for case 4. It still misses these passages:

- The two passages on transcription in the guidelines on Article 50 (case 7). In the merged ranking the first moves from place 516 to place 55, which is closer and still far from the first ten.
- The Commission's answer that no AI officer is required (case 2), which moves from place 127 to place 14, just outside.
- The Service Desk answer on the use cases of Annex III (case 6) and the passage on classic autoresponders (case 11).

Retrieval is still the most useful contribution this project can get. [CONTRIBUTING.md](CONTRIBUTING.md) says where to start.

The report is not part of the exam. It was drafted once with the real model, on the example notes in `docs/examples`, on 14 December 2026. The first draft said that several articles were missing from the library when they were there; each step of a report now always receives the articles it reasons from, and the second draft no longer did that. One draft read by the author is not a measurement: have a lawyer read any report before it leaves your hands.

Run the exam yourself before you rely on the agent, and run it again after every change to the sources, the playbook or the model.

## Settings

The agent reads its settings from the environment. [`etc/environment.example`](etc/environment.example) lists them.

| Variable | Default | What it sets |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Credentials for the Claude API. Not needed after `ant auth login`. |
| `ANTHROPIC_BASE_URL` | none | Your own gateway, if you use one. |
| `EU_AI_ACT_AGENT_MODEL` | `claude-opus-5-5` | The model that answers and drafts. |
| `EU_AI_ACT_AGENT_GRADER_MODEL` | same as above | The model that grades the exam. |
| `EU_AI_ACT_AGENT_EFFORT` | `high` | Reasoning effort: `low`, `medium`, `high`, `xhigh`, `max`, or empty for the model's default. |
| `EU_AI_ACT_AGENT_FALLBACKS` | `default` | If the model declines a request, retry on its fallback model. Set `off` behind a gateway or cloud platform that rejects the parameter. |
| `EU_AI_ACT_AGENT_VAR` | `./var` | Where downloads, the index, the vectors, exam results and report drafts live. |
| `EU_AI_ACT_AGENT_EMBEDDINGS` | `auto` | Search by meaning. `auto` uses it when Ollama answers and the vectors exist, `on` stops a command that cannot use it, `off` never asks Ollama. |
| `EU_AI_ACT_AGENT_EMBED_MODEL` | `bge-m3` | The embedding model in Ollama. Changing it makes the next refresh embed the whole library again. |
| `EU_AI_ACT_AGENT_OLLAMA_URL` | `http://127.0.0.1:11434` | Where Ollama listens. |

You pay for your own model use. One `ask` makes between one and three model calls. A report makes one or two larger calls. A full exam makes up to 60 calls to the agent and 20 to the grader.

## Your data

Your question, your company notes and the chunks of the library go to the model provider you configured. Nothing else leaves your machine, and the project has no telemetry.

Search by meaning sends the text of the library, your questions and the first 480 characters of your company notes to Ollama. With the default address that is a program on your own machine, and nothing new leaves it. If you set `EU_AI_ACT_AGENT_OLLAMA_URL` to another machine, that text travels there. The check for personal data runs before any of it is sent.

The agent refuses to start if a question or a notes file contains an email address, a phone number, a Spanish DNI or NIE, or an IBAN. It needs facts about the company and its tools, never about people. The check errs on the side of refusing: a nine-digit figure that starts with 6 to 9 can trip it, and rewording the sentence fixes that.

Report drafts are saved under `var/`, which git ignores.

## Accepted risks

If your organisation has decided in writing to accept a risk, record it in `etc/accepted-risks.yaml` (see the [example](etc/accepted-risks.example.yaml)) and pass `--org <key>`. The agent then reports the topic as an accepted risk with its date and does not argue it again.

## Limits

- The library is a snapshot. Guidance changes, so refresh often and read the warnings the refresh prints.
- Keyword search misses a question phrased very differently from the text. Search by meaning recovers some of those passages and not all of them. The agent can also ask for up to three extra searches per question, and the exam measures how often it still misses.
- With the default setting the same question can bring different chunks on a machine with Ollama and on one without. The line each command prints says which search it used.
- Only English and Spanish are indexed.
- The national layer is Spain only, through the AESIA guides. Spain had no national AI law in force when the list was checked.
- The agent flags overlaps with the GDPR and other laws. It does not analyse them.

## Other laws

Each law lives in its own folder under `etc/laws/`, with a source list, a playbook and an exam. A second law, for example data protection guidance from the European Data Protection Board, would be a new folder with its own exam of officially answered cases. None exists yet.

## Repository layout

```
bin/    launchers for Linux, macOS and Windows
docs/   the Spanish README and the reuse terms of the sources
etc/    settings: the source list, the playbook and the exam of each law
src/    the agent
test/   tests; they need no network and no model
var/    local state, created on first use and ignored by git
```

## Development

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) before you propose a source or an exam case.

## Author

👤 **Jose Zancudo**

* GitHub: [@cryptoblinx](https://github.com/cryptoblinx)

## 🤝 Contributing

Contributions, issues and feature requests are welcome!<br />Feel free to check the [issues page](https://github.com/cryptoblinx/eu-ai-act-agent/issues), and read [CONTRIBUTING.md](CONTRIBUTING.md) before you propose a source or an exam case.

## Show your support

Give a ⭐️ if this project helped you!

## 📝 License

Copyright © 2026 [Jose Zancudo](https://github.com/cryptoblinx).<br />
This project is [AGPL-3.0](LICENSE) licensed. You can use, change and share it; if you run a modified version as a service for others, you must publish your changes under the same license.

The official texts belong to their publishers and are not part of this repository. Their reuse terms are in [`docs/sources.md`](docs/sources.md).

***
_This README was generated with ❤️ by [readme-md-generator](https://github.com/kefranabg/readme-md-generator)_
