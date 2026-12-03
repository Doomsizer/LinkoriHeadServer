from django import forms

from billing.forms import country_code_choices

from .models import VpnNode


class VpnNodeAdminForm(forms.ModelForm):
    country_code = forms.ChoiceField(label="Код страны")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.country_code if self.instance and self.instance.pk else None
        self.fields["country_code"].choices = country_code_choices(current)

    def clean_country_code(self):
        return self.cleaned_data["country_code"].upper().strip()

    class Meta:
        model = VpnNode
        fields = "__all__"
