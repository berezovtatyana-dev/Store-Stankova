from django.db import models
from django.core.validators import MinValueValidator
from decimal import Decimal
from django.utils import timezone

#Зона доставки
class DeliveryZone(models.Model):
    name = models.CharField('Название зоны доставки', max_length=100, unique=True)
    slug = models.SlugField('Слаг', max_length=100, unique=True)
    delivery_cost = models.DecimalField(
        'Стоимость доставки, ₽',
        max_digits=8,
        decimal_places=2,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    min_order_amount = models.DecimalField(
        'Минимальная сумма заказа, ₽',
        max_digits=10,
        decimal_places=2,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    is_active = models.BooleanField('Активна', default=True)
    created_at = models.DateTimeField('Создана', auto_now_add=True)
    updated_at = models.DateTimeField('Обновлена', auto_now=True)

    class Meta:
        verbose_name = 'Зона доставки'
        verbose_name_plural = 'Зоны доставки'
        ordering = ('name',)
        indexes = [
            models.Index(fields=['is_active']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(delivery_cost__gte=0),
                name='zone_delivery_cost_non_negative',
            ),
            models.CheckConstraint(
                condition=models.Q(min_order_amount__gte=0),
                name='zone_min_order_non_negative',
            ),
        ]

    def __str__(self) -> str:
        return self.name

# Слот доставки
class DeliverySlot(models.Model):
    zone = models.ForeignKey(
        DeliveryZone,
        on_delete=models.PROTECT,
        related_name='slots',
        verbose_name='Зона',
    )
    date = models.DateField('Дата')
    start_time = models.TimeField('Начало')
    end_time = models.TimeField('Окончание')
    capacity = models.PositiveIntegerField(
        'Лимит заказов',
        validators=[MinValueValidator(1)],
    )
    booked_count = models.PositiveIntegerField(
        'Занято мест',
        default=0,
    )
    is_active = models.BooleanField('Активен', default=True)
    created_at = models.DateTimeField('Создан', auto_now_add=True)
    updated_at = models.DateTimeField('Обновлён', auto_now=True)

    class Meta:
        verbose_name = 'Слот доставки'
        verbose_name_plural = 'Слоты доставки'
        ordering = ('date', 'start_time')
        indexes = [
            models.Index(fields=['zone', 'date', 'is_active']),
            models.Index(fields=['date', 'start_time']),
        ]
# нельзя забронировать больше, чем capacity.
        constraints = [
            models.CheckConstraint(
                condition=models.Q(booked_count__lte=models.F('capacity')),
                name='slot_booked_lte_capacity',
            ),
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F('start_time')),
                name='slot_end_after_start',
            ),
            models.CheckConstraint(
                condition=models.Q(capacity__gt=0),
                name='slot_capacity_positive',
            ),
            
            models.UniqueConstraint(
                fields=['zone', 'date', 'start_time'],
                name='uniq_slot_zone_date_start',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.zone} {self.date} {self.start_time:%H:%M}-{self.end_time:%H:%M}'

    @property
    def free_places(self) -> int:
        return self.capacity - self.booked_count

    @property
    def is_full(self) -> bool:
        return self.booked_count >= self.capacity

#Партия блюда на складе (quantity — остаток, expires_at — срок годности)
class Batch(models.Model):
    dish = models.ForeignKey(
        'catalog.Dish',
        on_delete=models.PROTECT,
        related_name='batches',
        verbose_name='Блюдо',
    )
    produced_at = models.DateTimeField('Произведена', default=timezone.now)
    expires_at = models.DateTimeField('Годен до')
    quantity = models.PositiveIntegerField(
        'Остаток, шт.',
        default=0,
    )
    is_archived = models.BooleanField('В архиве', default=False)
    created_at = models.DateTimeField('Создана', auto_now_add=True)
    updated_at = models.DateTimeField('Обновлена', auto_now=True)

    class Meta:
        verbose_name = 'Партия'
        verbose_name_plural = 'Партии'
        ordering = ('expires_at',)
        indexes = [
            models.Index(fields=['dish', 'is_archived', 'expires_at']),
            models.Index(fields=['is_archived', 'expires_at']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F('produced_at')),
                name='batch_expires_after_produced',
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=0),
                name='batch_quantity_non_negative',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.dish} (до {self.expires_at:%d.%m.%Y}, остаток {self.quantity})'

    @property
    def is_expired(self) -> bool:
        return self.expires_at <= timezone.now()

    @property
    def is_available(self) -> bool:
        return (
            not self.is_archived
            and not self.is_expired
            and self.quantity > 0
        )