/// @file
/// sqlearn_gram(x1, ..., xp): a DuckDB aggregate whose state is a header
/// over the gram group's moments, which DuckDB's buffer allocator gives and
/// counts against memory_limit, as it does each update's block (one at a
/// time, given back at the update's end), and BLAS doing the products
/// (docs/specs/archived/native-engine-phase-2.md §4.2).
#include "gram_function.hpp"

#include "core/expects.hpp"
#include "gram/moments.hpp"
#include "raw/blas.hpp"
#include "raw/borrowed.hpp"
#include "raw/buffer.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/exception/binder_exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optional_ptr.hpp"
// Two headers include-what-you-use counts used and misc-include-cleaner does
// not: GetTypeId, which Values<double>() instantiates, and std::default_delete,
// in duckdb::unique_ptr.
#include "duckdb/common/allocator.hpp"
#include "duckdb/common/type_util.hpp" // IWYU pragma: keep
#include "duckdb/common/typedefs.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector/flat_vector.hpp"
#include "duckdb/common/vector/list_vector.hpp"
#include "duckdb/common/vector/struct_vector.hpp"
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/common/vector/vector_writer.hpp"
#include "duckdb/common/vector_operations/aggregate_executor.hpp"
#include "duckdb/function/aggregate_function.hpp"
#include "duckdb/function/aggregate_state.hpp"
#include "duckdb/function/function.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/extension/extension_loader.hpp"
#include "duckdb/planner/expression.hpp"
#include "duckdb/storage/arena_allocator.hpp"
#include "duckdb/storage/buffer_manager.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <format>
#include <functional>
#include <memory> // IWYU pragma: keep
#include <numeric>
#include <span>
#include <string>
#include <utility>

namespace sq::extension {

namespace {

/// Return the name of the function a shape belongs to.
/// @param shape The moments' shape.
/// @return sqlearn_gram_target with a target, else sqlearn_gram.
std::string_view name_of(gram::Shape shape) {
    return shape.target ? "sqlearn_gram_target" : "sqlearn_gram";
}

/// Return an argument as the user wrote it: its position, and with a target
/// the name the call gives it (y first, then x1, x2, ...).
/// @param shape The moments' shape.
/// @param position The argument's position, from 1.
/// @return "argument 2", or "argument 1 (y)", "argument 3 (x2)".
std::string argument_name(gram::Shape shape, std::size_t position) {
    if (!shape.target) {
        return std::format("argument {}", position);
    }
    return position == 1 ? std::string("argument 1 (y)")
                         : std::format("argument {} (x{})", position, position - 1);
}

/// Return a message in sqlearn's form: what failed, then its Why: and Fix:
/// lines (ADR 0046).
/// @param shape The moments' shape, which names the function.
/// @param what What failed, one sentence.
/// @param why Why it failed.
/// @param fix What the user can do about it.
/// @return The message.
std::string message(gram::Shape shape, std::string_view what, std::string_view why,
                    std::string_view fix) {
    return std::format("{}: {}\nWhy: {}\nFix: {}", name_of(shape), what, why, fix);
}

/// Run `body`, turning an error of sqlearn's own C++ (a precondition of its
/// engine false) into DuckDB's InternalException, so that it reaches the user
/// as DuckDB's error and never as a crash. DuckDB's own exceptions pass
/// through. Only a bug in sqlearn reaches it, never the user's input, which
/// is refused before with DuckDB's InvalidInputException or
/// BinderException: DuckDB 2.0.1 invalidates the whole database on any
/// INTERNAL error (client_context_execution.cpp:125), so every later query
/// on it fails until it is opened again.
/// @param function The function's name, which the message begins with.
/// @param body What to run.
template <class Body> void guarded(std::string_view function, Body &&body) {
    try {
        std::forward<Body>(body)();
    } catch (const core::Error &e) {
        throw duckdb::InternalException(
            std::format("{}: {}\nWhy: {}\nFix: {}", function, e.what(), e.why(), e.fix()));
    }
}

/// What a call of sqlearn_gram or sqlearn_gram_target is bound to: the
/// moments' shape, from the function and the number of its arguments.
struct GramBindData final : duckdb::FunctionData {
    /// Bind to `shape_p`.
    /// @param shape_p The columns, and whether a target follows them.
    explicit GramBindData(gram::Shape shape_p) : shape(shape_p) {}

    /// Return a copy.
    /// @return The same shape.
    [[nodiscard]] duckdb::unique_ptr<duckdb::FunctionData> Copy() const override {
        return duckdb::make_uniq<GramBindData>(shape);
    }

    /// Return whether `other` binds the same shape.
    /// @param other Another bind data of this function.
    /// @return Whether the shapes are equal.
    [[nodiscard]] bool Equals(const duckdb::FunctionData &other) const override {
        const auto &theirs = other.Cast<GramBindData>().shape;
        return theirs.columns == shape.columns && theirs.target == shape.target;
    }

