"""Pydantic response schemas exposed by the Django Ninja API."""

from __future__ import annotations

from ninja import Schema


class HealthResponse(Schema):
    ok: bool
    service: str


class CommonExercise(Schema):
    id: str
    datasetId: str | None
    name: str
    nameRu: str
    category: str
    equipment: str
    target: str
    muscleGroup: str
    secondaryMuscles: list[str]
    instructionStepsRu: list[str]
    instructionStepsEn: list[str]
    imagePath: str | None
    gifPath: str | None
    attribution: str | None
    createdAt: int
    updatedAt: int


class CommonFood(Schema):
    id: str
    name: str
    normalizedName: str
    defaultUnit: str
    calories: float | None
    protein: float | None
    fat: float | None
    carbs: float | None
    createdAt: int
    updatedAt: int


class CommonCatalogResponse(Schema):
    revision: str
    unchanged: bool
    exercises: list[CommonExercise]
    foods: list[CommonFood]
