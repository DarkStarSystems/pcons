# SPDX-License-Identifier: MIT
"""Compiling one source to one object file with project.Object().

``project.Object(env, source)`` compiles a source with the compiler the
environment has for its suffix, and returns a Target whose output is the
object file. As any compiled target, it has usage requirements of its own,
and it can be a source of a program or library, or be installed.
"""

from pcons import Project

project = Project("object")
env = project.Environment(toolchain="c")

# An unnamed object goes in build/obj.object/. This one compiles with a
# define the program's own sources don't see.
greeting = project.Object(env, "src/greeting.c")
greeting.private.defines.append("LOUD")

# A named object goes in build/obj.<name>.object/, and the name works with
# get_target(), Default() and `pcons build answer`.
answer = project.Object(env, "src/answer.c", name="answer")
answers = project.StaticLibrary("answers", env, sources=[answer])

app = project.Program("app", env, sources=["src/main.c", greeting])
app.link(answers)

project.Alias("install", project.Install("lib", [greeting]))
