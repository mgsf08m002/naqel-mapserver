from django.urls import path

from mapping.portal_urls import portal_patterns

from . import views

app_name = 'system_admin'

urlpatterns = [
    *portal_patterns(app_name),
    path('users/', views.users_view, name='users'),
    path('users/add/', views.add_user_view, name='add_user'),
    path('users/edit/', views.edit_user_view, name='edit_user'),
    path('users/edit/<int:user_id>/', views.edit_user_view, name='edit_user_selected'),
    path('users/delete/', views.delete_user_view, name='delete_user'),
    path('users/delete/<int:user_id>/', views.delete_user_view, name='delete_user_selected'),
    path('users/all/', views.all_users_view, name='all_users'),
    path('users/view/<int:user_id>/', views.view_user_view, name='view_user'),
    path('manage-passwords/', views.manage_passwords_view, name='manage_passwords'),
    path(
        'manage-passwords/change/',
        views.change_user_password_view,
        name='change_user_password',
    ),
    path(
        'manage-passwords/requests/',
        views.password_requests_view,
        name='password_requests',
    ),
    path('permissions/', views.permissions_view, name='permissions'),
    path('permissions/grant/<int:user_id>/', views.grant_permission_view, name='grant_permission'),
    path('permissions/check/<int:user_id>/', views.check_permission_view, name='check_permission'),
    # API endpoints
    path('api/users/', views.users_api_view, name='users_api'),
    path('api/users/<int:user_id>/', views.user_detail_api_view, name='user_detail_api'),
    path('api/permissions/', views.permissions_api_view, name='permissions_api'),
]
