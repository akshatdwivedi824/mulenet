"""Shared paths and loaders for the MuleNet pipeline."""
import os

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RAW = os.path.join(ROOT, "data", "raw")
PROCESSED = os.path.join(ROOT, "data", "processed")
WINDOW_START = pd.Timestamp("2026-11-01")
DAY = 86_400


def load_raw():
    acc = pd.read_csv(os.path.join(RAW, "accounts.csv"), dtype={"ring_id": str}, keep_default_na=False)
    dev = pd.read_csv(os.path.join(RAW, "devices.csv"))
    tx = pd.read_csv(os.path.join(RAW, "transactions.csv"),
                     dtype={"ring_id": str, "typology": str}, keep_default_na=False)
    tx["ts"] = pd.to_datetime(tx["ts"])
    tx["t"] = (tx["ts"] - WINDOW_START).dt.total_seconds().astype(np.int64)   # seconds since window start
    return acc, dev, tx
