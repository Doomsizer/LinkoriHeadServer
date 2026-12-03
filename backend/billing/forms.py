from django import forms

from probes.country_utils import COUNTRY_NAMES_RU, iso_to_flag_emoji

from .models import SubscriptionLocation
from .subscription_locations import DEFAULT_LOCATIONS


def country_code_choices(current: str | None = None) -> list[tuple[str, str]]:
    codes = set(COUNTRY_NAMES_RU) | {
        item["country_code"] for item in DEFAULT_LOCATIONS
    }
    if current:
        codes.add((current or "").upper().strip())

    return sorted(
        (
            (code, f"{iso_to_flag_emoji(code)} {COUNTRY_NAMES_RU.get(code, code)}")
            for code in codes
            if code
        ),
        key=lambda item: item[1],
    )


class SubscriptionLocationAdminForm(forms.ModelForm):
    country_code = forms.ChoiceField(label="Код страны")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.country_code if self.instance and self.instance.pk else None
        self.fields["country_code"].choices = country_code_choices(current)

    def clean_country_code(self):
        return self.cleaned_data["country_code"].upper().strip()

    class Meta:
        model = SubscriptionLocation
        fields = "__all__"
