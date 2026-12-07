"""CLI for literalizer - convert data to native language literal
syntax.
"""

import enum
import sys
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import click
import literalizer.exceptions
from click.core import ParameterSource
from literalizer import (
    CollectionLayout,
    ExistingVariable,
    IdentifierCase,
    InputFormat,
    Language,
    LanguageCls,
    LiteralizeResult,
    NewVariable,
    VariableForm,
    literalize,
    literalize_call,
)
from literalizer.languages import ALL_LANGUAGES, Python

try:
    __version__ = version(distribution_name="literalizer-cli")
except PackageNotFoundError:  # pragma: no cover
    from ._setuptools_scm_version import __version__


def _installed_literalizer_version() -> str:
    """Return the installed ``literalizer`` version.

    Returns:
        The version, or ``"unknown"`` when the distribution is absent.
    """
    try:
        return version(distribution_name="literalizer")
    except PackageNotFoundError:  # pragma: no cover
        return "unknown"


# The rendering comes from literalizer, so the library version decides what
# the output looks like. Reporting only the wrapper leaves that invisible.
_VERSION_MESSAGE = (
    f"%(prog)s %(version)s (literalizer {_installed_literalizer_version()})"
)

_LANGUAGE_MAP = {
    lang_cls.__name__.lower(): lang_cls for lang_cls in ALL_LANGUAGES
}

_INPUT_FORMATS = ("json", "json5", "yaml", "toml")

_INPUT_FORMAT_MAP: dict[str, InputFormat] = {
    "json": InputFormat.JSON,
    "json5": InputFormat.JSON5,
    "yaml": InputFormat.YAML,
    "toml": InputFormat.TOML,
}

_INDENT = "    "
_MAX_PRE_INDENT_LEVEL = 100
"""Upper bound on ``--pre-indent-level``."""

_REF_CASE_MAP: dict[str, IdentifierCase] = {
    member.name.lower(): member for member in IdentifierCase
}


# Map from CLI option name to a getter for the enum class.
_OPTION_TO_ENUM: dict[str, Callable[[LanguageCls], type[enum.Enum]]] = {
    "sequence_format": lambda cls, /: cls.SequenceFormats,
    "set_format": lambda cls, /: cls.SetFormats,
    "date_format": lambda cls, /: cls.DateFormats,
    "datetime_format": lambda cls, /: cls.DatetimeFormats,
    "bytes_format": lambda cls, /: cls.BytesFormats,
    "comment_format": lambda cls, /: cls.CommentFormats,
    "variable_type_hints": lambda cls, /: cls.VariableTypeHints,
    "declaration_style": lambda cls, /: cls.DeclarationStyles,
    "dict_entry_style": lambda cls, /: cls.DictEntryStyles,
    "dict_format": lambda cls, /: cls.DictFormats,
    "float_format": lambda cls, /: cls.FloatFormats,
    "integer_format": lambda cls, /: cls.IntegerFormats,
    "numeric_literal_suffix": lambda cls, /: cls.NumericLiteralSuffixes,
    "numeric_separator": lambda cls, /: cls.NumericSeparators,
    "string_format": lambda cls, /: cls.StringFormats,
    "trailing_comma": lambda cls, /: cls.TrailingCommas,
    "empty_dict_key": lambda cls, /: cls.EmptyDictKey,
    "statement_terminator_style": lambda cls, /: cls.StatementTerminatorStyles,
    "heterogeneous_strategy": lambda cls, /: cls.HeterogeneousStrategies,
    "call_style": lambda cls, /: cls.CallStyles,
    "numeric_style": lambda cls, /: cls.NumericStyles,
    "language_version": lambda cls, /: cls.VersionFormats,
    "annotation_evaluation": lambda _: Python.AnnotationEvaluations,  # noqa: KW003
    "union_format": lambda _: Python.UnionFormats,  # noqa: KW003
}


def _get_enum_for_option(
    *,
    lang_cls: LanguageCls,
    option_name: str,
) -> type[enum.Enum]:
    """Get the enum class for a language option."""
    return _OPTION_TO_ENUM[option_name](lang_cls)


