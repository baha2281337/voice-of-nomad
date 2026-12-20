from django.urls import path

from . import views

app_name = 'feedback'

urlpatterns = [
    path('create/', views.create_feedback, name='create'),
    path('proposals/', views.proposals, name='proposals'),
    path('<int:feedback_id>/', views.my_feedback_detail, name='my-detail'),
    path('<int:feedback_id>/vote/', views.vote_for_proposal, name='vote'),
    path('<int:feedback_id>/status/', views.update_status, name='update-status'),
    path('<int:feedback_id>/reply/', views.official_reply, name='official-reply'),
]
