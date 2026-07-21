# MCS Web App

A simple web application built with [FastAPI](https://fastapi.tiangolo.com/) (Python), HTML, and CSS.

## Project Structure

```
├── app/
│   ├── main.py              # FastAPI application and routes
│   ├── templates/
│   │   └── index.html       # Jinja2 HTML templates
│   └── static/
│       └── css/
│           └── style.css    # Stylesheets
├── requirements.txt         # Python dependencies
├── .gitignore
└── readme.md
```

## Prerequisites

### Install Python

1. Go to [https://www.python.org/downloads/](https://www.python.org/downloads/) and download Python 3.9 or higher.
2. Run the installer. **On Windows, check "Add Python to PATH"** before clicking Install.
3. Verify the installation:
   ```bash
   python --version
   ```

### Install Visual Studio Code

1. Go to [https://code.visualstudio.com/](https://code.visualstudio.com/) and download VS Code for your OS.
2. Run the installer and follow the prompts.
3. After installing, open VS Code and install the **Python** extension:
   - Open the Extensions panel (`Ctrl+Shift+X`)
   - Search for `Python` (publisher: Microsoft) and click **Install**

## Setup

1. **Clone the repository**

   ```bash
   git clone <repository-url>
   cd <repository-folder>
   ```

2. **Create and activate a virtual environment**

   ```bash
   # Windows
   python -m venv venv
   venv\Scripts\activate

   # macOS / Linux
   python -m venv venv
   source venv/bin/activate
   ```

3. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

## Running the App

The easiest way is the helper script, which frees a stale port first and starts with
live-reload (prevents leftover servers from serving old code):

```powershell
.\run.ps1            # http://localhost:8000
.\run.ps1 -Port 8010 # use a different port
```

Or run uvicorn directly:

```bash
uvicorn app.main:app --reload
```

Then open [http://localhost:8000](http://localhost:8000) in your browser.

The `--reload` flag watches for file changes and automatically restarts the server during development.

## Stopping the App

Press `Ctrl+C` in the terminal.
