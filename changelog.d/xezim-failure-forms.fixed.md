- The `xezim` flow now fails a run with a `[xezim][fatal]` line, a failed checkpoint save or
  restore, or an unknown option in `xezim_flags`. Its C and C++ build cache stays in the run
  directory.
