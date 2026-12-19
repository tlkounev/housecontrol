from app.firmware import fw_tuple


def test_fw_tuple():
    assert fw_tuple("0.1.10") > fw_tuple("0.1.9") >= (0, 1, 9)
    assert fw_tuple("dev-abc") == fw_tuple(None) == (0, 0, 0)
