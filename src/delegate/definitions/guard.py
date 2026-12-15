"""The guards of the rendered agents.

The renderer puts these guards into each agent file. A verifier keeps a Bash
that runs only the read commands, the gates of its declaration and the writes
to a temp directory, and a Write that writes only to a temp directory. A
specialist keeps a full shell without `git push`. The Claude Code half gets
each guard as a hook, and the OpenCode half gets the permission maps.
"""

from __future__ import annotations

from .declaration import GATE_COMMAND, GATE_FLAG_VALUE, READ_PREFIX_MARK

# --- The verifier's guarded Bash --------------------------------------------
#
# A verifier with no Bash cannot run the gates, so the coordinator runs them
# instead. The verifier keeps Bash and loses every command that writes. The
# tables below are the single source for three artifacts: the Claude Code hook,
# the OpenCode permission map, and the table in SKILL.md.

#: The marker that makes the guard identifiable in a rendered file. The hook
#: text changes with the tables; the marker does not.
VERIFIER_GUARD_MARKER = "# agent-definitions:verifier-guard"

#: Commands the verifier may run. Each entry matches the command alone or the
#: command with arguments, and never a longer command name: "ls" does not match
#: "lsof". The list holds only what every verifier needs. A build tool or a
#: tracker CLI is one repository's gate: its declaration names it in
#: gateCommands or getOnlyCommands.
VERIFIER_READ_COMMANDS: tuple[str, ...] = (
    "git diff",
    "git log",
    "git show",
    "git grep",
    "git status",
    "git ls-files",
    "git ls-tree",
    "git rev-parse",
    "git merge-base",
    "git worktree list",
    "git branch --show-current",
    "ls",
    "cat",
    "head",
    "tail",
    "sed -n",
    "grep",
    "rg",
    "find",
    "wc",
    "diff",
    "jq",
    "shasum",
    "stat",
    "readlink",
    "file",
    "which",
    "env",
    "pwd",
    "echo",
    "printf",
    "date",
    "mktemp",
    "python3",
    "bash -c",
)

#: Commands that write. The guard permits one only when every path argument is
#: in a temp directory.
VERIFIER_TEMP_WRITE_COMMANDS: tuple[str, ...] = ("mkdir", "mv", "rm", "tee", "touch")

#: Commands the guard permits when the LAST path argument is in a temp
#: directory. The earlier path arguments are sources, and a read of any path is
#: a read. The verifier method needs this: it copies the worktree into a temp
#: directory to prove a check red. For "cp" the last path is the destination;
#: for "cd" it is the new working directory. "mv" stays out of this group: it
#: removes its source.
VERIFIER_TEMP_DEST_COMMANDS: tuple[str, ...] = ("cp", "cd")

#: The temp prefixes of the verifier guards. On macOS `/tmp` and `/var` are
#: symbolic links to `/private/tmp` and `/private/var`, and a program that
#: resolves a temp path (`pwd -P`, `realpath`, `os.path.realpath`) gives the
#: `/private` form. So each fixed prefix is here in its short form and in its
#: `/private` form (#300).
VERIFIER_TEMP_PATH_PREFIXES: tuple[str, ...] = ("/tmp/", "/private/tmp/", "$TMPDIR", "/var/folders/", "/private/var/folders/")

#: The options of `env` that the guard removes with `env` (#158). Each one
#: changes only the environment of the command, or the output of a bare `env`.
#: "-u" and "--unset" take the next word, and "-u<name>" and "--unset=<name>"
#: are the same options. Each other option is a deny: -S runs the words of a
#: string, -C changes the directory, -P changes the search path, and -a changes
#: the name of the command.
VERIFIER_ENV_OPTIONS: tuple[str, ...] = ("-i", "-0", "-", "--ignore-environment", "--null")

#: The read commands that the guard does not permit behind `env` (#158). The
#: guard cannot examine the command that they run. The gates need them as the
#: first word of a segment, not behind `env`.
VERIFIER_ENV_HIDDEN_READS: tuple[str, ...] = ("bash -c", "python3")

#: The options of `find` that run a command or write a file (#158). find (and
#: bfs, with -rm) reads each of them as a separate word, with no abbreviation.
VERIFIER_FIND_DENIED_OPTIONS: tuple[str, ...] = (
    "-exec",
    "-execdir",
    "-ok",
    "-okdir",
    "-delete",
    "-rm",
    "-fprint",
    "-fprint0",
    "-fprintf",
    "-fls",
)

#: The options of `rg` that run a command (#158): --pre runs a command on each
#: file that it searches, and --hostname-bin runs a command for the hostname of
#: a hyperlink. rg accepts no abbreviation of a long option.
VERIFIER_RG_DENIED_OPTIONS: tuple[str, ...] = ("--pre", "--hostname-bin")

#: The long option of `mktemp` that names the directory of the file (#161),
#: and each prefix of it down to "--t". GNU mktemp accepts a unique prefix of a
#: long option, and no other long option of mktemp starts with "--t".
MKTEMP_TMPDIR_OPTIONS = ["--tmpdir"[:n] for n in range(3, len("--tmpdir") + 1)]

#: The short options of `file` that take an argument (#161). In a cluster of
#: short options, file reads the rest of the word after one of them as its
#: argument, so a "C" after it is no option: "-mC" is the magic file "C". A
#: "C" before it is -C: "-Cm" compiles. A letter that is not in this text makes
#: the guard read further, so a letter that is missing gives a deny, never a
#: hole.
FILE_ARGUMENT_SHORT_OPTIONS = "efFmMP"

#: The deny message of a mktemp template that is not in a temp directory (#161).
MKTEMP_TEMPLATE_MESSAGE = (
    "A mktemp template that is not a temp path makes a file outside a temp directory. Give no template "
    "(mktemp, mktemp -d), a temp path (mktemp /tmp/x.XXXXXX), or -t with one name and no / (mktemp -d -t x)."
)

#: The deny message of a nix command whose flake folder has no .git entry, at it or above it (#381). $nf is the
#: flake folder.
NIX_PATH_FLAKE_MESSAGE = (
    "The flake folder [$nf] of this nix command has no .git entry, at it or above it. Nix copies such a folder "
    "into the Nix store on each command, build output included. From this folder, run nix develop <git tree> -c "
    "<command>, with <git tree> the temporary copy of the engine in a delegate run, or else the tree that you "
    "copied. Do not run nix build or nix flake ... in a folder with no .git entry."
)

#: The shell functions `ngit` and `nixck` (#381). Nix reads a folder with no
#: `.git` entry, at it or above it, as a path flake, and each nix command
#: there copies the whole folder into the Nix store, build output included.
#:
#: `ngit` returns 0 when the directory $1, or a directory above it, holds a
#: `.git` entry: a directory, or the pointer file of a worktree. It adds "/.."
#: to the path for each step up, so the file system resolves each step as the
#: kernel does, also through a symbolic link. It stops at the root, where
#: "/.." is the same directory. A path that does not exist returns 1. It starts
#: no process.
#:
#: `nixck` tests the command "$g" when its first word is `nix`. The flake folder
#: is the first word after `nix` that is a flake reference, before `-c`,
#: `--command` or `--`. A word that starts with "-" is an option. A word with
#: no ":", "/", "#", "?" or "." is a word of the subcommand (`flake check`). A
#: flake reference that starts with "/", "." or "$TMPDIR", or that starts with
#: "path:" with the prefix removed, is a path, with its "#" and "?" parts
#: removed. A relative path counts from $cdd, the directory of the last `cd`
#: of the command, or else the working directory. Each other flake reference
#: (`nixpkgs#hello`, `git+file:///x`) is not a path: Nix copies no folder for
#: it, so the function returns 0. With no flake reference, the flake folder is
#: $cdd. When `ngit` returns 1 for the flake folder, the function denies the
#: segment. The guard calls it before it removes the `nix develop` prefix, and
#: again after it removes `env`, so `env -u X nix develop -c ...` and
#: `nix develop -c env nix build` are tested too.
NIX_FLAKE_FOLDER_CHECK = " ".join(
    [
        r"""ngit() { nd=$1; nn=0; while [ "$nn" -lt 128 ]; do [ -e "$nd/.git" ] && return 0;""",
        r"""[ "$nd/.." -ef "$nd" ] && return 1; nd=$nd/..; nn=$((nn+1)); done; return 1; };""",
        r"""nixck() { case "$g" in nix|"nix "*) ;; *) return 0 ;; esac; nf=;""",
        r"""for nw in ${g#nix}; do case "$nw" in -c|--command|--) break ;; -*) continue ;; esac;""",
        r"""nw=${nw//\"/}; nw=${nw//\'/}; nw=${nw//\\/};""",
        r"""case "$nw" in path:*) nf=${nw#path:} ;; /*|.*|'$TMPDIR'*) nf=$nw ;; *[:/#?.]*) return 0 ;; *) continue ;; esac;""",
        r"""break; done; nf=${nf%%[#?]*}; case "$nf" in '$TMPDIR'*) nf=$td${nf#'$TMPDIR'} ;; esac;""",
        r"""case "$nf" in '') nf=$cdd ;; /*) ;; *) nf=${cdd%/}/$nf ;; esac;""",
        f'ngit "$nf" || deny "$seg" "{NIX_PATH_FLAKE_MESSAGE}"; }}',
    ]
)

#: The deny message of a mktemp directory that is not a temp path (#161).
MKTEMP_DIRECTORY_MESSAGE = "mktemp makes its file in the directory of -p or --tmpdir, so that directory must be a temp path."

#: The deny message of a mktemp template with a "/" when -p, --tmpdir or -t
#: is in the command (#161). mktemp then makes the template in that directory
#: or in the system temp directory, not in the working directory.
MKTEMP_SLASH_MESSAGE = (
    "After -p, --tmpdir or -t, mktemp makes the template in that directory or in the system temp directory, "
    "so a template with a / can name a path in a git tree there. Give one name with no / (mktemp -p /tmp xXXXXXX)."
)


def _exact_or_prefix(commands: tuple[str, ...]) -> str:
    """A bash case pattern. It matches each command alone or with arguments."""
    return "|".join(f'"{c}"|"{c} "*' for c in commands)


def _temp_path_pattern() -> str:
    """A bash case pattern for a path in a temp directory."""
    return "|".join(f"'{p}'*" if "$" in p else f"{p}*" for p in VERIFIER_TEMP_PATH_PREFIXES)


#: The most directories that a guard reads below one path when it looks for a
#: `.git` entry in that path (#125). A walk stops at this count. A write target
#: that holds such a directory is then a deny, because the guard cannot tell
#: that the directory holds no git tree. A walk of 2000 directories took about
#: 0.4 s on a macOS host (measured 2026-10-20).
TREE_SEARCH_LIMIT = 2000

#: The python3 text that defines the tree search of the guards. It reads the
#: hook input `j`. Each search reads the file system in the python3 process
#: that the guard starts anyway, so it starts no git process (#106, #125). A
#: git tree is a directory that holds a `.git` entry: a directory, or the
#: pointer file of a worktree. Each name that it gives has no `/private` prefix.
#:
#: - `u` removes a `/private` prefix.
#: - `up(P)` gives the git tree that holds the path P: P or the nearest
#:   directory above it with a `.git` entry. It is empty when no such
#:   directory exists.
#: - `cw()` gives the working directory of the hook: the absolute `cwd` of the
#:   input, or else the working directory of the process, with no `..`
#:   component. Claude Code documents `cwd` as a common field of the hook
#:   input: "Current working directory when the hook is invoked"
#:   (code.claude.com/docs/en/hooks.md, read 2026-10-19).
#: - `top()` gives the git toplevel of the working directory of the hook
#:   (#106): `up` of `cw()`.
#: - `dn(h,b)` walks the directory b, and gives the first git tree below it
#:   whose name with a "/" starts with the text h. It goes only into a
#:   directory whose name with a "/" starts with h, or starts h. It does not go
#:   into a git tree that it found, and it does not follow a symbolic link. When
#:   it reads TREE_SEARCH_LIMIT directories and finds no such tree, it gives
#:   "+" and b. It is empty when it finds no tree.
#:
#: The text holds no single quote, so a single-quoted shell word holds it as a
#: literal.
TOPLEVEL_FINDER = (
    'u=lambda s: s[8:] if s.startswith("/private/") else s; '
    'up=lambda P: next((u(str(x)) for x in (P,*P.parents) if (x/".git").exists()),""); '
    'w=j.get("cwd"); '
    'cw=lambda: os.path.normpath(w if isinstance(w,str) and w.startswith("/") else os.getcwd()); '
    "top=lambda: up(pathlib.Path(cw())); "
    "dn=lambda h,b: next((r for k,(D,ds,fs) in enumerate(os.walk(b)) for r in ("
    f'"+"+b if k>={TREE_SEARCH_LIMIT} else '
    '(u(D) if (u(D)+"/").startswith(h) else ds.clear()) if ".git" in ds+fs else '
    'ds.__setitem__(slice(None),[x for x in ds if (lambda e: e.startswith(h) or h.startswith(e))(u(os.path.join(D,x))+"/")]),'
    ') if r),"")'
)

#: The python3 text that reads $TMPDIR from the environment of the hook (#166).
#: It needs `u` and `up` of TOPLEVEL_FINDER. `t` is the value without a trailing
#: "/". `ts` is the same value when it is a safe temp directory, and it is empty
#: otherwise. The Bash guard and the Write guard use `ts` as one more temp
#: prefix, with a "/" after it, so the two guards accept the same paths. A
#: value is safe when it is an absolute path with at least two components, has
#: no empty, "." or ".." component, is not the home directory or a parent of
#: it, and is not inside a git tree (`up`). The guards compare a path with the
#: value as text, so a value with a "." or an empty component could hide a
#: parent of the home directory from that test. The home directory is the
#: value of `~` (`$HOME`, or else the password database). The two sides of the
#: home test have no "/private" prefix. A value that is not safe adds no
#: prefix, and only the fixed prefixes count.
#:
#: The guards also use `tu`, the safe value without a "/private" prefix, when
#: it still has at least two components, as a temp prefix. On macOS `/var` and
#: `/tmp` are symbolic links to `/private/var` and `/private/tmp`, so a value
#: such as `/private/var/tmp/x` and the short form `/var/tmp/x` name the same
#: directory. The working directory of the Bash guard has no "/private"
#: prefix, so without `tu` a relative target under such a value was a deny,
#: and the same target as an absolute path was not (#300). `tp` holds each
#: of `ts` and `tu` that is not empty, with a "/" after it.
SAFE_TEMP_DIRECTORY = (
    't=os.environ.get("TMPDIR","").rstrip("/"); '
    'hm=u(os.path.expanduser("~").rstrip("/")); '
    'ts=t if t.startswith("/") and len(t.split("/"))>2 and not {"",".",".."}&set(t.split("/")[1:]) '
    'and not (hm+"/").startswith(u(t)+"/") and not up(pathlib.Path(t)) else ""; '
    'tu=u(ts) if u(ts).count("/")>1 else ""; '
    'tp=tuple(x+"/" for x in (ts,tu) if x)'
)

