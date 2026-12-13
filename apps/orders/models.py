from decimal import Decimal

from django.db import models
from django.conf import settings
from django.core.validators import MinValueValidator
from django.utils import timezone

class Cart(models.Model):

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='carts',
        verbose_name='Пользователь',
        null=True,
        blank=True,
    )
    session_key = models.CharField(
        'Ключ сессии',
        max_length=40,
        null=True,
        blank=True,
        db_index=True,
    )
    created_at = models.DateTimeField('Создана', auto_now_add=True)
    updated_at = models.DateTimeField('Обновлена', auto_now=True)

    class Meta:
        verbose_name = 'Корзина'
        verbose_name_plural = 'Корзины'
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(user__isnull=False, session_key__isnull=True)
                    | models.Q(user__isnull=True, session_key__isnull=False)
                ),
                name='cart_owner_exactly_one',
            ),
        ]
        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['session_key']),
        ]

    def __str__(self) -> str:
        if self.user_id:
            return f'Корзина {self.user}'
        return f'Корзина (session {self.session_key})' 

    @property
    def total_price(self) -> Decimal:
        return sum((item.line_total for item in self.items.all()), Decimal("0"))

class CartItem(models.Model):
    cart = models.ForeignKey(
        Cart,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Корзина',
    )
    dish = models.ForeignKey(
        'catalog.Dish',
        on_delete=models.PROTECT,
        related_name='cart_items',
        verbose_name='Блюдо',
        null=True,
        blank=True,
    )
    meal_set = models.ForeignKey(
        'catalog.MealSet',
        on_delete=models.PROTECT,
        related_name='cart_items',
        verbose_name='Комплект',
        null=True,
        blank=True,
    )
    quantity = models.PositiveSmallIntegerField(
        'Количество',
        default=1,
        validators=[MinValueValidator(1)],
    )
    composition_snapshot = models.JSONField(
        'Состав комплекта',
        null=True,
        blank=True,
    )
    added_at = models.DateTimeField('Добавлена', auto_now_add=True)

    class Meta:
        verbose_name = 'Позиция корзины'
        verbose_name_plural = 'Позиции корзины'
        ordering = ('added_at',)
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(dish__isnull=False, meal_set__isnull=True) | models.Q(dish__isnull=True, meal_set__isnull=False)
                ),
                name='cartitem_exactly_one_product',
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name='cartitem_quantity_positive',
            ),
        ]

    @property
    def unit_price(self) -> Decimal:
        if self.dish_id:
            return self.dish.price
        return self.meal_set.cached_price or Decimal('0')

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity

# Статусы заказов
class Order(models.Model):

    class Status(models.TextChoices):
        CREATED = 'created', 'Создан'
        AWAITING_PICKING = 'awaiting_picking', 'Ожидает сборки'
        PICKED = 'picked', 'Собран'
        OUT_FOR_DELIVERY = 'out_for_delivery', 'В доставке'
        DELIVERED = 'delivered', 'Доставлен'
        CANCELLED = 'cancelled', 'Отменён'
# Разрешенные переходы (Доставлен и Отменен - финальные статусы, перехода нет)
    ALLOWED_TRANSITIONS = {
        Status.CREATED: {Status.AWAITING_PICKING, Status.CANCELLED},
        Status.AWAITING_PICKING: {Status.PICKED, Status.CANCELLED},
        Status.PICKED: {Status.OUT_FOR_DELIVERY, Status.CANCELLED},
        Status.OUT_FOR_DELIVERY: {Status.DELIVERED, Status.CANCELLED},
        Status.DELIVERED: set(),
        Status.CANCELLED: set(),
    }

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='orders',
        verbose_name='Пользователь',
    )
    status = models.CharField(
        'Статус',
        max_length=20,
        choices=Status.choices,
        default=Status.CREATED,
        db_index=True,
    )
    delivery_slot = models.ForeignKey(
        'delivery.DeliverySlot',
        on_delete=models.PROTECT,
        related_name='orders',
        verbose_name='Слот доставки',
    )
    delivery_address = models.CharField(
        'Адрес доставки', 
        max_length=300
    )
    total_price = models.DecimalField(
        'Итого, ₽',
        max_digits=10,
        decimal_places=2,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    reserved_until = models.DateTimeField(
        'Резерв до',
        null=True,
        blank=True,
        help_text='До какого времени держится место в слоте',
    )
    created_at = models.DateTimeField(
        'Создан',
        auto_now_add=True
    )
    updated_at = models.DateTimeField(
        'Обновлён',
        auto_now=True
    )

    class Meta:
        verbose_name = 'Заказ'
        verbose_name_plural = 'Заказы'
        ordering = ('-created_at',)
        indexes = [
            models.Index(fields=['user', 'status']),
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['delivery_slot']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(total_price__gte=0),
                name='order_total_price_non_negative',
            ),
        ]

    def __str__(self) -> str:
        return f'Заказ №{self.pk} ({self.get_status_display()})'

    def can_transition_to(self, new_status: str) -> bool:
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, set())

    def transition_to(self, new_status: str, initiator=None) -> None:
        if not self.can_transition_to(new_status):
            raise ValueError(
                f'Недопустимый переход {self.status} -> {new_status}'
            )
        old_status = self.status
        self.status = new_status
        self.save(update_fields=['status', 'updated_at'])
        OrderStatusLog.objects.create(
            order=self,
            from_status=old_status,
            to_status=new_status,
            initiator=initiator,
        )

# Позиция заказа
class OrderItem(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Заказ',
    )
    dish = models.ForeignKey(
        'catalog.Dish',
        on_delete=models.PROTECT,
        related_name='order_items',
        verbose_name='Блюдо',
        null=True,
        blank=True,
    )
    meal_set = models.ForeignKey(
        'catalog.MealSet',
        on_delete=models.PROTECT,
        related_name='order_items',
        verbose_name='Комплект',
        null=True,
        blank=True,
    )
    name_at_order = models.CharField(
        'Наименование на момент заказа',
        max_length=200
    )
    price_at_order = models.DecimalField(
        'Цена на момент заказа, ₽',
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0'))],
    )
    quantity = models.PositiveSmallIntegerField(
        'Количество',
        default=1,
        validators=[MinValueValidator(1)],
    )
    composition_snapshot = models.JSONField(
        'Состав комплекта (снапшот)',
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = 'Позиция заказа'
        verbose_name_plural = 'Позиции заказа'
        ordering = ('id',)
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(dish__isnull=False, meal_set__isnull=True) | models.Q(dish__isnull=True, meal_set__isnull=False)
                ),
                name='orderitem_exactly_one_product',
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name='orderitem_quantity_positive',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.name_at_order} × {self.quantity}'

    @property
    def line_total(self) -> Decimal:
        return self.price_at_order * self.quantity

# перевод статусов
class OrderStatusLog(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name='status_logs',
        verbose_name='Заказ',
    )
    from_status = models.CharField(
        'Из статуса',
        max_length=20,
        choices=Order.Status.choices,
    )
    to_status = models.CharField(
        'В статус',
        max_length=20,
        choices=Order.Status.choices,
    )
    initiator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='order_status_logs',
        verbose_name='Инициатор',
    )
    created_at = models.DateTimeField(
        'Когда',
        default=timezone.now,
        editable=False
    )

    class Meta:
        verbose_name = 'Лог статуса заказа'
        verbose_name_plural = 'логи статусов заказов'
        ordering = ('-created_at',)
        indexes = [
            models.Index(fields=['order', 'created_at']),
        ]

        def __str__(self) -> str:
            return f'№{self.order_id}: {self.from_status} -> {self.to_status}'