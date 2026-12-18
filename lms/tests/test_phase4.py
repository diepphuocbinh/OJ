"""Phase 4 unit tests: Rubric, Anonymous Peer Review (no self-review, Reassign, Outlier, 30/70 weights), Unified Gradebook & Excel export."""

from decimal import Decimal
import io
import shutil

from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from judge.models import Problem, ProblemGroup, Profile
from lms.models import (
    Attempt,
    ClassEnrollment,
    ClassGroup,
    Classroom,
    Course,
    CourseItem,
    GradeEntry,
    Module,
    PeerReviewAssignment,
    PeerReviewConfig,
    Resource,
    Rubric,
    RubricCriterion,
    Subject,
)
from lms.resources.registry import get_handler
from lms.services.export_excel import build_gradebook_matrix, export_gradebook_xlsx
from lms.services.peer_review import (
    assign_peer_reviews,
    reassign_peer_review,
    recompute_peer_grade,
    submit_peer_review,
)
from lms.services.storage import get_private_storage_root


class LmsPhase4TestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.subject = Subject.objects.create(code='TIN4', name='Tin học 4')
        perm = Permission.objects.get(content_type__app_label='lms', codename='create_course')

        cls.teacher_user = User.objects.create_user('gv_p4', 'gvp4@csoj.test', 'pass12345')
        cls.teacher_user.user_permissions.add(perm)
        cls.teacher_profile = Profile.objects.create(user=cls.teacher_user)

        cls.students = []
        for i in range(1, 5):
            u = User.objects.create_user(f'hs_p4_{i}', f'hsp4_{i}@csoj.test', 'pass12345', first_name=f'Học sinh {i}')
            p = Profile.objects.create(user=u)
            cls.students.append((u, p))

        cls.outsider_user = User.objects.create_user('hs_p4_out', 'out4@csoj.test', 'pass12345')
        cls.outsider_profile = Profile.objects.create(user=cls.outsider_user)

        cls.course = Course.objects.create(title='Khóa P4', owner=cls.teacher_profile, subject=cls.subject, grade_level=11)
        cls.classroom = Classroom.objects.create(
            name='11A-P4', course=cls.course, academic_year='2026-2027', created_by=cls.teacher_profile,
        )
        ClassEnrollment.objects.create(classroom=cls.classroom, profile=cls.teacher_profile, role='teacher', status='active')
        for _u, p in cls.students:
            ClassEnrollment.objects.create(classroom=cls.classroom, profile=p, role='student', status='active')

        cls.module = Module.objects.create(course=cls.course, title='Dự án cuối kỳ')

        cls.rubric = Rubric.objects.create(title='Rubric Dự án', owner=cls.teacher_profile, subject=cls.subject)
        cls.crit_code = RubricCriterion.objects.create(rubric=cls.rubric, title='Mã nguồn sạch', max_points=Decimal('4.00'), order=0)
        cls.crit_demo = RubricCriterion.objects.create(rubric=cls.rubric, title='Báo cáo & Demo', max_points=Decimal('6.00'), order=1)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(get_private_storage_root(), ignore_errors=True)

    def _create_assignment_item(self, title='Dự án Web', weight=Decimal('2.00'), category='midterm'):
        res = Resource.objects.create(title=title, owner=self.teacher_profile, handler_code='assignment')
        get_handler('assignment').on_save(res, {'prompt_body': 'Nộp sản phẩm dự án'}, user=self.teacher_user)
        return CourseItem.objects.create(
            module=self.module,
            resource=res,
            max_score=Decimal('10.00'),
            weight=weight,
            grade_category=category,
        )

    def test_anonymous_peer_review_no_self_review_reassign_outlier_and_weighted_score(self):
        item = self._create_assignment_item()
        PeerReviewConfig.objects.create(
            course_item=item,
            rubric=self.rubric,
            is_enabled=True,
            reviews_per_student=2,
            peer_weight_pct=Decimal('30.00'),
            teacher_weight_pct=Decimal('70.00'),
            outlier_threshold_pct=Decimal('25.00'),
            anonymous=True,
        )

        # Only first 3 students submit (student 4 did NOT submit and must NOT be assigned!)
        submitted_attempts = {}
        for idx in range(3):
            u, p = self.students[idx]
            c = Client()
            c.force_login(u)
            c.post(
                reverse('lms:assignment_submit', args=[item.id]),
                {
                    'text_answer': f'Bài dự án của HS {idx + 1}',
                    'attachment': SimpleUploadedFile(f'student{idx + 1}.txt', f'code {idx + 1}'.encode()),
                },
            )
            submitted_attempts[p.id] = Attempt.objects.get(course_item=item, profile=p)

        # Assign peer reviews
        res = assign_peer_reviews(item)
        self.assertEqual(res['participants'], 3)
        self.assertEqual(res['reviews_per_student'], 2)
        self.assertEqual(res['assigned_created'], 6)

        # Strict invariant: NO self-review, student 4 excluded
        all_asg = list(PeerReviewAssignment.objects.filter(course_item=item))
        self.assertEqual(len(all_asg), 6)
        student4_prof = self.students[3][1]
        for a in all_asg:
            self.assertNotEqual(a.reviewer_id, a.submission_attempt.profile_id)
            self.assertNotEqual(a.reviewer_id, student4_prof.id)

        # Reassign blocks self-review
        p1_prof = self.students[0][1]
        p1_attempt = submitted_attempts[p1_prof.id]
        p1_reviews = list(PeerReviewAssignment.objects.filter(submission_attempt=p1_attempt))
        self.assertEqual(len(p1_reviews), 2)
        with self.assertRaises(ValidationError):
            reassign_peer_review(p1_reviews[0], p1_prof)

        # Assigned peer reviewer can download attachment (with anonymized filename); outsider gets 403
        rev_user = p1_reviews[0].reviewer.user
        rev_client = Client()
        rev_client.force_login(rev_user)
        dl_url = reverse('lms:secure_assignment_file', args=[p1_attempt.id])
        resp_dl = rev_client.get(dl_url)
        self.assertEqual(resp_dl.status_code, 200)
        self.assertNotIn('student1', resp_dl.get('Content-Disposition', ''))

        out_client = Client()
        out_client.force_login(self.outsider_user)
        self.assertEqual(out_client.get(dl_url).status_code, 403)

        # Submit 2 peer reviews with large divergence (9/10 vs 5/10 -> 40% spread >= 25% outlier threshold!)
        submit_peer_review(
            p1_reviews[0],
            {str(self.crit_code.id): '4.00', str(self.crit_demo.id): '5.00'},  # 9/10
            overall_comment='Rất tốt',
        )
        submit_peer_review(
            p1_reviews[1],
            {str(self.crit_code.id): '2.00', str(self.crit_demo.id): '3.00'},  # 5/10
            overall_comment='Còn thiếu',
        )
        # Peer avg = (9 + 5)/2 = 7.00; teacher hasn't graded yet
        ge = GradeEntry.objects.get(course_item=item, profile=p1_prof)
        self.assertTrue(ge.detail['outlier_flag'])
        self.assertEqual(Decimal(ge.detail['peer_avg_score']), Decimal('7.00'))

        # Teacher grades 10.00 -> weighted 30% * 7.00 + 70% * 10.00 = 2.10 + 7.00 = 9.10
        p1_attempt.score = Decimal('10.00')
        p1_attempt.max_score = Decimal('10.00')
        p1_attempt.status = 'graded'
        p1_attempt.save()
        recompute_peer_grade(p1_attempt)
        ge.refresh_from_db()
        self.assertEqual(ge.final_score, Decimal('9.10'))
        self.assertEqual(ge.status, 'graded')

    def test_unified_gradebook_override_excused_group_filter_and_xlsx_export(self):
        item_reg = self._create_assignment_item('BT Thường xuyên', weight=Decimal('1.00'), category='regular')
        item_mid = self._create_assignment_item('Thi Giữa kỳ', weight=Decimal('2.00'), category='midterm')
        item_prac = self._create_assignment_item('Luyện tập không tính điểm', weight=Decimal('1.00'), category='practice')

        p1 = self.students[0][1]
        p2 = self.students[1][1]

        # Student 1: regular=8 (w=1), midterm=10 (w=2), practice=2 (ignored) -> weighted = (8*1 + 10*2)/3 = 9.33
        GradeEntry.objects.create(
            classroom=self.classroom, course_item=item_reg, profile=p1,
            normalized_score=Decimal('8.00'), max_score=Decimal('10.00'), status='graded',
        )
        GradeEntry.objects.create(
            classroom=self.classroom, course_item=item_mid, profile=p1,
            normalized_score=Decimal('10.00'), max_score=Decimal('10.00'), status='graded',
        )
        GradeEntry.objects.create(
            classroom=self.classroom, course_item=item_prac, profile=p1,
            normalized_score=Decimal('2.00'), max_score=Decimal('10.00'), status='graded',
        )

        # Student 2: regular=6 overridden to 9, midterm excused -> weighted avg = 9.00
        GradeEntry.objects.create(
            classroom=self.classroom, course_item=item_reg, profile=p2,
            normalized_score=Decimal('6.00'), override_score=Decimal('9.00'),
            override_reason='Cộng điểm', max_score=Decimal('10.00'), status='graded',
        )
        GradeEntry.objects.create(
            classroom=self.classroom, course_item=item_mid, profile=p2,
            normalized_score=Decimal('0.00'), is_excused=True, max_score=Decimal('10.00'), status='graded',
        )

        matrix = build_gradebook_matrix(self.classroom)
        row_by_pid = {r['profile'].id: r for r in matrix['rows']}
        self.assertEqual(row_by_pid[p1.id]['weighted_avg'], Decimal('9.33'))
        self.assertEqual(row_by_pid[p1.id]['regular_avg'], Decimal('8.00'))
        self.assertEqual(row_by_pid[p2.id]['weighted_avg'], Decimal('9.00'))

        # Filter by ClassGroup
        grp = ClassGroup.objects.create(classroom=self.classroom, name='Nhóm 1')
        grp.members.add(p1)
        filtered = build_gradebook_matrix(self.classroom, group_id=grp.id)
        self.assertEqual(len(filtered['rows']), 1)
        self.assertEqual(filtered['rows'][0]['profile'].id, p1.id)

        # Export Excel (.xlsx) & verify workbook content via openpyxl
        import openpyxl
        xlsx_bytes = export_gradebook_xlsx(self.classroom)
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
        ws = wb['SoDiem']
        self.assertIn('11A-P4', ws['A1'].value)
        # 4 students rows starting at row 5
        usernames_in_sheet = [ws.cell(row=5 + i, column=2).value for i in range(4)]
        self.assertIn('hs_p4_1', usernames_in_sheet)
        self.assertIn('hs_p4_2', usernames_in_sheet)

    def test_phase4_views_render_and_rbac(self):
        item = self._create_assignment_item('BT View Test')
        t_client = Client()
        t_client.force_login(self.teacher_user)
        for url in [
            reverse('lms:rubric_list'),
            reverse('lms:rubric_detail', args=[self.rubric.id]),
            reverse('lms:peer_review_manage', args=[item.id]),
            reverse('lms:classroom_gradebook', args=[self.classroom.code]),
            reverse('lms:gradebook_export_xlsx', args=[self.classroom.code]),
        ]:
            self.assertEqual(t_client.get(url).status_code, 200, f'Failed {url}')

        # Student sees peer review inbox, gets 403 on teacher Gradebook & Rubrics
        s_client = Client()
        s_client.force_login(self.students[0][0])
        self.assertEqual(s_client.get(reverse('lms:peer_review_inbox')).status_code, 200)
        self.assertEqual(s_client.get(reverse('lms:classroom_gradebook', args=[self.classroom.code])).status_code, 403)
        self.assertEqual(s_client.get(reverse('lms:rubric_list')).status_code, 403)