# Constructor options that only some languages accept.  For each, a
# getter reads the ``supports_*`` flag that ``literalizer`` exposes on
# :class:`LanguageCls`.  Options not in this map are accepted by every
# language and need no support probe.
_OPTION_SUPPORT_FLAG: dict[str, Callable[[LanguageCls], bool]] = {
    "module_name": lambda cls, /: cls.supports_module_name,
    "program_name": lambda cls, /: "program_name" in cls.__dataclass_fields__,
    "null_constructor_name": (
        lambda cls, /: "null_constructor_name" in cls.__dataclass_fields__
    ),
    "empty_dict_key": lambda cls, /: cls.supports_empty_dict_key,
    "call_style": lambda cls, /: cls.supports_call_style,
    "default_dict_key_type": (
        lambda cls, /: cls.supports_default_dict_key_type
    ),
    "default_dict_value_type": (
        lambda cls, /: cls.supports_default_dict_value_type
    ),
    "default_sequence_element_type": (
        lambda cls, /: cls.supports_default_sequence_element_type
    ),
    "default_set_element_type": (
        lambda cls, /: cls.supports_default_set_element_type
    ),
    "default_ordered_map_value_type": (
        lambda cls, /: cls.supports_default_ordered_map_value_type
    ),
    "record_struct_name_prefix": (
        lambda cls, /: cls.supports_record_struct_name_prefix
    ),
    "heterogeneous_value_variant_name": (
        lambda cls, /: "heterogeneous_value_variant_name" in cls.__dict__
    ),
    "multiline_raw_string_delimiter_base": (
        lambda cls, /: "multiline_raw_string_delimiter_base" in cls.__dict__
    ),
    "annotation_evaluation": lambda cls, /: (
        "AnnotationEvaluations" in vars(cls)
    ),
    "union_format": lambda cls, /: "UnionFormats" in vars(cls),
}


def _language_accepts_param(*, lang_cls: LanguageCls, name: str) -> bool:
    """Return whether the language's constructor accepts ``name``."""
    getter = _OPTION_SUPPORT_FLAG.get(name)
    return getter is None or getter(lang_cls)


def _all_choices_for_option(*, option_name: str) -> list[str]:
    """Collect all valid enum member names for an option."""
    members: set[str] = set()
    for lang_cls in ALL_LANGUAGES:
        if not _language_accepts_param(
            lang_cls=lang_cls,
            name=option_name,
        ):
            continue
        enum_cls = _get_enum_for_option(
            lang_cls=lang_cls,
            option_name=option_name,
        )
        members.update(m.lower() for m in enum_cls.__members__)
    return sorted(members)


def _choices_help(*, label: str, option_name: str) -> str:
    """Build a help string listing all choices for a language option."""
    choices = ", ".join(
        _all_choices_for_option(option_name=option_name),
    )
    # --help renders before --language is parsed, so the list cannot be
    # narrowed to the selected language. Say so rather than implying every
    # value works everywhere; the option itself still validates per language.
    return (
        f"{label} (language-specific). Choices across all languages: "
        f"{choices}. Not every language accepts every value."
    )


_SEQUENCE_FORMAT_HELP = _choices_help(
    label="Sequence format",
    option_name="sequence_format",
)
_SET_FORMAT_HELP = _choices_help(
    label="Set format",
    option_name="set_format",
)
_DATE_FORMAT_HELP = _choices_help(
    label="Date format",
    option_name="date_format",
)
_DATETIME_FORMAT_HELP = _choices_help(
    label="Datetime format",
    option_name="datetime_format",
)
_BYTES_FORMAT_HELP = _choices_help(
    label="Bytes format",
    option_name="bytes_format",
)
_COMMENT_FORMAT_HELP = _choices_help(
    label="Comment format",
    option_name="comment_format",
)
_VARIABLE_TYPE_HINTS_HELP = _choices_help(
    label="Variable type hints",
    option_name="variable_type_hints",
)
_DECLARATION_STYLE_HELP = _choices_help(
    label="Declaration style",
    option_name="declaration_style",
)
_DICT_ENTRY_STYLE_HELP = _choices_help(
    label="Dict entry style",
    option_name="dict_entry_style",
)
_DICT_FORMAT_HELP = _choices_help(
    label="Dict format",
    option_name="dict_format",
)
_FLOAT_FORMAT_HELP = _choices_help(
    label="Float format",
    option_name="float_format",
)
_INTEGER_FORMAT_HELP = _choices_help(
    label="Integer format",
    option_name="integer_format",
)
_NUMERIC_LITERAL_SUFFIX_HELP = _choices_help(
    label="Numeric literal suffix",
    option_name="numeric_literal_suffix",
)
_NUMERIC_SEPARATOR_HELP = _choices_help(
    label="Numeric separator",
    option_name="numeric_separator",
)
_STRING_FORMAT_HELP = _choices_help(
    label="String format",
    option_name="string_format",
)
_TRAILING_COMMA_HELP = _choices_help(
    label="Trailing comma",
    option_name="trailing_comma",
)
_EMPTY_DICT_KEY_HELP = _choices_help(
    label="Empty dict key handling",
    option_name="empty_dict_key",
)
_STATEMENT_TERMINATOR_STYLE_HELP = _choices_help(
    label="Statement terminator style",
    option_name="statement_terminator_style",
)
_HETEROGENEOUS_STRATEGY_HELP = _choices_help(
    label="Heterogeneous-collection strategy",
    option_name="heterogeneous_strategy",
)
_CALL_STYLE_HELP = _choices_help(
    label="Call style",
    option_name="call_style",
)
_NUMERIC_STYLE_HELP = _choices_help(
    label="Numeric style",
    option_name="numeric_style",
)
_LANGUAGE_VERSION_HELP = _choices_help(
    label="Target language version",
    option_name="language_version",
)
_ANNOTATION_EVALUATION_HELP = _choices_help(
    label="Annotation evaluation",
    option_name="annotation_evaluation",
)
_UNION_FORMAT_HELP = _choices_help(
    label="Union annotation format",
    option_name="union_format",
)


