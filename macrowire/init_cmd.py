"""`macrowire init` - the walkthrough that writes .env.

WHY THIS EXISTS
--------------------------------------------------------------------------
Before this command, a new install's first experience was: run `fetch`,
hit a missing-variable error, read it, hand-edit `.env`. The error message
is good and it stays; this makes the same path one command.

WHAT IT WILL NOT DO
--------------------------------------------------------------------------
Three refusals, and each is load-bearing rather than conservative:

  IT NEVER OVERWRITES.  An existing .env is refused outright. There is no
  --force and no merge mode. Overwriting a configuration file the operator
  wrote is the one thing this tool must not do, and a flag that permits it
  is a flag someone will pass by accident.

  IT NEVER PROMPTS WITHOUT A TERMINAL.  `fetch` is meant to run from cron
  or systemd. If `init` ever reached a scheduler it would block on a read
  that will never be answered, and a hung job is worse than a failed one -
  it holds a lock and reports nothing. Not a TTY means exit, immediately.

  IT MAKES NO NETWORK REQUEST.  Not to check the URL, not to verify the
  address. The values it collects are exactly the values that identify the
  operator to a public server, and collecting them must not itself be a
  request. A fork's URL may not exist yet either.
"""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values

from .config import REPO_ROOT

# How many times a field is re-asked before init gives up. A prompt that
# loops forever on an answer the user cannot get right is a prompt they
# have to kill; three attempts and the manual instructions is an exit.
MAX_ATTEMPTS = 3

# Sequences no .env file can carry back unchanged, whatever the quoting:
#
#   '     python-dotenv has no escape for a single quote inside the single
#         quotes _render() writes, and every other quoting style loses to
#         the second entry.
#   ${    the loader INTERPOLATES it on read - measured, in single quotes,
#         double quotes and unquoted alike - so ${TEAM} in a URL comes back
#         as the empty string with the braces gone.
#
# Refused at the prompt, where the operator can pick something else, rather
# than written and silently mangled on the next read.
_UNWRITABLE = ("'", "${")


# WHY THESE PREDICATES ARE HERE AND NOT IMPORTED FROM config.py
# --------------------------------------------------------------------------
# config.py validates the COMPOSED user_agent, not the variables:
#   MACROWIRE_CONTACT      config.py requires "@" in the composed UA
#   MACROWIRE_PROJECT_URL  config.py requires only that it is SET
#   SEC_CONTACT            config.py requires "@" and " ", in the
#                          sec_edgar branch of load_sources()
#
# THE ASYMMETRY RUNS ONE WAY ON PURPOSE: init is stricter than the loader,
# never looser. Everything init accepts, the loader accepts, so init can
# never write a file that then fails to load - which would be the worst
# possible outcome for a command whose whole job is a working first run.
# The reverse - init rejecting a value the loader would take - costs a
# retype at a prompt and is the price of catching a typo before it becomes
# a 403 mid-cycle. The URL check is the clearest case: the loader applies
# none, and requiring a scheme and a host here is new, not reuse.
#
# The direction only holds while config.py's rules stay where they are. If
# someone tightens the loader past these predicates the asymmetry inverts
# and init starts writing files that will not load, silently.
# `test_init_never_accepts_what_the_loader_rejects` runs both over the same
# values through the real load_sources() and is what fails when that day
# comes. Keep it, and keep these three in step with config.py.


def _validate_contact(value: str) -> str | None:
    if "@" not in value:
        return "cli.init.bad_contact"
    return None


def _validate_project_url(value: str) -> str | None:
    # Structure only. No reachability check: a fork's URL is frequently
    # correct and not yet resolvable, and a network call here would
    # contradict the module's own guarantee.
    parsed = urlparse(value)
    if not parsed.scheme or not parsed.netloc:
        return "cli.init.bad_url"
    return None


def _validate_sec_contact(value: str) -> str | None:
    # The space is the whole point: a bare address is answered with a 403.
    if "@" not in value or " " not in value:
        return "cli.init.bad_sec_contact"
    return None


# name, the one-line reason shown before the question, an example, and the
# check. Order is the order they are asked in, and it is deliberate: the
# two User-Agent halves together, then the SEC's separate requirement.
FIELDS = (
    ("MACROWIRE_CONTACT", "cli.init.why_contact",
     "you@example.com", _validate_contact),
    ("MACROWIRE_PROJECT_URL", "cli.init.why_project_url",
     "https://github.com/you/macrowire", _validate_project_url),
    ("SEC_CONTACT", "cli.init.why_sec_contact",
     "Jane Doe jane@example.com", _validate_sec_contact),
)

# The comment written above each value in the generated file, so the file
# explains itself to whoever opens it later - which is the only thing
# .env.example was doing for these three.
_FILE_NOTES = {
    "MACROWIRE_CONTACT": (
        "Contact address in the outbound User-Agent. Every source here is a",
        "public government or exchange server; identify yourself to them.",
    ),
    "MACROWIRE_PROJECT_URL": (
        "YOUR fork or install URL. This says what software is calling, as",
        "the address above says who is operating it. It has no default.",
    ),
    "SEC_CONTACT": (
        "The SEC requires the form 'Name email' and ENFORCES it - anything",
        "else is answered with HTTP 403. Note the space.",
    ),
}


