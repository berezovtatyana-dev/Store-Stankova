from django.shortcuts import render
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from .models import Category, Dish, MealSet
from .serializers import (
    CategorySerializer, DishSerializer, MealSetSerializer,
    CustomMealSetSerializer, AutoBuildSerializer,
)

class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.filter(is_active=True)
    serializer_class = CategorySerializer
    permission_classes = [AllowAny]
    lookup_field = 'slug'

class DishViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Dish.objects.filter(is_active=True).select_related('category')
    serializer_class = DishSerializer
    permission_classes = [AllowAny]
    lookup_field = 'slug'

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params

        if category := params.get('category'):
            qs = qs.filter(category__slug=category)
        if kind := params.get('kind'):
            qs = qs.filter(kind=kind)
        if max_price := params.get('max_price'):
            qs = qs.filter(price__lte=max_price)
        if min_cal := params.get('min_calories'):
            qs = qs.filter(calories__gte=min_cal)
        if max_cal := params.get('max_calories'):
            qs = qs.filter(calories__lte=max_cal)

        return qs

class MealSetViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = MealSet.objects.filter(is_active=True).prefetch_related('items__dish')
    serializer_class = MealSetSerializer
    permission_classes = [AllowAny]
    lookup_field = 'slug'

    def get_queryset(self):
        qs = super().get_queryset()
        if set_type := self.request.query_params.get('set_type'):
            qs = qs.filter(set_type=set_type)
        return qs

    @action(detail=False, methods=['post'], url_path='custom')
    def custom(self, request):
        #Конструктор комплекта.
        serializer = CustomMealSetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        meal_set = serializer.save()
        return Response(
            MealSetSerializer(meal_set).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=['post'], url_path='auto-build')
    def auto_build(self, request):
        #Автоподбор рациона
        serializer = AutoBuildSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = serializer.build()
        return Response(result, status=status.HTTP_200_OK)