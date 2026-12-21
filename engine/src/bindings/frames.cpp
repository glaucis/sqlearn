/// @file
/// The forms of a hand-over: the matrix numpy owns; and for the frames one
/// query whose columns are named by place, run by duckdb-python to its end, its
/// rows made a frame by DuckDB's converters, and each library's own calls to
/// make text categories.
#include "bindings/frames.hpp"

#include "bindings/guard.hpp"
#include "core/error.hpp"
#include "feed/feed.hpp"
#include "query/query.hpp"
#include "select/select.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/string_type.hpp" // IWYU pragma: keep
#include "duckdb/main/connection.hpp"

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>

#include <cstddef>
#include <cstdint>
#include <format>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Return UTF-8 as a Python str, every byte kept, a NUL included.
nb::str text(std::string_view utf8) {
    return nb::str(utf8.data(), utf8.size());
}

/// Name a feature's column in the query by its place.
std::string at_place(std::size_t place) {
    return std::format("x{}", place);
}

/// Raise a list of categories no hand-over gave as sqlearn's bug.
/// @param what What is wrong with it.
[[noreturn]] void refuse_categories(const std::string &what) {
    throw core::Error(std::format("the hand-over was given categories it cannot use: {}", what),
                      "each text feature's categories are a list of different texts, as the "
                      "hand-over of the training rows gave it, or a value's code would change",
                      core::report_line());
}

/// Return a text feature's whole list: the values known first, then the
/// others, sorted by code point, as Python sorts str.
/// @param categories The lists known.
/// @param feature The feature.
/// @param values Its values in the frame, none missing, each at least once.
/// @return A list of its own, put into `categories` too.
nb::list ordered(nb::dict &categories, const Text &feature, nb::handle values) {
    const nb::str name = text(feature.name);
    nb::list order;
    if (categories.contains(name)) {
        order.extend(categories[name]);
    } else if (feature.declared) {
        for (const std::string &value : *feature.declared) {
            order.append(text(value));
        }
    }
    const nb::set known(order);
    nb::list added;
    for (const nb::handle value : nb::set(values)) {
        if (!known.contains(value)) {
            added.append(value);
        }
    }
    added.sort();
    order.extend(added);
    categories[name] = order;
    return order;
}

/// Turn a pandas frame's text features into categories, in place.
void pandas_categories(const nb::object &frame, const Texts &texts, nb::dict &categories) {
    const nb::module_ pandas = nb::module_::import_("pandas");
    for (const Text &feature : texts) {
        const nb::str name = text(feature.name);
        const nb::object values = frame.attr("__getitem__")(name);
        const nb::object found = values.attr("dropna")().attr("unique")().attr("tolist")();
        // The dtype said, or an empty list's would differ from a full one's.
        const nb::object order =
            pandas.attr("Index")(ordered(categories, feature, found), nb::arg("dtype") = "str");
        // An ENUM's are categories already, which Categorical's constructor
        // deprecates giving a list that lacks one. DuckDB marks them ordered:
        // a library would read them as numbers (LightGBM does), and the other
        // forms, and text that is no ENUM, have no such mark.
        const nb::object encoded =
            feature.declared
                ? values.attr("cat").attr("set_categories")(order, nb::arg("ordered") = false)
                : pandas.attr("Categorical")(values, nb::arg("categories") = order);
        frame.attr("__setitem__")(name, encoded);
    }
}

/// Turn a Polars frame's text features into categories.
/// @return The frame with them.
nb::object polars_categories(const nb::object &frame, const Texts &texts, nb::dict &categories) {
    const nb::module_ polars = nb::module_::import_("polars");
    nb::list columns;
    for (const Text &feature : texts) {
        const nb::object values = frame.attr("get_column")(text(feature.name));
        const nb::object found = values.attr("drop_nulls")().attr("unique")().attr("to_list")();
        // An Enum's codes are its list's order, kept through to_arrow and
        // to_pandas; a Categorical's are the process's.
        columns.append(
            values.attr("cast")(polars.attr("Enum")(ordered(categories, feature, found))));
    }
    return frame.attr("with_columns")(columns);
}