def _all_modifier_choices() -> list[str]:
    """Collect every modifier name across all languages."""
    members: set[str] = set()
    for lang_cls in ALL_LANGUAGES:
        members.update(m.lower() for m in lang_cls.Modifiers.__members__)
    return sorted(members)


_MODIFIER_HELP = (
    "Declaration modifier (language-specific, repeatable). "
    f"Choices: {', '.join(_all_modifier_choices())}."
)


def _resolve_modifiers(
    *,
    lang_cls: LanguageCls,
    values: tuple[str, ...],
) -> frozenset[enum.Enum]:
    """Resolve CLI modifier strings to the language's Modifiers
    members.
    """
    if len(values) == 0:
        return frozenset[enum.Enum]()
    modifier_enum = lang_cls.Modifiers
    if len(modifier_enum.__members__) == 0:
        lang_name = lang_cls.__name__.lower()
        raise click.UsageError(
            message=(
                f"--modifier is not supported for language '{lang_name}'."
            ),
        )
    seen: set[str] = set()
    for value in values:
        lowered = value.lower()
        if lowered in seen:
            raise click.UsageError(
                message=f"--modifier {value} is given more than once.",
            )
        seen.add(lowered)
    resolved: set[enum.Enum] = set()
    for value in values:
        upper_value = value.upper()
        if upper_value not in modifier_enum.__members__:
            choices = ", ".join(
                sorted(m.lower() for m in modifier_enum.__members__),
            )
            raise click.UsageError(
                message=(
                    f"Invalid value '{value}' for --modifier. "
                    f"Valid choices: {choices}."
                ),
            )
        resolved.add(modifier_enum[upper_value])
    return frozenset(resolved)


# Language options that take a free-form string rather than an enum.
# Each is supported only by languages whose constructor accepts it.
_STRING_OPTIONS: frozenset[str] = frozenset(
    {
        "default_dict_key_type",
        "default_dict_value_type",
        "default_sequence_element_type",
        "default_set_element_type",
        "default_ordered_map_value_type",
        "module_name",
        "program_name",
        "null_constructor_name",
        "record_struct_name_prefix",
        "heterogeneous_value_variant_name",
        "multiline_raw_string_delimiter_base",
    },
)


def _resolve_language_option(
    *,
    lang_cls: LanguageCls,
    option_name: str,
    value: str,
) -> enum.Enum:
    """Resolve a CLI string value to a language enum member."""
    enum_cls = _get_enum_for_option(
        lang_cls=lang_cls,
        option_name=option_name,
    )
    upper_value = value.upper()
    if upper_value not in enum_cls.__members__:
        choices = ", ".join(
            sorted(m.lower() for m in enum_cls.__members__),
        )
        cli_name = option_name.replace("_", "-")
        raise click.UsageError(
            message=f"Invalid value '{value}' for "
            f"--{cli_name}. Valid choices: {choices}.",
        )
    return enum_cls[upper_value]


