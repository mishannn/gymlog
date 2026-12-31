import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


def new_id() -> str:
    return str(uuid.uuid4())


class FoodUnit(models.TextChoices):
    G = "g", "g"
    ML = "ml", "ml"
    PCS = "pcs", "pcs"


class MealType(models.TextChoices):
    BREAKFAST = "breakfast", "breakfast"
    LUNCH = "lunch", "lunch"
    DINNER = "dinner", "dinner"
    SNACK = "snack", "snack"


class FoodItem(models.Model):
    id = models.CharField(primary_key=True, max_length=200, default=new_id, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="food_items",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=120)
    normalized_name = models.CharField(max_length=120)
    default_unit = models.CharField(max_length=8, choices=FoodUnit.choices, default=FoodUnit.G)
    calories = models.FloatField(null=True, blank=True)
    protein = models.FloatField(null=True, blank=True)
    fat = models.FloatField(null=True, blank=True)
    carbs = models.FloatField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()

    class Meta:
        db_table = "nutrition_food_items"
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "normalized_name"],
                name="nutrition_food_owner_normalized_uniq",
            ),
            models.UniqueConstraint(
                fields=["normalized_name"],
                condition=Q(owner__isnull=True),
                name="nutrition_food_common_normalized_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["owner", "is_active"], name="nutr_food_owner_active_idx"),
            models.Index(fields=["owner", "updated_at"], name="nutr_food_owner_upd_idx"),
        ]

    def __str__(self) -> str:
        return self.name


class Meal(models.Model):
    id = models.CharField(primary_key=True, max_length=200, default=new_id, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="meals",
    )
    date = models.CharField(max_length=10)
    time = models.CharField(max_length=5, null=True, blank=True)
    meal_type = models.CharField(max_length=16, choices=MealType.choices)
    note = models.TextField(null=True, blank=True)
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()
    deleted_at = models.BigIntegerField(null=True, blank=True)
    source = models.CharField(max_length=16, default="web")

    class Meta:
        db_table = "nutrition_meals"
        indexes = [
            models.Index(fields=["owner", "date"], name="nutr_meal_owner_date_idx"),
            models.Index(fields=["owner", "updated_at"], name="nutr_meal_owner_upd_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.date} {self.meal_type}"


class MealItem(models.Model):
    id = models.CharField(primary_key=True, max_length=200, default=new_id, editable=False)
    meal = models.ForeignKey(
        Meal,
        on_delete=models.CASCADE,
        related_name="items",
    )
    food = models.ForeignKey(
        FoodItem,
        on_delete=models.PROTECT,
        related_name="meal_items",
    )
    position = models.IntegerField()
    amount = models.FloatField()
    unit = models.CharField(max_length=8, choices=FoodUnit.choices)
    snapshot = models.JSONField(null=True, blank=True)
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()
    deleted_at = models.BigIntegerField(null=True, blank=True)

    class Meta:
        db_table = "nutrition_meal_items"
        constraints = [
            models.UniqueConstraint(
                fields=["meal", "food"],
                condition=Q(deleted_at__isnull=True),
                name="nutrition_meal_item_active_food_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["meal", "position"], name="nutr_item_meal_pos_idx"),
            models.Index(fields=["food"], name="nutr_item_food_idx"),
        ]

    @property
    def food_item_id(self) -> str:
        return self.food_id

    def __str__(self) -> str:
        return f"{self.meal_id}:{self.food_id}"
