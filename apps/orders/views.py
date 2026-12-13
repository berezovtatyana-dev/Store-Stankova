from rest_framework import viewsets, status, mixins
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated

from .models import Cart, CartItem
from .serializers import CartSerializer, CartItemSerializer, OrderSerializer
from services.orders import create_order_atomic, cancel_order_atomic, OrderError

def get_or_create_cart(request) -> Cart:
    #Возвращает корзину текущего пользователя или гостя (по user или по session_key)

    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        return cart

    if not request.session.session_key:
        request.session.create()
    cart, _ = Cart.objects.get_or_create(session_key=request.session.session_key)
    return cart

class CartViewSet(viewsets.GenericViewSet, mixins.RetrieveModelMixin):
    # Корзина 
    serializer_class = CartSerializer
    permission_classes = [AllowAny]

    def get_object(self) -> Cart:
        return get_or_create_cart(self.request)

    def retrieve(self, request, *args, **kwargs):
        cart = self.get_object()
        return Response(self.get_serializer(cart).data)

    def list(self, request, *args, **kwargs):
        cart = get_or_create_cart(request)
        return Response(self.get_serializer(cart).data)

    @action(detail=False, methods=['post'], url_path='items')
    def add_item(self, request):
        cart = get_or_create_cart(request)
        serializer = CartItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(cart=cart)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['patch', 'delete'], url_path=r'items/(?P<item_pk>\d+)')
    def item_detail(self, request, item_pk=None):
        cart = get_or_create_cart(request)
        try:
            item = cart.items.get(pk=item_pk)
        except CartItem.DoesNotExist:
            return Response(
                {'detail': 'Позиция не найдена'},
                status=status.HTTP_404_NOT_FOUND,
            )

        if request.method == "DELETE":
            item.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        serializer = CartItemSerializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

class OrderViewSet(viewsets.GenericViewSet,mixins.ListModelMixin, mixins.RetrieveModelMixin):
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return (Order.objects.filter(user=self.request.user).prefetch_related('items').order_by('-created_at'))

    def create(self, request, *args, **kwargs):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cart = get_or_create_cart(request)
        try:
            order = create_order_atomic(
                user=request.user,
                cart=cart,
                delivery_slot_id=serializer.validate_data['delivery_slot_id'],
                delivery_address=serializer.validate_data['delivery_adress'],
            )
        except OrderError as e:
            return Response({'detail': str(e)}, status=status.HTTP_409_CONFLICT)

        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='cancel')
    def cancel(self, request, pk=None):
        order = self.get_object()
        try:
            order = cancel_order_atomic(order=order, initiator=request.user)
        except OrderError as e:
            return Response({'detail': str(e)}, status=status.HTTP_409_CONFLICT)
        return Response(OrderSerializer(order).data)