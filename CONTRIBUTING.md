# Contributing to Trusty Track

Contributions are welcome, from bug reports and timer test reports to documentation fixes and code changes.

## Ways to Help

- **Test a hardware timer.** If you own an electronic finish-line timer, run the built-in timer check and send in the report. See the [Hardware Timer guide](https://trusty-track.com/docs/hardware-timer/#testing-your-timer-and-telling-us).
- **Report a bug or suggest a feature.** Open an issue on [GitHub Issues](https://github.com/dknowles2/trusty-track/issues).
- **Improve the docs or code.** Open a pull request against `main`.

## Local Setup

See the [Development Guide](https://trusty-track.com/docs/development/) for full setup instructions, architecture notes, and troubleshooting.

In short, you need Python 3.11+, Node.js 22+, and [uv](https://docs.astral.sh/uv/):

```bash
uv sync
cd frontend && npm ci
```

## Before Opening a Pull Request

Run the checks for the areas you changed:

```bash
# Backend
uv run ruff check .
uv run ruff format --check .
uv run mypy backend
uv run pytest

# Frontend (from frontend/)
npm run lint
npm run typecheck
npm test -- --run
```

If you changed the GraphQL schema, regenerate the frontend types with `npm run codegen` in `frontend/`.

If your change affects user-visible behavior, update the relevant guide in `docs/` as well.

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).
