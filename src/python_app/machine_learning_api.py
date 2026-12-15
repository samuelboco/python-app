import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/machine-learning", tags=["Machine Learning"])

_model: tuple[np.ndarray, int] | None = None


class TrainingData(BaseModel):
    features: list[list[float]] = Field(min_length=2)
    targets: list[float] = Field(min_length=2)


class PredictionData(BaseModel):
    features: list[list[float]] = Field(min_length=1)


@router.post("/train")
def train_model(data: TrainingData) -> dict[str, object]:
    global _model

    feature_count = len(data.features[0])
    if feature_count == 0 or any(
        len(row) != feature_count for row in data.features
    ):
        raise HTTPException(
            status_code=422, detail="Features must be non-empty rows of equal length"
        )

    features = np.asarray(data.features, dtype=np.float64)
    targets = np.asarray(data.targets, dtype=np.float64)

    if features.shape[0] != targets.size:
        raise HTTPException(
            status_code=422, detail="Each feature row must have one target"
        )
    if not np.isfinite(features).all() or not np.isfinite(targets).all():
        raise HTTPException(status_code=422, detail="Training values must be finite")

    design = np.column_stack((np.ones(features.shape[0]), features))
    try:
        parameters = np.linalg.lstsq(design, targets, rcond=None)[0]
    except np.linalg.LinAlgError as error:
        raise HTTPException(
            status_code=422, detail="Could not fit a linear regression model"
        ) from error

    if not np.isfinite(parameters).all():
        raise HTTPException(status_code=422, detail="Model parameters are not finite")

    _model = (parameters, features.shape[1])
    return {
        "samples": int(features.shape[0]),
        "features": int(features.shape[1]),
        "intercept": float(parameters[0]),
        "coefficients": parameters[1:].tolist(),
    }


@router.post("/predict")
def predict(data: PredictionData) -> dict[str, list[float]]:
    if _model is None:
        raise HTTPException(status_code=409, detail="Train a model before predicting")

    parameters, feature_count = _model
    if any(len(row) != feature_count for row in data.features):
        raise HTTPException(
            status_code=422,
            detail=f"Each row must contain exactly {feature_count} features",
        )

    features = np.asarray(data.features, dtype=np.float64)
    if not np.isfinite(features).all():
        raise HTTPException(status_code=422, detail="Prediction values must be finite")

    predictions = parameters[0] + features @ parameters[1:]
    return {"predictions": predictions.tolist()}
