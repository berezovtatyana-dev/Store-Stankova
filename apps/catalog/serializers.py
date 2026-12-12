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
        queryset=Category.objects.filter(is_active=True),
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
        queryset=Dish.objects.filter(is_active=True),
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
                        raise serializers.ValidationError(f"Блюдо '{dish.name}' (готовое) имеет срок годности "f"меньше срока комплекта ({duration_days} дн.)")
        
        if attrs.get('budget') is not None:
            total = sum(
                item['dish'].price * item['quantity'] for item in items
            ) * attrs['servings_per_day']
            if total > attrs['budget']:
                raise serializers.ValidationError(f"Стоимость комплекта {total}₽ превышает бюджет {attrs['budget']}₽")
        
        if attrs.get('max_calories') is not None:
            total_cal = sum(item['dish'].calories * item['quantity'] for item in items) * attrs['servings_per_day']
            if total_cal > attrs['max_calories']:
                raise serializers.ValidationError(f"Калорийность {total_cal} ккал превышает норму {attrs['max_calories']} ккал")
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        items_data = validated_data.pop('items')
        validated_data.pop('budget', None)
        validated_data.pop('max_calories', None)
        meal_set = MealSet.objects.create(**validated_data)
        for item in items_data:
            MealSetItem.objects.create(meal_set=meal_set, **item)
        meal_set.refresh_from_db()
        return meal_set

    def to_representation(self, instance):
        return MealSetSerializer(instance).items_data
                    
# Автоподбор рациона
class AutoBuildSerializer(serializers.Serializer):
    budget = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    target_calories = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    meals_count = serializers.IntegerField(min_value=1, max_value=10, default=3)
    # set_type = serializers.ChoiceField(choices=MealSet.SetType.choices, default=MealSet.SetType.DAY) - позже доработать: при WEEK подбирать 7 блюд

    def validate(self, attrs):
        if attrs.get('budget') is None and attrs.get('target_calories') is None:
            raise serializers.ValidationError('Укажите хотя бы одно ограничение: Сумма (budget) или Количество калорий (target_calories)')
        return attrs

    def build(self):
        budget = self.validated_data.get('budget')
        target_cal = self.validated_data.get('target_calories')
        meals_count = self.validated_data.get['meals_count']

        dishes = list(
            Dish.objects.filter(is_active=True).select_related('category').order_by('-calories')
        )
        if not dishes:
            raise serializers.ValidationError('Нет доступных блюд по вашему запросу')

        selected = []
        total_price = Decimal('0')
        total_cal = 0

        for dish in dishes:
            if len(selected) >= meals_count:
                break
            if budget is not None and total_price + dish.price > budget:
                continue
            if target_cal is not None and total_cal + dish.calories > target_cal:
                continue
            selected.append(dish)
            total_price += dish.price
            total_cal += dish.calories

        if len(selected) < meals_count:
            raise serializers.ValidationError(
                f'Не удалось подобрать {meals_count} блюд в заданных ограничениях. '
                f'Подобрано: {len(selected)}.'
            )
        return {
            'dishes': DishSerializer(selected, many=True).data,
            'total_price': str(total_price),
            'total_calories': total_cal,
            'meals_count': len(selected),
        }