/// Turn an Arrow table's text features into categories, chunk by chunk, so no
/// column is put together, whose text may be too long for one array.
/// @return The table with them.
nb::object arrow_categories(nb::object table, const Texts &texts, nb::dict &categories) {
    const nb::module_ arrow = nb::module_::import_("pyarrow");
    const nb::module_ compute = nb::module_::import_("pyarrow.compute");
    const nb::object string = arrow.attr("string")();
    const nb::object code = arrow.attr("int32")();
    const nb::object type = arrow.attr("dictionary")(code, string);
    for (const Text &feature : texts) {
        const nb::str name = text(feature.name);
        nb::list chunks;
        nb::list found;
        for (const nb::handle given : table.attr("column")(name).attr("chunks")) {
            // An ENUM's chunks are encoded already; other text comes in the
            // string type the user's settings ask for.
            nb::object chunk = nb::borrow(given);
            if (!feature.declared) {
                chunk = compute.attr("cast")(chunk, arrow.attr("large_string")())
                            .attr("dictionary_encode")();
            }
            const nb::object used =
                compute.attr("unique")(chunk.attr("indices").attr("drop_null")());
            found.extend(chunk.attr("dictionary").attr("take")(used).attr("to_pylist")());
            chunks.append(chunk);
        }
        const nb::object order =
            arrow.attr("array")(ordered(categories, feature, found), nb::arg("type") = string);
        const nb::object made = arrow.attr("DictionaryArray").attr("from_arrays");
        nb::list encoded;
        for (const nb::handle chunk : chunks) {
            const nb::object places =
                compute.attr("index_in")(chunk.attr("dictionary"), nb::arg("value_set") = order);
            encoded.append(made(places.attr("take")(chunk.attr("indices")), order));
        }
        if (encoded.size() == 0) {
            // No rows: the list is handed over all the same.
            encoded.append(made(arrow.attr("array")(nb::list(), nb::arg("type") = code), order));
        }
        table =
            table.attr("set_column")(table.attr("schema").attr("get_field_index")(name), name,
                                     arrow.attr("chunked_array")(encoded, nb::arg("type") = type));
    }
    return table;
}

} // namespace

std::optional<Text> text_of(const std::string &name, const duckdb::LogicalType &type) {
    if (!select::is_text(duckdb::StringUtil::Lower(duckdb::LogicalTypeIdToString(type.id())))) {
        return std::nullopt;
    }
    Text feature{.name = name, .declared = std::nullopt};
    if (type.id() == duckdb::LogicalTypeId::ENUM) {
        auto &declared = feature.declared.emplace();
        const std::size_t size = duckdb::EnumType::GetSize(type);
        declared.reserve(size);
        for (std::size_t at = 0; at < size; ++at) {
            declared.push_back(duckdb::EnumType::GetString(type, at).GetString());
        }
    }
    return feature;
}

nb::dict known_categories(nb::handle categories) {
    nb::dict known;
    if (categories.is_none()) {
        return known;
    }
    if (!nb::isinstance<nb::dict>(categories)) {
        refuse_categories(std::format("a {} is no dict", type_kind(categories)));
    }
    for (const auto [name, list] : nb::borrow<nb::dict>(categories)) {
        const std::string shown = repr_text(name);
        if (!nb::isinstance<nb::str>(name)) {
            const std::string kind = type_kind(name);
            refuse_categories(
                std::format("the name {} is a{} {}, not a str", shown, article(kind), kind));
        }
        if (!nb::isinstance<nb::list>(list)) {
            refuse_categories(std::format("{} has a {}, not a list", shown, type_kind(list)));
        }
        nb::set seen;
        for (const nb::handle value : nb::borrow<nb::list>(list)) {
            if (!nb::isinstance<nb::str>(value)) {
                refuse_categories(
                    std::format("the list of {} holds a {}", shown, type_kind(value)));
            }
            if (seen.contains(value)) {
                refuse_categories(
                    std::format("the list of {} holds {} twice", shown, repr_text(value)));
            }
            seen.add(value);
        }
        known[name] = list;
    }
    return known;
}

nb::object as_categories(nb::object frame, std::string_view form, const Texts &texts,
                         nb::dict categories) {
    if (texts.empty()) {
        return frame;
    }
    if (form == "pandas") {
        pandas_categories(frame, texts, categories);
        return frame;
    }
    if (form == "polars") {
        return polars_categories(frame, texts, categories);
    }
    return arrow_categories(std::move(frame), texts, categories);
}

nb::object numpy_matrix(feed::Matrix matrix) {
    auto values = std::make_unique<std::vector<double>>(std::move(matrix.values));
    double *const data = values->data();
    const nb::capsule owner(values.get(), [](void *held) noexcept {
        const std::unique_ptr<std::vector<double>> dropped(
            static_cast<std::vector<double> *>(held));
    });
    // The capsule's now: until it was made, a failure freed it here.
    [[maybe_unused]] const auto *const handed = values.release();
    return nb::cast(nb::ndarray<nb::numpy, double, nb::ndim<2>, nb::c_contig>(
        data, {matrix.rows, matrix.columns}, owner));
}

