from django.contrib import admin
from .models import DeliveryZone, DeliverySlot, Batch


@admin.register(DeliveryZone)
class DeliveryZoneAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "delivery_cost", "min_order_amount", "is_active")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(DeliverySlot)
class DeliverySlotAdmin(admin.ModelAdmin):
    list_display = ("zone", "date", "start_time", "end_time", "capacity", "booked_count", "is_active")
    list_filter = ("zone", "date", "is_active")


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("dish", "produced_at", "expires_at", "quantity", "is_archived")
    list_filter = ("is_archived", "dish")