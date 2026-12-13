from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.delivery.models import Batch, DeliverySlot
from apps.orders.models import Cart, Order, OrderItem, OrderStatusLog

class OrderError(Exception):
   """Бизнес-ошибка оформления заказа (→ 400/409 на уровне API)."""

def create_order_atomic(
    *,
    user,
    cart: Cart,
    delivery_slot_id: int,
    delivery_address: str,
) -> Order:
    # Оформление заказа в единой транзакции:
# Шаги:
    # 1. Заблокировать слот (select_for_update), проверить capacity.
    # 2. Собрать позиции корзины, заблокировать партии блюд (select_for_update).
    # 3. Проверить остатки, посчитать total_price по актуальным ценам.
    # 4. Создать Order + OrderItem (name_at_order / price_at_order — FR-20).
    # 5. Списать остатки партий (FIFO по expires_at).
    # 6. Инкрементировать booked_count слота.
    # 7. Очистить корзину.
    # 8. Записать OrderStatusLog (created).

    # При любой ошибке — откат всего (atomic).
    
    if not cart.items.exists():
        raise OrderError('Корзина пуста')

    with transaction.atomic():
        # 1) Слот с блокировкой строки (защита от овербукинга)
        try:
            slot = (
                DeliverySlot.objects.select_for_update().get(pk=delivery_slot_id, is_active=True)
            )
        except DeliverySlot.DoesNotExist:
            raise OrderError('Слот доставки не найден или неактивен')

        if slot.booked_count >= slot.capacity:
            raise OrderError('Слот доставки заполнен')
        # 2) Сбор позиций и блокировка партий
        items_data: list[dict] = []
        total = Decimal('0')

        cart_items = list(
            cart.items.select_related('dish', 'meal_set')
        )
        if not cart_items:
                raise OrderError('Корзина пуста')

        for cart_item in cart_items:
            if cart_item.dish_id:
                dish = cart_item.dish
                # Блокируем партии блюда, годные к продаже, FIFO по expires_at
                batches = list(
                    Batch.objects.select_for_update().filter(
                        dish=dish,
                        is_archived=False,
                        expires_at__gt=timezone.now(),
                        quantity__gt=0,
                    )
                    .order_by('expires_at')
                )
                need = cart_item.quantity
                available = sum(b.quantity for b in batches)
                if available < need:
                    raise OrderError(
                        f"Недостаточно остатков для '{dish.name}': "
                        f"нужно {need}, доступно {available}"
                    )

                items_data.append({
                    'dish': dish,
                    'meal_set': None,
                    'name': dish.name,
                    'price': dish.price,
                    'quantity': need,
                    'composition_snapshot': None,
                    'batches': batches,
                    'need': need,
                })
                total += dish.price * need

            else:
                ms = cart_item.meal_set
                price = ms.cached_price or Decimal('0')
                items_data.append({
                    'dish': None,
                    'meal_set': ms,
                    'name': ms.name,
                    'price': price,
                    'quantity': cart_item.quantity,
                    'composition_snapshot': cart_item.composition_snapshot,
                    'batches': [],
                    'need': 0,
                })
                total += price * cart_item.quantity

        # 3) Создание заказа
        order = Order.objects.create(
            user=user,
            status=Order.Status.CREATED,
            delivery_slot=slot,
            delivery_address=delivery_address,
            total_price=total,
            reserved_until=timezone.now() + timedelta(minutes=15),  # FR-18
        )

        # 4) Позиции заказа (фиксируем name/price на момент оформления)
        OrderItem.objects.bulk_create([
            OrderItem(
                order=order,
                dish=item['dish'],
                meal_set=item['meal_set'],
                name_at_order=item['name'],
                price_at_order=item['price'],
                quantity=item['quantity'],
                composition_snapshot=item['composition_snapshot'],
            )
            for item in items_data
        ])

        # 5) Списание остатков партий (FIFO)
        for item in items_data:
            remaining = item['need']
            if remaining <= 0:
                continue
            for batch in item['batches']:
                if remaining <= 0:
                    break
                take = min(batch.quantity, remaining)
                batch.quantity -= take
                batch.save(update_fields=['quantity', 'updated_at'])
                remaining -= take

        # 6) Резерв места в слоте (FR-18, NFR-07)
        slot.booked_count += 1
        slot.save(update_fields=['booked_count', 'updated_at'])

        # 7) Очистка корзины
        cart.items.all().delete()

        # 8) Лог статуса (FR-22)
       
        OrderStatusLog.objects.create(
            order=order,
            from_status='',
            to_status=Order.Status.CREATED,
            initiator=user,
        )
        return order

def cancel_order_atomic(*, order: Order, initiator) -> Order:
    #Отмена заказа: возврат места в слоте и остатков партий.
    with transaction.atomic():
        if not order.can_transition_to(Order.Status.CANCELLED):
            raise OrderError(
                f"Нельзя отменить заказ в статусе '{order.get_status_display()}'"
            )

        # Вернуть место в слоте
        slot = DeliverySlot.objects.select_for_update().get(pk=order.delivery_slot_id)
        slot.booked_count = max(0, slot.booked_count - 1)
        slot.save(update_fields=['booked_count', 'updated_at'])

        # Вернуть остатки партий (в первую доступную партию блюда)
        for item in order.items.select_related('dish'):
            if item.dish_id:
                batch = (
                    Batch.objects.select_for_update().filter(dish=item.dish, is_archived=False).order_by('expires_at').first()
                )
                if batch:
                    batch.quantity += item.quantity
                    batch.save(update_fields=['quantity', 'updated_at'])

        order.transition_to(Order.Status.CANCELLED, initiator=initiator)
        return order

# На SQLite select_for_update() игнорируется. Тест на гонку на SQLite пройдёт ложно (оба запроса «успешны»). Поэтому тест на гонку — только PostgreSQL + TransactionTestCase.