def _render(values: dict[str, str]) -> str:
    """The file text, in the form config.py's loader actually reads.

    Values are SINGLE-quoted. python-dotenv treats an unquoted ` #` as the
    start of a comment and interpolates `${...}` in unquoted and
    double-quoted values alike; single quotes suppress both, and every one
    of the three fields can legitimately contain a `#` or a `$`. The cost
    is that a value containing a single quote cannot be written at all,
    and no quoting at all survives `${...}` - both are refused at the
    prompt instead. See _UNWRITABLE.
    """
    lines = [
        f"# Written by `python -m macrowire init` on {date.today().isoformat()}.",
        "# .env is gitignored and must never be committed.",
        "#",
        "# Every value here is read with no fallback default. If a source in",
        "# sources.yaml interpolates ${NAME} and NAME is unset, the config",
        "# loader raises rather than substituting an empty string.",
    ]
    for name, _, _, _ in FIELDS:
        lines.append("")
        lines.extend(f"# {note}" for note in _FILE_NOTES[name])
        lines.append(f"{name}='{values[name]}'")
    lines.append("")
    return "\n".join(lines)


def _existing_names(path: Path) -> list[str]:
    """What the file on disk sets, read the way the loader reads it.

    Names only. The values are the operator's contact details and there is
    no reason to echo them back at a terminal to say a file exists.
    """
    try:
        return [k for k in dotenv_values(path) if k]
    except Exception:
        # An unparseable .env is still an existing .env, and still refused.
        return []


def run(t, *, stdin=None, stdout=None, stderr=None, env_path=None,
        say=None) -> int:
    """Ask, validate, write. Returns the process exit code.

    The streams are parameters rather than `sys.stdin` reads so the tests
    can drive this without patching global state - in particular so the
    not-a-TTY test can hand it a stream whose isatty() is False and assert
    that it returns rather than blocks.
    """
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    path = Path(env_path) if env_path is not None else REPO_ROOT / ".env"
    if say is None:
        def say(text, indent="  "):
            print(indent + text, file=stdout)

    # FIRST, before anything that could block. A scheduler that somehow
    # reaches this command gets one line and a non-zero exit.
    if not _isatty(stdin):
        print(t("cli.init.not_a_tty"), file=stderr)
        print("  " + t("cli.init.not_a_tty_hint", path=path), file=stderr)
        return 1

    if path.exists():
        print(t("cli.init.exists", path=path), file=stderr)
        names = _existing_names(path)
        if names:
            print("  " + t("cli.init.exists_sets", names=", ".join(names)),
                  file=stderr)
        else:
            print("  " + t("cli.init.exists_sets_nothing"), file=stderr)
        print("  " + t("cli.init.exists_refuse"), file=stderr)
        print("  " + t("cli.init.exists_hint", path=path), file=stderr)
        return 1

    say(t("cli.init.heading", path=path), indent="")
    values: dict[str, str] = {}
    for name, why_key, example, validate in FIELDS:
        print(file=stdout)
        say(t(why_key))
        say(t("cli.init.example", example=example))
        try:
            value = _ask(t, name, validate, stdin, stdout, stderr, say)
        except _Cancelled:
            print(file=stdout)
            print(t("cli.init.cancelled"), file=stderr)
            return 1
        if value is None:
            print(t("cli.init.give_up", name=name, attempts=MAX_ATTEMPTS),
                  file=stderr)
            print("  " + t("cli.init.give_up_hint", name=name), file=stderr)
            return 1
        values[name] = value

    _write(path, _render(values))

    print(file=stdout)
    say(t("cli.init.written", path=path), indent="")
    say(t("cli.init.written_sets",
          names=", ".join(name for name, _, _, _ in FIELDS)))
    say(t("cli.init.next", command="python -m macrowire fetch"))
    return 0


class _Cancelled(Exception):
    """Ctrl-C or end of input. Nothing has been written at this point."""


def _isatty(stream) -> bool:
    try:
        return bool(stream.isatty())
    except Exception:
        # A stream that cannot say is not a terminal. Guessing the other way
        # is the guess that hangs.
        return False


def _ask(t, name, validate, stdin, stdout, stderr, say) -> str | None:
    """One field. The value, or None once the attempts are spent."""
    for _ in range(MAX_ATTEMPTS):
        print(f"{name}: ", end="", file=stdout)
        stdout.flush()
        try:
            line = stdin.readline()
        except KeyboardInterrupt:
            raise _Cancelled from None
        if line == "":
            raise _Cancelled
        value = line.strip()

        problem = None
        token = ""
        if not value:
            problem = "cli.init.empty"
        elif any(token in value for token in _UNWRITABLE):
            token = next(tok for tok in _UNWRITABLE if tok in value)
            problem = "cli.init.unwritable"
        else:
            problem = validate(value)

        if problem is None:
            return value
        # Say why, then ask again. A rejection that does not say what was
        # wrong produces the same answer typed more slowly.
        say(t(problem, name=name, token=token), indent="  ")
    return None


def _write(path: Path, text: str) -> None:
    """Create the file, or fail. O_EXCL is the second exists-check.

    The first is in run(), before any prompting, so the operator is told
    early rather than after typing three values. This one closes the gap
    between that check and this write, and it is the check that cannot be
    raced. 0600 because .gitignore files .env under "# Secrets" and this
    one carries the operator's contact details.
    """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
