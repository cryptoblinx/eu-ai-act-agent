"""The command line.

  eu-ai-act-agent library refresh [--dry-run] [--notes FOLDER]   download the official sources and index them
  eu-ai-act-agent library status                                  what is loaded
  eu-ai-act-agent library check [--detail]                        does the search find what each exam case needs? no model
  eu-ai-act-agent ask "question" [--org KEY]                      an answer with citations
  eu-ai-act-agent report NAME notes.md [--date] [--lang] [--org]  the draft of a company's review report
  eu-ai-act-agent exam [--case N ...]                             run the exam and grade it
"""
from __future__ import annotations

import argparse
import re
import sys

import yaml
from datetime import date
from pathlib import Path

from eu_ai_act_agent import (__version__, exam as exam_mod, labels, library as library_mod, paths, report as report_mod,
                             retrieval, vectors)
from eu_ai_act_agent.index import Library
from eu_ai_act_agent.model import Claude, InvalidOutput, ModelRefused
from eu_ai_act_agent.reviewer import MAX_SEARCH, Answer, Context, Search, ask
from eu_ai_act_agent.text import slug

EXIT_USAGE, EXIT_INPUT, EXIT_MODEL = 2, 3, 4
ORG_KEY = re.compile(r"[a-z0-9-]{1,40}")
LAW_NAME = re.compile(r"[a-z0-9-]{1,40}")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _searches(law: str, ctx: Context) -> tuple[Search, Search | None, str]:
    """(the keyword search, the search with meaning added or None, the line that says which one is in use and why)."""
    library = Library(paths.index_path(law))
    if not library.loaded():
        raise ValueError("the library is empty: run `eu-ai-act-agent library refresh` first")
    per_source = int(ctx.playbook["chunks"]["per_source"])
    weights = (ctx.playbook.get("search") or {}).get("weights")
    always = library.pinned(ctx.playbook.get("always") or [])
    by_meaning, line = vectors.choose(vectors.Settings.from_env(), library, vectors.Vectors(paths.vectors_path(law)))

    def with_always(find: Search) -> Search:
        """The chunks the playbook pins (the application dates) follow whatever the search found, each one once."""
        def search(question: str, limit: int) -> list[dict]:
            found = find(question, limit)
            seen = {(c["path"], c["section"]) for c in found}
            return found + [c for c in always if (c["path"], c["section"]) not in seen]
        return search

    keywords = with_always(lambda question, limit: library.search(question, limit, per_source, weights))
    if by_meaning is None:
        return keywords, None, line
    return keywords, with_always(lambda question, limit: library.search(question, limit, per_source, weights, by_meaning=by_meaning)), line


def _search(law: str, ctx: Context) -> Search:
    """The search a command uses. It says on standard error which one it is: the same question can bring different
    chunks with and without meaning, and whoever compares two runs has to see that."""
    keywords, both, line = _searches(law, ctx)
    print(line, file=sys.stderr)
    return both or keywords


def _model_errors(run):
    """Run a command that calls the model and turn its failures into one clear line and an exit code."""
    import anthropic

    try:
        return run()
    except (InvalidOutput, ModelRefused) as exc:   # InvalidOutput is a ValueError: it has to be caught first
        print(exc, file=sys.stderr)
        return EXIT_MODEL
    except ValueError as exc:            # personal data in the input, an unknown --org, a bad setting
        print(exc, file=sys.stderr)
        return EXIT_INPUT
    except anthropic.AuthenticationError:
        print("the Claude API rejected the credentials: run `ant auth login` or set ANTHROPIC_API_KEY", file=sys.stderr)
    except anthropic.PermissionDeniedError as exc:
        print(f"the credentials are not allowed to do this: {exc.message}", file=sys.stderr)
    except anthropic.NotFoundError:
        print("the Claude API does not know that model: check EU_AI_ACT_AGENT_MODEL", file=sys.stderr)
    except anthropic.RateLimitError:
        print("still rate limited after the retries: try again later", file=sys.stderr)
    except anthropic.APIStatusError as exc:
        print(f"the Claude API answered {exc.status_code}: {exc.message}", file=sys.stderr)
    except anthropic.APIConnectionError:
        print("could not reach the Claude API: check the network or ANTHROPIC_BASE_URL", file=sys.stderr)
    except anthropic.AnthropicError as exc:   # no credentials found, among others
        print(f"{exc}. Run `ant auth login` or set ANTHROPIC_API_KEY", file=sys.stderr)
    return EXIT_MODEL


