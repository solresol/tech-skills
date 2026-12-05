from boards_website_generator import process_data, publication_url_map


def test_identical_display_names_keep_distinct_identity_and_sources():
    profiles = process_data([
        ("person:a", "SAME NAME", "same-name-alpha", "Alpha Inc.", None,
         "alpha source", "https://example.invalid/a", True, "alpha evidence"),
        ("person:b", "SAME NAME", "same-name-beta", "Beta Inc.", None,
         "beta source", "https://example.invalid/b", False, None),
        ("name:OTHER NAME", "OTHER NAME", None, "Another Co.", None,
         "other source", None, False, None),
    ])
    assert set(profiles["person:a"]["companies"]) == {"Alpha Inc.", "tech_mentions"}
    assert set(profiles["person:b"]["companies"]) == {"Beta Inc.", "tech_mentions"}
    assert len(profiles["person:a"]["companies"]["tech_mentions"]) == 1
    assert not profiles["person:b"]["companies"]["tech_mentions"]
    assert publication_url_map(profiles) == {
        "person:a": "same-name-alpha", "person:b": "same-name-beta",
        "name:OTHER NAME": "other+name",
    }
