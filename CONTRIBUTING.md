# Contributing to lightthink

Thanks for helping out. Bug reports, ideas and pull requests are all welcome.

## Running the tests

```bash
python -m unittest discover -s tests
```

The tests run offline. No Hue bridge, network or Claude Code install is needed.

## Guidelines

- **Standard library only.** lightthink has no runtime dependencies; please keep it that
  way. The hooks must keep working on Python 3.9.
- **Keep keys out of commits.** Never commit `config.json`, key files or logs that hold a
  bridge's application key, IP address or bridge id. Use made-up values in tests and
  examples.
- Hooks must never print, block or raise into Claude Code; send errors to the log.
- Keep changes focused, add or update tests for behaviour changes, and note user-facing
  changes in `CHANGELOG.md`.
- Open an issue first for larger changes so we can agree on the approach.

By contributing, you agree that your contributions are licensed under the MIT License.
