"""Where each dataset lives on disk."""

from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"


@dataclass(frozen=True)
class Dataset:
    """One dataset. Practice and port data never share a folder or a database."""

    name: str

    @property
    def folder(self) -> Path:
        return DATA_DIR / self.name

    @property
    def snapshot(self) -> Path:
        """The payment files and the record of where they came from."""
        return self.folder / "snapshot"

    @property
    def database(self) -> Path:
        return self.folder / "auditpulse.db"

    @property
    def item_list(self) -> Path:
        """The latest items to review, for a spreadsheet. Never committed."""
        return self.folder / "items.csv"


PRACTICE = Dataset("practice")  # fictional, committed to Git
PORT = Dataset("port")  # real payments, ignored by Git

DATASETS = {dataset.name: dataset for dataset in (PRACTICE, PORT)}
