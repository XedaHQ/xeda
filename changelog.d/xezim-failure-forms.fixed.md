- The `xezim` flow now fails a run with a `[xezim][fatal]` line or a failed checkpoint save or
  restore (`Error: cannot save|restart from` is an error event, subject to `fail_severity`). It
  always rejects a run when `xezim_flags` holds an option that `xezim` does not know, also with
  cocotb. Its C and C++ build cache stays in the run directory.
