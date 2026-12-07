- Defer loading flow, introspection, and physical-unit modules until a CLI command needs them,
  cutting CLI startup latency by roughly 4x for lightweight commands.
