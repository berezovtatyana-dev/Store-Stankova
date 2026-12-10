from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from apps.delivery.models import Batch
from .models import Category, Dish, MealSet, MealSetItem


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ('id', 'name', 'slug', 'description', 'is_active')
        read_on_field = ('id',)

class DishSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.object.filter(is_active=True),
        source='category',
        write_only=True,
    )
    class Meta:
         model = Dish
         fields = (
            'id', 'name', 'slug', 'description',
            'category', 'category_id',
            'kind', 'sale_unit', 'pack_size',
            'price', 'calories', 'weight_grams',
            'is_active', 'created_at', 'updated_at',
         )
         read_on_field = ('id', 'created_at', 'updated_at')

class MealSetItemSerializer(serializers.ModelSerializer):
    dish = DishSerializer(read_only=True)
    dish_id = serializers.PrimaryKeyRelatedField(
        queryset=Dish.object.filter(is_active=True),
        source='dish',
        write_only=True,
    )

    class Meta:
        model = MealSetItem
        fields = ('id', 'dish', 'dish_id', 'quantity', 'day_number')
        read_only_fields = ('id',)

class MealSetSerializer(serializers.ModelSerializer):
    items = MealSetItemSerializer(many=True, read_only=True)

    class Meta:
        model = MealSet
        fields = (
            'id', 'name', 'slug', 'set_type',
            'duration_days', 'servings_per_day',
            'cached_price', 'cached_calories',
            'is_active', 'items', 'created_at', 'updated_at',
        )
        read_on_field = ('id', 'cached_price', 'cached_calories', 'created_at', 'updated_at')

class MealSetItemInputSerializer(serializers.Serializer):
    dish_id = serializers.PrimaryKeyRelatedField(
        queryset=Dish.objects.filter(is_active=True),
        source='dish',
    )
    quantity = serializers.IntegerField(min_value=1)
    day_number = serializers.IntegerField(min_value=1, required=False, allow_null=True)

class CustomMealSetSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    slug = serializers.SlugField(max_length=200)
    set_type = serializers.ChoiceField(choices=MealSet.SetType.choices)
    duration_days = serializers.IntegerField(min_value=1, default=1)
    servings_per_day = serializers.IntegerField(min_value=1, default=1)
    items = MealSetItemInputSerializer(many=True, allow_empty=False)

    budget = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True,
    )
    max_calories = serializers.IntegerField(min_value=1, required=False, allow_null=True)

    def validate(self, attrs):
        items = attrs['items']
        set_type = attrs['set_type']
        duration_days = attrs['duration_days']

        #проверяем срок годности
        if set_type == MealSet.SetType.WEEK:
            for item in items:
                dish = item['dish']
                if dish.kind == Dish.Kind.READY:
                    min_empiry = (
                        Batch.objects
                        .filter(dish=dish, is_archived=False, quantity__gt=0)
                        .order_by('expires_at')
                        .values_list('expires_at', flat=True)
                        .first()
                    )
                    if min_empiry and min_empiry < timezone.now() + timedelta(days=duration_days):
                        raise serializers.ValidationError(f'Блюдо "{dish.name}" (готовое) имеет срок годности 'f'меньше срока комплекта ({duration_days} дн.)')
        
        if attrs.get('budget') is not None:
            total = sum(
                item['dish'].price * item['quantity'] for item in items
            ) * attrs['servings_per_day']
            if total > attrs['budget']:
                raise serializers.ValidationError(f'Стоимость комплекта {total}₽ превышает бюджет {attrs['budget']}₽')
        
        if attrs.get('max_calories') is not None:
            total_cal = sum(item['dish'].calories * item['quantity'] for item in items) * attrs['servings_per_day']
            if total_cal > attrs['max_calories']:
                raise serializers.ValidationError(f'Калорийность {total_cal} ккал превышает норму {attrs['max_calories']} ккал')
        return attrs

    @transaction.atomic
    def create(self, validate_data):
        items_data = validate_data.pop('items')
        validate_data.pop('budget', None)
        validate_data.pop('max_calories', None)
        meal_set = MealSet.objects.create(**validate_data)
        for item in items_data:
            MealSetItem.objects.create(meal_set=meal_set, **item)
        meal_set.refresh_from_db()
        return meal_set

    def to_representation(self, instance):
        return MealSetSerializer(instance).items_data
                    