#: The python3 text that finds the git trees of the write targets of a
#: command `c` (#125). The Bash guard reads the targets later, in the shell, so
#: this text takes each word that can be a temp write target, and more. It
#: removes each quote and backslash, as the shell check does, and divides the
#: text at each space. It also divides each word at each separator and
#: redirection sign. In each word and each part, each text from a temp prefix
#: (`/tmp/`, `/var/folders/`, each prefix `tp` of the safe value of $TMPDIR,
#: or `$TMPDIR`) to the end is a path (#166). A path gets the
#: value of $TMPDIR (`t`) in place of a leading `$TMPDIR`, loses a `/private`
#: prefix, and each `//` and `/./` in it becomes one `/`, as in
#: IN_TOPLEVEL_CHECK. A path with a pattern or an expansion character (`*`,
#: `?`, `[`, `{` or `$`) counts only up to the first such character. The set
#: `V` holds, for each path, the git tree that holds it (`up`), and the first
#: git tree that it holds (`dn`). An extra path is no risk: each name in `V` is
#: a real git tree, or a directory that the walk could not search.
#:
#: A relative write target counts from the working directory (#159). When the
#: working directory is in no git tree (`r` is empty), each word and each part
#: that does not start with `/`, `$`, `~` or `=` is also a path: the working
#: directory, a "/" and the part, with no `/private` prefix, and each `//` and
#: `/./` made one `/`. Only such a path that starts with `/tmp/`,
#: `/var/folders/` or a prefix of `tp` (the prefixes `F`) counts, because the
#: shell check denies each other relative target by the temp rule. The test is on the full path, not on the working
#: directory: from `/`, the part `tmp/x` is the temp path `/tmp/x`. When the
#: working directory is in a git tree, the shell check denies each relative
#: target by the toplevel `r`, so the finder reads no more directories there.
TARGET_TREE_FINDER = (
    's=(c if isinstance(c,str) else "").replace(chr(34),"").replace(chr(39),"").replace(chr(92),""); '
    'F=("/tmp/","/var/folders/")+tp; K=F+("$TMPDIR",); '
    'X={x for z in s.split() for p in (z,*re.split("[;&|<>()`]",z)) for i in range(len(p)) if p.startswith(K,i) '
    'for x in (re.sub("/(?:[.]/|/)+","/",u(t+p[i+7:] if p.startswith("$TMPDIR",i) else p[i:])),) if x.startswith("/")}; '
    'X|={x for z in s.split() for p in (z,*re.split("[;&|<>()`]",z)) if p and p[0] not in "/$~=" '
    'for x in (re.sub("/(?:[.]/|/)+","/",u(cw()+"/"+p)),) if x.startswith(F)} if not r else set(); '
    'G=lambda x: min([i for i in map(x.find,"*?[{$") if i>=0] or [-1]); '
    'A=lambda x,g: (pathlib.Path(x[:g]),x[:g],x[:x[:g].rfind("/")] or "/") if g>=0 '
    'else (lambda P: (P,str(P).rstrip("/")+"/",str(P)))(pathlib.Path(x)); '
    "V={v for x in X for P,h,b in (A(x,G(x)),) for v in (up(P),dn(h,b)) if v}"
)

#: The shell text that reads a hook input from stdin for the verifier guard. It
#: prints these lines: the git toplevel of the working directory (`top()`),
#: the value of $TMPDIR without a trailing "/", the working directory
#: (`cw()`) without a "/private" prefix, the safe value of $TMPDIR (`ts` of
#: SAFE_TEMP_DIRECTORY, or an empty line), one line for each git tree of
#: TARGET_TREE_FINDER and of the toplevel, one line with "+" for each directory
#: that a walk could not search, and ":" with the command. The guard then fails
#: closed when the command is empty: no command string, or a key that is
#: absent, or a body that is not JSON, ends python3 with a non-zero status and
#: no output. A line with a newline in it ends python3 in the same way.
HOOK_COMMAND_READER = (
    "python3 -c 'import json,os,pathlib,re,sys; j=json.load(sys.stdin); c=j[\"tool_input\"][\"command\"]; "
    f"{TOPLEVEL_FINDER}; r=top(); "
    f"{SAFE_TEMP_DIRECTORY}; "
    f"{TARGET_TREE_FINDER}; "
    "L=[r,t,u(cw()),ts,*sorted(V|{r}-{\"\"})]; "
    "(\"\\n\" in \"\".join(L)) and sys.exit(5); "
    "sys.stdout.write(\"\\n\".join(L)+\"\\n:\"+(c if isinstance(c, str) else \"\"))'"
)


def _prefixes(option: str, shortest: int) -> list[str]:
    return [option[:n] for n in range(shortest, len(option) + 1)]


#: The long output option of a GET-only command, and each of its prefixes
#: down to "--o" (#141, #165). A command built on argparse accepts a unique
#: prefix of a long option, so "--out <path>" is the same option as
#: "--output <path>", and "agent-definitions render --ou <path>" writes to
#: <path>.
GET_ONLY_OUTPUT_OPTIONS = _prefixes("--output", 3)

#: The shell text that examines the arguments of a GET-only command. It reads
#: "$@", strips quote and backslash characters from each word, and denies a
#: method flag, a body flag and an output flag, in each spelling. A hyphen-led
#: word that is not a double-hyphen option is a short flag or a cluster of
#: short flags (-sX, -XPOST, -dBODY), and it is denied when it holds X, d, f,
#: F or o. An output flag is the one exception: its path must be in a temp
#: directory, by the same rule as the temp-write commands. The output flag is
#: -o, --output, or a prefix of --output in GET_ONLY_OUTPUT_OPTIONS.
GET_ONLY_ARGUMENT_CHECK = (
    "k=0; "
    'for a in "$@"; do '
    'if [ "$k" = 1 ]; then k=0; istmp "$a" || deny "$seg" "An output path is outside a temp directory."; continue; fi; '
    r'''a=${a//\"/}; a=${a//\'/}; a=${a//\\/}; '''
    'case "$a" in '
    f'{"|".join(f"{o}=*" for o in GET_ONLY_OUTPUT_OPTIONS)}) '
    'istmp "${a#*=}" || deny "$seg" "An output path is outside a temp directory." ;; '
    f'{"|".join(GET_ONLY_OUTPUT_OPTIONS)}|-o) k=1 ;; '
    '-o?*) istmp "${a#-o}" || deny "$seg" "An output path is outside a temp directory." ;; '
    "--method|--method=*|--request|--request=*|--data*|--input|--input=*"
    '|--field|--field=*|--raw-field|--raw-field=*) deny "$seg" "This command reads only; $a makes it a write." ;; '
    "--*) ;; "
    '-*[XdfFo]*) deny "$seg" "This command reads only; $a makes it a write or opens an output file." ;; '
    "esac; "
    "done; "
    '[ "$k" = 0 ] || deny "$seg" "An output flag needs a path argument."'
)


#: The long option of `git diff`, `git log` and `git show` that writes a file
#: (#140). The guard denies each prefix down to "--o" as this option, whether
#: or not git accepts that prefix (#160, #165): git 2.54.0 rejects "--outp="
#: and "--o=" for `git log`, `git show` and `git diff`. After `git grep`,
#: "--o" is with the run options below: it is also a prefix of
#: --open-files-in-pager, and the guard denies it with each path.
GIT_OUTPUT_OPTION = "--output"

#: The long option of `git grep` that runs a command on the files that match
#: (#140). "-O" is its short form. Each prefix down to "--o" is the same
#: option: git 2.54 runs the command for "--op=cat".
GIT_PAGER_OPTION = "--open-files-in-pager"

#: The short options of `git grep` that take an argument. In a cluster of short
#: options, git reads the rest of the word after one of them as its argument,
#: so an "O" after it is no option: "-eFOO" is the pattern FOO. An "O" before
#: it is -O: "-iOcat" runs cat. A letter that is not in this text makes the
#: guard read further, so a letter that is missing gives a deny, never a hole.
GIT_GREP_ARGUMENT_SHORT_OPTIONS = "efmABC"


def _git_read_argument_check(grep: bool) -> str:
    """The shell text that examines the arguments of a git read command (#140).

    It reads "$@", and it strips quote and backslash characters from each
    word, as GET_ONLY_ARGUMENT_CHECK does. It denies --output in each form and
    each prefix, unless its path is in a temp directory (`istmp`), by the rule
    of a GET-only output flag. With `grep`, it also denies -O,
    --open-files-in-pager in each form and each prefix, and a cluster of short
    options that holds an "O" before an option that takes an argument. The
    message names the option. A "--" does not end the test: a pathspec that
    looks like an option gives a deny, never a hole.
    """
    # After `git grep`, the run options below hold "--o".
    output = "|".join(_prefixes(GIT_OUTPUT_OPTION, 4 if grep else 3))
    run = "The option $a runs a command on the files that match, so it is not permitted."
    pager = (
        f'{"|".join(["--o", *_prefixes(GIT_PAGER_OPTION, 4)])}) deny "$seg" "{run}" ;; '
        "--*) ;; "
        f'-[!-]*) gw=${{a#-}}; gw=${{gw%%[{GIT_GREP_ARGUMENT_SHORT_OPTIONS}]*}}; '
        f'case "$gw" in *O*) deny "$seg" "{run}" ;; esac ;; '
        if grep
        else ""
    )
    return (
        "k=0; "
        'for a in "$@"; do '
        'if [ "$k" = 1 ]; then k=0; istmp "$a" || deny "$seg" '
        '"The option $go writes a file, so its path must be in a temp directory."; continue; fi; '
        r"""a=${a//\"/}; a=${a//\'/}; a=${a//\\/}; """
        'case "${a%%=*}" in '
        f'{output}) case "$a" in *=*) istmp "${{a#*=}}" || deny "$seg" '
        '"The option $a writes a file, so its path must be in a temp directory." ;; '
        "*) k=1; go=$a ;; esac ;; "
        f"{pager}"
        "esac; "
        "done; "
        '[ "$k" = 0 ] || deny "$seg" "The option $go needs a path argument."'
    )


#: The shell text that divides the command text "$s" into the array "segs". It
#: reads "$s" one character at a time, and it divides at &&, ||, ;, |, & and a
#: newline only outside quotes. An "&" next to a redirection sign (2>&1, >&2,
#: <&3, &>file, &>>file) is part of the redirection, and it does not divide.
#: A redirection sign that a backslash escapes is a literal, so the "&" after
#: it divides (echo \>& rm). $l is 1 when the last character in the segment
#: is an escaped one, and $b holds that value for the character before $c.
#: It reads quotes as bash and zsh do: a single quote ends at the next single
#: quote; a double quote ends at the next double quote that no backslash
#: escapes; outside quotes, a backslash makes the next
#: character a literal. An unquoted "#" starts a comment, and a quote or a
#: backslash in a comment does nothing until the next newline.
#:
#: An ANSI-C quote ($'...') starts at a single quote after an unquoted "$"
#: that no backslash escapes, and it ends at the next single quote that no
#: backslash escapes (#238). A "$" before the "$" ("$$'a'") also counts, so
#: the divider can read a single-quoted string as an ANSI-C quote. The guard
#: denies each word with an unquoted "$", so that word denies in each reading.
#:
#: Four forms read quotes in their own way: a command substitution ($( and the
#: backtick), a parameter expansion with braces, an ANSI-C quote ($') and a
#: here-document (<<). A command substitution, a backtick and a here-document
#: always make the divider divide at each separator, also inside quotes, as
#: the guard did before. Each of these differences gives more segments, never
#: fewer, so a separator that the shell sees always divides the command. The
#: guard reads the command in two passes (#238). In the first pass ($dp is
#: "P"), the divider reads "${" and "$'" as above, so a "|", ";" or "&" in
#: the quotes of a word with "$" does not divide the command, and the deny
#: message names the full word. When the text holds "${" or "$'", the second
#: pass ($dp is "L") divides at each separator, also inside quotes, as the
#: guard did before #238, and it tests each segment again. So each command
#: that the guard of 1.15.0 denied still denies. The test for the forms reads
#: "$u", the command text without each backslash-newline, because the shell
#: removes a backslash-newline before it reads a form ($\<newline>( is a
#: command substitution).
#:
#: At the end, $q holds "s", "d" or "a" when a quote is not closed. The guard
#: then cannot read the command, and it fails closed.
COMMAND_DIVIDER = " ".join(
    [
        r"""q=; case "$u" in *'`'*|*'$('*|*'<<'*) q=L ;; *'${'*|*"\$'"*) [ "$dp" = P ] || q=L ;; esac;""",
        r"""segs=(); o=; e=0; l=; i=0; n=${#s};""",
        r"""while [ "$i" -lt "$n" ]; do c=${s:$i:1}; i=$((i+1));""",
        r"""if [ "$e" = 1 ]; then e=0; l=1; o+=$c; continue; fi; b=$l; l=;""",
        r"""case "$q" in""",
        r"""s) [ "$c" = "'" ] && q=; o+=$c; continue ;;""",
        r"""d) case "$c" in '\') e=1 ;; '"') q= ;; esac; o+=$c; continue ;;""",
        r"""a) case "$c" in '\') e=1 ;; "'") q= ;; esac; o+=$c; continue ;;""",
        r"""esac;""",
        r"""case "$c" in""",
        r"""$'\n'|';'|'|') segs+=("$o"); o=; [ "$c$q" = $'\n'c ] && q=; continue ;;""",
        r"""'&') case "${b:-${o#"${o%?}"}}${s:$i:1}" in '>'*|'<'*|*'>') ;;""",
        r"""*) [ "${s:$i:1}" = '&' ] && i=$((i+1)); segs+=("$o"); o=; continue ;; esac ;;""",
        r"""esac;""",
        r"""[ -n "$q" ] || case "$c" in "'") q=s; [ "$b" != 1 ] && [ "${o#"${o%?}"}" = '$' ] && q=a ;;""",
        r"""'"') q=d ;; '\') e=1 ;; '#') q=c ;; esac;""",
        r"""o+=$c;""",
        r"""done;""",
        r"""segs+=("$o")""",
    ]
)