def _validate_indent(
    context: click.Context,
    parameter: click.Parameter,
    value: str,
) -> str:
    """Reject indents that would emit malformed source.

    An empty indent flattens nested output so the structure is lost, and an
    indent holding a line break splits one logical line across several.

    Args:
        context: The click context. Unused.
        parameter: The parameter being validated. Unused.
        value: The indent string.

    Returns:
        The indent string.

    Raises:
        click.BadParameter: If the indent is empty or spans lines.
    """
    del context, parameter
    if value == "":
        msg = "--indent cannot be empty."
        raise click.BadParameter(message=msg)
    if "\n" in value or "\r" in value:
        msg = "--indent cannot contain a line break."
        raise click.BadParameter(message=msg)
    return value


def _validate_ref_key(
    context: click.Context,
    parameter: click.Parameter,
    value: str,
) -> str:
    """Reject a ref key that could never match a mapping key.

    Args:
        context: The click context. Unused.
        parameter: The parameter being validated. Unused.
        value: The ref key.

    Returns:
        The ref key.

    Raises:
        click.BadParameter: If the key is empty or only whitespace.
    """
    del context, parameter
    if value.strip() == "":
        msg = "--ref-key cannot be empty or whitespace."
        raise click.BadParameter(message=msg)
    return value


def _given_on_command_line(*, name: str) -> bool:
    """Return whether an option was supplied rather than left at its
    default.

    Options that do nothing in the selected mode are rejected, so the check
    has to distinguish an explicit value from a default that happens to match.
    """
    context = click.get_current_context()
    source = context.get_parameter_source(name=name)
    return source == ParameterSource.COMMANDLINE


def _reject_options_ignored_by_mode(*, mode: str) -> None:
    """Reject options that the selected mode never reads.

    Silently ignoring them hides a mistake: the command succeeds and prints
    output that does not reflect what was asked for.

    Raises:
        click.UsageError: If an option is set that the mode ignores.
    """
    ignored_by_mode = {
        "call": (
            ("pre_indent_level", "--pre-indent-level"),
            ("include_delimiters", "--include-delimiters"),
        ),
        "literal": (
            ("call_function", "--call-function"),
            ("call_params", "--call-params"),
            ("per_element", "--per-element"),
            ("input_root_key", "--input-root-key"),
        ),
    }
    for name, flag in ignored_by_mode[mode]:
        if _given_on_command_line(name=name):
            raise click.UsageError(
                message=f"{flag} has no effect in {mode} mode.",
            )


# Keep the result type defined by the public Literalizer API.
def literalize_input(  # noqa: NTR001
    *,
    input_string: str,
    language: Language,
    input_format: InputFormat,
    collection_layout: CollectionLayout = CollectionLayout.COMPACT,
    pre_indent_level: int,
    include_delimiters: bool,
    variable_form: VariableForm | None,
    wrap_in_file: bool,
    ref_case: IdentifierCase | None,
    ref_key: str,
) -> LiteralizeResult:
    """Literalize input and surface literalizer errors as CLI errors."""
    try:
        return literalize(
            source=input_string,
            input_format=input_format,
            collection_layout=collection_layout,
            language=language,
            pre_indent_level=pre_indent_level,
            include_delimiters=include_delimiters,
            variable_form=variable_form,
            wrap_in_file=wrap_in_file,
            ref_case=ref_case,
            ref_key=ref_key,
        )
    except RecursionError as exc:
        raise click.ClickException(
            message="The input is nested too deeply to render.",
        ) from exc
    except literalizer.exceptions.LiteralizerError as exc:
        raise click.ClickException(message=str(object=exc)) from exc


# Keep the result type defined by the public Literalizer API.
def literalize_call_input(  # noqa: NTR001
    *,
    input_string: str,
    language: Language,
    input_format: InputFormat,
    collection_layout: CollectionLayout = CollectionLayout.COMPACT,
    input_root_key: str | None = None,
    target_function: str,
    parameter_names: tuple[str, ...],
    per_element: bool,
    wrap_in_file: bool,
    ref_case: IdentifierCase | None,
    ref_key: str,
    variable_form: VariableForm | None,
) -> LiteralizeResult:
    """Literalize input as function calls, surfacing errors as CLI
    errors.
    """
    try:
        return literalize_call(
            source=input_string,
            input_format=input_format,
            collection_layout=collection_layout,
            language=language,
            input_root_key=input_root_key,
            target_function=target_function,
            parameter_names=parameter_names,
            per_element=per_element,
            wrap_in_file=wrap_in_file,
            ref_case=ref_case,
            ref_key=ref_key,
            variable_form=variable_form,
        )
    except RecursionError as exc:
        raise click.ClickException(
            message="The input is nested too deeply to render.",
        ) from exc
    except literalizer.exceptions.LiteralizerError as exc:
        raise click.ClickException(message=str(object=exc)) from exc


