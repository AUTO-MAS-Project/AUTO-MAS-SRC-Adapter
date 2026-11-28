"""Keep the wheel forms aligned with the editable SRC configuration contract."""

from html.parser import HTMLParser
from pathlib import Path

import pytest

from src_adapter.config import SrcConfig, SrcUserConfig


class FormFields(HTMLParser):
    """Collect field keys and static choices inside their labelled rows."""

    def __init__(self):
        super().__init__()
        self.fields = {}
        self.row = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if key := attrs.get("data-field"):
            assert key not in self.fields
            self.fields[key] = []
            self.choices = self.fields[key]
            self.row = tag
        if self.row and tag == self.row:
            self.depth += 1
        if self.row and (tag == "option" or attrs.get("type") == "radio"):
            self.choices.append(attrs["value"])

    def handle_endtag(self, tag):
        if tag == self.row:
            self.depth -= 1
            if not self.depth:
                self.row = None


@pytest.mark.parametrize(
    ("surface", "model", "groups"),
    [
        ("script", SrcConfig, ("Info", "Run", "Update")),
        ("user", SrcUserConfig, ("Info", "Stage", "Notify", "Data")),
    ],
)
def test_panel_fields_match_editable_hints(surface, model, groups):
    hints = model()._get_ui_hints()
    expected = {
        f"{group}.{hint['field']}": hint
        for group in groups
        for hint in hints[group]
        if hint["editable"] and not hint.get("secret") and not hint["masked"]
    }
    form = FormFields()
    ui = Path(__file__).resolve().parents[1] / "src/src_adapter/ui"
    form.feed((ui / f"{surface}.html").read_text(encoding="utf-8"))
    assert form.fields.keys() == expected.keys()
    for key, choices in form.fields.items():
        options = expected[key].get("options", [])
        assert sorted(choices) == sorted(option["value"] for option in options), key