#: The shell function `inwt`. It returns 0 when its argument, a temp path as
#: text, can name a git tree of the array $gt, a path in it, or a directory that
#: holds it (#106, #125). A remove or a move of such a directory changes the
#: tree too. It returns 3 when the path can name a directory of the array $gb,
#: or a directory that holds it: a walk could not search that directory for a
#: git tree. It sets $wr to the tree or the directory. It returns 1 otherwise.
#: It reads the path as the shell will: it removes each quote and backslash,
#: puts the value of $TMPDIR ($td) in place of a leading "$TMPDIR", and removes
#: a "/private" prefix. It then makes each "//" and "/./" one "/". A path that
#: still holds a pattern or an expansion character (*, ?, [, { or $) can name
#: more than one path, so only the text before the first such character
#: counts: the path matches when that text starts the tree or starts with it.
#: Otherwise it removes a trailing "/" or "/.", and compares the full path. It
#: starts no process.
IN_TOPLEVEL_CHECK = " ".join(
    [
        r"""inwt() { wp=${1//\"/}; wp=${wp//\'/}; wp=${wp//\\/};""",
        r"""case "$wp" in '$TMPDIR'*) wp=$td${wp#'$TMPDIR'} ;; esac;""",
        r"""case "$wp" in /private/*) wp=${wp#/private} ;; esac;""",
        r"""while :; do case "$wp" in *//*) wp=${wp%%//*}/${wp#*//} ;; */./*) wp=${wp%%/./*}/${wp#*/./} ;; *) break ;; esac; done;""",
        r"""case "$wp" in *'*'*|*'?'*|*'['*|*'{'*|*'$'*)""",
        r"""wh=${wp%%'*'*}; wh=${wh%%'?'*}; wh=${wh%%'['*}; wh=${wh%%'{'*}; wh=${wh%%'$'*};""",
        r"""for wr in "${gt[@]}"; do case "$wr/" in "$wh"*) return 0 ;; esac; case "$wh" in "$wr"/*) return 0 ;; esac; done;""",
        r"""for wr in "${gb[@]}"; do case "$wr/" in "$wh"*) return 3 ;; esac; case "$wh" in "$wr"/*) return 3 ;; esac; done;""",
        r"""return 1 ;; esac;""",
        r"""while :; do case "$wp" in */.) wp=${wp%/.} ;; */) wp=${wp%/} ;; *) break ;; esac; done;""",
        r"""for wr in "${gt[@]}"; do case "$wp" in "$wr"|"$wr"/*) return 0 ;; esac; case "$wr" in "$wp"/*) return 0 ;; esac; done;""",
        r"""for wr in "${gb[@]}"; do case "$wr" in "$wp"|"$wp"/*) return 3 ;; esac; done; return 1; }""",
    ]
)


#: The shell function `rl`. It sets $rp to the path that a write target, its
#: argument, names (#159). An absolute path, a path that starts with "$", "~"
#: or "=", and a path with a pattern or an expansion character (*, ?, [, { or
#: $) stay as they are, so the temp test reads them as before. When the working
#: directory $wd is in no git tree ($wt is empty), a relative path counts from
#: $wd, as the path of a `cd` does (#131): $rp is $wd, a "/" and the path. When
#: $wd is in the git toplevel $wt, a relative path with no ".." component is in
#: that toplevel, so the path stays as it is, and the deny gives the message
#: of 1.8.0. The path may be in one pair of quotes. A quote
#: or a backslash in another place stays as it is: the guard divides a segment
#: into words at each space, also inside quotes, so the word can be part of a
#: longer path. After a `cd` in the same command ($cdx is 1), the working
#: directory of the later segments is not $wd, so the path stays as it is. A
#: path that stays as it is and is not absolute fails the temp test. The
#: caller then tests $rp with each rule of an absolute path: a temp path, no
#: ".." component, not in a git tree and not holding one. It starts no process.
RELATIVE_TARGET_RESOLVER = " ".join(
    [
        r"""rl() { rp=$1; [ "$cdx" = 0 ] && [ -z "$wt" ] && [ -n "$wd" ] || return 0; rw=$1;""",
        r"""case "$rw" in "'"?*"'"|'"'?*'"') rw=${rw#?}; rw=${rw%?} ;; esac;""",
        r"""case "$rw" in ''|/*|'~'*|'='*|*\'*|*\"*|*\\*|*'$'*|*'*'*|*'?'*|*'['*|*'{'*) return 0 ;; esac;""",
        r"""rp=${wd%/}/$rw; }""",
    ]
)


#: The shell function `incd`. It returns 0 when its argument, the path of a
#: `cd`, names the git toplevel $wt of the working directory or a directory in
#: it (#121), or is a relative path from the working directory $wd to a temp
#: path (#131). A `cd` writes nothing, so it may go there. It reads the path
#: as the shell will: it removes each quote and backslash. A path that holds a
#: pattern or an expansion character (*, ?, [, { or $), or that starts with
#: "~" or "=", can name a path outside the tree, so it returns 1. A ".."
#: component returns 1. A relative path with no ".." component stays below
#: the working directory. When $wt is not empty, the working directory is in
#: the toplevel, so the path returns 0. When $wt is empty, the path is $wd, a
#: "/" and the path, and it returns 0 only when that is a temp path (`istp`),
#: as the same path in the absolute form does. An absolute path returns 1 when
#: $wt is empty. Otherwise it loses a "/private" prefix, each "//" and "/./"
#: becomes one "/", a trailing "/" or "/." goes, and the path must then be the
#: toplevel or start with the toplevel and a "/". It reads text: it does not
#: resolve a symbolic link. It starts no process.
IN_TOPLEVEL_CD_CHECK = " ".join(
    [
        r"""incd() {""",
        r"""wp=${1//\"/}; wp=${wp//\'/}; wp=${wp//\\/};""",
        r"""case "$wp" in ''|'~'*|'='*|*'$'*|*'*'*|*'?'*|*'['*|*'{'*) return 1 ;; esac;""",
        r"""case "$wp" in ..|../*|*/..|*/../*) return 1 ;; esac;""",
        r"""case "$wp" in /*) ;; *) [ -z "$wt" ] || return 0; [ -n "$wd" ] || return 1; istp "${wd%/}/$wp"; return ;; esac;""",
        r"""[ -n "$wt" ] || return 1;""",
        r"""case "$wp" in /private/*) wp=${wp#/private} ;; esac;""",
        r"""while :; do case "$wp" in *//*) wp=${wp%%//*}/${wp#*//} ;; */./*) wp=${wp%%/./*}/${wp#*/./} ;; *) break ;; esac; done;""",
        r"""while :; do case "$wp" in */.) wp=${wp%/.} ;; */) wp=${wp%/} ;; *) break ;; esac; done;""",
        r"""case "$wp" in "$wt"|"$wt"/*) return 0 ;; esac; return 1; }""",
    ]
)


#: The shell function `gpath` (#163). It returns 0 when its argument, a word
#: after a gate with no quote, is a path that exists in the git toplevel $wt of
#: the working directory or in a temp directory. A word after a gate can make
#: the gate write (a task name, a script name), so only a path that exists
#: counts as a path. A word that starts with "-", "~" or "=", that holds a
#: pattern or an expansion character (*, ?, [, { or $), or that has a ".."
#: component returns 1. A relative path counts from $cdd: the working
#: directory $wd, or the directory of the last `cd` of the command. The
#: path must exist, and it must be a temp path (`istp`, after a "/private"
#: prefix is removed) or in the git toplevel (`incd`). It starts no process.
GATE_PATH_CHECK = " ".join(
    [
        r"""gpath() { gv=$1;""",
        r"""case "$gv" in ''|-*|'~'*|'='*|*'$'*|*'*'*|*'?'*|*'['*|*'{'*) return 1 ;; esac;""",
        r"""case "$gv" in ..|../*|*/..|*/../*) return 1 ;; esac;""",
        r"""case "$gv" in /*) ;; *) gv=${cdd%/}/$gv ;; esac;""",
        r"""case "$gv" in /*) ;; *) return 1 ;; esac;""",
        r"""[ -e "$gv" ] || return 1;""",
        r"""istp "${gv#/private}" || incd "$gv"; }""",
    ]
)


#: The deny message of `qcheck` for a word with "$" or a backtick (#173). $1 is
#: the kind of command ("gate" or "read command"), and $2 is the command.
WORD_EXPANSION_MESSAGE = (
    "The word $qa after the $1 [$2] holds \\$ or a backtick. The guard does not expand it, and an expansion "
    "can give other words or run a command. Only the temp prefix \\$TMPDIR/ is permitted."
)

#: The deny message of `qcheck` for a word with an unquoted pattern or
#: expansion character (#175). $1 and $2 are as in WORD_EXPANSION_MESSAGE.
WORD_PATTERN_MESSAGE = (
    "The word $qa after the $1 [$2] can expand in the shell: it holds an unquoted {, }, *, ?, [, ], (, ), ^ or ~, "
    "or an unquoted = at the start. The guard does not expand a word, and an expansion can give other words, "
    "or run a command (a zsh glob qualifier). Put the word in single quotes."
)


#: The deny message of `pcheck` for a word with an unquoted pattern or expansion
#: character (#230). The guard reads this word as text: a path, the argument
#: of a read command, an option, or a redirection target.
SEGMENT_WORD_PATTERN_MESSAGE = (
    "The word $qa can expand in the shell: it holds an unquoted {, }, *, ?, [, ], (, ), ^ or ~, an unquoted = at "
    "the start, or the zsh numeric glob <->. The guard reads each path and each argument as text and does not "
    "expand it, and an expansion can give other words or other paths, or run a command (a zsh glob qualifier). "
    "Put the word in single quotes."
)

#: The deny message of `pcheck` for a word with "$" or a backtick outside
#: single quotes (#230).
SEGMENT_WORD_EXPANSION_MESSAGE = (
    "The word $qa holds \\$ or a backtick outside single quotes. The guard does not expand it, and an expansion "
    "can give other words or other paths. Only the temp prefix \\$TMPDIR/ is permitted. "
    "Put the word in single quotes."
)


#: The shell function `qword` (#173). It reads the next word of the text "$qt"
#: as the shell does, and it removes that word from "$qt". It sets $qa to the
#: text of the word as the command gives it, and $qu to the word that the
#: command gets, with the quotes removed. It returns 0 for a word, 1 at the end
#: of the text, and 2 when a quote is not closed. A single-quoted string is
#: literal text. In a double-quoted string, a backslash escapes only "$", a
#: backtick, a double quote, a backslash and a newline. Outside quotes, a
#: backslash makes the next character a literal, so an escaped space does not
#: divide, and a backslash-newline is removed. An unquoted space divides the
#: words. A "#" is a literal character, also at the start of a word: a shell
#: that reads it as a comment gives fewer words, never more, so each word that
#: the command can get is tested. An unquoted "<", ">" or "&" starts a
#: redirection (the divider leaves an "&" in a segment only next to a
#: redirection sign): the function removes the signs that follow, the word
#: before them when it is an unquoted file descriptor number, and the next
#: word, which is the target. The shell removes a redirection before it runs
#: the command, so a redirection is no word of the command, and the segment
#: test examined its target. An unquoted "$" before a single quote starts an
#: ANSI-C quote ($'...', #238): in it, a backslash escapes the next character,
#: also a single quote, and the next single quote that no backslash escapes
#: ends it. The function keeps the "$", the quotes and each backslash of an
#: ANSI-C quote in $qa, $qu and $qe, so each test that denies a word with "$"
#: denies it, and the message names the full word. A "|", ";" or "&" in the
#: quote is part of the word. The function does not expand "$", a backtick or a
#: pattern. It sets $qx to 1 when the word holds an unquoted character that the
#: shell can expand (#175): "{", "}", "*", "?", "[", "]", "(", ")", "^" or "~",
#: or a "=" at the start of the word. Brace expansion, a glob, a zsh glob
#: qualifier ("*(e:cmd:)" runs cmd), the extended glob of zsh, a tilde and the
#: "=cmd" expansion of zsh can each give other words or run a command. The test
#: is wider than each shell: a "~" after the start and a "^" count too, because
#: bash expands "a=~" and zsh with EXTENDED_GLOB reads "a~b" and "^a" as
#: patterns. A character in quotes or after a backslash is literal. It starts
#: no process.
#:
#: The shell function `qexp` returns 0 when the word $qu holds "$" or a
#: backtick after each "$TMPDIR/" is removed. The guard does not expand such a
#: word, and an expansion can give other words or run a command, so the caller
#: denies it, also in quotes. "$TMPDIR/" is the temp prefix of the guard
#: (VERIFIER_TEMP_PATH_PREFIXES), so an output path such as "-o
#: $TMPDIR/out.json" stays permitted.
#:
#: The shell function `qcheck` tests the word that `qword` read. Its arguments
#: are the kind of command ("gate" or "read command") and the command. It
#: denies a word for which `qexp` returns 0, and a word with $qx set (#175). Each
#: message names the word as the command gives it.
#:
#: The shell function `xwords` reads each word of "$g" after the command, its
#: second argument, with `qword`, and tests it with `qcheck` (#175). It is the
#: word test of a gate and a read command that take free arguments: they permit
#: each word, but no word may expand.
#:
#: For #230, `qword` also sets $qe: the word that the command gets, as $qu,
#: with each "$" and backtick in single quotes or after a backslash made "_".
#: So $qe holds "$" or a backtick only where the shell expands it. A "<" that
#: starts the zsh numeric glob "<n-m>" (also "<->") is no redirection: the
#: word keeps it, and $qx is 1. When $qk is 1, `qword` gives each redirection
#: target as a word, and it does not skip it.
#:
#: The shell function `pcheck` tests the word that `qword` read (#230). It
#: denies a word with $qx set, and a word whose $qe holds "$" or a backtick
#: after each "$TMPDIR/" and a "$TMPDIR" at the end are removed. A "$" in
#: single quotes is literal, so `rg 'a$' src` stays permitted.
#:
#: The shell function `pwords` reads each word of the segment "$seg" with
#: `qword`, with $qk set to 1, and tests it with `pcheck` (#230). It is the
#: expansion test of each path and argument that the branches of the segment
#: test read as text: a write target, a cp destination, the path of a cd and
#: of git -C, an option of a git read command, a word of a plain read command,
#: and a redirection target. A quote that is not closed denies.
QUOTED_WORD_READER = " ".join(
    [
        r"""qword() { qa=; qu=; qe=; qn=0; qd=0; qs=0; qq=; qx=0;""",
        r"""while [ -n "$qt" ]; do qc=${qt%"${qt#?}"}; qt=${qt#?};""",
        r"""case "$qq" in""",
        r"""s) if [ "$qc" = "'" ]; then qa+=$qc; qq=; continue; fi; qw=${qt%%"'"*}; qt=${qt#"$qw"}; qw=$qc$qw;""",
        r"""qa+=$qw; qu+=$qw; qw=${qw//'$'/_}; qw=${qw//'`'/_}; qe+=$qw; continue ;;""",
        r"""d) qa+=$qc; case "$qc" in '"') qq= ;;""",
        r"""'\') qc=${qt%"${qt#?}"}; qt=${qt#?}; qa+=$qc; case "$qc" in '$'|'`') qu+=$qc; qe+=_ ;; '"'|'\') qu+=$qc; qe+=$qc ;; $'\n') ;; *) qu+="\\$qc"; qe+="\\$qc" ;; esac ;;""",
        r"""*) qu+=$qc; qe+=$qc ;; esac; continue ;;""",
        r"""a) qa+=$qc; qu+=$qc; qe+=$qc; case "$qc" in "'") qq= ;;""",
        r"""'\') qc=${qt%"${qt#?}"}; qt=${qt#?}; qa+=$qc; qu+=$qc; qe+=$qc ;; esac; continue ;;""",
        r"""esac;""",
        r"""case "$qc" in""",
        r"""' ') [ "$qn" = 1 ] || continue; [ "$qs" = 1 ] || return 0; qa=; qu=; qe=; qn=0; qd=0; qs=0; qx=0 ;;""",
        r""""'") qq=s; qa+=$qc; qn=1; qd=1 ;;""",
        r"""'"') qq=d; qa+=$qc; qn=1; qd=1 ;;""",
        r"""'\') qc=${qt%"${qt#?}"}; qt=${qt#?}; qa+="\\$qc"; [ "$qc" = $'\n' ] || { qu+=$qc; case "$qc" in '$'|'`') qe+=_ ;; *) qe+=$qc ;; esac; qn=1; qd=1; } ;;""",
        r"""'<'|'>'|'&') if [ "$qc" = '<' ]; then case "$qt" in *'>'*) qg=${qt%%'>'*}; case "$qg" in *[!0-9-]*|*-*-*) ;; *-*)""",
        r"""qt=${qt#*'>'}; qa+="<$qg>"; qu+="<$qg>"; qe+="<$qg>"; qn=1; qx=1; continue ;; esac ;; esac; fi;""",
        r"""if [ "$qn" = 1 ] && [ "$qs" = 0 ]; then case "$qd$qu" in 0|0*[!0-9]*|1*) qt=$qc$qt; return 0 ;; esac; fi;""",
        r"""while :; do case "$qt" in '<'*|'>'*|'&'*|'|'*) qt=${qt#?} ;; *) break ;; esac; done;""",
        r"""qa=; qu=; qe=; qn=0; qd=0; qs=1; [ "$qk" != 1 ] || qs=0; qx=0 ;;""",
        r"""'$') qa+=$qc; qu+=$qc; qe+=$qc; qn=1; case "$qt" in "'"*) qt=${qt#?}; qa+="'"; qu+="'"; qe+="'"; qq=a; qd=1 ;; esac ;;""",
        r"""*) case "$qc" in '{'|'}'|'*'|'?'|'['|']'|'('|')'|'^'|'~') qx=1 ;; '=') [ "$qn" = 1 ] || qx=1 ;; esac;""",
        r"""qa+=$qc; qu+=$qc; qe+=$qc; qn=1 ;;""",
        r"""esac; done;""",
        r"""[ -z "$qq" ] || return 2; [ "$qn" = 1 ] && [ "$qs" = 0 ] && return 0; return 1; };""",
        r"""qexp() { qv=$qu; while :; do case "$qv" in *'$TMPDIR/'*) qv=${qv%%'$TMPDIR/'*}${qv#*'$TMPDIR/'} ;; *) break ;; esac; done;""",
        r"""case "$qv" in *'$'*|*'`'*) return 0 ;; esac; return 1; };""",
        f'qcheck() {{ qexp && deny "$seg" "{WORD_EXPANSION_MESSAGE}";',
        f'[ "$qx" = 0 ] || deny "$seg" "{WORD_PATTERN_MESSAGE}"; }};',
        r"""xwords() { qt=${g#"$2"}; while :; do qword; case $? in 1) break ;;""",
        r"""2) deny "$seg" "A quote after the $1 [$2] is not closed, so the guard cannot read the words after it." ;; esac;""",
        r"""qcheck "$1" "$2"; done; };""",
        f'pcheck() {{ [ "$qx" = 0 ] || deny "$seg" "{SEGMENT_WORD_PATTERN_MESSAGE}";',
        r"""qv=$qe; while :; do case "$qv" in *'$TMPDIR/'*) qv=${qv%%'$TMPDIR/'*}${qv#*'$TMPDIR/'} ;; *) break ;; esac; done;""",
        r"""qv=${qv%'$TMPDIR'};""",
        f'case "$qv" in *\'$\'*|*\'`\'*) deny "$seg" "{SEGMENT_WORD_EXPANSION_MESSAGE}" ;; esac; }};',
        r"""pwords() { qk=1; qt=$seg; while :; do qword; case $? in 1) break ;;""",
        r"""2) deny "$seg" "A quote in the segment is not closed, so the guard cannot read its words." ;; esac;""",
        r"""pcheck; done; qk=0; }""",
    ]
)


