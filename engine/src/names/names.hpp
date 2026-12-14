/// @file
/// The naming rule of the columns a step creates (ADR 0035), the one piece
/// of code every step names its outputs through, and the lowercase it
/// compares names by: Python 3.12's `str.lower()`, Unicode 15.0.0, as the
/// old Python compared them. The names are API, so the rule is the old one
/// to the letter; it numbers more than DuckDB, whose comparison of names
/// folds ASCII alone, needs (`Ö` beside `ö`), never fewer.
#pragma once

#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace sq::names {

/// One output a step plans to create: the column it comes from and its
/// label, the value or setting it stands for.
struct Planned {
    /// The column the output comes from.
    std::string column;
    /// Its label; the empty label names the output after its column alone.
    std::string label;
};

/// Name created columns from their labels, numbering names that clash.
///
/// Each output is named `<column>_<label>`, or `<column>` for the label
/// `""`. Names equal under lower(), including those in `taken`, are
/// numbered: the first in sorted order of label (byte order on UTF-8, which
/// is code-point order, as Python's) keeps its name, the others get `_2`,
/// `_3` in that order, skipping a number already in use. Equal labels keep
/// their planned order. A name in `taken` is never renamed.
/// @param planned The outputs, in output order.
/// @param taken The names of the columns passing through, which keep their
///     names.
/// @return The final name of each planned output, in the order given:
///     `name_columns({{"city", "oslo"}, {"city", "Oslo"}, {"city", "NULL"}},
///     {})` is `{"city_oslo_2", "city_Oslo", "city_NULL"}`.
[[nodiscard]] std::vector<std::string> name_columns(std::span<const Planned> planned,
                                                    std::span<const std::string> taken);

/// Return a text in lowercase, as Python 3.12's `str.lower()` gives it:
/// Unicode 15.0.0's full lowercase mappings (`İ` becomes `i` and a
/// combining dot above, two code points), capital sigma `Σ` becoming the
/// final `ς` where Unicode's Final_Sigma context holds (after a cased
/// letter, case-ignorable ones skipped, and not before one), `σ` elsewhere.
/// Total on any bytes: a byte that does not begin a well-formed UTF-8
/// sequence (cut short, overlong, a surrogate, past U+10FFFF) is passed
/// through unchanged, and it is neither cased nor case-ignorable for the
/// sigma's context.
/// @param utf8 The text, UTF-8.
/// @return Its lowercase, UTF-8 wherever the text was.
[[nodiscard]] std::string lower(std::string_view utf8);

} // namespace sq::names
