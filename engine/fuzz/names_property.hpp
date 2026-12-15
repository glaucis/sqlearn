/// @file
/// The property the naming rule (the names group) keeps for every input, one
/// place for the fuzz target (libFuzzer's inputs) and the replay (the kept
/// corpus). The input is read as a few texts, each a length byte and then
/// that many bytes (any bytes, valid UTF-8 or not; the bytes run out into
/// empty texts): the outputs to plan as a column and a label each, the
/// names already taken, and a text to lowercase. lower() must answer, give
/// the same answer on its own answer, and, for a text of ASCII alone,
/// the ASCII lowercase. name_columns() must answer one name per
/// planned output, each beginning with its column and label as asked, no two
/// equal under lower(), none equal to a taken name under lower(). Only
/// sqlearn's own UserError and Error may be thrown, never a PreconditionError
/// (its bug signal); nothing may crash or make a sanitizer fire.
#pragma once

#include "core/error.hpp"
#include "names/names.hpp"

#include <cstddef>
#include <cstdint>
#include <exception>
#include <span>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <vector>

namespace sq::fuzz {

namespace names_detail {

/// The most outputs and taken names one input plans: the numbering of a
/// clash is quadratic, and a clash is found among a few.
inline constexpr std::size_t most_names = 12;

/// The input's bytes, read forward; past the end every read is 0.
class Reader {
public:
    /// @param input The bytes.
    explicit Reader(std::span<const std::uint8_t> input) : input_(input) {}

    /// @return The next byte, or 0 once the bytes have run out.
    std::uint8_t byte() {
        if (at_ >= input_.size()) {
            return 0;
        }
        return input_[at_++];
    }

    /// @return The next text: a length byte, then that many bytes (fewer when
    ///         they run out).
    std::string text() {
        const std::size_t size = byte();
        std::string out;
        out.reserve(size);
        for (std::size_t i = 0; i < size && at_ < input_.size(); ++i) {
            out.push_back(static_cast<char>(byte()));
        }
        return out;
    }

private:
    std::span<const std::uint8_t> input_;
    std::size_t at_ = 0;
};

/// Whether `text` holds no byte past ASCII, the texts the ASCII property
/// speaks of.
inline bool all_ascii(std::string_view text) {
    for (const char c : text) {
        if (static_cast<unsigned char>(c) >= 0x80U) {
            return false;
        }
    }
    return true;
}

/// Whether lower() answers a text the way the property asks.
inline bool lower_holds(const std::string &text) {
    const std::string once = sq::names::lower(text);
    if (sq::names::lower(once) != once) {
        return false;
    }
    if (all_ascii(text)) {
        constexpr char case_gap = 'a' - 'A';
        std::string expected = text;
        for (char &c : expected) {
            if (c >= 'A' && c <= 'Z') {
                c = static_cast<char>(c + case_gap);
            }
        }
        return once == expected;
    }
    return true;
}

/// Whether name_columns() answers an input the way the property asks.
inline bool names_hold(Reader &reader) {
    std::vector<sq::names::Planned> planned;
    std::vector<std::string> taken;
    const std::size_t planned_count = reader.byte() % (most_names + 1);
    const std::size_t taken_count = reader.byte() % (most_names + 1);
    for (std::size_t i = 0; i < planned_count; ++i) {
        std::string column = reader.text();
        std::string label = reader.text();
        planned.push_back({.column = std::move(column), .label = std::move(label)});
    }
    for (std::size_t i = 0; i < taken_count; ++i) {
        taken.push_back(reader.text());
    }
    const std::string extra = reader.text();
    if (!lower_holds(extra)) {
        return false;
    }
    for (const auto &[column, label] : planned) {
        if (!lower_holds(column) || !lower_holds(label)) {
            return false;
        }
    }
    const std::vector<std::string> names = sq::names::name_columns(planned, taken);
    if (names.size() != planned.size()) {
        return false;
    }
    std::unordered_set<std::string> seen;
    for (const std::string &name : taken) {
        seen.insert(sq::names::lower(name));
    }
    for (std::size_t i = 0; i < names.size(); ++i) {
        std::string wanted = planned[i].column;
        if (!planned[i].label.empty()) {
            wanted += '_';
            wanted += planned[i].label;
        }
        if (!names[i].starts_with(wanted)) {
            return false;
        }
        if (!seen.insert(sq::names::lower(names[i])).second) {
            return false;
        }
    }
    return true;
}

} // namespace names_detail

/// Whether the property holds for an input.
/// @param input The input's bytes.
/// @return False when a call breaks it.
inline bool names_hold(std::span<const std::uint8_t> input) {
    try {
        names_detail::Reader reader{input};
        return names_detail::names_hold(reader);
    } catch (const sq::core::PreconditionError &) {
        return false;
    } catch (const sq::core::Error &) {
        return true;
    } catch (const sq::core::UserError &) {
        return true;
    } catch (const std::exception &) {
        return false;
    }
}

} // namespace sq::fuzz
