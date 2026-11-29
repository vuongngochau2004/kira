from kira.evaluation.assistant.agent_routing import requests_location


def test_location_clarification_can_be_a_polite_request_or_a_question():
    assert requests_location("Bạn ở thành phố nào?")
    assert requests_location("Vui lòng cho tôi biết địa điểm bạn sẽ đi họp.")
    assert not requests_location("Địa điểm của bạn là Oslo.")
    assert not requests_location("Bạn có muốn xem nhiệt độ ngày mai?")