def _gate_word_check(extra_flags: tuple[str, ...]) -> str:
    """The shell function `gwords` (#163). It examines the words after a gate.

    Its argument is the gate. It reads the words after the gate in the
    command text "$g" with `qword` (#173), as the shell does: a quoted string
    is one word, with the quotes removed, and a redirection is no word of the
    gate (the segment test examined its target). A quote that is not closed
    denies. A word that holds "$" or a backtick denies, also in quotes
    (`qexp`): the guard does not expand it, and an expansion can give other
    words or run a command. A word with an unquoted pattern or expansion
    character denies for the same reason (`qcheck`, #175). Each other word
    must be "--", a number (all digits, #169), a path (`gpath`), or a flag of
    `extra_flags`, the gateExtraFlags of the declaration. A number cannot make
    a gate write. A flag is permitted alone or with "=" and a value in the
    same word. A flag with " <value>" in its entry also takes the next word as
    its value, unless that word starts with "-": a parser such as yargs (Jest)
    takes no such word as a value, so the function tests it as a word of its
    own. Each other word denies, and the
    message names the word as the command gives it, and the gate.
    """
    flags = [e.split(" ", 1)[0] for e in extra_flags]
    alone = [f'"{f}"' for f, e in zip(flags, extra_flags) if not e.endswith(f" {GATE_FLAG_VALUE}")]
    alone += [f'"{f}="*' for f in dict.fromkeys(flags)]
    valued = [f'"{f}"' for f, e in zip(flags, extra_flags) if e.endswith(f" {GATE_FLAG_VALUE}")]
    flag_cases = (f"{'|'.join(alone)}) continue ;; " if alone else "") + (
        f"{'|'.join(valued)}) gk=1; continue ;; " if valued else ""
    )
    message = (
        "The word $a after the gate [$gn] is not a number, not a path that exists in the git toplevel or in a temp "
        "directory, and not a flag of gateExtraFlags. A word after a gate can make the gate write, for example --fix "
        f"or a task name. A gateCommands entry that ends with{READ_PREFIX_MARK} permits each word after the gate, "
        "except a word that the shell can expand. Put a word with a pattern character in single quotes."
    )
    open_quote = "A quote after the gate [$gn] is not closed, so the guard cannot read the words after the gate."
    return " ".join(
        [
            r"""gwords() { gn=$1; qt=${g#"$gn"}; gk=0; while :; do qword; case $? in 1) break ;;""",
            f'2) deny "$seg" "{open_quote}" ;; esac; a=$qa; gu=$qu;',
            'qcheck gate "$gn";',
            r"""if [ "$gk" = 1 ]; then gk=0; case "$gu" in -*) ;; *) continue ;; esac; fi;""",
            f'case "$gu" in --) continue ;; {flag_cases}esac;',
            r"""case "$gu" in ''|*[!0-9]*) ;; *) continue ;; esac;""",
            r"""case "$gu" in -*) ;; *) gpath "$gu" && continue ;; esac;""",
            f'deny "$seg" "{message}"; done; }}',
        ]
    )


def _gate_branches(gates: tuple[str, ...], free_gates: tuple[str, ...] = ()) -> str:
    """The case branches of the plain gates (#163). Each gate alone, or with words that `gwords` examines.

    `free_gates` are the words of each gate that ends with READ_PREFIX_MARK
    (#169). Such a gate takes free arguments: its branch permits each word
    after it, as each gate before #163, except a word that the shell can
    expand (`xwords`, #175). The segment test still examined each
    redirection target. The free gates come first, because a command that
    starts with a free gate is permitted whatever words follow it. Among the
    other gates, a longer gate comes first, so the words after it are the
    words after the longest gate that the command starts with.
    """
    ordered = sorted(gates, key=lambda g: (-len(g.split(" ")), g))
    free = "".join(
        f'"{g}"|"{g} "*) xwords gate "{g}" ;; ' for g in sorted(free_gates, key=lambda g: (-len(g.split(" ")), g))
    )
    return free + "".join(f'"{g}"|"{g} "*) gwords "{g}" ;; ' for g in ordered)


def _is_free_gate(gate: str) -> bool:
    """True when `gate` is plain words with READ_PREFIX_MARK at the end: the gate takes free arguments (#169)."""
    return gate.endswith(READ_PREFIX_MARK) and GATE_COMMAND.fullmatch(gate[: -len(READ_PREFIX_MARK)]) is not None


