from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, OuterRef
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.decorators import role_required
from accounts.models import User

from .forms import FeedbackStatusForm, FeedbackSubmissionForm, OfficialReplyForm
from .models import Feedback, Notification, StatusHistory, Vote


def feedback_with_vote_info(user):
    feedback_with_votes = Feedback.objects.select_related(
        'category',
        'created_by',
    ).annotate(vote_count=Count('votes'))
    if user.is_authenticated:
        feedback_with_votes = feedback_with_votes.annotate(
            user_has_voted=Exists(Vote.objects.filter(feedback=OuterRef('pk'), user=user)),
        )
    return feedback_with_votes


def home(request):
    feedback_with_votes = feedback_with_vote_info(request.user)

    context = {
        'total_count': Feedback.objects.count(),
        'active_count': Feedback.objects.filter(
            status__in=(
                Feedback.Status.UNDER_REVIEW,
                Feedback.Status.ACCEPTED,
                Feedback.Status.IN_PROGRESS,
            ),
        ).count(),
        'resolved_count': Feedback.objects.filter(status=Feedback.Status.RESOLVED).count(),
        'vote_count': Vote.objects.count(),
        'latest_feedback': feedback_with_votes.order_by('-created_at')[:4],
        'popular_proposals': feedback_with_votes.filter(
            kind=Feedback.Kind.PROPOSAL,
        ).order_by('-vote_count', '-created_at')[:3],
        'resolved_feedback': feedback_with_votes.filter(
            status=Feedback.Status.RESOLVED,
        ).order_by('-updated_at')[:3],
    }
    return render(request, 'home.html', context)


def proposals(request):
    proposals = feedback_with_vote_info(request.user).filter(
        kind=Feedback.Kind.PROPOSAL,
    ).order_by('-vote_count', '-created_at', '-pk')
    page = Paginator(proposals, 12).get_page(request.GET.get('page'))
    return render(request, 'feedback/proposals.html', {'page': page})


@login_required
@require_GET
def my_feedback_detail(request, feedback_id):
    feedback = get_object_or_404(
        Feedback.objects.select_related('category').prefetch_related('official_replies'),
        pk=feedback_id,
        created_by=request.user,
    )
    history = feedback.status_history.order_by('changed_at', 'pk')
    return render(request, 'feedback/detail.html', {'feedback': feedback, 'history': history})


@role_required(User.Role.STUDENT)
@require_POST
def vote_for_proposal(request, feedback_id):
    feedback = get_object_or_404(Feedback, pk=feedback_id, kind=Feedback.Kind.PROPOSAL)
    action = request.POST.get('action')
    if action == 'vote':
        Vote.objects.get_or_create(feedback=feedback, user=request.user)
    elif action == 'remove':
        Vote.objects.filter(feedback=feedback, user=request.user).delete()
    else:
        return HttpResponseBadRequest('Неизвестное действие.')
    page = request.POST.get('page', '')
    if page.isascii() and page.isdigit() and len(page) <= 8 and int(page) > 0:
        return redirect(f"{reverse('feedback:proposals')}?page={page}")
    return redirect('feedback:proposals')


@role_required(User.Role.MODERATOR, User.Role.ADMINISTRATOR)
@require_POST
def update_status(request, feedback_id):
    form = FeedbackStatusForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Не удалось изменить статус. Проверьте введённые данные.')
        return redirect('accounts:staff-area')

    with transaction.atomic():
        feedback = get_object_or_404(Feedback.objects.select_for_update(), pk=feedback_id)
        status = form.cleaned_data['status']
        if feedback.status != status:
            previous_status = feedback.status
            feedback.status = status
            feedback.save(update_fields=('status', 'updated_at'))
            StatusHistory.objects.create(
                feedback=feedback,
                previous_status=previous_status,
                new_status=status,
                changed_by=request.user,
                note=form.cleaned_data['note'],
            )
            Notification.objects.create(
                recipient=feedback.created_by,
                feedback=feedback,
                title='Изменён статус обращения',
                message=f'«{feedback.title}» — {feedback.get_status_display()}.',
            )
            messages.success(request, 'Статус обращения обновлён.')
        else:
            messages.info(request, 'Статус уже установлен.')
    return redirect('accounts:staff-area')


@role_required(User.Role.MODERATOR, User.Role.ADMINISTRATOR)
@require_http_methods(['GET', 'POST'])
def official_reply(request, feedback_id):
    feedback = get_object_or_404(Feedback.objects.prefetch_related('official_replies'), pk=feedback_id)
    form = OfficialReplyForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            reply = form.save(commit=False)
            reply.feedback = feedback
            reply.author = request.user
            reply.save()
            Notification.objects.create(
                recipient=feedback.created_by,
                feedback=feedback,
                title='Ответ администрации',
                message=f'К обращению «{feedback.title}» опубликован ответ.',
            )
        messages.success(request, 'Официальный ответ опубликован.')
        return redirect('accounts:staff-area')
    return render(request, 'feedback/official_reply.html', {'feedback': feedback, 'form': form})


@role_required(User.Role.STUDENT)
@require_http_methods(['GET', 'POST'])
def create_feedback(request):
    form = FeedbackSubmissionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            feedback = form.save(commit=False)
            feedback.created_by = request.user
            feedback.save()
            StatusHistory.objects.create(
                feedback=feedback,
                new_status=feedback.status,
                changed_by=request.user,
            )
        messages.success(request, 'Обращение отправлено администрации.')
        return redirect('home')

    return render(request, 'feedback/create.html', {'form': form})
