from django.urls import path

from . import views


app_name = 'admin_panel'


urlpatterns = [
    path('masters/', views.master_list_view, name='master_list'),
    path('master/<int:master_id>/services/', views.services_by_master_view, name='master_services'),
    path('master/<int:master_id>/schedule/', views.master_schedule_view, name='master_schedule'),
    path('appointments/', views.appointment_list_view, name='appointment_list'),
    path('appointment/<int:appointment_id>/update_status/', views.update_appointment_status_view, name='appointment_update_status'),
    path('appointment/<int:appointment_id>/cancel/', views.cancel_appointment_view, name='appointment_cancel'),
    path('master/<int:master_id>/schedule_exceptions/add/', views.create_schedule_exception_view, name='schedule_exception_add'),
    path('master/<int:master_id>/schedule/exception/<int:exception_id>/delete/', views.delete_schedule_exception_view, name='schedule_exception_delete'),
    path('guest/book/<int:master_id>/', views.admin_guest_book_view, name='guest_book'),
    path('user/<int:user_id>/', views.admin_user_detail_view, name='user_detail'),
    path('guest/<int:appointment_id>/', views.admin_guest_detail_view, name='guest_detail'),
]
