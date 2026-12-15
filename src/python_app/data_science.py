import json
from typing import Annotated

import numpy as np
import pandas as pd
from fastapi import APIRouter, File, HTTPException, UploadFile

router = APIRouter(prefix="/data-science", tags=["Data Science"])


def read_csv(file: UploadFile) -> pd.DataFrame:
    try:
        return pd.read_csv(file.file)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as error:
        raise HTTPException(
            status_code=400,
            detail=f"Could not read uploaded file as CSV: {error}",
        ) from error


@router.post("/analyze")
def analyze_csv(
    file: Annotated[UploadFile, File(description="CSV file to analyze")],
) -> dict[str, object]:
    data = read_csv(file)
    numeric_data = data.select_dtypes(include="number")
    numeric_summary = numeric_data.describe() if not numeric_data.empty else None

    return {
        "rows": len(data),
        "columns": [str(column) for column in data.columns],
        "preview": json.loads(data.head().to_json(orient="records")),
        "numeric_summary": (
            json.loads(numeric_summary.to_json()) if numeric_summary is not None else {}
        ),
    }


@router.post("/numeric-stats")
def numeric_stats(
    file: Annotated[UploadFile, File(description="CSV file to analyze")],
) -> dict[str, object]:
    data = read_csv(file)
    numeric_data = data.select_dtypes(include="number")
    statistics: dict[str, dict[str, float | None]] = {}

    for column in numeric_data.columns:
        values = numeric_data[column].to_numpy(dtype=np.float64, na_value=np.nan)
        finite_values = values[np.isfinite(values)]
        if finite_values.size == 0:
            statistics[str(column)] = {
                "mean": None,
                "median": None,
                "std_dev": None,
                "min": None,
                "max": None,
            }
            continue

        statistics[str(column)] = {
            "mean": float(np.mean(finite_values)),
            "median": float(np.median(finite_values)),
            "std_dev": float(np.std(finite_values)),
            "min": float(np.min(finite_values)),
            "max": float(np.max(finite_values)),
        }

    return {"rows": len(data), "numeric_stats": statistics}


@router.post("/normalize")
def normalize_csv(
    file: Annotated[UploadFile, File(description="CSV file to normalize")],
) -> dict[str, object]:
    data = read_csv(file)
    normalized_data = data.copy()

    for column in normalized_data.select_dtypes(include="number").columns:
        values = normalized_data[column].to_numpy(
            dtype=np.float64, na_value=np.nan, copy=True
        )
        finite_mask = np.isfinite(values)
        if not finite_mask.any():
            continue

        minimum = np.min(values[finite_mask])
        maximum = np.max(values[finite_mask])
        if minimum == maximum:
            values[finite_mask] = 0.0
        else:
            values[finite_mask] = (values[finite_mask] - minimum) / (maximum - minimum)
        normalized_data[column] = values

    return {
        "rows": len(normalized_data),
        "columns": [str(column) for column in normalized_data.columns],
        "data": json.loads(normalized_data.to_json(orient="records")),
    }