def cmd_refresh(args) -> int:
    sources, watches = library_mod.read_sources(paths.law_dir(args.law) / "sources.yaml")
    library = Library(paths.index_path(args.law))
    code = library_mod.refresh(sources, watches, paths.cache_dir(args.law), library, notes_dir=args.notes, dry_run=args.dry_run)
    if args.dry_run or code == 2 or not library.path.exists():   # nothing was written to the index: the vectors stay as they are
        return code
    made, line = vectors.refresh(vectors.Settings.from_env(), library, vectors.Vectors(paths.vectors_path(args.law)))
    print(line)
    return code if made else 1


def cmd_check(args) -> int:
    ctx = Context.load(args.law)
    keywords, both, line = _searches(args.law, ctx)
    needs = retrieval.read_needs(paths.law_dir(args.law) / "retrieval.yaml")
    library = Library(paths.index_path(args.law))
    everything = [{"path": path, **chunk} for path in library.loaded() for chunk in library.chunks(path)]
    searches = {"keywords": keywords, **({"keywords and meaning": both} if both else {})}
    rows = retrieval.check(exam_mod.read_exam(paths.law_dir(args.law) / "exam.yaml"), needs, searches, everything, MAX_SEARCH)
    print(line)
    print(retrieval.table(rows, needs["limit"], args.detail))
    return 0


def cmd_status(args) -> int:
    paths.law_dir(args.law)
    library = Library(paths.index_path(args.law))
    rows = library.status() if library.path.exists() else []
    if not rows:
        print("the library is empty: run `eu-ai-act-agent library refresh`")
        return 0
    for row in rows:
        print(f"{row['chunks']:>5} chunks  {row['loaded_at'][:10]}  {row['name']}")
    print(f"\n{len(rows)} sources, {sum(r['chunks'] for r in rows)} chunks")
    return 0


def cmd_ask(args) -> int:
    question = " ".join((sys.stdin.read() if args.question == "-" else args.question).split())
    if not question:
        print("no question", file=sys.stderr)
        return EXIT_USAGE

    def run() -> int:
        ctx = Context.load(args.law)
        print(ask(ctx, Claude.from_env(), _search(args.law, ctx), question, args.org).text)
        return 0
    return _model_errors(run)


def cmd_report(args) -> int:
    name = re.sub(r"[^\w .,&-]", "", args.name, flags=re.UNICODE).strip().lstrip("-").strip()
    if not name:
        print("the company name is empty", file=sys.stderr)
        return EXIT_USAGE
    data = args.notes_file.read_text(encoding="utf-8")
    if not data.strip():
        print("the notes file is empty: it should hold what the company said about the AI it uses", file=sys.stderr)
        return EXIT_USAGE

    def run() -> int:
        ctx = Context.load(args.law)
        search = _search(args.law, ctx)
        text, _ = report_mod.draft(ctx, Claude.from_env(), search, data, name, args.date, args.org, args.lang,
                                   Library(paths.index_path(args.law)).pinned)
        target = args.out or paths.var_dir() / args.law / "reports" / f"{slug(name)[:60] or 'company'}-{args.date}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        print(text)
        print(f"Saved to {target}")
        return 0
    return _model_errors(run)