@click.command(name="literalize")
@click.version_option(version=__version__, message=_VERSION_MESSAGE)
@click.option(
    "--language",
    "-l",
    required=True,
    type=click.Choice(choices=sorted(_LANGUAGE_MAP), case_sensitive=False),
    help="Target language for output.",
)
@click.option(
    "--input-file",
    type=click.Path(
        exists=True,
        dir_okay=False,
        readable=True,
        path_type=Path,
    ),
    default=None,
    help="Read input from this file instead of standard input.",
)
@click.option(
    "--input-format",
    "-f",
    default="yaml",
    type=click.Choice(choices=_INPUT_FORMATS, case_sensitive=False),
    help="Input data format.",
)
@click.option(
    "--pre-indent-level",
    default=0,
    # Bounded because each level multiplies the indent string across every
    # output line, so a large value turns a small input into a huge output.
    type=click.IntRange(min=0, max=_MAX_PRE_INDENT_LEVEL),
    help="Number of indent levels to prefix each output line with.",
)
@click.option(
    "--indent",
    default=_INDENT,
    callback=_validate_indent,
    help="Indentation string.",
)
@click.option(
    "--include-delimiters/--no-include-delimiters",
    default=True,
    help="Include opening/closing delimiters.",
)
@click.option(
    "--variable-name",
    default=None,
    help="Variable name for the output assignment.",
)
@click.option(
    "--new-variable/--no-new-variable",
    default=True,
    help="Declare a new variable.",
)
@click.option(
    "--modifier",
    "modifiers",
    multiple=True,
    help=_MODIFIER_HELP,
)
@click.option(
    "--wrap-in-file/--no-wrap-in-file",
    default=False,
    help="Wrap output as a complete, valid source file.",
)
@click.option(
    "--sequence-format",
    default=None,
    help=_SEQUENCE_FORMAT_HELP,
)
@click.option(
    "--set-format",
    default=None,
    help=_SET_FORMAT_HELP,
)
@click.option(
    "--date-format",
    default=None,
    help=_DATE_FORMAT_HELP,
)
@click.option(
    "--datetime-format",
    default=None,
    help=_DATETIME_FORMAT_HELP,
)
@click.option(
    "--bytes-format",
    default=None,
    help=_BYTES_FORMAT_HELP,
)
@click.option(
    "--comment-format",
    default=None,
    help=_COMMENT_FORMAT_HELP,
)
@click.option(
    "--variable-type-hints",
    default=None,
    help=_VARIABLE_TYPE_HINTS_HELP,
)
@click.option(
    "--declaration-style",
    default=None,
    help=_DECLARATION_STYLE_HELP,
)
@click.option(
    "--dict-entry-style",
    default=None,
    help=_DICT_ENTRY_STYLE_HELP,
)
@click.option(
    "--dict-format",
    default=None,
    help=_DICT_FORMAT_HELP,
)
@click.option(
    "--float-format",
    default=None,
    help=_FLOAT_FORMAT_HELP,
)
@click.option(
    "--integer-format",
    default=None,
    help=_INTEGER_FORMAT_HELP,
)
@click.option(
    "--numeric-literal-suffix",
    default=None,
    help=_NUMERIC_LITERAL_SUFFIX_HELP,
)
@click.option(
    "--numeric-separator",
    default=None,
    help=_NUMERIC_SEPARATOR_HELP,
)
@click.option(
    "--string-format",
    default=None,
    help=_STRING_FORMAT_HELP,
)
@click.option(
    "--trailing-comma",
    default=None,
    help=_TRAILING_COMMA_HELP,
)
@click.option(
    "--empty-dict-key",
    default=None,
    help=_EMPTY_DICT_KEY_HELP,
)
@click.option(
    "--statement-terminator-style",
    default=None,
    help=_STATEMENT_TERMINATOR_STYLE_HELP,
)
@click.option(
    "--heterogeneous-strategy",
    default=None,
    help=_HETEROGENEOUS_STRATEGY_HELP,
)
@click.option(
    "--call-style",
    default=None,
    help=_CALL_STYLE_HELP,
)
@click.option(
    "--numeric-style",
    default=None,
    help=_NUMERIC_STYLE_HELP,
)
@click.option(
    "--language-version",
    default=None,
    help=_LANGUAGE_VERSION_HELP,
)
@click.option(
    "--annotation-evaluation",
    default=None,
    help=_ANNOTATION_EVALUATION_HELP,
)
@click.option(
    "--union-format",
    default=None,
    help=_UNION_FORMAT_HELP,
)
@click.option(
    "--qualified-import",
    "qualified_imports",
    type=click.Tuple(types=[str, str]),
    metavar="MODULE ALIAS",
    multiple=True,
    help="Add a qualified PureScript import. Repeat for more imports.",
)
@click.option(
    "--program-name",
    help="Program identifier for complete COBOL output.",
)
@click.option(
    "--null-constructor-name",
    help="Constructor name for Elm null values.",
)
@click.option(
    "--module-name",
    default=None,
    help=(
        "Module/namespace name for languages whose wrap-in-file form"
        " introduces a named scope (e.g. C, C++, D, Erlang, Fortran, F#,"
        " Java, Objective-C, Occam, PureScript, SystemVerilog)."
    ),
)
@click.option(
    "--default-dict-key-type",
    default=None,
    help="Default type for dict keys (language-specific, free-form string).",
)
@click.option(
    "--default-dict-value-type",
    default=None,
    help=(
        "Default type for dict values (language-specific, free-form string)."
    ),
)
@click.option(
    "--default-sequence-element-type",
    default=None,
    help=(
        "Default type for sequence elements"
        " (language-specific, free-form string)."
    ),
)
@click.option(
    "--default-set-element-type",
    default=None,
    help=(
        "Default type for set elements (language-specific, free-form string)."
    ),
)
@click.option(
    "--default-ordered-map-value-type",
    default=None,
    help=(
        "Default type for ordered map values"
        " (language-specific, free-form string)."
    ),
)
@click.option(
    "--record-struct-name-prefix",
    default=None,
    help=(
        "Name prefix for the structs/records generated under"
        " --heterogeneous-strategy record (language-specific, free-form"
        " string). Names must be valid PascalCase identifiers for the"
        " target language."
    ),
)
@click.option(
    "--heterogeneous-value-variant-name",
    default=None,
    help=(
        "Name for a generated heterogeneous-value carrier"
        " (language-specific, free-form string)."
    ),
)
@click.option(
    "--multiline-raw-string-delimiter-base",
    default=None,
    help=(
        "Fallback delimiter base for C++ multiline raw strings"
        " (language-specific, free-form string)."
    ),
)
@click.option(
    "--include-preamble/--no-include-preamble",
    default=False,
    help="Include language preamble (e.g. package declarations, imports).",
)
@click.option(
    "--mode",
    default="literal",
    type=click.Choice(choices=("literal", "call"), case_sensitive=False),
    help="Output mode: 'literal' for data literals,"
    " 'call' for function calls.",
)
@click.option(
    "--call-function",
    default=None,
    help="Function name for call mode (e.g. 'create_user').",
)
@click.option(
    "--call-params",
    default=None,
    help="Comma-separated parameter names for call mode.",
)
@click.option(
    "--input-root-key",
    default=None,
    help="In call mode, select rows from this key in the input mapping.",
)
@click.option(
    "--collection-layout",
    default="compact",
    show_default=True,
    type=click.Choice(
        choices=[member.name.lower() for member in CollectionLayout],
        case_sensitive=False,
    ),
    help="Layout of collections, including collections inside call arguments.",
)
@click.option(
    "--per-element/--no-per-element",
    default=True,
    help="In call mode, each top-level list element becomes a separate call.",
)
@click.option(
    "--ref-case",
    default=None,
    type=click.Choice(choices=sorted(_REF_CASE_MAP), case_sensitive=False),
    help=(
        "Identifier case for ``$ref`` markers in input data. When set, "
        'objects of the form ``{"$ref": "name"}`` are emitted as '
        "bare identifiers re-cased to the chosen convention instead of "
        "as nested dicts."
    ),
)
@click.option(
    "--ref-key",
    default="$ref",
    show_default=True,
    callback=_validate_ref_key,
    help=(
        "Marker key used to identify variable-reference mappings in the "
        "input data. A single-key dict whose key equals --ref-key and whose "
        "value is a string is treated as a ref marker."
    ),
)
def main(
    *,
    language: str,
    input_format: str,
    input_root_key: str | None,
    collection_layout: str,
    pre_indent_level: int,
    indent: str,
    include_delimiters: bool,
    variable_name: str | None,
    new_variable: bool,
    modifiers: tuple[str, ...],
    wrap_in_file: bool,
    sequence_format: str | None,
    set_format: str | None,
    date_format: str | None,
    datetime_format: str | None,
    bytes_format: str | None,
    comment_format: str | None,
    variable_type_hints: str | None,
    declaration_style: str | None,
    dict_entry_style: str | None,
    dict_format: str | None,
    float_format: str | None,
    integer_format: str | None,
    numeric_literal_suffix: str | None,
    numeric_separator: str | None,
    string_format: str | None,
    trailing_comma: str | None,
    empty_dict_key: str | None,
    statement_terminator_style: str | None,
    heterogeneous_strategy: str | None,
    call_style: str | None,
    numeric_style: str | None,
    language_version: str | None,
    annotation_evaluation: str | None,
    union_format: str | None,
    module_name: str | None,
    program_name: str | None,
    qualified_imports: tuple[tuple[str, str], ...],
    null_constructor_name: str | None,
    default_dict_key_type: str | None,
    default_dict_value_type: str | None,
    default_sequence_element_type: str | None,
    default_set_element_type: str | None,
    default_ordered_map_value_type: str | None,
    record_struct_name_prefix: str | None,
    heterogeneous_value_variant_name: str | None,
    multiline_raw_string_delimiter_base: str | None,
    include_preamble: bool,
    input_file: Path | None,
    mode: str,
    call_function: str | None,
    call_params: str | None,
    per_element: bool,
    ref_case: str | None,
    ref_key: str,
) -> None:
    """Convert data structures to native language literal syntax."""
    if input_file is None:
        input_string = sys.stdin.read()
        source_description = "stdin"
    else:
        input_string = input_file.read_text(encoding="utf-8")
        source_description = str(object=input_file)
    # Windows editors and some HTTP clients prefix a BOM. Every parser here
    # reads text that is already decoded, so the mark is data to them and
    # only ever a parse error.
    input_string = input_string.removeprefix("\ufeff")
    if input_string.strip() == "":
        # JSON already refused empty input. YAML produced None and TOML an
        # empty dict, so the same empty input gave three different answers.
        raise click.UsageError(
            message=f"No input data on {source_description}.",
        )
    lang_cls = _LANGUAGE_MAP[language]

    lang_kwargs: dict[str, str | enum.Enum | tuple[tuple[str, str], ...]] = {}
    cli_language_options = {
        "sequence_format": sequence_format,
        "set_format": set_format,
        "date_format": date_format,
        "datetime_format": datetime_format,
        "bytes_format": bytes_format,
        "comment_format": comment_format,
        "variable_type_hints": variable_type_hints,
        "declaration_style": declaration_style,
        "dict_entry_style": dict_entry_style,
        "dict_format": dict_format,
        "float_format": float_format,
        "integer_format": integer_format,
        "numeric_literal_suffix": numeric_literal_suffix,
        "numeric_separator": numeric_separator,
        "string_format": string_format,
        "trailing_comma": trailing_comma,
        "empty_dict_key": empty_dict_key,
        "statement_terminator_style": statement_terminator_style,
        "heterogeneous_strategy": heterogeneous_strategy,
        "call_style": call_style,
        "numeric_style": numeric_style,
        "language_version": language_version,
        "annotation_evaluation": annotation_evaluation,
        "union_format": union_format,
    }
    for option_name, value in cli_language_options.items():
        if value is not None:
            if not _language_accepts_param(
                lang_cls=lang_cls,
                name=option_name,
            ):
                lang_name = lang_cls.__name__.lower()
                raise click.UsageError(
                    message=(
                        f"--{option_name.replace('_', '-')} is not "
                        f"supported for language '{lang_name}'."
                    ),
                )
            lang_kwargs[option_name] = _resolve_language_option(
                lang_cls=lang_cls,
                option_name=option_name,
                value=value,
            )

    cli_string_options = {
        "default_dict_key_type": default_dict_key_type,
        "default_dict_value_type": default_dict_value_type,
        "default_sequence_element_type": default_sequence_element_type,
        "default_set_element_type": default_set_element_type,
        "default_ordered_map_value_type": default_ordered_map_value_type,
        "module_name": module_name,
        "program_name": program_name,
        "null_constructor_name": null_constructor_name,
        "record_struct_name_prefix": record_struct_name_prefix,
        "heterogeneous_value_variant_name": heterogeneous_value_variant_name,
        "multiline_raw_string_delimiter_base": (
            multiline_raw_string_delimiter_base
        ),
    }
    for option_name, value in cli_string_options.items():
        if value is not None:
            if option_name not in _STRING_OPTIONS or not (
                _language_accepts_param(lang_cls=lang_cls, name=option_name)
            ):
                lang_name = lang_cls.__name__.lower()
                raise click.UsageError(
                    message=(
                        f"--{option_name.replace('_', '-')} is not "
                        f"supported for language '{lang_name}'."
                    ),
                )
            lang_kwargs[option_name] = value

    if len(qualified_imports) > 0:
        if "qualified_imports" not in lang_cls.__dataclass_fields__:
            raise click.UsageError(
                message=(
                    "--qualified-import is not supported for "
                    f"language '{language}'."
                ),
            )
        lang_kwargs["qualified_imports"] = qualified_imports

    try:
        lang_instance = lang_cls(indent=indent, **lang_kwargs)
    # Every exception the library raises derives from
    # ``LiteralizerError``. Matching the base class keeps clean error
    # output correct as the library grows: a hand-maintained tuple let
    # any exception missing from it escape as a Python traceback.
    except (literalizer.exceptions.LiteralizerError, ValueError) as exc:
        raise click.ClickException(message=str(object=exc)) from exc

    variable_form: VariableForm | None = None
    if variable_name is not None:
        if new_variable:
            resolved_modifiers = _resolve_modifiers(
                lang_cls=lang_cls,
                values=modifiers,
            )
            variable_form = NewVariable(
                name=variable_name,
                modifiers=resolved_modifiers,
            )
        else:
            if len(modifiers) > 0:
                raise click.UsageError(
                    message=(
                        "--modifier cannot be used with --no-new-variable."
                    ),
                )
            variable_form = ExistingVariable(name=variable_name)
    elif len(modifiers) > 0:
        raise click.UsageError(
            message="--modifier requires --variable-name.",
        )
    elif _given_on_command_line(name="new_variable") and not new_variable:
        raise click.UsageError(
            message="--no-new-variable requires --variable-name.",
        )

    resolved_ref_case = (
        _REF_CASE_MAP[ref_case.lower()] if ref_case is not None else None
    )

    _reject_options_ignored_by_mode(mode=mode)

    if mode == "call":
        if call_function is None:
            raise click.UsageError(
                message="--call-function is required in call mode.",
            )
        if call_params is None:
            raise click.UsageError(
                message="--call-params is required in call mode.",
            )
        parsed_params = tuple(
            p.strip() for p in call_params.split(sep=",") if p.strip() != ""
        )
        if len(parsed_params) == 0:
            # Falling through leaves the arity check to report "Expected 0
            # parameters but got N values", which describes the consequence
            # rather than the mistake.
            raise click.UsageError(
                message="--call-params must name at least one parameter.",
            )
        result = literalize_call_input(
            input_string=input_string,
            language=lang_instance,
            input_format=_INPUT_FORMAT_MAP[input_format],
            collection_layout=CollectionLayout[collection_layout.upper()],
            input_root_key=input_root_key,
            target_function=call_function,
            parameter_names=parsed_params,
            per_element=per_element,
            wrap_in_file=wrap_in_file,
            ref_case=resolved_ref_case,
            ref_key=ref_key,
            variable_form=variable_form,
        )
    else:
        result = literalize_input(
            input_string=input_string,
            language=lang_instance,
            input_format=_INPUT_FORMAT_MAP[input_format],
            collection_layout=CollectionLayout[collection_layout.upper()],
            pre_indent_level=pre_indent_level,
            include_delimiters=include_delimiters,
            variable_form=variable_form,
            wrap_in_file=wrap_in_file,
            ref_case=resolved_ref_case,
            ref_key=ref_key,
        )
    if include_preamble:
        if len(result.preamble) == 0:
            click.echo(
                message=(
                    "Warning: --include-preamble was given but this output "
                    "has no preamble."
                ),
                err=True,
            )
        for preamble_line in result.preamble:
            click.echo(message=preamble_line)
    click.echo(message=result.code)