def free_gates(gates: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """The words of each gate that takes free arguments (#169), with no READ_PREFIX_MARK."""
    return tuple(g[: -len(READ_PREFIX_MARK)] for g in gates if _is_free_gate(g))


def _read_word_check() -> str:
    """The shell function `rwords` (#164). It examines the words after a read command of the declaration.

    Its argument is the read command. It reads the words after the command in
    the command text "$g" with `qword` (#173), as the shell does: a quoted
    string is one word, with the quotes removed, and a redirection is no word
    of the command. A quote that is not closed denies, and so does a word that
    holds "$" or a backtick, or an unquoted pattern or expansion character
    (#175), by the rule of `_gate_word_check`. The function permits an option
    (a word that starts with "-"), the word after an option
    that has no "=", which can be the value of the option, a number, and a
    word with a "/", which is a path and no subcommand. "--" and "-" take no
    value. Each other word can be a subcommand that writes ("tea issues
    create"), and it denies, with a message that names the word, with the
    quotes removed, and the read command. The function cannot tell an option
    that takes a value from one that takes none, so the word after each option
    counts as a value.
    """
    message = (
        "The word $ru after the read command [$rn] is not an option, the value of an option, a number or a path. "
        "Such a word can be a subcommand that writes, for example create or close. "
        f"A getOnlyCommands entry that ends with{READ_PREFIX_MARK} permits each word after it, "
        "except a word that the shell can expand. Put a word with a pattern character in single quotes."
    )
    open_quote = "A quote after the read command [$rn] is not closed, so the guard cannot read the words after it."
    return " ".join(
        [
            r"""rwords() { rn=$1; qt=${g#"$rn"}; rv=0; while :; do qword; case $? in 1) break ;;""",
            f'2) deny "$seg" "{open_quote}" ;; esac; ru=$qu;',
            'qcheck "read command" "$rn";',
            r"""case "$ru" in --|-|-*=*) rv=0; continue ;; -*) rv=1; continue ;; esac;""",
            r"""if [ "$rv" = 1 ]; then rv=0; continue; fi;""",
            r"""case "$ru" in */*) continue ;; ''|*[!0-9]*) ;; *) continue ;; esac;""",
            f'deny "$seg" "{message}"; done; }}',
        ]
    )


def _get_only_branches(get_only: tuple[str, ...]) -> str:
    """The case branches of the GET-only commands. Each one examines the flags with GET_ONLY_ARGUMENT_CHECK.

    An entry that ends with READ_PREFIX_MARK is a prefix: its branch permits
    each other word, except a word that the shell can expand (`xwords`,
    #175). Each other entry is a read command, and `rwords` examines the words
    after it (#164). A longer entry comes first, so the words after
    it are the words after the longest entry that the command starts with.
    """
    entries = [(e[: -len(READ_PREFIX_MARK)], True) if e.endswith(READ_PREFIX_MARK) else (e, False) for e in get_only]
    ordered = sorted(entries, key=lambda e: (-len(e[0].split(" ")), e[0], not e[1]))
    return "".join(
        f'"{w}"|"{w} "*) {GET_ONLY_ARGUMENT_CHECK}'
        + (f'; xwords "read command" "{w}"' if prefix else f'; rwords "{w}"')
        + " ;; "
        for w, prefix in ordered
    )


#: A leading double quote or a leading single quote, as a bash case pattern.
_LEADING_QUOTE = '\'"\'*|"\'"*'

#: The deny message of a redirection target that is not a temp path or /dev/null.
_REDIRECT_MESSAGE = "A redirection writes outside a temp directory."

#: The shell text that removes each quote and each backslash from the word $a, as the shell removes them.
_UNQUOTE = r"""a=${a//\"/}; a=${a//\'/}; a=${a//\\/}; """


def verifier_bash_hook(
    gates: tuple[str, ...] = (), get_only: tuple[str, ...] = (), extra_flags: tuple[str, ...] = ()
) -> str:
    """Build the verifier's Bash guard as one bash line from the tables above.

    The guard divides the command at &&, ||, ;, |, & and a newline outside
    quotes (COMMAND_DIVIDER), and it examines each segment. One segment that is
    not on the allow list denies the full command, and the message names that
    segment. A quote that is not closed denies the full command.

    A substitution runs a command that the guard cannot examine: a command
    substitution ($(...) and the backtick) and a process substitution (<(...),
    >(...), and the zsh =(...)). When all segments pass and the command still
    holds one of these forms, the guard denies the full command. It reads the
    command as text for this test, so the form also denies inside single
    quotes. The text has no backslash-newline for this test: the shell removes
    each one first, so "$\\<newline>(" is a command substitution too. The one
    exception is an exact gate of the declaration (a gate with a substitution,
    see declaration.EXACT_GATE_COMMAND): the guard permits it
    when the full command is that gate, character for character, with only
    spaces before and after it.

    A segment that starts with "git -C <path>" loses that prefix before the
    test, so a read of a repository by path is the same read as a read of the
    current repository. A verifier with no worktree of its own reads a worktree
    by its path. The subcommand after the path is still tested, so
    "git -C <path> push" stays a deny.

    A segment that starts with "docker compose" loses each "-f <file>" and
    "--file <file>" that comes directly after it, so "docker compose -f
    compose.yml config" is tested as "docker compose config" (#121). The
    subcommand after the options is still tested, so "docker compose -f x.yml
    up" stays a deny.

    A segment that starts with "nix develop -c" or "nix develop <flake-ref> -c"
    (or --command) loses that prefix in the same way, so a gate that runs in a
    flake dev shell is tested as the gate command itself. Only a flake
    reference may come before -c: a flag there can write (--profile writes a
    symlink, --build runs build phases), so a hyphen-led word denies. Without
    -c, nix develop starts an interactive shell, and it stays a deny.

    A segment whose command is "nix", also after "nix develop -c" or "env",
    denies when its flake folder has no .git entry, at it or above it
    (NIX_FLAKE_FOLDER_CHECK, #381). Nix reads such a folder as a path flake and
    copies it into the Nix store on each command, build output included. The
    flake folder is a flake reference that is a path, or else the directory of
    the last "cd" of the command, or else the working directory. So in a proof
    copy, "nix develop <git tree> -c <command>" stays permitted, and
    "nix develop -c <command>" and "nix flake check" deny.

    A segment that starts with "direnv exec <dir>" loses that prefix too, so a
    gate that runs with a repository's .envrc is tested as the gate command.
    "direnv allow" writes direnv's allow list, and it stays a deny.

    A segment that starts with "env" loses "env" and its options
    (VERIFIER_ENV_OPTIONS, and "-u <name>"), and the rest is tested as its own
    command, with every rule (#158). A bare "env", or "env" with only options
    and NAME=value assignments, stays a read. An assignment before a command
    denies, as an assignment prefix without env does: GIT_EXTERNAL_DIFF,
    GIT_CONFIG_* and PATH make a read command run a program. The guard divides
    these words at each space, so a word with a quote, a backslash, an
    expansion or a pattern character denies: it can move the start of the
    command. Another option denies. Behind "env", the commands of
    VERIFIER_ENV_HIDDEN_READS deny.

    After "find", the options of VERIFIER_FIND_DENIED_OPTIONS deny, and after
    "rg", the options of VERIFIER_RG_DENIED_OPTIONS deny: they run a command or write a file
    (#158). "sed -n" is a read only as a line range,
    "sed -n '<start>,<end>p' <path>...": a sed script can run a command (the
    GNU "e" command) or write a file ("w"), and an option can edit a file in
    place ("-i"). The guard does not parse a sed script, so it denies each
    other form.

    "mktemp" makes a file, and the guard permits it only when that file is in
    a temp directory (#161): with no template, with -t and one name with no
    "/", with -p <dir> or --tmpdir[=<dir>] where <dir> is a temp path and names
    with no "/", or with templates that are temp paths. A name with no "/" is
    permitted also when it is a temp path, because the working directory is a
    temp directory in no git tree. After -p, --tmpdir or -t, mktemp makes each
    template in that directory or in $TMPDIR, not in the working directory, and
    macOS mktemp puts also an absolute template after the directory of -p. GNU
    mktemp and macOS mktemp both read these options also after a template. So
    when one of them is in the command, at any position, a template with a "/"
    denies. macOS mktemp reads the word after -t as a prefix in $TMPDIR, also a
    word with a hyphen, and it makes one more file for each template, in the
    working directory. So after -t, the guard tests the next word as a
    template too, and -t permits one name only. After "--", and after the
    first template, each word is a template too. After "file", -C and
    --compile (each prefix down to "--co") deny, also in a cluster of short
    options before a letter of FILE_ARGUMENT_SHORT_OPTIONS: they write a
    compiled magic file.

    `gates` are the repository's gate commands from its declaration. The
    gates differ in each repository, so the global list holds none of them
    (ADR 0004). Each plain gate is permitted in that verifier only, alone or
    with words after it that cannot make it write (#163, `_gate_word_check`):
    a path that exists in the git toplevel or in a temp directory
    (GATE_PATH_CHECK), the separator "--", a redirection, and a flag of
    `extra_flags`, the gateExtraFlags of the declaration. Each other word
    denies: "npm run lint -- --fix" rewrites source files, and
    "./gradlew test spotlessApply" runs a task that formats the source. A
    relative path counts from the directory of the last "cd" of the command,
    or else from the working directory. A number is permitted too (#169). A
    plain gate that ends with READ_PREFIX_MARK takes free arguments (#169):
    the guard permits each word after it, except a word that the shell can
    expand (#175), and the rendered verifier states this rule (#238). Each
    exact gate is permitted only as the full command.

    `get_only` are the declaration's commands that read only while they stay a
    GET, such as a tracker API client. Each one is permitted alone or with
    arguments, in that verifier only. The guard examines each argument and
    denies a method flag, a body flag, and an output flag whose path is not in
    a temp directory (GET_ONLY_ARGUMENT_CHECK). After the words of an entry,
    the guard then permits only options, option values, numbers and paths
    (#164, `_read_word_check`): another word can be a subcommand that writes,
    so "tea issues create" denies with the entry "tea issues". An entry that
    ends with READ_PREFIX_MARK is a prefix on purpose, and the guard permits
    each word after it, except a word that the shell can expand (#175). With
    no such command the branch is absent.

    A "cd" takes one path argument: a temp path, or a directory in the git
    toplevel of the working directory (IN_TOPLEVEL_CD_CHECK, #121). A relative
    path counts from the working directory, so in a copy with no .git entry in
    a temp directory, "cd app" goes to a temp path and is permitted (#131). A
    "cd" writes nothing, and each later segment is tested on its own. A
    relative write target after a "cd" in the same command stays as it is, so
    it fails the temp test. When the working directory is in no git tree, the
    deny message states that, and names no toplevel.

    A relative write target counts from the working directory of the hook
    input, as the path of a "cd" does (RELATIVE_TARGET_RESOLVER, #159). When
    the working directory is in no git tree, the target is the working
    directory, a "/" and the path, and each rule of an absolute target applies
    to it. So in a temp copy with no .git entry, "touch app/x" and
    "echo x > app/x" are permitted. When the working directory is in a git
    tree, each relative target is in that tree, so it is a deny.

    A temp path is a text prefix and a path with no ".." component. The guard
    rejects "..", it does not resolve it, because it reads the command as text
    and a resolution needs the file system.

    After each segment passes and the substitution test passes, the guard
    reads each word of each segment again with `pwords` (#230). No word may
    expand in the shell: the branches read each path and argument as text, and
    an expansion can give other words or other paths, or run a command. A word
    in single quotes is literal.

    The guard fails closed. No python3, no command text, or a shell without the
    bash string operators all end at exit 2, which blocks the call. Under zsh
    the guard first turns on sh emulation, so that zsh divides a segment into
    words as bash does (#113).

    Each part of the guard is a function below, in the order of the
    guard: `_shell_start`, `_path_tests`, `_word_tests`, `_redirection_tests`,
    `_hook_input`, `_exact_gate_test` and `_segment_passes`. `_segment_passes`
    divides the command and tests each segment with `_segment_test`, which
    joins one part for each check of a segment.
    """
    prefix_gates = tuple(g for g in gates if GATE_COMMAND.fullmatch(g))
    read_words = any(not g.endswith(READ_PREFIX_MARK) for g in get_only)
    return "; ".join(
        [
            *_shell_start(),
            *_path_tests(),
            *_word_tests(prefix_gates, read_words, extra_flags),
            *_redirection_tests(),
            *_hook_input(),
            *_exact_gate_test(gates),
            *_segment_passes(gates, get_only),
        ]
    )


def _shell_start() -> list[str]:
    """The start of the guard: the sh emulation of zsh, and the function `deny`, which ends each deny."""
    return [
        # zsh does not divide an unquoted expansion into words, so without this line it denies each temp write.
        # In sh emulation zsh divides the words as bash and /bin/sh do, and the guard gives their verdicts.
        '[ -z "${ZSH_VERSION-}" ] || emulate sh',
        # printf, not echo: the echo of /bin/sh on macOS reads a backslash in the message, and the message must
        # give each word as the command gives it, for example $'a\tb' (#238).
        'deny() { printf \'%s\\n\' "verifier guard: the command segment [$1] is not permitted. $2" >&2; exit 2; }',
    ]


def _path_tests() -> list[str]:
    """The shell functions that test a path: `istp`, `inwt`, `incd`, `rl`, `istmp`, `tdeny`, `mtpl`, `mdir`, `ngit`
    and `nixck`."""
    # The guard reads a path as text and does not resolve a ".." component, so it denies each write target with one,
    # also when the path stays in a temp directory (#165). The message names the component, not a temp directory.
    dotdot = (
        "The write target [$1] has a .. component. The guard reads a path as text and does not resolve .., "
        "so it does not permit a write target with a .. component. Give the path with no .. component."
    )
    in_toplevel = (
        "A write target is in the git toplevel [$wr], or holds it. A verifier is read-only on each git tree: "
        "copy the tree to another temp directory and remove the .git entry of the copy in the same command, "
        "then change the copy."
    )
    # The message names the limit of the walk and what to do (#132). A copy of a repository with node_modules holds
    # more directories than the walk reads, so a verifier meets this deny when it removes its own temp copy.
    in_unsearched = (
        f"The walk in the directory [$wr] read {TREE_SEARCH_LIMIT} directories and did not reach the end, "
        "so the guard cannot tell that the write target holds no git tree. The limit keeps each guard call short. "
        "Leave a large temp copy in place, or first remove the parts "
        f"that hold no git tree, one directory at a time, each with fewer than {TREE_SEARCH_LIMIT} directories."
    )
    return [
        f'istp() {{ p=$1; case "$p" in {_LEADING_QUOTE}) p=${{p#?}};; esac; '
        'case "$p" in ..|../*|*/..|*/../*) return 1;; esac; '
        f'case "$p" in {_temp_path_pattern()}) return 0;; esac; '
        # A path under the safe value of $TMPDIR ($ts) in the environment of the hook, as the Write guard (#166),
        # or under its short form $tu with no "/private" prefix (#300).
        '[ -n "$ts" ] || return 1; case "$p" in "$ts"/*) return 0;; esac; '
        '[ -n "$tu" ] || return 1; case "$p" in "$tu"/*) return 0;; esac; return 1; }',
        IN_TOPLEVEL_CHECK,
        IN_TOPLEVEL_CD_CHECK,
        # A write target: a temp path that is not in a git tree and holds none (#106, #125). A temp path in a
        # git tree, or that holds one, denies the command at once, with its own reason.
        # A relative write target counts from the working directory (#159).
        RELATIVE_TARGET_RESOLVER,
        f'istmp() {{ rl "$1"; istp "$rp" || return 1; inwt "$rp"; case $? in 0) deny "$seg" "{in_toplevel}" ;; '
        f'3) deny "$seg" "{in_unsearched}" ;; esac; return 0; }}',
        # The deny of a write target that is not a temp path, its first argument (#165). A target with a ".."
        # component gets the message that names the component; each other target gets the message of the caller.
        # A leading and a trailing quote do not hide the component.
        f'tdeny() {{ tq=$1; case "$tq" in {_LEADING_QUOTE}) tq=${{tq#?}};; esac; '
        'case "$tq" in *"\'"|*\'"\') tq=${tq%?};; esac; '
        f'case "$tq" in ..|../*|*/..|*/../*) deny "$seg" "{dotdot}" ;; esac; deny "$seg" "$2"; }}',
        # A template of mktemp (#161): a temp path, or a name with no "/" that the caller counts in $mn. A name with
        # an expansion or a pattern character can be a path after the shell expands it. $ms records a "/" in a
        # template, for the test of -p, --tmpdir and -t.
        'mtpl() { case "$1" in */*) ms=1 ;; esac; istmp "$1" && return 0; '
        "case \"$1\" in */*|''|.|..|'~'*|'='*|*'$'*|*'*'*|*'?'*|*'['*|*'{'*) "
        f'deny "$seg" "{MKTEMP_TEMPLATE_MESSAGE}" ;; esac; mn=$((mn+1)); }}',
        # The directory of mktemp -p or --tmpdir (#161). mktemp makes a new name in it, so the guard tests that name,
        # the directory, a "/" and the default template of GNU mktemp: the directory itself may hold a git tree.
        f'mdir() {{ istmp "${{1%/}}/tmp.XXXXXXXXXX" || deny "$seg" "{MKTEMP_DIRECTORY_MESSAGE}"; }}',
        # The flake folder of a nix command has a .git entry, at it or above it (#381).
        NIX_FLAKE_FOLDER_CHECK,
    ]


def _word_tests(prefix_gates: tuple[str, ...], read_words: bool, extra_flags: tuple[str, ...]) -> list[str]:
    """The shell functions that read and test the words of a segment, of a plain gate and of a read command."""
    return [
        # The reader of the words of a segment, as the shell reads them (#173, #230).
        QUOTED_WORD_READER,
        # The words after a plain gate (#163).
        *([GATE_PATH_CHECK, _gate_word_check(extra_flags)] if prefix_gates else []),
        # The words after a read command of the declaration (#164).
        *([_read_word_check()] if read_words else []),
    ]


def _redirection_tests() -> list[str]:
    """The shell functions that test the target of a redirection: `isout`, `outs` and `isfd`."""
    return [
        # The target of a redirection: a temp path, or exactly /dev/null, which discards the output and writes no
        # file. Only a redirection accepts /dev/null; a write command keeps the temp rule.
        f'isout() {{ [ "$1" = /dev/null ] || istmp "$1" || tdeny "$1" "{_REDIRECT_MESSAGE}"; }}',
        # The text after a redirection sign: each piece between two signs is a target. An empty piece between two
        # signs is `>>`; an empty last piece is a sign with no target. The word after a lone sign is checked the
        # same way, so in `> /tmp/y>x` the target x counts too.
        # It uses its own variable names: x holds the command, and the exact-gate test reads it.
        "outs() { ow=$1; while :; do ox=${ow%%>*}; if [ -n \"$ox\" ]; then isout \"$ox\" || return 1; fi; "
        "case \"$ow\" in *'>'*) ow=${ow#*>} ;; *) [ -n \"$ox\" ] || return 1; return 0 ;; esac; done; }",
        # A file descriptor number, or "-", which closes a descriptor.
        "isfd() { case \"$1\" in -) return 0;; ''|*[!0-9]*) return 1;; esac; return 0; }",
    ]


def _hook_input() -> list[str]:
    """The read of the hook input: the git trees, the temp directories, the working directory and the command."""
    return [
        # The reader gives the git toplevel of the working directory ($wt), the value of $TMPDIR ($td), the
        # working directory ($wd), the safe value of $TMPDIR or an empty line ($ts), the git trees of the targets
        # ($gt), the directories that a walk could not search ($gb) and the command, in that order. A line goes in
        # an array only when a newline comes after it, so the loop always ends.
        f"hi=$({HOOK_COMMAND_READER} 2>/dev/null)",
        "wt=${hi%%$'\\n'*}; hi=${hi#*$'\\n'}; td=${hi%%$'\\n'*}; hi=${hi#*$'\\n'}; "
        "wd=${hi%%$'\\n'*}; hi=${hi#*$'\\n'}; ts=${hi%%$'\\n'*}; hi=${hi#*$'\\n'}; gt=(); gb=()",
        # The short form of the safe value of $TMPDIR: $ts with no "/private" prefix, when it still has two
        # components or more, as `tu` of SAFE_TEMP_DIRECTORY (#300). It is empty otherwise.
        'tu=; case "$ts" in /private/*/*) tu=${ts#/private} ;; esac',
        "while :; do case \"$hi\" in /*$'\\n'*) gt+=(\"${hi%%$'\\n'*}\") ;; "
        "+/*$'\\n'*) wr=${hi%%$'\\n'*}; gb+=(\"${wr#+}\") ;; *) break ;; esac; hi=${hi#*$'\\n'}; done; cmd=$hi",
        'case "$cmd" in :*) cmd=${cmd#:} ;; *) cmd= ;; esac',
        '[ -n "$cmd" ] || { echo "verifier guard: no command text, or python3 is absent. '
        'The guard fails closed." >&2; exit 2; }',
        # A tab becomes a space first: the prefix strips cut at a space,
        # and a tab between words must not hide a flag or a write.
        "s=${cmd//$'\\t'/ }",
        # The text without each backslash-newline, for the tests that look
        # for a substitution and the other forms that the divider does not
        # parse. Only these tests read it: in single quotes and after an
        # escaped backslash the shell keeps the newline, so the divider
        # reads "$s".
        "u=${s//\\\\$'\\n'/}",
        # The full command without the spaces at each end, for the exact
        # gate test and for the substitution message.
        'x=${s#"${s%%[! ]*}"}; x=${x%"${x##*[! ]}"}',
    ]


def _exact_gate_test(gates: tuple[str, ...]) -> list[str]:
    """The test that permits an exact gate of the declaration as the full command. It is empty with no exact gate."""
    # An exact gate holds a double quote and a $( but never a single quote, so
    # a single-quoted case pattern holds it as a literal.
    exact_gates = tuple(g for g in gates if not GATE_COMMAND.fullmatch(g) and not _is_free_gate(g))
    return (
        ["case \"$x\" in " + "|".join(f"'{g}'" for g in exact_gates) + ") exit 0 ;; esac"] if exact_gates else []
    )


def _segment_passes(gates: tuple[str, ...], get_only: tuple[str, ...]) -> list[str]:
    """The two passes of the divider over the command, the substitution test, and the word test of each segment."""
    substitution = (
        "A substitution runs a command that the guard cannot examine. Only an exact gate of the declaration, "
        "given as the full command, may hold one. To search for the text, put the dollar sign in brackets."
    )
    return [
        # The first pass reads "${" and "$'" as quotes, so a deny names the full word. The second pass reads the
        # command as the guard did before #238, so each command that it denied still denies (COMMAND_DIVIDER).
        "dp=P",
        f"while :; do {COMMAND_DIVIDER}",
        'case "$q" in s|d|a) echo "verifier guard: a quote is not closed, so the guard cannot read the command. '
        'The guard fails closed." >&2; exit 2 ;; esac',
        "set -f",
        # No cd came before the first segment, so a relative write target counts from the working directory, and
        # so does a path after a gate.
        # qword skips each redirection target, unless pwords asks for it (#230).
        "cdx=0; cdd=$wd; qk=0",
        # The divider keeps the spaces at each end of a segment. The prefix
        # tests match from the first word, so remove them.
        'for seg in "${segs[@]}"; do seg=${seg#"${seg%%[! ]*}"}; seg=${seg%"${seg##*[! ]}"}; '
        f"{_segment_test(gates, get_only)} done",
        "case \"$u\" in *'`'*|*'$('*|*'<('*|*'>('*|*'=('*) "
        f'deny "$x" "{substitution}" ;; esac',
        # Each word of each segment, also a path, an option, the path of a prefix (git -C) and a redirection target,
        # cannot expand in the shell (#230). The branches above read these words as text. This loop comes after
        # the branch test of each segment and the substitution test, so their messages name the segment first.
        'for seg in "${segs[@]}"; do seg=${seg#"${seg%%[! ]*}"}; seg=${seg%"${seg##*[! ]}"}; '
        '[ -n "$seg" ] || continue; pwords; done',
        # A command substitution, a backtick and a here-document made the first pass divide as the guard of
        # 1.15.0, so only "${" and "$'" need the second pass.
        '[ "$dp" = P ] || break; case "$u" in *\'`\'*|*\'$(\'*|*\'<<\'*) break ;; *\'${\'*|*"\\$\'"*) dp=L ;; '
        '*) break ;; esac; done',
        f"exit 0 {VERIFIER_GUARD_MARKER}",
    ]


def _segment_test(gates: tuple[str, ...], get_only: tuple[str, ...]) -> str:
    """The test of one segment, "$seg": one part for each check, in the order of the guard."""
    get_only_branch = _get_only_branches(get_only)
    git_reads = tuple(c for c in VERIFIER_READ_COMMANDS if c.startswith("git ") and c != "git grep")
    other_reads = tuple(c for c in VERIFIER_READ_COMMANDS if not c.startswith("git "))
    prefix_gates = tuple(g for g in gates if GATE_COMMAND.fullmatch(g))
    # A gate that ends with READ_PREFIX_MARK takes free arguments (#169). The tuple holds its words, with no mark.
    free = free_gates(gates)
    return (
        '[ -n "$seg" ] || continue; '
        "set -- $seg; "
        f"{_redirection_target_test()}"
        f"{_command_prefixes()}"
        # The write tests below read the arguments from $@: take them from the
        # command after the prefix, not from the segment.
        "set -- $g; "
        'case "$g" in '
        f"{get_only_branch}"
        # A git read command with an option that writes a file or runs a command is no read (#140).
        f'"git grep"|"git grep "*) {_git_read_argument_check(grep=True)} ;; '
        f"{_exact_or_prefix(git_reads)}) {_git_read_argument_check(grep=False)} ;; "
        f"{_find_rg_branches()}"
        f"{_mktemp_file_branches()}"
        f"{_sed_branch()}"
        f"{_exact_or_prefix(other_reads)}) ;; "
        f"{_gate_branches(prefix_gates, free)}"
        f"{_temp_destination_branch()}"
        f"{_temp_write_branch()}"
        '*) deny "$seg" "Only read commands and temp-directory writes are permitted." ;; '
        "esac;"
    )


def _redirection_target_test() -> str:
    """The test of each redirection of the segment: its target is a temp path or /dev/null, or a descriptor."""
    # A redirection with "&" duplicates a file descriptor only when the word
    # after the "&" is a descriptor number or "-". With another word, bash,
    # /bin/sh and zsh send the output to the file of that name (">&out",
    # ">& out", "1>&out"), and zsh does so also after "2>". In zsh, ">>&"
    # always appends to a file, also with a number (">>&1" writes the file
    # "1"). A word that holds ">&" therefore needs a descriptor after the
    # first ">&" and no ">" before it.
    to_file = (
        "A redirection with & writes to a file when the word after the & is not a file descriptor number or -, "
        "and >>& always writes to a file in zsh. To search for the text, write a . in place of the >. "
        "When 2>&1 is the last word inside quotes, put a space before the closing quote."
    )
    # The divider cuts at each "|", but in ">|" and ">&|" the "|" is part of
    # the redirection, and the word after it is the file. So a segment that
    # ends at a redirection sign gives its target to the next segment, where
    # the guard reads it as a command ("ls >|cat" writes the file "cat").
    no_target = "A redirection sign has no target in this segment, so the next word can be a file that the shell writes."
    return (
        "r=0; "
        'for a in "$@"; do '
        # After a lone sign, a word that starts with a sign is no target.
        f'if [ "$r" = 1 ]; then r=0; case "$a" in \'>\'*) deny "$seg" "{_REDIRECT_MESSAGE}" ;; esac; '
        f'outs "$a" || deny "$seg" "{_REDIRECT_MESSAGE}"; continue; fi; '
        f'if [ "$r" = 2 ]; then r=0; isfd "$a" || deny "$seg" "{to_file}"; continue; fi; '
        'case "$a" in '
        # A word with ">&": the text before the first ">&" holds no ">" (so
        # no ">>&"), and the text after it is a descriptor. When the word
        # ends at ">&", the next word is the descriptor.
        "*'>&'*) t=${a%%'>&'*}; v=${a#*'>&'}; "
        f'case "$t" in *\'>\'*) deny "$seg" "{to_file}" ;; esac; '
        f'if [ -z "$v" ]; then r=2; else isfd "$v" || deny "$seg" "{to_file}"; fi ;; '
        "'>'|'>>'|'1>'|'1>>'|'2>'|'2>>'|'&>'|'&>>') r=1 ;; "
        # Each target of the word counts, not only the last: in `>x>/dev/null` the shell writes x too. zsh does not
        # divide the segment into words, so there the word is the whole segment.
        f'*\'>\'*) outs "${{a#*>}}" || deny "$seg" "{_REDIRECT_MESSAGE}" ;; '
        "esac; "
        "done; "
        f'[ "$r" = 0 ] || deny "$seg" "{no_target}"; '
    )


def _command_prefixes() -> str:
    """The strip of each prefix that runs the command after it: git -C, direnv exec, nix develop, env and the
    compose files of docker compose. The rest, "$g", is tested as the command."""
    return (
        'g=$seg; case "$seg" in "git -C "*) t=${seg#git -C }; g="git ${t#* }" ;; esac; '
        'case "$g" in "direnv exec "*) t=${g#direnv exec }; '
        'case "$t" in *" "*) g=${t#* } ;; *) g="direnv exec" ;; esac ;; esac; '
        # A nix command whose flake folder has no .git entry copies that folder into the Nix store (#381).
        "nixck; "
        'case "$g" in "nix develop "*) t=${g#nix develop }; '
        'case "$t" in -*) ;; *) t=${t#* } ;; esac; '
        'case "$t" in "-c "*|"--command "*) g=${t#* } ;; *) g="nix develop" ;; esac ;; esac; '
        f"{_env_test()}"
        # A nix command can come after env, or after the prefix of nix develop (#381).
        "nixck; "
        # A compose file is a read. Remove each "-f <file>" and "--file <file>" after "docker compose", as "-C <path>"
        # after "git". "docker compose -f x.yml" with nothing after it becomes "docker compose", which is no gate.
        'case "$g" in "docker compose "*) t=${g#docker compose }; '
        'while :; do case "$t" in "-f "*|"--file "*) t=${t#* }; case "$t" in *" "*) t=${t#* } ;; *) t= ;; esac ;; '
        '*) break ;; esac; done; g="docker compose${t:+ $t}" ;; esac; '
    )


def _env_test() -> str:
    """The test of the words of env and of an assignment before a command (#158)."""
    env_word = (
        "The word $ew holds a quote, a backslash, an expansion or a pattern character. The guard reads the words "
        "before the command of env as text, so it cannot tell where the command starts."
    )
    env_option = (
        "The env option $ew is not permitted. Only -i, -0, -u <name>, - and -- are permitted: another option can run "
        "a string as a command, or change the directory, the search path or the name of the command."
    )
    env_hidden = "After env, bash -c and python3 are not permitted, because the guard cannot examine the command that they run."
    # An assignment can make a read run a program: GIT_EXTERNAL_DIFF=touch makes "git diff" write files, and
    # GIT_CONFIG_* and PATH do the same. The guard denies an assignment prefix without env too.
    env_assignment = (
        "The assignment $ea comes before a command. An assignment can make a read command run a program, "
        "for example GIT_EXTERNAL_DIFF, GIT_CONFIG_* or PATH, so it is not permitted before a command, "
        "with env or without it."
    )
    env_options = "|".join(f"0{o}" for o in VERIFIER_ENV_OPTIONS)
    # env reads its options until the first word that is not an option, or
    # until "--" ($ed). After the options, each word with "=" is an assignment.
    # The first other word starts the command. A loop removes each env, so
    # "env env touch f" is tested as "touch f". $eh is 1 when an env went. $ea
    # holds the first assignment: with no command after it, env only prints.
    return (
        "eh=0; "
        'while :; do case "$g" in "env "*) eh=1 ;; *) break ;; esac; et=${g#env}; ev=0; ed=0; ea=; '
        'while :; do et=${et#"${et%%[! ]*}"}; ew=${et%% *}; et=${et#"$ew"}; '
        r"""case "$ew" in *\'*|*\"*|*\\*|*\$*|*\**|*\?*|*\[*|*\{*|*\~*) """
        f'deny "$seg" "{env_word}" ;; esac; '
        'if [ "$ev" = 1 ]; then ev=0; continue; fi; '
        'case "$ed$ew" in '
        "0--) ed=1 ;; "
        "?) g=env; break ;; "
        f"{env_options}|0--unset=*|0-u?*) ;; "
        "0-u|0--unset) ev=1 ;; "
        f'0-*) deny "$seg" "{env_option}" ;; '
        '?*=*) [ -n "$ea" ] || ea=$ew ;; '
        f'*) [ -z "$ea" ] || deny "$seg" "{env_assignment}"; g=$ew$et; break ;; '
        "esac; done; done; "
        f'[ "$eh" = 0 ] || case "$g" in {_exact_or_prefix(VERIFIER_ENV_HIDDEN_READS)}) deny "$seg" "{env_hidden}" ;; esac; '
    )


def _find_rg_branches() -> str:
    """The case branches of find and rg: an option that runs a command or writes a file denies (#158)."""
    # A find option and the rg option that run a command or write a file (#158). Each word loses its quotes and
    # backslashes first, as the shell removes them.
    return (
        f'"find"|"find "*) for a in "$@"; do {_UNQUOTE}'
        f'case "$a" in {"|".join(VERIFIER_FIND_DENIED_OPTIONS)}) '
        'deny "$seg" "The find option $a runs a command or writes a file, so it is not permitted." ;; esac; done ;; '
        f'"rg"|"rg "*) for a in "$@"; do {_UNQUOTE}'
        f'case "$a" in {"|".join(f"{o}|{o}=*" for o in VERIFIER_RG_DENIED_OPTIONS)}) '
        'deny "$seg" "The rg option $a runs a command, so it is not permitted." ;; '
        "esac; done ;; "
    )


def _mktemp_file_branches() -> str:
    """The case branches of mktemp and file: each file that they make is in a temp directory (#161)."""
    # mktemp makes the file that its template names, and file -C writes a compiled magic file (#161). The words lose
    # their quotes and backslashes first, as for find and rg.
    file_compile = "The file option $a compiles a magic file and writes it, so it is not permitted. Without -C, file is a read."
    # A redirection is no argument of mktemp. A lone sign gives its target in the next word ($mr). A word that holds a
    # sign gives the text before the sign as a word, unless that text is a file descriptor number or "&".
    return (
        '"mktemp"|"mktemp "*) shift; mf=0; mt=0; mp=0; mn=0; mk=0; mx=0; mb=0; mr=0; mo=0; ms=0; '
        'for a in "$@"; do '
        'if [ "$mr" = 1 ]; then mr=0; continue; fi; '
        "case \"$a\" in '>'|'>>'|'1>'|'1>>'|'2>'|'2>>'|'&>'|'&>>'|'<'|'<<'|'0<'|*'>&'|*'<&') mr=1; continue ;; "
        "*'>'*|*'<'*) mw=${a%%'>'*}; mw=${mw%%'<'*}; "
        "case \"$mw\" in ''|'&') continue ;; *[!0-9]*) a=$mw ;; *) continue ;; esac ;; esac; "
        f"{_UNQUOTE}"
        'if [ "$mk" = 1 ]; then mk=0; mdir "$a"; continue; fi; '
        'if [ "$mx" = 1 ]; then mtpl "$a"; continue; fi; '
        # The word after a lone -t: macOS mktemp reads it as the prefix of -t, also with a hyphen, and GNU mktemp reads
        # it as an option or a template.
        'if [ "$mb" = 1 ]; then mb=0; mtpl "$a"; case "$a" in -*) ;; *) continue ;; esac; '
        # After the first template, a mktemp that does not reorder its arguments reads each word as a template. A
        # mktemp that reorders them reads the word as an option, so a "/" in it does not count in $ms.
        'elif [ "$mf" = 1 ]; then case "$a" in -*) mq=$ms; mtpl "$a"; ms=$mq ;; esac; fi; '
        'case "$a" in '
        "--) mx=1 ;; "
        # $mo records -p, --tmpdir or -t at any position: GNU mktemp and macOS mktemp read them also after a template.
        f'{"|".join(f"{o}=*" for o in MKTEMP_TMPDIR_OPTIONS)}) mo=1; [ "$mf" = 1 ] || mp=1; '
        'mdir "${a#*=}" ;; '
        f'{"|".join(MKTEMP_TMPDIR_OPTIONS)}) mo=1; [ "$mf" = 1 ] || mp=1 ;; '
        "--*) ;; "
        # A cluster of short options. The text after the first "p" is the directory of -p, or else the next word is.
        # Before that "p", a "t" is -t: macOS mktemp reads the text after it, or else the next word, as its prefix.
        '-?*) mw=${a#-}; mc=${mw%%p*}; '
        'case "$mc" in *t*) mo=1; [ "$mf" = 1 ] || mt=1; mc=${mw#*t}; if [ -n "$mc" ]; then mtpl "$mc"; else mb=1; fi ;; esac; '
        'case "$mw" in *p*) mo=1; [ "$mf" = 1 ] || mp=1; mc=${mw#*p}; '
        'if [ -n "$mc" ]; then mdir "$mc"; else mk=1; fi ;; esac ;; '
        '*) mf=1; mtpl "$a" ;; '
        "esac; done; "
        '[ "$mk" = 0 ] || deny "$seg" "The option -p needs a path argument."; '
        # After -p, --tmpdir or -t, the template is in that directory or in $TMPDIR, and the guard tested it against
        # the working directory. A name with no "/" stays in that directory, which mdir tested. A "/" can go below it.
        f'[ "$mo" = 0 ] || [ "$ms" = 0 ] || deny "$seg" "{MKTEMP_SLASH_MESSAGE}"; '
        # A name with no "/" is in the directory of -p or --tmpdir, or after -t in $TMPDIR. macOS mktemp makes each
        # template in the working directory also with -t, so -t permits one name only.
        '[ "$mn" = 0 ] || [ "$mp" = 1 ] || { [ "$mt" = 1 ] && [ "$mn" = 1 ]; } '
        f'|| deny "$seg" "{MKTEMP_TEMPLATE_MESSAGE}" ;; '
        f'"file"|"file "*) for a in "$@"; do {_UNQUOTE}'
        f'case "$a" in --co*) deny "$seg" "{file_compile}" ;; --*) ;; '
        f'-*) fw=${{a#-}}; fw=${{fw%%[{FILE_ARGUMENT_SHORT_OPTIONS}]*}}; case "$fw" in *C*) deny "$seg" "{file_compile}" ;; esac ;; '
        "esac; done ;; "
    )


def _sed_branch() -> str:
    """The case branch of "sed -n": a read only as a line range (#158)."""
    # "sed -n" is a read only as a line range (#158). A bare "sed -n" has no script, so it stays a read of the
    # table. The script is the word after -n: digits, at most one comma,
    # and "p", with "$" as the last address only in single quotes. Each later word is a path: no option, and no
    # quote, backslash, expansion or pattern character, so the shell gives sed the same words as the guard reads.
    sed_only_range = (
        "A sed -n command is permitted only as a line range: sed -n '<start>,<end>p' <path>. "
        "A sed script can run a command or write a file, and a sed option can edit a file in place. "
        "To search for a pattern, use grep."
    )
    return (
        '"sed -n "*) shift 2; sw=${1-}; [ "$#" = 0 ] || shift; sq=0; sv=$sw; '
        """case "$sw" in "'"?*"'") sq=1; sv=${sw#?}; sv=${sv%?} ;; '"'?*'"') sv=${sw#?}; sv=${sv%?} ;; esac; """
        f'case "$sv" in *p) ;; *) deny "$seg" "{sed_only_range}" ;; esac; sb=${{sv%p}}; '
        r"""case "$sb" in ''|*[!0-9,\$]*|*,*,*|,*|*,) """
        f'deny "$seg" "{sed_only_range}" ;; esac; '
        r"""case "$sb" in *\$*) [ "$sq" = 1 ] || """
        f'deny "$seg" "{sed_only_range}"; '
        r"""case "$sb" in \$|*,\$) ;; *) """
        f'deny "$seg" "{sed_only_range}" ;; esac ;; esac; '
        'for a in "$@"; do '
        r"""case "$a" in -*|*\'*|*\"*|*\\*|*\$*|*\**|*\?*|*\[*|*\{*|*\~*) """
        f'deny "$seg" "{sed_only_range}" ;; esac; done ;; '
    )


def _temp_destination_branch() -> str:
    """The case branch of cp and cd: the last path argument is a temp path, or for cd a directory in the git
    toplevel (#121)."""
    # The shell removes a redirection before it runs the command, so a path
    # that comes after one is still a path argument. A scan that stopped at the
    # redirection read the source as the destination: "cp /tmp/a >/tmp/log
    # /Users/x" writes to /Users/x.
    after_redirect = "A path argument comes after a redirection."
    # GNU cp takes its destination from -t or --target-directory, and a word
    # that starts with a hyphen is otherwise dropped as a flag. Two literal
    # prefixes do not hold the class: GNU short options cluster, so "cp -Rt
    # /Users/y /tmp/a" still takes the next word as the destination, and a GNU
    # long option accepts an unambiguous abbreviation such as "--targ". The
    # guard therefore denies every hyphen-led word that holds "t" or "T", and
    # every long option that starts with "--t" or "--n". For "cp" and "cd" the
    # only short option with a lower-case "t" is -t itself, the only long
    # options that start with "--t" are the target-directory pair, and -T with
    # --no-target-directory changes what the last path means.
    target_flag = "A flag that holds t or T can move the destination, so it is not permitted. Give the destination as the last path."
    cd_one_path = "A cd takes one path argument."
    cd_outside = (
        "The path is outside a temp directory and outside the git toplevel $wt of the working directory, "
        "or it holds .., ~ or an expansion character."
    )
    # With no toplevel, the message names no empty toplevel (#131).
    cd_outside_no_tree = (
        "The path is outside a temp directory, or it holds .., ~ or an expansion character. "
        "The working directory [$wd] is in no git tree, so a cd can go only to a temp path."
    )
    return (
        f"{_exact_or_prefix(VERIFIER_TEMP_DEST_COMMANDS)}) shift; d=; m=0; q=0; k=0; "
        'for a in "$@"; do '
        'if [ "$k" = 1 ]; then k=0; continue; fi; '
        'case "$a" in '
        f'--t*|--n*|-*t*|-*T*) deny "$seg" "{target_flag}" ;; '
        "-*) continue ;; "
        "*'>&'|'>'|'>>'|'1>'|'1>>'|'2>'|'2>>'|'&>'|'&>>'|'<'|'<<'|'0<') q=1; k=1; continue ;; "
        "*'>'*|*'<'*) q=1; continue ;; "
        "esac; "
        f'[ "$q" = 0 ] || deny "$seg" "{after_redirect}"; '
        "d=$a; m=$((m+1)); "
        "done; "
        '[ -n "$d" ] || deny "$seg" "This command needs a temp path argument."; '
        # A cd writes nothing, so it may go to a temp path or to a directory in the git toplevel of the working
        # directory (#121). bash 3.2 goes to the first of two paths, and zsh reads two paths as a substitution in the
        # working directory, so a cd takes one path only.
        f'case "$g" in cd|"cd "*) [ "$m" = 1 ] || deny "$seg" "{cd_one_path}"; '
        f'istp "$d" || incd "$d" || if [ -n "$wt" ]; then deny "$seg" "{cd_outside}"; '
        f'else deny "$seg" "{cd_outside_no_tree}"; fi; cdx=1; '
        # The directory of the cd, for a relative path after a gate (#163). incd or istp tested the path above.
        r"""cv=${d//\"/}; cv=${cv//\'/}; cv=${cv//\\/}; case "$cv" in '$TMPDIR'*) cv=$td${cv#'$TMPDIR'} ;; esac; """
        'case "$cv" in /*) cdd=$cv ;; *) cdd=${cdd%/}/$cv ;; esac ;; '
        '*) istmp "$d" || tdeny "$d" "The last path argument is outside a temp directory." ;; esac ;; '
    )


def _temp_write_branch() -> str:
    """The case branch of a write command: each path argument is a temp path."""
    return (
        f"{_exact_or_prefix(VERIFIER_TEMP_WRITE_COMMANDS)}) shift; n=0; "
        'for a in "$@"; do case "$a" in -*) continue ;; esac; '
        'if istmp "$a"; then n=$((n+1)); else tdeny "$a" "A path argument is outside a temp directory."; fi; '
        "done; "
        '[ "$n" -gt 0 ] || deny "$seg" "A write command needs a temp path argument." ;; '
    )


VERIFIER_BASH_HOOK = verifier_bash_hook()


# --- The verifier's guarded Write -------------------------------------------
#
# The verifier writes its verdict to a file in a temp directory. A Bash write of
# a verdict often fails: the Bash guard refuses a heredoc, and each backtick and
# each $( of a command, also inside quotes, and a verdict names code. So the
# verifier also has the Write tool, and this guard limits it to a temp
# directory (#98).

#: The marker that makes the Write guard identifiable in a rendered file. It is
#: not a substring of VERIFIER_GUARD_MARKER, and the reverse is also true.
VERIFIER_WRITE_GUARD_MARKER = "# agent-definitions:verifier-write-guard"

#: The fixed temp prefixes of the Write guard: the prefixes of the Bash guard
#: without the variable. The Write tool does not expand a variable, so the guard
#: reads $TMPDIR from its own environment instead.
VERIFIER_WRITE_PATH_PREFIXES: tuple[str, ...] = tuple(p for p in VERIFIER_TEMP_PATH_PREFIXES if "$" not in p)


def _verifier_write_hook() -> str:
    """Build the verifier's Write guard as one shell line.

    The hook reads `tool_input.file_path` with python3. It permits the Write
    only when the path is absolute, has no ".." component, and starts with a
    fixed temp prefix or with the value of $TMPDIR in the environment of the
    hook and a "/". Only a safe $TMPDIR adds a prefix, by the rule of
    SAFE_TEMP_DIRECTORY, which the Bash guard also uses (#166). A safe value
    with a "/private" prefix also adds its short form (#300). The guard
    reads the path as text, as the Bash guard does: it does not resolve a
    symbolic link.

    python3 prints the reason of a deny and exits 3. Any other status that is
    not 0 (no python3, a body that is not JSON, no file path, a file path that
    is not text) ends at exit 2 with the fail-closed message.
    """
    # The script holds no single quote, so a single-quoted shell word holds it
    # as a literal. The text of the path reaches the shell only as the value of
    # $r, inside double quotes, so the shell does not read it as a command.
    prefixes = ",".join(f'"{p}"' for p in VERIFIER_WRITE_PATH_PREFIXES)
    script = (
        "import json,os,pathlib,sys; "
        "j=json.load(sys.stdin); "
        'p=j["tool_input"]["file_path"]; '
        "isinstance(p,str) or sys.exit(4); "
        f"{TOPLEVEL_FINDER}; "
        f"{SAFE_TEMP_DIRECTORY}; "
        f'q=({prefixes})+tp; '
        'ok=p.startswith("/") and ".." not in p.split("/") and p.startswith(q); '
        'm="" if ok else "the file path ["+p+"] is not permitted. '
        'A verifier writes only to an absolute path in a temp directory, with no .. component."; '
        # Only a temp path needs the tree search. The Write tool expands no
        # pattern and no variable, so the path is compared as it is. The path
        # must not be in the git toplevel of the working directory (#106) or in
        # the git tree above the path, and it must hold no git tree (#125).
        'n=u(os.path.normpath(p)) if ok else ""; '
        'r=next((x for x in (top(),up(pathlib.Path(n))) if x and (n==x or n.startswith(x+"/") or x.startswith(n+"/"))),"") '
        'if ok else ""; '
        'd=dn(n+"/",n) if ok and not r else ""; '
        '(r or d[:1]=="/") and (m:="the file path ["+p+"] is in the git toplevel ["+(r or d)+"], or holds it. '
        'A verifier is read-only on each git tree: write to another temp directory."); '
        'd[:1]=="+" and (m:="the file path ["+p+"] is not permitted. The walk in ["+d[1:]+"] read '
        f'{TREE_SEARCH_LIMIT} directories and did not reach the end, so the guard cannot tell that the file path '
        'holds no git tree. The limit keeps each guard call short. Write to another temp directory."); '
        "sys.stdout.write(m); "
        "sys.exit(3 if m else 0)"
    )
    return (
        f"r=$(python3 -c '{script}' 2>/dev/null); "
        "case $? in 0) exit 0 ;; "
        '3) echo "verifier write guard: $r" >&2; exit 2 ;; '
        "*) echo 'verifier write guard: no file path, or python3 is absent. The guard fails closed.' >&2; exit 2 ;; "
        f"esac {VERIFIER_WRITE_GUARD_MARKER}"
    )


VERIFIER_WRITE_HOOK = _verifier_write_hook()

#: The OpenCode `edit` map of a verifier. OpenCode matches an `edit` rule
#: against the path relative to the worktree (packages/opencode/src/tool/write.ts
#: @ tag v1.18.31), so a path in the project never starts with "../". The one
#: allow therefore opens only a path outside the project, and the
#: `external_directory` map below limits that path to a temp directory.
VERIFIER_OPENCODE_EDIT: dict[str, str] = {"*": "deny", "../*": "allow"}


def verifier_external_directory_permission() -> dict[str, str]:
    """The OpenCode `external_directory` map of a verifier: deny first, then each fixed temp prefix.

    OpenCode asks this permission for a path outside the project, with the
    absolute parent directory and "/*" as the target
    (packages/opencode/src/tool/external-directory.ts @ tag v1.18.31). An
    OpenCode pattern holds no environment variable, so $TMPDIR is not in the map.
    """
    perm: dict[str, str] = {"*": "deny"}
    for prefix in VERIFIER_WRITE_PATH_PREFIXES:
        perm[f"{prefix}*"] = "allow"
    return perm


#: Read commands that the OpenCode verifier map leaves out. A verifier needs
#: echo and printf only to write, and the OpenCode map cannot deny each
#: redirection: see VERIFIER_OPENCODE_WRITE_DENIES (#123). `git grep` runs a
#: command with -O and --open-files-in-pager (#140). A glob reads the text of
#: the command, and the shell makes the option from other text: "-iOcat" and
#: "-'O'cat" are -O, "-eFOO" is not, and "--op" is the long option. A deny glob
#: wide enough for each form also denies most searches, so the map has no
#: `git grep` rule. The OpenCode verifier has its grep tool. `env` runs the
#: command after its options and assignments (#158), and a rule "env *" also
#: matches "env touch <file>". A glob cannot examine the words after env, so
#: the map has no `env` rule. `file -C` writes a compiled magic file, and
#: `mktemp` makes the file that its template names, also in the directory of
#: `-p` (#161). A glob cannot examine a cluster of short options, a template or
#: a directory, so the map has no `file` rule, and it permits `mktemp` only in
#: the forms of VERIFIER_OPENCODE_EXACT_READS.
VERIFIER_OPENCODE_LEFT_OUT: tuple[str, ...] = ("git grep", "echo", "printf", "env", "file", "mktemp")

#: Read commands that the OpenCode verifier map permits only as this exact
#: text, with no argument after it (#161). Each one makes a file only in the
#: temp directory.
VERIFIER_OPENCODE_EXACT_READS: tuple[str, ...] = ("mktemp", "mktemp -d")

#: The deny rules that close the OpenCode verifier map (#123). They come after
#: the read allows, because OpenCode keeps the last matching rule
#: (`evaluate` in packages/core/src/permission.ts @ tag v1.15.10, a `findLast`,
#: read 2026-10-20). OpenCode checks each simple command of the line on its
#: own, with the text of a redirection that follows that command
#: (`source` in packages/opencode/src/tool/shell.ts @ tag v1.15.10). So "*>*"
#: denies "echo x > /abs/x", "cat a >> /abs/b", "ls &> f", and also
#: "2>/dev/null" and "2>&1": a glob cannot tell a redirection to a file from
#: one to a file descriptor. The two "tee" rules stop a pipe to tee where the
#: whole line is one pattern. OpenCode gives the glob no ">" of a redirection
#: after a group, a subshell, a loop or the last command of a pipeline, so no
#: rule of the map can deny those forms.
VERIFIER_OPENCODE_WRITE_DENIES: tuple[str, ...] = ("*>*", "*| tee *", "*|tee *")


def verifier_bash_permission(gates: tuple[str, ...] = ()) -> dict[str, str]:
    """The OpenCode permission.bash map for a verifier.

    The catch-all deny is the first key, because OpenCode keeps the last
    matching rule. Each read command becomes "<command> *": OpenCode treats a
    trailing " *" as optional, so one pattern covers the bare command and the
    command with arguments, and it does not match a longer command name. The
    write denies come last, so they win over the read allows.

    This map is smaller than the Claude Code allow list on purpose. An OpenCode
    pattern cannot examine a path argument or an option, so the temp-write
    commands and the GET-only commands stay out, and so do the commands of
    VERIFIER_OPENCODE_LEFT_OUT. The commands of VERIFIER_OPENCODE_EXACT_READS
    are permitted only as their exact text.

    Each plain gate is permitted only as its exact text too (#163). A word
    after a gate can make it write ("npm run lint -- --fix"), and a pattern
    cannot tell a path from such a word, so the map has no "<gate> *" rule
    for it. A gate that ends with READ_PREFIX_MARK takes free arguments
    (#169), so its rule is "<gate> *", the entry as it is.
    """
    perm: dict[str, str] = {"*": "deny"}
    # An exact gate stays out: the map is a glob, and a glob cannot hold a
    # quote or a substitution as text that only matches itself.
    plain_gates = tuple(g for g in gates if GATE_COMMAND.fullmatch(g) or _is_free_gate(g))
    reads = tuple(c for c in VERIFIER_READ_COMMANDS if c not in VERIFIER_OPENCODE_LEFT_OUT)
    for command in reads:
        perm[f"{command} *"] = "allow"
    for command in plain_gates:
        perm[command] = "allow"
    for command in VERIFIER_OPENCODE_EXACT_READS:
        perm[command] = "allow"
    for pattern in VERIFIER_OPENCODE_WRITE_DENIES:
        perm[pattern] = "deny"
    return perm

# A PreToolUse hook on Bash. Exit 2 blocks the call and returns stderr to the
# agent. A disallowedTools entry with a specifier would remove Bash entirely,
# so the block is a hook. The hook reads the command with python3, which the
# kit already requires, so it needs no jq.
#
# The hook reads shell text. It cannot model each form of the shell, so it is
# a first line, and the pre-push hook of the engine is the guard that holds
# (see the limits page). The reader works in four steps (#359):
#
# 1. It makes the text plain. It removes each backslash-newline, decodes each
#    ANSI-C quote ($'...') into a double-quoted word, removes the "$" of each
#    locale quote ($"..."), and reads ${IFS} and $IFS as a blank.
# 2. It finds each git word: "git" in any case (a file system that ignores
#    case runs "GIT"), also in quotes, with a backslash or a path before it
#    ("git", 'git', gi''t, \git, /usr/bin/git). It does not find a git word
#    with a variable or a glob inside it (gi${X}t, /usr/bin/gi?). It reads the
#    words after it (W): a quoted part, an escaped character, or a run of
#    characters that is not a space, a quote or a shell operator. It steps
#    over each redirection (R: 2>&1, >/dev/null, 2> file, <file, &>file). It
#    removes the quotes and the backslashes of each word. Then it skips the
#    global options of git (O): "-C <path>", "-c <name>=<value>", a long
#    option that takes the next word ("--git-dir <path>"), and each other word
#    that starts with "-". The first word after the options is the subcommand.
# 3. A git command is unknown when a word up to its subcommand holds "$", a
#    backtick, a brace or a glob character, or when its words stop at "(" or
#    "<(" before a subcommand: the shell makes the value of that word, so the
#    reader cannot tell the options from the subcommand.
# 4. A command word that is a substitution or a variable ($(which git),
#    `which git`, $G) is unknown too: the shell gives the command.
#
# - Exit 4: an option is "-c core.hooksPath..." (in any case) or
#   "--config-env". A setting on the command line wins over each
#   configuration file, so it can turn off the pre-push hook of the engine.
# - Exit 3: the subcommand is push, send-pack or http-push (in any case); an option
#   "-c alias.<name>=..." names one of them; the text has the dashed binary
#   git-push, git-send-pack or git-http-push (with any path before it); or the
#   raw text matches the pattern of the guard before #359, which is a floor:
#   the guard never allows a command that the earlier guard refused.
# - Exit 5: an unknown git command or command word, and the text after it
#   names push, send-pack, core.hooksPath or --config-env.
# - Exit 0: any other command, also a read that names a push as an argument
#   ("git log --grep push"), and an unknown command that names none of them.
#
# Any other status ends at exit 2: the input holds no command text, a C escape
# that python3 cannot decode, or python3 is absent (status 127). The hook
# fails closed.
_GIT_PUSH_SCRIPT = "; ".join((
    "import json,re,sys",
    'r=json.load(sys.stdin)["tool_input"]["command"]',
    # The C escapes of an ANSI-C quote, as bash decodes them.
    r'E={"n":"\n","t":"\t","r":"\r","a":"\a","b":"\b","e":"\x1b","E":"\x1b","f":"\f","v":"\v"}',
    r'D=lambda x:re.sub(r"\\(x[0-9a-fA-F]{1,2}|u[0-9a-fA-F]{1,4}|U[0-9a-fA-F]{1,8}|[0-7]{1,3}|.)",'
    r'lambda m:(lambda g:chr(int(g[1:],16)) if g[0] in "xuU" and len(g)>1 else chr(int(g,8)) if g[0] in "01234567" else E.get(g,g))(m.group(1)),x)',
    # A decoded value goes back into the text as one double-quoted word.
    r'Q=lambda x:"\x22"+re.sub(r"[\x22\\$\x60]",lambda m:"\\"+m.group(0),x)+"\x22"',
    r'c=re.sub(r"\$\x27((?:\\.|[^\x27\\])*)\x27",lambda m:Q(D(m.group(1))),r.replace("\\\n",""))',
    r'c=re.sub(r"\$\{IFS\}|\$IFS(?!\w)"," ",re.sub(r"\$(?=\x22)","",c))',
    r'W=r"(?:\x27[^\x27]*\x27|\x22(?:\\.|[^\x22\\])*\x22|\\.|[^\s\x27\x22\\;&|<>()])+"',
    r'R=r"[0-9]*(?:[<>]&[0-9-]+|(?:&>>?|>>?\|?|<<<|<<-?|<>|<)[ \t]*"+W+")"',
    r'O=r"(?:(?:-[Cc]|--(?:git-dir|work-tree|namespace|super-prefix|config-env|attr-source))\x00[^\x00]*\x00|-[^\x00]*\x00)"',
    r'P=r"(?i:push|send-pack|http-push)"',
    r'S=lambda x:"\x00".join(re.sub(r"[\x27\x22\\]","",t) for t in re.findall(r"(?:"+R+r")|("+W+r")",x) if t)+"\x00"',
    r'K=r"(?<![\w.-])[\x27\x22\\]*[gG][\x27\x22\\]*[iI][\x27\x22\\]*[tT][\x27\x22]*(?![\w.-])"',
    r'G=[(S(m.group(1)),c[m.end():],c[m.start():]) for m in re.finditer(K+r"((?:[ \t]*"+R+r"|[ \t]+"+W+r")*)",c)]',
    r'M=lambda s:re.match(O+r"*[^\x00-][^\x00]*\x00",s)',
    r'Y=r"[$\x60{}*?\[]"',
    r'U=lambda s,a:bool(re.search(Y,M(s).group(0)) if M(s) else re.search(Y,s) or re.match(r"[ \t]*<?\(",a))',
    r'N=lambda t:re.search(r"(?i:push|send-pack|hookspath|config-env)",re.sub(r"[\x27\x22\\{},]","",t))',
    # The start of each command word that is a substitution or a variable.
    r'V=[m.end() for m in re.finditer(r"(?:^|[;&|\n(\x60{}]|\$\(|\b(?:then|do|else|elif|if|while|until|exec|command|env|nohup|time|sudo|xargs|eval)\b)'
    r'[ \t]*(?:\w+=\S*[ \t]+)*(?=[\x22\x27]?[$\x60])",c)]',
    r'sys.exit(4 if any(re.match(O+r"*?(?:-c\x00(?i:core\.hookspath)|--config-env[=\x00])",s) for s,a,t in G) '
    r'else 3 if re.search(r"\bgit(\s+-C\s+\S+)?\s+push\b",r) or re.search(r"(?<![\w.-])(?i:git)-"+P+r"(?![\w.-])",c) '
    r'or any(re.match(O+r"*"+P+r"\x00",s) or re.match(O+r"*?-c\x00(?i:alias\.)[^\x00]*"+P,s) for s,a,t in G) '
    r'else 5 if any(U(s,a) and N(t) for s,a,t in G) or any(N(c[k:]) for k in V) else 0)',
))

GIT_PUSH_HOOK = (
    f"python3 -c '{_GIT_PUSH_SCRIPT}' 2>/dev/null; "
    "case $? in 0) exit 0 ;; "
    "3) echo 'git push is blocked for specialist agents (also send-pack and http-push). Report the branch to the coordinator.' >&2; exit 2 ;; "
    "4) echo 'A git command that sets core.hooksPath or uses --config-env is blocked for specialist agents. "
    "The pre-push hook must run.' >&2; exit 2 ;; "
    "5) echo 'A command that the guard cannot read as plain text (a substitution, a variable, a shell quote form, a brace or a glob "
    "before the git subcommand, or a command word that is a substitution) is blocked for specialist agents "
    "when its text names push, send-pack, core.hooksPath or --config-env. Write the command as plain text.' >&2; exit 2 ;; "
    "*) echo 'specialist push guard: no command text, or python3 is absent. The guard fails closed.' >&2; exit 2 ;; esac"
)

#: The `permission.bash` map of an OpenCode specialist. The catch-all comes
#: first: OpenCode keeps the last matching rule, so a deny placed before "*"
#: is shadowed and the agent can push. An OpenCode pattern is an anchored glob
#: (ADR 0002): "git push*" becomes "^git push.*$". "git -* push*" covers a
#: push after the global options of git ("git -C <path> push",
#: "git -c x=y push", "git --no-pager push"), and also denies a read with
#: options before it that names a push as an argument. The send-pack and
#: http-push denies stop the two other git commands that push, with no
#: pre-push hook. The last three denies stop a git command that turns off the
#: pre-push hook of the engine (#359). The glob is case-sensitive, so the map
#: names the two usual spellings of the key. The second review of #359 added
#: the denies of each form that a pattern anchored at the command word can
#: match: a redirection before the push ("git 2>&1 push"), a quoted git word,
#: $IFS after git, a substitution or a variable as the first word, an ANSI-C
#: quote ($'...'), a brace before the push, and the dashed binaries. The map
#: does not add a wider "*git push*" pattern (ADR 0002), so a push in a
#: substitution of another command, or with a git word that the patterns do
#: not name (gi''t, a path, "Git" in another mixed case), passes OpenCode.
#: The glob is case-sensitive, so the map denies the upper case "GIT" only.
SPECIALIST_OPENCODE_BASH: dict[str, str] = {
    "*": "allow",
    "git push*": "deny",
    "git -* push*": "deny",
    "git send-pack*": "deny",
    "git -* send-pack*": "deny",
    "git http-push*": "deny",
    "git -* http-push*": "deny",
    "git *>* push*": "deny",
    "git *<* push*": "deny",
    "git$*push*": "deny",
    "git $*push*": "deny",
    "git *$'*": "deny",
    "git *{push*": "deny",
    "git `*": "deny",
    "git *-c *alias.*push*": "deny",
    "\\git*push*": "deny",
    '"git"*push*': "deny",
    "'git'*push*": "deny",
    "git-push*": "deny",
    "git-send-pack*": "deny",
    "git-http-push*": "deny",
    "$(git --exec-path)/git-*": "deny",
    "GIT *": "deny",
    "git *-c *core.hooksPath*": "deny",
    "git *-c *core.hookspath*": "deny",
    "git *--config-env*": "deny",
}