    /// The moments' shape.
    gram::Shape shape;
};

/// Return the shape `bind_data`, a GramBindData, holds.
/// @param bind_data The call's bind data.
/// @return Its shape.
template <class Data> gram::Shape shape_of(duckdb::optional_ptr<Data> bind_data) {
    return bind_data->template Cast<GramBindData>().shape;
}

/// A state's memory in DuckDB's: a header alone, its moments allocated by
/// the aggregate's allocator, so DuckDB counts them against memory_limit.
using StateMemory = raw::StateMemory<duckdb::Allocator>;

/// Return the values a row holds: the columns, and the target.
/// @param shape The moments' shape.
/// @return columns (+ 1 with a target).
std::size_t values_per_row(gram::Shape shape) {
    return shape.columns + (shape.target ? 1 : 0);
}

/// Return the doubles of a state's own memory: the moments, then merge's
/// working memory (δ), a region of its own, so combine allocates nothing.
/// @param shape The moments' shape.
/// @return state_doubles + merge_doubles.
std::size_t own_doubles(gram::Shape shape) {
    return gram::state_doubles(shape) + gram::merge_doubles(shape);
}

/// Lend `state` its moments' memory, if it has none, from the aggregate's
/// arena: DuckDB's buffer allocator is under it in every aggregate and window
/// operator, so it is counted against memory_limit and refused past it with
/// DuckDB's own error, and the operator frees the arena with itself, on an
/// error too, so nothing outlives the query. Taken once a state, at its
/// first rows: an update's state lives as long as the arena it is updated
/// with.
/// @param state A state.
/// @param shape The moments' shape.
/// @param arena The aggregate's arena.
void lend_moments(const StateMemory &state, gram::Shape shape, duckdb::ArenaAllocator &arena) {
    if (state.storage() != nullptr) {
        return;
    }
    const auto doubles = own_doubles(shape);
    state.lend(arena.AllocateAligned(doubles * sizeof(double)), doubles);
}

/// Give `target`, a state of no rows that combine merges into, moments of
/// its own from the allocator under `arena`, counted as the arena is, freed
/// by gram_destroy. Not from the arena: combine is passed the source's arena
/// in DuckDB's window over whole partitions (WindowAggregateStates::Combine),
/// which may be freed before the target is finalised.
/// @param target A state with no moments' memory.
/// @param shape The moments' shape.
/// @param arena The arena combine was passed.
void give_moments(const StateMemory &target, gram::Shape shape, duckdb::ArenaAllocator &arena) {
    auto &owner = arena.GetUnderlyingAllocator();
    const auto doubles = own_doubles(shape);
    target.give(owner.AllocateData(doubles * sizeof(double)), doubles, owner);
}

/// One state of sqlearn_gram whose moments' memory is given: the moments
/// over it, and merge's working memory past them.
class GramState {
public:
    /// View the state at `memory`, whose moments' memory is given.
    /// @param memory A state gram_initialize started.
    /// @param shape The moments' shape.
    /// @throws sq::core::PreconditionError when it has no moments' memory.
    GramState(unsigned char *memory, gram::Shape shape)
        : shape_(shape), memory_(memory),
          moments_(shape, memory_.count(), memory_.doubles().first(gram::state_doubles(shape))) {}

    /// Return the moments, a view this state holds: it must not outlive the
    /// state (SQ_LIFETIMEBOUND).
    /// @return The view of the state's moments.
    [[nodiscard]] gram::Moments &moments() SQ_LIFETIMEBOUND { return moments_; }

    /// Return the moments, to read (SQ_LIFETIMEBOUND).
    /// @return The view of the state's moments.
    [[nodiscard]] const gram::Moments &moments() const SQ_LIFETIMEBOUND { return moments_; }

