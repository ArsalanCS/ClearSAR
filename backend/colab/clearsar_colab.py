"""
ClearSAR — Colab/Kaggle GPU server.

Runs the full ClearSAR API (app/main.py) on a free Colab GPU: SAR->optical translation,
Qwen2.5-VL scene descriptions, the database (jobs, descriptions, users, datasets,
evaluation runs) and the admin endpoints. Point the frontend's VITE_API_URL at the
tunnel URL. See colab/README.md.

Colab defaults (override with os.environ before importing this module):
  INFERENCE_MODE=local, DESCRIBE_MODE=vlm, CORS_ORIGINS=*,
  STORAGE_DIR=/content/clearsar_storage,
  DATABASE_URL=sqlite:////content/clearsar_storage/clearsar.db
    (set a PostgreSQL URL, e.g. AWS RDS / Neon / Supabase, to keep data after the
     Colab session ends)
  ADMIN_EMAIL / ADMIN_PASSWORD   admin account seeded on first start
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_storage = os.environ.setdefault("STORAGE_DIR", "/content/clearsar_storage")
os.environ.setdefault("INFERENCE_MODE", "local")
os.environ.setdefault("DESCRIBE_MODE", "vlm")
os.environ.setdefault("CORS_ORIGINS", "*")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_storage}/clearsar.db")

from app.main import app  # noqa: E402,F401  (uvicorn "colab.clearsar_colab:app")

# The model loads on the first translation; run README Cell 4 to warm it up.
