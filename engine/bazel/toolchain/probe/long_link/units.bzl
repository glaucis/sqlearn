"""sq_units: many small C++ sources of long names, for the long link probe
(BUILD.bazel)."""

def _impl(ctx):
    outputs = []
    for index in range(ctx.attr.count):
        name = "a_unit_with_a_long_name_so_that_the_link_line_is_long_{}".format(index)
        source = ctx.actions.declare_file(name + ".cpp")
        ctx.actions.write(source, "int {}() {{ return {}; }}\n".format(name, index))
        outputs.append(source)
    return [DefaultInfo(files = depset(outputs))]

sq_units = rule(
    implementation = _impl,
    attrs = {"count": attr.int(mandatory = True, doc = "How many sources.")},
    doc = "Write `count` C++ sources, one function each.",
)
