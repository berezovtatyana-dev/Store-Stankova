from decimal import Decimal
from rest_framework import serializers

from apps.catalog.models import Dish, MealSet
from apps.catalog.serializers import DishSerializer, MealSetSerializer

from .models import Cart, CartItem, Order, OrderItem

class CartItemSerializer(serializers.ModelSerializer):
    #Позиция корзины

    dish = DishSerializer(read_only=True)
    dish_id = serializers.PrimaryKeyRelatedField(
        queryset=Dish.objects.filter(is_active=True),
        source='dish',
        write_only=True,
        required=False,
        allow_null=True,
    )
    meal_set = MealSetSerializer(read_only=True)
    meal_set_id = serializers.PrimaryKeyRelatedField(
        queryset=MealSet.objects.filter(is_active=True).exclude(set_type='custom'),
        source='meal_set',
        write_only=True,
        required=False,
        allow_null=True,
    )
    unit_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = CartItem
        fields = (
            'id',
            'dish', 'dish_id',
            'meal_set', 'meal_set_id',
            'quantity',
            'composition_snapshot',
            'unit_price', 'line_total',
            'added_at',
        )
        read_only_fields = ('id', 'added_at')
        extra_kwargs = {
            'quantity': {'min_value': 1},
        }
    
    def validate(self, attrs):
        dish = attrs.get('dish')
        meal_set = attrs.get('meal_set')

        if self.instance:
            dish = dish or self.instance.dish
            meal_set = meal_set or self.instance.meal_set

        if bool(dish) == bool(meal_set):
            raise serializers.ValidationError(
                "Укажите ровно одно: блюдо(dish_id) или комплект(meal_set_id)"
            )
        # Для комплекта обязателен конкретный состав комплекта на момент добавления в корзину (набор блюд и количество)
        snapshot = attrs.get('composition_snapshot')
        if self.instance is not None and snapshot is None:
            snapshot = self.instance.composition_snapshot

        if meal_set and not snapshot:
            raise serializers.ValidationError(
                {"composition_snapshot": "Для комплекта обязателен снапшот состава"}
            )
        # Для блюда снапшот не нужен
        if dish and snapshot:
            raise serializers.ValidationError(
                {"composition_snapshot": "Для блюда снапшот не указывается"}
            )

        return attrs

class CartSerializer(serializers.ModelSerializer):
    # Корзина целиком
    items = CartItemSerializer(many=True, read_only=True)
    total_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    total_items = serializers.SerializerMethodField()

    class Meta:
        model = Cart
        fields = ('id', 'items', 'total_price', 'total_items', 'created_at', 'updated_at')
        read_only_fields = ('id', 'created_at', 'updated_at')

    def get_total_items(self, obj: Cart) -> int:
        return obj.items.count()

class OrderItemSerializer(serializers.ModelSerializer):
    # Позиция заказа

    line_total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = OrderItem
        fields = (
            'id', 'dish', 'meal_set',
            'name_at_order', 'price_at_order',
            'quantity', 'composition_snapshot', 'line_total',
        )
        read_only_fields = fields


class OrderSerializer(serializers.ModelSerializer):
    #Заказ для чтения (GET /orders/, GET /orders/{id}/, ответы POST).

    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = (
            'id', 'status', 'delivery_slot', 'delivery_address',
            'total_price', 'reserved_until', 'items',
            'created_at', 'updated_at',
        )
        read_only_fields = fields


class OrderCreateSerializer(serializers.Serializer):
    # Вход для POST /orders/ 

    delivery_slot_id = serializers.IntegerField(min_value=1)
    delivery_address = serializers.CharField(max_length=300)