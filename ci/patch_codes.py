#!/usr/bin/env python3
"""Change one code in a SWAT+ codes.bsn file.

Usage: patch_codes.py CODES_BSN COLUMN FROM=TO

Replaces the value of COLUMN (found by name in the header line) when it
equals FROM, keeping the file's column layout. Prints what was changed,
or nothing if the value was not FROM.
"""
import re
import sys

path, column, mapping = sys.argv[1:4]
old, new = mapping.split("=")
lines = open(path).read().splitlines(keepends=True)
names = lines[1].split()
if column not in names:
    sys.exit(0)
k = names.index(column)
# value line: tokens with their positions, so the layout is kept
tokens = list(re.finditer(r"\S+", lines[2]))
if len(tokens) <= k or tokens[k].group() != old:
    sys.exit(0)
t = tokens[k]
value = new.rjust(len(old)) if len(new) <= len(old) else new
lines[2] = lines[2][:t.start()] + value + lines[2][t.end():]
open(path, "w").write("".join(lines))
print(f"codes.bsn {column} {old} -> {new}")
