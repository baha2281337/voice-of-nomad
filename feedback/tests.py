from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Category, Feedback, StatusHistory, Vote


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
