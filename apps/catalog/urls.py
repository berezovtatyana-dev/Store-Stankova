from rest_framework.routers import DefaultRouter
from .views import CategoryViewSet, DishViewSet, MealSetViewSet

router = DefaultRouter()
router.register('categories', CategoryViewSet, basename='category')
router.register('dishes', DishViewSet, basename='dish')
router.register('meal-sets', MealSetViewSet, basename='mealset')

urlpatterns = router.urls