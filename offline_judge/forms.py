import json
import re

from django import forms
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils.translation import gettext_lazy as _

from judge.models import Judge, Language, Problem
from offline_judge.models import OfflineExam, OfflineExamProblem, default_ext_mapping

INVALID_IO_FILENAME_RE = re.compile(r'[/\\\x00]|\.\.')


class OfflineExamForm(forms.ModelForm):
    ext_mapping = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
        label=_('Ánh xạ đuôi file'),
    )

    class Meta:
        model = OfflineExam
        fields = [
            'name',
            'exam_date',
            'description',
            'status',
            'allowed_languages',
            'ext_mapping',
            'selected_judges',
            'auto_strip_freopen',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'style': 'width: 100%;', 'placeholder': _('Ví dụ: Kỳ thi HSG Tin học 2026')}),
            'exam_date': forms.TextInput(attrs={'class': 'datefield', 'placeholder': 'YYYY-MM-DD'}),
            'description': forms.Textarea(attrs={'rows': 3, 'style': 'width: 100%;'}),
            'allowed_languages': forms.SelectMultiple(attrs={'style': 'width: 100%;'}),
            'selected_judges': forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        enabled_langs = Language.objects.filter(is_disabled=False).order_by('key')
        self.fields['allowed_languages'].queryset = enabled_langs
        self.fields['allowed_languages'].required = False
        self.fields['selected_judges'].queryset = Judge.objects.filter(is_blocked=False).order_by(
            '-online', 'tier', 'name'
        )
        self.fields['selected_judges'].required = False

        if self.instance and self.instance.pk:
            current_mapping = self.instance.get_normalized_ext_mapping()
        else:
            current_mapping = default_ext_mapping()
            # Pre-select common languages that exist in the system
            default_keys = list(dict.fromkeys(current_mapping.values()))
            self.initial.setdefault(
                'allowed_languages',
                list(enabled_langs.filter(key__in=default_keys).values_list('pk', flat=True)),
            )

        if not self.is_bound:
            self.initial['ext_mapping'] = json.dumps(current_mapping, ensure_ascii=False)

    def clean_ext_mapping(self):
        raw = (self.cleaned_data.get('ext_mapping') or '').strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValidationError(_('Cấu hình ánh xạ đuôi file không phải JSON hợp lệ: %(err)s') % {'err': exc})

        if not isinstance(parsed, dict):
            raise ValidationError(_('Ánh xạ đuôi file phải là một đối tượng JSON dạng {".cpp": "CPP20"}.'))

        valid_lang_keys = set(Language.objects.filter(is_disabled=False).values_list('key', flat=True))
        normalized = {}
        for ext, lang_key in parsed.items():
            clean_ext = str(ext).strip().lower()
            clean_lang = str(lang_key).strip()
            if not clean_ext or not clean_lang:
                continue
            if not clean_ext.startswith('.'):
                clean_ext = '.' + clean_ext
            if not re.match(r'^\.[a-z0-9_+.-]{1,15}$', clean_ext):
                raise ValidationError(_('Đuôi file không hợp lệ: %(ext)s') % {'ext': clean_ext})
            if clean_lang not in valid_lang_keys:
                raise ValidationError(
                    _('Mã ngôn ngữ "%(lang)s" (cho đuôi %(ext)s) không tồn tại hoặc đang bị tắt trên CSOJ.')
                    % {'lang': clean_lang, 'ext': clean_ext}
                )
            normalized[clean_ext] = clean_lang
        return normalized


class OfflineExamProblemForm(forms.ModelForm):
    class Meta:
        model = OfflineExamProblem
        fields = ['problem', 'order', 'custom_code', 'max_points', 'input_file', 'output_file']
        widgets = {
            'order': forms.NumberInput(attrs={'min': 1, 'style': 'width: 60px;'}),
            'custom_code': forms.TextInput(attrs={'style': 'width: 110px;', 'placeholder': 'VD: BAI1'}),
            'max_points': forms.NumberInput(attrs={'min': 0, 'step': 'any', 'style': 'width: 85px;'}),
            'input_file': forms.TextInput(attrs={'style': 'width: 120px;', 'placeholder': 'VD: BAI1.INP'}),
            'output_file': forms.TextInput(attrs={'style': 'width: 120px;', 'placeholder': 'VD: BAI1.OUT'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Keep queryset lightweight for rendering; validation checks full available queryset
        self.fields['problem'].queryset = Problem.available.all()

    def clean_custom_code(self):
        return (self.cleaned_data.get('custom_code') or '').strip()

    def _clean_io_filename(self, field_name):
        val = (self.cleaned_data.get(field_name) or '').strip()
        if val and INVALID_IO_FILENAME_RE.search(val):
            raise ValidationError(_('Tên file I/O không được chứa ký tự đường dẫn (/, \\, ..).'))
        return val

    def clean_input_file(self):
        return self._clean_io_filename('input_file')

    def clean_output_file(self):
        return self._clean_io_filename('output_file')


class BaseOfflineExamProblemFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        seen_problems = set()
        seen_codes = set()
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get('DELETE'):
                continue
            problem = form.cleaned_data.get('problem')
            if not problem:
                continue
            if problem.pk in seen_problems:
                raise ValidationError(
                    _('Bài tập "%(code)s" bị thêm trùng lặp trong cùng kỳ thi.') % {'code': problem.code}
                )
            seen_problems.add(problem.pk)

            custom_code = (form.cleaned_data.get('custom_code') or '').strip()
            effective_code = (custom_code or problem.code).upper()
            if effective_code in seen_codes:
                raise ValidationError(
                    _('Mã đối chiếu bài thi "%(code)s" bị trùng nhau giữa hai bài (không phân biệt hoa/thường).')
                    % {'code': effective_code}
                )
            seen_codes.add(effective_code)


OfflineExamProblemFormSet = inlineformset_factory(
    OfflineExam,
    OfflineExamProblem,
    form=OfflineExamProblemForm,
    formset=BaseOfflineExamProblemFormSet,
    extra=0,
    can_delete=True,
)

OfflineExamProblemCreateFormSet = inlineformset_factory(
    OfflineExam,
    OfflineExamProblem,
    form=OfflineExamProblemForm,
    formset=BaseOfflineExamProblemFormSet,
    extra=1,
    can_delete=True,
)