    /// Return merge's working memory: the region past the moments.
    /// @return merge_doubles doubles.
    [[nodiscard]] std::span<double> merge_scratch() const {
        return memory_.doubles().subspan(gram::state_doubles(shape_));
    }

private:
    gram::Shape shape_;
    StateMemory memory_;
    gram::Moments moments_;
};

/// The rows of one state in a slice of an update: where they start in the
/// slice's order, and how many.
struct Run {
    /// The state's memory.
    unsigned char *state;
    /// Its first row's place in the order.
    std::size_t first;
    /// Its rows.
    std::size_t rows;
};

/// Return `value`, a row's value of argument `argument`, refusing a NULL, a
/// NaN or an infinite one (ADR 0046: a dropped row would change the matrix
/// without a word).
/// @param value The value; meaningless when `valid` is false.
/// @param valid Whether the row holds a value.
/// @param shape The moments' shape.
/// @param argument The argument's position as the user wrote it, from 1.
/// @return The value, finite.
/// @throws duckdb::InvalidInputException for a NULL, NaN or infinite value.
double checked(double value, bool valid, gram::Shape shape, std::size_t argument) {
    const auto refuse = [shape, argument](std::string_view what) {
        return duckdb::InvalidInputException(
            message(shape, std::format("{} holds {}", argument_name(shape, argument), what),
                    "the moments are of every row's values, and a row left out would change them "
                    "without a word",
                    "filter the rows first (WHERE x IS NOT NULL AND isfinite(x)), or impute them"));
    };
    if (!valid) {
        throw refuse("a NULL");
    }
    if (std::isnan(value)) {
        throw refuse("a NaN");
    }
    if (std::isinf(value)) {
        throw refuse("an infinite value");
    }
    return value;
}

/// Group the slice's rows by state: `order`, the rows' indices, sorted by
/// their state's address (rows of one state in their own order), and the
/// runs of one state each.
/// @param state_of Each row's state.
/// @param start The slice's first row.
/// @param order Its rows, one place each, at most block_rows.
/// @param runs Room for as many runs as rows.
/// @return The runs used.
std::span<Run> group_rows(const duckdb::VectorIterator<duckdb::data_ptr_t> &state_of,
                          std::size_t start, std::span<std::uint32_t> order, std::span<Run> runs) {
    const auto state = [&state_of](std::uint32_t row) { return state_of.GetValueUnsafe(row); };
    std::iota(order.begin(), order.end(), static_cast<std::uint32_t>(start));
    const auto first = state(order.front());
    const bool one_state =
        std::ranges::all_of(order, [&](std::uint32_t row) { return state(row) == first; });
    if (!one_state) {
        std::ranges::sort(order, [&](std::uint32_t a, std::uint32_t b) {
            const auto sa = state(a);
            const auto sb = state(b);
            return sa != sb ? std::less<>{}(sa, sb) : a < b;
        });
    }
    std::size_t used = 0;
    std::size_t begin = 0;
    for (std::size_t i = 1; i <= order.size(); ++i) {
        if (i == order.size() ||
            state(order.subspan(i, 1).front()) != state(order.subspan(begin, 1).front())) {
            runs.subspan(used, 1).front() = Run{
                .state = state(order.subspan(begin, 1).front()), .first = begin, .rows = i - begin};
            ++used;
            begin = i;
        }
    }
    return runs.first(used);
}

/// Return a run's region of the slice's values: its rows of every column,
/// column-major, where the run's rows start in the order. The runs split
/// the slice's rows, so their regions split the slice's values.
/// @param values The slice's values, rows · columns.
/// @param run The run.
/// @param columns The columns.
/// @return run.rows · columns values.
std::span<double> run_values(std::span<double> values, const Run &run, std::size_t columns) {
    return values.subspan(run.first * columns, run.rows * columns);
}

/// Return the place of an argument among the values' columns: the columns
/// first, then the target, whichever order the user wrote them.
/// @param shape The moments' shape.
/// @param j The argument's place, from 0, as the user wrote it.
/// @return j, or with a target: the columns' j - 1, the target's last place.
std::size_t value_column(gram::Shape shape, std::size_t j) {
    if (!shape.target) {
        return j;
    }
    return j == 0 ? shape.columns : j - 1;
}

/// Copy the slice's rows of `column`, the argument at position j + 1, into
/// each run's region of the values, as its column value_column(j), checking
/// every value.
/// @param column The argument's vector, flat, constant or dictionary alike.
/// @param j The argument's place, from 0.
/// @param order The slice's rows, grouped by state.
/// @param runs The runs.
/// @param values The slice's values.
/// @param shape The moments' shape.
void copy_column(const duckdb::Vector &column, std::size_t j, std::span<const std::uint32_t> order,
                 std::span<const Run> runs, std::span<double> values, gram::Shape shape) {
    const auto columns = values_per_row(shape);
    const auto place = value_column(shape, j);
    const auto source = column.Values<double>();
    const duckdb::VectorValidityIterator validity(column);
    const bool can_be_null = validity.CanHaveNull();
    for (const auto &run : runs) {
        std::ranges::transform(order.subspan(run.first, run.rows),
                               run_values(values, run, columns).subspan(place * run.rows).begin(),
                               [&](std::uint32_t row) {
                                   return checked(source.GetValueUnsafe(row),
                                                  !can_be_null || validity.IsValid(row), shape,
                                                  j + 1);
                               });
    }
}

/// Add one slice of an update, at most block_rows rows, to its states. Its
/// values and add_block's scratch are one block, taken for the slice from
/// DuckDB's allocator and given back at its end (an exception's too): the
/// memory an update holds is one block, never more, whatever the rows or
/// states.
/// @param columns The arguments' vectors.
/// @param state_of Each row's state.
/// @param start The slice's first row.
/// @param rows The slice's rows.
/// @param shape The moments' shape.
/// @param arena The aggregate's arena.
void update_slice(std::span<const duckdb::Vector> columns,
                  const duckdb::VectorIterator<duckdb::data_ptr_t> &state_of, std::size_t start,
                  std::size_t rows, gram::Shape shape, duckdb::ArenaAllocator &arena) {
    std::array<std::uint32_t, gram::block_rows> order_memory{};
    std::array<Run, gram::block_rows> run_memory{};
    const auto order = std::span(order_memory).first(rows);
    const auto runs = group_rows(state_of, start, order, run_memory);
    const auto width = values_per_row(shape);
    const auto scratch_size = gram::scratch_doubles(shape);
    const auto doubles = (rows * width) + scratch_size;
    auto block = arena.GetUnderlyingAllocator().Allocate(doubles * sizeof(double));
    const auto memory = raw::borrow_doubles(block.get(), doubles);
    const auto values = memory.first(rows * width);
    const auto scratch = memory.subspan(rows * width);
    std::size_t j = 0;
    for (const auto &column : columns) {
        copy_column(column, j, order, runs, values, shape);
        ++j;
    }
    // Every value is checked before any state changes: a refused chunk
    // leaves the states as they were.
    for (const auto &run : runs) {
        lend_moments(StateMemory(run.state), shape, arena);
        GramState state(run.state, shape);
        state.moments().add_block(run_values(values, run, width), run.rows, scratch);
    }
}

/// Return `bytes` as an ArenaAllocator holds them when they pass its largest
/// chunk (16 MiB): a chunk of their own, its capacity doubled from a power
/// of two until they fit, so the next power of two (measured in Task 2: 128
/// MiB of moments at 4,096 columns hold 256 MiB). Less than that they may
/// share a chunk already there, so they count as themselves.
/// @param bytes An allocation's size.
/// @return The least the arena holds for it.
std::uint64_t arena_bytes(std::uint64_t bytes) {
    return bytes > duckdb::ArenaAllocator::ARENA_ALLOCATOR_MAX_CAPACITY ? std::bit_ceil(bytes)
                                                                        : bytes;
}

/// Return the least memory a call of `shape` that reads a row holds, in
/// bytes: a lower bound of what DuckDB counts against memory_limit, never an
/// estimate of the whole, so it never refuses a call that would run. One
/// thread's: its state's moments and δ (own_doubles) in the aggregate's
/// arena, rounded as arena_bytes rounds them, and its update's block
/// (update_slice), one row's values at the least beside add_block's scratch,
/// the block centred and its own cross-products (scratch_doubles), held
/// together while it updates. One thread, as bind knows neither the rows nor
/// how many threads will work (a table smaller than a row group scans on
/// one). Left out: a GROUP BY's states past one, the query's other
/// operators, the scan; the merged state, which combine allocates once the
/// blocks are given back (measured: 4,096 columns on one thread pass a
/// limit of 550 MB, under the 604 MB the state, the block and the merged
/// state would sum to); and the result, which DuckDB's vectors take from its
/// default allocator, not counted against the limit
/// (docs/specs/archived/native-engine-phase-2.md §4.1).
/// @param shape The moments' shape.
/// @return The bytes.
std::uint64_t least_bytes(gram::Shape shape) {
    constexpr std::uint64_t bytes_per_double = sizeof(double);
    const std::uint64_t own = own_doubles(shape) * bytes_per_double;
    const std::uint64_t block =
        (values_per_row(shape) + gram::scratch_doubles(shape)) * bytes_per_double;
    return arena_bytes(own) + block;
}

/// Return `bytes` for a message, in decimal megabytes or gigabytes to one
/// place, rounded up or down: a need is never shown smaller than it is, nor
/// a limit larger.
/// @param bytes A size.
/// @param up Whether to round up.
/// @return As "84.0 MB" or "13.4 GB".
std::string shown_bytes(std::uint64_t bytes, bool up) {
    constexpr std::uint64_t mega = 1'000'000;
    constexpr std::uint64_t giga = 1'000'000'000;
    constexpr std::uint64_t places = 10;
    const auto unit = bytes >= giga ? giga : mega;
    const auto tenth = unit / places;
    const auto tenths = up ? (bytes / tenth) + (bytes % tenth != 0 ? 1 : 0) : bytes / tenth;
    return std::format("{}.{} {}", tenths / places, tenths % places, unit == giga ? "GB" : "MB");
}

/// Refuse at bind, before a row is read, a call whose least memory
/// (least_bytes) passes DuckDB's memory_limit; a statement that only binds
/// (PREPARE, CREATE VIEW, EXPLAIN) alike. It changes nothing itself (ADR
/// 0046): the user chooses the limit or the columns. A lower bound: a call
/// it passes may still be refused by DuckDB at the limit, with DuckDB's own
/// error. An unlimited memory_limit is the largest count, which nothing
/// passes.
/// @param shape The moments' shape.
/// @param context The client's context: its memory_limit.
/// @throws duckdb::BinderException when the least passes the limit.
void require_memory(gram::Shape shape, duckdb::ClientContext &context) {
    const std::uint64_t limit = duckdb::BufferManager::GetBufferManager(context).GetMaxMemory();
    const auto need = least_bytes(shape);
    if (need <= limit) {
        return;
    }
    const auto columns =
        std::format("{} columns{}", shape.columns, shape.target ? " and a target" : "");
    const auto least = shown_bytes(need, true);
    throw duckdb::BinderException(message(
        shape, "the call cannot fit in memory_limit",
        std::format("{} need at least about {} on one thread, the least of any call that reads "
                    "a row; memory_limit is {}",
                    columns, least, shown_bytes(limit, false)),
        std::format("SET memory_limit to more than {} (the query needs more than this least: "
                    "its other operators, and more threads on more rows), or use fewer columns",
                    least)));
}

/// Refuse at bind a call that more threads would run than BLAS takes at
/// once (raw::max_calling_threads): DuckDB's `threads`, each of which may
/// update a state. It changes nothing itself (ADR 0046): the user sets the
/// threads.
/// @param shape The moments' shape.
/// @param context The client's context: its threads.
/// @throws duckdb::BinderException when threads passes the bound.
void require_threads(gram::Shape shape, duckdb::ClientContext &context) {
    const std::uint64_t threads = duckdb::DBConfig::GetConfig(context).options.maximum_threads;
    if (threads <= raw::max_calling_threads) {
        return;
    }
    throw duckdb::BinderException(message(
        shape, std::format("threads is {}, more than {}", threads, raw::max_calling_threads),
        std::format("each thread that runs it calls BLAS, whose library keeps a work buffer per "
                    "calling thread and takes at most {} at once",
                    raw::max_calling_threads),
        std::format("SET threads to {} or fewer", raw::max_calling_threads)));
}

/// Refuse a call that has no column.
/// @param shape The moments' shape.
/// @param count The call's arguments.
/// @throws duckdb::BinderException when there is no column.
void require_a_column(gram::Shape shape, std::size_t count) {
    if (shape.columns != 0) {
        return;
    }
    if (!shape.target) {
        throw duckdb::BinderException(
            message(shape, "no argument", "it sums the products of its arguments, one column each",
                    "pass the columns, as sqlearn_gram(a, b, c)"));
    }
    throw duckdb::BinderException(
        message(shape, count == 0 ? "no argument" : "no column",
                "it sums the products of the target with the columns, so it needs the target and "
                "at least one column",
                "pass the target, then the columns, as sqlearn_gram_target(y, a, b)"));
}

/// Refuse an argument that is not a number.
/// @param shape The moments' shape.
/// @param position The argument's position, from 1.
/// @param type Its type.
/// @throws duckdb::BinderException when it is not a number.
void require_a_number(gram::Shape shape, std::size_t position, const duckdb::LogicalType &type) {
    const auto id = type.id();
    const bool number = type.IsNumeric() || id == duckdb::LogicalTypeId::INTEGER_LITERAL ||
                        id == duckdb::LogicalTypeId::SQLNULL ||
                        id == duckdb::LogicalTypeId::UNKNOWN;
    if (number) {
        return;
    }
    throw duckdb::BinderException(message(
        shape,
        std::format("{} is {}, not a number", argument_name(shape, position), type.ToString()),
        "the moments are of numbers: each argument is a column, computed as DOUBLE",
        shape.target
            ? "pass numeric columns, or cast them, as sqlearn_gram_target(y::DOUBLE, "
              "a::DOUBLE)"
            : "pass numeric columns, or cast them, as sqlearn_gram(a::DOUBLE, b::DOUBLE)"));
}

/// The aggregate's bind: one argument per column, and with a target the
/// target first, at most max_columns columns, each argument a number,
/// computed as DOUBLE (DuckDB casts each at bind).
/// @param input The call's arguments and its bound function.
/// @param target Whether the first argument is a target: sqlearn_gram_target.
/// @return The bind data: the moments' shape.
/// @throws duckdb::BinderException for no column, too many, an argument
///         that is not a number, a call that cannot fit in memory_limit, or
///         more threads than BLAS takes at once.
duckdb::unique_ptr<duckdb::FunctionData> bind_shape(duckdb::BindAggregateFunctionInput &input,
                                                    bool target) {
    const auto &arguments = input.GetArguments();
    const auto count = arguments.size();
    const std::size_t p = count - (target && count > 0 ? 1 : 0);
    const gram::Shape shape{.columns = p, .target = target};
    require_a_column(shape, count);
    if (p > gram::max_columns) {
        throw duckdb::BinderException(message(
            shape,
            std::format("{} {}, more than {}", p, target ? "columns" : "arguments",
                        gram::max_columns),
            std::format("the state holds a p × p matrix of doubles for each thread, 128 MiB at "
                        "{} columns",
                        gram::max_columns),
            "pass fewer columns, or select features first"));
    }
    std::size_t position = 0;
    for (const auto &argument : arguments) {
        require_a_number(shape, ++position, argument->GetReturnType());
    }
    require_memory(shape, input.GetClientContext());
    require_threads(shape, input.GetClientContext());
    input.GetBoundFunction().GetArguments().assign(count, duckdb::LogicalType::DOUBLE);
    return duckdb::make_uniq<GramBindData>(shape);
}

/// sqlearn_gram's bind.
/// @param input The call's arguments and its bound function.
/// @return The bind data.
duckdb::unique_ptr<duckdb::FunctionData> gram_bind(duckdb::BindAggregateFunctionInput &input) {
    return bind_shape(input, false);
}

/// sqlearn_gram_target's bind.
/// @param input The call's arguments and its bound function.
/// @return The bind data.
duckdb::unique_ptr<duckdb::FunctionData>
gram_target_bind(duckdb::BindAggregateFunctionInput &input) {
    return bind_shape(input, true);
}

/// The state's size: its header alone. DuckDB allocates an ungrouped
/// aggregate's states on the heap, where memory_limit does not see them, so
/// the moments are allocated apart, by DuckDB's buffer allocator
/// (give_moments).
/// @param input Unused: the header is the same whatever the shape.
/// @return The bytes.
duckdb::idx_t gram_state_size(duckdb::AggregateStateInput &input) {
    (void)input;
    return StateMemory::bytes();
}

/// Start `count` states: no rows, no moments.
/// @param input The bind data, for the function's name: a fresh state is the
///              same whatever the shape.
/// @param states The states' memory.
/// @param count How many.
void gram_initialize(duckdb::AggregateStateInput &input, duckdb::data_ptr_t *states,
                     duckdb::idx_t count) {
    guarded(name_of(shape_of(input.bind_data)), [&] {
        for (auto *state : raw::borrow(states, count)) {
            StateMemory::initialize(state);
        }
    });
}

/// Add `count` rows of the arguments to their states, block_rows at a time.
/// @param inputs The arguments' vectors, DOUBLE.
/// @param aggr The bind data and the aggregate's arena.
/// @param input_count How many arguments.
/// @param states Each row's state.
/// @param count The rows.
void gram_update(duckdb::Vector *inputs, duckdb::AggregateInputData &aggr,
                 duckdb::idx_t input_count, duckdb::Vector &states, duckdb::idx_t count) {
    guarded(name_of(shape_of(aggr.bind_data)), [&] {
        // Accelerate keeps the setting per thread (OpenBLAS is built
        // without threads), and DuckDB's threads are the only parallelism
        // (ADR 0063): cheap enough for every call.
        raw::single_threaded_blas();
        const auto shape = shape_of(aggr.bind_data);
        const auto columns = raw::borrow(static_cast<const duckdb::Vector *>(inputs), input_count);
        SQ_EXPECTS(columns.size() == values_per_row(shape));
        const auto state_of = states.Values<duckdb::data_ptr_t>();
        const std::size_t rows = count;
        for (std::size_t start = 0; start < rows; start += gram::block_rows) {
            update_slice(columns, state_of, start, std::min(gram::block_rows, rows - start), shape,
                         aggr.allocator);
        }
    });
}

/// Merge each source state into its target, by Chan's formula, a target of
/// no rows first given moments of its own (give_moments). Never by taking
/// the source's moments: an update's are its arena's, which need not outlive
/// the target.
/// @param source The states merged from; left as they were.
/// @param target The states merged into.
/// @param aggr The bind data and the arena combine is passed.
/// @param count How many pairs.
void gram_combine(duckdb::Vector &source, duckdb::Vector &target, duckdb::AggregateInputData &aggr,
                  duckdb::idx_t count) {
    guarded(name_of(shape_of(aggr.bind_data)), [&] {
        // Repeated combines come only from an exported state (combine_aggr),
        // which this function does not export.
        SQ_EXPECTS(!aggr.combine_multiplicities);
        raw::single_threaded_blas();
        const auto shape = shape_of(aggr.bind_data);
        const auto sources = source.Values<duckdb::data_ptr_t>();
        const auto targets = target.Values<duckdb::data_ptr_t>();
        for (std::size_t i = 0; i < count; ++i) {
            const StateMemory from(sources.GetValueUnsafe(i));
            const StateMemory into(targets.GetValueUnsafe(i));
            if (from.count() == 0) {
                continue;
            }
            if (into.storage() == nullptr) {
                give_moments(into, shape, aggr.allocator);
            }
            GramState merged(targets.GetValueUnsafe(i), shape);
            merged.moments().merge(GramState(sources.GetValueUnsafe(i), shape).moments(),
                                   merged.merge_scratch());
        }
    });
}

/// Give back each state's own moments (those combine gave), by the
/// allocator that gave them; an arena's go with their arena. DuckDB calls
/// this from its own destructors, so it never throws: a state DuckDB hands
/// it was started by gram_initialize, whose header the view checks.
/// @param states The states.
/// @param aggr Unused: each state names its own allocator.
/// @param count How many.
void gram_destroy(duckdb::Vector &states, duckdb::AggregateInputData &aggr,
                  duckdb::idx_t count) noexcept {
    (void)aggr;
    try {
        const auto state_of = states.Values<duckdb::data_ptr_t>();
        for (std::size_t i = 0; i < count; ++i) {
            const StateMemory state(state_of.GetValueUnsafe(i));
            if (state.owner() != nullptr) {
                state.owner()->FreeData(state.storage(), state.storage_bytes());
            }
            state.forget();
        }
    } catch (...) {
        // Nothing here throws but a broken precondition on DuckDB's own
        // pointers: a destructor may not throw, and a crash is not the user's
        // to see (ADR 0065), so the moments are left, as DuckDB leaves
        // a state it cannot destroy.
        return;
    }
}

/// Refuse a window whose frame moves. DuckDB computes one by a segment tree
/// or a frame state per chunk, each a state of p × p doubles, so its memory
/// would grow with the rows; this callback stands in the custom window's
/// place, which DuckDB takes for every such frame once an aggregate has one.
/// @throws duckdb::InvalidInputException always.
void gram_window(duckdb::AggregateInputData &aggr, const duckdb::WindowPartitionInput &,
                 duckdb::const_data_ptr_t, duckdb::data_ptr_t, const duckdb::SubFrames *,
                 duckdb::idx_t, duckdb::Vector &, duckdb::idx_t) {
    throw duckdb::InvalidInputException(message(
        shape_of(aggr.bind_data), "a window whose frame moves is not supported",
        "DuckDB would keep a state of p × p doubles for each frame or tree node, so its memory "
        "would grow with the rows",
        "aggregate by group instead (GROUP BY), or over whole partitions (OVER (PARTITION BY "
        "...) with no ORDER BY)"));
}

/// Refuse moments that are not finite: finite values whose products
/// overflow a double.
/// @param moments A state's moments, of at least one row.
/// @param shape Their shape.
/// @throws duckdb::InvalidInputException when a mean, an entry of xtx or a
///         term of the target is infinite or NaN.
void refuse_overflow(const gram::Moments &moments, gram::Shape shape) {
    const auto p = shape.columns;
    const auto target = shape.target;
    const auto finite = [](double v) { return std::isfinite(v); };
    bool ok = true;
    for (std::size_t i = 0; ok && i < p; ++i) {
        ok = finite(moments.mean(i));
    }
    if (target) {
        ok = ok && finite(moments.y_mean()) && finite(moments.yty());
        for (std::size_t i = 0; ok && i < p; ++i) {
            ok = finite(moments.xty(i));
        }
    }
    for (std::size_t j = 0; ok && j < p; ++j) {
        for (std::size_t i = 0; ok && i <= j; ++i) {
            ok = finite(moments.xtx(i, j));
        }
    }
    if (!ok) {
        throw duckdb::InvalidInputException(message(
            shape, "the sums overflow a double",
            "the values are finite, but their squares or products, summed, pass the largest "
            "double (about 1.8e308)",
            std::format("scale the columns first, as {}, and scale the result back",
                        target ? "sqlearn_gram_target(y / 1e150, x1 / 1e150, ...)"
                               : "sqlearn_gram(x1 / 1e150, ...)")));
    }
}

/// The writers of one finalize: each part's rows, and the lists' values
/// after what the result already holds, in the order they are written.
struct Parts {
    /// n, a row a state.
    duckdb::VectorWriter<std::int64_t> n;
    /// mean's lists, a row a state.
    duckdb::VectorWriter<duckdb::list_entry_t> mean;
    /// xtx's lists, a row a state.
    duckdb::VectorWriter<duckdb::list_entry_t> xtx;
    /// mean's values, p a state.
    duckdb::VectorWriter<double> means;
    /// xtx's rows, p a state.
    duckdb::VectorWriter<duckdb::list_entry_t> rows;
    /// xtx's values, p² a state.
    duckdb::VectorWriter<double> cells;
    /// Where the next state's means start.
    std::size_t mean_at;
    /// Where the next state's rows of xtx start.
    std::size_t row_at;
    /// Where the next row's values start.
    std::size_t cell_at;
};

/// Write NULL, the result of a state of no rows.
/// @param out The writers.
void write_null(Parts &out) {
    out.n.WriteNull(0);
    out.mean.WriteNull(duckdb::list_entry_t(out.mean_at, 0));
    out.xtx.WriteNull(duckdb::list_entry_t(out.row_at, 0));
}

/// Write one state's result.
/// @param out The writers.
/// @param moments The state's moments, of one row or more, finite.
/// @param p Their columns.
void write_state(Parts &out, const gram::Moments &moments, std::size_t p) {
    out.n.WriteValue(static_cast<std::int64_t>(moments.count()));
    out.mean.WriteValue(duckdb::list_entry_t(out.mean_at, p));
    out.xtx.WriteValue(duckdb::list_entry_t(out.row_at, p));
    for (std::size_t i = 0; i < p; ++i) {
        out.means.WriteValue(moments.mean(i));
    }
    // The whole matrix, both triangles: xtx(r, c) reads the upper one.
    for (std::size_t r = 0; r < p; ++r) {
        out.rows.WriteValue(duckdb::list_entry_t(out.cell_at, p));
        for (std::size_t c = 0; c < p; ++c) {
            out.cells.WriteValue(moments.xtx(r, c));
        }
        out.cell_at += p;
    }
    out.mean_at += p;
    out.row_at += p;
}

/// Return how many of the states hold rows, refusing any whose moments
/// overflowed, before anything is written.
/// @param state_of The states.
/// @param count How many.
/// @param shape The moments' shape.
/// @return The states of one row or more.
std::size_t filled_states(const duckdb::VectorIterator<duckdb::data_ptr_t> &state_of,
                          std::size_t count, gram::Shape shape) {
    std::size_t filled = 0;
    for (std::size_t i = 0; i < count; ++i) {
        if (StateMemory(state_of.GetValueUnsafe(i)).count() != 0) {
            refuse_overflow(GramState(state_of.GetValueUnsafe(i), shape).moments(), shape);
            ++filled;
        }
    }
    return filled;
}

/// Where the target's parts start in the result: after n, mean and xtx.
constexpr std::size_t first_target_part = 3;

/// Write the target's terms of the states' results: y_mean, xty and yty, or
/// NULL for a state of no rows.
/// @param state_of The states.
/// @param count How many.
/// @param shape The moments' shape, with a target.
/// @param result The STRUCT vector, whose first three parts are written.
/// @param offset Its first row written.
/// @param filled How many of the states hold rows.
void write_target(const duckdb::VectorIterator<duckdb::data_ptr_t> &state_of, std::size_t count,
                  gram::Shape shape, duckdb::Vector &result, std::size_t offset,
                  std::size_t filled) {
    const auto p = shape.columns;
    auto &parts = duckdb::StructVector::GetEntries(result);
    auto &y_mean = parts.at(first_target_part);
    auto &xty = parts.at(first_target_part + 1);
    auto &yty = parts.at(first_target_part + 2);
    const auto start = duckdb::ListVector::GetListSize(xty);
    duckdb::ListVector::Reserve(xty, start + (filled * p));
    {
        auto means = duckdb::FlatVector::Writer<double>(y_mean, count, offset);
        auto lists = duckdb::FlatVector::Writer<duckdb::list_entry_t>(xty, count, offset);
        auto cells = duckdb::FlatVector::Writer<double>(duckdb::ListVector::GetChildMutable(xty),
                                                        filled * p, start);
        auto squares = duckdb::FlatVector::Writer<double>(yty, count, offset);
        std::size_t at = start;
        for (std::size_t i = 0; i < count; ++i) {
            if (StateMemory(state_of.GetValueUnsafe(i)).count() == 0) {
                means.WriteNull(0.0);
                lists.WriteNull(duckdb::list_entry_t(at, 0));
                squares.WriteNull(0.0);
                continue;
            }
            // The state is named: its moments are a view it holds, which
            // would end with a temporary at the end of the line.
            const GramState state(state_of.GetValueUnsafe(i), shape);
            const auto &moments = state.moments();
            means.WriteValue(moments.y_mean());
            lists.WriteValue(duckdb::list_entry_t(at, p));
            for (std::size_t c = 0; c < p; ++c) {
                cells.WriteValue(moments.xty(c));
            }
            squares.WriteValue(moments.yty());
            at += p;
        }
    }
    duckdb::ListVector::SetListSize(xty, start + (filled * p));
}

/// Write the states' results into `result`, from `offset`: n, mean and xtx,
/// or NULL for a state of no rows.
/// @param state_of The states.
/// @param count How many.
/// @param shape The moments' shape.
/// @param result The STRUCT vector.
/// @param offset Its first row written.
void write_results(const duckdb::VectorIterator<duckdb::data_ptr_t> &state_of, std::size_t count,
                   gram::Shape shape, duckdb::Vector &result, std::size_t offset) {
    const auto p = shape.columns;
    const auto filled = filled_states(state_of, count, shape);
    auto &parts = duckdb::StructVector::GetEntries(result);
    auto &n = parts.at(0);
    auto &mean = parts.at(1);
    auto &xtx = parts.at(2);
    const auto mean_start = duckdb::ListVector::GetListSize(mean);
    const auto row_start = duckdb::ListVector::GetListSize(xtx);
    duckdb::ListVector::Reserve(mean, mean_start + (filled * p));
    duckdb::ListVector::Reserve(xtx, row_start + (filled * p));
    auto &rows = duckdb::ListVector::GetChildMutable(xtx);
    const auto cell_start = duckdb::ListVector::GetListSize(rows);
    duckdb::ListVector::Reserve(rows, cell_start + (filled * p * p));
    {
        Parts out{
            .n = duckdb::FlatVector::Writer<std::int64_t>(n, count, offset),
            .mean = duckdb::FlatVector::Writer<duckdb::list_entry_t>(mean, count, offset),
            .xtx = duckdb::FlatVector::Writer<duckdb::list_entry_t>(xtx, count, offset),
            .means = duckdb::FlatVector::Writer<double>(duckdb::ListVector::GetChildMutable(mean),
                                                        filled * p, mean_start),
            .rows = duckdb::FlatVector::Writer<duckdb::list_entry_t>(rows, filled * p, row_start),
            .cells = duckdb::FlatVector::Writer<double>(duckdb::ListVector::GetChildMutable(rows),
                                                        filled * p * p, cell_start),
            .mean_at = mean_start,
            .row_at = row_start,
            .cell_at = cell_start,
        };
        for (std::size_t i = 0; i < count; ++i) {
            if (StateMemory(state_of.GetValueUnsafe(i)).count() == 0) {
                write_null(out);
            } else {
                write_state(out, GramState(state_of.GetValueUnsafe(i), shape).moments(), p);
            }
        }
    }
    duckdb::ListVector::SetListSize(mean, mean_start + (filled * p));
    duckdb::ListVector::SetListSize(xtx, row_start + (filled * p));
    duckdb::ListVector::SetListSize(rows, cell_start + (filled * p * p));
    if (shape.target) {
        write_target(state_of, count, shape, result, offset, filled);
    }
    for (std::size_t i = 0; i < count; ++i) {
        if (StateMemory(state_of.GetValueUnsafe(i)).count() == 0) {
            duckdb::FlatVector::SetNull(result, offset + i, true);
        }
    }
}

/// Write the states' results, or NULL for a state of no rows: n, mean and
/// xtx (both triangles).
/// @param states The states.
/// @param data The bind data.
/// @param result The STRUCT vector written, from `offset`.
/// @param count How many states.
/// @param offset The first row of `result` written.
/// @throws duckdb::InvalidInputException when a state's sums overflowed.
void gram_finalize(duckdb::Vector &states, duckdb::AggregateFinalizeInputData &data,
                   duckdb::Vector &result, duckdb::idx_t count, duckdb::idx_t offset) {
    guarded(name_of(shape_of(data.bind_data)), [&] {
        write_results(states.Values<duckdb::data_ptr_t>(), count, shape_of(data.bind_data), result,
                      offset);
    });
}

/// The result's type: n, then mean and xtx as lists, and with a target
/// y_mean, xty and yty. LIST, not ARRAY: a vector of DOUBLE[p][p] allocates
/// its children for a whole vector (2,048 rows) when it is made, 2,048 · p²
/// doubles (655 MB at 200 columns, 275 GB at 4,096), though an ungrouped
/// aggregate gives one row.
/// @param target Whether the target's terms follow.
/// @return STRUCT(n BIGINT, mean DOUBLE[], xtx DOUBLE[][]), and with a target
///         y_mean DOUBLE, xty DOUBLE[], yty DOUBLE.
duckdb::LogicalType result_type(bool target) {
    const auto doubles = duckdb::LogicalType::LIST(duckdb::LogicalType::DOUBLE);
    duckdb::child_list_t<duckdb::LogicalType> parts;
    parts.emplace_back("n", duckdb::LogicalType::BIGINT);
    parts.emplace_back("mean", doubles);
    parts.emplace_back("xtx", duckdb::LogicalType::LIST(doubles));
    if (target) {
        parts.emplace_back("y_mean", duckdb::LogicalType::DOUBLE);
        parts.emplace_back("xty", doubles);
        parts.emplace_back("yty", duckdb::LogicalType::DOUBLE);
    }
    return duckdb::LogicalType::STRUCT(std::move(parts));
}

/// Build one of the two aggregates: they differ in name, result and bind.
/// @param name The function's name.
/// @param target Whether it takes a target first.
/// @param bind Its bind.
/// @return The function, to register.
duckdb::AggregateFunction make_function(const char *name, bool target,
                                        duckdb::bind_aggregate_function_t bind) {
    duckdb::AggregateFunction function(
        name, duckdb::vector<duckdb::LogicalType>{}, result_type(target), gram_state_size,
        gram_initialize, gram_update, gram_combine, gram_finalize,
        duckdb::FunctionNullHandling::SPECIAL_HANDLING, nullptr, bind);
    // Any type, so that a non-number is refused by the bind, with Why: and
    // Fix:, and not cast (text casts to DOUBLE implicitly).
    function.GetSignature().AddArgs(target ? "y" : "x", duckdb::LogicalType::ANY);
    // The destructor gives back the moments combine gave a target. With it
    // DuckDB makes no spill plan of exported states, and its naive window
    // frees the window's arena after each chunk.
    function.SetStateDestructorCallback(gram_destroy);
    // A window callback keeps DuckDB from building a segment tree, and
    // refuses a moving frame (gram_window).
    function.SetWindowBatchCallback(gram_window);
    function.SetFallible();
    function.SetOrderDependent(duckdb::AggregateOrderDependent::NOT_ORDER_DEPENDENT);
    return function;
}

} // namespace

void register_gram(duckdb::ExtensionLoader &loader) {
    loader.RegisterFunction(make_function("sqlearn_gram", false, gram_bind));
    loader.RegisterFunction(make_function("sqlearn_gram_target", true, gram_target_bind));
}

} // namespace sq::extension
