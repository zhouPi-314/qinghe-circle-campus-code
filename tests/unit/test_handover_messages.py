"""交接码与交接完成后的提示应匹配四类流转。"""

from app.routes.circulation import handover_complete_message, handover_issue_message


def test_handover_issue_message_names_the_other_party():
    assert "借用人" in handover_issue_message("borrow", "123456")
    assert "购买人" in handover_issue_message("sale", "123456")
    assert "领取人" in handover_issue_message("give", "123456")
    assert "接收站点" in handover_issue_message("recycle", "123456")
    assert all(
        "123456" in handover_issue_message(mode, "123456")
        for mode in ("borrow", "sale", "give", "recycle")
    )


def test_handover_complete_message_matches_the_next_state():
    assert handover_complete_message("borrow") == "交接完成，物品进入借用中。"
    assert handover_complete_message("sale") == "交接完成，本次流转已完成。"
    assert handover_complete_message("give") == "交接完成，本次流转已完成。"
    assert handover_complete_message("recycle") == "交接完成，已进入站点验收。"
