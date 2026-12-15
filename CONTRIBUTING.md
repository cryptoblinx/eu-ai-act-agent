# Contributing

Thanks for looking. This project answers questions about a law, so a wrong source does more damage here than a bug. Most of this page is about that.

## Where help is most useful

Retrieval. The search is keyword search with stemming, plus an optional search by meaning through a local embedding model in Ollama. It still misses a passage when the question and the text use different words for the same thing. The exam shows it: full runs score 16 to 17 of 20, and the cases they miss are graded partial because the passage that answers them is in the library and was not retrieved. `library check` finds every needed passage for 14 of 18 exam cases with both searches on, and for 12 with keywords alone. Ideas that fit the project:

- A full exam run with search by meaning and the application dates together. Nobody has run one yet.
- Better ranking or query expansion that does not depend on the wording of the exam questions.
- Another way to merge the two rankings, measured on more than the exam.
- Support for another local embedding server. Search by meaning has to stay optional: the agent runs with no extra service and no extra Python package.

Try a change to retrieval with `eu-ai-act-agent library check --detail` first. It calls no model and costs nothing. What each case needs is in `etc/laws/<law>/retrieval.yaml`. Write a need from the official text, never from what a search happens to return, and do not tune the search to the exam questions.

A change to retrieval should then come with a full exam run before and after, and the two scores in the pull request. Say which search each run used; the exam saves it in its result file. Scores move by a case or two between runs, so two runs on each side are better than one.

Other useful work: exam cases with an officially written answer, sources from national authorities other than Spain's, and more languages.

## Before you open a pull request

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"      # Windows: .venv\Scripts\pip install -e ".[dev]"
.venv/bin/python -m pytest
```

The tests need no network, no model and no Ollama. Keep it that way: replace downloads, model calls and embedding calls with fakes, as `test/conftest.py` and `test/test_vectors.py` do.

## Proposing a source

A source goes into `etc/laws/<law>/sources.yaml` if it meets all of these:

- An EU institution or a national supervisory authority publishes it on its own site.
- It is a final version. A draft in consultation is listed only when the obligation it explains already applies and no final guidance covers it. It goes in with `level: draft`, the word "Draft" in its name and a `note` that says until when the consultation runs. Say in the pull request why it cannot wait for the final text, and replace the entry when the final text is out.
- Its publisher allows reuse. Add a line for a new publisher to `docs/sources.md` with a link to its terms.
- The entry carries the date of the version, as `YYYY-MM-DD`.

If the source has a known weak spot (a machine translation, a section older than the Omnibus, a mistake in a cross-reference), say so in its `note`. The note travels with every chunk, so the agent reads it.

The repository lists sources and never stores their text. Do not commit downloaded documents.

Copyrighted material, such as the text of a harmonised standard, does not go in. Link the official act that references it.

## Proposing an exam case

A case goes into `etc/laws/<law>/exam.yaml` if its expected answer comes from something the Commission or a supervisory authority has answered in writing, or from the text of the law for dates and wording. Give the source and the link inside the expected answer.

Do not write an expected answer from your own reading of the law, however sure you are. A case nobody official has answered belongs in an issue.

Cases must not contain personal data, real company names or anything a client told you.

## Wording

The agent never says anyone is "compliant", and neither does the documentation. Describe which obligation applies and in what state it is. Do not promise compliance, certification or legal certainty anywhere in the project.

Public text is in English first. If you change `README.md`, change `docs/README.es.md` to match, or say in the pull request that you need help with the Spanish.

## Code

- Python 3.10 or later, standard library where it is enough.
- Small functions with the reason for a rule next to the rule.
- A new behaviour comes with a test that fails without it.
- No secrets, no personal data and no internal paths in code, tests or examples.

## Adding a law

A law is a folder under `etc/laws/` with three files: `sources.yaml`, `playbook.yaml` and `exam.yaml`. Open an issue first. A new law needs its own exam of officially answered cases before anyone should trust its answers, and that is most of the work.

## Reporting a wrong answer

Open an issue with the question, the answer you got, the answer you expected and the official source that supports it. Leave out anything that identifies a person or a client.

## Licence

By contributing you agree that your contribution is licensed under the GNU Affero General Public License v3.0 or later, the licence of the project.