def cmd_exam(args) -> int:
    def run() -> int:
        ctx = Context.load(args.law)
        keywords, both, line = _searches(args.law, ctx)
        print(line, file=sys.stderr)
        search, llm = both or keywords, Claude.from_env()
        grader = Claude.from_env("EU_AI_ACT_AGENT_GRADER_MODEL")
        exam = exam_mod.read_exam(paths.law_dir(args.law) / "exam.yaml")

        def answer(question: str) -> Answer:
            return ask(ctx, llm, search, question)

        outcome = exam_mod.run(exam, answer, grader, set(args.case) if args.case else None, args.workers)
        outcome["search"] = line.removeprefix("search: ")   # saved with the score: two runs are only comparable with the same search
        print(exam_mod.table(outcome))
        print(f"Saved to {exam_mod.save(outcome, paths.var_dir() / args.law / 'exam')}")
        return 0 if outcome["passed"] or not outcome["complete"] else 1
    return _model_errors(run)


def _org(value: str) -> str:
    if not ORG_KEY.fullmatch(value):
        raise argparse.ArgumentTypeError("--org is a short key: lower-case letters, digits and dashes")
    return value


def _law(value: str) -> str:
    if not LAW_NAME.fullmatch(value):   # it becomes a folder name under etc/laws and under var: no dots, no slashes
        raise argparse.ArgumentTypeError("--law is a folder name: lower-case letters, digits and dashes")
    return value


def _date(value: str) -> str:
    if not ISO_DATE.fullmatch(value):
        raise argparse.ArgumentTypeError("the date goes as YYYY-MM-DD")
    return value


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="eu-ai-act-agent", description="A compliance information agent for the EU AI Act. "
                                "It answers with citations from the official texts. Not legal advice.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--law", type=_law, default=paths.DEFAULT_LAW, help="folder under etc/laws (default: ai-act)")
    sub = p.add_subparsers(dest="command", required=True)

    lib = sub.add_parser("library", help="the official sources on your machine").add_subparsers(dest="action", required=True)
    refresh = lib.add_parser("refresh", help="download the sources, reload the ones that changed, check EUR-Lex for a newer version")
    refresh.add_argument("--dry-run", action="store_true", help="download and count, without writing to the index")
    refresh.add_argument("--notes", type=Path, help="folder with your own notes, for sources of type file")
    refresh.set_defaults(fn=cmd_refresh)
    lib.add_parser("status", help="what is loaded").set_defaults(fn=cmd_status)
    check = lib.add_parser("check", help="does the first search find what each exam case needs? calls no model")
    check.add_argument("--detail", action="store_true", help="name the passages each search missed")
    check.set_defaults(fn=cmd_check)

    a = sub.add_parser("ask", help="an answer with citations")
    a.add_argument("question", help="the question, or - to read it from standard input")
    a.add_argument("--org", type=_org, help="key in etc/accepted-risks.yaml")
    a.set_defaults(fn=cmd_ask)

    r = sub.add_parser("report", help="the draft of a company's review report")
    r.add_argument("name", help="name of the company")
    r.add_argument("notes_file", type=Path, help="what the company said about the AI it uses; no personal data")
    r.add_argument("--date", type=_date, default=date.today().isoformat(), help="date of the company's data (YYYY-MM-DD)")
    r.add_argument("--lang", choices=sorted(labels.TEXT), default=labels.DEFAULT, help="language of the report (default: en)")
    r.add_argument("--org", type=_org, help="key in etc/accepted-risks.yaml")
    r.add_argument("--out", type=Path, help="where to save the draft (default: var/<law>/reports/)")
    r.set_defaults(fn=cmd_report)

    e = sub.add_parser("exam", help="run the exam and grade it")
    e.add_argument("--case", type=int, action="append", help="run only this case (repeatable)")
    e.add_argument("--workers", type=int, default=exam_mod.WORKERS, help="cases in parallel (default: 4)")
    e.set_defaults(fn=cmd_exam)
    return p


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):   # Windows consoles default to a legacy code page
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    try:
        return args.fn(args)
    except (ValueError, OSError, yaml.YAMLError) as exc:   # an unknown law, a broken settings file, a notes file that is not there
        print(exc, file=sys.stderr)
        return EXIT_INPUT


def run() -> None:
    sys.exit(main(sys.argv[1:]))


if __name__ == "__main__":
    run()
