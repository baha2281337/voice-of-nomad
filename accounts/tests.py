from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

from feedback.models import Category, Feedback, Notification, Vote


class StudentProfileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.student = user_model.objects.create_user(
            username='student-one',
            password='safe-test-password-42',
            role=user_model.Role.STUDENT,
        )
        cls.other_student = user_model.objects.create_user(
            username='student-two',
            password='safe-test-password-42',
            role=user_model.Role.STUDENT,
        )
        cls.new_student = user_model.objects.create_user(
            username='student-three',
            password='safe-test-password-42',
            role=user_model.Role.STUDENT,
        )
        cls.category = Category.objects.get(slug='infrastructure')
        cls.own_feedback = Feedback.objects.create(
            created_by=cls.student,
            category=cls.category,
            kind=Feedback.Kind.PROBLEM,
            title='Моё обращение',
            description='Описание моего обращения.',
        )
        Feedback.objects.create(
            created_by=cls.other_student,
            category=cls.category,
            kind=Feedback.Kind.PROPOSAL,
            title='Чужое обращение',
            description='Описание чужого обращения.',
        )

    def test_profile_requires_login(self):
        response = self.client.get(reverse('accounts:profile'))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('accounts:profile')}",
        )

    def test_student_sees_only_their_own_feedback(self):
        self.client.force_login(self.student)

        response = self.client.get(reverse('accounts:profile'))

        self.assertEqual(list(response.context['my_feedback']), [self.own_feedback])
        self.assertContains(response, 'Моё обращение')
        self.assertNotContains(response, 'Чужое обращение')

    def test_student_without_feedback_sees_empty_state(self):
        self.client.force_login(self.new_student)

        response = self.client.get(reverse('accounts:profile'))

        self.assertContains(response, 'Вы ещё не отправляли обращений')


class NotificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.student = user_model.objects.create_user(username='notify-student')
        cls.other = user_model.objects.create_user(username='notify-other')
        cls.notification = Notification.objects.create(
            recipient=cls.student, title='Моё уведомление', message='Статус изменён.',
        )
        cls.other_notification = Notification.objects.create(
            recipient=cls.other, title='Чужое уведомление', message='Ответ опубликован.',
        )

    def test_list_and_read_only_own_notifications(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse('accounts:notifications'))
        self.assertContains(response, self.notification.title)
        self.assertNotContains(response, self.other_notification.title)
        response = self.client.post(reverse('accounts:read-notification', args=[self.notification.pk]))
        self.assertRedirects(response, reverse('accounts:notifications'))
        self.notification.refresh_from_db()
        self.assertIsNotNone(self.notification.read_at)

    def test_cannot_mark_another_users_notification(self):
        self.client.force_login(self.student)
        response = self.client.post(reverse('accounts:read-notification', args=[self.other_notification.pk]))
        self.assertEqual(response.status_code, 404)
        self.other_notification.refresh_from_db()
        self.assertIsNone(self.other_notification.read_at)


class StaffStatisticsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.student = user_model.objects.create_user(username='stats-student', role=user_model.Role.STUDENT)
        cls.staff = user_model.objects.create_user(username='stats-staff', role=user_model.Role.MODERATOR)
        cls.category = Category.objects.get(slug='infrastructure')
        cls.proposal = Feedback.objects.create(
            created_by=cls.student, category=cls.category, kind=Feedback.Kind.PROPOSAL,
            title='Новые стулья', description='Предложение.', status=Feedback.Status.RESOLVED,
        )
        Feedback.objects.create(
            created_by=cls.student, category=cls.category, kind=Feedback.Kind.PROBLEM,
            title='Ремонт', description='Проблема.',
        )
        Vote.objects.create(feedback=cls.proposal, user=cls.student)

    def test_staff_sees_aggregated_counts(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse('accounts:staff-statistics'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total'], 2)
        self.assertEqual(response.context['votes'], 1)
        self.assertEqual(dict(response.context['statuses'])['Решено'], 1)
        self.assertEqual(dict(response.context['kinds'])['Проблема'], 1)
        self.assertEqual(response.context['categories'][0].total, 2)

    def test_student_cannot_open_staff_statistics(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse('accounts:staff-statistics')).status_code, 403)
