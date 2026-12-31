# Installing from Source

This guide is for developers and advanced users who want to run Trusty Track by cloning the repository and building it locally.

> [!TIP]
> **Not a developer?** Use the [macOS App](install-mac.md) or [Windows App](install-windows.md) instead — they install with a normal double-click and need no terminal commands.

## Prerequisites

Before you begin, make sure you have the following installed on your system:

- **macOS, Linux, or Windows with Windows Subsystem for Linux (WSL)** (the shell scripts require a Unix-like shell)
- **Python 3.11 or higher**
- **Node.js 22 or higher**
- **Git**

## Installation Steps

1. **Clone the repository:**

   ```bash
   git clone https://github.com/dknowles2/trusty-track.git
   cd trusty-track
   ```

2. **Run the installation script:**
   This script creates a Python virtual environment, installs backend dependencies, and builds the React frontend.
   ```bash
   ./scripts/install.sh
   ```

## Running the Application

Once installed, start the application with a single command:

```bash
./scripts/serve.sh
```

The application is available at [https://localhost:8005](https://localhost:8005). `serve.sh` always runs over HTTPS with a self-signed certificate it generates on first run, so your browser will warn that the certificate isn't trusted — that's expected for a local install; accept it to continue.

> [!NOTE]
> Running from source uses port **8005**, unlike the packaged macOS, Windows, Docker, and Raspberry Pi installs, which use port **8000**.

## Stopping and Updating

- **Stop the server:** Press **Ctrl+C** in the terminal where `./scripts/serve.sh` is running.
- **Update to the latest code:** Stop the server, then run:

  ```bash
  git pull
  ./scripts/install.sh
  ```

## Configuration

You can customize where Trusty Track stores its data (database and uploads) using environment variables:

- `TRUSTYTRACK_DATA_DIR`: Set this to the directory where you want data stored. Default is `~/.trustytrack`.
- `TRUSTYTRACK_DB_URL`: (Optional) Provide a full SQLAlchemy database URL to override the default SQLite location.

Example:

```bash
TRUSTYTRACK_DATA_DIR=/opt/trusty-data ./scripts/serve.sh
```

## Health Check

You can verify that the server is running by visiting the health check endpoint:
[https://localhost:8005/health](https://localhost:8005/health)

## What's next?

- Follow the [Getting Started guide](../getting-started.md) to set up your first race.
- See the [Development guide](../development.md) if you plan to make changes or run the test suite.
