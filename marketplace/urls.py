from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('profile/', views.profile_view, name='profile'),
    path('dashboard/', views.dashboard, name='dashboard'),
    # Products
    path('products/', views.product_list, name='product_list'),
    path('products/add/', views.product_create, name='product_create'),
    path('products/<str:product_id>/', views.product_detail, name='product_detail'),
    path('products/<str:product_id>/edit/', views.product_edit, name='product_edit'),
    path('products/<str:product_id>/delete/', views.product_delete, name='product_delete'),
    # Enquiries
    path('enquiries/', views.enquiry_list, name='enquiry_list'),
    path('products/<str:product_id>/enquire/', views.enquiry_create, name='enquiry_create'),
    path('enquiries/<str:enquiry_id>/reply/', views.enquiry_reply, name='enquiry_reply'),
    path('enquiries/<str:enquiry_id>/delete/', views.enquiry_delete, name='enquiry_delete'),
    # Orders
    path('orders/', views.order_list, name='order_list'),
    path('products/<str:product_id>/order/', views.order_create, name='order_create'),
    path('orders/<str:order_id>/status/', views.order_update_status, name='order_update_status'),
    path('orders/<str:order_id>/delete/', views.order_delete, name='order_delete'),
    # Admin Management
    path('manage/users/', views.admin_users, name='admin_users'),
    path('manage/users/add/', views.admin_create_user, name='admin_create_user'),
    path('manage/users/<int:django_user_id>/edit/', views.admin_edit_user, name='admin_edit_user'),
    path('manage/users/<int:django_user_id>/delete/', views.admin_delete_user, name='admin_delete_user'),
    path('manage/orders/add/', views.admin_order_create, name='admin_order_create'),
    path('manage/orders/<str:order_id>/edit/', views.admin_order_edit, name='admin_order_edit'),
    path('manage/enquiries/add/', views.admin_enquiry_create, name='admin_enquiry_create'),
]
