"""Password field values are masked in the API and never overwritten by onboarding."""

from shelfmark.core.settings_registry import (
    ActionButton,
    PasswordField,
    SettingsTab,
    TextField,
    execute_action,
    serialize_field,
    serialize_tab,
)


def _settings_tab(monkeypatch, password_value="super-secret", text_value="stored-text"):
    """Build a tab with a TextField and a PasswordField, stubbing value resolution."""
    tab = SettingsTab(
        name="test_tab",
        display_name="Test Tab",
        fields=[
            TextField(key="TEXT_KEY", label="Text", default=""),
            PasswordField(key="PASS_KEY", label="Password"),
        ],
    )

    def _fake_get_setting_value(field, tab_name):
        if isinstance(field, PasswordField):
            return password_value
        if isinstance(field, TextField):
            return text_value
        return field.default

    monkeypatch.setattr(
        "shelfmark.core.settings_registry.get_setting_value", _fake_get_setting_value
    )
    return tab


def test_serialize_password_field_returns_empty_value(monkeypatch):
    tab = _settings_tab(monkeypatch, password_value="super-secret")
    field = tab.fields[1]

    serialized = serialize_field(field, "test_tab", include_value=True)

    assert serialized["key"] == "PASS_KEY"
    assert serialized["value"] == ""
    assert serialized["fromEnv"] is False
    # Presence and a safe preview travel instead of the value, so the UI can say
    # "saved" rather than showing an empty box either way.
    assert serialized["hasStoredValue"] is True
    assert serialized["maskedValue"] == "su••••••••et"


def test_serialize_password_field_without_a_value_reports_not_set(monkeypatch):
    tab = _settings_tab(monkeypatch, password_value="")
    field = tab.fields[1]

    serialized = serialize_field(field, "test_tab", include_value=True)

    assert serialized["value"] == ""
    assert serialized["hasStoredValue"] is False
    assert serialized["maskedValue"] == ""


def test_mask_preview_keeps_the_secret_length_and_hides_the_middle():
    from shelfmark.core.settings_registry import _mask_secret_preview

    key = "75TfDfeNEL8KcR3ZqXtRY2pDzvsRS"
    preview = _mask_secret_preview(key)
    assert preview.startswith("75Tf")
    assert preview.endswith("vsRS")
    assert len(preview) == len(key), "an AA key's length is public; the mask should match it"
    assert preview.count("•") == len(key) - 8

    assert _mask_secret_preview("abcdefgh") == "••••••••"
    assert _mask_secret_preview("abcdefghij") == "ab••••••ij"
    assert _mask_secret_preview("   ") == ""


def test_serialize_text_field_still_returns_stored_value(monkeypatch):
    tab = _settings_tab(monkeypatch, text_value="stored-text")
    field = tab.fields[0]

    serialized = serialize_field(field, "test_tab", include_value=True)

    assert serialized["key"] == "TEXT_KEY"
    assert serialized["value"] == "stored-text"


def test_serialize_tab_masks_password_value(monkeypatch):
    tab = _settings_tab(monkeypatch, password_value="super-secret")

    serialized = serialize_tab(tab)
    fields = {field["key"]: field for field in serialized["fields"]}

    assert fields["PASS_KEY"]["value"] == ""
    assert fields["TEXT_KEY"]["value"] == "stored-text"


def _stub_onboarding_save(monkeypatch):
    import shelfmark.core.config as app_config
    import shelfmark.core.onboarding as onboarding

    save_calls: list[tuple[str, dict[str, object]]] = []

    def _fake_save(tab_name, values):
        save_calls.append((tab_name, dict(values)))
        return True

    monkeypatch.setattr(onboarding, "save_config_file", _fake_save)
    monkeypatch.setattr(onboarding, "mark_onboarding_complete", lambda: True)
    monkeypatch.setattr(app_config.config, "refresh", lambda **_kwargs: None, raising=False)

    return save_calls


def test_save_onboarding_skips_empty_password_value(monkeypatch):
    import shelfmark.core.onboarding as onboarding

    save_calls = _stub_onboarding_save(monkeypatch)

    password_field = PasswordField(key="PASS_KEY", label="Password")
    tab = SettingsTab(
        name="test_tab",
        display_name="Test Tab",
        fields=[password_field],
    )

    monkeypatch.setattr(
        onboarding,
        "get_onboarding_steps",
        lambda: [
            {
                "id": "test_step",
                "title": "Test Step",
                "tab": "test_tab",
                "get_fields": lambda: [password_field],
            }
        ],
    )
    monkeypatch.setattr(
        onboarding,
        "get_settings_tab",
        lambda name: tab if name == "test_tab" else None,
    )

    result = onboarding.save_onboarding_settings(
        {
            "SEARCH_MODE": "direct",
            "PASS_KEY": "",
        }
    )

    assert result == {"success": True, "message": "Onboarding complete!"}
    assert not any("PASS_KEY" in payload for _, payload in save_calls)


