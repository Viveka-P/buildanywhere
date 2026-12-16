# Corpus v1 results: arm64 (aarch64-linux-gnu, glibc, static)

Run on 2026-12-14 with `corpus/run_corpus.py corpus/arm64-v1.txt --arch arm64 --cap 1.50`
(claude-opus-5-5, effort medium, max 15 iterations, 60k-token budget per build).
Cost is computed from build.json tokens at $4 / $20 per million input / output tokens.

**Success rate: 10/10. Total cost: $1.02.**

| Project | Build system | Result | Rounds | Tokens in / out | Cost | Smoke test under QEMU |
|---|---|---|---|---|---|---|
| linenoise | Make | pass | 3 | 9,684 / 739 | $0.054 | example ran, read a line from stdin |
| lz4 | Make | pass | 5 | 20,053 / 901 | $0.098 | `--version`, compress/decompress round trip |
| pigz | Make + zlib | pass | 4 | 17,174 / 746 | $0.084 | `--version`, compress/decompress round trip |
| cJSON | CMake* | pass | 3 | 11,633 / 878 | $0.064 | test program printed version and parsed samples |
| json-c | CMake | pass | 4 | 19,014 / 1,254 | $0.101 | `json_parse` parsed a sample file |
| cmatrix | CMake + ncurses | pass | 7 | 34,239 / 1,313 | $0.163 | `-V` |
| iperf3 | Autotools | pass | 4 | 16,026 / 1,072 | $0.086 | `--version`, 1 s loopback client/server test |
| htop | Autotools + ncurses | pass | 4 | 19,884 / 1,089 | $0.101 | `--version` |
| minisign | CMake + libsodium | pass | 4 | 19,462 / 1,223 | $0.102 | `-v`, keygen + sign + verify |
| tmux | Autotools + libevent, ncurses | pass | 6 | 36,242 / 1,205 | $0.169 | `-V` |

All ten artifacts were confirmed with `file` as statically linked ARM aarch64 ELF executables.

## Caveats

- \*cJSON: the agent used the project's plain Makefile, not CMake, and the artifact is
  cJSON's test program (cJSON is a library with no CLI). So the CMake path was exercised by
  json-c, cmatrix and minisign, not cJSON.
- Five smoke tests (cmatrix, htop, tmux, and partly linenoise and cJSON) only check that the
  binary starts. The other five ran a real function (round trip, parse, sign/verify, network test).
- This corpus is small and well maintained. It shows the agent handles the common build
  systems and cross-installing -dev packages, but it is not yet a hard test.
