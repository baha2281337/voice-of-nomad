from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Category, Feedback, Notification, OfficialReply, StatusHistory, Vote


class FeedbackSubmissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = get_user_model().objects.create_user(
            username='student',
            password='safe-test-password-42',
            role='student',
        )
        cls.category = Category.objects.get(slug='infrastructure')

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse('feedback:create'))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('feedback:create')}",
        )

    def test_student_can_submit_feedback(self):
        self.client.force_login(self.student)

        response = self.client.post(reverse('feedback:create'), {
            'kind': Feedback.Kind.PROBLEM,
            'category': self.category.pk,
            'title': 'Освещение в аудитории',
            'description': 'Не работает свет в аудитории 12.',
            'location': 'Корпус A, аудитория 12',
            'is_anonymous': 'on',
        })

        self.assertRedirects(response, reverse('home'))
        feedback = Feedback.objects.get(title='Освещение в аудитории')
        self.assertEqual(feedback.created_by, self.student)
        self.assertTrue(feedback.is_anonymous)
        self.assertEqual(feedback.status, Feedback.Status.NEW)
        self.assertTrue(StatusHistory.objects.filter(
            feedback=feedback,
            new_status=Feedback.Status.NEW,
            changed_by=self.student,
        ).exists())

    def test_invalid_submission_is_not_saved(self):
        self.client.force_login(self.student)

        response = self.client.post(reverse('feedback:create'), {
            'kind': Feedback.Kind.PROPOSAL,
            'category': self.category.pk,
            'title': '',
            'description': 'Описание предложения.',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Обязательное поле.')
        self.assertEqual(Feedback.objects.count(), 0)

    def test_staff_user_cannot_submit_student_feedback(self):
        staff_user = get_user_model().objects.create_user(
            username='moderator',
            password='safe-test-password-42',
            role='moderator',
        )
        self.client.force_login(staff_user)

        response = self.client.get(reverse('feedback:create'))

        self.assertEqual(response.status_code, 403)


class ProposalVotingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = get_user_model().objects.create_user(username='voter', role='student')
        cls.category = Category.objects.get(slug='infrastructure')
        cls.proposal = Feedback.objects.create(
            created_by=cls.student,
            category=cls.category,
            kind=Feedback.Kind.PROPOSAL,
            title='Новые столы',
            description='Предложение заменить столы.',
        )
        cls.problem = Feedback.objects.create(
            created_by=cls.student,
            category=cls.category,
            kind=Feedback.Kind.PROBLEM,
            title='Сломанный стол',
            description='Нужен ремонт.',
        )

    def test_student_can_vote_once_and_remove_vote(self):
        self.client.force_login(self.student)
        url = reverse('feedback:vote', args=[self.proposal.pk])
        for _ in range(2):
            response = self.client.post(url, {'action': 'vote'})
            self.assertRedirects(response, reverse('feedback:proposals'))
        self.assertEqual(Vote.objects.filter(feedback=self.proposal, user=self.student).count(), 1)

        self.client.post(url, {'action': 'remove'})
        self.assertFalse(Vote.objects.filter(feedback=self.proposal, user=self.student).exists())

    def test_only_proposals_can_receive_votes(self):
        self.client.force_login(self.student)
        response = self.client.post(reverse('feedback:vote', args=[self.problem.pk]), {'action': 'vote'})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Vote.objects.exists())

    def test_proposal_list_shows_vote_state_and_excludes_problems(self):
        Vote.objects.create(feedback=self.proposal, user=self.student)
        self.client.force_login(self.student)
        response = self.client.get(reverse('feedback:proposals'))
        self.assertContains(response, 'Убрать голос')
        self.assertNotContains(response, self.problem.title)
        self.assertTrue(response.context['page'].object_list[0].user_has_voted)


class StaffStatusTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.student = user_model.objects.create_user(username='student', role=user_model.Role.STUDENT)
        cls.staff = user_model.objects.create_user(username='staff', role=user_model.Role.MODERATOR)
        cls.feedback = Feedback.objects.create(
            created_by=cls.student,
            category=Category.objects.get(slug='infrastructure'),
            kind=Feedback.Kind.PROBLEM,
            title='Ремонт аудитории',
            description='Нужен ремонт.',
        )

    def test_staff_can_view_and_update_status(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse('accounts:staff-area'))
        self.assertContains(response, self.feedback.title)

        response = self.client.post(reverse('feedback:update-status', args=[self.feedback.pk]), {
            'status': Feedback.Status.IN_PROGRESS,
            'note': 'Передано на рассмотрение.',
        })
        self.assertRedirects(response, reverse('accounts:staff-area'))
        self.feedback.refresh_from_db()
        self.assertEqual(self.feedback.status, Feedback.Status.IN_PROGRESS)
        history = StatusHistory.objects.get(feedback=self.feedback)
        self.assertEqual(history.previous_status, Feedback.Status.NEW)
        self.assertEqual(history.new_status, Feedback.Status.IN_PROGRESS)
        self.assertEqual(history.changed_by, self.staff)
        notification = Notification.objects.get(feedback=self.feedback)
        self.assertEqual(notification.recipient, self.student)

    def test_student_cannot_change_status(self):
        self.client.force_login(self.student)
        response = self.client.post(reverse('feedback:update-status', args=[self.feedback.pk]), {
            'status': Feedback.Status.RESOLVED,
        })
        self.assertEqual(response.status_code, 403)
        self.feedback.refresh_from_db()
        self.assertEqual(self.feedback.status, Feedback.Status.NEW)
        self.assertFalse(StatusHistory.objects.filter(feedback=self.feedback).exists())
        self.assertFalse(Notification.objects.filter(feedback=self.feedback).exists())


    def test_invalid_or_unchanged_status_does_not_create_history(self):
        self.client.force_login(self.staff)
        url = reverse('feedback:update-status', args=[self.feedback.pk])
        for status in ('unknown', Feedback.Status.NEW):
            self.client.post(url, {'status': status})
        self.feedback.refresh_from_db()
        self.assertEqual(self.feedback.status, Feedback.Status.NEW)
        self.assertFalse(StatusHistory.objects.filter(feedback=self.feedback).exists())


class OfficialReplyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.student = user_model.objects.create_user(username='reply-student', role=user_model.Role.STUDENT)
        cls.other = user_model.objects.create_user(username='other-student', role=user_model.Role.STUDENT)
        cls.staff = user_model.objects.create_user(username='reply-staff', role=user_model.Role.ADMINISTRATOR)
        cls.feedback = Feedback.objects.create(
            created_by=cls.student,
            category=Category.objects.get(slug='infrastructure'),
            kind=Feedback.Kind.PROBLEM,
            title='Ремонт окна',
            description='Нужно заменить стекло.',
        )

    def test_staff_publishes_reply_visible_in_owner_profile(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse('feedback:official-reply', args=[self.feedback.pk]), {
            'body': 'Ремонт запланирован.',
        })
        self.assertRedirects(response, reverse('accounts:staff-area'))
        reply = OfficialReply.objects.get(feedback=self.feedback)
        self.assertEqual(reply.author, self.staff)
        self.assertTrue(Notification.objects.filter(feedback=self.feedback, recipient=self.student).exists())

        self.client.force_login(self.student)
        self.assertContains(self.client.get(reverse('accounts:profile')), reply.body)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reverse('accounts:profile')), reply.body)

    def test_student_cannot_publish_reply(self):
        self.client.force_login(self.student)
        response = self.client.post(reverse('feedback:official-reply', args=[self.feedback.pk]), {'body': 'Ответ'})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(OfficialReply.objects.exists())

    def test_empty_reply_is_not_saved(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse('feedback:official-reply', args=[self.feedback.pk]), {'body': '  '})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertFalse(OfficialReply.objects.exists())


class FeedbackDetailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user(username='detail-owner')
        cls.other = user_model.objects.create_user(username='detail-other')
        cls.feedback = Feedback.objects.create(
            created_by=cls.owner,
            category=Category.objects.get(slug='infrastructure'),
            kind=Feedback.Kind.PROBLEM,
            title='Ремонт двери',
            description='Дверь не закрывается.',
        )
        StatusHistory.objects.create(
            feedback=cls.feedback, new_status=Feedback.Status.NEW, changed_by=cls.owner,
            note='Внутренний комментарий',
        )

    def test_owner_sees_status_history(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse('feedback:my-detail', args=[self.feedback.pk]))
        self.assertContains(response, self.feedback.title)
        self.assertContains(response, 'История статусов')
        self.assertContains(response, 'Новое')
        self.assertNotContains(response, 'Внутренний комментарий')

    def test_other_student_cannot_open_detail(self):
        self.client.force_login(self.other)
        response = self.client.get(reverse('feedback:my-detail', args=[self.feedback.pk]))
        self.assertEqual(response.status_code, 404)

    def test_detail_requires_login(self):
        url = reverse('feedback:my-detail', args=[self.feedback.pk])
        self.assertRedirects(self.client.get(url), f"{reverse('accounts:login')}?next={url}")
