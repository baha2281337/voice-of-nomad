from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .decorators import role_required
from .forms import StudentRegistrationForm
from .models import User
from feedback.models import Category, Feedback, Notification, Vote


@require_http_methods(['GET', 'POST'])
def register(request):
    if request.user.is_authenticated:
        return redirect('accounts:profile')

    form = StudentRegistrationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        authenticated_user = authenticate(
            request,
            username=user.get_username(),
            password=form.cleaned_data['password1'],
        )
        if authenticated_user is not None:
            login(request, authenticated_user)
            messages.success(request, 'Аккаунт создан. Вы вошли в систему.')
            return redirect('accounts:profile')

        messages.error(request, 'Аккаунт создан. Теперь войдите, используя свои данные.')
        return redirect('accounts:login')

    return render(request, 'accounts/register.html', {'form': form})


@login_required
def profile(request):
    my_feedback = Feedback.objects.none()
    if request.user.role == User.Role.STUDENT:
        my_feedback = request.user.feedback_items.select_related('category').prefetch_related(
            'official_replies',
        ).order_by('-created_at')
    return render(request, 'accounts/profile.html', {'my_feedback': my_feedback})


@role_required(User.Role.MODERATOR, User.Role.ADMINISTRATOR)
def staff_area(request):
    items = Feedback.objects.select_related('category').order_by('-created_at', '-pk')
    page = Paginator(items, 15).get_page(request.GET.get('page'))
    return render(request, 'accounts/staff_area.html', {
        'page': page,
        'status_choices': Feedback.Status.choices,
    })


@role_required(User.Role.MODERATOR, User.Role.ADMINISTRATOR)
def staff_statistics(request):
    status_counts = dict(Feedback.objects.values('status').annotate(total=Count('pk')).values_list('status', 'total'))
    kind_counts = dict(Feedback.objects.values('kind').annotate(total=Count('pk')).values_list('kind', 'total'))
    categories = Category.objects.annotate(total=Count('feedback_items')).order_by('-total', 'name')
    return render(request, 'accounts/statistics.html', {
        'total': Feedback.objects.count(),
        'votes': Vote.objects.count(),
        'statuses': [(label, status_counts.get(value, 0)) for value, label in Feedback.Status.choices],
        'kinds': [(label, kind_counts.get(value, 0)) for value, label in Feedback.Kind.choices],
        'categories': categories,
    })


@login_required
def notifications(request):
    items = Notification.objects.filter(recipient=request.user).select_related('feedback')
    page = Paginator(items, 20).get_page(request.GET.get('page'))
    return render(request, 'accounts/notifications.html', {'page': page})


@login_required
@require_POST
def read_notification(request, notification_id):
    notification = get_object_or_404(Notification, pk=notification_id, recipient=request.user)
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=('read_at',))
    return redirect('accounts:notifications')