FrameQuery frame_query(duckdb::Connection &con, std::string_view sql,
                       std::span<const std::string> columns, std::span<const std::string> target) {
    const query::Columns data(con, sql, std::string(feed::query_refused), query::memory_fixes);
    FrameQuery made;
    std::string items;
    const auto add = [&items](const std::string &item, std::string_view name) {
        items += items.empty() ? "" : ", ";
        items += std::format("{} AS {}", item, name);
    };
    for (const std::string &column : columns) {
        const std::string item = data.item(column);
        auto feature = text_of(column, data.type_of(column));
        // Plain text: the user's settings give an alias of VARCHAR, such as
        // JSON, an Arrow type of its own.
        add(feature && !feature->declared ? std::format("CAST({} AS VARCHAR)", item) : item,
            at_place(made.features.size()));
        made.features.push_back(column);
        if (feature) {
            made.texts.push_back(*std::move(feature));
        }
    }
    for (const std::string &column : target) {
        const std::string item = data.item(column);
        made.target = true;
        add(item, "y");
        // Counted by SQL for every form: pandas reads a NULL and a NaN alike,
        // and an Arrow union has no missing value to count.
        // As whole numbers: `arrow_lossless_conversion` makes a BOOLEAN a type
        // of Arrow's that neither it nor Polars sums. The smallest: both sum
        // them as BIGINT.
        add(std::format("CAST({} IS NULL AS TINYINT)", item), "missing");
    }
    if (items.empty()) {
        add("0", "nothing"); // so that the rows count
    }
    made.sql = std::format("SELECT {} FROM {}", items, data.from());
    return made;
}

nb::object frame_rows(const nb::object &con, const FrameQuery &query, std::string_view form,
                      std::span<const std::string_view> fixes) {
    const bool pandas = form == "pandas";
    try {
        // What `relation.df()` and `relation.to_arrow_table()` call, in two
        // parts: the rows here, and pandas' own code once no lock is held.
        nb::object rows =
            con.attr("_submit")(text(query.sql), nb::none(), pandas ? "rows" : "arrow");
        // The table's schema is read on the connection.
        return pandas ? rows : nb::object(rows.attr("arrow_table")());
    } catch (const nb::python_error &error) {
        refuse_duckdbs(error, fixes);
        throw;
    }
}

Framed frame_of(nb::object rows, const FrameQuery &query, std::string_view form,
                const std::string &named, const nb::dict &categories) {
    nb::list places;
    nb::list names;
    for (const std::string &feature : query.features) {
        places.append(text(at_place(places.size())));
        names.append(text(feature));
    }
    Framed made;
    std::uint64_t missing = 0;
    if (form == "pandas") {
        made.features = rows.attr("df")();
        rows.reset(); // its rows are copied: held no longer than that
        if (query.target) {
            missing = nb::cast<std::uint64_t>(
                nb::int_(made.features.attr("pop")("missing").attr("sum")()));
            made.target = made.features.attr("pop")("y").attr("rename")(text(named));
        } else if (query.features.empty()) {
            made.features.attr("pop")("nothing");
        }
        nb::setattr(made.features, "columns", names);
    } else if (form == "polars") {
        // As `relation.pl()` makes it.
        const nb::object frame =
            nb::module_::import_("polars").attr("from_arrow")(rows, nb::arg("rechunk") = false);
        if (query.target) {
            made.target = frame.attr("get_column")("y").attr("alias")(text(named));
            missing = nb::cast<std::uint64_t>(frame.attr("get_column")("missing").attr("sum")());
        }
        made.features = frame.attr("select")(places);
        nb::setattr(made.features, "columns", names);
    } else {
        if (query.target) {
            made.target = rows.attr("column")("y");
            const nb::object sum =
                nb::module_::import_("pyarrow.compute")
                    .attr("sum")(rows.attr("column")("missing"), nb::arg("min_count") = 0);
            missing = nb::cast<std::uint64_t>(sum.attr("as_py")());
        }
        made.features = rows.attr("select")(places).attr("rename_columns")(names);
    }
    feed::refuse_missing_target(missing, named);
    made.features = as_categories(std::move(made.features), form, query.texts, categories);
    return made;
}

void refuse_duckdbs(const nb::python_error &error, std::span<const std::string_view> fixes) {
    const nb::module_ duckdb_module = nb::module_::import_("duckdb");
    const auto is = [&](const char *name) { return error.matches(duckdb_module.attr(name)); };
    if (!is("Error") || is("InterruptException") || is("ResourceInUseException") ||
        is("ConnectionException")) {
        return;
    }
    std::string message = printable(nb::str(error.value()));
    // DuckDB writes the error's kind before its message, and `ErrorData`
    // writes it again.
    constexpr std::string_view mark = " Error: ";
    const std::size_t end = message.find(mark);
    auto type = duckdb::ExceptionType::INVALID;
    if (end != std::string::npos) {
        type = duckdb::Exception::StringToExceptionType(message.substr(0, end));
    }
    if (type != duckdb::ExceptionType::INVALID) {
        message.erase(0, end + mark.size());
    }
    // Whose failure it is, by the error's class alone.
    if (is("OutOfMemoryException")) {
        type = duckdb::ExceptionType::OUT_OF_MEMORY;
    } else if (is("InternalException")) {
        type = duckdb::ExceptionType::INTERNAL;
    }
    query::refuse(duckdb::ErrorData(type, message), std::string(feed::read_failed), fixes);
}

} // namespace sq::bindings
