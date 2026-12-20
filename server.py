from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI(title="Manav Market Terminal")
BASE_DIR = Path(__file__).parent


@app.get("/", response_class=HTMLResponse)
def serve_terminal():
    return (BASE_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok"}
