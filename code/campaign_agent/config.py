"""Runtime paths and settings. Secrets are read from the environment only."""
import os
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = CODE_DIR.parent


def dataset_dir() -> Path:
    """Locate the kickoff inputs: $DATASET_DIR, ./dataset, or ../dataset."""
    candidates = [os.environ.get("DATASET_DIR"), Path.cwd() / "dataset",
                  REPO_DIR / "dataset", CODE_DIR / "dataset"]
    for path in candidates:
        if path and (Path(path) / "marketing_requests.csv").exists():
            return Path(path)
    raise FileNotFoundError("Dataset not found. Set DATASET_DIR to the kickoff dataset folder.")


def load_dotenv() -> None:
    """Load KEY=VALUE lines from a local .env without overriding the environment."""
    for folder in (Path.cwd(), REPO_DIR, CODE_DIR):
        env = folder / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.removeprefix("export ").strip(),
                                          value.strip().strip("\"'"))