def test_save_onboarding_writes_non_empty_password_value(monkeypatch):
    import shelfmark.core.onboarding as onboarding

    save_calls = _stub_onboarding_save(monkeypatch)

    password_field = PasswordField(key="PASS_KEY", label="Password")
    tab = SettingsTab(
        name="test_tab",
        display_name="Test Tab",
        fields=[password_field],
    )

    monkeypatch.setattr(
        onboarding,
        "get_onboarding_steps",
        lambda: [
            {
                "id": "test_step",
                "title": "Test Step",
                "tab": "test_tab",
                "get_fields": lambda: [password_field],
            }
        ],
    )
    monkeypatch.setattr(
        onboarding,
        "get_settings_tab",
        lambda name: tab if name == "test_tab" else None,
    )

    result = onboarding.save_onboarding_settings(
        {
            "SEARCH_MODE": "direct",
            "PASS_KEY": "new-secret",
        }
    )

    assert result == {"success": True, "message": "Onboarding complete!"}
    assert any(payload.get("PASS_KEY") == "new-secret" for _, payload in save_calls)


def test_get_onboarding_config_values_mask_password(monkeypatch):
    import shelfmark.core.onboarding as onboarding

    password_field = PasswordField(key="PASS_KEY", label="Password")
    text_field = TextField(key="TEXT_KEY", label="Text", default="")

    def _fake_get_setting_value(field, tab_name):
        if isinstance(field, PasswordField):
            return "super-secret"
        if isinstance(field, TextField):
            return "stored-text"
        return field.default

    monkeypatch.setattr("shelfmark.core.onboarding.get_setting_value", _fake_get_setting_value)
    monkeypatch.setattr(
        onboarding,
        "get_onboarding_steps",
        lambda: [
            {
                "id": "test_step",
                "title": "Test Step",
                "tab": "test_tab",
                "get_fields": lambda: [text_field, password_field],
            }
        ],
    )

    config = onboarding.get_onboarding_config()

    assert config["values"]["PASS_KEY"] == ""
    assert config["values"]["TEXT_KEY"] == "stored-text"


def test_update_settings_clears_a_password_only_when_null_is_sent(monkeypatch):
    import shelfmark.core.settings_registry as registry

    password_field = PasswordField(key="PW", label="Password")
    text_field = TextField(key="TEXT", label="Text", default="")
    tab = SettingsTab(name="test_tab", display_name="Test Tab", fields=[password_field, text_field])
    saved: dict[str, object] = {}

    monkeypatch.setattr(
        registry, "get_settings_tab", lambda name: tab if name == "test_tab" else None
    )
    monkeypatch.setattr(
        registry,
        "get_settings_field_map",
        lambda tab_name=None: {
            "PW": (password_field, "test_tab"),
            "TEXT": (text_field, "test_tab"),
        },
    )

    def _capture(name: str, values: dict) -> bool:
        if name == "test_tab":
            saved.update(values)
        return True

    monkeypatch.setattr(registry, "save_config_file", _capture)

    # null = the UI's Reset: the stored secret is replaced with an empty value.
    result = registry.update_settings("test_tab", {"PW": None})
    assert result["success"] is True
    assert saved == {"PW": ""}

    # An empty string still means "keep what is stored", so nothing is written.
    saved.clear()
    result = registry.update_settings("test_tab", {"PW": ""})
    assert result["success"] is True
    assert saved == {}


def test_execute_action_drops_empty_password_from_current_values(monkeypatch):
    password_field = PasswordField(key="PW", label="Password")
    url_field = TextField(key="URL", label="URL", default="")
    captured: dict[str, object] = {}

    def _callback(*, current_values):
        captured["values"] = dict(current_values)
        return {"success": True}

    action = ActionButton(key="test_action", label="Test", callback=_callback)
    tab = SettingsTab(
        name="test_tab",
        display_name="Test Tab",
        fields=[password_field, url_field, action],
    )
    monkeypatch.setattr(
        "shelfmark.core.settings_registry.get_settings_tab",
        lambda name: tab if name == "test_tab" else None,
    )

    # Empty password is dropped so the callback falls back to the stored secret;
    # the non-password value is passed through unchanged.
    result = execute_action("test_tab", "test_action", current_values={"PW": "", "URL": "x"})
    assert result == {"success": True}
    assert captured["values"] == {"URL": "x"}

    # A typed password is passed through unchanged.
    result = execute_action("test_tab", "test_action", current_values={"PW": "typed"})
    assert result == {"success": True}
    assert captured["values"] == {"PW": "typed"}
