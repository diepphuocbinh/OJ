"""CSOJ root URL configuration (Zero-Touch Core wrapper around dmoj.urls).

Keeps dmoj/urls.py untouched for clean upstream VNOI-Admin/oj git pulls.
"""

from django.urls import include, path

from dmoj import urls as base_urls

handler404 = getattr(base_urls, 'handler404', 'judge.views.error.error404')
handler403 = getattr(base_urls, 'handler403', 'judge.views.error.error403')
handler500 = getattr(base_urls, 'handler500', 'judge.views.error.error500')

urlpatterns = [
    path('lms/', include(('lms.urls', 'lms'), namespace='lms')),
] + list(base_urls.urlpatterns)
