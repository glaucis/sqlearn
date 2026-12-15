#include "group/group.hpp"

#include "core/error.hpp"

#include <format>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::group {

Reading columns_arg(const ColumnsGiven &given, bool allow_dict) {
    if (given.count == 0) {
        return Reading::cols_keyword;
    }
    if (given.has_cols) {
        throw core::UserError(
            std::format("got the columns {} and also cols={}.", given.names(), given.cols()),
            "they say the same thing twice.",
            "give the columns one way, either by name or as cols=.");
    }
    if (given.count > 1) {
        return Reading::positionals;
    }
    if (given.only == Shape::dict) {
        if (!allow_dict) {
            throw core::UserError(
                std::format("got a dict {}, which this method does not take.", given.only_repr()),
                "only methods with a setting per column read a dict.",
                "give column names, a list of names or cols=.");
        }
        return Reading::the_positional;
    }
    return given.only == Shape::sequence ? Reading::its_items : Reading::the_positional;
}

void refuse_positionals(const std::vector<Positional> &positionals, std::string_view call,
                        std::string_view setting) {
    for (const Positional &positional : positionals) {
        if (positional.kind == Kind::accepted) {
            continue;
        }
        const std::string shown = positional.repr();
        throw core::UserError(
            std::format("{} got {} as a positional.", call, shown),
            "a positional is a column name, one list of names or a column selector, so a "
            "setting there is not a setting.",
            std::format("give a setting by name, as {}={}, and each column by its name.", setting,
                        positional.kind == Kind::number ? shown : std::string("...")));
    }
}

void refuse_setting_beside_dict(std::string_view call, std::string_view setting, const Repr &dict,
                                const Repr &value, bool given) {
    if (!given) {
        return;
    }
    throw core::UserError(
        std::format("{} got the dict {} and {}={}.", call, dict(), setting, value()),
        std::format("the dict gives each column its {}.", setting),
        std::format("leave {}= out, or put the {} in the dict.", setting, setting));
}

std::optional<std::vector<std::string>> column_names(const NamesGiven &cols) {
    if (cols.is == NamesGiven::Is::other) {
        return std::nullopt;
    }
    std::vector<std::string> names;
    names.reserve(cols.items.size());
    for (const auto &item : cols.items) {
        if (!item) {
            return std::nullopt;
        }
        names.push_back(*item);
    }
    return names;
}

std::string call_repr(std::string_view path, const std::vector<std::string> &args,
                      const std::vector<std::pair<std::string, std::string>> &kwargs) {
    std::string parts;
    bool first = true;
    for (const std::string &arg : args) {
        parts += std::exchange(first, false) ? "" : ", ";
        parts += arg;
    }
    for (const auto &[name, value] : kwargs) {
        parts += std::exchange(first, false) ? "" : ", ";
        parts += std::format("{}={}", name, value);
    }
    return std::format("{}({})", path, parts);
}

} // namespace sq::group
