from clanbot.names import suggest

MEMBERS = [
    {"rsn": "Zezima", "aliases": "", "status": "active"},
    {"rsn": "Iron Man_2", "aliases": "Old Zez", "status": "trial"},
    {"rsn": "Bob", "aliases": "", "status": "banned"},
    {"rsn": "Ezra", "aliases": "", "status": "active"},
]
ACTIVE = {"active", "trial"}


def test_prefix_matches_first_then_contains():
    assert suggest(MEMBERS, "ez", ACTIVE) == [("Ezra", "Ezra"), ("Iron Man_2 (was Old Zez)", "Iron Man_2"),
                                             ("Zezima", "Zezima")]


def test_old_rsn_shows_current_name():
    assert suggest(MEMBERS, "old z", ACTIVE) == [("Iron Man_2 (was Old Zez)", "Iron Man_2")]


def test_spaces_underscores_and_case_are_equal():
    assert suggest(MEMBERS, "iron-man 2", ACTIVE) == [("Iron Man_2", "Iron Man_2")]


def test_status_filter_and_empty_text():
    assert [v for _, v in suggest(MEMBERS, "", ACTIVE)] == ["Ezra", "Iron Man_2", "Zezima"]
    assert suggest(MEMBERS, "bo", {"banned"}) == [("Bob", "Bob")]


def test_limit():
    many = [{"rsn": f"Name {i:02}", "status": "active"} for i in range(40)]
    assert len(suggest(many, "name", ACTIVE)) == 25
