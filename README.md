[![Build Status](https://github.com/adamtheturtle/literalizer-cli/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/adamtheturtle/literalizer-cli/actions) [![PyPI](https://badge.fury.io/py/literalizer-cli.svg)](https://badge.fury.io/py/literalizer-cli)

# literalizer-cli

CLI for literalizer - convert data structures to native language literal syntax.

- [Usage example](#usage-example)
- [Installation](#installation)
  - [With `pip`](#with-pip)
  - [With Homebrew (macOS, Linux, WSL)](#with-homebrew-macos-linux-wsl)
  - [With winget (Windows)](#with-winget-windows)
  - [Pre-built Linux (x86) binaries](#pre-built-linux-x86-binaries)
  - [Pre-built macOS (ARM) binaries](#pre-built-macos-arm-binaries)
  - [Pre-built Windows binaries](#pre-built-windows-binaries)
  - [With Docker](#with-docker)
  - [With Nix](#with-nix)
  - [Using `literalize` as a pre-commit hook](#using-literalize-as-a-pre-commit-hook)
- [Full documentation](#full-documentation)

## Usage example

```console
$ echo '{"name": "Alice", "age": 30}' | literalize --language go
map[string]interface{}{
    "name": "Alice",
    "age": 30,
}

$ echo '[1, 2, 3]' | literalize --language rust
vec![
    1,
    2,
    3,
]

$ echo '[["alice", 30], ["bob", 25]]' | literalize --language python --mode call --call-function create_user --call-params name,age
create_user(name="alice", age=30)
create_user(name="bob", age=25)
```

Select call rows from a mapping, including a TOML table:

    $ echo 'calls = [["Ada"], ["Grace"]]' | literalize --language python --input-format toml --mode call --input-root-key calls --call-function welcome --call-params name
    welcome(name="Ada")
    welcome(name="Grace")

Use `--collection-layout multiline` to expand nested collections in literals or call arguments.

## Installation

### With `pip`

Requires Python 3.12+.

```shell
pip install literalizer-cli
```

### With Homebrew (macOS, Linux, WSL)

Requires [Homebrew](https://docs.brew.sh/Installation).

```shell
brew tap adamtheturtle/literalizer-cli
brew install literalizer-cli
```

### With winget (Windows)

Requires [winget](https://learn.microsoft.com/en-us/windows/package-manager/winget/).

```shell
winget install --id adamtheturtle.literalizer-cli --source winget --exact
```

The winget package may not be the latest version.

### Pre-built Linux (x86) binaries

```console
$ curl --fail -L https://github.com/adamtheturtle/literalizer-cli/releases/download/2026.11.25.1/literalize-linux -o /usr/local/bin/literalize &&
    chmod +x /usr/local/bin/literalize
```

### Pre-built macOS (ARM) binaries

```console
$ curl --fail -L https://github.com/adamtheturtle/literalizer-cli/releases/download/2026.11.25.1/literalize-macos -o /usr/local/bin/literalize &&
    chmod +x /usr/local/bin/literalize
```

### Pre-built Windows binaries

Download the Windows executable from the [latest release](https://github.com/adamtheturtle/literalizer-cli/releases/latest) and place it in a directory on your `PATH`.

### With Docker

```console
$ docker run --rm -i ghcr.io/adamtheturtle/literalizer-cli:latest literalize --help
```

### With Nix

Requires [Nix](https://nixos.org/download/).

```shell
nix --extra-experimental-features 'nix-command flakes' run "github:adamtheturtle/literalizer-cli/2026.11.25.1" -- --help
```

To avoid passing `--extra-experimental-features` every time, [enable flakes](https://wiki.nixos.org/wiki/Flakes#Enabling_flakes_permanently) permanently.

Or add to your flake inputs:

```nix
{
  inputs.literalizer-cli.url = "github:adamtheturtle/literalizer-cli";
}
```

### Using `literalize` as a pre-commit hook

To run `literalize` with [pre-commit](https://pre-commit.com), add hooks like the following to your `.pre-commit-config.yaml`:

```yaml
-   repo: https://github.com/adamtheturtle/literalizer-cli-pre-commit
    rev: v2026.11.25.1
    hooks:
    -   id: literalize
        args: ["--language", "python"]
```

## Full documentation

See the [full documentation](https://adamtheturtle.github.io/literalizer-cli/).
